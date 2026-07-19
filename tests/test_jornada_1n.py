"""Tests for ``apply_actual_date_by_item`` -- matcher 1-real-N-expected.

Fase 6 do MVP Jornada Clinica: o matcher antigo
(:func:`src.jornada.expected_dates.apply_last_actual_date`) casa
1 :class:`RealAppointment` -> 1 :class:`ExpectedAppointment` (chave
de consumo: ``appointment_id``). Isso quebra quando 1 visita real cobre
N itens do plano ("Tirzerp + IM + EV + Acomp" = 4 expecteds), porque
so' 1 deles vira ``atendido`` por default e os outros caem em
``atrasado``.

O matcher novo (:func:`apply_actual_date_by_item`) casa 1
:class:`RealAppointmentItem` -> 1 :class:`ExpectedAppointment` (chave
de consumo: tupla ``(appointment_id, plan_item_id)``). 1 visita real
com N items cobre ate N expecteds, 1 por item.

Estes testes sao isolados (apenas funcao pura, sem I/O) e complementam
os 16 testes legados em ``tests/test_core_jornada.py``. Reuso os
helpers ``_make_expected`` / ``_make_real`` -- mas estendo para
fabricar :class:`RealAppointmentItem` tambem.

LGPD: zero I/O, zero data layer, zero fixtures reais. Apenas
dataclasses sinteticas. Alinhado com o padrao de
``test_core_jornada.py``.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from src.jornada import (
    ATTENDED_REAL_STATUS,
    MATCH_GRACE_DAYS,
    MISSED_STATUS,
    PLANNED_STATUS,
    ROLLED_STATUS,
    apply_actual_date_by_item,
    apply_last_actual_date,  # noqa: F401 -- usado no teste de compat
)
from src.jornada.types import (
    ExpectedAppointment,
    RealAppointment,
    RealAppointmentItem,
)

# ---------------------------------------------------------------------------
# Constantes de teste (espelham test_core_jornada.py)
# ---------------------------------------------------------------------------

REFERENCE_DATE = date(2026, 6, 23)
DEFAULT_CREATED = datetime(2026, 6, 23, 12, 0, 0)
DEFAULT_PATIENT = "pat_test_001"
DEFAULT_PLAN = "plan_test_001"


def _make_expected(
    *,
    expected_appointment_id: str = "ea_new_001",
    patient_id: str = DEFAULT_PATIENT,
    plan_id: str = DEFAULT_PLAN,
    plan_item_id: str = "item_new_001",
    session_index: int = 1,
    expected_date: date = REFERENCE_DATE,
    actual_date: date | None = None,
    status: str = PLANNED_STATUS,
    last_actual_date: date | None = None,
) -> ExpectedAppointment:
    """Sintetiza um ``ExpectedAppointment`` com defaults parecidos aos testes legados."""
    return ExpectedAppointment(
        expected_appointment_id=expected_appointment_id,
        patient_id=patient_id,
        plan_id=plan_id,
        plan_item_id=plan_item_id,
        session_index=session_index,
        expected_date=expected_date,
        actual_date=actual_date,
        status=status,
        last_actual_date=last_actual_date,
        source="pdf_wizard",
        created_at=DEFAULT_CREATED,
        updated_at=DEFAULT_CREATED,
    )


def _make_real_item(
    *,
    appointment_item_id: str = "appt_item_test_001",
    appointment_id: str = "appt_test_001",
    patient_id: str = DEFAULT_PATIENT,
    plan_item_id: str = "item_new_001",
    appointment_start: datetime = datetime(2026, 6, 23, 9, 0, 0),
    status: str = ATTENDED_REAL_STATUS,
) -> RealAppointmentItem:
    """Sintetiza um ``RealAppointmentItem`` (Fase 6)."""
    return RealAppointmentItem(
        appointment_item_id=appointment_item_id,
        appointment_id=appointment_id,
        patient_id=patient_id,
        plan_item_id=plan_item_id,
        appointment_start=appointment_start,
        status=status,
    )


def _by_id(updates: list[ExpectedAppointment], ea_id: str) -> ExpectedAppointment | None:
    """Pega o update (se houver) para um ``expected_appointment_id``."""
    for u in updates:
        if u.expected_appointment_id == ea_id:
            return u
    return None


# ---------------------------------------------------------------------------
# 1. Cenario central: 1 visita real cobre 3 items (Tirzep + IM + EV)
#    -> 3 expecteds devem virar `atendido`
# ---------------------------------------------------------------------------


def test_one_visit_three_items_matches_three_expecteds() -> None:
    """A visita 8185757 em 13/11/2025 cobre 3 items do plano (Tirzep + IM + EV).
    Os 3 expecteds para o mesmo dia devem virar ``atendido``.

    Equivale ao caso de producao do Cliente: 1 visita Excel com
    "Medicamentos (Tirzep), IM, EV" -> 3 rows em appointment_items
    -> 3 expecteds satisfeitos.
    """
    visit_date = date(2026, 11, 13)
    expected_tirzep = _make_expected(
        expected_appointment_id="ea_tirzep", plan_item_id="item_new_001",
        expected_date=visit_date,
    )
    expected_im = _make_expected(
        expected_appointment_id="ea_im", plan_item_id="item_new_003",
        expected_date=visit_date,
    )
    expected_ev = _make_expected(
        expected_appointment_id="ea_ev", plan_item_id="item_new_004",
        expected_date=visit_date,
    )
    expected_acomp = _make_expected(
        expected_appointment_id="ea_acomp", plan_item_id="item_new_005",
        expected_date=visit_date,  # tambem esperado pra esse dia
    )

    # 1 visita REAL = 1 appointment_id; 3 appointment_items
    # (mesma visita, plan_item_ids diferentes).
    real_items = [
        _make_real_item(
            appointment_item_id="ait_001",
            appointment_id="appt_8575",
            plan_item_id="item_new_001",  # Tirzep
            appointment_start=datetime(2026, 11, 13, 12, 0),
        ),
        _make_real_item(
            appointment_item_id="ait_003",
            appointment_id="appt_8575",  # mesmo appointment_id
            plan_item_id="item_new_003",  # IM
            appointment_start=datetime(2026, 11, 13, 12, 0),
        ),
        _make_real_item(
            appointment_item_id="ait_004",
            appointment_id="appt_8575",  # mesmo appointment_id
            plan_item_id="item_new_004",  # EV
            appointment_start=datetime(2026, 11, 13, 12, 0),
        ),
    ]

    today = visit_date + timedelta(days=1)  # 1 dia apos a visita
    updates = apply_actual_date_by_item(
        [expected_tirzep, expected_im, expected_ev, expected_acomp],
        real_items,
        today,
    )

    # Tirzep, IM, EV -> atendido
    tirzep_update = _by_id(updates, "ea_tirzep")
    im_update = _by_id(updates, "ea_im")
    ev_update = _by_id(updates, "ea_ev")
    assert tirzep_update is not None
    assert tirzep_update.status == ROLLED_STATUS
    assert tirzep_update.actual_date == visit_date
    assert im_update is not None
    assert im_update.status == ROLLED_STATUS
    assert ev_update is not None
    assert ev_update.status == ROLLED_STATUS

    # Acomp nao tem visita mas o prazo (expected_date + MATCH_GRACE_DAYS = 2026-11-14)
    # ainda NAO venceu (today=2026-11-14 < 2026-11-14 e' falso, mas
    # today=2026-11-14 == expected_date+1, e a condicao e' "<" estrito),
    # entao NAO deve virar atrasado ainda -- fica inalterado (sem update).
    assert _by_id(updates, "ea_acomp") is None


# ---------------------------------------------------------------------------
# 2. Visit com 1 item, mas 2 expecteds no mesmo dia: so' 1 vira atendido
# ---------------------------------------------------------------------------


def test_visit_with_one_item_only_matches_one_of_two_expecteds() -> None:
    """1 visita cobre so' Tirzep (item_new_001). O expected de IM
    (item_new_003) NAO tem correspondente real -> se ja' passou do
    prazo, vira ``atrasado``.
    """
    visit_date = date(2026, 11, 13)
    tirzep = _make_expected(
        expected_appointment_id="ea_tirzep", plan_item_id="item_new_001",
        expected_date=visit_date,
    )
    im = _make_expected(
        expected_appointment_id="ea_im", plan_item_id="item_new_003",
        expected_date=visit_date,
    )

    real_items = [
        _make_real_item(
            appointment_item_id="ait_001",
            plan_item_id="item_new_001",  # so' Tirzep
            appointment_start=datetime(2026, 11, 13, 12, 0),
        ),
    ]

    # Passados MATCH_GRACE_DAYS para IM virar atrasado
    today = visit_date + timedelta(days=MATCH_GRACE_DAYS + 5)

    updates = apply_actual_date_by_item([tirzep, im], real_items, today)

    tirzep_update = _by_id(updates, "ea_tirzep")
    im_update = _by_id(updates, "ea_im")
    assert tirzep_update is not None
    assert tirzep_update.status == ROLLED_STATUS
    assert im_update is not None
    assert im_update.status == MISSED_STATUS
    assert im_update.actual_date is None  # atrasado NAO preenche actual_date


# ---------------------------------------------------------------------------
# 3. consumed_real_items: mesma appointment_id pode ser consumida N vezes
#    (uma por plan_item_id diferente)
# ---------------------------------------------------------------------------


def test_same_appointment_id_consumed_multiple_times_for_different_items() -> None:
    """Regression guard para o bug original: o matcher antigo usava
    ``consumed_real: set[appointment_id]`` e perdia N-1 items por
    visita. Este teste valida que o matcher novo aceita o mesmo
    ``appointment_id`` em multiplos matches, 1 por ``plan_item_id``.
    """
    visit_date = date(2026, 11, 13)
    # 5 expecteds, todos para a mesma data (simula um plano rico):
    plan_items = ["item_new_001", "item_new_002", "item_new_003", "item_new_004", "item_new_005"]
    expecteds = [
        _make_expected(
            expected_appointment_id=f"ea_{pi}",
            plan_item_id=pi,
            expected_date=visit_date,
        )
        for pi in plan_items
    ]

    # 1 visita REAL atende TODOS os 5 items (visita mega).
    visit_id = "appt_mega"
    real_items = [
        _make_real_item(
            appointment_item_id=f"ait_{pi}",
            appointment_id=visit_id,
            plan_item_id=pi,
            appointment_start=datetime(2026, 11, 13, 12, 0),
        )
        for pi in plan_items
    ]

    today = visit_date + timedelta(days=1)
    updates = apply_actual_date_by_item(expecteds, real_items, today)

    # TODOS os 5 expecteds devem virar atendido.
    assert len(updates) == 5
    for u in updates:
        assert u.status == ROLLED_STATUS
        assert u.actual_date == visit_date


# ---------------------------------------------------------------------------
# 4. Different dates for same plan_item_id: matcher eh granular
# ---------------------------------------------------------------------------


def test_matches_per_plan_item_id_pair() -> None:
    """Duas visitas reais, cada uma para um item diferente. Cada
    expected casa com sua visita independentemente.
    """
    e_tirzep = _make_expected(
        expected_appointment_id="ea_tirzep", plan_item_id="item_new_001",
        expected_date=date(2026, 11, 13),
    )
    e_im_today = _make_expected(
        expected_appointment_id="ea_im", plan_item_id="item_new_003",
        expected_date=date(2026, 11, 20),
    )

    real_items = [
        _make_real_item(
            appointment_item_id="ait_001",
            plan_item_id="item_new_001",
            appointment_start=datetime(2026, 11, 13, 12, 0),
        ),
        _make_real_item(
            appointment_item_id="ait_003",
            plan_item_id="item_new_003",
            appointment_start=datetime(2026, 11, 20, 12, 0),
        ),
    ]

    today = date(2026, 11, 25)
    updates = apply_actual_date_by_item([e_tirzep, e_im_today], real_items, today)

    assert len(updates) == 2
    assert _by_id(updates, "ea_tirzep").status == ROLLED_STATUS
    assert _by_id(updates, "ea_im").status == ROLLED_STATUS


# ---------------------------------------------------------------------------
# 5. Idempotencia (re-rodar com actual_date ja' preenchido == 0 updates)
# ---------------------------------------------------------------------------


def test_idempotent_when_actual_date_already_set() -> None:
    """Um expected que ja' foi atendido antes NAO deve ser re-casado.

    Isso evita o "duplo match" quando sync roda 2x.
    """
    visit_date = date(2026, 11, 13)
    e_tirzep = _make_expected(
        expected_appointment_id="ea_tirzep", plan_item_id="item_new_001",
        expected_date=visit_date,
        actual_date=visit_date,  # JA' atendido
        status=ROLLED_STATUS,
        last_actual_date=visit_date,
    )

    real_items = [
        _make_real_item(plan_item_id="item_new_001"),
    ]

    today = date(2026, 11, 25)
    updates = apply_actual_date_by_item([e_tirzep], real_items, today)
    assert updates == []


# ---------------------------------------------------------------------------
# 6. Status nao-"Atendido" e' ignorado
# ---------------------------------------------------------------------------


def test_only_attended_status_is_considered() -> None:
    """Real items com ``status='Cancelado'``, ``'Agendado'`` etc. NAO
    casam (so' ``Atendido``). Sem match -> ``atrasado`` quando
    passado o prazo.
    """
    visit_date = date(2026, 11, 13)
    e_tirzep = _make_expected(
        expected_appointment_id="ea_tirzep", plan_item_id="item_new_001",
        expected_date=visit_date,
    )
    real_items = [
        _make_real_item(
            plan_item_id="item_new_001",
            status="Cancelado",  # nao casa
        ),
    ]

    today = visit_date + timedelta(days=MATCH_GRACE_DAYS + 5)
    updates = apply_actual_date_by_item([e_tirzep], real_items, today)

    u = _by_id(updates, "ea_tirzep")
    assert u is not None
    assert u.status == MISSED_STATUS


# ---------------------------------------------------------------------------
# 7. Match grace: visita 1 dia antes casa com expected do dia seguinte
# ---------------------------------------------------------------------------


def test_match_grace_window_handles_off_by_one() -> None:
    """O matcher usa ``MATCH_GRACE_DAYS`` para cobrir off-by-one de
    timezone. Visita em D-1 (ate MATCH_GRACE_DAYS dias antes) ainda
    casa com expected em D.
    """
    expected_date = date(2026, 11, 13)
    e = _make_expected(
        expected_appointment_id="ea_001", plan_item_id="item_new_001",
        expected_date=expected_date,
    )
    real_items = [
        _make_real_item(
            plan_item_id="item_new_001",
            appointment_start=datetime(
                2026, 11, 13 - MATCH_GRACE_DAYS, 23, 0  # borda exata
            ),
        ),
    ]
    today = date(2026, 11, 25)
    updates = apply_actual_date_by_item([e], real_items, today)
    assert len(updates) == 1
    assert _by_id(updates, "ea_001").status == ROLLED_STATUS


def test_outside_grace_window_does_not_match() -> None:
    """Visita alem de MATCH_GRACE_DAYS NAO casa. Por exemplo, visita
    em D-(MATCH_GRACE_DAYS+1) nao casa com expected em D.
    """
    expected_date = date(2026, 11, 13)
    e = _make_expected(
        expected_appointment_id="ea_001", plan_item_id="item_new_001",
        expected_date=expected_date,
    )
    real_items = [
        _make_real_item(
            plan_item_id="item_new_001",
            appointment_start=datetime(
                2026, 11, 13 - (MATCH_GRACE_DAYS + 1), 12, 0,
            ),
        ),
    ]
    today = date(2026, 12, 1)
    updates = apply_actual_date_by_item([e], real_items, today)
    u = _by_id(updates, "ea_001")
    assert u is not None
    assert u.status == MISSED_STATUS  # passou do prazo de match


# ---------------------------------------------------------------------------
# 8. TypeError today errado
# ---------------------------------------------------------------------------


def test_today_must_be_date() -> None:
    """``today`` tem que ser ``datetime.date``. None, datetime, string = TypeError."""
    e = _make_expected()
    with pytest.raises(TypeError, match="today deve ser datetime.date"):
        apply_actual_date_by_item([e], [], today=None)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="today deve ser datetime.date"):
        apply_actual_date_by_item([e], [], today="2026-11-13")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 9. Compativelidade: matcher legado (deprecated) ainda funciona
# ---------------------------------------------------------------------------


def test_legacy_matcher_still_callable() -> None:
    """O matcher antigo :func:`apply_last_actual_date` continua
    exportado e funcional. A boundary (Fase 6) faz fallback para ele
    quando ``appointment_items.plan_item_id`` esta' vazio.
    """
    e = _make_expected(
        plan_item_id="item_new_001",
        expected_date=date(2026, 11, 13),
    )
    real = RealAppointment(
        appointment_id="appt_001",
        patient_id=DEFAULT_PATIENT,
        appointment_start=datetime(2026, 11, 13, 12, 0),
        status=ATTENDED_REAL_STATUS,
    )
    today = date(2026, 11, 25)
    updates = apply_last_actual_date([e], [real], today)
    assert len(updates) == 1
    assert updates[0].status == ROLLED_STATUS
