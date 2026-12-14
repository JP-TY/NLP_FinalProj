"""Unit tests for preprocess.clean (no live Ollama)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from preprocess.clean import (  # noqa: E402
    clean_corpus,
    clean_text,
    demojize_text,
    jaccard_similarity,
    normalize_affix_hyphens,
    normalize_whitespace,
    reduce_elongation,
    strip_reddit_noise,
    token_set,
)


def test_reduce_elongation():
    assert reduce_elongation("grabbbeee") == "grabbee"
    assert reduce_elongation("soooobra") == "soobra"
    assert reduce_elongation("hello") == "hello"
    # Digits and punctuation must stay intact
    assert reduce_elongation("Around 1000 people") == "Around 1000 people"
    assert reduce_elongation("2000 votes!!!!") == "2000 votes!!!!"
    assert reduce_elongation("111 senators") == "111 senators"


def test_demojize():
    out = demojize_text("Angry 😡")
    assert ":angry" in out.lower() or "rage" in out.lower() or "face" in out.lower()
    assert "😡" not in out


def test_strip_reddit_noise():
    text = "See ![gif](giphy|abc) and [link](https://example.com) &nbsp; done"
    out = strip_reddit_noise(text)
    assert "![gif]" not in out
    assert "giphy" not in out
    assert "link" in out
    assert "&nbsp;" not in out


def test_megathread_does_not_drop_normal_multi_link_posts():
    records = [
        {
            "id": "news1",
            "record_type": "submission",
            "thread_id": "news1",
            "parent_id": None,
            "score": 5,
            "subreddit": "Philippines",
            "text": (
                "This week the senate held hearings. Sources: "
                "[a](https://a.example) [b](https://b.example) [c](https://c.example)"
            ),
            "created_utc": 1,
        }
    ]
    cleaned, stats = clean_corpus(records)
    assert any(r["id"] == "news1" for r in cleaned)
    assert stats.drop_reasons.get("megathread_boilerplate", 0) == 0


def test_normalize_whitespace_and_quotes():
    out = normalize_whitespace("hello\u2019s   world\n\n\n\nnext")
    assert out == "hello's world\n\nnext"


def test_affix_hyphens():
    assert normalize_affix_hyphens("nag - impeach siya") == "nag-impeach siya"
    assert "i-convict" in normalize_affix_hyphens("i - convict")
    assert "pag-resign" in normalize_affix_hyphens("pag-resign")
    # Do not rewrite ordinary English
    assert "i-think" not in normalize_affix_hyphens("I - think this impeachment")
    assert "in-the" not in normalize_affix_hyphens("in - the senate today now")


def test_clean_text_pipeline():
    raw = "Sooo 😡 ![gif](giphy|x) nag - impeach   &nbsp;"
    cleaned = clean_text(raw)
    assert "😡" not in cleaned
    assert "![gif]" not in cleaned
    assert "&nbsp;" not in cleaned
    assert "nag-impeach" in cleaned.lower() or "nag-impeach" in cleaned
    assert "soo" in cleaned.lower()


def test_jaccard_and_token_set():
    a = token_set("the quick brown fox")
    b = token_set("the quick brown dog")
    sim = jaccard_similarity(a, b)
    assert 0.5 < sim < 0.9
    assert jaccard_similarity(a, a) == 1.0
    assert jaccard_similarity(set(), {"a"}) == 0.0


def test_clean_corpus_drops_short_and_dedupes():
    records = [
        {
            "id": "1",
            "record_type": "comment",
            "thread_id": "t1",
            "parent_id": None,
            "score": 10,
            "subreddit": "Philippines",
            "text": "This trial is a complete circus and everyone should be angry about it",
            "created_utc": 1,
        },
        {
            "id": "2",
            "record_type": "comment",
            "thread_id": "t1",
            "parent_id": None,
            "score": 1,
            "subreddit": "Philippines",
            # Near-duplicate of id 1 (high Jaccard)
            "text": "This trial is a complete circus and everyone should be angry about that",
            "created_utc": 2,
        },
        {
            "id": "3",
            "record_type": "comment",
            "thread_id": "t1",
            "parent_id": None,
            "score": 1,
            "subreddit": "Philippines",
            "text": "ok",
            "created_utc": 3,
        },
        {
            "id": "4",
            "record_type": "submission",
            "thread_id": "t2",
            "parent_id": None,
            "score": 5,
            "subreddit": "Philippines",
            "text": (
                "[Megathread] Impeachment Trial\n"
                "List of Archived Megathreads\n"
                "Only major news coming out of the impeachment trial"
            ),
            "created_utc": 4,
        },
    ]
    cleaned, stats = clean_corpus(records, jaccard_threshold=0.85)
    ids = {r["id"] for r in cleaned}
    assert "1" in ids  # higher score kept
    assert "2" not in ids  # near-dup dropped
    assert "3" not in ids  # too short
    assert "4" not in ids  # megathread boilerplate
    assert stats.drop_reasons["too_short"] >= 1
    assert stats.drop_reasons["near_duplicate"] >= 1
    assert stats.drop_reasons["megathread_boilerplate"] >= 1
    assert "text_clean" in cleaned[0]
    assert "text_raw" in cleaned[0]


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-v"]))
