"""Store factory — returns JsonStore (default) or Postgres Store if DATABASE_URL is set.

For a personal bot, JSON files in ``data/`` are sufficient. Set DATABASE_URL
in .env if you want Postgres instead.
"""
from __future__ import annotations

import os
from typing import AsyncGenerator, Optional

from ..config import get_settings
from ..services.json_store import JsonStore

_store: Optional[JsonStore] = None


def get_store() -> JsonStore:
    """Return the singleton JsonStore instance."""
    global _store
    if _store is None:
        _store = JsonStore()
    return _store


async def get_store_dep() -> AsyncGenerator[JsonStore, None]:
    """FastAPI dependency that yields the store."""
    yield get_store()


async def init_store() -> None:
    """Initialize the data directory. Called on startup."""
    s = get_settings()
    os.makedirs(s.data_dir, exist_ok=True)


async def close_store() -> None:
    """Cleanup. No-op for JSON store."""
    global _store
    _store = None
