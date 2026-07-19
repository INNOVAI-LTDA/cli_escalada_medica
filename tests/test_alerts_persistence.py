"""Testes de boundary da camada de persistencia dos alertas (MVP Fase 5).

A camada ``src.alerts.persistence`` faz fronteira I/O com o data
layer (N7 E6). Estes testes cobrem:

  1. ``sync_alerts`` -- idempotente; cruzar as 3 tabelas
     (``expected_appointments``, ``appointments``,
     ``treatment_plan_items``) e inserir ``alerts`` com dedup por
     ``(patient_id, plan_item_id, expected_date, status='open')``.
     Re-rodar com mesmas condicoes => atualiza ``last_checked_at``
     apenas, nao duplica.
  2. N7 E6: erros de I/O sao capturados, logados em PT-BR e NAO
     propagados (retorna contagem parcial).

LGPD: testes nao carregam ``data/new/*.xlsx``. Usam um ``data_layer``
monkey-patched com DataFrames sinteticos em memoria.

Pattern: espelha ``tests/test_jornada_persistence.py`` (Fase 4).
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

import pandas as pd
import pytest

import src.data_layer as data_layer
from src.alerts import persistence

REFERENCE_DATE = date(2026, 7, 9)


# ---------------------------------------------------------------------------
# Helpers de fixture -- DataFrames sinteticos
# ---------------------------------------------------------------------------


def _empty_alerts_df() -> pd.DataFrame:
    """Schema extendido de ``alerts`` (Fase 5 -- 19 colunas)."""
    return pd.DataFrame(columns=[
        # v1 10 colunas.
        "alert_id", "patient_id", "plan_id", "category",
        "alert_type", "description", "priority", "status",
        "created_at", "comment",
        # Fase 5 9 colunas novas.
        "plan_item_id", "expected_date",
        "severity", "owner_role", "last_checked_at",
        "justification_text", "justification_by",
        "justification_at", "reopen_reason",
    ])


def _empty_expected_df() -> pd.DataFrame:
    return pd.DataFrame(columns=[
        "expected_appointment_id", "patient_id", "plan_id",
        "plan_item_id", "session_index", "expected_date",
        "actual_date", "status", "last_actual_date",
        "source", "created_at", "updated_at",
    ])


def _expected_with_one_injetavel() -> pd.DataFrame:
    """1 expected past injectable + 0 appointments.

    Data atrasada 8 dias (2026-07-01 vs REFERENCE_DATE 2026-07-09):
    passa a graca de 1 dia (regra 3) mas NAO passa o threshold de 30
    dias (regra 4). Logo gera 1 alerta 'Sessao perdida (injetavel)'.
    """
    df = _empty_expected_df()
    df.loc[0] = {
        "expected_appointment_id": "ea_1", "patient_id": "pat_new_001",
        "plan_id": "plan_new_001", "plan_item_id": "item_new_001",
        "session_index": 1,
        "expected_date": pd.Timestamp("2026-07-01"),
        "actual_date": pd.NaT,
        "status": "planned",
        "last_actual_date": pd.NaT,
        "source": "pdf_wizard",
        "created_at": pd.Timestamp("2026-01-01"),
        "updated_at": pd.Timestamp("2026-01-01"),
    }
    return df


def _items_injetavel_semanal() -> pd.DataFrame:
    df = pd.DataFrame(columns=[
        "plan_item_id", "plan_id", "patient_id", "budget_code",
        "raw_name", "category", "sessions_expected",
        "periodicity_days", "frequency_text", "frequency_type",
        "source", "needs_manual_review",
    ])
    df.loc[0] = {
        "plan_item_id": "item_new_001", "plan_id": "plan_new_001",
        "patient_id": "pat_new_001", "budget_code": "",
        "raw_name": "", "category": "Injetaveis",
        "sessions_expected": 12, "periodicity_days": 7,
        "frequency_text": "Semanal", "frequency_type": "Semanal",
        "source": "pdf_wizard", "needs_manual_review": False,
    }
    return df


@pytest.fixture
def fake_data_layer(monkeypatch: pytest.MonkeyPatch):
    """Substitui ``load_table`` / ``append_row`` / ``update_row`` por stubs in-memory.

    Espelha ``tests/test_jornada_persistence.py:90-160``. Suporta os
    seguintes cenarios controlados por chaves em ``state``:

      ``fail_on_next`` -- se setado, faz a proxima chamada levantar a
        excecao especificada (consumida apos a chamada).
      ``fail_on`` -- "append" ou "update" -- limita o tipo de falha.
    """
    state: dict[str, Any] = {
        "expected_appointments": _expected_with_one_injetavel(),
        "appointments": pd.DataFrame(),
        "treatment_plan_items": _items_injetavel_semanal(),
        "alerts": _empty_alerts_df(),
        "calls": {"append_row": [], "update_row": []},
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
        # Persiste in-memory -- proxima load_table() ve o insert.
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

    def _update_row(table: str, key_column: str, key_value: Any, updates: dict) -> None:
        if state["fail_on_next"] is not None and state["fail_on"] in (None, "update"):
            exc_cls, exc_msg = state["fail_on_next"]
            state["fail_on_next"] = None
            state["fail_on"] = None
            raise exc_cls(exc_msg)
        state["calls"]["update_row"].append({
            "table": table, "key_column": key_column,
            "key_value": key_value, "updates": updates,
        })
        df = state[table]
        mask = df[key_column] == key_value
        for col, val in updates.items():
            if col not in df.columns:
                df[col] = pd.NA
            coerced = val
            if col in ("last_checked_at", "created_at", "justification_at"):
                coerced = pd.Timestamp(val)
            df.loc[mask, col] = coerced

    monkeypatch.setattr(data_layer, "load_table", _load_table, raising=False)
    monkeypatch.setattr(data_layer, "append_row", _append_row, raising=False)
    monkeypatch.setattr(data_layer, "update_row", _update_row, raising=False)
    return state


# ---------------------------------------------------------------------------
# 1-2: vazio + primeiro insert
# ---------------------------------------------------------------------------


def test_sync_alerts_com_tabelas_vazias_retorna_zero(monkeypatch: pytest.MonkeyPatch):
    """Sem expected_appointments, retorna 0 sem chamar append_row."""
    state = {
        "expected_appointments": _empty_expected_df(),
        "appointments": pd.DataFrame(),
        "treatment_plan_items": pd.DataFrame(),
        "alerts": _empty_alerts_df(),
        "calls": {"append_row": [], "update_row": []},
    }
    import src.data_layer as dl
    state_holder = state

    def _load(name):
        return state_holder[name]
    def _append(table, row):
        state_holder["calls"]["append_row"].append({"table": table, "row": row})

    # FIX: usar monkeypatch.setattr garante teardown automatico;
    # atribuicao direta (`dl.X = Y`) vazava para testes subsequentes
    # em test_core_alerts.py / test_excel_importer_persist.py,
    # quebrando 9+ testes que dependiam do data layer real.
    monkeypatch.setattr(dl, "load_table", _load)
    monkeypatch.setattr(dl, "append_row", _append)
    monkeypatch.setattr(dl, "update_row", lambda *a, **kw: None)

    assert persistence.sync_alerts(today=REFERENCE_DATE) == 0
    assert state_holder["calls"]["append_row"] == []


def test_sync_alerts_insere_alerta_pela_primeira_vez(
    fake_data_layer: dict,
):
    """1 expected past injectable + 0 appointments => 1 alerta inserido."""
    result = persistence.sync_alerts(today=REFERENCE_DATE)
    assert result == 1, f"Esperado 1 insert, got {result}"
    assert len(fake_data_layer["calls"]["append_row"]) == 1
    row = fake_data_layer["calls"]["append_row"][0]["row"]
    assert row["alert_id"].startswith("jorn_")
    assert row["patient_id"] == "pat_new_001"
    assert row["plan_item_id"] == "item_new_001"
    assert row["category"] == "Sessao perdida (injetavel)"
    assert row["severity"] == "high"
    assert row["owner_role"] == "enfermagem"
    assert row["status"] == "open"
    assert row["priority"] == "Alta"


# ---------------------------------------------------------------------------
# 3-5: idempotencia
# ---------------------------------------------------------------------------


def test_re_run_apos_insert_atualiza_last_checked_at_nao_duplica(
    fake_data_layer: dict,
):
    """2a chamada com mesmas condicoes => toca last_checked_at em vez de inserir."""
    persistence.sync_alerts(today=REFERENCE_DATE)  # 1o insert
    calls_after_first = list(fake_data_layer["calls"]["append_row"])
    assert len(calls_after_first) == 1
    first_alert_id = calls_after_first[0]["row"]["alert_id"]

    persistence.sync_alerts(today=REFERENCE_DATE)  # 2a chamada
    # Sem novo append_row.
    assert len(fake_data_layer["calls"]["append_row"]) == 1
    # update_row com last_checked_at no alert_id existente.
    update_calls = [
        c for c in fake_data_layer["calls"]["update_row"]
        if c["table"] == "alerts" and c["key_value"] == first_alert_id
    ]
    assert len(update_calls) == 1
    assert "last_checked_at" in update_calls[0]["updates"]


def test_sync_alerts_com_status_closed_no_existente_nao_atualiza(
    fake_data_layer: dict,
):
    """Alert com status='closed' NAO e' tocado pela idempotencia."""
    # 1a chamada: insere como 'open'.
    persistence.sync_alerts(today=REFERENCE_DATE)
    alert_id = fake_data_layer["calls"]["append_row"][0]["row"]["alert_id"]
    # Simula o workflow Fase 6: alerta foi fechado.
    fake_data_layer["alerts"].loc[
        fake_data_layer["alerts"]["alert_id"] == alert_id, "status"
    ] = "closed"

    # 2a chamada: status='closed' nao e' indexado em
    # ``_index_open_alerts`` => insere como novo ao inves de update.
    persistence.sync_alerts(today=REFERENCE_DATE)
    # Como ja existe row com (patient, item, date) mas status='closed',
    # o boundary vai inserir outra row. Mantemos o comportamento
    # conservador -- a equipe do workflow decide o que fazer.
    # Verificamos que NAO houve update na row closed.
    update_calls = [
        c for c in fake_data_layer["calls"]["update_row"]
        if c["table"] == "alerts" and c["key_value"] == alert_id
    ]
    # Pode haver 0 updates (porque closed nao e' indexado).
    assert len(update_calls) == 0


