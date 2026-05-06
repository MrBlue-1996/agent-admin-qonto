"""Tests for WebSocket protocol, manager, and round-trip communication."""

import asyncio
import logging
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.websocket.protocol import WSCommand, WSResponse
from src.websocket.server import WSManager, websocket_endpoint

# ---------------------------------------------------------------------------
# Protocol serialization tests
# ---------------------------------------------------------------------------


class TestWSCommandSerialization:
    def test_minimal_command(self):
        cmd = WSCommand(id="abc", method="GET", endpoint="/health")
        assert cmd.id == "abc"
        assert cmd.method == "GET"
        assert cmd.endpoint == "/health"
        assert cmd.body is None
        assert cmd.query is None

    def test_full_command(self):
        cmd = WSCommand(
            id="req-1",
            method="POST",
            endpoint="/quotes",
            body={"amount": 100},
            query={"page": 1},
        )
        assert cmd.body == {"amount": 100}
        assert cmd.query == {"page": 1}

    def test_command_json_round_trip(self):
        cmd = WSCommand(id="x", method="DELETE", endpoint="/items/5")
        json_str = cmd.model_dump_json()
        restored = WSCommand.model_validate_json(json_str)
        assert restored == cmd

    def test_command_with_body_json_round_trip(self):
        cmd = WSCommand(
            id="y",
            method="PATCH",
            endpoint="/clients/1",
            body={"name": "Acme"},
            query={"dry_run": "true"},
        )
        json_str = cmd.model_dump_json()
        restored = WSCommand.model_validate_json(json_str)
        assert restored == cmd


class TestWSResponseSerialization:
    def test_success_response(self):
        resp = WSResponse(id="abc", status=200, data={"ok": True})
        assert resp.id == "abc"
        assert resp.status == 200
        assert resp.data == {"ok": True}
        assert resp.error is None

    def test_error_response(self):
        resp = WSResponse(id="abc", status=503, error="Proxy not connected")
        assert resp.status == 503
        assert resp.error == "Proxy not connected"
        assert resp.data is None

    def test_response_json_round_trip(self):
        resp = WSResponse(id="r1", status=200, data={"list": [1, 2, 3]})
        json_str = resp.model_dump_json()
        restored = WSResponse.model_validate_json(json_str)
        assert restored == resp

    def test_error_response_json_round_trip(self):
        resp = WSResponse(id="r2", status=500, error="Something broke")
        json_str = resp.model_dump_json()
        restored = WSResponse.model_validate_json(json_str)
        assert restored == resp


# ---------------------------------------------------------------------------
# WSManager tests
# ---------------------------------------------------------------------------


