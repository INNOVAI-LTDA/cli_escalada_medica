"""Testes de boundary da camada de persistencia da jornada (MVP Fase 4).

A camada ``src.jornada.persistence`` faz fronteira I/O com o data
layer (N7 E6). Estes testes cobrem:

  1. ``sync_last_actual_dates`` -- idempotente; match entre
     ``appointments`` e ``expected_appointments`` resulta em
     ``update_row`` por PK; erros de I/O sao capturados e logados
     em PT-BR (NAO propagados).

  2. ``sync_next_expected_dates`` -- materializa o proximo
     ``expected_date`` como nova row; idempotente (segunda chamada
     nao duplica); respeita ``period=None`` (dose unica).

Cenarios realistas para ``sync_next_expected_dates``:
  * Wizard PDF pre-materializa N rows. Quando a ultima row e'
    atendida e o paciente quer continuar, NAO ha' row em
    session_index = max+1; ai' sync_next cria.
  * Se o wizard pre-preencheu a row "certa" (com a data
    last_actual + period), sync_next acha a key e SKIP -- idempotente
    em relacao ao wizard.

LGPD: testes nao carregam ``data/new/*.xlsx``. Usam um ``data_layer``
monkey-patched com DataFrames sinteticos em memoria.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

import pandas as pd
import pytest

from src.jornada import persistence
from src.jornada.persistence import (
    sync_last_actual_dates,
    sync_next_expected_dates,
)


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


REFERENCE_DATE = date(2026, 7, 9)


def _empty_expected_df() -> pd.DataFrame:
    """DataFrame com schema de ``expected_appointments`` mas vazio."""
    return pd.DataFrame(columns=[
        "expected_appointment_id", "patient_id", "plan_id", "plan_item_id",
        "session_index", "expected_date", "actual_date", "status",
        "last_actual_date", "source", "created_at", "updated_at",
    ])


def _expected_df(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Constroi DataFrame de expected_appointments a partir de rows dict."""
    df = _empty_expected_df()
    if not rows:
        return df
    df = pd.DataFrame(rows)
    for col in ("expected_date", "actual_date", "last_actual_date"):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col])
    for col in ("created_at", "updated_at"):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col])
    if "session_index" in df.columns:
        df["session_index"] = df["session_index"].astype("Int64")
    return df


