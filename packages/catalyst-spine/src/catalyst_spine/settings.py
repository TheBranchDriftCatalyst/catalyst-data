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

    # ── PostgreSQL timeouts, in milliseconds. `0` disables one. ──────────────────
    #
    # Every authoritative write holds `SELECT ... FOR UPDATE` on a single `dataset_state`
    # row (SPEC §9.2), so one leaked connection in an open transaction halts every write
    # and stops the outbox — silently. These were unset.
    #
    # Applied through libpq's `options` startup parameter, never a `SET` in a connect
    # event: a `SET` lands inside psycopg's implicit transaction and the pool's
    # return-to-pool ROLLBACK reverts it, so the setting is lost on the second checkout
    # while a smoke test passes. See `infrastructure/db/engine.py` for the measurements.
    #
    # THE ORDERING MATTERS AND BOTH FAILURES ARE SILENT. `lock_timeout` must be strictly
    # below `statement_timeout` or the statement timeout always fires first and "blocked
    # on a lock" stops being distinguishable from "slow query". `transaction_timeout` must
    # exceed both the statement and idle timeouts, or PostgreSQL ignores the longer of
    # them. `check_timeout_ordering` refuses a bad set at engine construction.
    lock_timeout_ms: int = 5_000
    statement_timeout_ms: int = 60_000
    idle_in_transaction_timeout_ms: int = 15_000
    #: PostgreSQL 17+. An outer backstop above the other two.
    transaction_timeout_ms: int = 120_000

    #: The migration engine disables `statement_timeout` — a GiST index build on the
    #: exclusion constraint must be allowed to finish — but keeps a SHORT lock timeout so a
    #: migration fails fast rather than queueing behind a reader while holding ACCESS
    #: EXCLUSIVE, which is how a routine deploy becomes an outage.
    migration_lock_timeout_ms: int = 3_000
    migration_idle_timeout_ms: int = 60_000

    #: The projector only reads, so it gets a tighter statement budget than the writer.
    projection_statement_timeout_ms: int = 30_000

    @property
    def postgres_dsn(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


settings = Settings()