class TestWSManager:
    def test_initial_state(self):
        manager = WSManager()
        assert manager.connections == {}

    @pytest.mark.asyncio
    async def test_connect_stores_websocket(self):
        manager = WSManager()
        mock_ws = AsyncMock()
        await manager.connect("tenant-1", mock_ws)
        assert "tenant-1" in manager.connections
        assert manager.connections["tenant-1"] is mock_ws
        mock_ws.accept.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_connect_replaces_existing(self):
        manager = WSManager()
        ws1 = AsyncMock()
        ws2 = AsyncMock()
        await manager.connect("tenant-1", ws1)
        await manager.connect("tenant-1", ws2)
        assert manager.connections["tenant-1"] is ws2

    def test_disconnect_removes_tenant(self):
        manager = WSManager()
        mock_ws = MagicMock()
        manager.connections["tenant-1"] = mock_ws
        manager.disconnect("tenant-1")
        assert "tenant-1" not in manager.connections

    def test_disconnect_missing_tenant_no_error(self):
        manager = WSManager()
        # Should not raise
        manager.disconnect("nonexistent-tenant")

    @pytest.mark.asyncio
    async def test_send_command_no_proxy_returns_503(self):
        manager = WSManager()
        cmd = WSCommand(id="req-1", method="GET", endpoint="/health")
        response = await manager.send_command("missing-tenant", cmd)
        assert response.status == 503
        assert response.id == "req-1"
        assert "not connected" in (response.error or "").lower()

    @pytest.mark.asyncio
    async def test_send_command_sends_and_receives(self):
        manager = WSManager()
        cmd = WSCommand(id="req-2", method="GET", endpoint="/quotes")
        expected_response = WSResponse(id="req-2", status=200, data={"quotes": []})

        mock_ws = AsyncMock()
        mock_ws.receive_text = AsyncMock(return_value=expected_response.model_dump_json())
        manager.connections["tenant-1"] = mock_ws

        response = await manager.send_command("tenant-1", cmd)

        mock_ws.send_text.assert_awaited_once_with(cmd.model_dump_json())
        assert response.status == 200
        assert response.id == "req-2"
        assert response.data == {"quotes": []}

    @pytest.mark.asyncio
    async def test_send_command_timeout_closes_ws(self):
        """On a 35s timeout, the manager must drop the WS *and* close it on
        the wire so the proxy's read loop breaks and reconnects fast.
        Otherwise the connection becomes a ghost: server thinks it's gone,
        proxy thinks it's still healthy, no recovery."""
        manager = WSManager()
        cmd = WSCommand(id="t1", method="GET", endpoint="/quotes")

        mock_ws = AsyncMock()
        # asyncio.wait_for re-raises whatever the wrapped coroutine raises;
        # raising TimeoutError directly hits the same except branch.
        mock_ws.receive_text = AsyncMock(side_effect=TimeoutError())
        manager.connections["tenant-1"] = mock_ws

        response = await manager.send_command("tenant-1", cmd)

        assert response.status == 504
        assert "tenant-1" not in manager.connections
        mock_ws.close.assert_awaited()

    @pytest.mark.asyncio
    async def test_send_command_serialises_concurrent_calls_per_tenant(self):
        """Two concurrent send_command on the same tenant must NOT have their
        send_text/receive_text frames interleaved — the responses would get
        scrambled and the user would receive someone else's data.

        We assert the second call only starts its receive_text after the
        first one has fully returned."""
        manager = WSManager()

        order: list[str] = []
        first_response = WSResponse(id="a", status=200, data={"who": "a"}).model_dump_json()
        second_response = WSResponse(id="b", status=200, data={"who": "b"}).model_dump_json()
        responses = iter([first_response, second_response])

        send_started = asyncio.Event()
        first_can_finish = asyncio.Event()

        async def fake_send_text(payload: str) -> None:
            order.append(f"send:{payload[:30]}")
            send_started.set()

        async def fake_receive_text() -> str:
            payload = next(responses)
            order.append(f"recv:{payload[:30]}")
            # Block the FIRST receive until the test releases it, so if there
            # were no lock the second send would slip in between.
            if "a" in payload:
                await first_can_finish.wait()
            return payload

        mock_ws = AsyncMock()
        mock_ws.send_text = AsyncMock(side_effect=fake_send_text)
        mock_ws.receive_text = AsyncMock(side_effect=fake_receive_text)
        manager.connections["tenant-1"] = mock_ws

        cmd_a = WSCommand(id="a", method="GET", endpoint="/a")
        cmd_b = WSCommand(id="b", method="GET", endpoint="/b")

        task_a = asyncio.create_task(manager.send_command("tenant-1", cmd_a))
        await send_started.wait()
        task_b = asyncio.create_task(manager.send_command("tenant-1", cmd_b))
        # Give task_b a chance to (wrongly) advance if there's no lock.
        await asyncio.sleep(0.05)
        first_can_finish.set()

        resp_a, resp_b = await asyncio.gather(task_a, task_b)

        assert resp_a.id == "a"
        assert resp_b.id == "b"
        # Strict per-tenant ordering: send-a, recv-a, send-b, recv-b.
        assert order[0].startswith("send:") and '"id":"a"' in order[0]
        assert order[1].startswith("recv:") and '"id":"a"' in order[1]
        assert order[2].startswith("send:") and '"id":"b"' in order[2]
        assert order[3].startswith("recv:") and '"id":"b"' in order[3]

    @pytest.mark.asyncio
    async def test_disconnect_clears_lock(self):
        """Locks must be cleaned up on disconnect to avoid an unbounded
        dict growth across tenant churn."""
        manager = WSManager()
        mock_ws = AsyncMock()
        await manager.connect("tenant-x", mock_ws)
        # Force the lock to be created.
        manager._lock_for("tenant-x")
        assert "tenant-x" in manager._locks
        manager.disconnect("tenant-x")
        assert "tenant-x" not in manager._locks


# ---------------------------------------------------------------------------
# Protocol round-trip test (command -> serialise -> deserialise -> response)
# ---------------------------------------------------------------------------


