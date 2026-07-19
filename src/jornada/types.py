"""Domain types for the Jornada module (MVP Fase 4).

These dataclasses mirror the v1 schema rows that the pure functions consume
and emit. They are intentionally **read-model only** -- they do not carry
behavior, just data. The boundary layer (``persistence.py``) converts to
and from ``pd.DataFrame``.

Schema reference: ``src/schemas.py:EXPECTED_SCHEMAS['expected_appointments']``
(12 colunas) e ``src/schemas.py:EXPECTED_SCHEMAS['appointments']``
(10 colunas).

Why frozen:
  Pure functions in :mod:`src.jornada.expected_dates` return **new**
  instances via :func:`dataclasses.replace`. Immutability prevents
  accidental in-place mutation of inputs and makes equality checks in
  tests stable (``@dataclass(frozen=True, eq=True)`` is the default).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class ExpectedAppointment:
    """Read-model row for ``expected_appointments``.

    Mirrors ``src/schemas.py:153-166``. PK = ``expected_appointment_id``
    (sintetico ``ea_new_NNN``).

    Attributes:
      expected_appointment_id: PK sintetico (ex.: ``ea_new_001``).
      patient_id: FK para ``patients``.
      plan_id: FK para ``treatment_plans``.
      plan_item_id: FK para ``treatment_plan_items``.
      session_index: 1..sessions_expected (NULL transientemente).
      expected_date: Data ideal da sessao (issue_date + offset).
      actual_date: Data real (preenchido quando ``apply_last_actual_date``
        casa com um ``appointments`` row). ``None`` ate la.
      status: ``planned`` inicial; ``atendido`` / ``atrasado`` /
        ``agendado`` / ``confirmado`` / ``reagendado`` / ``cancelado``
        (whitelist em ``src/schemas.py:147-149``).
      last_actual_date: Anchor rolante (Q9). ``None`` ate a primeira
        sessao real casar; depois disso, e' a data da ultima sessao
        real atendida (usado para derivar o proximo expected_date).
      source: ``pdf_wizard`` | ``excel_import`` | ``system``.
      created_at: timestamp do insert inicial (imutavel).
      updated_at: timestamp da ultima alteracao (bumped pela boundary).
    """

    expected_appointment_id: str
    patient_id: str
    plan_id: str
    plan_item_id: str
    session_index: int
    expected_date: date
    actual_date: date | None
    status: str
    last_actual_date: date | None
    source: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class RealAppointment:
    """Subset minimo de ``appointments`` usado pelo matcher LEGADO.

    .. deprecated::
        Mantido para compatibilidade com os 16 testes legados em
        ``tests/test_core_jornada.py``. A Fase 6 (MVP Jornada Clinica)
        introduziu :class:`RealAppointmentItem` que casa 1-real-N-expected.
        A boundary (:func:`src.jornada.persistence.sync_last_actual_dates`)
        faz fallback para este matcher apenas quando
        ``appointment_items.plan_item_id`` esta' todo vazio (workbook
        importado por uma via antiga, ex.: ``csv_importer``).

    Nao e' o row inteiro -- apenas os campos necessarios para o
    casamento por (patient_id, data). Quando o Fase 3 (excel_importer)
    existir e produzir rows em ``appointments``, a boundary converte
    para esta dataclass antes de chamar :func:`apply_last_actual_date`.

    Attributes:
      appointment_id: PK da tabela ``appointments``.
      patient_id: FK para ``patients``.
      appointment_start: Inicio da sessao real (``datetime`` ou
        ``date``; coerido via :func:`src.core.frequency._to_date`
        na boundary).
      status: Status IClinic (``Agendado``, ``Atendido``, ``Cancelado``,
        ``Atrasado`` -- ver ``src/csv_importer/agendamentos.py``).
        Apenas ``Atendido`` casa (move a janela Q9 para frente).
    """

    appointment_id: str
    patient_id: str
    appointment_start: datetime | date
    status: str


@dataclass(frozen=True)
class RealAppointmentItem:
    """Subset minimo de ``appointment_items`` usado pelo matcher 1-N (Fase 6).

    Uma row por servico efetivamente prestado numa visita. Quando 1
    visita real cobre N itens do plano (ex.: "Tirzep + IM + EV" em uma
    unica planilha Excel), o excel_importer produz N rows em
    ``appointment_items`` com o mesmo ``appointment_id`` mas
    ``plan_item_id`` diferentes. O matcher
    :func:`src.jornada.expected_dates.apply_actual_date_by_item`
    consome essas rows via chave ``(appointment_id, plan_item_id)``.

    Attributes:
      appointment_item_id: PK da tabela ``appointment_items``.
      appointment_id: FK para ``appointments`` (mesma para N itens da
        mesma visita).
      patient_id: FK para ``patients`` (denormalizado para evitar
        join na boundary).
      plan_item_id: FK para ``treatment_plan_items``. **Chave de
        match**: 2 expecteds do mesmo ``(patient_id, plan_item_id, data)``
        competem pelo mesmo real_item.
      appointment_start: Inicio da sessao real (``datetime`` ou
        ``date``; coerido na boundary).
      status: Apenas ``"Atendido"`` casa. Cancelado, Agendado futuro
        etc. sao filtrados antes do matcher (aproveita o indice
        ``appointment_items.status`` quando Postgres estiver ligado).
    """

    appointment_item_id: str
    appointment_id: str
    patient_id: str
    plan_item_id: str
    appointment_start: datetime | date
    status: str


__all__ = [
    "ExpectedAppointment",
    "RealAppointment",
    "RealAppointmentItem",
]