def _appointments_df(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Constroi DataFrame de appointments a partir de rows dict."""
    if not rows:
        return pd.DataFrame(columns=[
            "appointment_id", "patient_id", "appointment_start",
            "appointment_end", "status", "service_id", "notes",
            "created_at", "updated_at",
        ])
    df = pd.DataFrame(rows)
    for col in ("appointment_start", "appointment_end"):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col])
    return df


@pytest.fixture
def fake_data_layer(monkeypatch: pytest.MonkeyPatch):
    """Substitui ``load_table`` / ``update_row`` / ``append_row`` / ``next_id``
    por versoes em memoria, controladas por testes via dict compartilhado.
    """
    state: dict[str, Any] = {
        "expected": _empty_expected_df(),
        "appointments": pd.DataFrame(),
        "calls": {"update_row": [], "append_row": [], "next_id": []},
        "fail": None,  # se setado, faz a prox chamada levantar essa excecao
    }

    def _load_table(name: str) -> pd.DataFrame:
        if name == "expected_appointments":
            return state["expected"]
        if name == "appointments":
            return state["appointments"]
        raise KeyError(name)

    def _update_row(table: str, key_column: str, key_value: Any, updates: dict) -> None:
        if state["fail"] is not None:
            exc_cls, exc_msg = state["fail"]
            state["fail"] = None
            raise exc_cls(exc_msg)
        state["calls"]["update_row"].append({
            "table": table, "key_column": key_column,
            "key_value": key_value, "updates": updates,
        })
        df = state["expected"]
        mask = df[key_column] == key_value
        for col, val in updates.items():
            # Coerce date -> Timestamp antes de atribuir a col datetime64.
            if col in ("actual_date", "last_actual_date", "expected_date",
                       "created_at", "updated_at") and val is not None:
                if isinstance(val, date) and not isinstance(val, datetime):
                    val = pd.Timestamp(val)
            df.loc[mask, col] = val

    def _append_row(table: str, row: dict) -> None:
        if state["fail"] is not None:
            exc_cls, exc_msg = state["fail"]
            state["fail"] = None
            raise exc_cls(exc_msg)
        state["calls"]["append_row"].append({"table": table, "row": dict(row)})
        df = state["expected"]
        new_df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
        for col in ("expected_date", "actual_date", "last_actual_date"):
            if col in new_df.columns:
                new_df[col] = pd.to_datetime(new_df[col])
        for col in ("created_at", "updated_at"):
            if col in new_df.columns:
                new_df[col] = pd.to_datetime(new_df[col])
        if "session_index" in new_df.columns:
            new_df["session_index"] = new_df["session_index"].astype("Int64")
        state["expected"] = new_df

    def _next_id(table: str) -> str:
        # Mint simples: ea_new_NNN baseado no tamanho atual.
        state["calls"]["next_id"].append({"table": table})
        n = len(state["calls"]["next_id"])
        return f"ea_new_{n:03d}"

    monkeypatch.setattr(persistence, "load_table", _load_table, raising=False)
    monkeypatch.setattr(persistence, "update_row", _update_row, raising=False)
    monkeypatch.setattr(persistence, "append_row", _append_row, raising=False)
    monkeypatch.setattr(persistence, "next_id", _next_id, raising=False)
    # tambem no data_layer (caso alguma resolucao lazy importe de la)
    import src.data_layer as dl
    monkeypatch.setattr(dl, "load_table", _load_table, raising=False)
    monkeypatch.setattr(dl, "update_row", _update_row, raising=False)
    monkeypatch.setattr(dl, "append_row", _append_row, raising=False)
    monkeypatch.setattr(dl, "next_id", _next_id, raising=False)

    return state


# ---------------------------------------------------------------------------
# sync_last_actual_dates -- casos basicos
# ---------------------------------------------------------------------------


def test_sync_returns_zero_when_expected_empty(fake_data_layer) -> None:
    """Tabela expected_appointments vazia -> retorna 0 sem chamar update_row."""
    fake_data_layer["expected"] = _empty_expected_df()
    fake_data_layer["appointments"] = _appointments_df([
        {"appointment_id": "a1", "patient_id": "p1",
         "appointment_start": datetime(2026, 7, 9, 10, 0),
         "status": "Atendido"},
    ])
    assert sync_last_actual_dates(today=REFERENCE_DATE) == 0
    assert fake_data_layer["calls"]["update_row"] == []


def test_sync_returns_zero_when_no_match(fake_data_layer) -> None:
    """Tabela com 1 expected planned, mas real ainda nao atendido -> 0."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": date(2026, 7, 16), "actual_date": None,
         "status": "planned", "last_actual_date": None, "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    # Real com status Agendado (NAO Atendido) -> nao casa.
    fake_data_layer["appointments"] = _appointments_df([
        {"appointment_id": "a1", "patient_id": "p1",
         "appointment_start": datetime(2026, 7, 16, 10, 0),
         "status": "Agendado"},
    ])
    # hoje == expected_date: ainda no prazo, NAO marca atrasado.
    assert sync_last_actual_dates(today=date(2026, 7, 16)) == 0
    assert fake_data_layer["calls"]["update_row"] == []


def test_sync_updates_match(fake_data_layer) -> None:
    """Match entre expected planned + real Atendido -> 1 update."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": date(2026, 7, 9), "actual_date": None,
         "status": "planned", "last_actual_date": None, "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    fake_data_layer["appointments"] = _appointments_df([
        {"appointment_id": "a1", "patient_id": "p1",
         "appointment_start": datetime(2026, 7, 9, 14, 0),
         "status": "Atendido"},
    ])
    assert sync_last_actual_dates(today=REFERENCE_DATE) == 1
    assert len(fake_data_layer["calls"]["update_row"]) == 1
    upd = fake_data_layer["calls"]["update_row"][0]
    assert upd["key_value"] == "ea_new_001"
    assert upd["updates"]["status"] == "atendido"
    assert upd["updates"]["actual_date"] == date(2026, 7, 9)
    assert upd["updates"]["last_actual_date"] == date(2026, 7, 9)


def test_sync_marks_atrasado(fake_data_layer) -> None:
    """Expected planned, sem match, prazo vencido -> 1 update com 'atrasado'."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": date(2026, 7, 1), "actual_date": None,
         "status": "planned", "last_actual_date": None, "source": "pdf_wizard",
         "created_at": datetime(2026, 6, 25), "updated_at": datetime(2026, 6, 25)},
    ])
    fake_data_layer["appointments"] = _appointments_df([])  # sem real
    # 8 dias atrasado (passou da graca de 1 dia)
    assert sync_last_actual_dates(today=date(2026, 7, 9)) == 1
    upd = fake_data_layer["calls"]["update_row"][0]
    assert upd["updates"]["status"] == "atrasado"


