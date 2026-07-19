"""Tests for ``src/excel_importer/persist`` (Fase 3).

Boundary-layer tests against a tmp copy of the seed CSVs (via the
shared ``csv_dir`` fixture). Exercises idempotency, the
``(appointment_id, plan_item_id)`` per-item dedup, the out-of-scope
path, ``PatientNotFoundError`` flow, and ``dry_run``.
"""
from __future__ import annotations

import logging
from datetime import datetime

import pandas as pd
import pytest

from src.excel_importer.classify import classify_fragments
from src.excel_importer.persist import persist_drafts
from src.excel_importer.types import AppointmentDraft
from src.excel_importer.text_utils import ExcelImportError
from src.data_layer import load_table


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _draft(
    code: str,
    paciente: str,
    fragments: list[str],
    start: datetime,
    end: datetime | None = None,
    orcamento: str | None = None,
) -> AppointmentDraft:
    return AppointmentDraft(
        appointment_code=code,
        paciente_raw=paciente,
        telefone=None,
        orcamento_raw=orcamento,
        start_dt=start,
        end_dt=end,
        fragments=fragments,
    )


# ---------------------------------------------------------------------------
# 1. Happy path: 1 appointment + 3 items in-scope
# ---------------------------------------------------------------------------


def test_persist_three_items_in_scope_inserts_one_appointment_and_three_items(
    csv_dir, base_data, caplog: pytest.LogCaptureFixture
) -> None:
    """A row with 4 in-scope fragments (Tirzep + IM + EV + SC) → 1 appointment,
    3 ``appointment_items`` rows (Tirzep, IM, EV; SC coalesces with Tirzep
    via SESSION_SUFFIX_TO_ITEM pointing at item_new_001).

    Note: SC also points at item_new_001, so the dedup yields 3 unique items.
    """
    # Register the patient the row points at (seed fixture has pat_001+).
    from src.data_layer import append_row

    append_row(
        "patients",
        {
            "patient_id": "pat_test_001",
            "name": "Laercio Alves",
            "normalized_name": "laercio alves",
            "medical_record": None,
            "phone": "(62) 98142-9030",
            "age": None,
            "cpf": None,
            "rg": None,
            "address": None,
            "created_at": pd.Timestamp("2026-07-18"),
        },
    )

    draft = _draft(
        code="7978250",
        paciente="Laercio Alves",
        fragments=[
            "Medicamentos (Tirzerp + Ativos Emagrecimento) - Plano",
            "Injetáveis IM - Plano",
            "Injetáveis EV - Plano",
            "1ª Sessão SC",
        ],
        start=datetime(2026, 11, 13, 12, 0),
        end=datetime(2026, 11, 13, 13, 0),
        orcamento="3594995, 3607568",
    )
    pairs = [(draft, classify_fragments(draft.fragments))]

    with caplog.at_level(logging.INFO, logger="src.excel_importer.persist"):
        summary = persist_drafts(pairs)

    assert summary.appointments_inserted == 1
    assert summary.items_inserted == 3  # 001 + 003 + 004 (SC coalesces)
    assert summary.appointments_idempotent_skipped == 0
    assert summary.in_scope_rows == 1
    assert summary.out_of_scope_rows == 0

    # Verify on-disk state.
    appt_df = load_table("appointments")
    item_df = load_table("appointment_items")

    # Pandas infers ``appointment_code`` as int64 when ALL values are numeric
    # (e.g. "7978250") and as object/string when the seed has alphanumeric
    # codes (e.g. "AG0011"). Force astype(str) so the comparison works in
    # both cases -- the field is declared TEXT in EXPECTED_SCHEMAS but the
    # csv_backend relies on pandas inference (see Fase 6 review).
    matching_appts = appt_df[appt_df["appointment_code"].astype(str) == "7978250"]
    assert len(matching_appts) == 1
    assert str(matching_appts.iloc[0]["patient_id"]) == "pat_test_001"
    assert str(matching_appts.iloc[0]["budget_codes"]) == "3594995"

    matching_items = item_df[item_df["appointment_id"] == matching_appts.iloc[0]["appointment_id"]]
    assert len(matching_items) == 3
    plan_ids = set(matching_items["plan_item_id"].astype(str))
    assert plan_ids == {"item_new_001", "item_new_003", "item_new_004"}


# ---------------------------------------------------------------------------
# 2. Idempotency: re-running the same draft appends nothing
# ---------------------------------------------------------------------------


