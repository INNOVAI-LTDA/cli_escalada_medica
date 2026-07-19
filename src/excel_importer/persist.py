"""Persist MVP Jornada Clinica Excel drafts to the data layer (Fase 3).

Boundary layer between :mod:`parse` / :mod:`classify` (pure) and
:mod:`src.data_layer` (mutating). The wizard and the CLI both go through
:func:`persist_drafts`.

**Idempotency contract**

  - ``appointments``: keyed by ``appointment_code`` (the ``Codigo`` column).
    If a row already exists, the import skips it (``appointments_idempotent_skipped += 1``)
    and **does not** create duplicate ``appointment_items`` for that
    appointment (the assumption is: the items are an attribute of the
    appointment, and re-importing the same source workbook should be a
    no-op).
  - ``appointment_items``: keyed by ``(appointment_id, plan_item_id)``.
    If a row already exists, skip. Allows partial re-imports (e.g.
    re-running after fixing the catalog) without duplicating items.

**Per-draft flow**

  1. Resolve patient via :func:`resolve_patient` (``src.csv_importer.dedup``).
     If ``PatientNotFoundError``, log PT-BR and skip the row
     (``appointments_skipped_no_code`` counter is reused for
     "rows not persisted" -- the spirit is the same).
  2. Insert ``appointments`` row if not idempotent-skip.
  3. For each in-scope fragment: insert ``appointment_items`` row with
     ``plan_item_id`` populated.
  4. Out-of-scope-only rows still insert the ``appointments`` row but
     leave ``appointment_items`` empty (the visit happened; the Cliente
     wants to see it on the calendar).

**N7 (exception handling)**

  - Every ``append_row`` call is wrapped in ``try/except``: on failure,
    log PT-BR via ``logging`` and continue to the next draft (no
    raise -- one bad row should not abort the whole import).
  - Patient resolution errors are caught at the per-draft level
    (``PatientNotFoundError`` is a ``KeyError`` subclass -- the
    dedup boundary already converts to PT-BR).
  - No ``print()`` / ``traceback.print_exc()`` in this module.

**dry_run**

  - When ``dry_run=True``, no CSV writes happen. The summary still
    reports counters as if the import had run, so the CLI / wizard
    can preview.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Iterable

import pandas as pd

from src.csv_importer.dedup import (
    PatientNotFoundError,
    resolve_patient,
)
from src.csv_importer.parse import normalize_name
from src.data_layer import append_row, load_table, next_id

from .types import AppointmentDraft, ExcelImportSummary, FragmentClassification

logger = logging.getLogger(__name__)

__all__ = [
    "persist_drafts",
    "PatientNotFoundError",  # re-export for callers
]


# ---------------------------------------------------------------------------
# Idempotency helpers
# ---------------------------------------------------------------------------


def _existing_visit_keys() -> set[tuple[str, str]]:
    """Return the set of ``(appointment_code, appointment_start_iso)`` keys
    already in the ``appointments`` table.

    The natural key for a scheduled visit is ``(Codigo, Data)`` -- not
    just ``Codigo``. The Cliente's real workbook reuses the same
    ``Codigo`` for distinct visits on the same day (e.g. a 12:00
    in-scope visit + an 08:30 pre/pos visit both with Codigo=7978250).
    Treating ``Codigo`` alone as the dedup key would silently drop the
    second row's items, which is the bug the test below guards.

    Returns ISO-formatted ``appointment_start`` strings so they're
    comparable across pandas Timestamp and Python datetime.
    """
    df = load_table("appointments")
    if df.empty or "appointment_code" not in df.columns:
        return set()
    if "appointment_start" not in df.columns:
        # Defensive: fallback to code-only dedup if start is missing
        return {(str(c), "") for c in df["appointment_code"].dropna().astype(str).tolist()}
    keys: set[tuple[str, str]] = set()
    for code, start in zip(
        df["appointment_code"].dropna().astype(str),
        df["appointment_start"].dropna(),
        strict=True,
    ):
        try:
            start_iso = pd.Timestamp(start).isoformat()
        except Exception:
            start_iso = str(start)
        keys.add((code, start_iso))
    return keys


def _existing_item_keys() -> set[tuple[str, str]]:
    """Return the set of ``(appointment_id, plan_item_id)`` keys already
    present in ``appointment_items``.

    Used for per-item idempotency so partial re-imports (e.g. catalog
    fix → re-run) don't duplicate items.
    """
    df = load_table("appointment_items")
    if df.empty or "appointment_id" not in df.columns or "plan_item_id" not in df.columns:
        return set()
    sub = df[["appointment_id", "plan_item_id"]].dropna()
    return {
        (str(a), str(p))
        for a, p in zip(sub["appointment_id"], sub["plan_item_id"], strict=True)
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def persist_drafts(
    drafts_with_classifications: Iterable[
        tuple[AppointmentDraft, list[FragmentClassification]]
    ],
    *,
    dry_run: bool = False,
    patient_id_override: str | None = None,
) -> ExcelImportSummary:
    """Persist Excel ``AppointmentDraft`` rows to the data layer.

    Args:
        drafts_with_classifications: Iterable of ``(draft, classifications)``
            pairs -- one per row in the workbook. The pair shape (instead
            of a dict keyed by ``appointment_code``) avoids collisions when
            the same ``Codigo`` appears multiple times in a workbook (a
            common case when the workbook has separate "in-scope" and
            "pre/pos" rows for the same visit code).
        dry_run: If ``True``, do not mutate any CSV; counters reflect
            what *would* have been inserted.
        patient_id_override: Force a specific ``patient_id`` instead of
            resolving via the workbook's ``Paciente`` column. Used by the
            wizard when the user manually maps a sheet to a patient.

    Returns:
        :class:`ExcelImportSummary` with full counters for the run.

    Raises:
        Does not raise on per-draft failures. All exceptions are caught,
        logged in PT-BR, and reflected in the summary counters.
    """
    summary = ExcelImportSummary(dry_run=dry_run)
    pairs = list(drafts_with_classifications)
    summary.appointments_read = len(pairs)
    drafts_list = [d for d, _ in pairs]

    if not pairs:
        return summary

    # Idempotency snapshots (computed once for the whole batch).
    existing_codes = set() if dry_run else _existing_visit_keys()
    existing_item_keys = set() if dry_run else _existing_item_keys()

    # Pre-resolve patient when all drafts share the same Paciente column
    # (the common case in the Cliente's workbook). If the workbook has
    # mixed patient rows (rare), each draft resolves on its own.
    unique_names = {normalize_name(d.paciente_raw) for d in drafts_list if d.paciente_raw}
    if len(unique_names) == 1 and patient_id_override is None:
        try:
            patient_id = _resolve_patient_id(
                paciente_raw=next(iter(d.paciente_raw for d in drafts_list if d.paciente_raw)),
                orcamento=None,
            )
            summary.patient_id_resolved = patient_id
        except PatientNotFoundError as exc:
            logger.error(
                "Paciente da planilha nao encontrado: nome=%r normalizado=%r. "
                "Nenhuma visita sera persistida.",
                exc.name,
                exc.normalized,
            )
            summary.appointments_skipped_no_code = len(drafts_list)
            return summary

    for draft, classifications in pairs:
        try:
            _persist_one(
                draft=draft,
                classifications=classifications,
                summary=summary,
                existing_codes=existing_codes,
                existing_item_keys=existing_item_keys,
                patient_id_override=patient_id_override,
                shared_patient_id=summary.patient_id_resolved,
                dry_run=dry_run,
            )
        except PatientNotFoundError as exc:
            # Per-draft patient not found (rare; mixed-patient workbook).
            logger.error(
                "Linha Codigo=%s ignorada: paciente nao encontrado (nome=%r normalizado=%r).",
                draft.appointment_code,
                exc.name,
                exc.normalized,
            )
            summary.appointments_skipped_no_code += 1
        except Exception as exc:  # pragma: no cover (defensive)
            logger.error(
                "Linha Codigo=%s ignorada: erro inesperado ao persistir (%s: %s).",
                draft.appointment_code,
                type(exc).__name__,
                exc,
            )
            summary.appointments_skipped_no_code += 1
    return summary


# ---------------------------------------------------------------------------
# Per-draft persistence
# ---------------------------------------------------------------------------


def _persist_one(
    *,
    draft: AppointmentDraft,
    classifications: list[FragmentClassification],
    summary: ExcelImportSummary,
    existing_codes: set[str],
    existing_item_keys: set[tuple[str, str]],
    patient_id_override: str | None,
    shared_patient_id: str | None,
    dry_run: bool,
) -> None:
    """Persist one ``AppointmentDraft`` (one Excel row).

    Updates ``summary`` in-place. Raises ``PatientNotFoundError`` if
    the patient cannot be resolved (caller logs + counts).
    """
    # --- 1. Patient resolution ---
    if patient_id_override is not None:
        patient_id = patient_id_override
    elif shared_patient_id is not None:
        patient_id = shared_patient_id
    else:
        patient_id = _resolve_patient_id(
            paciente_raw=draft.paciente_raw,
            orcamento=draft.orcamento_raw,
        )

    # --- 2. Idempotency: (appointment_code, appointment_start) already present? ---
    visit_key = _visit_key(draft)
    if visit_key in existing_codes:
        summary.appointments_idempotent_skipped += 1
        return

    # --- 3. Compute coverage from classifications ---
    in_scope_ids = _dedup_preserve_order(
        pid for c in classifications for pid in c.plan_item_ids
    )
    has_in_scope = bool(in_scope_ids)
    if has_in_scope:
        summary.in_scope_rows += 1
    else:
        summary.out_of_scope_rows += 1
        for c in classifications:
            if c.out_of_scope_reason:
                summary.out_of_scope_reasons[c.out_of_scope_reason] = (
                    summary.out_of_scope_reasons.get(c.out_of_scope_reason, 0) + 1
                )

    if dry_run:
        # Counter-only path: count what would have been inserted.
        if has_in_scope:
            summary.appointments_inserted += 1
            summary.items_inserted += len(in_scope_ids)
        else:
            summary.appointments_inserted += 1
        return

    # --- 4. Insert appointment row ---
    appointment_id = next_id("appointments")
    budget_codes = _first_budget_code(draft.orcamento_raw)
    appt_row = {
        "appointment_id": appointment_id,
        "appointment_code": draft.appointment_code,
        "patient_id": patient_id,
        "budget_codes": budget_codes,
        "appointment_start": _to_ts(draft.start_dt),
        "appointment_end": _to_ts(draft.end_dt) if draft.end_dt else None,
        "appointment_raw": ", ".join(draft.fragments),
        "professional": None,
        "scheduled_by": None,
        "status": "Agendado",  # default for Excel imports; wizard can patch
    }
    try:
        append_row("appointments", appt_row)
    except Exception as exc:
        logger.error(
            "Falha ao inserir appointment Codigo=%s: %s: %s",
            draft.appointment_code,
            type(exc).__name__,
            exc,
        )
        summary.appointments_skipped_no_code += 1
        return
    summary.appointments_inserted += 1
    existing_codes.add(visit_key)

    # --- 5. Insert items (1 row per in-scope plan_item_id) ---
    for plan_item_id in in_scope_ids:
        key = (appointment_id, plan_item_id)
        if key in existing_item_keys:
            summary.items_idempotent_skipped += 1
            continue
        item_id = next_id("appointment_items")
        item_row = {
            "appointment_item_id": item_id,
            "appointment_id": appointment_id,
            "patient_id": patient_id,
            "budget_code": budget_codes,
            "raw_item": _raw_item_for_plan_id(draft, classifications, plan_item_id),
            "plan_item_id": plan_item_id,
            "category": None,
            "status": "Agendado",
            "appointment_start": _to_ts(draft.start_dt),
            "professional": None,
        }
        try:
            append_row("appointment_items", item_row)
        except Exception as exc:
            logger.error(
                "Falha ao inserir appointment_item appointment_id=%s plan_item_id=%s: %s: %s",
                appointment_id,
                plan_item_id,
                type(exc).__name__,
                exc,
            )
            continue
        summary.items_inserted += 1
        existing_item_keys.add(key)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _resolve_patient_id(*, paciente_raw: str, orcamento: str | None) -> str:
    """Resolve paciente → patient_id; raises ``PatientNotFoundError``.

    Boundary-style: wraps :func:`resolve_patient` so callers can
    catch one exception type.
    """
    if not paciente_raw or not paciente_raw.strip():
        raise PatientNotFoundError(
            name="",
            orcamento=orcamento or "",
            normalized="",
        )
    data = {"patients": load_table("patients")}
    return resolve_patient(data, paciente_raw, orcamento or "")


def _visit_key(draft: AppointmentDraft) -> tuple[str, str]:
    """Return the natural key for a draft: ``(Codigo, Data ISO)``.

    See :func:`_existing_visit_keys` for why this key includes the
    start timestamp and not just the code.
    """
    try:
        start_iso = pd.Timestamp(draft.start_dt).isoformat()
    except Exception:
        start_iso = str(draft.start_dt)
    return (draft.appointment_code, start_iso)


def _dedup_preserve_order(items: Iterable[str]) -> list[str]:
    """De-dup ``items`` while preserving first-seen order."""
    seen: set[str] = set()
    out: list[str] = []
    for x in items:
        if x in seen:
            continue
        seen.add(x)
        out.append(x)
    return out


def _first_budget_code(orcamento_raw: str | None) -> str | None:
    """Take the first comma-separated budget code (or None)."""
    if not orcamento_raw:
        return None
    code = orcamento_raw.split(",", 1)[0].strip()
    return code if code and code != "-" else None


def _raw_item_for_plan_id(
    draft: AppointmentDraft,
    classifications: list[FragmentClassification],
    plan_item_id: str,
) -> str:
    """Pick a representative ``raw_item`` for an inserted item row.

    If exactly one fragment mapped to this plan_item_id, return that
    fragment verbatim. If multiple fragments mapped to the same
    plan_item_id (rare but possible), join them with ``" | "`` so the
    ficha's display doesn't lose information.
    """
    matched = [
        c.fragment
        for c in classifications
        if plan_item_id in c.plan_item_ids
    ]
    if len(matched) == 1:
        return matched[0]
    if matched:
        return " | ".join(matched)
    # Defensive fallback: shouldn't happen because plan_item_id came
    # from the classifications themselves, but keep the schema happy.
    return ", ".join(draft.fragments)


def _to_ts(value: object) -> object:
    """Best-effort conversion to ``pd.Timestamp`` for the data layer."""
    if value is None:
        return None
    if isinstance(value, datetime):
        import pandas as pd
        return pd.Timestamp(value)
    return value