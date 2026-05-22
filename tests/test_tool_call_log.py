"""Tests du journal des appels d'outils (B-004).

Deux niveaux, comme le reste du repo :
  - fonctions pures (construction de ligne, timing de purge) testées sans DB ;
  - logique de suppression de la purge testée via la session du fixture.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.cron import _seconds_until_next_purge, purge_tool_call_logs
from src.models.tool_call_log import ToolCallLog
from src.observability.tool_call_log import _build_row


# --- _build_row : pur, sans DB --------------------------------------------


def test_build_row_computes_output_bytes_and_is_json_safe() -> None:
    from decimal import Decimal

    tid = uuid.uuid4()
    result = {
        "amount": Decimal("1.50"),
        "when": datetime(2026, 5, 21, 9, 30, tzinfo=UTC),
        "items": [1, 2, 3],
    }
    row = _build_row(
        tenant_id=tid,
        tool_name="qonto_list_invoices",
        tool_use_id="toolu_1",
        tool_input={"limit": 5},
        result=result,
        status="ok",
        duration_ms=42,
        context="agent_loop_tool",
    )

    assert row.tenant_id == tid
    assert row.tool_name == "qonto_list_invoices"
    assert row.tool_use_id == "toolu_1"
    assert row.status == "ok"
    assert row.duration_ms == 42
    assert row.input_json == {"limit": 5}
    # output_bytes = taille réelle de la réponse sérialisée
    assert row.output_bytes == len(json.dumps(result, default=str))
    # types non-JSON rendus sûrs (Decimal/datetime -> str), insertion ne peut pas planter
    assert row.output_json["amount"] == "1.50"
    assert isinstance(row.output_json["when"], str)
    assert row.output_json["items"] == [1, 2, 3]


def test_build_row_coerces_str_tenant_to_uuid() -> None:
    tid = uuid.uuid4()
    row = _build_row(
        tenant_id=str(tid),
        tool_name="x",
        tool_use_id=None,
        tool_input={},
        result={"error": "boom"},
        status="error",
        duration_ms=0,
        context="agent_loop_tool",
    )
    assert row.tenant_id == tid
    assert row.status == "error"


# --- _seconds_until_next_purge : pur, sans DB -----------------------------


def test_seconds_until_next_purge_before_4h() -> None:
    now = datetime(2026, 5, 21, 3, 0, 0, tzinfo=UTC)
    assert _seconds_until_next_purge(now) == 3600


def test_seconds_until_next_purge_after_4h() -> None:
    now = datetime(2026, 5, 21, 14, 0, 0, tzinfo=UTC)
    assert _seconds_until_next_purge(now) == (24 - 14 + 4) * 3600


def test_seconds_until_next_purge_at_exactly_4h() -> None:
    now = datetime(2026, 5, 21, 4, 0, 0, tzinfo=UTC)
    assert _seconds_until_next_purge(now) == 24 * 3600


# --- purge : logique de suppression, via la session du fixture -------------


async def test_purge_deletes_only_rows_older_than_retention(db_session: AsyncSession) -> None:
    tid = uuid.uuid4()
    now = datetime(2026, 5, 21, 12, 0, 0, tzinfo=UTC)
    db_session.add_all(
        [
            ToolCallLog(
                tenant_id=tid,
                tool_name="vieux",
                status="ok",
                duration_ms=1,
                output_bytes=2,
                created_at=now - timedelta(days=31),
            ),
            ToolCallLog(
                tenant_id=tid,
                tool_name="recent",
                status="ok",
                duration_ms=1,
                output_bytes=2,
                created_at=now - timedelta(days=5),
            ),
        ]
    )
    await db_session.flush()

    deleted = await purge_tool_call_logs(db_session, now=now)

    assert deleted == 1
    rows = (await db_session.execute(select(ToolCallLog))).scalars().all()
    assert [r.tool_name for r in rows] == ["recent"]
