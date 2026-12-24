"""Pytest session configuration ensuring fast, isolated, non-hanging test execution.

Safety rule:
  When a developer has `.env` pointing to remote production Neon Postgres AND local
  Docker Postgres (`localhost:5432`) is running, automated `pytest` runs automatically
  target local Docker Postgres so tests finish in ~10s and never thrash production Neon.
  Set `PYTEST_ALLOW_REMOTE_DB=1` explicitly to run the test suite against Neon.
"""

from __future__ import annotations

import os
import socket

from dotenv import load_dotenv

_LOCAL_ADMIN = "postgresql://postgres:postgres@localhost:5432/resolveguard"
_LOCAL_RO = "postgresql://read_only_agent:dev_read_only_pass@localhost:5432/resolveguard"
_LOCAL_AW = "postgresql://mcp_audit_writer:dev_audit_writer_pass@localhost:5432/resolveguard"


def _local_postgres_reachable() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 5432), timeout=0.5):
            return True
    except OSError:
        return False


def _configure_test_db_env() -> None:
    load_dotenv()
    os.environ.setdefault("APP_ENV", "test")
    os.environ.setdefault("OPERATOR_API_KEY", "test-operator-api-key")

    if os.environ.get("PYTEST_ALLOW_REMOTE_DB") == "1":
        return

    current_admin = os.environ.get("DATABASE_ADMIN_URL", "")
    is_remote = bool(current_admin) and not any(
        host in current_admin for host in ("localhost", "127.0.0.1")
    )

    if is_remote and _local_postgres_reachable():
        os.environ["DATABASE_ADMIN_URL"] = _LOCAL_ADMIN
        os.environ["DB_READ_ONLY_PASSWORD"] = "dev_read_only_pass"
        os.environ["DATABASE_READ_ONLY_URL"] = _LOCAL_RO
        os.environ["DB_AUDIT_WRITER_PASSWORD"] = "dev_audit_writer_pass"
        os.environ["DATABASE_AUDIT_WRITER_URL"] = _LOCAL_AW


# Execute at import time before test modules evaluate module-level DSN constants
_configure_test_db_env()
