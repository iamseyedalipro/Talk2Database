"""PostgreSQL connector — live, read-only connections to a user's database."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress

import psycopg
from psycopg import sql
from psycopg.postgres import types as pg_types

from app.config import Settings, get_settings
from app.connectors.base import (
    ConnectionConfig,
    ConnectorQueryError,
    ExplainResult,
    QueryResult,
    to_jsonable,
)
from app.services.ai.prompts import build_schema_block, build_system_prompt
from app.services.explain import parse_postgres_explain
from app.services.schema.introspect import SchemaData, introspect_postgres
from app.services.schema.sample import apply_sampled_values
from app.services.sql_guard import validate_select

_LABEL = "PostgreSQL"
_CSV_BATCH = 1000


def _type_name(oid: int) -> str:
    try:
        info = pg_types.get(oid)
    except Exception:
        return str(oid)
    return info.name if info is not None else str(oid)


class PostgresConnector:
    """Connect to the user's PostgreSQL database and query it read-only."""

    type = "postgres"
    dialect = "postgres"
    label = _LABEL

    def __init__(self, config: ConnectionConfig) -> None:
        self._config = config
        settings = get_settings()
        # None → auto-discover all user schemas during introspect.
        # Explicit list (from connection options or env var) → filter to those schemas.
        self._schemas: list[str] | None = config.options.get("schemas") or (
            settings.schema_namespaces if settings.schema_include_schemas.strip() else None
        )
        self._allowlist: set[str] = set(
            config.options.get("tables") or settings.schema_table_allowlist
        )
        self._timeout_ms = max(1, settings.query_timeout_seconds) * 1000

    @contextmanager
    def _connect(self) -> Iterator[psycopg.Connection]:
        """Yield a hardened, read-only connection.

        We do not own the user's database, so this is best-effort defence: a
        read-only transaction plus statement timeouts. The primary guarantees are
        the SQL guard and (recommended) a read-only database user.
        """
        c = self._config
        conn = psycopg.connect(
            host=c.host,
            port=c.port,
            dbname=c.database,
            user=c.username,
            password=c.password,
            autocommit=False,
            connect_timeout=10,
        )
        try:
            with conn.cursor() as cur:
                cur.execute("SET default_transaction_read_only = on")
                cur.execute(sql.SQL("SET statement_timeout = {}").format(self._timeout_ms))
                cur.execute(
                    sql.SQL("SET idle_in_transaction_session_timeout = {}").format(self._timeout_ms)
                )
            conn.commit()
            yield conn
        finally:
            conn.close()

    def introspect(self) -> SchemaData:
        settings = get_settings()
        with self._connect() as conn, conn.cursor() as cur:
            schema = introspect_postgres(cur, self._schemas, self._allowlist)
            apply_sampled_values(
                schema,
                sample=lambda s, t, c: self._sample_values(cur, s, t, c, settings),
                enabled=settings.schema_sample_values,
            )
            return schema

    def _sample_values(
        self, cur: psycopg.Cursor, schema: str, table: str, column: str, settings: Settings
    ) -> list[str] | None:
        """Return up to ``max_values`` distinct non-null values, or ``None``.

        Runs inside a SAVEPOINT so a failing probe (odd type, permissions) does
        not abort the surrounding read-only transaction and poison later probes.
        """
        max_values = settings.schema_sample_max_values
        scan_limit = settings.schema_sample_scan_limit
        query = sql.SQL(
            "SELECT DISTINCT v FROM ("
            "SELECT {col} AS v FROM {tbl} WHERE {col} IS NOT NULL LIMIT {scan}"
            ") s LIMIT {lim}"
        ).format(
            col=sql.Identifier(column),
            tbl=sql.Identifier(schema, table),
            scan=sql.Literal(scan_limit),
            lim=sql.Literal(max_values + 1),
        )
        try:
            cur.execute("SAVEPOINT t2db_sample")
            cur.execute(query)
            rows = cur.fetchall()
            cur.execute("RELEASE SAVEPOINT t2db_sample")
        except psycopg.Error:
            with suppress(psycopg.Error):
                cur.execute("ROLLBACK TO SAVEPOINT t2db_sample")
            return None
        if len(rows) > max_values:
            return None
        return [str(row[0]) for row in rows if row[0] is not None]

    def validate(self, query: str) -> str:
        return validate_select(query, dialect=self.dialect)

    def run(self, query: str, max_rows: int | None) -> QueryResult:
        try:
            with self._connect() as conn, conn.cursor() as cur:
                start = time.monotonic()
                cur.execute(query)
                description = cur.description or []
                columns = [(col.name, _type_name(col.type_code)) for col in description]
                fetched = cur.fetchall() if max_rows is None else cur.fetchmany(max_rows + 1)
                elapsed_ms = int((time.monotonic() - start) * 1000)
        except psycopg.Error as exc:
            raise ConnectorQueryError(str(exc)) from exc

        truncated = max_rows is not None and len(fetched) > max_rows
        if truncated:
            fetched = fetched[:-1]
        rows = [[to_jsonable(value) for value in row] for row in fetched]
        return QueryResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            elapsed_ms=elapsed_ms,
        )

    def explain(self, query: str) -> ExplainResult:
        import json

        safe = self.validate(query)
        try:
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute(f"EXPLAIN (FORMAT JSON) {safe}")
                row = cur.fetchone()
        except psycopg.Error as exc:
            raise ConnectorQueryError(str(exc)) from exc

        payload = row[0] if row else None
        cost, rows = parse_postgres_explain(payload)
        plan = "" if payload is None else json.dumps(payload)
        return ExplainResult(cost=cost, rows=rows, plan=plan)

    def stream_csv(self, query: str, max_rows: int | None) -> Iterator[str]:
        import csv
        import io

        buffer = io.StringIO()
        writer = csv.writer(buffer)

        def flush() -> str:
            chunk = buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)
            return chunk

        try:
            with self._connect() as conn, conn.cursor(name="t2db_csv") as cur:
                cur.execute(query)
                writer.writerow([col.name for col in (cur.description or [])])
                yield flush()
                remaining = max_rows
                while remaining is None or remaining > 0:
                    size = _CSV_BATCH if remaining is None else min(_CSV_BATCH, remaining)
                    batch = cur.fetchmany(size)
                    if not batch:
                        break
                    for row in batch:
                        writer.writerow([to_jsonable(value) for value in row])
                    if remaining is not None:
                        remaining -= len(batch)
                    yield flush()
        except psycopg.Error as exc:
            raise ConnectorQueryError(str(exc)) from exc

    def reachable(self) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return True

    def system_prompt(self) -> str:
        return build_system_prompt(_LABEL)

    def schema_block(self, schema_text: str) -> str:
        return build_schema_block(schema_text, _LABEL)