def test_sync_is_idempotent(fake_data_layer) -> None:
    """Rodar sync 2x -> 2a chamada NAO gera updates novos (pula ja' casadas)."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": date(2026, 7, 9), "actual_date": None,
         "status": "planned", "last_actual_date": None, "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    fake_data_layer["appointments"] = _appointments_df([
        {"appointment_id": "a1", "patient_id": "p1",
         "appointment_start": datetime(2026, 7, 9, 14, 0),
         "status": "Atendido"},
    ])
    # 1a execucao: 1 update
    assert sync_last_actual_dates(today=REFERENCE_DATE) == 1
    # 2a execucao: a pura pula rows com actual_date setado -> 0 updates
    assert sync_last_actual_dates(today=REFERENCE_DATE) == 0


# ---------------------------------------------------------------------------
# sync_last_actual_dates -- N7 E6 (captura de excecoes)
# ---------------------------------------------------------------------------


def test_sync_logs_FileNotFoundError_pt_br(
    fake_data_layer, caplog: pytest.LogCaptureFixture
) -> None:
    """update_row levanta FileNotFoundError -> log PT-BR + nao propaga."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": date(2026, 7, 9), "actual_date": None,
         "status": "planned", "last_actual_date": None, "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    fake_data_layer["appointments"] = _appointments_df([
        {"appointment_id": "a1", "patient_id": "p1",
         "appointment_start": datetime(2026, 7, 9, 14, 0),
         "status": "Atendido"},
    ])
    fake_data_layer["fail"] = (FileNotFoundError, "arquivo sumiu")

    with caplog.at_level(logging.ERROR, logger="src.jornada.persistence"):
        result = sync_last_actual_dates(today=REFERENCE_DATE)
    assert result == 0
    msgs = [r.getMessage() for r in caplog.records]
    assert any("nao encontrado" in m.lower() for m in msgs), (
        f"esperava msg PT-BR 'nao encontrado' (got: {msgs!r})"
    )


def test_sync_logs_PermissionError_pt_br(
    fake_data_layer, caplog: pytest.LogCaptureFixture
) -> None:
    """update_row levanta PermissionError -> log PT-BR + nao propaga."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": date(2026, 7, 9), "actual_date": None,
         "status": "planned", "last_actual_date": None, "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    fake_data_layer["appointments"] = _appointments_df([
        {"appointment_id": "a1", "patient_id": "p1",
         "appointment_start": datetime(2026, 7, 9, 14, 0),
         "status": "Atendido"},
    ])
    fake_data_layer["fail"] = (PermissionError, "read-only fs")

    with caplog.at_level(logging.ERROR, logger="src.jornada.persistence"):
        result = sync_last_actual_dates(today=REFERENCE_DATE)
    assert result == 0
    msgs = [r.getMessage() for r in caplog.records]
    assert any("permissao" in m.lower() for m in msgs)


def test_sync_logs_OSError_pt_br(
    fake_data_layer, caplog: pytest.LogCaptureFixture
) -> None:
    """update_row levanta OSError generico -> log PT-BR."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": date(2026, 7, 9), "actual_date": None,
         "status": "planned", "last_actual_date": None, "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    fake_data_layer["appointments"] = _appointments_df([
        {"appointment_id": "a1", "patient_id": "p1",
         "appointment_start": datetime(2026, 7, 9, 14, 0),
         "status": "Atendido"},
    ])
    fake_data_layer["fail"] = (OSError, "disco cheio")

    with caplog.at_level(logging.ERROR, logger="src.jornada.persistence"):
        result = sync_last_actual_dates(today=REFERENCE_DATE)
    assert result == 0
    msgs = [r.getMessage() for r in caplog.records]
    assert any("i/o" in m.lower() or "disco" in m.lower() for m in msgs)


