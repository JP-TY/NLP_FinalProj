"""HTTP client for the Arctic Shift public Reddit archive API."""

from __future__ import annotations

import os
import time
from typing import Any
from urllib.parse import urljoin

import requests
from dotenv import load_dotenv


DEFAULT_BASE = "https://arctic-shift.photon-reddit.com"


class ArcticShiftError(RuntimeError):
    """Raised when Arctic Shift returns an error payload or HTTP failure."""


class ArcticShiftClient:
    """Polite JSON client for arctic-shift.photon-reddit.com."""

    def __init__(
        self,
        *,
        user_agent: str,
        max_requests_per_minute: float = 12.0,
        timeout: float = 60.0,
        base_url: str = DEFAULT_BASE,
        max_retries: int = 3,
    ) -> None:
        if max_requests_per_minute <= 0:
            raise ValueError("max_requests_per_minute must be > 0")
        self.user_agent = user_agent
        self.min_interval = 60.0 / max_requests_per_minute
        self.timeout = timeout
        self.base_url = base_url.rstrip("/") + "/"
        self.max_retries = max_retries
        self._last_request_at = 0.0
        self.request_count = 0
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": user_agent,
                "Accept": "application/json",
            }
        )

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request_at
        wait = self.min_interval - elapsed
        if wait > 0:
            time.sleep(wait)

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = urljoin(self.base_url, path.lstrip("/"))
        last_exc: Exception | None = None

        for attempt in range(self.max_retries):
            self._throttle()
            response = self.session.get(url, params=params, timeout=self.timeout)
            self._last_request_at = time.monotonic()
            self.request_count += 1

            if response.status_code in {429, 502, 503, 504}:
                time.sleep(2 ** attempt)
                continue

            try:
                payload = response.json()
            except ValueError as exc:
                last_exc = exc
                time.sleep(2 ** attempt)
                continue

            if isinstance(payload, dict) and payload.get("error"):
                err = str(payload["error"])
                # Archive asks clients to slow down on timeouts
                if "timeout" in err.lower() or "slow down" in err.lower():
                    time.sleep(3 + 2 ** attempt)
                    last_exc = ArcticShiftError(err)
                    continue
                raise ArcticShiftError(err)

            response.raise_for_status()
            return payload

        if last_exc:
            raise ArcticShiftError(str(last_exc))
        raise ArcticShiftError(f"Failed GET {path} after {self.max_retries} retries")


def load_arctic_client(
    *,
    max_requests_per_minute: float = 12.0,
    base_url: str = DEFAULT_BASE,
) -> ArcticShiftClient:
    load_dotenv()
    user_agent = os.getenv("REDDIT_USER_AGENT")
    if not user_agent or user_agent.startswith("your_"):
        raise ValueError(
            "Missing REDDIT_USER_AGENT. Set a unique descriptive User-Agent in .env"
        )
    return ArcticShiftClient(
        user_agent=user_agent,
        max_requests_per_minute=max_requests_per_minute,
        base_url=base_url,
    )
