"""Tests for the connector factory and shared connector behavior (no network)."""

from __future__ import annotations

import csv
import io
from collections import namedtuple
from decimal import Decimal
from itertools import islice
from unittest.mock import MagicMock

import pytest
from app.config import Settings
from app.connectors import (
    ConnectionConfig,
    ConnectorError,
    get_connector,
    supported_types,
    to_jsonable,
)
from app.connectors.factory import supported_types as factory_supported_types
from app.services.sql_guard import SqlGuardError


def _cfg(type_: str) -> ConnectionConfig:
    return ConnectionConfig(type=type_, host="h", port=1, database="d", username="u", password="p")


def test_factory_selects_postgres() -> None:
    connector = get_connector(_cfg("postgres"))
    assert connector.type == "postgres"
    assert connector.dialect == "postgres"


def test_factory_selects_mysql_and_mariadb() -> None:
    mysql = get_connector(_cfg("mysql"))
    assert mysql.type == "mysql"
    assert mysql.dialect == "mysql"

    maria = get_connector(_cfg("mariadb"))
    assert maria.type == "mariadb"
    assert maria.dialect == "mysql"  # MariaDB shares the MySQL grammar


def test_factory_unknown_type_raises() -> None:
    with pytest.raises(ConnectorError):
        get_connector(_cfg("oracle"))


def test_supported_types_lists_sql_connectors() -> None:
    assert set(supported_types()) >= {"postgres", "mysql", "mariadb"}
    assert factory_supported_types() == supported_types()


@pytest.mark.parametrize("type_", ["postgres", "mysql", "mariadb"])
def test_validate_accepts_select_rejects_write(type_: str) -> None:
    connector = get_connector(_cfg(type_))
    assert connector.validate("select 1")
    with pytest.raises(SqlGuardError):
        connector.validate("drop table t")


@pytest.mark.parametrize("type_", ["postgres", "mysql"])
def test_prompt_label_matches_dialect(type_: str) -> None:
    connector = get_connector(_cfg(type_))
    label = "PostgreSQL" if type_ == "postgres" else "MySQL"
    assert label in connector.system_prompt()
    assert label in connector.schema_block("TABLE t")


def test_to_jsonable_conversions() -> None:
    assert to_jsonable(Decimal("1.5")) == 1.5
    assert to_jsonable(b"\x00\xff") == "\\x00ff"
    assert to_jsonable(None) is None
    assert to_jsonable([1, 2]) == [1, 2]


def test_query_limits_are_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QUERY_MAX_ROWS", raising=False)
    settings = Settings(_env_file=None)
    assert settings.effective_max_rows(None) is None
    assert settings.effective_max_rows(50) == 50
    settings.query_max_rows = 300
    assert settings.effective_max_rows(None) == 300
    assert settings.effective_max_rows(400) == 300
    assert settings.effective_max_rows(50) == 50


@pytest.mark.parametrize("type_", ["postgres", "mysql", "mariadb"])
@pytest.mark.parametrize("limit", [None, 2003, 1000])
def test_run_and_csv_respect_optional_limits(
    type_: str, limit: int | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    connector = get_connector(_cfg(type_))
    connection = MagicMock()
    cur = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    column = namedtuple("Column", ["name", "type_code"])
    cur.description = [column("n", 23)]
    rows = [(i,) for i in range(2003)]
    cur.fetchall.return_value = rows
    cur.fetchmany.side_effect = lambda size: rows[:size]
    monkeypatch.setattr(connector, "_connect", lambda: connection)
    count = limit or len(rows)
    result = connector.run("SELECT n", limit)
    assert result.row_count == count
    assert result.rows == [[i] for i in range(count)]
    assert result.truncated == (count < len(rows))

    remaining = iter(rows)
    cur.fetchmany.side_effect = lambda size: list(islice(remaining, size))
    csv_rows = csv.reader(io.StringIO("".join(connector.stream_csv("SELECT n", limit))))
    assert next(csv_rows) == ["n"]
    assert list(csv_rows) == [[str(i)] for i in range(count)]
