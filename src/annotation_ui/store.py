"""CSV-backed annotation store."""

from __future__ import annotations

import csv
import threading
from pathlib import Path
from typing import Any

VALID_LABELS = frozenset({"positive", "neutral", "negative"})
ROLE_FIELDS = {
    "a": "annotator_a",
    "b": "annotator_b",
    "adjudicator": "adjudicated_label",
}
FIELDNAMES = [
    "id",
    "thread_id",
    "record_type",
    "subreddit",
    "score",
    "text_clean",
    "label_suggestion",
    "suggestion_confidence",
    "suggestion_model",
    "annotator_a",
    "annotator_b",
    "adjudicated_label",
]


class AnnotationStore:
    def __init__(self, csv_path: Path) -> None:
        self.csv_path = csv_path
        self._lock = threading.Lock()
        self.rows: list[dict[str, str]] = []
        self._by_id: dict[str, dict[str, str]] = {}
        self.reload()

    def reload(self) -> None:
        if not self.csv_path.exists():
            raise FileNotFoundError(f"Annotation CSV not found: {self.csv_path}")
        with self.csv_path.open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            rows = []
            for raw in reader:
                row = {k: (raw.get(k) or "") for k in FIELDNAMES}
                rows.append(row)
        self.rows = rows
        self._by_id = {r["id"]: r for r in rows if r.get("id")}

    def _save_unlocked(self) -> None:
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.csv_path.with_suffix(self.csv_path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDNAMES, extrasaction="ignore")
            writer.writeheader()
            for row in self.rows:
                writer.writerow({k: row.get(k, "") for k in FIELDNAMES})
        tmp.replace(self.csv_path)

    def stats(self) -> dict[str, Any]:
        total = len(self.rows)
        a_done = sum(1 for r in self.rows if r.get("annotator_a") in VALID_LABELS)
        b_done = sum(1 for r in self.rows if r.get("annotator_b") in VALID_LABELS)
        both = sum(
            1
            for r in self.rows
            if r.get("annotator_a") in VALID_LABELS
            and r.get("annotator_b") in VALID_LABELS
        )
        disagree = sum(
            1
            for r in self.rows
            if r.get("annotator_a") in VALID_LABELS
            and r.get("annotator_b") in VALID_LABELS
            and r["annotator_a"] != r["annotator_b"]
        )
        adjudicated = sum(
            1 for r in self.rows if r.get("adjudicated_label") in VALID_LABELS
        )
        pending_adjudication = sum(
            1
            for r in self.rows
            if r.get("annotator_a") in VALID_LABELS
            and r.get("annotator_b") in VALID_LABELS
            and r["annotator_a"] != r["annotator_b"]
            and r.get("adjudicated_label") not in VALID_LABELS
        )
        return {
            "total": total,
            "annotator_a_done": a_done,
            "annotator_b_done": b_done,
            "both_labeled": both,
            "disagreements": disagree,
            "adjudicated": adjudicated,
            "pending_a": total - a_done,
            "pending_b": total - b_done,
            "pending_adjudication": pending_adjudication,
        }

    def _matches_filter(
        self,
        row: dict[str, str],
        *,
        role: str,
        filter_name: str,
    ) -> bool:
        field = ROLE_FIELDS[role]
        a = row.get("annotator_a", "")
        b = row.get("annotator_b", "")
        adj = row.get("adjudicated_label", "")

        if filter_name == "all":
            return True
        if filter_name == "unlabeled":
            return row.get(field, "") not in VALID_LABELS
        if filter_name == "labeled":
            return row.get(field, "") in VALID_LABELS
        if filter_name == "disagreements":
            return (
                a in VALID_LABELS
                and b in VALID_LABELS
                and a != b
                and (role != "adjudicator" or adj not in VALID_LABELS)
            )
        return True

    def list_ids(
        self,
        *,
        role: str,
        filter_name: str = "unlabeled",
    ) -> list[str]:
        if role not in ROLE_FIELDS:
            raise ValueError(f"Invalid role: {role}")
        return [
            r["id"]
            for r in self.rows
            if r.get("id") and self._matches_filter(r, role=role, filter_name=filter_name)
        ]

    def get(self, record_id: str) -> dict[str, Any] | None:
        row = self._by_id.get(record_id)
        if not row:
            return None
        return dict(row)

    def set_label(
        self,
        record_id: str,
        *,
        role: str,
        label: str | None,
    ) -> dict[str, Any]:
        if role not in ROLE_FIELDS:
            raise ValueError(f"Invalid role: {role}")
        if label is not None and label not in VALID_LABELS:
            raise ValueError(f"Invalid label: {label}")

        with self._lock:
            row = self._by_id.get(record_id)
            if not row:
                raise KeyError(record_id)
            field = ROLE_FIELDS[role]
            row[field] = label or ""
            self._save_unlocked()
            return dict(row)

    def next_id(
        self,
        current_id: str | None,
        *,
        role: str,
        filter_name: str,
        direction: int = 1,
    ) -> str | None:
        ids = self.list_ids(role=role, filter_name=filter_name)
        if not ids:
            return None
        if current_id is None or current_id not in ids:
            return ids[0]
        idx = ids.index(current_id)
        nxt = idx + direction
        if nxt < 0 or nxt >= len(ids):
            return None
        return ids[nxt]

    def queue_position(
        self,
        record_id: str,
        *,
        role: str,
        filter_name: str,
    ) -> dict[str, int]:
        ids = self.list_ids(role=role, filter_name=filter_name)
        if record_id not in ids:
            return {"index": 0, "total": len(ids)}
        return {"index": ids.index(record_id) + 1, "total": len(ids)}
