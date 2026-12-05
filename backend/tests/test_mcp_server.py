from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import jwt
import pytest
from app import main, mcp_server
from app.config import MCP_PATH, Settings
from app.connectors import ConnectionConfig, QueryResult, get_connector
from app.models.user import User, UserRole
from app.routers import execute
from app.schemas.schema import DbSchema
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from tests.test_schema_endpoint import _content_json

HOST = "https://panel.example.com"
RESOURCE = HOST + MCP_PATH
ISSUER = "https://auth.example.com/"
METADATA = "/.well-known/oauth-protected-resource/api/mcp"


def test_mcp_disabled_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "get_settings", Settings)
    assert TestClient(main.create_app()).get(METADATA).status_code == 404


def test_mcp_streamable_http(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(
        mcp_enabled=True,
        mcp_public_url=RESOURCE,
        mcp_oauth_issuer=ISSUER,
        mcp_oauth_jwks_url=f"{ISSUER}jwks",
        mcp_oauth_subject="authorized-user",
        mcp_user_id=7,
        mcp_connection_id=12,
        query_max_rows=2,
    )
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        lambda *_: SimpleNamespace(key=key.public_key()),
    )
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(execute, "get_settings", lambda: settings)
    monkeypatch.setenv("T2D_DISABLE_SCHEDULER", "1")
    user = User(id=7, role=UserRole.USER, is_active=True)
    session = SimpleNamespace(get=AsyncMock(return_value=user))

    @asynccontextmanager
    async def begin():
        yield session

    monkeypatch.setattr(mcp_server, "get_sessionmaker", lambda: SimpleNamespace(begin=begin))
    read_schema = AsyncMock(return_value=DbSchema.model_validate(_content_json()))
    monkeypatch.setattr(mcp_server, "get_connection_schema", read_schema)
    connector = get_connector(
        ConnectionConfig(
            type="postgres",
            host="localhost",
            port=5432,
            database="test",
            username="reader",
            password="",
        )
    )
    run = Mock(return_value=QueryResult([("value", "text")], [["x" * 70000]], 1, False, 0))
    monkeypatch.setattr(connector, "run", run)
    load_connector = AsyncMock(return_value=(None, connector))
    monkeypatch.setattr(execute, "load_connector", load_connector)

    def headers(**overrides: str) -> dict[str, str]:
        claims = {
            "iss": ISSUER,
            "aud": RESOURCE,
            "sub": "authorized-user",
            "scope": "mcp:read",
            "exp": datetime.now(UTC) + timedelta(minutes=5),
            **overrides,
        }
        token = jwt.encode(claims, key, algorithm="RS256")
        return {"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {token}"}

    with TestClient(main.create_app(), base_url=HOST) as client:
        metadata = client.get(METADATA)
        assert metadata.status_code == 200
        assert metadata.json()["resource"] == RESOURCE
        assert metadata.json()["authorization_servers"] == [ISSUER]

        def rpc(method: str, params=None, auth=None):
            return client.post(
                MCP_PATH,
                headers=auth if auth is not None else headers(),
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
            )

        missing = rpc("tools/list", auth={})
        assert missing.status_code == 401
        assert HOST + METADATA in missing.headers["www-authenticate"]
        assert rpc("tools/list", auth=headers(aud=HOST)).status_code == 401
        assert rpc("tools/list", auth=headers(sub="other-user")).status_code == 401
        assert rpc("tools/list", auth=headers(scope="other:scope")).status_code == 403
        assert (
            rpc("tools/list", auth={**headers(), "Origin": "https://other.example"}).status_code
            == 403
        )

        initialized = rpc(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "integration-test", "version": "1"},
            },
        )
        assert initialized.json()["result"]["serverInfo"]["name"] == "Talk2Database"
        tools = rpc("tools/list").json()["result"]["tools"]
        assert {tool["name"] for tool in tools} == {
            "list_tables",
            "describe_table",
            "query_database",
        }
        assert all(tool["annotations"]["readOnlyHint"] for tool in tools)

        tables = rpc("tools/call", {"name": "list_tables"}).json()["result"]["structuredContent"]
        assert tables == {"tables": [{"schema": "public", "name": "orders"}], "next_offset": None}
        describe = rpc(
            "tools/call",
            {
                "name": "describe_table",
                "arguments": {"schema_name": "public", "table_name": "orders"},
            },
        ).json()["result"]["structuredContent"]
        assert describe["primary_key"] == ["id"]
        read_schema.assert_awaited_with(12, user, session)

        def query(sql: str):
            return rpc(
                "tools/call",
                {"name": "query_database", "arguments": {"sql": sql, "max_rows": 100}},
            ).json()["result"]

        assert query("DELETE FROM orders")["isError"]
        run.assert_not_called()
        result = query("SELECT 1")["structuredContent"]
        session.get.assert_awaited_with(User, 7)
        load_connector.assert_awaited_with(session, 12, user)
        assert run.call_args.args[1] == 2
        assert result["rows"] == [] and result["row_count"] == 0 and result["truncated"]

        user.is_active = False
        run.reset_mock()
        assert query("SELECT 1")["isError"]
        run.assert_not_called()