# ---------------------------------------------------------------------------
# sync_next_expected_dates
# ---------------------------------------------------------------------------


def test_sync_next_returns_zero_when_empty(fake_data_layer) -> None:
    """Sem expected -> sem materializacao."""
    fake_data_layer["expected"] = _empty_expected_df()
    assert sync_next_expected_dates(today=REFERENCE_DATE) == 0
    assert fake_data_layer["calls"]["append_row"] == []


def test_sync_next_returns_zero_when_no_last_actual(fake_data_layer) -> None:
    """Todas as rows com last_actual_date=None -> 0 inserts."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": REFERENCE_DATE, "actual_date": None,
         "status": "planned", "last_actual_date": None, "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
        {"expected_appointment_id": "ea_new_002", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 2,
         "expected_date": date(2026, 7, 16), "actual_date": None,
         "status": "planned", "last_actual_date": None, "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    assert sync_next_expected_dates(today=REFERENCE_DATE) == 0
    assert fake_data_layer["calls"]["append_row"] == []


def test_sync_next_no_insert_when_wizard_prefilled(fake_data_layer) -> None:
    """Wizard pre-preencheu a row "certa" -> sync_next acha key e SKIP.

    Cenario realista: wizard PDF materializa row 1 e row 2 com
    gap de 7 dias. Row 1 foi atendida. sync_next calcula
    next = row1_last + 7 = data_row_2 -- session_index=2 ja'
    existe (key collision) -> SKIP. Idempotente em relacao ao wizard.
    """
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": REFERENCE_DATE, "actual_date": REFERENCE_DATE,
         "status": "atendido", "last_actual_date": REFERENCE_DATE,
         "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
        {"expected_appointment_id": "ea_new_002", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 2,
         "expected_date": date(2026, 7, 16), "actual_date": None,
         "status": "planned", "last_actual_date": None, "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    assert sync_next_expected_dates(today=REFERENCE_DATE) == 0
    assert fake_data_layer["calls"]["append_row"] == []


def test_sync_next_returns_zero_for_single_row_without_lookup(
    fake_data_layer,
) -> None:
    """Edge case: 1 row attended + sem lookup explicito -> 0 inserts.

    ``_derive_period`` exige >= 2 rows no grupo (gap entre
    consecutivos). Com 1 row + sem lookup, ``period`` cai em
    ``None`` e o boundary NAO materializa (D6). Para forcar a
    insercao neste cenario degenerado, use ``periodicity_by_item``
    (proximo teste).
    """
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": REFERENCE_DATE, "actual_date": REFERENCE_DATE,
         "status": "atendido", "last_actual_date": REFERENCE_DATE,
         "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    assert sync_next_expected_dates(today=REFERENCE_DATE) == 0
    assert fake_data_layer["calls"]["append_row"] == []


def test_sync_next_inserts_with_explicit_periodicity_single_row(
    fake_data_layer,
) -> None:
    """Com 1 row + lookup explicito -> insere a rolante com period do lookup."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": REFERENCE_DATE, "actual_date": REFERENCE_DATE,
         "status": "atendido", "last_actual_date": REFERENCE_DATE,
         "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    assert sync_next_expected_dates(
        today=REFERENCE_DATE,
        periodicity_by_item={("p1", "item1"): 7},
    ) == 1
    new_row = fake_data_layer["calls"]["append_row"][0]["row"]
    # next = REFERENCE_DATE + 7 = 2026-07-16
    assert new_row["expected_date"] == date(2026, 7, 16)
    # status resetado para planned; source = system
    assert new_row["status"] == "planned"
    assert new_row["source"] == "system"
    assert new_row["actual_date"] is None
    assert new_row["last_actual_date"] is None
    # PK paciente/item preservados do anchor
    assert new_row["patient_id"] == "p1"
    assert new_row["plan_id"] == "plan1"
    assert new_row["plan_item_id"] == "item1"