def test_persist_is_idempotent_on_repeat(csv_dir, base_data) -> None:
    """Same appointment_code → zero inserts on second run."""
    from src.data_layer import append_row

    append_row(
        "patients",
        {
            "patient_id": "pat_test_002",
            "name": "Laercio Alves",
            "normalized_name": "laercio alves",
            "medical_record": None,
            "phone": None,
            "age": None,
            "cpf": None,
            "rg": None,
            "address": None,
            "created_at": pd.Timestamp("2026-07-18"),
        },
    )

    draft = _draft(
        code="7978223",
        paciente="Laercio Alves",
        fragments=["1ª Sessão SC"],
        start=datetime(2026, 11, 13, 9, 30),
    )
    pairs = [(draft, classify_fragments(draft.fragments))]

    first = persist_drafts(pairs)
    assert first.appointments_inserted == 1
    assert first.items_inserted == 1

    second = persist_drafts(pairs)
    assert second.appointments_inserted == 0
    assert second.appointments_idempotent_skipped == 1
    assert second.items_inserted == 0


# ---------------------------------------------------------------------------
# 3. Out-of-scope only: 1 appointment, zero items
# ---------------------------------------------------------------------------


def test_persist_out_of_scope_only_inserts_appointment_without_items(
    csv_dir, base_data,
) -> None:
    """A row with only out-of-scope fragments (NOVA/AVULSA) still inserts
    the appointment (the visit happened) but creates no appointment_items.
    """
    from src.data_layer import append_row

    append_row(
        "patients",
        {
            "patient_id": "pat_test_003",
            "name": "Laercio Alves",
            "normalized_name": "laercio alves",
            "medical_record": None,
            "phone": None,
            "age": None,
            "cpf": None,
            "rg": None,
            "address": None,
            "created_at": pd.Timestamp("2026-07-18"),
        },
    )

    draft = _draft(
        code="7979000",
        paciente="Laercio Alves",
        fragments=["Consulta Nutróloga NOVA/AVULSA"],
        start=datetime(2026, 11, 13, 9, 30),
    )
    pairs = [(draft, classify_fragments(draft.fragments))]

    summary = persist_drafts(pairs)

    assert summary.appointments_inserted == 1
    assert summary.items_inserted == 0
    assert summary.out_of_scope_rows == 1
    assert summary.in_scope_rows == 0
    assert summary.out_of_scope_reasons.get("avulsa") == 1

    # No items persisted for THIS appointment (seed has unrelated appt_* rows).
    appt_df = load_table("appointments")
    item_df = load_table("appointment_items")
    inserted_appt = appt_df[appt_df["appointment_code"].astype(str) == "7979000"]
    assert len(inserted_appt) == 1
    inserted_appt_id = inserted_appt.iloc[0]["appointment_id"]
    matching_items = item_df[item_df["appointment_id"] == inserted_appt_id]
    assert len(matching_items) == 0


# ---------------------------------------------------------------------------
# 4. Patient not found → log + skip
# ---------------------------------------------------------------------------


def test_persist_patient_not_found_logs_pt_br_and_skips(
    csv_dir, base_data, caplog: pytest.LogCaptureFixture
) -> None:
    """When the workbook's ``Paciente`` column doesn't match any patient,
    the import logs in PT-BR and skips the row (no raises).
    """
    draft = _draft(
        code="1234567",
        paciente="Paciente Inexistente XYZ",
        fragments=["1ª Sessão SC"],
        start=datetime(2026, 11, 13, 9, 30),
    )
    pairs = [(draft, classify_fragments(draft.fragments))]

    with caplog.at_level(logging.ERROR, logger="src.excel_importer.persist"):
        summary = persist_drafts(pairs)

    assert summary.appointments_skipped_no_code == 1
    assert summary.appointments_inserted == 0
    assert summary.items_inserted == 0
    # Verify PT-BR log was emitted.
    msgs = [r.message for r in caplog.records if r.levelno >= logging.ERROR]
    assert any("nao encontrado" in m.lower() or "encontrado" in m.lower() for m in msgs), msgs


# ---------------------------------------------------------------------------
# 5. dry_run: counters update, no CSVs touched
# ---------------------------------------------------------------------------


def test_persist_dry_run_does_not_mutate_csv(csv_dir, base_data) -> None:
    """``dry_run=True`` reports what would happen but writes nothing."""
    from src.data_layer import append_row

    append_row(
        "patients",
        {
            "patient_id": "pat_test_004",
            "name": "Laercio Alves",
            "normalized_name": "laercio alves",
            "medical_record": None,
            "phone": None,
            "age": None,
            "cpf": None,
            "rg": None,
            "address": None,
            "created_at": pd.Timestamp("2026-07-18"),
        },
    )

    drafts = [
        _draft(
            code="7978001",
            paciente="Laercio Alves",
            fragments=["1ª Sessão SC"],
            start=datetime(2026, 11, 13, 9, 30),
        ),
        _draft(
            code="7978002",
            paciente="Laercio Alves",
            fragments=["Injetáveis IM - Plano"],
            start=datetime(2026, 11, 14, 9, 30),
        ),
    ]
    pairs = [(d, classify_fragments(d.fragments)) for d in drafts]

    pre_appts = len(load_table("appointments"))
    pre_items = len(load_table("appointment_items"))

    summary = persist_drafts(pairs, dry_run=True)

    assert summary.dry_run is True
    assert summary.appointments_inserted == 2
    assert summary.items_inserted == 2

    # Nothing actually written.
    post_appts = len(load_table("appointments"))
    post_items = len(load_table("appointment_items"))
    assert post_appts == pre_appts
    assert post_items == pre_items


