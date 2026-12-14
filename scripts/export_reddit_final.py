#!/usr/bin/env python3
"""Export Reddit final tone labels from filled annotator_a (ML/agent pass).

Does not wait on annotator_b. The final column is simply ``label`` (no
label_source / annotator_* / final_label duplicates). Source of the value is
annotator_a on the annotation sheet; record body/metadata come from
reddit_prelabeled.jsonl when available.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VALID = frozenset({"positive", "neutral", "negative"})

# Flat CSV for inspection / sheets
CSV_FIELDS = [
    "id",
    "thread_id",
    "record_type",
    "subreddit",
    "score",
    "text_clean",
    "label",
    "label_suggestion",
    "suggestion_confidence",
    "suggestion_model",
    "platform",
]

# Full JSONL record (clean final schema)
JSONL_FIELDS = [
    "id",
    "platform",
    "record_type",
    "thread_id",
    "parent_id",
    "created_utc",
    "subreddit",
    "score",
    "permalink",
    "query_matched",
    "text_raw",
    "text_clean",
    "label_suggestion",
    "suggestion_confidence",
    "suggestion_model",
    "label",
]

LAYA_FIELDS = ["text", "label", "thread_id", "id"]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--annotation-csv",
        type=Path,
        default=ROOT / "data" / "annotation" / "reddit_for_annotation.csv",
    )
    p.add_argument(
        "--prelabeled",
        type=Path,
        default=ROOT / "data" / "processed" / "reddit_prelabeled.jsonl",
    )
    p.add_argument(
        "--out-jsonl",
        type=Path,
        default=ROOT / "data" / "processed" / "reddit_final.jsonl",
    )
    p.add_argument(
        "--out-csv",
        type=Path,
        default=ROOT / "data" / "annotation" / "reddit_final.csv",
    )
    p.add_argument(
        "--out-laya-csv",
        type=Path,
        default=ROOT / "data" / "annotation" / "reddit_final_laya.csv",
        help="Simple text/label/thread_id/id CSV for Laya prepare_splits",
    )
    return p.parse_args(argv)


def load_jsonl(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    by_id: dict[str, dict] = {}
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            rid = rec.get("id")
            if rid is not None:
                by_id[str(rid)] = rec
    return by_id


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.annotation_csv.exists():
        print(f"missing annotation CSV: {args.annotation_csv}", file=sys.stderr)
        return 1

    pre = load_jsonl(args.prelabeled)
    final_rows: list[dict] = []
    skipped = 0
    with args.annotation_csv.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            rid = (row.get("id") or "").strip()
            label = (row.get("annotator_a") or "").strip()
            if not rid or label not in VALID:
                skipped += 1
                continue
            base = dict(pre.get(rid) or {})
            text = (
                (row.get("text_clean") or "").strip()
                or str(base.get("text_clean") or base.get("text_raw") or "").strip()
            )
            if not text:
                skipped += 1
                continue
            out = {
                "id": rid,
                "platform": base.get("platform") or "reddit",
                "record_type": row.get("record_type") or base.get("record_type") or "",
                "thread_id": row.get("thread_id") or base.get("thread_id") or "",
                "parent_id": base.get("parent_id"),
                "created_utc": base.get("created_utc"),
                "subreddit": row.get("subreddit") or base.get("subreddit") or "",
                "score": row.get("score")
                if row.get("score") not in (None, "")
                else base.get("score"),
                "permalink": base.get("permalink") or "",
                "query_matched": base.get("query_matched") or "",
                "text_raw": base.get("text_raw") or text,
                "text_clean": text,
                "label_suggestion": row.get("label_suggestion")
                or base.get("label_suggestion")
                or "",
                "suggestion_confidence": row.get("suggestion_confidence")
                or base.get("suggestion_confidence")
                or "",
                "suggestion_model": row.get("suggestion_model")
                or base.get("suggestion_model")
                or "",
                "label": label,
            }
            final_rows.append(out)

    args.out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    args.out_csv.parent.mkdir(parents=True, exist_ok=True)
    args.out_laya_csv.parent.mkdir(parents=True, exist_ok=True)

    with args.out_jsonl.open("w", encoding="utf-8") as f:
        for rec in final_rows:
            f.write(
                json.dumps(
                    {k: rec.get(k) for k in JSONL_FIELDS},
                    ensure_ascii=False,
                )
                + "\n"
            )

    with args.out_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for rec in final_rows:
            writer.writerow(
                {k: rec.get(k, "") if rec.get(k) is not None else "" for k in CSV_FIELDS}
            )

    with args.out_laya_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=LAYA_FIELDS)
        writer.writeheader()
        for rec in final_rows:
            writer.writerow(
                {
                    "text": rec["text_clean"],
                    "label": rec["label"],
                    "thread_id": rec["thread_id"],
                    "id": rec["id"],
                }
            )

    counts = Counter(r["label"] for r in final_rows)
    print(f"wrote {len(final_rows)} rows (skipped {skipped})")
    print(f"  labels: {dict(counts)}")
    print(f"  JSONL fields: {JSONL_FIELDS}")
    print(f"  CSV fields:   {CSV_FIELDS}")
    print(f"  JSONL: {args.out_jsonl}")
    print(f"  CSV:   {args.out_csv}")
    print(f"  Laya:  {args.out_laya_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
