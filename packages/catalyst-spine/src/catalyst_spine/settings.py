"""Runtime configuration.

Defaults are the compose.yaml / k8s-local values so a clean checkout starts with
no .env at all — SPEC §17.1's clean-checkout property.
"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SPINE_", extra="ignore")

    dataset_id: str = "federal"

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "spine"
    postgres_user: str = "spine"
    postgres_password: str = "spine_dev_only"

    neo4j_uri: str = "bolt://127.0.0.1:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "spine_dev_only"

    # SPEC §15: a local admin token held in UI memory, never embedded in frontend
    # assets, never committed. Empty means mutations are refused.
    admin_token: str = ""

    # SPEC §14: telemetry export must never make the app unready.
    otel_enabled: bool = False

    # ADR-0013 §5(b): the spine stores artifact refs but does NOT resolve them for
    # ordinary operation. Resolution is an optional verification capability that
    # degrades to "source artifact not available" when unset or unreachable.
    artifact_store_url: str = Field(default="")

    @property
    def postgres_dsn(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


settings = Settings()
