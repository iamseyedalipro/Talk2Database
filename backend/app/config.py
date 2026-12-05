"""Application configuration loaded from environment variables / ``.env``.

A single :class:`Settings` instance (returned by :func:`get_settings`) is the
authoritative source of *deployment* configuration for the backend. Per-data
source credentials are **not** here - those live in the connection registry
(encrypted in the panel database). Nothing secret about a data source is read
from the environment anymore.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

MCP_PATH = "/api/mcp"


class AIProvider(StrEnum):
    """Supported large-language-model providers."""

    ANTHROPIC = "anthropic"
    OPENAI = "openai"


class Settings(BaseSettings):
    """Strongly-typed view of the deployment's environment."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # -- General ----------------------------------------------------------- #
    app_base_url: str = "http://localhost:8000"
    cors_origins: str = ""

    # -- AI ---------------------------------------------------------------- #
    ai_provider: AIProvider = AIProvider.ANTHROPIC
    ai_api_key: str = ""
    ai_model: str = "claude-opus-4-8"
    # Result explanations send only column names/types + locally-computed
    # aggregates by default (the no-row-data promise). Enabling this opts into
    # also sending a small sample of result rows for richer summaries.
    ai_allow_sample_rows: bool = False
    ai_sample_rows: int = 5

    # -- Ask flow ----------------------------------------------------------- #
    # Corrective re-prompts after a generated statement references tables or
    # columns that do not exist in the schema snapshot (or fails the guard).
    ask_max_retries: int = 2
    ask_verify_identifiers: bool = True
    suggested_questions_count: int = 5
    # DEV/DEBUG ONLY. Logs the full assembled prompt (system prompt + schema
    # block + messages) before each AI call, to help tune the prompt. The dump
    # includes schema, glossary and question text - keep OFF in production.
    ask_log_prompt: bool = False
    # Two-phase table-detail discovery: send only the table-name directory first,
    # let the model request the columns of the tables it needs, then generate.
    # Reasons semantically (e.g. "sales" -> payments table) where the lexical
    # ``select_schema`` trimmer would drop the right table. Falls back to
    # ``select_schema`` if the discovery loop gathers nothing.
    ask_schema_discovery: bool = True
    ask_discovery_max_rounds: int = 4  # max provider round-trips in the discovery loop
    ask_discovery_max_tables: int = 20  # max tables the model may expand before generating
    # Ask analysis mode (admin-toggled at runtime via app_settings): the agentic
    # investigation loop may also run bounded read-only exploratory queries.
    ask_analysis_max_rounds: int = 8  # max provider round-trips in the analysis loop
    ask_analysis_max_queries: int = 5  # max exploratory queries per question

    # -- Chat sessions ------------------------------------------------------ #
    # How much conversation history a follow-up question carries to the model.
    chat_history_max_turns: int = 8  # last N user+assistant pairs
    chat_history_max_chars: int = 12000  # drop oldest pairs beyond this budget
    # Follow-up context may include a small sample of previously-executed result
    # rows (better refinements, e.g. "why is this value zero?"). This sends row
    # data to the AI provider — disable to keep the strict no-row-data promise.
    chat_context_sample_rows_enabled: bool = True
    chat_result_sample_rows: int = 5  # rows kept per executed result
    chat_result_sample_cell_chars: int = 200  # per-cell truncation in the sample

    # -- Schema cost control ---------------------------------------------- #
    schema_max_tokens: int = 6000
    # Default namespace/table scoping. A connection may override these in its
    # ``options`` (e.g. {"schemas": ["public", "sales"]}).
    schema_tables: str = ""  # comma-separated allowlist; empty => all tables
    schema_include_schemas: str = ""  # comma-separated; empty => auto-discover all user schemas

    # -- Column value discovery (sampling) -------------------------------- #
    # For text columns without an enum/CHECK, sample DISTINCT values so the AI
    # filters on real values. Bounded to stay cheap; disable with the flag.
    schema_sample_values: bool = True
    schema_sample_max_values: int = 25  # keep at most this many; else treat as free-text
    schema_sample_scan_limit: int = 10000  # rows scanned per column, to cap cost

    # -- Auth -------------------------------------------------------------- #
    jwt_secret: str = "change-me"
    jwt_expire_minutes: int = 60
    jwt_algorithm: Literal["HS256"] = "HS256"

    # -- ChatGPT MCP ------------------------------------------------------- #
    mcp_enabled: bool = False
    mcp_public_url: str = ""
    mcp_oauth_issuer: str = ""
    mcp_oauth_jwks_url: str = ""
    mcp_oauth_subject: str = ""
    mcp_oauth_scope: str = "mcp:read"
    mcp_user_id: int = Field(default=0, ge=0)
    mcp_connection_id: int = Field(default=0, ge=0)

    # -- Connection registry ---------------------------------------------- #
    # Fernet key used to encrypt data-source passwords at rest. Generate with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    connections_secret_key: str = ""

    # -- Query guard rails ------------------------------------------------- #
    query_max_rows: int = Field(default=0, ge=0)
    query_timeout_seconds: int = 30

    # -- Admin audit feed -------------------------------------------------- #
    # When enabled, admins can review every user's questions + generated SQL
    # (never row data, which is not stored). Disable to hide the feed entirely.
    admin_audit_enabled: bool = True

    # -- Panel DB ---------------------------------------------------------- #
    panel_db_host: str = "postgres-panel"
    panel_db_port: int = 5432
    panel_db_name: str = "panel"
    panel_db_user: str = "panel"
    panel_db_password: str = ""

    # ------------------------------------------------------------------ #
    # Derived values
    # ------------------------------------------------------------------ #
    @computed_field  # type: ignore[prop-decorator]
    @property
    def panel_db_dsn(self) -> str:
        """Async SQLAlchemy DSN for the panel database."""
        return (
            f"postgresql+asyncpg://{self.panel_db_user}:{self.panel_db_password}"
            f"@{self.panel_db_host}:{self.panel_db_port}/{self.panel_db_name}"
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def panel_db_sync_dsn(self) -> str:
        """Synchronous DSN for the panel database (used by Alembic)."""
        return (
            f"postgresql+psycopg://{self.panel_db_user}:{self.panel_db_password}"
            f"@{self.panel_db_host}:{self.panel_db_port}/{self.panel_db_name}"
        )

    @property
    def schema_table_allowlist(self) -> list[str]:
        return [t.strip() for t in self.schema_tables.split(",") if t.strip()]

    @property
    def schema_namespaces(self) -> list[str]:
        return [s.strip() for s in self.schema_include_schemas.split(",") if s.strip()] or [
            "public"
        ]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def effective_max_rows(self, requested: int | None) -> int | None:
        """Combine an explicit request limit with the optional deployment ceiling."""
        if not self.query_max_rows:
            return requested
        return min(requested, self.query_max_rows) if requested is not None else self.query_max_rows

    def validate_mcp_config(self) -> None:
        urls = {
            "MCP_PUBLIC_URL": self.mcp_public_url,
            "MCP_OAUTH_ISSUER": self.mcp_oauth_issuer,
            "MCP_OAUTH_JWKS_URL": self.mcp_oauth_jwks_url,
        }
        for name, value in urls.items():
            parsed = urlsplit(value)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username is not None
                or parsed.fragment
                or parsed.query
            ):
                raise ValueError(f"{name} must be an HTTPS URL without credentials or a query.")
        if urlsplit(self.mcp_public_url).path != MCP_PATH:
            raise ValueError(f"MCP_PUBLIC_URL must end in {MCP_PATH}.")
        if not (self.mcp_oauth_subject.strip() and self.mcp_user_id and self.mcp_connection_id):
            raise ValueError("Set MCP_OAUTH_SUBJECT, MCP_USER_ID and MCP_CONNECTION_ID.")
        if self.mcp_oauth_scope.split() != [self.mcp_oauth_scope]:
            raise ValueError("MCP_OAUTH_SCOPE must be one nonempty scope.")

    def validate_ai_config(self) -> None:
        """Fail fast (at startup) when AI configuration is incomplete."""
        if not self.ai_api_key or self.ai_api_key == "replace-me":
            raise ValueError(
                "AI_API_KEY is not set. Configure AI_PROVIDER / AI_API_KEY / AI_MODEL in .env."
            )
        if not self.ai_model:
            raise ValueError("AI_MODEL is not set.")


@lru_cache
def get_settings() -> Settings:
    """Return the cached, process-wide settings instance."""
    return Settings()
