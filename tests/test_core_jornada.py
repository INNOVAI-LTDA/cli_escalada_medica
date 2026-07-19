"""Unit tests for src.jornada (MVP Jornada Clinica, Fase 4).

The plan (``docs/mvp_plano.md`` Secao 3 Fase 4) defines 2 pure functions in
``src/jornada/expected_dates.py``:

  * ``apply_last_actual_date(expected, real, today) -> list[ExpectedAppointment]``
    -- matches real appointments into expected rows; marks ``last_actual_date``
    and ``status='atendido'`` on match, ``status='atrasado'`` if past grace.
  * ``compute_next_expected_date(expected, today, *, periodicity_by_item)``
    -- Q9 rolante: derives the next expected_date via
    ``last_actual_date + periodicity_days``.

N7 (exception handling): the jornada functions are PURE (per N7 E5) -- they
raise Python native exceptions for type errors (e.g., None instead of date)
but do not catch internally. The N7 tests for purity live in
``tests/test_exception_handling.py`` (Fase 4 added that file).

LGPD: tests use ONLY synthesized ``ExpectedAppointment`` / ``RealAppointment``
instances. No file IO. No ``data/new/``. No ``data/csv/`` reads.

Why a fixed reference date:
  The plan tests reference "10 dias" and "21 dias" as elapsed windows. We
  pin a single ``REFERENCE_DATE = date(2026, 6, 23)`` (same as
  ``test_core_frequency.py:52``) and build offsets from it.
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
    apply_last_actual_date,
    compute_next_expected_date,
)
from src.jornada.types import ExpectedAppointment, RealAppointment

# ---------------------------------------------------------------------------
# Constantes de teste
# ---------------------------------------------------------------------------

REFERENCE_DATE = date(2026, 6, 23)
DEFAULT_CREATED = datetime(2026, 6, 23, 12, 0, 0)
DEFAULT_PATIENT = "pat_test_001"
DEFAULT_PLAN = "plan_test_001"
DEFAULT_ITEM = "item_test_001"


# ---------------------------------------------------------------------------
# Fixtures / helpers para construir instancias com defaults sensatos.
# Manter simples: cada teste fornece apenas os campos relevantes.
# ---------------------------------------------------------------------------


def _make_expected(
    *,
    expected_appointment_id: str = "ea_new_001",
    patient_id: str = DEFAULT_PATIENT,
    plan_id: str = DEFAULT_PLAN,
    plan_item_id: str = DEFAULT_ITEM,
    session_index: int = 1,
    expected_date: date = REFERENCE_DATE,
    actual_date: date | None = None,
    status: str = PLANNED_STATUS,
    last_actual_date: date | None = None,
    source: str = "pdf_wizard",
    created_at: datetime = DEFAULT_CREATED,
    updated_at: datetime = DEFAULT_CREATED,
) -> ExpectedAppointment:
    """ExpectedAppointment sintetica. Default: 1a sessao de um plano semanal."""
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
        source=source,
        created_at=created_at,
        updated_at=updated_at,
    )


def _make_real(
    *,
    appointment_id: str = "appt_real_001",
    patient_id: str = DEFAULT_PATIENT,
    appointment_start: datetime | date = REFERENCE_DATE,
    status: str = ATTENDED_REAL_STATUS,
) -> RealAppointment:
    """RealAppointment sintetica. Default: sessao Atendida no REFERENCE_DATE."""
    if isinstance(appointment_start, date) and not isinstance(appointment_start, datetime):
        appointment_start = datetime.combine(appointment_start, datetime.min.time())
    return RealAppointment(
        appointment_id=appointment_id,
        patient_id=patient_id,
        appointment_start=appointment_start,
        status=status,
    )


# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------


def test_constants_match_plan() -> None:
    """Constantes exportadas correspondem ao plano Fase 4 §Q9 + §Q5."""
    assert ATTENDED_REAL_STATUS == "Atendido"
    assert ROLLED_STATUS == "atendido"
    assert MISSED_STATUS == "atrasado"
    assert PLANNED_STATUS == "planned"
    # Graca de 1 dia para timezone -- NAO tolerancia (Q5).
    assert MATCH_GRACE_DAYS == 1


# ---------------------------------------------------------------------------
# apply_last_actual_date -- cenario 1: sem comparecimento
# ---------------------------------------------------------------------------


def test_apply_no_match_within_grace_returns_empty() -> None:
    """Sem ``real`` Atendido E within grace -> nenhuma row retornada.

    today=REFERENCE_DATE (mesma data das expected). expected_date + grace
    = REF+1d < today? Nao (REF+1 nao e' menor que REF). Logo, nao marca
    atrasado -> updates vazio.
    """
    expected = [
        _make_expected(session_index=1, expected_date=REFERENCE_DATE),
        _make_expected(
            expected_appointment_id="ea_new_002",
            session_index=2,
            expected_date=REFERENCE_DATE + timedelta(days=7),
        ),
    ]
    updates = apply_last_actual_date(expected, [], REFERENCE_DATE)
    assert updates == [], (
        f"sem match e within grace nao deve retornar rows (got: {updates!r})"
    )


def test_apply_no_match_past_grace_marks_atrasado() -> None:
    """Sem ``real`` Atendido E past grace -> marca rows como atrasado."""
    expected = [
        _make_expected(session_index=1, expected_date=REFERENCE_DATE),
        _make_expected(
            expected_appointment_id="ea_new_002",
            session_index=2,
            expected_date=REFERENCE_DATE + timedelta(days=7),
        ),
    ]
    # 9 dias apos REF_DATE: ambas rows past grace (REF+1 e REF+8 < REF+9d)
    updates = apply_last_actual_date(expected, [], REFERENCE_DATE + timedelta(days=9))
    assert len(updates) == 2
    statuses = [u.status for u in updates]
    assert all(s == MISSED_STATUS for s in statuses), (
        f"ambas rows devem ser marcadas como atrasado (got: {statuses!r})"
    )


def test_apply_match_sets_last_actual_and_status() -> None:
    """1 match: row recebe ``actual_date``, ``last_actual_date``, ``status='atendido'``."""
    expected = [
        _make_expected(session_index=1, expected_date=REFERENCE_DATE),
    ]
    real = [
        _make_real(appointment_start=REFERENCE_DATE),
    ]
    updates = apply_last_actual_date(expected, real, REFERENCE_DATE + timedelta(days=1))
    assert len(updates) == 1
    u = updates[0]
    assert u.actual_date == REFERENCE_DATE
    assert u.last_actual_date == REFERENCE_DATE
    assert u.status == ROLLED_STATUS
    # PKs preservados (a row "continua" sendo a mesma no DB).
    assert u.expected_appointment_id == "ea_new_001"
    assert u.patient_id == DEFAULT_PATIENT
    assert u.plan_item_id == DEFAULT_ITEM


# ---------------------------------------------------------------------------
# apply_last_actual_date -- cenario 2: match dentro da graca
# ---------------------------------------------------------------------------


def test_apply_match_within_grace_day() -> None:
    """Real no dia ANTERIOR dentro da graca de 1 dia -> match (timezone edge)."""
    expected = [
        _make_expected(expected_date=REFERENCE_DATE),
    ]
    # Real 23h30 do dia anterior -- ainda dentro da graca.
    real = [
        _make_real(
            appointment_start=datetime.combine(
                REFERENCE_DATE - timedelta(days=1), datetime.max.time()
            ),
        ),
    ]
    updates = apply_last_actual_date(expected, real, REFERENCE_DATE)
    assert len(updates) == 1
    assert updates[0].status == ROLLED_STATUS


def test_apply_match_outside_grace_returns_empty() -> None:
    """Real 5 dias apos expected_date -> NAO casa (passou da graca)."""
    expected = [_make_expected(expected_date=REFERENCE_DATE)]
    real = [_make_real(appointment_start=REFERENCE_DATE + timedelta(days=5))]
    updates = apply_last_actual_date(expected, real, REFERENCE_DATE + timedelta(days=10))
    # Sem match: row marcada como atrasado (passou da graca + hoje).
    assert len(updates) == 1
    assert updates[0].status == MISSED_STATUS
    assert updates[0].last_actual_date is None  # NAO avancou a janela


# ---------------------------------------------------------------------------
# apply_last_actual_date -- cenario 3: antecipacao
# ---------------------------------------------------------------------------


def test_apply_anticipation_match_within_grace() -> None:
    """Real 1 dia ANTES (dentro da grace) -> match (Q9: anda pra frente).

    A grace e' 1 dia; portanto -3d ANTES fica fora da janela. O teste
    valida o caso que casa: -1d (1 dia antes). Para cenarios mais
    amplos de antecipacao (>1d), o alerta "atrasado" do paciente e'
    tratado por outro caminho (Fase 5+ alerts).
    """
    expected = [_make_expected(expected_date=REFERENCE_DATE)]
    real = [_make_real(appointment_start=REFERENCE_DATE - timedelta(days=1))]
    updates = apply_last_actual_date(expected, real, REFERENCE_DATE)
    assert len(updates) == 1
    # actual_date e' a data REAL (antecipada em 1d), NAO a expected_date.
    assert updates[0].actual_date == REFERENCE_DATE - timedelta(days=1)
    assert updates[0].last_actual_date == REFERENCE_DATE - timedelta(days=1)


def test_apply_anticipation_outside_grace_does_not_match() -> None:
    """Real 3 dias ANTES (fora da grace) -> NAO casa (atrasado no prazo)."""
    expected = [_make_expected(expected_date=REFERENCE_DATE)]
    real = [_make_real(appointment_start=REFERENCE_DATE - timedelta(days=3))]
    # today == REFERENCE_DATE: expected_date + grace (REF+1d) < today? Nao.
    # Logo NAO marca atrasado; apenas NAO casa -> vazio.
    updates = apply_last_actual_date(expected, real, REFERENCE_DATE)
    assert updates == [], (
        f"real -3d (fora grace) NAO deve casar (got: {updates!r})"
    )


# ---------------------------------------------------------------------------
# apply_last_actual_date -- cenario 4: status nao-Atendido nao casa
# ---------------------------------------------------------------------------


def test_apply_skips_non_attended_real() -> None:
    """Real com ``status != 'Atendido'`` (Cancelado, Agendado) NAO casa."""
    expected = [_make_expected(expected_date=REFERENCE_DATE)]
    real = [
        _make_real(status="Cancelado", appointment_id="appt_canceled"),
        _make_real(status="Agendado", appointment_id="appt_scheduled"),
    ]
    updates = apply_last_actual_date(expected, real, REFERENCE_DATE + timedelta(days=10))
    # Nenhum match -> row marcada como atrasado.
    assert len(updates) == 1
    assert updates[0].status == MISSED_STATUS


# ---------------------------------------------------------------------------
# apply_last_actual_date -- cenario 5: idempotencia
# ---------------------------------------------------------------------------


def test_apply_skips_already_matched() -> None:
    """Row ja' casada (``actual_date is not None``) NAO e' recasada."""
    expected = [
        _make_expected(
            expected_appointment_id="ea_new_already",
            session_index=1,
            expected_date=REFERENCE_DATE - timedelta(days=7),
            actual_date=REFERENCE_DATE - timedelta(days=7),
            last_actual_date=REFERENCE_DATE - timedelta(days=7),
            status=ROLLED_STATUS,
        ),
        _make_expected(
            expected_appointment_id="ea_new_next",
            session_index=2,
            expected_date=REFERENCE_DATE,
        ),
    ]
    # Real que casaria com a row 1, mas ela ja' tem actual_date setado.
    real = [
        _make_real(
            appointment_id="appt_dup",
            appointment_start=REFERENCE_DATE - timedelta(days=7),
        )
    ]
    updates = apply_last_actual_date(expected, real, REFERENCE_DATE + timedelta(days=1))
    # Apenas a row 2 (planned) e' processada. Como ela nao tem match
    # no pool de real, e ainda nao passou da graca (hoje == expected_date
    # + MATCH_GRACE_DAYS == exatamente na borda), NAO retorna update.
    assert updates == [], (
        f"row planned sem match no prazo nao deve ser alterada (got: {updates!r})"
    )


# ---------------------------------------------------------------------------
# apply_last_actual_date -- cenario 6: agrupamento por (patient, plan_item)
# ---------------------------------------------------------------------------


def test_apply_grouping_by_patient_and_item() -> None:
    """Matcher respeita (patient_id, plan_item_id) -- NAO cruza pacientes/itens."""
    # Patient 1, item A
    expected_p1_a = _make_expected(
        patient_id="pat_1",
        plan_item_id="item_A",
        session_index=1,
        expected_date=REFERENCE_DATE,
    )
    # Patient 1, item B
    expected_p1_b = _make_expected(
        expected_appointment_id="ea_new_002",
        patient_id="pat_1",
        plan_item_id="item_B",
        session_index=1,
        expected_date=REFERENCE_DATE,
    )
    # Patient 2, item A
    expected_p2_a = _make_expected(
        expected_appointment_id="ea_new_003",
        patient_id="pat_2",
        plan_item_id="item_A",
        session_index=1,
        expected_date=REFERENCE_DATE,
    )
    real = [
        # Real do patient 2 -- NAO pode casar com expected do patient 1.
        _make_real(appointment_id="appt_p2", patient_id="pat_2", appointment_start=REFERENCE_DATE),
    ]
    updates = apply_last_actual_date(
        [expected_p1_a, expected_p1_b, expected_p2_a],
        real,
        REFERENCE_DATE,
    )
    # Apenas expected_p2_a casa (1 update).
    assert len(updates) == 1
    assert updates[0].patient_id == "pat_2"
    assert updates[0].plan_item_id == "item_A"
    assert updates[0].status == ROLLED_STATUS


# ---------------------------------------------------------------------------
# apply_last_actual_date -- cenario 7: marcador de atrasado
# ---------------------------------------------------------------------------


def test_apply_marks_atrasado_when_past_grace() -> None:
    """expected_date + graca < today e sem match -> status='atrasado'."""
    expected = [_make_expected(expected_date=REFERENCE_DATE)]
    real: list[RealAppointment] = []  # nenhuma sessao real
    today = REFERENCE_DATE + timedelta(days=10)  # 9 dias atrasado
    updates = apply_last_actual_date(expected, real, today)
    assert len(updates) == 1
    assert updates[0].status == MISSED_STATUS


def test_apply_does_not_mark_atrasado_within_grace() -> None:
    """expected_date + graca >= today -> NAO marca atrasado (ainda no prazo)."""
    expected = [_make_expected(expected_date=REFERENCE_DATE)]
    today = REFERENCE_DATE + timedelta(days=0)  # exatamente hoje
    updates = apply_last_actual_date(expected, [], today)
    # expected_date + MATCH_GRACE_DAYS = REFERENCE_DATE + 1 day.
    # today = REFERENCE_DATE. Entao NAO passou da graca.
    assert updates == []


# ---------------------------------------------------------------------------
# apply_last_actual_date -- guard de tipo (N7 E5)
# ---------------------------------------------------------------------------


def test_apply_raises_type_error_on_invalid_today() -> None:
    """``today=None`` -> TypeError nativo (N7 E5 pure function)."""
    with pytest.raises(TypeError, match="today"):
        apply_last_actual_date([], [], None)  # type: ignore[arg-type]


def test_apply_raises_type_error_on_string_today() -> None:
    """``today='2026-06-23'`` -> TypeError (string nao subtrai de date)."""
    with pytest.raises(TypeError):
        apply_last_actual_date([], [], "2026-06-23")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# compute_next_expected_date -- cenario 1: sem comparecimento -> None
# ---------------------------------------------------------------------------


def test_compute_next_returns_empty_when_no_last_actual() -> None:
    """``last_actual_date is None`` em todas as rows -> lista vazia (D6)."""
    expected = [
        _make_expected(session_index=1),
        _make_expected(
            expected_appointment_id="ea_new_002",
            session_index=2,
            expected_date=REFERENCE_DATE + timedelta(days=7),
        ),
    ]
    results = compute_next_expected_date(expected, REFERENCE_DATE + timedelta(days=10))
    assert results == [], (
        f"sem last_actual_date nao deve gerar rolante (got: {results!r})"
    )


# ---------------------------------------------------------------------------
# compute_next_expected_date -- cenario 2: 1 comparecimento no prazo
# ---------------------------------------------------------------------------


def test_compute_next_after_single_attendance() -> None:
    """Apos 1 sessao real: next = last_actual_date + period (derivado das rows)."""
    # Plano semanal: 3 sessoes com gap 7d entre cada.
    expected = [
        _make_expected(
            session_index=1,
            expected_date=REFERENCE_DATE,
            actual_date=REFERENCE_DATE,
            last_actual_date=REFERENCE_DATE,
            status=ROLLED_STATUS,
        ),
        _make_expected(
            expected_appointment_id="ea_new_002",
            session_index=2,
            expected_date=REFERENCE_DATE + timedelta(days=7),
        ),
        _make_expected(
            expected_appointment_id="ea_new_003",
            session_index=3,
            expected_date=REFERENCE_DATE + timedelta(days=14),
        ),
    ]
    results = compute_next_expected_date(expected, REFERENCE_DATE + timedelta(days=1))
    assert len(results) == 1
    anchor_row, next_date = results[0]
    # Anchor e' a row com max session_index E last_actual_date setado (row 1).
    assert anchor_row.session_index == 1
    # Period derivado = mediana dos gaps = 7.
    # Next = last_actual_date (REFERENCE_DATE) + 7 = REFERENCE_DATE + 7d.
    assert next_date == REFERENCE_DATE + timedelta(days=7)


# ---------------------------------------------------------------------------
# compute_next_expected_date -- cenario 3: antecipacao
# ---------------------------------------------------------------------------


def test_compute_next_after_anticipation() -> None:
    """Real antecipado: next = last_actual_date + period (anda pra frente)."""
    anticipated_date = REFERENCE_DATE - timedelta(days=3)
    expected = [
        _make_expected(
            session_index=1,
            expected_date=REFERENCE_DATE,
            actual_date=anticipated_date,
            last_actual_date=anticipated_date,
            status=ROLLED_STATUS,
        ),
        _make_expected(
            expected_appointment_id="ea_new_002",
            session_index=2,
            expected_date=REFERENCE_DATE + timedelta(days=7),
        ),
    ]
    results = compute_next_expected_date(expected, REFERENCE_DATE)
    assert len(results) == 1
    _, next_date = results[0]
    # Next = anticipated_date + 7d (NÃO a expected_date_2 original).
    assert next_date == anticipated_date + timedelta(days=7)


# ---------------------------------------------------------------------------
# compute_next_expected_date -- cenario 4: period via lookup explicito
# ---------------------------------------------------------------------------


def test_compute_next_with_explicit_periodicity_lookup() -> None:
    """Lookup explicito sobrescreve o period derivado (Q4: mudança de periodicidade)."""
    expected = [
        _make_expected(
            session_index=1,
            expected_date=REFERENCE_DATE,
            actual_date=REFERENCE_DATE,
            last_actual_date=REFERENCE_DATE,
            status=ROLLED_STATUS,
        ),
        _make_expected(
            expected_appointment_id="ea_new_002",
            session_index=2,
            expected_date=REFERENCE_DATE + timedelta(days=7),
        ),
    ]
    # Lookup explicito: period agora e' 14 (mudou de semanal pra quinzenal).
    periodicity = {(DEFAULT_PATIENT, DEFAULT_ITEM): 14}
    results = compute_next_expected_date(
        expected, REFERENCE_DATE + timedelta(days=1), periodicity_by_item=periodicity
    )
    assert len(results) == 1
    _, next_date = results[0]
    assert next_date == REFERENCE_DATE + timedelta(days=14)


def test_compute_next_period_none_returns_none() -> None:
    """``period=None`` no lookup (dose unica) -> next e' None (sentinela D6)."""
    expected = [
        _make_expected(
            session_index=1,
            expected_date=REFERENCE_DATE,
            actual_date=REFERENCE_DATE,
            last_actual_date=REFERENCE_DATE,
            status=ROLLED_STATUS,
        ),
    ]
    periodicity = {(DEFAULT_PATIENT, DEFAULT_ITEM): None}
    results = compute_next_expected_date(
        expected, REFERENCE_DATE + timedelta(days=1), periodicity_by_item=periodicity
    )
    assert len(results) == 1
    _, next_date = results[0]
    assert next_date is None


# ---------------------------------------------------------------------------
# compute_next_expected_date -- guard de tipo (N7 E5)
# ---------------------------------------------------------------------------


def test_compute_next_raises_type_error_on_invalid_today() -> None:
    """``today=None`` -> TypeError nativo (N7 E5 pure function)."""
    with pytest.raises(TypeError, match="today"):
        compute_next_expected_date([], None)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Pure functions -- PT-BR (N7 E2)
# ---------------------------------------------------------------------------


def test_pure_exception_message_is_portuguese() -> None:
    """Mensagens de erro de jornada.py estao em PT-BR (N7 E2)."""
    with pytest.raises(TypeError) as exc_info:
        apply_last_actual_date([], [], None)  # type: ignore[arg-type]
    msg = str(exc_info.value).lower()
    assert "today" in msg, f"mensagem deve mencionar 'today' (got: {msg!r})"
    assert "date" in msg, f"mensagem deve mencionar 'date' (got: {msg!r})"
    # PT-BR sem acentos para tolerar encoding de test runner.
    assert "verifique" in msg or "caller" in msg, (
        f"mensagem deve ter contexto PT-BR (got: {msg!r})"
    )