# ---------------------------------------------------------------------------
# 6. Per-item idempotency: re-importing adds zero items even if a new
# fragment is added to the same appointment_code (the appointment is
# idempotent-skipped, so its items never reach the writer).
# ---------------------------------------------------------------------------


def test_persist_per_item_idempotency_skips_existing(
    csv_dir, base_data,
) -> None:
    """A second run with the same appointment_code is fully idempotent:
    no new appointment, no new items. (The per-item dedup catches
    cases where the appointment row was already inserted by a different
    path -- e.g. a future wizard that re-runs after a fix.)"""
    from src.data_layer import append_row

    append_row(
        "patients",
        {
            "patient_id": "pat_test_005",
            "name": "Laercio Alves",
            "normalized_name": "laercio alves",
            "medical_record": None,
            "phone": None,
            "age": None,
            "cpf": None,
            "rg": None,
            "address": None,
            "created_at": pd.Timestamp("2026-07-18"),
        },
    )

    draft = _draft(
        code="7978111",
        paciente="Laercio Alves",
        fragments=["1ª Sessão SC", "Injetáveis IM - Plano"],
        start=datetime(2026, 11, 13, 12, 0),
    )
    pairs = [(draft, classify_fragments(draft.fragments))]

    first = persist_drafts(pairs)
    assert first.appointments_inserted == 1
    assert first.items_inserted == 2  # SC + IM

    second = persist_drafts(pairs)
    assert second.appointments_idempotent_skipped == 1
    assert second.items_inserted == 0
    assert second.items_idempotent_skipped == 0  # never reached the item writer


# ---------------------------------------------------------------------------
# 7. Empty drafts list returns empty summary without errors
# ---------------------------------------------------------------------------


def test_persist_empty_drafts_returns_zero_summary() -> None:
    summary = persist_drafts([])
    assert summary.appointments_read == 0
    assert summary.appointments_inserted == 0
    assert summary.items_inserted == 0
    assert summary.dry_run is False


# ---------------------------------------------------------------------------
# 8. Same appointment_code twice: both rows persisted separately
# ---------------------------------------------------------------------------


def test_persist_same_appointment_code_twice_persists_both_rows(
    csv_dir, base_data,
) -> None:
    """When a workbook has the same ``Codigo`` twice (e.g. one in-scope
    line + one pre/pos line for the same visit), both rows are
    persisted as separate appointments with distinct ``appointment_id``.

    This test guards the regression I introduced when the
    ``classifications`` dict was keyed by ``appointment_code``: the
    second row's classifications clobbered the first, causing items
    to be lost on the in-scope row.
    """
    from src.data_layer import append_row

    append_row(
        "patients",
        {
            "patient_id": "pat_test_006",
            "name": "Laercio Alves",
            "normalized_name": "laercio alves",
            "medical_record": None,
            "phone": None,
            "age": None,
            "cpf": None,
            "rg": None,
            "address": None,
            "created_at": pd.Timestamp("2026-07-18"),
        },
    )

    in_scope = _draft(
        code="7978001",
        paciente="Laercio Alves",
        fragments=["Medicamentos (Tirzerp + Ativos Emagrecimento) - Plano"],
        start=datetime(2026, 11, 13, 12, 0),
    )
    pre_pos = _draft(
        code="7978001",  # same code on purpose
        paciente="Laercio Alves",
        fragments=["Consulta Nutricionista Pre/Pos Médico"],
        start=datetime(2026, 11, 13, 13, 0),
    )
    pairs = [
        (in_scope, classify_fragments(in_scope.fragments)),
        (pre_pos, classify_fragments(pre_pos.fragments)),
    ]

    summary = persist_drafts(pairs)

    # Both appointments inserted (different appointment_ids since
    # next_id is per-row).
    assert summary.appointments_inserted == 2
    # The in-scope row produced 1 item; the pre/pos produced 0.
    assert summary.items_inserted == 1
    assert summary.in_scope_rows == 1
    assert summary.out_of_scope_rows == 1