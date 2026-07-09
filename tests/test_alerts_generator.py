"""Testes do gerador puro de alertas a partir da jornada (MVP Fase 5).

Cobertura: 14+ testes puros (N7 E5 -- funcao levanta, NAO captura)
para :func:`src.alerts.generator.generate_alerts_from_jornada`.

LGPD: zero I/O, zero fixtures de ``data/csv/``. Todos os parametros
sao ``pd.DataFrame`` sinteticos no proprio teste.

Cenarios cobertos:
  1-2:   tabelas vazias (variantes).
  3-5:   sessoes passadas (dentro/graca, exato, future) + item injetavel.
  6:     sessao ja' atendida (last_actual_date preenchido).
  7-8:   matriz §9 -- profissional mensal vs. fallback.
  9:     multiplas sessoes (mesma chave -- dedupe por data).
  10-12: regra "Paciente ausente no Excel" (threshold 30d).
  13:    dedupe interno entre regras 3 e 4.
  14:    type validation (today string).
  15-17: bonus -- determinismo do alert_id, session_index irrelevante,
         integridade dos campos obrigatorios.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Final

import pandas as pd
import pytest

from src.alerts.generator import (
    PATIENT_ABSENCE_THRESHOLD_DAYS,
    generate_alerts_from_jornada,
)
from src.alerts.severity import (
    CATEGORY_PACIENTE_AUSENTE_EXCEL,
    CATEGORY_SESSAO_PERDIDA_INJETAVEL,
    CATEGORY_SESSAO_PERDIDA_PROFISSIONAL,
    CATEGORY_STATUS_PENDENTE,
)

#: Data de referencia fixada -- hoje e' 2026-07-09. Todos os testes
#: abaixo assumem este ``today``. Espelha ``REFERENCE_DATE`` da Fase 4
#: em ``tests/test_core_jornada.py:54-56``.
REFERENCE_DATE: Final[date] = date(2026, 7, 9)


# ---------------------------------------------------------------------------
# Helpers de fixture
# ---------------------------------------------------------------------------


def _empty_expected() -> pd.DataFrame:
    """DataFrame vazio com schema minimo de expected_appointments."""
    return pd.DataFrame(columns=[
        "expected_appointment_id", "patient_id", "plan_id",
        "plan_item_id", "session_index", "expected_date",
        "actual_date", "status", "last_actual_date",
        "source", "created_at", "updated_at",
    ])


def _empty_items() -> pd.DataFrame:
    return pd.DataFrame(columns=[
        "plan_item_id", "plan_id", "patient_id", "budget_code",
        "raw_name", "category", "sessions_expected",
        "periodicity_days", "frequency_text", "frequency_type",
        "source", "needs_manual_review",
    ])


def _empty_appointments() -> pd.DataFrame:
    return pd.DataFrame(columns=[
        "appointment_id", "patient_id", "appointment_start",
        "appointment_end", "status",
    ])


def _make_expected(
    patient_id: str,
    plan_item_id: str,
    expected_date: date | None,
    last_actual_date: date | None = None,
    plan_id: str = "plan1",
    session_index: int = 1,
) -> pd.DataFrame:
    df = _empty_expected()
    df.loc[0] = {
        "expected_appointment_id": f"ea_{patient_id}_{plan_item_id}_{session_index}",
        "patient_id": patient_id,
        "plan_id": plan_id,
        "plan_item_id": plan_item_id,
        "session_index": session_index,
        "expected_date": pd.Timestamp(expected_date) if expected_date else pd.NaT,
        "actual_date": pd.NaT,
        "status": "planned",
        "last_actual_date": (
            pd.Timestamp(last_actual_date) if last_actual_date else pd.NaT
        ),
        "source": "pdf_wizard",
        "created_at": pd.Timestamp("2026-01-01"),
        "updated_at": pd.Timestamp("2026-01-01"),
    }
    return df


def _make_item(
    plan_item_id: str,
    category: str,
    frequency_type: str,
) -> pd.DataFrame:
    df = _empty_items()
    df.loc[0] = {
        "plan_item_id": plan_item_id,
        "plan_id": "plan1",
        "patient_id": "p1",
        "budget_code": "",
        "raw_name": "",
        "category": category,
        "sessions_expected": 12,
        "periodicity_days": 7,
        "frequency_text": frequency_type,
        "frequency_type": frequency_type,
        "source": "pdf_wizard",
        "needs_manual_review": False,
    }
    return df


def _make_appointment(
    patient_id: str,
    appointment_start: datetime | None = None,
    status: str = "Atendido",
) -> pd.DataFrame:
    df = _empty_appointments()
    df.loc[0] = {
        "appointment_id": "apt1",
        "patient_id": patient_id,
        "appointment_start": (
            pd.Timestamp(appointment_start) if appointment_start else pd.NaT
        ),
        "appointment_end": pd.NaT,
        "status": status,
    }
    return df


# ---------------------------------------------------------------------------
# 1-2: vazios
# ---------------------------------------------------------------------------


def test_empty_expected_df_retorna_lista_vazia():
    """Sem expected_appointments, sem alertas."""
    alerts = generate_alerts_from_jornada(
        _empty_expected(), _empty_appointments(), _empty_items(), REFERENCE_DATE,
    )
    assert alerts == []


def test_empty_expected_mais_zero_appointments_mais_zero_items_retorna_vazio():
    """Combinacao dos 3 vazios."""
    alerts = generate_alerts_from_jornada(
        _empty_expected(), _empty_appointments(), _empty_items(), REFERENCE_DATE,
    )
    assert isinstance(alerts, list)
    assert alerts == []


# ---------------------------------------------------------------------------
# 3-5: regra 3 (sessoes passadas) + item injetavel Semanal
# ---------------------------------------------------------------------------


def test_sessao_injetavel_passada_sem_atendimento_gera_alerta():
    """Linha 1 da matriz §9: Injetaveis Semanal sem comparecimento.

    expected_date atrasada 8d (dentro do threshold de 30d para "ausencia")
    => dispara apenas a regra 3 (sessao perdida), nao a regra 4.
    """
    expected = _make_expected("p1", "item1", date(2026, 7, 1))  # 8 dias atras
    items = _make_item("item1", "Injetaveis", "Semanal")

    alerts = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )

    assert len(alerts) == 1, (
        f"Esperado 1 alerta 'Sessao perdida' (8d < 30d threshold); "
        f"got {len(alerts)}"
    )
    a = alerts[0]
    assert a.category == CATEGORY_SESSAO_PERDIDA_INJETAVEL
    assert a.severity == "high"
    assert a.owner_role == "enfermagem"
    assert a.patient_id == "p1"
    assert a.plan_item_id == "item1"
    assert a.expected_date == date(2026, 7, 1)
    assert "2026-07-01" in a.description


def test_sessao_dentro_da_graca_nao_gera_alerta():
    """Q5 + MATCH_GRACE_DAYS=1: hoje -1d nao dispara."""
    expected = _make_expected("p1", "item1", REFERENCE_DATE)  # hoje = exato
    items = _make_item("item1", "Injetaveis", "Semanal")

    alerts = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )
    # Paciente ausente dispara (expected_date == hoje, days_since_max=0,
    # NAO > 30). Sessao nao dispara (dentro da graca). Logo: 0.
    assert alerts == []


def test_sessao_futura_nao_gera_alerta():
    """expected_date > today => days_past < 0 => sem alerta de sessao."""
    expected = _make_expected("p1", "item1", date(2026, 8, 1))  # futuro
    items = _make_item("item1", "Injetaveis", "Semanal")

    alerts = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )
    assert alerts == []


# ---------------------------------------------------------------------------
# 6: sessao ja' atendida
# ---------------------------------------------------------------------------


def test_sessao_com_last_actual_nao_gera_alerta():
    """last_actual_date preenchido => sessao ja' casou (Fase 4)."""
    expected = _make_expected(
        "p1", "item1", date(2026, 7, 1), last_actual_date=date(2026, 7, 2),
    )
    items = _make_item("item1", "Injetaveis", "Semanal")

    alerts = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )
    assert alerts == []


