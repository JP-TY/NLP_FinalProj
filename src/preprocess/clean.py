"""Proposal preprocessing steps 1–6 for PH-VP-Impeach26 Reddit text."""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import emoji

# Allow importing redact without installing the package
_SRC = Path(__file__).resolve().parents[1]
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from reddit_collector.redact import is_deleted_or_empty, redact_text  # noqa: E402

# Reddit markdown / HTML noise
_GIF_MD_RE = re.compile(r"!\[gif\]\([^)]*\)", re.IGNORECASE)
_IMG_MD_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_NBSP_RE = re.compile(r"&nbsp;|&#160;|&amp;nbsp;", re.IGNORECASE)
_HTML_ENTITY_RE = re.compile(r"&[a-zA-Z]+;|&#\d+;")
_PLACEHOLDER_ONLY_RE = re.compile(
    r"^(?:\[URL\]|\[USER\]|\[EMAIL\]|\[PHONE\]|\[REDACTED\]|\s)+$",
    re.IGNORECASE,
)
_EMOJI_TOKEN_RE = re.compile(r":[a-zA-Z0-9_+\-]+:")
# Collapse runs of the same letter longer than 2 (proposal step 4).
# Letters only — never digits/punctuation (so 1000 stays 1000).
_ELONGATION_RE = re.compile(r"([A-Za-z])\1{2,}")
# Longer Philippine verbal affixes (safe; avoid short English false positives)
_LONG_AFFIX_HYPHEN_RE = re.compile(
    r"\b("
    r"nakipag|naka|naki|pina|pinag|ipag|isin|nag|pag|mag"
    r")\s*-\s*([A-Za-zÀ-ÿ]+)\b",
    re.IGNORECASE,
)
# Short affixes only when joining known political / verbal stems
_SHORT_AFFIX_STEMS = (
    "impeach",
    "convict",
    "resign",
    "target",
    "defend",
    "accuse",
    "testify",
    "abandon",
    "attend",
    "support",
    "oppose",
)
_SHORT_AFFIX_HYPHEN_RE = re.compile(
    r"\b(i|gi|ka|ma|pa|in|um|na|ni|mga)\s*-\s*("
    + "|".join(_SHORT_AFFIX_STEMS)
    + r")\b",
    re.IGNORECASE,
)
# Smart quotes / dashes → ASCII (proposal step 6)
_UNICODE_MAP = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u00a0": " ",
        "\u200b": "",
        "\ufeff": "",
    }
)
_WHITESPACE_RE = re.compile(r"[ \t]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")

# Megathread boilerplate heuristics (submissions only)
_MEGATHREAD_MARKERS = (
    "[megathread]",
    "archived megathreads",
    "list of archived megathreads",
    "only major news coming out of the impeachment",
)


@dataclass
class CleanStats:
    input_total: int = 0
    output_total: int = 0
    drop_reasons: Counter[str] = field(default_factory=Counter)

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_total": self.input_total,
            "output_total": self.output_total,
            "dropped": self.input_total - self.output_total,
            "drop_reasons": dict(self.drop_reasons),
        }


def normalize_whitespace(text: str) -> str:
    text = text.translate(_UNICODE_MAP)
    text = _WHITESPACE_RE.sub(" ", text)
    text = _MULTI_NEWLINE_RE.sub("\n\n", text)
    return text.strip()


def strip_reddit_noise(text: str) -> str:
    """Remove gif/image markdown, convert links to link text, drop HTML entities."""
    text = _GIF_MD_RE.sub(" ", text)
    text = _IMG_MD_RE.sub(" ", text)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _NBSP_RE.sub(" ", text)
    text = _HTML_ENTITY_RE.sub(" ", text)
    return text


def demojize_text(text: str) -> str:
    return emoji.demojize(text, language="en")


def reduce_elongation(text: str) -> str:
    """Compress runs of 3+ identical characters to 2 (e.g. grabbbeee → grabbee)."""
    return _ELONGATION_RE.sub(r"\1\1", text)


def normalize_affix_hyphens(text: str) -> str:
    """Standardize Taglish/Bislish affix hyphenation: 'nag - impeach' → 'nag-impeach'."""

    def _join(match: re.Match[str]) -> str:
        return f"{match.group(1).lower()}-{match.group(2)}"

    text = _LONG_AFFIX_HYPHEN_RE.sub(_join, text)
    text = _SHORT_AFFIX_HYPHEN_RE.sub(_join, text)
    return text


def clean_text(text: str | None) -> str:
    """Apply proposal cleaning steps 1–6 to a single string."""
    if not text:
        return ""
    cleaned = redact_text(text)
    cleaned = strip_reddit_noise(cleaned)
    cleaned = demojize_text(cleaned)
    cleaned = reduce_elongation(cleaned)
    cleaned = normalize_affix_hyphens(cleaned)
    cleaned = normalize_whitespace(cleaned)
    return cleaned


def token_set(text: str) -> set[str]:
    """Lowercased alphanumeric tokens for Jaccard similarity."""
    return set(re.findall(r"[a-z0-9_]+", text.lower()))


def jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    intersection = len(a & b)
    union = len(a | b)
    return intersection / union if union else 0.0


