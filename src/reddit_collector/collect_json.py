"""Collect Reddit posts/comments via public *.json URLs (no OAuth)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import quote

from tqdm import tqdm

from .collect import (
    CollectorStats,
    _append_jsonl,
    _load_seen_ids,
    _save_seen_ids,
    _write_manifest,
    load_config,
)
from .http_json import RedditPublicAccessBlocked, load_public_json_client
from .schema import comment_to_record, submission_to_record


def _listing_children(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    data = payload.get("data") or {}
    children = data.get("children") or []
    return [c for c in children if isinstance(c, dict)]


def _iter_comment_nodes(node: Any) -> Iterator[dict[str, Any]]:
    """Yield comment data dicts from a nested Reddit comment listing."""
    if node is None or node == "":
        return
    if isinstance(node, list):
        for item in node:
            yield from _iter_comment_nodes(item)
        return
    if not isinstance(node, dict):
        return

    kind = node.get("kind")
    data = node.get("data") or {}

    if kind == "t1":
        yield data
        replies = data.get("replies")
        if replies:
            yield from _iter_comment_nodes(replies)
    elif kind == "Listing":
        for child in data.get("children") or []:
            yield from _iter_comment_nodes(child)
    # kind == "more" is skipped (would need extra authenticated calls)


def search_submissions(
    client: Any,
    *,
    subreddit: str,
    query: str,
    sort: str,
    time_filter: str,
    limit: int,
) -> list[dict[str, Any]]:
    """Search one subreddit via /r/{sub}/search.json and return post data dicts."""
    collected: list[dict[str, Any]] = []
    after: str | None = None
    # Reddit listing pages are typically 25–100 items
    page_size = min(100, max(1, limit))

    while len(collected) < limit:
        params: dict[str, Any] = {
            "q": query,
            "restrict_sr": "1",
            "sort": sort,
            "t": time_filter,
            "limit": page_size,
            "raw_json": 1,
        }
        if after:
            params["after"] = after

        path = f"r/{quote(subreddit)}/search.json"
        payload = client.get_json(path, params=params)
        children = _listing_children(payload)
        if not children:
            break

        for child in children:
            if child.get("kind") != "t3":
                continue
            data = child.get("data") or {}
            if data.get("id"):
                collected.append(data)
                if len(collected) >= limit:
                    break

        after = (payload.get("data") or {}).get("after")
        if not after:
            break

    return collected[:limit]


def fetch_thread_comments(
    client: Any,
    *,
    submission_id: str,
    subreddit: str | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Fetch a submission + nested comments via /comments/{id}.json."""
    params = {"limit": 500, "raw_json": 1, "sort": "confidence"}
    if subreddit:
        path = f"r/{quote(subreddit)}/comments/{quote(submission_id)}.json"
    else:
        path = f"comments/{quote(submission_id)}.json"

    payload = client.get_json(path, params=params)
    if not isinstance(payload, list) or len(payload) < 2:
        return None, []

    post_children = _listing_children(payload[0])
    post_data = None
    if post_children and post_children[0].get("kind") == "t3":
        post_data = post_children[0].get("data") or {}

    comments = list(_iter_comment_nodes(payload[1]))
    return post_data, comments


