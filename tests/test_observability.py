"""Tests for ``src.observability.*`` (MVP Jornada Clinica, Fase 3).

Three layers:
- Pure functions (``compute_diff`` / ``has_changes`` /
  ``summarize_diff``) — no fixtures.
- JSONL store (``append_event`` / ``read_events`` /
  ``clear_events``) — uses ``tmp_path``.
- Snapshots (``capture_snapshot``) — uses ``csv_dir`` so the data
  layer points at an isolated CSV dir.

Schema invariants covered:
- Snapshot shape: ``{table: {"count", "pkeys", ...}}``.
- Diff shape: ``{table: {"before_count", "after_count",
  "added", "removed"}}``.
- ``has_changes`` correctly detects added/removed PKeys.
- JSONL round-trip preserves all dataclass fields.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

# Padroniza o backend para ``csv`` antes de qualquer import do
# data layer (mesmo padrao de tests/test_end_to_end.py:41 e
# tests/test_core_alerts.py:28). Garante que o data layer
# carregue o csv_backend, nao postgres (sem DSN em dev).
os.environ.setdefault("DCLINIQUE_BACKEND", "csv")

from src.data_layer import append_row, csv_dir, load_table
from src.observability import (
    ObservabilityEvent,
    append_event,
    capture_snapshot,
    clear_events,
    compute_diff,
    has_changes,
    read_events,
    summarize_diff,
)
from src.observability.store import DEFAULT_PATH
from src.observability.types import new_event_id, now_iso


# ---------------------------------------------------------------------------
# Pure: compute_diff + has_changes + summarize_diff
# ---------------------------------------------------------------------------


def test_compute_diff_empty_snapshots_returns_all_zero() -> None:
    diff = compute_diff({}, {})
    assert diff == {}


def test_compute_diff_no_changes_returns_zero_deltas() -> None:
    snap = {
        "patients": {"count": 3, "pkeys": ["p1", "p2", "p3"]},
        "treatment_plans": {"count": 1, "pkeys": ["pl1"]},
    }
    diff = compute_diff(snap, snap)
    assert diff["patients"]["before_count"] == 3
    assert diff["patients"]["after_count"] == 3
    assert diff["patients"]["added"] == []
    assert diff["patients"]["removed"] == []
    assert diff["treatment_plans"]["added"] == []


def test_compute_diff_added_pkey_detected() -> None:
    before = {"patients": {"count": 2, "pkeys": ["p1", "p2"]}}
    after = {"patients": {"count": 3, "pkeys": ["p1", "p2", "p3"]}}
    diff = compute_diff(before, after)
    assert diff["patients"]["added"] == ["p3"]
    assert diff["patients"]["removed"] == []
    assert diff["patients"]["before_count"] == 2
    assert diff["patients"]["after_count"] == 3


def test_compute_diff_removed_pkey_detected() -> None:
    before = {"patients": {"count": 3, "pkeys": ["p1", "p2", "p3"]}}
    after = {"patients": {"count": 2, "pkeys": ["p1", "p2"]}}
    diff = compute_diff(before, after)
    assert diff["patients"]["removed"] == ["p3"]
    assert diff["patients"]["added"] == []


def test_compute_diff_added_and_removed_simultaneously() -> None:
    before = {"plans": {"count": 1, "pkeys": ["pl_old"]}}
    after = {"plans": {"count": 1, "pkeys": ["pl_new"]}}
    diff = compute_diff(before, after)
    assert diff["plans"]["added"] == ["pl_new"]
    assert diff["plans"]["removed"] == ["pl_old"]


def test_compute_diff_handles_missing_table_marker() -> None:
    before = {"new_table": {"count": 0, "pkeys": [], "missing": True}}
    after = {"new_table": {"count": 0, "pkeys": [], "missing": False}}
    diff = compute_diff(before, after)
    assert diff["new_table"]["missing_before"] is True
    assert diff["new_table"]["missing_after"] is False


def test_has_changes_returns_false_when_identical() -> None:
    snap = {"x": {"count": 1, "pkeys": ["a"]}}
    assert not has_changes(compute_diff(snap, snap))


def test_has_changes_returns_true_when_added() -> None:
    diff = compute_diff(
        {"x": {"count": 1, "pkeys": ["a"]}},
        {"x": {"count": 2, "pkeys": ["a", "b"]}},
    )
    assert has_changes(diff)


def test_has_changes_returns_true_when_removed() -> None:
    diff = compute_diff(
        {"x": {"count": 2, "pkeys": ["a", "b"]}},
        {"x": {"count": 1, "pkeys": ["a"]}},
    )
    assert has_changes(diff)


def test_summarize_diff_only_changed_omits_unchanged_tables() -> None:
    diff = {
        "patients": {
            "before_count": 1, "after_count": 1,
            "added": [], "removed": [],
        },
        "plans": {
            "before_count": 0, "after_count": 1,
            "added": ["pl1"], "removed": [],
        },
    }
    summary = summarize_diff(diff, only_changed=True)
    assert "patients" not in summary
    assert "plans" in summary
    assert summary["plans"]["added"] == ["pl1"]


def test_summarize_diff_keeps_unchanged_when_flag_false() -> None:
    diff = {
        "patients": {
            "before_count": 1, "after_count": 1,
            "added": [], "removed": [],
        },
    }
    summary = summarize_diff(diff, only_changed=False)
    assert "patients" in summary
    assert summary["patients"]["before"] == 1
    assert summary["patients"]["after"] == 1


# ---------------------------------------------------------------------------
# Store: append_event + read_events + clear_events (jsonl round-trip)
# ---------------------------------------------------------------------------


@pytest.fixture
def jsonl_path(tmp_path: Path) -> Path:
    return tmp_path / "events.jsonl"


def _make_event(
    event_type: str = "pdf_import_completed",
    severity: str = "info",
    summary: str = "import OK",
    metadata: dict | None = None,
) -> ObservabilityEvent:
    return ObservabilityEvent(
        event_id=new_event_id(),
        event_type=event_type,  # type: ignore[arg-type]
        timestamp=now_iso(),
        severity=severity,  # type: ignore[arg-type]
        source="pdf_wizard",
        summary=summary,
        metadata=metadata or {"plan_id": "plan_x", "items": 3},
    )


def test_append_event_creates_file_and_writes_one_line(jsonl_path: Path) -> None:
    append_event(_make_event(), path=jsonl_path)
    assert jsonl_path.exists()
    lines = jsonl_path.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 1


def test_append_event_appends_multiple_lines(jsonl_path: Path) -> None:
    for _ in range(5):
        append_event(_make_event(), path=jsonl_path)
    lines = jsonl_path.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 5


def test_read_events_returns_empty_when_file_absent(jsonl_path: Path) -> None:
    assert read_events(path=jsonl_path) == []


def test_read_events_returns_in_insertion_order(jsonl_path: Path) -> None:
    e1 = _make_event(summary="first")
    e2 = _make_event(summary="second")
    e3 = _make_event(summary="third")
    append_event(e1, path=jsonl_path)
    append_event(e2, path=jsonl_path)
    append_event(e3, path=jsonl_path)
    events = read_events(path=jsonl_path)
    assert [e["summary"] for e in events] == ["first", "second", "third"]


def test_read_events_with_limit_returns_tail(jsonl_path: Path) -> None:
    for i in range(10):
        append_event(_make_event(summary=f"event-{i}"), path=jsonl_path)
    events = read_events(path=jsonl_path, limit=3)
    assert len(events) == 3
    assert [e["summary"] for e in events] == ["event-7", "event-8", "event-9"]


def test_clear_events_deletes_file(jsonl_path: Path) -> None:
    append_event(_make_event(), path=jsonl_path)
    assert jsonl_path.exists()
    clear_events(path=jsonl_path)
    assert not jsonl_path.exists()


def test_clear_events_is_noop_when_file_absent(jsonl_path: Path) -> None:
    clear_events(path=jsonl_path)  # nao levanta
    assert not jsonl_path.exists()


def test_append_event_round_trip_preserves_fields(jsonl_path: Path) -> None:
    """Snap field-by-field para garantir que asdict() nao perde nada."""
    metadata = {
        "plan_id": "plan_xyz",
        "patient_id": "pat_abc",
        "items": 3,
        "nested": {"k": "v", "n": 42},
        "list": [1, 2, 3],
    }
    event = ObservabilityEvent(
        event_id="obs_test123",
        event_type="pdf_import_completed",
        timestamp="2026-07-01T18:30:45.123Z",
        severity="info",
        source="pdf_wizard",
        summary="Import OK (3 items)",
        metadata=metadata,
        error=None,
    )
    append_event(event, path=jsonl_path)
    events = read_events(path=jsonl_path)
    assert len(events) == 1
    e = events[0]
    assert e["event_id"] == "obs_test123"
    assert e["event_type"] == "pdf_import_completed"
    assert e["timestamp"] == "2026-07-01T18:30:45.123Z"
    assert e["severity"] == "info"
    assert e["source"] == "pdf_wizard"
    assert e["summary"] == "Import OK (3 items)"
    assert e["metadata"] == metadata


def test_new_event_id_is_unique() -> None:
    ids = {new_event_id() for _ in range(100)}
    assert len(ids) == 100  # sem colisao (12-hex = 48 bits)
    assert all(i.startswith("obs_") for i in ids)


def test_now_iso_format_is_valid_iso8601() -> None:
    iso = now_iso()
    assert iso.endswith("Z")
    # Valida parsing ISO 8601
    from datetime import datetime
    datetime.fromisoformat(iso.replace("Z", "+00:00"))


# ---------------------------------------------------------------------------
# Snapshot: capture_snapshot (uses csv_dir fixture for isolation)
# ---------------------------------------------------------------------------


def test_capture_snapshot_shape_with_empty_data_layer(csv_dir) -> None:
    """Em data layer header-only, counts sao 0 e pkeys vazios."""
    snap = capture_snapshot()
    assert isinstance(snap, dict)
    # Todas as tabelas conhecidas (11+1) estao presentes, mesmo que vazias.
    assert "patients" in snap
    assert "treatment_plans" in snap
    assert "expected_appointments" in snap
    # Header-only: count=0, pkeys vazio.
    assert snap["patients"]["count"] == 0
    assert snap["patients"]["pkeys"] == []


def test_capture_snapshot_reflects_inserted_rows(csv_dir) -> None:
    """Apos 2 inserts, snapshot tem count=2 e 2 PKeys."""
    # ``patients.csv`` e' header-only, PK na coluna 0 ("patient_id").
    append_row("patients", {"patient_id": "pat_new_001", "name": "Test 1", "created_at": None})
    append_row("patients", {"patient_id": "pat_new_002", "name": "Test 2", "created_at": None})

    snap = capture_snapshot(tables=("patients",))
    assert snap["patients"]["count"] == 2
    assert sorted(snap["patients"]["pkeys"]) == ["pat_new_001", "pat_new_002"]


def test_capture_snapshot_subset_tables(csv_dir) -> None:
    """``tables=(...)`` restringe o snapshot a apenas essas tabelas."""
    snap = capture_snapshot(tables=("patients", "treatment_plans"))
    assert set(snap.keys()) == {"patients", "treatment_plans"}


def test_capture_snapshot_then_diff_detects_added_rows(csv_dir) -> None:
    """Diff entre snapshots pre/persist mostra rows adicionadas."""
    before = capture_snapshot(tables=("patients",))
    append_row("patients", {"patient_id": "pat_new_005", "name": "Maria", "created_at": None})
    after = capture_snapshot(tables=("patients",))

    diff = compute_diff(before, after)
    assert diff["patients"]["added"] == ["pat_new_005"]
    assert diff["patients"]["removed"] == []
    assert has_changes(diff)


# ---------------------------------------------------------------------------
# Default path constant
# ---------------------------------------------------------------------------


def test_default_path_is_under_data_observability() -> None:
    """Garante que o path default esta' sob data/observability/."""
    assert "observability" in str(DEFAULT_PATH)
    assert str(DEFAULT_PATH).endswith("events.jsonl")
