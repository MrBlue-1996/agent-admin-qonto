"""Tests for the proxy lifespan (WebSocket auto-start)."""

import asyncio
import os
from unittest.mock import AsyncMock, patch

os.environ.setdefault("QONTO_ORGANIZATION_SLUG", "test-slug")
os.environ.setdefault("QONTO_SECRET_KEY", "test-secret")
os.environ.setdefault("SHARED_TOKEN", "test-shared-token")


async def _hang_forever() -> None:
    await asyncio.Event().wait()


def test_lifespan_calls_ws_connect():
    mock = AsyncMock(side_effect=_hang_forever)
    with patch("src.main.ws_connect", mock):
        from fastapi.testclient import TestClient

        from src.main import app

        with TestClient(app):
            mock.assert_called_once()


def test_lifespan_cancels_task_on_shutdown():
    mock = AsyncMock(side_effect=_hang_forever)
    with patch("src.main.ws_connect", mock):
        from fastapi.testclient import TestClient

        from src.main import app

        with TestClient(app):
            pass

    mock.assert_called_once()
