"""Read-only Reddit access via public .json URLs (no OAuth)."""

from __future__ import annotations

import os
import time
from typing import Any
from urllib.parse import urljoin

import requests
from dotenv import load_dotenv


DEFAULT_BASE = "https://www.reddit.com"
FALLBACK_BASE = "https://old.reddit.com"


class RedditPublicAccessBlocked(PermissionError):
    """Raised when Reddit returns HTTP 403 to unauthenticated *.json requests."""


class RateLimitedJsonClient:
    """HTTP client for public Reddit *.json endpoints.

    Enforces a hard ceiling under 10 requests/minute (default 9/min => ~6.7s gap).
    """

    def __init__(
        self,
        *,
        user_agent: str,
        max_requests_per_minute: float = 9.0,
        timeout: float = 30.0,
        base_url: str = DEFAULT_BASE,
    ) -> None:
        if max_requests_per_minute <= 0 or max_requests_per_minute >= 10:
            raise ValueError("max_requests_per_minute must be in (0, 10)")
        self.user_agent = user_agent
        self.min_interval = 60.0 / max_requests_per_minute
        self.timeout = timeout
        self.base_url = base_url.rstrip("/") + "/"
        self._last_request_at = 0.0
        self._tried_fallback = False
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": user_agent,
                "Accept": "application/json",
            }
        )
        self.request_count = 0

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request_at
        wait = self.min_interval - elapsed
        if wait > 0:
            time.sleep(wait)

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """GET a path under the Reddit host and return parsed JSON."""
        self._throttle()
        url = urljoin(self.base_url, path.lstrip("/"))
        response = self.session.get(
            url,
            params=params,
            timeout=self.timeout,
            allow_redirects=True,
        )
        self._last_request_at = time.monotonic()
        self.request_count += 1

        if response.status_code == 403:
            # One retry on old.reddit.com (sometimes works when www is flaky)
            if not self._tried_fallback and "www.reddit.com" in self.base_url:
                self._tried_fallback = True
                self.base_url = FALLBACK_BASE.rstrip("/") + "/"
                return self.get_json(path, params=params)
            raise RedditPublicAccessBlocked(
                "Reddit blocked public *.json access from this network/IP (HTTP 403). "
                "Run the collector from a normal residential connection, keep "
                "<10 requests/minute, and use a unique User-Agent. "
                "If blocks persist, use Arctic Shift or wait for OAuth approval "
                "(--mode praw)."
            )

        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "")
        if "json" not in content_type and not response.text.lstrip().startswith(("{", "[")):
            raise RedditPublicAccessBlocked(
                "Reddit returned a non-JSON response for a *.json URL "
                f"(content-type={content_type!r}). Public JSON may be blocked here."
            )
        return response.json()


def load_public_json_client(
    *,
    max_requests_per_minute: float = 9.0,
    base_url: str = DEFAULT_BASE,
) -> RateLimitedJsonClient:
    """Build a public JSON client. Needs REDDIT_USER_AGENT only (no OAuth secrets)."""
    load_dotenv()
    user_agent = os.getenv("REDDIT_USER_AGENT")
    if not user_agent or user_agent.startswith("your_"):
        raise ValueError(
            "Missing REDDIT_USER_AGENT. Copy .env.example to .env and set a unique "
            "descriptive User-Agent, e.g. "
            "PH-VP-Impeach26/0.1 (academic; contact you@school.edu)"
        )
    return RateLimitedJsonClient(
        user_agent=user_agent,
        max_requests_per_minute=max_requests_per_minute,
        base_url=base_url,
    )
