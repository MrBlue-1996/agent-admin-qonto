"""Journal append-only de chaque appel d'outil de l'agent — `tool_call_logs`.

Une ligne par appel d'outil exécuté dans la boucle agent (`src/agent/loop.py`),
avec l'entrée et la sortie complètes. Sert à trois choses : debug/audit
forensique, analytics d'usage (repérer les outils morts à retirer du prompt) et
base de rejeu pour les evals.

On garde la sortie en entier, même volumineuse ; la croissance est bornée par
une purge des lignes de plus de 30 jours (voir `src/dashboard/cron.py`).
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from src.models.tenant import Base


class ToolCallLog(Base):
    __tablename__ = "tool_call_logs"
    __table_args__ = (
        Index("ix_tool_call_logs_created_at", "created_at"),
        Index("ix_tool_call_logs_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"))
    tool_name: Mapped[str] = mapped_column(String(80))
    tool_use_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16))  # "ok" | "error" | "unknown_tool"
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    output_bytes: Mapped[int] = mapped_column(Integer, default=0)
    input_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    output_json: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    context: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
    )
