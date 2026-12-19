"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "OpsRecall"
    secret_key: str = "replace-with-secure-random-secret-key"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000"

    # PostgreSQL
    database_url: str = "postgresql+psycopg://opsrecall:opsrecall@localhost:5432/opsrecall"

    # Hindsight
    hindsight_base_url: str = "http://localhost:8888"
    hindsight_api_key: str = ""
    hindsight_default_bank_id: str = "acme-engineering"

    # LLM
    llm_provider: str = "openai"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_base_url: str = ""
    llm_temperature: float = 0.2

    # Band AI
    band_rest_url: str = "https://app.band.ai"
    band_ws_url: str = "wss://app.band.ai/api/v1/socket/websocket"
    band_user_api_key: str = ""
    band_commander_agent_id: str = ""
    band_commander_api_key: str = ""
    band_memory_agent_id: str = ""
    band_memory_api_key: str = ""
    band_log_agent_id: str = ""
    band_log_api_key: str = ""
    band_strategist_agent_id: str = ""
    band_strategist_api_key: str = ""
    band_critic_agent_id: str = ""
    band_critic_api_key: str = ""

    # Matching & Confidence Thresholds
    match_strong: float = 0.72
    match_partial: float = 0.40

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        if isinstance(value, str):
            if value.startswith("postgres://"):
                return value.replace("postgres://", "postgresql+psycopg://", 1)
            if value.startswith("postgresql://") and "+psycopg" not in value:
                return value.replace("postgresql://", "postgresql+psycopg://", 1)
        return value

    @property
    def cors_origin_list(self) -> List[str]:
        origins = [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
        if self.app_env == "development":
            for dev_origin in (
                "http://localhost:5173",
                "http://127.0.0.1:5173",
                "http://localhost:3000",
                "http://127.0.0.1:3000",
            ):
                if dev_origin not in origins:
                    origins.append(dev_origin)
        return origins

    @property
    def band_configured(self) -> bool:
        return bool(
            self.band_user_api_key
            or (
                self.band_commander_api_key
                and self.band_memory_api_key
                and self.band_log_api_key
                and self.band_strategist_api_key
                and self.band_critic_api_key
            )
        )


def _env_fingerprint() -> tuple[tuple[str, int | None], ...]:
    files = []
    for candidate in (".env", "../.env"):
        p = Path(candidate)
        files.append((candidate, p.stat().st_mtime_ns if p.is_file() else None))
    return tuple(files)


@lru_cache(maxsize=4)
def _cached_settings(fingerprint: tuple[tuple[str, int | None], ...]) -> Settings:
    return Settings()


def get_settings() -> Settings:
    return _cached_settings(_env_fingerprint())


get_settings.cache_clear = _cached_settings.cache_clear  # type: ignore[attr-defined]
