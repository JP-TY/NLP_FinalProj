"""Offline unit tests for public JSON parsing (no live Reddit calls)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from reddit_collector.collect_json import _iter_comment_nodes  # noqa: E402
from reddit_collector.schema import comment_to_record, submission_to_record  # noqa: E402


SAMPLE_POST = {
    "id": "abc123",
    "title": "Sara Duterte impeachment update",
    "selftext": "See https://example.com and u/someone",
    "created_utc": 1700000000,
    "subreddit": "Philippines",
    "score": 42,
    "permalink": "/r/Philippines/comments/abc123/title/",
}

SAMPLE_TREE = {
    "kind": "Listing",
    "data": {
        "children": [
            {
                "kind": "t1",
                "data": {
                    "id": "c1",
                    "body": "Grabe ang trial https://x.com/a",
                    "parent_id": "t3_abc123",
                    "created_utc": 1700000100,
                    "subreddit": "Philippines",
                    "score": 3,
                    "permalink": "/r/Philippines/comments/abc123/title/c1/",
                    "replies": {
                        "kind": "Listing",
                        "data": {
                            "children": [
                                {
                                    "kind": "t1",
                                    "data": {
                                        "id": "c2",
                                        "body": "Agree @handle",
                                        "parent_id": "t1_c1",
                                        "created_utc": 1700000200,
                                        "subreddit": "Philippines",
                                        "score": 1,
                                        "permalink": "/r/Philippines/comments/abc123/title/c2/",
                                        "replies": "",
                                    },
                                },
                                {"kind": "more", "data": {"count": 2, "children": ["x"]}},
                            ]
                        },
                    },
                },
            }
        ]
    },
}


def test_submission_redaction() -> None:
    rec = submission_to_record(SAMPLE_POST, query_matched="test")
    assert rec is not None
    assert rec["thread_id"] == "abc123"
    assert "[URL]" in rec["text"]
    assert "[USER]" in rec["text"]
    assert rec["author"] == "[REDACTED]"


def test_comment_tree_flatten_and_redact() -> None:
    comments = list(_iter_comment_nodes(SAMPLE_TREE))
    assert [c["id"] for c in comments] == ["c1", "c2"]
    c1 = comment_to_record(comments[0], thread_id="abc123", query_matched="test")
    c2 = comment_to_record(comments[1], thread_id="abc123", query_matched="test")
    assert c1 is not None and "[URL]" in c1["text"]
    assert c2 is not None and "[USER]" in c2["text"]
    assert c2["parent_id"] == "t1_c1"


if __name__ == "__main__":
    test_submission_redaction()
    test_comment_tree_flatten_and_redact()
    print("ok")