class TestProtocolRoundTrip:
    def test_command_to_response_round_trip(self):
        """Simulate what happens over the wire: command is sent as JSON,
        proxy deserialises it, executes, returns WSResponse as JSON."""
        # Cloud side: create and serialise command
        original_cmd = WSCommand(
            id="rt-1",
            method="POST",
            endpoint="/invoices",
            body={"client_id": "c1", "amount": 500},
        )
        wire_cmd = original_cmd.model_dump_json()

        # Proxy side: deserialise, process
        received_cmd = WSCommand.model_validate_json(wire_cmd)
        assert received_cmd.id == "rt-1"
        assert received_cmd.body == {"client_id": "c1", "amount": 500}

        # Proxy side: build response and serialise
        proxy_response = WSResponse(id=received_cmd.id, status=201, data={"invoice_id": "inv-99"})
        wire_resp = proxy_response.model_dump_json()

        # Cloud side: deserialise response
        final_response = WSResponse.model_validate_json(wire_resp)
        assert final_response.id == "rt-1"
        assert final_response.status == 201
        assert final_response.data == {"invoice_id": "inv-99"}

    def test_error_round_trip(self):
        """Error response propagates cleanly over the wire."""
        cmd = WSCommand(id="rt-err", method="GET", endpoint="/nope")
        wire_cmd = cmd.model_dump_json()
        received_cmd = WSCommand.model_validate_json(wire_cmd)

        error_resp = WSResponse(id=received_cmd.id, status=404, error="Not found")
        wire_resp = error_resp.model_dump_json()

        final = WSResponse.model_validate_json(wire_resp)
        assert final.status == 404
        assert final.error == "Not found"


# ---------------------------------------------------------------------------
# WebSocket endpoint auth tests
# ---------------------------------------------------------------------------


def _make_ws(*, auth_header: str | None = None, query_token: str | None = None, client_host: str = "1.2.3.4"):
    """Build a mock WebSocket configured for the auth-flow tests."""
    ws = AsyncMock()

    headers = {"authorization": auth_header} if auth_header is not None else {}
    ws.headers = MagicMock()
    ws.headers.get = lambda k, default=None: headers.get(k.lower(), default)

    qp = {"token": query_token} if query_token is not None else {}
    ws.query_params = MagicMock()
    ws.query_params.get = lambda k, default=None: qp.get(k, default)

    ws.client = MagicMock()
    ws.client.host = client_host
    return ws


def _patch_get_db(proxy_conn):
    """Patch src.websocket.server.get_db to yield a mock session whose
    select() returns ``proxy_conn`` (or None)."""
    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none = MagicMock(return_value=proxy_conn)
    mock_session.execute = AsyncMock(return_value=mock_result)

    async def fake_get_db():
        yield mock_session

    return patch("src.websocket.server.get_db", side_effect=lambda: fake_get_db())


class _AuthAcceptedError(Exception):
    """Raised inside ws_manager.connect to short-circuit the test once the
    auth flow has succeeded — we don't want to enter the keepalive loop."""


