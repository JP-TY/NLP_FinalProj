#!/usr/bin/env python3
"""Export prelabeled JSONL to an annotation CSV for dual human labeling."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CSV_FIELDS = [
    "id",
    "thread_id",
    "record_type",
    "subreddit",
    "score",
    "text_clean",
    "label_suggestion",
    "suggestion_confidence",
    "suggestion_model",
    "annotator_a",
    "annotator_b",
    "adjudicated_label",
]

HUMAN_FIELDS = ("annotator_a", "annotator_b", "adjudicated_label")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export Reddit prelabels to CSV for human annotation."
    )
    parser.add_argument(
        "--cleaned",
        type=Path,
        default=ROOT / "data" / "processed" / "reddit_cleaned.jsonl",
        help="Cleaned JSONL (full corpus base)",
    )
    parser.add_argument(
        "--prelabeled",
        type=Path,
        default=ROOT / "data" / "processed" / "reddit_prelabeled.jsonl",
        help="Optional partial/full prelabeled JSONL to overlay suggestions",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "data" / "annotation" / "reddit_for_annotation.csv",
        help="Annotation CSV path",
    )
    return parser.parse_args(argv)


def load_records(path: Path) -> list[dict]:
    records = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def load_suggestions(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    by_id: dict[str, dict] = {}
    for rec in load_records(path):
        rid = rec.get("id")
        if rid is not None:
            by_id[str(rid)] = rec
    return by_id


def load_existing_human_labels(path: Path) -> dict[str, dict[str, str]]:
    """Preserve non-empty human columns if the CSV already exists."""
    if not path.exists():
        return {}
    kept: dict[str, dict[str, str]] = {}
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rid = row.get("id")
            if rid is None:
                continue
            human = {
                k: (row.get(k) or "").strip()
                for k in HUMAN_FIELDS
                if (row.get(k) or "").strip()
            }
            if human:
                kept[str(rid)] = human
    return kept


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.cleaned.exists():
        base = load_records(args.cleaned)
        suggestions = load_suggestions(args.prelabeled)
        source = f"{args.cleaned} (+ {len(suggestions)} suggestions)"
    elif args.prelabeled.exists():
        base = load_records(args.prelabeled)
        suggestions = {str(r.get("id")): r for r in base}
        source = str(args.prelabeled)
    else:
        print(
            f"No input found at {args.cleaned} or {args.prelabeled}",
            file=sys.stderr,
        )
        return 1

    existing_human = load_existing_human_labels(args.output)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    n_with_suggestion = 0
    n_preserved = 0

    with args.output.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for rec in base:
            rid = str(rec.get("id"))
            text_clean = rec.get("text_clean") or rec.get("text") or ""
            sug = suggestions.get(rid, {})
            # Only keep suggestion when it was computed on the same cleaned text
            sug_text = sug.get("text_clean") or sug.get("text") or ""
            if sug and sug_text == text_clean and sug.get("label_suggestion"):
                label = sug.get("label_suggestion") or ""
                conf = sug.get("suggestion_confidence")
                model = sug.get("suggestion_model") or ""
            elif (
                not suggestions
                and rec.get("label_suggestion")
                and (rec.get("text_clean") or "") == text_clean
            ):
                label = rec.get("label_suggestion") or ""
                conf = rec.get("suggestion_confidence")
                model = rec.get("suggestion_model") or ""
            else:
                label, conf, model = "", None, ""
            if label:
                n_with_suggestion += 1
            existing = existing_human.get(rid, {})
            # Prefer existing CSV human labels; otherwise keep explicit fields from JSONL.
            def pick_human(field: str) -> str:
                if existing.get(field):
                    return existing[field]
                src = sug if sug else rec
                val = src.get(field) or rec.get(field) or ""
                return str(val).strip()

            annotator_a = pick_human("annotator_a")
            annotator_b = pick_human("annotator_b")
            adjudicated = pick_human("adjudicated_label")
            if existing or annotator_a or annotator_b or adjudicated:
                n_preserved += 1
            row = {
                "id": rec.get("id"),
                "thread_id": rec.get("thread_id"),
                "record_type": rec.get("record_type"),
                "subreddit": rec.get("subreddit"),
                "score": rec.get("score"),
                "text_clean": text_clean,
                "label_suggestion": label,
                "suggestion_confidence": conf if conf is not None else "",
                "suggestion_model": model,
                "annotator_a": annotator_a,
                "annotator_b": annotator_b,
                "adjudicated_label": adjudicated,
            }
            writer.writerow(row)

    print(
        f"Exported {len(base)} rows ({n_with_suggestion} with suggestions, "
        f"{n_preserved} human labels preserved) from {source} → {args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
