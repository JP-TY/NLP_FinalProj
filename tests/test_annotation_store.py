"""Tests for annotation CSV store."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from annotation_ui.store import FIELDNAMES, AnnotationStore  # noqa: E402


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in FIELDNAMES})


def test_set_label_and_stats(tmp_path: Path):
    csv_path = tmp_path / "ann.csv"
    _write_csv(
        csv_path,
        [
            {
                "id": "1",
                "thread_id": "t",
                "record_type": "comment",
                "subreddit": "Philippines",
                "score": "1",
                "text_clean": "great hearing today",
            },
            {
                "id": "2",
                "thread_id": "t",
                "record_type": "comment",
                "subreddit": "Philippines",
                "score": "2",
                "text_clean": "this is awful",
            },
        ],
    )
    store = AnnotationStore(csv_path)
    store.set_label("1", role="a", label="positive")
    store.set_label("1", role="b", label="neutral")
    store.set_label("2", role="a", label="negative")

    stats = store.stats()
    assert stats["annotator_a_done"] == 2
    assert stats["annotator_b_done"] == 1
    assert stats["disagreements"] == 1

    reloaded = AnnotationStore(csv_path)
    assert reloaded.get("1")["annotator_a"] == "positive"
    assert reloaded.get("1")["annotator_b"] == "neutral"


def test_unlabeled_queue_skips_labeled(tmp_path: Path):
    csv_path = tmp_path / "ann.csv"
    _write_csv(
        csv_path,
        [
            {"id": "1", "text_clean": "a", "annotator_a": "positive"},
            {"id": "2", "text_clean": "b"},
        ],
    )
    store = AnnotationStore(csv_path)
    ids = store.list_ids(role="a", filter_name="unlabeled")
    assert ids == ["2"]
