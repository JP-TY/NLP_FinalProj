"""Privacy scrubbing for collected Reddit text."""

from __future__ import annotations

import re

# http(s) URLs and common www. links
_URL_RE = re.compile(
    r"(?i)\b(?:https?://|www\.)[^\s<>\[\]()\"']+",
)

# Email addresses (must run before @handle mention redaction)
_EMAIL_RE = re.compile(
    r"(?i)\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
)

# Reddit /u/name, u/name, and @handle mentions
_USER_MENTION_RE = re.compile(
    r"(?i)(?:/?u/|@)[A-Za-z0-9_-]+",
)

# reddit.com/user/name and reddit.com/u/name paths
_REDDIT_USER_PATH_RE = re.compile(
    r"(?i)\b(?:https?://)?(?:www\.)?reddit\.com/(?:user|u)/[A-Za-z0-9_-]+/?",
)

# Common phone patterns (PH mobile / intl-ish)
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?63|0)?[\s.-]?\d{3}[\s.-]?\d{3}[\s.-]?\d{4}(?!\w)",
)

REDACTED_AUTHOR = "[REDACTED]"
URL_PLACEHOLDER = "[URL]"
MENTION_PLACEHOLDER = "[USER]"
EMAIL_PLACEHOLDER = "[EMAIL]"
PHONE_PLACEHOLDER = "[PHONE]"


def redact_text(text: str | None) -> str:
    """Remove usernames, mentions, emails, phones, and URLs from free text."""
    if not text:
        return ""

    cleaned = _REDDIT_USER_PATH_RE.sub(URL_PLACEHOLDER, text)
    cleaned = _URL_RE.sub(URL_PLACEHOLDER, cleaned)
    cleaned = _EMAIL_RE.sub(EMAIL_PLACEHOLDER, cleaned)
    cleaned = _USER_MENTION_RE.sub(MENTION_PLACEHOLDER, cleaned)
    cleaned = _PHONE_RE.sub(PHONE_PLACEHOLDER, cleaned)
    # Collapse leftover whitespace from removals
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def is_deleted_or_empty(text: str | None) -> bool:
    """Return True if body is missing, deleted, or removed."""
    if text is None:
        return True
    stripped = text.strip()
    if not stripped:
        return True
    lowered = stripped.lower()
    return lowered in {"[deleted]", "[removed]", "deleted", "removed"}
