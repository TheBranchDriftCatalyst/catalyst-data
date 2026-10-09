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

    # ── The change stream (`/v1/changes/stream`) ─────────────────────────────────
    #
    # A CURSOR POLL over `domain_events`, not `LISTEN`/`NOTIFY`. SPEC §9.2 forbids
    # notification delivery inside the command transaction, and both plausible NOTIFY
    # designs put it there: a trigger on `domain_events` fires in the writer's
    # transaction, and a `pg_notify` call from the command boundary IS the prohibited
    # delivery. A poll reads the committed table from a separate connection, so the
    # write path is untouched — the stream cannot slow a commit, and a stream outage
    # cannot fail one.
    #
    # It also has no new moving parts for P0: no dedicated connection mode, no
    # 8000-byte payload limit, no "notifications are dropped when nobody is
    # listening". And it degrades to `GET /v1/changes` rather than to silence, because
    # the cursor the socket carries IS a cursor for that endpoint.

    #: How long to wait after a poll that returned a short page. The ceiling on how
    #: stale the live view can be; also the floor on how much load an idle socket costs.
    stream_poll_seconds: float = 1.0

    #: How often the server says SOMETHING while the socket is open, whether or not
    #: anything changed. Published to the client in the `stream_opened` frame, because
    #: that promise is the only thing that makes silence diagnostic: without it a dropped
    #: connection and a quiet government are the same bytes. Must stay comfortably below
    #: any proxy's idle timeout or the proxy becomes the thing that drops the socket.
    stream_heartbeat_seconds: float = 10.0

    #: Events read per poll. A ceiling for the same reason `reads.MAX_LIMIT` exists: an
    #: unbounded catch-up read is how a socket opened against a long feed becomes an
    #: outage. A full batch is followed by an immediate re-poll, so catching up is
    #: paced rather than capped.
    stream_batch_limit: int = 100

    #: The largest backfill a socket may request behind the head. Bounded by the same
    #: argument as `reads.MAX_LIMIT`, and deliberately not larger: a client that wants
    #: more history reads `GET /v1/changes`, which pages.
    stream_max_backfill: int = 200

    @property
    def postgres_dsn(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


settings = Settings()
