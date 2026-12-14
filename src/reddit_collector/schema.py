"""Record builders for Reddit submissions and comments."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .redact import REDACTED_AUTHOR, is_deleted_or_empty, redact_text


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _permalink_path(permalink: str | None) -> str:
    if not permalink:
        return ""
    if permalink.startswith("http"):
        parts = permalink.split("reddit.com", 1)
        return parts[-1] if len(parts) == 2 else permalink
    return permalink if permalink.startswith("/") else f"/{permalink}"


def _subreddit_name(obj: Any) -> str:
    sub = _get(obj, "subreddit", "")
    return str(sub)


def submission_to_record(
    submission: Any,
    *,
    query_matched: str,
) -> dict[str, Any] | None:
    """Convert a PRAW Submission or listing JSON `data` dict into a record."""
    # Public JSON listings nest fields under data; accept either shape
    if isinstance(submission, dict) and "data" in submission and "id" not in submission:
        submission = submission["data"]

    title = _get(submission, "title") or ""
    selftext = _get(submission, "selftext") or ""
    if selftext and not is_deleted_or_empty(selftext):
        combined = f"{title}\n\n{selftext}".strip()
    else:
        combined = title.strip()

    if is_deleted_or_empty(combined):
        return None

    thread_id = _get(submission, "id")
    if not thread_id:
        return None

    return {
        "id": thread_id,
        "platform": "reddit",
        "record_type": "submission",
        "thread_id": thread_id,
        "parent_id": None,
        "created_utc": int(_get(submission, "created_utc") or 0),
        "subreddit": _subreddit_name(submission),
        "score": int(_get(submission, "score") or 0),
        "text": redact_text(combined),
        "permalink": _permalink_path(_get(submission, "permalink") or ""),
        "query_matched": query_matched,
        "collected_at": _now_iso(),
        "author": REDACTED_AUTHOR,
    }


def comment_to_record(
    comment: Any,
    *,
    thread_id: str,
    query_matched: str,
) -> dict[str, Any] | None:
    """Convert a PRAW Comment or comment JSON `data` dict into a record."""
    if isinstance(comment, dict) and "data" in comment and "id" not in comment:
        comment = comment["data"]

    body = _get(comment, "body")
    if is_deleted_or_empty(body):
        return None

    comment_id = _get(comment, "id")
    if not comment_id:
        return None

    return {
        "id": comment_id,
        "platform": "reddit",
        "record_type": "comment",
        "thread_id": thread_id,
        "parent_id": _get(comment, "parent_id"),
        "created_utc": int(_get(comment, "created_utc") or 0),
        "subreddit": _subreddit_name(comment),
        "score": int(_get(comment, "score") or 0),
        "text": redact_text(body),
        "permalink": _permalink_path(_get(comment, "permalink") or ""),
        "query_matched": query_matched,
        "collected_at": _now_iso(),
        "author": REDACTED_AUTHOR,
    }