def test_idempotencia_cinco_chamadas_seguidas_estabiliza_em_n(
    fake_data_layer: dict,
):
    """sync_alerts 5x => N estabilizado (1 insert + 4 updates)."""
    counts = []
    for _ in range(5):
        counts.append(persistence.sync_alerts(today=REFERENCE_DATE))
    # 1a: 1 (insert); 2a-5a: 1 (update) cada.
    assert counts[0] == 1
    for c in counts[1:]:
        assert c == 1, f"cada re-run deve retornar 1 (1 update), got {c}"
    # Total de append: 1; total de update: 4.
    assert len(fake_data_layer["calls"]["append_row"]) == 1
    assert len(fake_data_layer["calls"]["update_row"]) == 4


# ---------------------------------------------------------------------------
# 6-8: N7 E6 -- erros de I/O capturados e logados
# ---------------------------------------------------------------------------


def test_file_not_found_em_append_row_loga_e_retorna_zero(
    fake_data_layer: dict, caplog: pytest.LogCaptureFixture,
):
    """FileNotFoundError no append => log PT-BR, retorna 0, nao levanta."""
    fake_data_layer["fail_on_next"] = (FileNotFoundError, "arquivo sumiu")
    fake_data_layer["fail_on"] = "append"

    with caplog.at_level(logging.ERROR, logger="src.alerts.persistence"):
        result = persistence.sync_alerts(today=REFERENCE_DATE)

    assert result == 0
    error_msgs = [
        r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR
    ]
    assert any("alerts" in m.lower() for m in error_msgs), (
        f"Esperado log PT-BR mencionando 'alerts'; got {error_msgs}"
    )
    assert any(
        "arquivo" in m.lower() or "pasta" in m.lower() for m in error_msgs
    ), f"Esperado log PT-BR com 'arquivo'/'pasta'; got {error_msgs}"