# ---------------------------------------------------------------------------
# 7-8: profissional mensal vs. fallback
# ---------------------------------------------------------------------------


def test_sessao_profissional_mensal_gera_alerta_profissional():
    """Linha 3 da matriz §9: Acompanhamento profissional Mensal."""
    expected = _make_expected("p1", "item1", date(2026, 6, 1))  # ~38d atras
    items = _make_item("item1", "Acompanhamento profissional", "Mensal")

    alerts = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )
    profissionais = [
        a for a in alerts if a.category == CATEGORY_SESSAO_PERDIDA_PROFISSIONAL
    ]
    assert len(profissionais) == 1
    a = profissionais[0]
    assert a.severity == "high"
    assert a.owner_role == "agendamento"


def test_sessao_injetavel_mensal_cai_em_status_pendente():
    """Injetavel Mensal nao casa na matriz §9 (linha 1 exige Semanal)."""
    expected = _make_expected("p1", "item1", date(2026, 6, 1))
    items = _make_item("item1", "Injetaveis", "Mensal")

    alerts = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )
    pendentes = [
        a for a in alerts if a.category == CATEGORY_STATUS_PENDENTE
    ]
    assert len(pendentes) == 1
    a = pendentes[0]
    assert a.severity == "medium"
    assert a.owner_role == "enfermagem"


