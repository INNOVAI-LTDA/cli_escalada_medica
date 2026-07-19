"""Dataclasses for the MVP Jornada Clínica Excel importer (Fase 2).

Pure types — no I/O, no pandas, no openpyxl. Re-exported via
``src.excel_importer.__init__`` so callers can do
``from src.excel_importer import AppointmentDraft``.
"""
from __future__ import annotations

from dataclasses import dataclass, field


# ---------------------------------------------------------------------------
# Classification result for a single fragment
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FragmentClassification:
    """How one ``Agendamento`` fragment was resolved.

    A single Excel row contains a comma-separated list of fragments (one
    per procedure the visit covered). Each fragment is classified
    independently into 0..N plan items + an optional out-of-scope reason.

    Attributes:
        fragment: Original fragment text (whitespace-stripped), preserved
            verbatim for display / observability.
        plan_item_ids: Plan items this fragment contributes to (1+ when
            ``- Plano`` suffix matched; 0 when the fragment is purely
            out-of-scope; can grow when ``- Plano`` + session suffix
            BOTH match — e.g. ``Injetáveis IM - Plano`` + ``1ª Sessão IM``
            is still 1 item because both point at item_new_003).
        session_attributions: ``(plan_item_id, suffix)`` pairs for session
            fragments (``SC``/``IM``/``EV``). The importer unions these
            with ``plan_item_ids`` when computing per-row coverage.
        out_of_scope_reason: One of ``None``, ``"consulta_sem_preambulo"``,
            ``"session_desconhecida"``, ``"prefixo_desconhecido"``, ``"avulsa"``,
            ``"pre_pos_medico"``, ``"outro"``. ``None`` means in-scope.
    """

    fragment: str
    plan_item_ids: list[str] = field(default_factory=list)
    session_attributions: list[tuple[str, str]] = field(default_factory=list)
    out_of_scope_reason: str | None = None


# ---------------------------------------------------------------------------
# Parsed Excel row (one per Agendamento row)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AppointmentDraft:
    """One Excel row after header normalization but before persistence.

    Attributes:
        appointment_code: The ``Código`` column value (used as the
            natural key for idempotency in :mod:`persist`).
        paciente_raw: Original ``Paciente`` cell value (preserved verbatim
            — the persistence layer resolves a real ``patient_id`` via
            :func:`src.csv_importer.parse.normalize_name`).
        telefone: ``Telefone`` cell value, may be ``None``.
        orcamento_raw: ``Orçamento`` cell value — comma-separated budget
            codes (``"3594995, 3607568"``), ``"-"``, or ``None``.
        start_dt: Parsed ``Data`` start (``datetime``).
        end_dt: Parsed ``Data`` end (``datetime | None`` — the Excel range
            ``13/11/2025 08:30 - 09:30`` carries both, but defensive).
        fragments: Fragments of the ``Agendamento`` column, split by
            comma and whitespace-stripped (preserves order).
    """

    appointment_code: str
    paciente_raw: str
    telefone: str | None
    orcamento_raw: str | None
    start_dt: object  # datetime; type as object to avoid runtime dep
    end_dt: object | None
    fragments: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Counter object produced by the persist step
# ---------------------------------------------------------------------------


@dataclass
class ExcelImportSummary:
    """Counters summarising one import run (printed by CLI + wizard).

    Attributes:
        appointments_read: Excel rows read from the workbook.
        appointments_skipped_no_code: Rows missing ``Código`` / ``Data``.
        appointments_inserted: Rows persisted to ``appointments``.
        appointments_idempotent_skipped: Rows whose ``appointment_code``
            already exists (idempotent no-op).
        items_inserted: Rows persisted to ``appointment_items`` (one per
            resolved plan item per visit).
        items_idempotent_skipped: ``(appointment_id, plan_item_id)`` pairs
            already present.
        in_scope_rows: Visits where at least one fragment resolved to a
            plan item.
        out_of_scope_rows: Visits where ALL fragments were classified as
            out-of-scope (Pre/Pos, NOVA/AVULSA, PROTOCOLO/PLANO sem
            preamble, etc.) — still persisted to ``appointments`` but with
            zero ``appointment_items``.
        out_of_scope_reasons: ``Counter`` of reason labels for
            out-of-scope fragments.
        dry_run: ``True`` if persistence was simulated.
        patient_id_resolved: ``patient_id`` (FK to ``patients``) resolved
            from the workbook's ``Paciente`` column. ``None`` if no patient
            matched and the persistence layer logged an error.
    """

    appointments_read: int = 0
    appointments_skipped_no_code: int = 0
    appointments_inserted: int = 0
    appointments_idempotent_skipped: int = 0
    items_inserted: int = 0
    items_idempotent_skipped: int = 0
    in_scope_rows: int = 0
    out_of_scope_rows: int = 0
    out_of_scope_reasons: dict[str, int] = field(default_factory=dict)
    dry_run: bool = False
    patient_id_resolved: str | None = None


__all__ = [
    "FragmentClassification",
    "AppointmentDraft",
    "ExcelImportSummary",
]