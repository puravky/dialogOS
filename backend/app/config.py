from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, HttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        env_prefix="DIALOGOS_",
        populate_by_name=True,
        extra="ignore",
    )

    app_name: str = "dialogOS API"
    environment: Literal["local", "test", "production"] = "local"
    frontend_origin: HttpUrl = HttpUrl("http://localhost:3000")
    database_url: SecretStr | None = None
    supabase_url: HttpUrl | None = None
    supabase_publishable_key: str | None = None
    openrouter_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    tavily_api_key: str | None = None
    langsmith_tracing: bool = Field(
        False,
        validation_alias=AliasChoices(
            "LANGSMITH_TRACING", "DIALOGOS_LANGSMITH_TRACING"
        ),
    )
    langsmith_api_key: SecretStr | None = Field(
        None,
        validation_alias=AliasChoices(
            "LANGSMITH_API_KEY", "DIALOGOS_LANGSMITH_API_KEY"
        ),
    )
    langsmith_agent_id: str | None = Field(
        None,
        validation_alias=AliasChoices(
            "LANGSMITH_AGENT_ID", "DIALOGOS_LANGSMITH_AGENT_ID"
        ),
    )
    langsmith_endpoint: (
        Literal["https://api.smith.langchain.com", "https://eu.api.smith.langchain.com"]
        | None
    ) = Field(None, validation_alias="LANGSMITH_ENDPOINT")
    langsmith_agent_environment: (
        Literal["local", "development", "staging", "production"] | None
    ) = Field(None, validation_alias="LANGSMITH_AGENT_ENVIRONMENT")
    langsmith_region: Literal["us", "eu"] = "us"
    llm_model: str = "openai/gpt-oss-120b"
    llm_base_url: HttpUrl = HttpUrl("https://api.groq.com/openai/v1")
    database_pool_min_size: int = 1
    database_pool_max_size: int = 5
    input_tokens: int = Field(6000, ge=2048)
    output_tokens: int = Field(2048, ge=128)
    requests_per_minute: int = Field(12, ge=1)
    global_requests_per_minute: int = Field(60, ge=1)
    active_per_user: int = Field(2, ge=1)

    @property
    def runtime_is_configured(self) -> bool:
        return all((self.database_url, self.supabase_url, self.groq_api_key))


@lru_cache
def get_settings() -> Settings:
    return Settings()