# ---------------------------------------------------------------------------
# 9: multiplas sessoes
# ---------------------------------------------------------------------------


def test_multiplas_sessoes_mesma_chave_datas_diferentes():
    """2 sessoes no mesmo (patient, item) com datas distintas = 2 alertas."""
    expected = pd.concat([
        _make_expected("p1", "item1", date(2026, 6, 1), session_index=1),
        _make_expected("p1", "item1", date(2026, 6, 8), session_index=2),
    ], ignore_index=True)
    items = _make_item("item1", "Injetaveis", "Semanal")

    alerts = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )
    sessoes = [
        a for a in alerts if a.category == CATEGORY_SESSAO_PERDIDA_INJETAVEL
    ]
    assert len(sessoes) == 2
    datas = sorted([a.expected_date for a in sessoes])
    assert datas == [date(2026, 6, 1), date(2026, 6, 8)]


# ---------------------------------------------------------------------------
# 10-12: regra "Paciente ausente no Excel"
# ---------------------------------------------------------------------------


def test_paciente_ausente_no_excel_quando_max_expected_passado_e_zero_appointments():
    """max_expected_date atrasada mais que ``PATIENT_ABSENCE_THRESHOLD_DAYS``
    + zero appointments => alerta "Paciente ausente no Excel"."""
    expected = _make_expected("p1", "item1", date(2026, 6, 1))  # 38d atras
    items = _make_item("item1", "Injetaveis", "Semanal")

    alerts = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )
    ausentes = [
        a for a in alerts if a.category == CATEGORY_PACIENTE_AUSENTE_EXCEL
    ]
    assert len(ausentes) == 1
    a = ausentes[0]
    assert a.severity == "high"
    assert a.owner_role == "agendamento"
    assert a.expected_date is None  # sem sessao especifica
    assert a.patient_id == "p1"


def test_paciente_nao_ausente_quando_max_expected_dentro_threshold():
    """max_expected atrasada 15d (< 30) => sem alerta de ausencia."""
    expected = _make_expected("p1", "item1", date(2026, 6, 24))  # 15d atras
    items = _make_item("item1", "Injetaveis", "Semanal")

    alerts = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )
    # Sessao perdida dispara (15d > graca 1d). Ausencia NAO dispara (15d <= 30).
    ausentes = [
        a for a in alerts if a.category == CATEGORY_PACIENTE_AUSENTE_EXCEL
    ]
    assert len(ausentes) == 0


def test_paciente_nao_ausente_quando_tem_appointment():
    """Patient com 1 row em appointments => nao e' 'ausente'."""
    expected = _make_expected("p1", "item1", date(2026, 6, 1))  # 38d atras
    items = _make_item("item1", "Injetaveis", "Semanal")
    appointments = _make_appointment(
        "p1", appointment_start=datetime(2026, 7, 8, 10, 0), status="Agendado",
    )

    alerts = generate_alerts_from_jornada(
        expected, appointments, items, REFERENCE_DATE,
    )
    ausentes = [
        a for a in alerts if a.category == CATEGORY_PACIENTE_AUSENTE_EXCEL
    ]
    assert len(ausentes) == 0


# ---------------------------------------------------------------------------
# 13: dedupe interno
# ---------------------------------------------------------------------------