def test_sync_next_is_idempotent(fake_data_layer) -> None:
    """Rodar sync_next 2x -> 2a chamada NAO duplica (key check D7)."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": REFERENCE_DATE, "actual_date": REFERENCE_DATE,
         "status": "atendido", "last_actual_date": REFERENCE_DATE,
         "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    # 1a: lookup explicito para forcar insercao
    assert sync_next_expected_dates(
        today=REFERENCE_DATE,
        periodicity_by_item={("p1", "item1"): 7},
    ) == 1
    # 2a: row 2 agora existe (foi inserida) -> SKIP
    assert sync_next_expected_dates(
        today=REFERENCE_DATE,
        periodicity_by_item={("p1", "item1"): 7},
    ) == 0


def test_sync_next_respects_period_none(fake_data_layer) -> None:
    """period=None no lookup (dose unica) -> NAO materializa."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": REFERENCE_DATE, "actual_date": REFERENCE_DATE,
         "status": "atendido", "last_actual_date": REFERENCE_DATE,
         "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    assert sync_next_expected_dates(
        today=REFERENCE_DATE,
        periodicity_by_item={("p1", "item1"): None},
    ) == 0
    assert fake_data_layer["calls"]["append_row"] == []


def test_sync_next_uses_explicit_periodicity(fake_data_layer) -> None:
    """Lookup explicito sobrescreve o period derivado do gap."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": REFERENCE_DATE, "actual_date": REFERENCE_DATE,
         "status": "atendido", "last_actual_date": REFERENCE_DATE,
         "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
        {"expected_appointment_id": "ea_new_002", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 2,
         "expected_date": date(2026, 7, 16), "actual_date": REFERENCE_DATE,
         "status": "atendido", "last_actual_date": REFERENCE_DATE,
         "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    # 14 dias explicito (period mudou para quinzenal). Anchor = row 2
    # (max session_index COM last_actual). Wizard pre-preencheu row 3
    # NAO; entao sync_next insere row 3 com period=14.
    assert sync_next_expected_dates(
        today=REFERENCE_DATE,
        periodicity_by_item={("p1", "item1"): 14},
    ) == 1
    new_row = fake_data_layer["calls"]["append_row"][0]["row"]
    # anchor = row 2 (max session_index com last_actual); new = 3
    assert new_row["session_index"] == 3
    # next = anchor.last_actual (REFERENCE_DATE) + 14 = 23/07
    assert new_row["expected_date"] == date(2026, 7, 23)


# ---------------------------------------------------------------------------
# sync_next_expected_dates -- N7 E6
# ---------------------------------------------------------------------------


def test_sync_next_logs_FileNotFoundError(
    fake_data_layer, caplog: pytest.LogCaptureFixture
) -> None:
    """append_row levanta FileNotFoundError -> log PT-BR + nao propaga."""
    fake_data_layer["expected"] = _expected_df([
        {"expected_appointment_id": "ea_new_001", "patient_id": "p1",
         "plan_id": "plan1", "plan_item_id": "item1", "session_index": 1,
         "expected_date": REFERENCE_DATE, "actual_date": REFERENCE_DATE,
         "status": "atendido", "last_actual_date": REFERENCE_DATE,
         "source": "pdf_wizard",
         "created_at": datetime(2026, 7, 1), "updated_at": datetime(2026, 7, 1)},
    ])
    fake_data_layer["fail"] = (FileNotFoundError, "csv sumiu")

    with caplog.at_level(logging.ERROR, logger="src.jornada.persistence"):
        result = sync_next_expected_dates(
            today=REFERENCE_DATE,
            periodicity_by_item={("p1", "item1"): 7},
        )
    assert result == 0
    msgs = [r.getMessage() for r in caplog.records]
    assert any("nao encontrado" in m.lower() for m in msgs)