def test_permission_error_em_update_row_loga_e_retorna_zero(
    fake_data_layer: dict, caplog: pytest.LogCaptureFixture,
):
    """PermissionError no update (re-run) => log PT-BR, retorna 0."""
    # 1o: insert bem-sucedido.
    persistence.sync_alerts(today=REFERENCE_DATE)
    fake_data_layer["fail_on_next"] = (PermissionError, "somente leitura")
    fake_data_layer["fail_on"] = "update"

    with caplog.at_level(logging.ERROR, logger="src.alerts.persistence"):
        result = persistence.sync_alerts(today=REFERENCE_DATE)

    assert result == 0
    error_msgs = [
        r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR
    ]
    assert any("permiss" in m.lower() for m in error_msgs), (
        f"Esperado log PT-BR com 'permiss'; got {error_msgs}"
    )


def test_value_error_em_append_row_loga_e_retorna_zero(
    fake_data_layer: dict, caplog: pytest.LogCaptureFixture,
):
    """ValueError no append (schema mismatch) => log PT-BR, retorna 0."""
    fake_data_layer["fail_on_next"] = (ValueError, "schema mismatch")
    fake_data_layer["fail_on"] = "append"

    with caplog.at_level(logging.ERROR, logger="src.alerts.persistence"):
        result = persistence.sync_alerts(today=REFERENCE_DATE)

    assert result == 0
    error_msgs = [
        r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR
    ]
    assert any(
        "schema" in m.lower() or "dados" in m.lower() or "invalido" in m.lower()
        for m in error_msgs
    ), f"Esperado log PT-BR; got {error_msgs}"