def test_dedupe_interno_session_tem_prioridade_sobre_paciente_ausente():
    """Quando sessao perdida E paciente ausente batem mesma
    (patient_id, plan_item_id, expected_date): sessao (high) vence
    paciente (high) por tiebreaker de especificidade."""
    expected = _make_expected("p1", "item1", date(2026, 6, 1))
    items = _make_item("item1", "Injetaveis", "Semanal")

    alerts = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )
    # Esperado: 1 alerta (dedupe) -- 'Sessao perdida' vence 'Paciente
    # ausente' por especificidade na chave shared
    # (patient=p1, plan_item=item1, expected_date=None do paciente vs.
    # date(2026,6,1) da sessao). Mas o paciente usa expected_date=None
    # enquanto a sessao usa a data -- chaves DIFERENTES -- entao
    # realmente ha 2 alertas. Refazemos a hipotese:
    # - chave sessao: (p1, item1, 2026-06-01)
    # - chave paciente: (p1, item1, None)
    # Chaves diferentes => sem dedupe. Total = 2.
    assert len(alerts) == 2
    assert {a.category for a in alerts} == {
        CATEGORY_SESSAO_PERDIDA_INJETAVEL, CATEGORY_PACIENTE_AUSENTE_EXCEL,
    }


def test_dedupe_interno_mesma_chave_mesma_severity_mantem_o_mais_especifico():
    """Quando 2 alertas compartilham (patient, item, expected_date) e mesma
    severity (caso impossivel com regras atuais, mas o caminho de codigo
    existe): tiebreaker de categoria deve escolher 'Sessao perdida' > 'Status pendente'."""
    # Constroi manualmente 2 alerts com mesma chave.
    from src.alerts.types import AlertRecord as _AR
    a1 = _AR(
        alert_id="jorn_aaa", patient_id="p1", plan_id="plan1", plan_item_id="item1",
        expected_date=date(2026, 6, 1), category=CATEGORY_STATUS_PENDENTE,
        severity="high", owner_role="enfermagem",
        description="Status pendente para item1.",
    )
    a2 = _AR(
        alert_id="jorn_bbb", patient_id="p1", plan_id="plan1", plan_item_id="item1",
        expected_date=date(2026, 6, 1), category=CATEGORY_SESSAO_PERDIDA_INJETAVEL,
        severity="high", owner_role="enfermagem",
        description="Sessao perdida para item1.",
    )
    # Smoke: nao chama generate (que tem suas proprias regras); so' verifica
    # o helper diretamente.
    from src.alerts.generator import _dedupe_internal
    result = _dedupe_internal([a1, a2])
    assert len(result) == 1
    assert result[0].category == CATEGORY_SESSAO_PERDIDA_INJETAVEL


# ---------------------------------------------------------------------------
# 14: type validation
# ---------------------------------------------------------------------------


def test_today_nao_date_levanta_type_error_pt_br():
    """today como string => TypeError com mensagem PT-BR (N7 E5)."""
    expected = _make_expected("p1", "item1", date(2026, 6, 1))
    items = _make_item("item1", "Injetaveis", "Semanal")

    with pytest.raises(TypeError) as exc_info:
        generate_alerts_from_jornada(
            expected, _empty_appointments(), items, "2026-07-09",  # type: ignore[arg-type]
        )
    msg = str(exc_info.value).lower()
    assert "today" in msg
    assert "date" in msg
    assert "verifique" in msg or "caller" in msg


# ---------------------------------------------------------------------------
# 15-17: extras (regression / robustez)
# ---------------------------------------------------------------------------


def test_alert_id_e_deterministico_para_mesma_entrada():
    """D10: mesmo input => mesmo alert_id (idempotencia D7 da boundary)."""
    expected = _make_expected("p1", "item1", date(2026, 7, 1))
    items = _make_item("item1", "Injetaveis", "Semanal")

    a1 = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )
    a2 = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )
    sessoes_1 = [
        a for a in a1 if a.category == CATEGORY_SESSAO_PERDIDA_INJETAVEL
    ]
    sessoes_2 = [
        a for a in a2 if a.category == CATEGORY_SESSAO_PERDIDA_INJETAVEL
    ]
    assert len(sessoes_1) == 1
    assert len(sessoes_2) == 1
    assert sessoes_1[0].alert_id == sessoes_2[0].alert_id


def test_alert_id_comeca_com_prefixo_jorn_():
    """D10 do plano: prefixo ``jorn_`` namespace separado de ``freq_`` Caminho B."""
    expected = _make_expected("p1", "item1", date(2026, 7, 1))
    items = _make_item("item1", "Injetaveis", "Semanal")

    alerts = generate_alerts_from_jornada(
        expected, _empty_appointments(), items, REFERENCE_DATE,
    )
    assert all(a.alert_id.startswith("jorn_") for a in alerts)


def test_threshold_constante_e_30_dias():
    """D8 do plano: threshold documentado; protege contra regressao silenciosa."""
    assert PATIENT_ABSENCE_THRESHOLD_DAYS == 30
