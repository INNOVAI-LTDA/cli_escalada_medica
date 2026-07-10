"""Testes do boundary de auditoria de alertas (MVP Fase 6).

Cobertura: 8 testes boundary (N7 E6 -- funcao nunca levanta, sempre
retorna contagem ou DataFrame vazio) para
:func:`src.alerts.audit.append_audit_entry` e
:func:`src.alerts.audit.read_audit_history`.

LGPD: testes nao carregam ``data/new/*.xlsx``. Usam um ``data_layer``
monkey-patched com DataFrames sinteticos em memoria.

Pattern: espelha ``tests/test_alerts_persistence.py`` (Fase 5).
"""
from __future__ import annotations

import logging

import pandas as pd
import pytest

import src.data_layer as data_layer
from src.alerts import audit

AUDIT_COLS = [
    "audit_id", "alert_id", "action", "actor", "timestamp", "payload",
]


def _empty_audit_log() -> pd.DataFrame:
    """Schema 6-col de ``alert_audit_log`` (Fase 6)."""
    return pd.DataFrame(columns=AUDIT_COLS)


@pytest.fixture
def fake_data_layer(monkeypatch: pytest.MonkeyPatch):
    """Substitui ``load_table`` / ``append_row`` / ``next_id`` por stubs in-memory.

    Espelha ``tests/test_alerts_persistence.py:fake_data_layer``.
    """
    state: dict = {
        "alert_audit_log": _empty_audit_log(),
        "calls": {"append_row": [], "next_id": []},
        "next_id_counter": {"audit_new": 0},
        "fail_on_next": None,
        "fail_on": None,
    }

    def _load_table(name: str) -> pd.DataFrame:
        return state[name]

    def _append_row(table: str, row: dict) -> None:
        if state["fail_on_next"] is not None and state["fail_on"] in (None, "append"):
            exc_cls, exc_msg = state["fail_on_next"]
            state["fail_on_next"] = None
            state["fail_on"] = None
            raise exc_cls(exc_msg)
        state["calls"]["append_row"].append({"table": table, "row": row})
        df = state[table]
        new_row = pd.DataFrame([row])
        for col in df.columns:
            if col not in new_row.columns:
                new_row[col] = pd.NA
        for col in new_row.columns:
            if col not in df.columns:
                df[col] = pd.NA
        aligned_new = new_row[df.columns]
        state[table] = pd.concat([df, aligned_new], ignore_index=True)

    def _next_id(prefix: str) -> str:
        if state["fail_on_next"] is not None and state["fail_on"] in (None, "next_id"):
            exc_cls, exc_msg = state["fail_on_next"]
            state["fail_on_next"] = None
            state["fail_on"] = None
            raise exc_cls(exc_msg)
        state["next_id_counter"][prefix] = state["next_id_counter"].get(prefix, 0) + 1
        return f"{prefix}_{state['next_id_counter'][prefix]:03d}"

    monkeypatch.setattr(data_layer, "load_table", _load_table, raising=False)
    monkeypatch.setattr(data_layer, "append_row", _append_row, raising=False)
    monkeypatch.setattr(data_layer, "next_id", _next_id, raising=False)
    return state


# ---------------------------------------------------------------------------
# 1: insert basico
# ---------------------------------------------------------------------------


def test_append_audit_entry_com_state_vazio_retorna_1(
    fake_data_layer: dict,
):
    """1 append com state vazio => retorna 1 + 1 row inserida."""
    result = audit.append_audit_entry(
        alert_id="jorn_abc",
        action="created",
        actor="sync_alerts",
        payload={"category": "Sessao perdida (injetavel)", "severity": "high"},
    )
    assert result == 1
    assert len(fake_data_layer["calls"]["append_row"]) == 1
    call = fake_data_layer["calls"]["append_row"][0]
    assert call["table"] == "alert_audit_log"
    row = call["row"]
    assert row["alert_id"] == "jorn_abc"
    assert row["action"] == "created"
    assert row["actor"] == "sync_alerts"
    assert row["audit_id"].startswith("audit_new_")
    assert "timestamp" in row


