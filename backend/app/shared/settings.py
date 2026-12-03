"""Settings shared by every service. Secrets come only from the environment (or a local, git-ignored .env)."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class CommonSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "app"
    environment: str = "local"
    log_level: str = "INFO"
    log_json: bool = True

    database_url: SecretStr = SecretStr("postgresql+psycopg://user:pass@localhost:5433/db")

    # LLM (LiteLLM model string; "ollama_chat/<model>" talks to Ollama's chat API)
    llm_model: str = "ollama_chat/qwen2.5:3b"
    llm_base_url: str | None = "http://localhost:11435"
    llm_api_key: SecretStr | None = None
    llm_timeout_s: float = 120.0
    llm_temperature: float = 0.1
    llm_max_validation_retries: int = 1
    llm_max_tokens: int = 1024

    # Langfuse (tracing is a no-op unless all three are set)
    langfuse_host: str | None = None
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None

    # HTTP hardening
    api_key: SecretStr | None = None            # required on write endpoints when set
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    rate_limit_per_minute: int = 120
    max_body_bytes: int = 1_000_000

    @property
    def tracing_enabled(self) -> bool:
        return bool(self.langfuse_host and self.langfuse_public_key and self.langfuse_secret_key)


@lru_cache
def get_common_settings() -> CommonSettings:
    return CommonSettings()
