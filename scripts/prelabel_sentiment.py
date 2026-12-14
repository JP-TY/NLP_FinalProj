#!/usr/bin/env python3
"""Attach LLM sentiment suggestions (not gold labels) via local Ollama."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import requests
from tqdm import tqdm

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

VALID_LABELS = frozenset({"positive", "neutral", "negative"})

SYSTEM_PROMPT = """You label the TONE of Philippine social-media posts about the Sara Duterte impeachment.
Labels describe author tone, NOT political stance for/against impeachment.

Definitions:
- positive: approval, hope, praise, happiness
- negative: anger, disgust, criticism, sadness
- neutral: factual reporting, procedural notes, or no clear affective tone

Text may be Filipino, English, Taglish, or Bisaya. Sarcasm counts as the implied tone.
Reply with ONLY one JSON object, no markdown:
{"label":"positive"|"neutral"|"negative","confidence":0.0-1.0}
"""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Pre-label cleaned Reddit JSONL with Ollama sentiment suggestions "
            "for human review."
        )
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=ROOT / "data" / "processed" / "reddit_cleaned.jsonl",
        help="Cleaned JSONL input",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "data" / "processed" / "reddit_prelabeled.jsonl",
        help="Prelabeled JSONL output (also used for resume)",
    )
    parser.add_argument(
        "--model",
        default="llama3.2:3b",
        help="Ollama model name (default: llama3.2:3b)",
    )
    parser.add_argument(
        "--host",
        default="http://127.0.0.1:11434",
        help="Ollama host URL",
    )
    parser.add_argument(
        "--max-records",
        type=int,
        default=None,
        help="Optional cap for smoke tests",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=120.0,
        help="Per-request timeout seconds",
    )
    return parser.parse_args(argv)


def check_ollama(host: str, model: str) -> None:
    try:
        r = requests.get(f"{host.rstrip('/')}/api/tags", timeout=5)
        r.raise_for_status()
    except requests.RequestException as exc:
        raise SystemExit(
            "Cannot reach Ollama. Start the server and pull a model, e.g.:\n"
            "  ollama serve\n"
            f"  ollama pull {model}\n"
            f"Details: {exc}"
        ) from exc

    names = {
        str(m.get("name"))
        for m in r.json().get("models", [])
        if m.get("name")
    }
    if model not in names:
        raise SystemExit(
            f"Model '{model}' not found in Ollama. Pull it with:\n"
            f"  ollama pull {model}\n"
            f"Installed: {sorted(names) or '(none)'}"
        )


def _extract_json(text: str) -> dict[str, Any] | None:
    text = text.strip()
    # Strip markdown fences if present
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        match = re.search(r"\{[^{}]*\}", text, re.DOTALL)
        if match:
            text = match.group(0)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    return data


def classify(
    host: str,
    model: str,
    text: str,
    *,
    timeout: float,
) -> tuple[str, float]:
    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"Post:\n{text}\n\nReturn JSON only.",
            },
        ],
    }
    r = requests.post(
        f"{host.rstrip('/')}/api/chat",
        json=payload,
        timeout=timeout,
    )
    r.raise_for_status()
    try:
        body = r.json()
    except json.JSONDecodeError as exc:
        raise requests.RequestException(f"Invalid JSON from Ollama: {exc}") from exc
    content = (body.get("message") or {}).get("content") or ""
    data = _extract_json(content)
    if not data:
        raise ValueError(f"Could not parse label JSON: {content[:200]!r}")

    label = str(data.get("label", "")).strip().lower()
    if label not in VALID_LABELS:
        raise ValueError(f"Invalid label {label!r} in {content[:200]!r}")

    try:
        conf = float(data.get("confidence", 0.5))
    except (TypeError, ValueError):
        conf = 0.5
    conf = max(0.0, min(1.0, conf))
    return label, conf


def _valid_suggestion(rec: dict[str, Any]) -> bool:
    label = rec.get("label_suggestion")
    return label in VALID_LABELS


def load_done_ids(output_path: Path) -> dict[str, dict[str, Any]]:
    """Load valid completed suggestions; rewrite file if a trailing torn line exists."""
    done: dict[str, dict[str, Any]] = {}
    if not output_path.exists():
        return done

    good_lines: list[str] = []
    torn = False
    with output_path.open(encoding="utf-8") as f:
        for line in f:
            raw = line.rstrip("\n")
            if not raw.strip():
                continue
            try:
                rec = json.loads(raw)
            except json.JSONDecodeError:
                torn = True
                continue
            rid = rec.get("id")
            if rid is None or not _valid_suggestion(rec):
                torn = True
                continue
            done[str(rid)] = rec
            good_lines.append(json.dumps(rec, ensure_ascii=False))

    if torn:
        tmp = output_path.with_suffix(output_path.suffix + ".tmp")
        tmp.write_text(
            ("\n".join(good_lines) + ("\n" if good_lines else "")),
            encoding="utf-8",
        )
        tmp.replace(output_path)

    return done


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.input.exists():
        print(f"Input not found: {args.input}", file=sys.stderr)
        return 1

    check_ollama(args.host, args.model)

    records: list[dict[str, Any]] = []
    with args.input.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))

    if args.max_records is not None:
        records = records[: args.max_records]

    done = load_done_ids(args.output)
    args.output.parent.mkdir(parents=True, exist_ok=True)

    # Skip only when id matches AND text_clean is unchanged
    pending: list[dict[str, Any]] = []
    for record in records:
        rid = record.get("id")
        if rid is None:
            print("Skipping record with missing id", file=sys.stderr)
            continue
        key = str(rid)
        prev = done.get(key)
        text = record.get("text_clean") or record.get("text") or ""
        if (
            prev is not None
            and _valid_suggestion(prev)
            and (prev.get("text_clean") or prev.get("text") or "") == text
        ):
            continue
        pending.append(record)

    print(
        f"Total {len(records)}; reusable {len(records) - len(pending)}; "
        f"pending {len(pending)}; model={args.model}"
    )

    # Rewrite complete file when texts changed or starting fresh
    rewrite = len(pending) > 0 and (
        not done
        or any(
            str(r.get("id")) in done
            and (done[str(r["id"])].get("text_clean") or "")
            != (r.get("text_clean") or r.get("text") or "")
            for r in pending
            if r.get("id") is not None
        )
    )

    if rewrite:
        # Keep reusable rows, drop stale ones, append new at end of loop
        keep = []
        pending_ids = {str(r.get("id")) for r in pending}
        for key, rec in done.items():
            if key not in pending_ids:
                keep.append(rec)
        with args.output.open("w", encoding="utf-8") as out:
            for rec in keep:
                out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        done = {str(r["id"]): r for r in keep}
        mode = "a"
    else:
        mode = "a" if done else "w"

    errors = 0
    parse_fails = 0
    with args.output.open(mode, encoding="utf-8") as out:
        for record in tqdm(pending, desc="prelabel"):
            rid = record.get("id")
            if rid is None or str(rid) in done:
                continue
            text = record.get("text_clean") or record.get("text") or ""
            try:
                label, conf = classify(
                    args.host, args.model, text, timeout=args.timeout
                )
            except requests.RequestException as exc:
                errors += 1
                print(
                    f"\nOllama request failed for id={rid}: {exc}",
                    file=sys.stderr,
                )
                if errors >= 5:
                    print(
                        "Too many consecutive failures. Is `ollama serve` running?",
                        file=sys.stderr,
                    )
                    return 1
                time.sleep(2)
                continue
            except ValueError as exc:
                parse_fails += 1
                print(f"\nBad model output for id={rid}: {exc}", file=sys.stderr)
                # Leave unwritten so resume retries
                continue

            errors = 0
            out_rec = {
                **record,
                "label_suggestion": label,
                "suggestion_confidence": conf,
                "suggestion_model": args.model,
                "human_label": None,
            }
            out.write(json.dumps(out_rec, ensure_ascii=False) + "\n")
            out.flush()
            done[str(rid)] = out_rec

    final_done = load_done_ids(args.output)
    print(
        f"Wrote suggestions for {len(final_done)} records → {args.output}"
        + (f" (parse skips left for retry: {parse_fails})" if parse_fails else "")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
