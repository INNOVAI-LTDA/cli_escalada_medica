"""Tests for ``src.pdf_importer.persist.instrumented_persist_rows`` (Fase 3).

Wraps :func:`persist_rows` with snapshot-before/after capture and
emission of structured events to the JSONL store. These tests
pin the contract:

- 2 events on success (``pdf_import_started`` + ``pdf_import_completed``)
- 2 events on failure (``pdf_import_started`` + ``pdf_import_failed``)
- ``diff`` in the ``completed`` event captures the rows added
- The wrapper returns the same result as the plain ``persist_rows``

Streamlit interaction (the wizard's ``st.cache_data.clear()`` and
``st.session_state[...] = True``) is monkeypatched to no-ops
following the pattern in ``test_pdf_persist_projection.py``.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

# Backend for tests (padrao dos outros tests)
os.environ.setdefault("DCLINIQUE_BACKEND", "csv")


def _stub_streamlit(monkeypatch) -> None:
    """Stub ``st.cache_data.clear`` and ``st.session_state`` to no-ops.

    Required because :func:`persist_rows` calls them unconditionally
    (Streamlit runtime is not present in pytest).
    """
    import streamlit as st
    monkeypatch.setattr(
        st,
        "cache_data",
        type("X", (), {"clear": staticmethod(lambda: None)})(),
        raising=False,
    )
    monkeypatch.setattr(st, "session_state", {}, raising=False)


def _make_candidate() -> dict:
    """Build a minimal valid candidate dict for the persist path."""
    return {
        "filename": "test.pdf",
        "patient": {
            "name": "Maria da Silva",
            "cpf": "12345678900",
            "medical_record": "MR-001",
        },
        "plan": {
            "issue_date": "2026-07-01",
            "start_date": "2026-07-01",
            "end_date": "2026-09-01",
            "status": "active",
            "main_goal": "Emagrecimento",
            "notes": "Test notes",
        },
        "items": [
            {
                "raw_name": "Aplicacao Morpheus",
                "category": "injectable",
                "sessions_expected": 3,
                "frequency_type": "semanal",
                "periodicity_days": 7,
            },
        ],
        "warnings": [],
        "status": "OK",
        "dup_patient_id": None,
        "dup_plan_id": None,
    }


# ---------------------------------------------------------------------------
# Pure-function tests (no data layer side-effects needed beyond csv_dir)
# ---------------------------------------------------------------------------


def test_instrumented_persist_emits_started_and_completed(
    csv_dir, monkeypatch, tmp_path: Path
) -> None:
    """Happy path: 1 import emits ``pdf_import_started`` + ``pdf_import_completed``."""
    from src.observability import store as obs_store
    monkeypatch.setattr(obs_store, "DEFAULT_PATH", tmp_path / "events.jsonl")

    _stub_streamlit(monkeypatch)

    from src.pdf_importer.persist import instrumented_persist_rows
    from src.pdf_importer.validate import validate_rows

    candidate = _make_candidate()
    validate_rows(candidate)
    assert candidate["status"] != "Erro"

    result = instrumented_persist_rows(candidate, logger=None)
    assert "patient_id" in result
    assert "plan_id" in result

    events = obs_store.read_events(path=tmp_path / "events.jsonl")
    types = [e["event_type"] for e in events]
    assert "pdf_import_started" in types
    assert "pdf_import_completed" in types


def test_instrumented_persist_completed_event_contains_diff(
    csv_dir, monkeypatch, tmp_path: Path
) -> None:
    """O evento ``pdf_import_completed`` carrega ``diff`` com rows adicionadas."""
    from src.observability import store as obs_store
    monkeypatch.setattr(obs_store, "DEFAULT_PATH", tmp_path / "events.jsonl")

    _stub_streamlit(monkeypatch)

    from src.pdf_importer.persist import instrumented_persist_rows
    from src.pdf_importer.validate import validate_rows

    candidate = _make_candidate()
    validate_rows(candidate)
    instrumented_persist_rows(candidate, logger=None)

    events = obs_store.read_events(path=tmp_path / "events.jsonl")
    completed = next(e for e in events if e["event_type"] == "pdf_import_completed")
    assert completed["diff"] is not None
    assert "patients" in completed["diff"]
    assert len(completed["diff"]["patients"]["added"]) == 1
    # Plan + items + execution + goal + expected_appointments also touched
    assert "treatment_plans" in completed["diff"]
    assert "treatment_plan_items" in completed["diff"]


def test_instrumented_persist_completed_metadata_has_ids(
    csv_dir, monkeypatch, tmp_path: Path
) -> None:
    """Metadata do evento completed inclui patient_id + plan_id + counts."""
    from src.observability import store as obs_store
    monkeypatch.setattr(obs_store, "DEFAULT_PATH", tmp_path / "events.jsonl")

    _stub_streamlit(monkeypatch)

    from src.pdf_importer.persist import instrumented_persist_rows
    from src.pdf_importer.validate import validate_rows

    candidate = _make_candidate()
    validate_rows(candidate)
    result = instrumented_persist_rows(candidate, logger=None)

    events = obs_store.read_events(path=tmp_path / "events.jsonl")
    completed = next(e for e in events if e["event_type"] == "pdf_import_completed")
    assert completed["metadata"]["patient_id"] == result["patient_id"]
    assert completed["metadata"]["plan_id"] == result["plan_id"]
    assert completed["metadata"]["items_count"] == 1
    assert completed["metadata"]["rows_added_total"] >= 1


def test_instrumented_persist_emits_failed_on_error(
    csv_dir, monkeypatch, tmp_path: Path
) -> None:
    """Em caso de erro do persist_rows, emite ``pdf_import_failed`` e re-levanta."""
    from src.observability import store as obs_store
    monkeypatch.setattr(obs_store, "DEFAULT_PATH", tmp_path / "events.jsonl")

    _stub_streamlit(monkeypatch)

    from src.pdf_importer.persist import instrumented_persist_rows
    from src.pdf_importer.validate import validate_rows

    candidate = _make_candidate()
    candidate["items"] = []  # forca status="Erro" via validate_rows
    validate_rows(candidate)
    assert candidate["status"] == "Erro"

    with pytest.raises(ValueError):
        instrumented_persist_rows(candidate, logger=None)

    events = obs_store.read_events(path=tmp_path / "events.jsonl")
    types = [e["event_type"] for e in events]
    assert "pdf_import_started" in types
    assert "pdf_import_failed" in types
    assert "pdf_import_completed" not in types


def test_instrumented_persist_failed_event_includes_error(
    csv_dir, monkeypatch, tmp_path: Path
) -> None:
    """O evento ``pdf_import_failed`` carrega a mensagem de erro."""
    from src.observability import store as obs_store
    monkeypatch.setattr(obs_store, "DEFAULT_PATH", tmp_path / "events.jsonl")

    _stub_streamlit(monkeypatch)

    from src.pdf_importer.persist import instrumented_persist_rows
    from src.pdf_importer.validate import validate_rows

    candidate = _make_candidate()
    candidate["items"] = []  # forca status="Erro" via validate_rows
    validate_rows(candidate)
    assert candidate["status"] == "Erro"

    with pytest.raises(ValueError):
        instrumented_persist_rows(candidate, logger=None)

    events = obs_store.read_events(path=tmp_path / "events.jsonl")
    failed = next(e for e in events if e["event_type"] == "pdf_import_failed")
    assert failed["severity"] == "error"
    assert failed["error"]  # nao-vazio
    assert "Candidato" in failed["error"] or "erros" in failed["error"].lower()


def test_instrumented_persist_result_matches_plain_persist_rows(
    csv_dir, monkeypatch
) -> None:
    """O wrapper retorna o mesmo dict que persist_rows."""
    _stub_streamlit(monkeypatch)

    from src.pdf_importer.persist import (
        instrumented_persist_rows,
        persist_rows,
    )
    from src.pdf_importer.validate import validate_rows

    candidate = _make_candidate()
    validate_rows(candidate)
    result_instrumented = instrumented_persist_rows(candidate, logger=None)

    candidate2 = _make_candidate()
    validate_rows(candidate2)
    result_plain = persist_rows(candidate2, logger=None)

    # patient_id/plan_id podem diferir (auto-increment), mas a
    # shape do retorno deve ser identica.
    assert set(result_instrumented.keys()) == set(result_plain.keys())
    assert len(result_instrumented["item_ids"]) == len(result_plain["item_ids"])