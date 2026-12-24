"""Apply numbered SQL migrations to local Docker Postgres, CI, or Neon Postgres.

Usage:
    python db/apply_migrations.py
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def apply_migrations(
    admin_url: str | None = None,
    read_only_password: str | None = None,
    audit_writer_password: str | None = None,
) -> list[str]:
    """Execute all numbered SQL files in `db/migrations/` in alphabetical order."""
    load_dotenv()

    dsn = admin_url or os.environ.get(
        "DATABASE_ADMIN_URL",
        "postgresql://postgres:postgres@localhost:5432/resolveguard",
    )
    ro_pass = read_only_password or os.environ.get("DB_READ_ONLY_PASSWORD", "dev_read_only_pass")
    aw_pass = audit_writer_password or os.environ.get(
        "DB_AUDIT_WRITER_PASSWORD", "dev_audit_writer_pass"
    )

    sql_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    applied: list[str] = []

    with psycopg.connect(dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            # Inject role passwords as session settings for 003_roles_and_rls.sql
            cur.execute("SELECT set_config('app.read_only_password', %s, false)", (ro_pass,))
            cur.execute("SELECT set_config('app.audit_writer_password', %s, false)", (aw_pass,))

            for sql_file in sql_files:
                sql = sql_file.read_text(encoding="utf-8")
                cur.execute(sql)
                applied.append(sql_file.name)
                print(f"[OK] Applied {sql_file.name}")

    return applied


if __name__ == "__main__":
    apply_migrations()