class TestWebSocketEndpointAuth:
    """Verify the auth flow on /ws/{tenant_id} — header-first, deprecated
    query-string fallback, audit log on failure, malformed UUID handling."""

    @pytest.mark.asyncio
    async def test_rejects_when_no_token(self, caplog):
        ws = _make_ws()
        tenant_id = str(uuid.uuid4())
        with _patch_get_db(proxy_conn=None), caplog.at_level(logging.WARNING, logger="src.websocket.server"):
            await websocket_endpoint(ws, tenant_id)

        ws.close.assert_awaited_once_with(code=4001)
        assert any("WS auth failed" in r.message for r in caplog.records)

    @pytest.mark.asyncio
    async def test_rejects_when_wrong_token(self, caplog):
        ws = _make_ws(auth_header="Bearer wrong-token")
        tenant_id = str(uuid.uuid4())
        proxy_conn = MagicMock()
        proxy_conn.shared_token_hash = "stored-hash"

        with (
            _patch_get_db(proxy_conn=proxy_conn),
            patch("src.websocket.server.verify_token", return_value=False),
            caplog.at_level(logging.WARNING, logger="src.websocket.server"),
        ):
            await websocket_endpoint(ws, tenant_id)

        ws.close.assert_awaited_once_with(code=4001)
        assert any("WS auth failed" in r.message for r in caplog.records)

    @pytest.mark.asyncio
    async def test_rejects_malformed_tenant_id_without_hitting_db(self, caplog):
        ws = _make_ws(auth_header="Bearer some-token")

        # Track whether get_db was called — it must NOT be, since we should
        # bail out on malformed UUID before any DB roundtrip.
        with (
            patch("src.websocket.server.get_db") as mock_get_db,
            caplog.at_level(logging.WARNING, logger="src.websocket.server"),
        ):
            await websocket_endpoint(ws, "not-a-uuid")

        ws.close.assert_awaited_once_with(code=4001)
        mock_get_db.assert_not_called()
        assert any("malformed tenant_id" in r.message for r in caplog.records)

    @pytest.mark.asyncio
    async def test_accepts_token_via_authorization_header(self):
        ws = _make_ws(auth_header="Bearer good-token-abc")
        tenant_id = str(uuid.uuid4())
        proxy_conn = MagicMock()
        proxy_conn.shared_token_hash = "stored-hash"

        with (
            _patch_get_db(proxy_conn=proxy_conn),
            patch("src.websocket.server.verify_token", return_value=True) as mock_verify,
            patch.object(
                __import__("src.websocket.server", fromlist=["ws_manager"]).ws_manager,
                "connect",
                AsyncMock(side_effect=_AuthAcceptedError),
            ) as mock_connect,
            pytest.raises(_AuthAcceptedError),
        ):
            await websocket_endpoint(ws, tenant_id)

        # verify_token was called with the bearer token, not None
        mock_verify.assert_called_once()
        called_token, called_hash = mock_verify.call_args.args
        assert called_token == "good-token-abc"
        assert called_hash == "stored-hash"
        # ws_manager.connect was reached → auth succeeded
        mock_connect.assert_awaited_once()
        # close was NOT called for auth failure
        assert not any(call.kwargs.get("code") == 4001 for call in ws.close.await_args_list)

    @pytest.mark.asyncio
    async def test_accepts_token_via_deprecated_query_string_with_warning(self, caplog):
        ws = _make_ws(query_token="legacy-token")
        tenant_id = str(uuid.uuid4())
        proxy_conn = MagicMock()
        proxy_conn.shared_token_hash = "stored-hash"

        with (
            _patch_get_db(proxy_conn=proxy_conn),
            patch("src.websocket.server.verify_token", return_value=True) as mock_verify,
            patch.object(
                __import__("src.websocket.server", fromlist=["ws_manager"]).ws_manager,
                "connect",
                AsyncMock(side_effect=_AuthAcceptedError),
            ),
            caplog.at_level(logging.WARNING, logger="src.websocket.server"),
            pytest.raises(_AuthAcceptedError),
        ):
            await websocket_endpoint(ws, tenant_id)

        # Auth still works …
        mock_verify.assert_called_once()
        assert mock_verify.call_args.args[0] == "legacy-token"
        # … but a deprecation warning was logged for ops to monitor.
        assert any("deprecated query-string token" in r.message for r in caplog.records)

    @pytest.mark.asyncio
    async def test_header_takes_precedence_over_query_string(self):
        # Both presented: the bearer header wins; the query token is ignored.
        ws = _make_ws(auth_header="Bearer header-token", query_token="legacy-token")
        tenant_id = str(uuid.uuid4())
        proxy_conn = MagicMock()
        proxy_conn.shared_token_hash = "stored-hash"

        with (
            _patch_get_db(proxy_conn=proxy_conn),
            patch("src.websocket.server.verify_token", return_value=True) as mock_verify,
            patch.object(
                __import__("src.websocket.server", fromlist=["ws_manager"]).ws_manager,
                "connect",
                AsyncMock(side_effect=_AuthAcceptedError),
            ),
            pytest.raises(_AuthAcceptedError),
        ):
            await websocket_endpoint(ws, tenant_id)

        mock_verify.assert_called_once()
        assert mock_verify.call_args.args[0] == "header-token"

    @pytest.mark.asyncio
    async def test_empty_bearer_token_falls_back_to_query_string(self):
        # "Bearer " with nothing after must NOT count as a header token, and
        # must NOT mask a present query-string token (this is the case when
        # an old proxy reuses the connection URL).
        ws = _make_ws(auth_header="Bearer   ", query_token="legacy-token")
        tenant_id = str(uuid.uuid4())
        proxy_conn = MagicMock()
        proxy_conn.shared_token_hash = "stored-hash"

        with (
            _patch_get_db(proxy_conn=proxy_conn),
            patch("src.websocket.server.verify_token", return_value=True) as mock_verify,
            patch.object(
                __import__("src.websocket.server", fromlist=["ws_manager"]).ws_manager,
                "connect",
                AsyncMock(side_effect=_AuthAcceptedError),
            ),
            pytest.raises(_AuthAcceptedError),
        ):
            await websocket_endpoint(ws, tenant_id)

        assert mock_verify.call_args.args[0] == "legacy-token"