def _is_placeholder_only(text: str) -> bool:
    if not text.strip():
        return True
    if _PLACEHOLDER_ONLY_RE.match(text):
        return True
    # Strip known placeholders and see if anything lexical remains
    stripped = re.sub(
        r"\[(?:URL|USER|EMAIL|PHONE|REDACTED)\]",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    return not stripped.strip()


def _has_emoji_token(text: str) -> bool:
    return bool(_EMOJI_TOKEN_RE.search(text))


def _is_too_short(text: str, min_tokens: int = 3) -> bool:
    tokens = token_set(text)
    if len(tokens) >= min_tokens:
        return False
    # Keep short texts that still carry emoji affective signal
    if _has_emoji_token(text) and len(text.strip()) >= 2:
        return False
    return True


def _is_megathread_boilerplate(record: dict[str, Any], text: str) -> bool:
    if record.get("record_type") != "submission":
        return False
    lowered = text.lower()
    return any(marker in lowered for marker in _MEGATHREAD_MARKERS)


def _drop_reason(record: dict[str, Any], text_clean: str) -> str | None:
    raw = record.get("text")
    if is_deleted_or_empty(raw) or is_deleted_or_empty(text_clean):
        return "empty_or_deleted"
    if _is_placeholder_only(text_clean):
        return "placeholder_only"
    if _is_megathread_boilerplate(record, text_clean):
        return "megathread_boilerplate"
    if _is_too_short(text_clean):
        return "too_short"
    return None


def _dedupe_keep_indices(
    records: list[dict[str, Any]],
    threshold: float = 0.85,
) -> tuple[list[int], int]:
    """
    Greedy near-duplicate filter by token Jaccard.

    Prefer higher score, then earlier index. Returns keep indices and drop count.
    """
    # Sort candidates: higher score first, then original order
    order = sorted(
        range(len(records)),
        key=lambda i: (-int(records[i].get("score") or 0), i),
    )
    kept: list[int] = []
    kept_sets: list[set[str]] = []
    dropped = 0

    for i in order:
        tokens = token_set(records[i]["text_clean"])
        is_dup = False
        for prev in kept_sets:
            if jaccard_similarity(tokens, prev) >= threshold:
                is_dup = True
                break
        if is_dup:
            dropped += 1
            continue
        kept.append(i)
        kept_sets.append(tokens)

    # Restore original chronological / file order among kept
    kept.sort()
    return kept, dropped


def clean_record(record: dict[str, Any]) -> dict[str, Any] | None:
    """Clean one raw record. Returns None if it should be dropped (caller tracks reason)."""
    text_raw = record.get("text") or ""
    text_cleaned = clean_text(text_raw)
    reason = _drop_reason(record, text_cleaned)
    if reason:
        return None

    return {
        "id": record.get("id"),
        "platform": record.get("platform", "reddit"),
        "record_type": record.get("record_type"),
        "thread_id": record.get("thread_id"),
        "parent_id": record.get("parent_id"),
        "created_utc": record.get("created_utc"),
        "subreddit": record.get("subreddit"),
        "score": record.get("score"),
        "permalink": record.get("permalink"),
        "query_matched": record.get("query_matched"),
        "text_raw": text_raw,
        "text_clean": text_cleaned,
    }


def clean_corpus(
    records: list[dict[str, Any]],
    *,
    jaccard_threshold: float = 0.85,
) -> tuple[list[dict[str, Any]], CleanStats]:
    """Clean, filter, and deduplicate a list of raw Reddit records."""
    stats = CleanStats(input_total=len(records))
    candidates: list[dict[str, Any]] = []

    for record in records:
        text_raw = record.get("text") or ""
        text_cleaned = clean_text(text_raw)
        reason = _drop_reason(record, text_cleaned)
        if reason:
            stats.drop_reasons[reason] += 1
            continue
        candidates.append(
            {
                "id": record.get("id"),
                "platform": record.get("platform", "reddit"),
                "record_type": record.get("record_type"),
                "thread_id": record.get("thread_id"),
                "parent_id": record.get("parent_id"),
                "created_utc": record.get("created_utc"),
                "subreddit": record.get("subreddit"),
                "score": record.get("score"),
                "permalink": record.get("permalink"),
                "query_matched": record.get("query_matched"),
                "text_raw": text_raw,
                "text_clean": text_cleaned,
            }
        )

    keep_idx, n_dup = _dedupe_keep_indices(candidates, threshold=jaccard_threshold)
    if n_dup:
        stats.drop_reasons["near_duplicate"] += n_dup

    cleaned = [candidates[i] for i in keep_idx]
    stats.output_total = len(cleaned)
    return cleaned, stats


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            records.append(json.loads(line))
    return records


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_clean(
    input_path: Path,
    output_path: Path,
    manifest_path: Path,
    *,
    jaccard_threshold: float = 0.85,
) -> CleanStats:
    records = load_jsonl(input_path)
    cleaned, stats = clean_corpus(records, jaccard_threshold=jaccard_threshold)
    write_jsonl(output_path, cleaned)

    manifest = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "input_path": str(input_path),
        "output_path": str(output_path),
        "jaccard_threshold": jaccard_threshold,
        **stats.to_dict(),
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return stats
