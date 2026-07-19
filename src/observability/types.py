"""Tipos do modulo observability (MVP Jornada Clinica, Fase 3).

Define a dataclass ``ObservabilityEvent`` (1 linha do JSONL) e os
Literal types que restringem ``event_type`` e ``severity``.

Design notes:
- ``ObservabilityEvent`` e' frozen para garantir imutabilidade
  apos a persistencia (equivale ao ``alert_audit_log`` append-only).
- ``timestamp`` e' string ISO 8601 UTC (nao ``pd.Timestamp``) para
  que o JSONL seja portavel entre backends (CSV vs Postgres).
- ``snapshot_before``/``snapshot_after``/``diff`` sao dicts
  serializaveis (somente contagens + PKeys ordenados) para nao
  inflar o JSONL.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal, Any

# Tipos de eventos conhecidos. Extender via Literal type e' mais
# rigoroso que strings livres (mypy pega typos antes do deploy).
EventType = Literal[
    "pdf_import_started",
    "pdf_import_completed",
    "pdf_import_failed",
    "xlsx_import_started",   # placeholder para Fase 3.5
    "xlsx_import_completed",
    "xlsx_import_failed",
]

Severity = Literal["info", "warn", "error"]


@dataclass(frozen=True)
class ObservabilityEvent:
    """Um evento estruturado de observabilidade (1 linha do JSONL).

    O JSONL em ``data/observability/events.jsonl`` e' append-only
    (mesma politica do ``alert_audit_log``). Cada linha e' um JSON
    com os campos abaixo. O campo ``event_id`` e' gerado via
    :func:`src.observability.store.new_event_id` (UUID-like, prefixo
    ``obs_``) e serve para deduplicacao / referencia cruzada.
    """

    event_id: str
    event_type: EventType
    timestamp: str  # ISO 8601 UTC (gerado via :func:`now_iso`)
    severity: Severity
    source: str  # "pdf_wizard" / "xlsx_wizard" / "manual"
    summary: str  # PT-BR, ~30-80 chars, legivel no Dashboard
    # Metadata e' o "corpo" do evento. Chaves canonicas:
    # ``plan_id``, ``patient_id``, ``pdf_filename``, ``items_count``,
    # ``warnings_count``, ``status``, etc. Aceita qualquer dict
    # serializavel (str / int / float / bool / None / list / dict).
    metadata: dict[str, Any] = field(default_factory=dict)
    snapshot_before: dict[str, Any] | None = None
    snapshot_after: dict[str, Any] | None = None
    # Diff entre ``snapshot_before`` e ``snapshot_after`` (forma
    # reduzida: ``{table: {"before_count", "after_count", "added",
    # "removed"}}``). None se nao houve snapshot.
    diff: dict[str, Any] | None = None
    error: str | None = None  # mensagem de erro em caso de ``severity="error"``


def new_event_id() -> str:
    """Gera ``event_id`` unico com prefixo ``obs_``.

    Usa ``uuid.uuid4().hex[:12]`` — 12 caracteres hex (48 bits)
    dao ~2^48 IDs antes de colisao significativa (na pratica
    inesgotavel para JSONL de clinica mensal).
    """
    import uuid
    return f"obs_{uuid.uuid4().hex[:12]}"


def now_iso() -> str:
    """ISO 8601 UTC timestamp com precisao de milissegundos.

    Exemplo: ``2026-07-01T18:30:45.123Z``. Sufixo ``Z`` indica
    UTC (nao ``+00:00``) para compactar o JSONL.
    """
    now = datetime.now(timezone.utc)
    # .isoformat() produz ``+00:00`` — substituimos por ``Z``.
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"
