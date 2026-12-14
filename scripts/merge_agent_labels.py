#!/usr/bin/env python3
"""Merge agent batch label files into prelabeled JSONL + annotation CSV."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

VALID = frozenset({"positive", "neutral", "negative"})


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument(
        "--batches-dir",
        type=Path,
        default=ROOT / "data" / "processed" / "label_batches",
    )
    p.add_argument(
        "--cleaned",
        type=Path,
        default=ROOT / "data" / "processed" / "reddit_cleaned.jsonl",
    )
    p.add_argument(
        "--output",
        type=Path,
        default=ROOT / "data" / "processed" / "reddit_prelabeled.jsonl",
    )
    p.add_argument(
        "--model-name",
        default="cursor-agent/claude-sonnet",
    )
    p.add_argument(
        "--fill-annotator-a",
        action="store_true",
        help="Also copy labels into annotator_a as provisional gold",
    )
    return p.parse_args()


def load_batch_labels(batches_dir: Path) -> dict[str, dict]:
    labels: dict[str, dict] = {}
    for path in sorted(batches_dir.glob("out_*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            rid = str(rec.get("id", ""))
            label = str(rec.get("label", "")).strip().lower()
            if not rid or label not in VALID:
                continue
            conf = rec.get("confidence", 0.75)
            try:
                conf = float(conf)
            except (TypeError, ValueError):
                conf = 0.75
            labels[rid] = {
                "label": label,
                "confidence": max(0.0, min(1.0, conf)),
            }
    return labels


def main() -> int:
    args = parse_args()
    labels = load_batch_labels(args.batches_dir)
    cleaned = [
        json.loads(l)
        for l in args.cleaned.read_text(encoding="utf-8").splitlines()
        if l.strip()
    ]
    missing = [r["id"] for r in cleaned if str(r["id"]) not in labels]
    print(f"labels={len(labels)} cleaned={len(cleaned)} missing={len(missing)}")
    if missing:
        print("missing sample:", missing[:10])
        return 1

    out_rows = []
    counts: Counter[str] = Counter()
    for r in cleaned:
        lab = labels[str(r["id"])]
        counts[lab["label"]] += 1
        row = {
            **r,
            "label_suggestion": lab["label"],
            "suggestion_confidence": lab["confidence"],
            "suggestion_model": args.model_name,
            "human_label": None,
        }
        if args.fill_annotator_a:
            row["annotator_a"] = lab["label"]
        out_rows.append(row)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as f:
        for row in out_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    print("distribution:", dict(counts))
    print("wrote", args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