def collect_public_json(
    config_path: Path,
    *,
    dry_run: bool = False,
    max_submissions: int | None = None,
) -> CollectorStats:
    """Run collection using public Reddit .json endpoints only."""
    config = load_config(config_path)
    search_cfg = config.get("search", {})
    collection_cfg = config.get("collection", {})
    output_cfg = config.get("output", {})
    public_cfg = config.get("public_json", {})

    out_dir = Path(output_cfg.get("dir", "data/raw/reddit"))
    jsonl_path = out_dir / output_cfg.get(
        "jsonl_name", "reddit_posts_comments.jsonl"
    )
    seen_path = out_dir / output_cfg.get("seen_ids_name", "seen_ids.json")
    manifest_path = out_dir / output_cfg.get(
        "manifest_name", "run_manifest.json"
    )

    target_records = int(collection_cfg.get("target_records", 3000))
    sort = search_cfg.get("sort", "new")
    time_filter = search_cfg.get("time_filter", "year")
    limit_per_query = int(search_cfg.get("limit_per_query", 100))
    max_rpm = float(public_cfg.get("max_requests_per_minute", 9))
    base_url = str(public_cfg.get("base_url", "https://www.reddit.com"))

    subreddits: list[str] = list(dict.fromkeys(config.get("subreddits", [])))
    queries: list[str] = list(config.get("queries", []))
    if not subreddits or not queries:
        raise ValueError("config must define non-empty subreddits and queries")

    started_at = datetime.now(timezone.utc).isoformat()
    stats = CollectorStats()
    seen_submission_ids = _load_seen_ids(seen_path)
    written_record_ids: set[str] = set()
    submissions_processed = 0

    if dry_run:
        print(
            f"[dry-run] public .json mode; "
            f"{len(subreddits)} subreddit(s) x {len(queries)} quer(ies); "
            f"max_requests_per_minute={max_rpm}, "
            f"limit_per_query={limit_per_query}, "
            f"max_submissions={max_submissions}, "
            f"target_records={target_records}"
        )
        for sub in subreddits:
            for query in queries:
                print(f"  /r/{sub}/search.json :: {query}")
        finished_at = datetime.now(timezone.utc).isoformat()
        _write_manifest(
            manifest_path,
            config={**config, "collector_mode": "public_json"},
            stats=stats,
            started_at=started_at,
            finished_at=finished_at,
            dry_run=True,
            max_submissions=max_submissions,
        )
        return stats

    client = load_public_json_client(
        max_requests_per_minute=max_rpm,
        base_url=base_url,
    )
    pbar = tqdm(desc="submissions", unit="post")

    try:
        for subreddit in subreddits:
            if max_submissions is not None and submissions_processed >= max_submissions:
                break
            if stats.total_written >= target_records:
                break

            for query in queries:
                if (
                    max_submissions is not None
                    and submissions_processed >= max_submissions
                ):
                    break
                if stats.total_written >= target_records:
                    break

                stats.queries_run += 1
                try:
                    hits = search_submissions(
                        client,
                        subreddit=subreddit,
                        query=query,
                        sort=sort,
                        time_filter=time_filter,
                        limit=limit_per_query,
                    )
                except RedditPublicAccessBlocked as exc:
                    stats.errors.append(str(exc))
                    print(f"Blocked by Reddit: {exc}")
                    # No point continuing every query/subreddit on a hard IP block
                    finished_at = datetime.now(timezone.utc).isoformat()
                    _write_manifest(
                        manifest_path,
                        config={
                            **config,
                            "collector_mode": "public_json",
                            "http_requests": client.request_count,
                        },
                        stats=stats,
                        started_at=started_at,
                        finished_at=finished_at,
                        dry_run=False,
                        max_submissions=max_submissions,
                    )
                    _save_seen_ids(seen_path, seen_submission_ids)
                    raise
                except Exception as exc:  # noqa: BLE001
                    stats.errors.append(
                        f"search failed [r/{subreddit} | {query}]: {exc}"
                    )
                    continue

                for post in hits:
                    if (
                        max_submissions is not None
                        and submissions_processed >= max_submissions
                    ):
                        break
                    if stats.total_written >= target_records:
                        break

                    post_id = post.get("id")
                    if not post_id or post_id in seen_submission_ids:
                        stats.submissions_skipped += 1
                        continue

                    batch: list[dict[str, Any]] = []
                    try:
                        thread_post, comments = fetch_thread_comments(
                            client,
                            submission_id=post_id,
                            subreddit=post.get("subreddit") or subreddit,
                        )
                        source_post = thread_post or post

                        sub_record = submission_to_record(
                            source_post, query_matched=query
                        )
                        if sub_record and sub_record["id"] not in written_record_ids:
                            batch.append(sub_record)
                        else:
                            stats.submissions_skipped += 1

                        for comment in comments:
                            rec = comment_to_record(
                                comment,
                                thread_id=post_id,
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
                        seen_submission_ids.add(post_id)
                    except RedditPublicAccessBlocked:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        stats.errors.append(f"submission {post_id}: {exc}")
                    finally:
                        submissions_processed += 1
                        if submissions_processed % 10 == 0:
                            _save_seen_ids(seen_path, seen_submission_ids)
                        pbar.update(1)
    finally:
        pbar.close()
        _save_seen_ids(seen_path, seen_submission_ids)

    finished_at = datetime.now(timezone.utc).isoformat()
    _write_manifest(
        manifest_path,
        config={
            **config,
            "collector_mode": "public_json",
            "http_requests": client.request_count,
        },
        stats=stats,
        started_at=started_at,
        finished_at=finished_at,
        dry_run=False,
        max_submissions=max_submissions,
    )

    print(
        f"Done (public .json). Wrote {stats.submissions_written} submissions + "
        f"{stats.comments_written} comments "
        f"({stats.total_written} total) -> {jsonl_path} "
        f"[{client.request_count} HTTP requests]"
    )
    if stats.errors:
        print(f"Encountered {len(stats.errors)} error(s); see run_manifest.json")
    return stats
