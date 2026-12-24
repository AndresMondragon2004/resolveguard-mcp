"""Configuration settings for SafePG-MCP."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class SafePGSettings(BaseSettings):
    """Environment-backed settings for SafePG-MCP security boundaries."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_read_only_url: str = Field(
        default="postgresql://read_only_agent:dev_read_only_pass@localhost:5432/resolveguard",
        description="Pool 1 DSN: read_only_agent (SELECT on security_invoker views + RLS).",
    )
    database_audit_writer_url: str = Field(
        default="postgresql://mcp_audit_writer:dev_audit_writer_pass@localhost:5432/resolveguard",
        description="Pool 2 DSN: mcp_audit_writer (INSERT ONLY on mcp_audit_logs).",
    )
    mcp_internal_hmac_secret: str = Field(
        default="change-me-to-a-long-random-secret-in-production",
        description="Shared HMAC-SHA256 secret for FastAPI -> SafePG-MCP signed context header.",
    )
    max_rows_limit: int = Field(default=20, ge=1, le=50)
    hmac_max_age_seconds: int = Field(default=300, ge=10, le=3600)
    hmac_max_future_skew_seconds: int = Field(default=30, ge=0, le=300)


@lru_cache(maxsize=1)
def get_settings() -> SafePGSettings:
    """Return cached SafePG-MCP settings."""
    return SafePGSettings()
