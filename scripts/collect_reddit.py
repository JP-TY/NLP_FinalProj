#!/usr/bin/env python3
"""CLI entrypoint for PH-VP-Impeach26 Reddit collection."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Allow running without installing the package
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Collect Reddit posts and comments about the Sara Duterte "
            "impeachment proceedings (PH-VP-Impeach26)."
        )
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=ROOT / "config" / "queries.yaml",
        help="Path to queries YAML (default: config/queries.yaml)",
    )
    parser.add_argument(
        "--mode",
        choices=("arctic", "json", "praw"),
        default="arctic",
        help=(
            "arctic = Arctic Shift archive API, no Reddit OAuth (default); "
            "json = public reddit.com *.json (<10 req/min); "
            "praw = official Reddit API (needs client id/secret)"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned searches without calling remote APIs",
    )
    parser.add_argument(
        "--max-submissions",
        type=int,
        default=None,
        help="Stop after processing this many new submissions (smoke tests)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.config.exists():
        print(f"Config not found: {args.config}", file=sys.stderr)
        return 1

    try:
        if args.mode == "arctic":
            from reddit_collector.collect_arctic import collect_arctic

            collect_arctic(
                args.config,
                dry_run=args.dry_run,
                max_submissions=args.max_submissions,
            )
        elif args.mode == "json":
            from reddit_collector.collect_json import collect_public_json
            from reddit_collector.http_json import RedditPublicAccessBlocked

            try:
                collect_public_json(
                    args.config,
                    dry_run=args.dry_run,
                    max_submissions=args.max_submissions,
                )
            except RedditPublicAccessBlocked as exc:
                print(str(exc), file=sys.stderr)
                return 2
        else:
            from reddit_collector.collect import collect

            collect(
                args.config,
                dry_run=args.dry_run,
                max_submissions=args.max_submissions,
            )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