# ---------------------------------------------------------------------------
# 2: 3 appends seguidos = 3 rows, audit_id unicos
# ---------------------------------------------------------------------------


def test_append_audit_entry_3x_seguidas_gera_3_rows(
    fake_data_layer: dict,
):
    """3 appends => 3 rows com audit_id unicos."""
    for action in ("justified", "closed", "reopened"):
        result = audit.append_audit_entry(
            alert_id="jorn_xyz",
            action=action,
            actor="dra.ana",
            payload={"text": "viagem 2026-08-01"},
        )
        assert result == 1
    assert len(fake_data_layer["calls"]["append_row"]) == 3
    audit_ids = [
        call["row"]["audit_id"]
        for call in fake_data_layer["calls"]["append_row"]
    ]
    assert len(set(audit_ids)) == 3, f"audit_id devem ser unicos; got {audit_ids}"


# ---------------------------------------------------------------------------
# 3: payload serializado como JSON UTF-8 (acentos PT-BR)
# ---------------------------------------------------------------------------


def test_append_audit_entry_payload_serializado_como_json_utf8(
    fake_data_layer: dict,
):
    """Payload dict e' serializado via json.dumps com UTF-8 (acentos)."""
    payload = {
        "category": "Sessao perdida (injetavel)",
        "owner_role": "enfermagem",
        "description": "Viagem com retorno em 2026-08-01",
    }
    audit.append_audit_entry(
        alert_id="jorn_accents",
        action="justified",
        actor="dra.ana",
        payload=payload,
    )
    row = fake_data_layer["calls"]["append_row"][0]["row"]
    # ``payload`` ja' e' string JSON (serializado antes de append_row).
    import json as _json
    decoded = _json.loads(row["payload"])
    assert decoded == payload
    assert "Sessao" in row["payload"]  # acentos preservados
    assert "enfermagem" in row["payload"]


# ---------------------------------------------------------------------------
# 4: read_audit_history vazio
# ---------------------------------------------------------------------------


def test_read_audit_history_com_state_vazio_retorna_dataframe_vazio(
    fake_data_layer: dict,
):
    """0 rows => DataFrame com 6 colunas mas vazio."""
    history = audit.read_audit_history("jorn_never_existed")
    assert history.empty
    assert list(history.columns) == AUDIT_COLS


# ---------------------------------------------------------------------------
# 5: read_audit_history popula e ordena DESC
# ---------------------------------------------------------------------------


def test_read_audit_history_populado_ordena_desc_por_timestamp(
    fake_data_layer: dict,
):
    """3 rows com timestamps diferentes => retorna 3 rows ordenadas DESC."""
    rows_in = [
        {"audit_id": "audit_new_001", "alert_id": "jorn_h1", "action": "created",
         "actor": "sync_alerts", "timestamp": "2026-07-09 10:00:00",
         "payload": '{"category": "x"}'},
        {"audit_id": "audit_new_002", "alert_id": "jorn_h1", "action": "justified",
         "actor": "dra.ana", "timestamp": "2026-07-09 11:00:00",
         "payload": '{"text": "viagem"}'},
        {"audit_id": "audit_new_003", "alert_id": "jorn_h1", "action": "closed",
         "actor": "dra.ana", "timestamp": "2026-07-09 12:00:00",
         "payload": '{}'},
    ]
    rows_other = [
        {"audit_id": "audit_new_004", "alert_id": "jorn_other", "action": "created",
         "actor": "sync_alerts", "timestamp": "2026-07-09 09:00:00",
         "payload": '{}'},
    ]
    fake_data_layer["alert_audit_log"] = pd.DataFrame(rows_in + rows_other)

    history = audit.read_audit_history("jorn_h1")
    assert len(history) == 3
    # Ordenado DESC por timestamp -- 003, 002, 001.
    assert list(history["audit_id"]) == ["audit_new_003", "audit_new_002", "audit_new_001"]


