"""PRAW client factory (read-only)."""

from __future__ import annotations

import os

import praw
from dotenv import load_dotenv


def load_reddit_client(ratelimit_seconds: int = 60) -> praw.Reddit:
    """Build a read-only PRAW Reddit client from environment variables.

    Required env vars:
        REDDIT_CLIENT_ID
        REDDIT_CLIENT_SECRET
        REDDIT_USER_AGENT
    """
    load_dotenv()

    client_id = os.getenv("REDDIT_CLIENT_ID")
    client_secret = os.getenv("REDDIT_CLIENT_SECRET")
    user_agent = os.getenv("REDDIT_USER_AGENT")

    missing = [
        name
        for name, value in (
            ("REDDIT_CLIENT_ID", client_id),
            ("REDDIT_CLIENT_SECRET", client_secret),
            ("REDDIT_USER_AGENT", user_agent),
        )
        if not value or value.startswith("your_")
    ]
    if missing:
        raise ValueError(
            "Missing Reddit credentials: "
            + ", ".join(missing)
            + ". Copy .env.example to .env and fill in values."
        )

    reddit = praw.Reddit(
        client_id=client_id,
        client_secret=client_secret,
        user_agent=user_agent,
        ratelimit_seconds=ratelimit_seconds,
    )
    reddit.read_only = True
    return reddit
