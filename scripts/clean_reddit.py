#!/usr/bin/env python3
"""Clean raw Reddit JSONL for PH-VP-Impeach26 annotation."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from preprocess.clean import run_clean  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Clean Reddit posts/comments (proposal steps 1–6), "
            "drop unusable rows, and near-deduplicate."
        )
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=ROOT / "data" / "raw" / "reddit" / "reddit_posts_comments.jsonl",
        help="Raw JSONL path",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "data" / "processed" / "reddit_cleaned.jsonl",
        help="Cleaned JSONL path",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "data" / "processed" / "clean_manifest.json",
        help="Clean run manifest path",
    )
    parser.add_argument(
        "--jaccard-threshold",
        type=float,
        default=0.85,
        help="Near-duplicate Jaccard threshold (default: 0.85)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.input.exists():
        print(f"Input not found: {args.input}", file=sys.stderr)
        return 1

    stats = run_clean(
        args.input,
        args.output,
        args.manifest,
        jaccard_threshold=args.jaccard_threshold,
    )
    print(
        f"Cleaned {stats.input_total} → {stats.output_total} records "
        f"(dropped {stats.input_total - stats.output_total})"
    )
    if stats.drop_reasons:
        for reason, count in sorted(stats.drop_reasons.items()):
            print(f"  {reason}: {count}")
    print(f"Wrote {args.output}")
    print(f"Manifest {args.manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
