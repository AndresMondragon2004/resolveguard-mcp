"""Configuration settings for SafePG-MCP with fail-closed production secret checks."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_HMAC_PREFIXES = (
    "change-me",
    "local-dev",
    "dev-",
    "test-",
    "replace-me",
)


class SafePGSettings(BaseSettings):
    """Environment-backed settings for SafePG-MCP security boundaries."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "production"] = Field(
        default="development",
        description="Runtime environment. `production` enforces strict non-default secrets.",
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
    max_tool_calls_per_trace: int = Field(default=3, ge=1, le=10)
    hmac_max_age_seconds: int = Field(default=300, ge=10, le=3600)
    hmac_max_future_skew_seconds: int = Field(default=30, ge=0, le=300)

    @model_validator(mode="after")
    def enforce_fail_closed_production_secrets(self) -> SafePGSettings:
        """Refuse to boot in production with default, placeholder, or weak HMAC secrets."""
        is_prod = self.app_env == "production" or os.environ.get("RENDER") == "true"
        if is_prod:
            secret = self.mcp_internal_hmac_secret.strip()
            lowered = secret.lower()
            if len(secret) < 32 or any(lowered.startswith(p) for p in _INSECURE_HMAC_PREFIXES):
                raise ValueError(
                    "Fail-closed security error: MCP_INTERNAL_HMAC_SECRET must be a strong "
                    "non-default random secret (>= 32 chars) in production."
                )
        return self


@lru_cache(maxsize=1)
def get_settings() -> SafePGSettings:
    """Return cached SafePG-MCP settings."""
    return SafePGSettings()