# ---------------------------------------------------------------------------
# 9: smoke test (dados reais)
# ---------------------------------------------------------------------------


def test_sync_alerts_contra_dados_sinteticos_gera_n_alertas_maior_que_zero(
    monkeypatch: pytest.MonkeyPatch,
):
    """Smoke: 5 sessoes passadas (injetavel Semanal) + 0 appointments
    => 5 alertas 'Sessao perdida' + alertas 'Paciente ausente' (1).

    Verifica que o boundary inteiro (pure + load_table + dedupe +
    append) funciona end-to-end via fake_data_layer.
    """
    import src.data_layer as data_layer

    expected_rows = []
    for i in range(5):
        expected_rows.append({
            "expected_appointment_id": f"ea_smoke_{i}",
            "patient_id": "pat_smoke",
            "plan_id": "plan_smoke",
            "plan_item_id": "item_smoke",
            "session_index": i + 1,
            "expected_date": pd.Timestamp("2026-06-01") + pd.Timedelta(days=i * 7),
            "actual_date": pd.NaT,
            "status": "planned",
            "last_actual_date": pd.NaT,
            "source": "pdf_wizard",
            "created_at": pd.Timestamp("2026-01-01"),
            "updated_at": pd.Timestamp("2026-01-01"),
        })
    expected_df = pd.DataFrame(expected_rows)
    items_df = pd.DataFrame([{
        "plan_item_id": "item_smoke", "plan_id": "plan_smoke",
        "patient_id": "pat_smoke", "category": "Injetaveis",
        "frequency_type": "Semanal", "budget_code": "", "raw_name": "",
        "sessions_expected": 12, "periodicity_days": 7,
        "frequency_text": "Semanal", "source": "pdf_wizard",
        "needs_manual_review": False,
    }])
    alerts_df = _empty_alerts_df()

    state = {
        "calls": {"append_row": [], "update_row": []},
        "fail_on_next": None, "fail_on": None,
    }

    def _load(name):
        return {
            "expected_appointments": expected_df,
            "appointments": pd.DataFrame(),
            "treatment_plan_items": items_df,
            "alerts": alerts_df,
        }[name]

    def _append(table, row):
        state["calls"]["append_row"].append({"table": table, "row": row})

    def _update(table, key_column, key_value, updates):
        state["calls"]["update_row"].append({
            "table": table, "key_column": key_column,
            "key_value": key_value, "updates": updates,
        })

    monkeypatch.setattr(data_layer, "load_table", _load, raising=False)
    monkeypatch.setattr(data_layer, "append_row", _append, raising=False)
    monkeypatch.setattr(data_layer, "update_row", _update, raising=False)

    result = persistence.sync_alerts(today=REFERENCE_DATE)
    # 5 sessoes passadas (todas > graca) => 5 'Sessao perdida'
    # + 1 'Paciente ausente' (max_expected ~ 2026-06-29 = 10d < 30d; NAO
    # gera ausencia). Total = 5.
    # Wait, max_expected_date = 2026-06-01 + 28 = 2026-06-29. today=2026-07-09.
    # days_since_max = 10. 10 <= 30 => sem ausencia. Total esperado = 5.
    assert result == 5, f"Esperado 5 inserts; got {result}"
    assert len(state["calls"]["append_row"]) == 5
    for call in state["calls"]["append_row"]:
        assert call["table"] == "alerts"
        assert call["row"]["category"] == "Sessao perdida (injetavel)"
        assert call["row"]["severity"] == "high"
        assert call["row"]["owner_role"] == "enfermagem"


# ---------------------------------------------------------------------------
# 10: defesa -- boundary NAO chama append_row quando lista vazia
# ---------------------------------------------------------------------------


def test_boundary_nao_chama_append_quando_pure_retorna_zero(
    fake_data_layer: dict,
):
    """Smoke: empty expected => 0 alerts => sem side-effect."""
    fake_data_layer["expected_appointments"] = _empty_expected_df()
    result = persistence.sync_alerts(today=REFERENCE_DATE)
    assert result == 0
    assert fake_data_layer["calls"]["append_row"] == []
    assert fake_data_layer["calls"]["update_row"] == []
