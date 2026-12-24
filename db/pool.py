"""Resilient PostgreSQL connection pooling helpers for serverless Neon & Docker Postgres.

Prevents `SSL connection has been closed unexpectedly` HTTP 500 errors after Neon's
5-minute compute auto-suspend WITHOUT incurring a per-checkout network probe tax:
  - `max_idle=240` (recycles idle sockets before Neon's 300s auto-suspend)
  - TCP keepalives (`keepalives=1`, `keepalives_idle=30`, `keepalives_interval=10`)
  - Transparent retry on transient `OperationalError` / `InterfaceError` (broken
    connections are automatically discarded by `psycopg_pool` on context exit and
    replaced on the next attempt).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_KEEPALIVE_KWARGS: dict[str, Any] = {
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 3,
    "connect_timeout": 10,
}


def create_resilient_pool(
    conninfo: str,
    *,
    min_size: int = 1,
    max_size: int = 5,
    use_dict_row: bool = True,
) -> ConnectionPool:
    """Create a ConnectionPool hardened against serverless SSL idle disconnects."""
    kwargs = dict(_KEEPALIVE_KWARGS)
    if use_dict_row:
        kwargs["row_factory"] = dict_row

    return ConnectionPool(
        conninfo=conninfo,
        min_size=min_size,
        max_size=max_size,
        max_idle=240.0,
        max_lifetime=1800.0,
        timeout=15.0,
        reconnect_timeout=15.0,
        kwargs=kwargs,
        open=True,
    )


def run_with_db_retry[R](fn: Callable[[], R], *, max_attempts: int = 3) -> R:
    """Retry transparently on transient SSL/network disconnect errors (e.g. Neon wake-up)."""
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
            last_exc = exc
            if attempt < max_attempts:
                time.sleep(0.2 * attempt)
    assert last_exc is not None
    raise last_exc