# ---------------------------------------------------------------------------
# 6: FileNotFoundError em append_row
# ---------------------------------------------------------------------------


def test_append_audit_entry_file_not_found_loga_e_retorna_0(
    fake_data_layer: dict, caplog: pytest.LogCaptureFixture,
):
    """FileNotFoundError no append_row => logger.error PT-BR, retorna 0."""
    fake_data_layer["fail_on_next"] = (FileNotFoundError, "arquivo sumiu")
    fake_data_layer["fail_on"] = "append"

    with caplog.at_level(logging.ERROR, logger="src.alerts.audit"):
        result = audit.append_audit_entry(
            alert_id="jorn_x",
            action="created",
            actor="sync_alerts",
            payload={"x": 1},
        )

    assert result == 0
    error_msgs = [
        r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR
    ]
    assert any(
        "alert_audit_log" in m.lower() or "audit" in m.lower()
        for m in error_msgs
    ), f"Esperado log PT-BR mencionando audit; got {error_msgs}"
    assert any(
        "arquivo" in m.lower() or "pasta" in m.lower()
        for m in error_msgs
    ), f"Esperado log PT-BR com 'arquivo'/'pasta'; got {error_msgs}"


# ---------------------------------------------------------------------------
# 7: PermissionError em read
# ---------------------------------------------------------------------------


def test_read_audit_history_permission_error_retorna_vazio(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
):
    """PermissionError no load_table => logger.error, retorna DataFrame vazio."""
    def _boom(name: str) -> pd.DataFrame:
        raise PermissionError("sem permissao")

    monkeypatch.setattr(data_layer, "load_table", _boom, raising=False)

    with caplog.at_level(logging.ERROR, logger="src.alerts.audit"):
        history = audit.read_audit_history("jorn_x")

    assert history.empty
    assert list(history.columns) == AUDIT_COLS
    error_msgs = [
        r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR
    ]
    assert any("permiss" in m.lower() for m in error_msgs), (
        f"Esperado log PT-BR com 'permiss'; got {error_msgs}"
    )


# ---------------------------------------------------------------------------
# 8: ValueError em append_row (schema mismatch)
# ---------------------------------------------------------------------------


def test_append_audit_entry_value_error_loga_e_retorna_0(
    fake_data_layer: dict, caplog: pytest.LogCaptureFixture,
):
    """ValueError no append (schema mismatch) => logger.error PT-BR."""
    fake_data_layer["fail_on_next"] = (ValueError, "schema mismatch")
    fake_data_layer["fail_on"] = "append"

    with caplog.at_level(logging.ERROR, logger="src.alerts.audit"):
        result = audit.append_audit_entry(
            alert_id="jorn_x",
            action="created",
            actor="sync_alerts",
            payload={"x": 1},
        )

    assert result == 0
    error_msgs = [
        r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR
    ]
    assert any(
        "dados" in m.lower() or "schema" in m.lower() or "invalido" in m.lower()
        for m in error_msgs
    ), f"Esperado log PT-BR; got {error_msgs}"


# ---------------------------------------------------------------------------
# bonus: payload nao-dict rejeitado
# ---------------------------------------------------------------------------


def test_append_audit_entry_payload_nao_dict_retorna_0(
    fake_data_layer: dict, caplog: pytest.LogCaptureFixture,
):
    """Payload como lista/string (bug de caller) => logger.error, retorna 0."""
    with caplog.at_level(logging.ERROR, logger="src.alerts.audit"):
        result = audit.append_audit_entry(
            alert_id="jorn_x",
            action="created",
            actor="sync_alerts",
            payload=["nope"],  # type: ignore[arg-type]
        )
    assert result == 0
    assert fake_data_layer["calls"]["append_row"] == []
