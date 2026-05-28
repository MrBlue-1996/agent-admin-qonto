import uuid

from fastapi import HTTPException

import src.websocket.server as ws_server
from src.dashboard.sync_fetch import _is_qonto_not_found
from src.qonto import api_client, gateway
from src.qonto.gateway import qonto_gateway
from src.websocket.protocol import WSCommand, WSResponse


def _cmd(method="GET", endpoint="/quotes", **kw):
    return WSCommand(id="req-1", method=method, endpoint=endpoint, **kw)


async def test_routes_via_oauth_when_token_present(monkeypatch):
    async def fake_token(_):
        return "acc-tok"

    captured = {}

    async def fake_fetch(token, method, endpoint, body=None, query=None):
        captured.update(token=token, method=method, endpoint=endpoint)
        return {"quotes": []}

    async def proxy_boom(*a, **k):
        raise AssertionError("le proxy ne doit PAS être appelé quand un token existe")

    monkeypatch.setattr(gateway, "get_valid_access_token", fake_token)
    monkeypatch.setattr(api_client, "api_fetch", fake_fetch)
    monkeypatch.setattr(ws_server.ws_manager, "send_command", proxy_boom)

    resp = await qonto_gateway.send_command(uuid.uuid4(), _cmd(method="POST", endpoint="/quotes", body={"x": 1}))

    assert resp.status == 200
    assert resp.data == {"quotes": []}
    assert captured == {"token": "acc-tok", "method": "POST", "endpoint": "/quotes"}


async def test_falls_back_to_proxy_when_no_token(monkeypatch):
    tid = uuid.uuid4()

    async def no_token(_):
        return None

    called = {}

    async def fake_send(tenant_id, command):
        called.update(tenant_id=tenant_id, endpoint=command.endpoint)
        return WSResponse(id=command.id, status=200, data={"via": "proxy"})

    monkeypatch.setattr(gateway, "get_valid_access_token", no_token)
    monkeypatch.setattr(ws_server.ws_manager, "send_command", fake_send)

    resp = await qonto_gateway.send_command(tid, _cmd(endpoint="/quotes"))

    assert resp.data == {"via": "proxy"}
    assert called["tenant_id"] == str(tid)  # proxy attend une chaîne


async def test_404_maps_to_error_recognised_as_not_found(monkeypatch):
    async def fake_token(_):
        return "tok"

    async def fake_fetch(*a, **k):
        raise HTTPException(status_code=404, detail=[{"code": "not_found"}])

    monkeypatch.setattr(gateway, "get_valid_access_token", fake_token)
    monkeypatch.setattr(api_client, "api_fetch", fake_fetch)

    resp = await qonto_gateway.send_command(uuid.uuid4(), _cmd(endpoint="/invoices"))

    assert resp.error is not None
    assert _is_qonto_not_found(resp.error)


async def test_health_short_circuited_for_oauth_tenant(monkeypatch):
    async def fake_token(_):
        return "tok"

    async def fetch_boom(*a, **k):
        raise AssertionError("api_fetch ne doit PAS être appelé pour /health")

    monkeypatch.setattr(gateway, "get_valid_access_token", fake_token)
    monkeypatch.setattr(api_client, "api_fetch", fetch_boom)

    resp = await qonto_gateway.send_command(uuid.uuid4(), _cmd(method="GET", endpoint="/health"))

    assert resp.status == 200
