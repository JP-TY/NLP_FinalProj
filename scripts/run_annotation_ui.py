#!/usr/bin/env python3
"""Launch the local PH-VP-Impeach26 annotation UI."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from annotation_ui.app import create_app  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Local browser UI for dual sentiment annotation."
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=ROOT / "data" / "annotation" / "reddit_for_annotation.csv",
        help="Annotation CSV path",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Flask debug reload (local only)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.csv.exists():
        print(f"CSV not found: {args.csv}", file=sys.stderr)
        print("Run: .venv/bin/python scripts/export_annotation.py", file=sys.stderr)
        return 1

    app = create_app(args.csv)
    print(f"Annotating {args.csv}")
    print(f"Open http://{args.host}:{args.port}")
    print("Labels save to the CSV on every click / keypress.")
    app.run(host=args.host, port=args.port, debug=args.debug)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
