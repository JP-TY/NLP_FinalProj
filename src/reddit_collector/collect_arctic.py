"""Collect Reddit posts/comments via Arctic Shift archive (no Reddit OAuth)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from tqdm import tqdm

from .arctic_client import ArcticShiftClient, ArcticShiftError, load_arctic_client
from .collect import (
    CollectorStats,
    _append_jsonl,
    _load_seen_ids,
    _save_seen_ids,
    _write_manifest,
    load_config,
)
from .schema import comment_to_record, submission_to_record

def _commit_batch(
    *,
    batch: list[dict[str, Any]],
    written_record_ids: set[str],
    stats: CollectorStats,
    jsonl_path: Path,
    seen_submission_ids: set[str],
    submission_id: str,
) -> None:
    """Persist first, then count IDs toward quotas/seen sets."""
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
    seen_submission_ids.add(submission_id)



def _parse_date(value: str | None, *, default: datetime) -> datetime:
    if not value:
        return default
    # Allow YYYY-MM-DD or full ISO
    if len(value) == 10:
        dt = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return dt
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _normalize_keywords(raw: list[str] | None, queries: list[str]) -> list[str]:
    """Build lowercase keyword needles for client-side filtering."""
    needles: list[str] = []
    if raw:
        needles.extend(raw)
    else:
        # Derive rough needles from Lucene-ish query strings
        for q in queries:
            cleaned = (
                q.replace('"', " ")
                .replace("*", " ")
                .replace("(", " ")
                .replace(")", " ")
            )
            for token in cleaned.split():
                token = token.strip().lower()
                if len(token) >= 4:
                    needles.append(token)
        needles.extend(
            [
                "impeach",
                "impeachment",
                "sara duterte",
                "vice president",
                "senate trial",
            ]
        )
    # Preserve order, unique
    seen: set[str] = set()
    out: list[str] = []
    for n in needles:
        key = n.lower().strip()
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _text_matches(text: str, keywords: list[str]) -> bool:
    lowered = text.lower()
    return any(k in lowered for k in keywords)


def _iter_windows(start: datetime, end: datetime, window_days: int) -> Iterator[tuple[datetime, datetime]]:
    cur = start
    step = timedelta(days=max(1, window_days))
    while cur < end:
        nxt = min(cur + step, end)
        yield cur, nxt
        cur = nxt


def _flatten_comment_tree(nodes: Any) -> Iterator[dict[str, Any]]:
    if nodes is None or nodes == "":
        return
    if isinstance(nodes, list):
        for node in nodes:
            yield from _flatten_comment_tree(node)
        return
    if not isinstance(nodes, dict):
        return

    kind = nodes.get("kind")
    data = nodes.get("data") or nodes
    if kind == "t1" or (isinstance(data, dict) and data.get("body") is not None and data.get("id")):
        if isinstance(data, dict) and data.get("body") is not None:
            yield data
            replies = data.get("replies")
            if replies:
                yield from _flatten_comment_tree(replies)
        return
    if kind == "Listing":
        for child in (data.get("children") or []):
            yield from _flatten_comment_tree(child)
        return
    if kind == "more":
        return
    # Bare list payload from /api/comments/tree
    if "children" in data:
        for child in data.get("children") or []:
            yield from _flatten_comment_tree(child)


def _extract_data_list(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if data is None:
            return []
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    return []


def fetch_posts_window(
    client: ArcticShiftClient,
    *,
    subreddit: str,
    after: datetime,
    before: datetime,
    page_limit: int = 100,
) -> list[dict[str, Any]]:
    """List posts in [after, before) via date pagination (no keyword search)."""
    posts: list[dict[str, Any]] = []
    cursor = after
    end = before

    while cursor < end:
        params = {
            "subreddit": subreddit,
            "after": cursor.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "before": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "limit": page_limit,
            "sort": "asc",
        }
        payload = client.get_json("/api/posts/search", params=params)
        batch = _extract_data_list(payload)
        if not batch:
            break
        posts.extend(batch)
        last = batch[-1]
        last_ts = last.get("created_utc")
        if last_ts is None:
            break
        # Advance just past the last item to avoid duplicates
        cursor = datetime.fromtimestamp(int(last_ts) + 1, tz=timezone.utc)
        if len(batch) < page_limit:
            break
    return posts


def fetch_post_by_id(client: ArcticShiftClient, submission_id: str) -> dict[str, Any] | None:
    payload = client.get_json("/api/posts/ids", params={"ids": submission_id})
    rows = _extract_data_list(payload)
    return rows[0] if rows else None


def fetch_comment_tree(
    client: ArcticShiftClient,
    submission_id: str,
    *,
    limit: int = 9999,
) -> list[dict[str, Any]]:
    link_id = submission_id if submission_id.startswith("t3_") else f"t3_{submission_id}"
    payload = client.get_json(
        "/api/comments/tree",
        params={"link_id": link_id, "limit": limit},
    )
    # Tree endpoint returns {"data": [nodes...]} or a list
    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        return list(_flatten_comment_tree(payload["data"]))
    return list(_flatten_comment_tree(payload))


def collect_arctic(
    config_path: Path,
    *,
    dry_run: bool = False,
    max_submissions: int | None = None,
) -> CollectorStats:
    config = load_config(config_path)
    arctic_cfg = config.get("arctic_shift", {})
    output_cfg = config.get("output", {})
    collection_cfg = config.get("collection", {})

    out_dir = Path(output_cfg.get("dir", "data/raw/reddit"))
    jsonl_path = out_dir / output_cfg.get(
        "jsonl_name", "reddit_posts_comments.jsonl"
    )
    seen_path = out_dir / output_cfg.get("seen_ids_name", "seen_ids.json")
    manifest_path = out_dir / output_cfg.get(
        "manifest_name", "run_manifest.json"
    )

    subreddits: list[str] = list(dict.fromkeys(config.get("subreddits", [])))
    queries: list[str] = list(config.get("queries", []))
    keywords = _normalize_keywords(arctic_cfg.get("keywords"), queries)
    seed_ids: list[str] = [
        str(x).removeprefix("t3_") for x in arctic_cfg.get("seed_submission_ids", [])
    ]

    now = datetime.now(timezone.utc)
    start = _parse_date(arctic_cfg.get("after"), default=datetime(2025, 1, 1, tzinfo=timezone.utc))
    end = _parse_date(arctic_cfg.get("before"), default=now)
    window_days = int(arctic_cfg.get("window_days", 3))
    page_limit = int(arctic_cfg.get("page_limit", 100))
    tree_limit = int(arctic_cfg.get("comment_tree_limit", 9999))
    max_rpm = float(arctic_cfg.get("max_requests_per_minute", 12))
    base_url = str(arctic_cfg.get("base_url", "https://arctic-shift.photon-reddit.com"))
    target_records = int(collection_cfg.get("target_records", 3000))

    if not subreddits and not seed_ids:
        raise ValueError("arctic mode needs subreddits and/or seed_submission_ids")

    started_at = now.isoformat()
    stats = CollectorStats()
    seen_submission_ids = _load_seen_ids(seen_path)
    written_record_ids: set[str] = set()
    submissions_processed = 0

    if dry_run:
        print(
            f"[dry-run] arctic mode; subreddits={subreddits}; "
            f"window={start.date()}→{end.date()} step={window_days}d; "
            f"keywords={keywords[:8]}{'...' if len(keywords) > 8 else ''}; "
            f"seeds={seed_ids}; max_submissions={max_submissions}; "
            f"target_records={target_records}; rpm={max_rpm}"
        )
        finished_at = datetime.now(timezone.utc).isoformat()
        _write_manifest(
            manifest_path,
            config={**config, "collector_mode": "arctic"},
            stats=stats,
            started_at=started_at,
            finished_at=finished_at,
            dry_run=True,
            max_submissions=max_submissions,
        )
        return stats

    client = load_arctic_client(
        max_requests_per_minute=max_rpm,
        base_url=base_url,
    )

    # Process seeds first, then window matches incrementally until target_records.
    query_matched_by_id: dict[str, str] = {}
    arctic_candidates = 0

    def process_submission(pid: str, qmatch: str) -> None:
        nonlocal submissions_processed, arctic_candidates
        if stats.total_written >= target_records:
            return
        if max_submissions is not None and submissions_processed >= max_submissions:
            return
        if pid in seen_submission_ids:
            stats.submissions_skipped += 1
            return

        batch: list[dict[str, Any]] = []
        try:
            post = fetch_post_by_id(client, pid)
            if not post:
                stats.submissions_skipped += 1
                return

            sub_rec = submission_to_record(post, query_matched=qmatch)
            if sub_rec and sub_rec["id"] not in written_record_ids:
                batch.append(sub_rec)
            else:
                stats.submissions_skipped += 1

            comments = fetch_comment_tree(client, pid, limit=tree_limit)
            for comment in comments:
                if stats.total_written + len(batch) >= target_records:
                    break
                rec = comment_to_record(
                    comment,
                    thread_id=pid,
                    query_matched=qmatch,
                )
                if rec is None or rec["id"] in written_record_ids:
                    stats.comments_skipped += 1
                    continue
                if any(b["id"] == rec["id"] for b in batch):
                    stats.comments_skipped += 1
                    continue
                batch.append(rec)

            _commit_batch(
                batch=batch,
                written_record_ids=written_record_ids,
                stats=stats,
                jsonl_path=jsonl_path,
                seen_submission_ids=seen_submission_ids,
                submission_id=pid,
            )
        except ArcticShiftError as exc:
            stats.errors.append(f"submission {pid}: {exc}")
        except Exception as exc:  # noqa: BLE001
            stats.errors.append(f"submission {pid}: {exc}")
        finally:
            submissions_processed += 1
            if submissions_processed % 5 == 0:
                _save_seen_ids(seen_path, seen_submission_ids)

    already_seen_seeds = [sid for sid in seed_ids if sid in seen_submission_ids]
    if already_seen_seeds:
        print(
            f"Skipping {len(already_seen_seeds)} already-collected seed(s) "
            f"listed in {seen_path.name}: {already_seen_seeds}"
        )

    seed_candidates = [sid for sid in seed_ids if sid not in seen_submission_ids]
    for sid in seed_candidates:
        query_matched_by_id[sid] = "seed_submission_ids"

    have_enough_seeds = (
        max_submissions is not None and len(seed_candidates) >= max_submissions
    )
    if have_enough_seeds:
        seed_candidates = seed_candidates[:max_submissions]
        print(
            f"Using {len(seed_candidates)} unseen seed submission(s); "
            "skipping date-window scan for this run"
        )

    pbar = tqdm(desc="submissions", unit="post")
    try:
        for sid in seed_candidates:
            if stats.total_written >= target_records:
                break
            if max_submissions is not None and submissions_processed >= max_submissions:
                break
            arctic_candidates += 1
            process_submission(sid, query_matched_by_id[sid])
            pbar.update(1)

        skip_scan = have_enough_seeds or stats.total_written >= target_records
        if max_submissions is not None and submissions_processed >= max_submissions:
            skip_scan = True

        if not skip_scan:
            if max_submissions is not None and seed_ids and not seed_candidates:
                print(
                    "No unseen seeds left; scanning recent date windows for new threads. "
                    f"Delete {seen_path} if you want to re-fetch old seeds."
                )
            windows = list(_iter_windows(start, end, window_days))
            windows.reverse()
            for subreddit in subreddits:
                if stats.total_written >= target_records:
                    break
                if max_submissions is not None and submissions_processed >= max_submissions:
                    break
                for win_start, win_end in windows:
                    if stats.total_written >= target_records:
                        break
                    if max_submissions is not None and submissions_processed >= max_submissions:
                        break
                    try:
                        posts = fetch_posts_window(
                            client,
                            subreddit=subreddit,
                            after=win_start,
                            before=win_end,
                            page_limit=page_limit,
                        )
                    except ArcticShiftError as exc:
                        stats.errors.append(
                            f"window r/{subreddit} {win_start.date()}→{win_end.date()}: {exc}"
                        )
                        continue

                    for post in posts:
                        if stats.total_written >= target_records:
                            break
                        if (
                            max_submissions is not None
                            and submissions_processed >= max_submissions
                        ):
                            break
                        pid = str(post.get("id") or "")
                        if (
                            not pid
                            or pid in seen_submission_ids
                            or pid in query_matched_by_id
                        ):
                            continue
                        blob = f"{post.get('title') or ''}\n{post.get('selftext') or ''}"
                        if not _text_matches(blob, keywords):
                            continue
                        query_matched_by_id[pid] = f"arctic_filter:{subreddit}"
                        arctic_candidates += 1
                        process_submission(pid, query_matched_by_id[pid])
                        pbar.update(1)
    finally:
        pbar.close()
        _save_seen_ids(seen_path, seen_submission_ids)

    print(f"Arctic candidates processed: {arctic_candidates} submission(s)")


    finished_at = datetime.now(timezone.utc).isoformat()
    _write_manifest(
        manifest_path,
        config={
            **config,
            "collector_mode": "arctic",
            "http_requests": client.request_count,
            "arctic_candidates": arctic_candidates,
        },
        stats=stats,
        started_at=started_at,
        finished_at=finished_at,
        dry_run=False,
        max_submissions=max_submissions,
    )
    print(
        f"Done (arctic). Wrote {stats.submissions_written} submissions + "
        f"{stats.comments_written} comments "
        f"({stats.total_written} total) -> {jsonl_path} "
        f"[{client.request_count} HTTP requests]"
    )
    if stats.errors:
        print(f"Encountered {len(stats.errors)} error(s); see run_manifest.json")
    return stats
