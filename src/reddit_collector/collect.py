"""Search Reddit, expand comment trees, redact, and write JSONL."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from tqdm import tqdm

from .schema import comment_to_record, submission_to_record


@dataclass
class CollectorStats:
    submissions_written: int = 0
    comments_written: int = 0
    submissions_skipped: int = 0
    comments_skipped: int = 0
    queries_run: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def total_written(self) -> int:
        return self.submissions_written + self.comments_written


def load_config(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _load_seen_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, list):
        return set(data)
    if isinstance(data, dict):
        return set(data.get("submission_ids", []))
    return set()


def _save_seen_ids(path: Path, seen: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "submission_ids": sorted(seen),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)


def _append_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    if not records:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def _write_manifest(
    path: Path,
    *,
    config: dict[str, Any],
    stats: CollectorStats,
    started_at: str,
    finished_at: str,
    dry_run: bool,
    max_submissions: int | None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest = {
        "started_at": started_at,
        "finished_at": finished_at,
        "dry_run": dry_run,
        "max_submissions": max_submissions,
        "subreddits": config.get("subreddits", []),
        "queries": config.get("queries", []),
        "search": config.get("search", {}),
        "collection": config.get("collection", {}),
        "stats": {
            "submissions_written": stats.submissions_written,
            "comments_written": stats.comments_written,
            "total_written": stats.total_written,
            "submissions_skipped": stats.submissions_skipped,
            "comments_skipped": stats.comments_skipped,
            "queries_run": stats.queries_run,
            "errors": stats.errors,
        },
    }
    with path.open("w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)


def collect(
    config_path: Path,
    *,
    dry_run: bool = False,
    max_submissions: int | None = None,
) -> CollectorStats:
    """Run the Reddit collection pipeline."""
    config = load_config(config_path)
    search_cfg = config.get("search", {})
    collection_cfg = config.get("collection", {})
    output_cfg = config.get("output", {})

    out_dir = Path(output_cfg.get("dir", "data/raw/reddit"))
    jsonl_path = out_dir / output_cfg.get(
        "jsonl_name", "reddit_posts_comments.jsonl"
    )
    seen_path = out_dir / output_cfg.get("seen_ids_name", "seen_ids.json")
    manifest_path = out_dir / output_cfg.get(
        "manifest_name", "run_manifest.json"
    )

    target_records = int(collection_cfg.get("target_records", 3000))
    sleep_between = float(collection_cfg.get("sleep_between_submissions", 0.5))
    replace_more_limit = collection_cfg.get("replace_more_limit", None)
    ratelimit_seconds = int(collection_cfg.get("ratelimit_seconds", 60))

    sort = search_cfg.get("sort", "new")
    time_filter = search_cfg.get("time_filter", "year")
    limit_per_query = int(search_cfg.get("limit_per_query", 100))

    subreddits: list[str] = list(config.get("subreddits", []))
    queries: list[str] = list(config.get("queries", []))
    if not subreddits or not queries:
        raise ValueError("config must define non-empty subreddits and queries")

    started_at = datetime.now(timezone.utc).isoformat()
    stats = CollectorStats()
    seen_submission_ids = _load_seen_ids(seen_path)
    # Also dedupe record ids within this process
    written_record_ids: set[str] = set()

    multi = "+".join(dict.fromkeys(subreddits))  # preserve order, unique

    if dry_run:
        print(
            f"[dry-run] Would search multi-subreddit r/{multi} "
            f"with {len(queries)} quer(ies); "
            f"limit_per_query={limit_per_query}, "
            f"max_submissions={max_submissions}, "
            f"target_records={target_records}"
        )
        for query in queries:
            print(f"  query :: {query}")
        finished_at = datetime.now(timezone.utc).isoformat()
        _write_manifest(
            manifest_path,
            config=config,
            stats=stats,
            started_at=started_at,
            finished_at=finished_at,
            dry_run=True,
            max_submissions=max_submissions,
        )
        return stats

    from .client import load_reddit_client

    reddit = load_reddit_client(ratelimit_seconds=ratelimit_seconds)
    subreddit = reddit.subreddit(multi)

    submissions_processed = 0
    pbar = tqdm(desc="submissions", unit="post")

    try:
        for query in queries:
            if max_submissions is not None and submissions_processed >= max_submissions:
                break
            if stats.total_written >= target_records:
                break

            stats.queries_run += 1
            try:
                results = subreddit.search(
                    query,
                    sort=sort,
                    time_filter=time_filter,
                    limit=limit_per_query,
                )
            except Exception as exc:  # noqa: BLE001 — continue other queries
                stats.errors.append(f"search failed [{query}]: {exc}")
                continue

            for submission in results:
                if (
                    max_submissions is not None
                    and submissions_processed >= max_submissions
                ):
                    break
                if stats.total_written >= target_records:
                    break

                if submission.id in seen_submission_ids:
                    stats.submissions_skipped += 1
                    continue

                batch: list[dict[str, Any]] = []

                try:
                    sub_record = submission_to_record(
                        submission, query_matched=query
                    )
                    if sub_record and sub_record["id"] not in written_record_ids:
                        batch.append(sub_record)
                    else:
                        stats.submissions_skipped += 1

                    # Expand full comment tree
                    submission.comments.replace_more(limit=replace_more_limit)
                    for comment in submission.comments.list():
                        # MoreComments leftovers or non-comment objects
                        if not hasattr(comment, "body"):
                            continue
                        rec = comment_to_record(
                            comment,
                            thread_id=submission.id,
                            query_matched=query,
                        )
                        if rec is None:
                            stats.comments_skipped += 1
                            continue
                        if rec["id"] in written_record_ids or any(
                            b["id"] == rec["id"] for b in batch
                        ):
                            stats.comments_skipped += 1
                            continue
                        batch.append(rec)
                        if stats.total_written + len(batch) >= target_records:
                            break

                    if batch:
                        _append_jsonl(jsonl_path, batch)
                        for rec in batch:
                            rid = rec["id"]
                            if rid in written_record_ids:
                                continue
                            written_record_ids.add(rid)
                            if rec.get("record_type") == "submission":
                                stats.submissions_written += 1
                            else:
                                stats.comments_written += 1
                    seen_submission_ids.add(submission.id)

                except Exception as exc:  # noqa: BLE001
                    stats.errors.append(
                        f"submission {getattr(submission, 'id', '?')}: {exc}"
                    )
                finally:
                    submissions_processed += 1
                    if submissions_processed % 10 == 0:
                        _save_seen_ids(seen_path, seen_submission_ids)
                    pbar.update(1)
                    if sleep_between > 0:
                        time.sleep(sleep_between)
    finally:
        pbar.close()
        _save_seen_ids(seen_path, seen_submission_ids)

    finished_at = datetime.now(timezone.utc).isoformat()
    _write_manifest(
        manifest_path,
        config=config,
        stats=stats,
        started_at=started_at,
        finished_at=finished_at,
        dry_run=False,
        max_submissions=max_submissions,
    )

    print(
        f"Done. Wrote {stats.submissions_written} submissions + "
        f"{stats.comments_written} comments "
        f"({stats.total_written} total) -> {jsonl_path}"
    )
    if stats.errors:
        print(f"Encountered {len(stats.errors)} error(s); see run_manifest.json")

    return stats
