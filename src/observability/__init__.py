"""Modulo observability para o MAP (Fase 3 do MVP Jornada Clinica).

Captura snapshots do data layer antes/depois de operacoes criticas
e persiste eventos estruturados em JSONL para inspecao via API
REST e Streamlit. O store JSONL e' append-only por design
(equivalente ao `alert_audit_log` ja' existente no schema).

N7 (exception handling): todas as funcoes deste modulo engolem
IO errors e retornam valores neutros (lista vazia, snapshot vazio)
para nao quebrar o fluxo do wizard quando o disco esta' cheio ou o
diretorio e' read-only. Os logs estruturados vao em ``st.warning``
via :class:`src.pdf_importer.log.PdfImportLogger` que ja' trata
falhas de IO.
"""
from __future__ import annotations

from src.observability.snapshot import (
    capture_snapshot,
    compute_diff,
    has_changes,
    summarize_diff,
)
from src.observability.store import (
    DEFAULT_PATH,
    append_event,
    clear_events,
    read_events,
)
from src.observability.types import (
    EventType,
    ObservabilityEvent,
    Severity,
    new_event_id,
    now_iso,
)

__all__ = [
    "DEFAULT_PATH",
    "EventType",
    "ObservabilityEvent",
    "Severity",
    "append_event",
    "capture_snapshot",
    "clear_events",
    "compute_diff",
    "has_changes",
    "summarize_diff",
    "new_event_id",
    "now_iso",
    "read_events",
]
