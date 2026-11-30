"""Application configuration.

All configuration and secrets come from environment variables only.
No literal credentials are stored in the repository.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


def _env(key: str, default: str) -> str:
    value = os.environ.get(key)
    if value is None or value == "":
        return default
    return value


def _env_int(key: str, default: int) -> int:
    raw = os.environ.get(key)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Runtime settings, resolved exclusively from environment variables."""

    database_url: str
    app_name: str
    api_prefix: str
    environment: str
    export_output_dir: str
    amount_scale: int


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings singleton."""
    return Settings(
        database_url=_env(
            "DATABASE_URL", "postgresql+psycopg2://postgres@127.0.0.1:5433/msp"
        ),
        app_name=_env("APP_NAME", "memberspace-finance-export"),
        api_prefix=_env("API_PREFIX", "/api"),
        environment=_env("ENVIRONMENT", "development"),
        export_output_dir=_env("EXPORT_OUTPUT_DIR", "./exports"),
        amount_scale=_env_int("AMOUNT_SCALE", 100),
    )
