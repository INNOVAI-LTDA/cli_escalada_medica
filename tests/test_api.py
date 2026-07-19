"""Tests for ``src.api.app`` (MVP Jornada Clinica, Fase 3).

Uses FastAPI ``TestClient`` (built-in, wraps ``requests``) plus
the ``csv_dir`` fixture so the data layer points at an isolated
tmp CSV directory. Each test gets a fresh seed copy + tmp
observability JSONL path.

Endpoints covered:
- GET /
- GET /health
- GET /tables
- GET /tables/{name}
- GET /tables/{name}/{pkey}
- GET /stats
- GET /patients/{patient_id}/snapshot
- GET /events/recent
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Padroniza o backend para ``csv`` antes de qualquer import do
# data layer (mesmo padrao de tests/test_observability.py e
# tests/test_end_to_end.py).
os.environ.setdefault("DCLINIQUE_BACKEND", "csv")

# Reset do cache do data layer ANTES de importar o app (o modulo
# cacheia o backend resolvido em _select_backend()).
from src.data_layer import reset_backend_cache  # noqa: E402
from src.api.app import create_app  # noqa: E402
from src.data_layer import append_row, load_table  # noqa: E402
from src.observability import append_event, clear_events  # noqa: E402
from src.observability.types import ObservabilityEvent, new_event_id, now_iso  # noqa: E402


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_state(tmp_path: Path, monkeypatch) -> None:
    """Reset data layer cache + clear JSONL store antes de cada teste.

    O TestClient e' criado por teste (via factory ``create_app()``)
    para evitar que o singleton ``app`` cacheie estado entre testes.
    """
    reset_backend_cache()
    clear_events(path=tmp_path / "events.jsonl")


@pytest.fixture
def client(csv_dir, tmp_path: Path, monkeypatch) -> TestClient:
    """TestClient contra um app recem-criado (estado limpo).

    Redireciona ``src.observability.store.DEFAULT_PATH`` para
    ``tmp_path`` via ``monkeypatch`` built-in (escopo de teste,
    desfeito automaticamente no teardown). O TestClient e'
    criado aqui para que cada teste tenha um app novo
    (singleton ``app`` global nao compartilharia estado).
    """
    from src.observability import store as obs_store
    monkeypatch.setattr(obs_store, "DEFAULT_PATH", tmp_path / "events.jsonl")
    application = create_app()
    return TestClient(application)


def _seed_patient(client: TestClient, patient_id: str = "pat_new_001") -> None:
    """Insere um paciente minimo via data layer."""
    append_row(
        "patients",
        {
            "patient_id": patient_id,
            "name": "Maria da Silva",
            "created_at": None,
        },
    )


# ---------------------------------------------------------------------------
# Root + health
# ---------------------------------------------------------------------------


def test_root_returns_service_info(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    body = r.json()
    assert body["service"] == "MAP Observability API"
    assert body["backend"] == "csv"
    assert "/tables" in body["endpoints"]
    assert "/health" in body["endpoints"]


def test_health_returns_ok_with_event_count(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["backend"] == "csv"
    assert body["events_count"] == 0  # nada emitido ainda


def test_health_event_count_reflects_appends(client: TestClient, tmp_path: Path) -> None:
    # Append 3 eventos ao JSONL isolado
    for i in range(3):
        append_event(
            ObservabilityEvent(
                event_id=new_event_id(),
                event_type="pdf_import_completed",
                timestamp=now_iso(),
                severity="info",
                source="pdf_wizard",
                summary=f"event {i}",
                metadata={"i": i},
            ),
            path=tmp_path / "events.jsonl",
        )
    r = client.get("/health")
    assert r.json()["events_count"] == 3


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


def test_list_tables_returns_all_known_schemas(client: TestClient) -> None:
    r = client.get("/tables")
    assert r.status_code == 200
    body = r.json()
    names = {t["name"] for t in body["tables"]}
    # Todas as 14 tabelas conhecidas (incluindo ``expected_appointments`` da Fase 2.5)
    for expected in (
        "patients",
        "treatment_plans",
        "treatment_plan_items",
        "execution_summary",
        "appointments",
        "appointment_items",
        "patient_goals",
        "weight_entries",
        "satisfaction_entries",
        "alerts",
        "data_quality_issues",
        "service_catalog",
        "service_review_queue",
        "expected_appointments",
    ):
        assert expected in names, f"Tabela esperada ausente: {expected}"


def test_list_tables_counts_reflect_inserts(client: TestClient) -> None:
    _seed_patient(client, "pat_new_001")
    _seed_patient(client, "pat_new_002")
    r = client.get("/tables")
    body = r.json()
    patients = next(t for t in body["tables"] if t["name"] == "patients")
    assert patients["count"] == 2
    assert body["total_count"] >= 2


def test_get_table_returns_rows_with_columns(client: TestClient) -> None:
    _seed_patient(client, "pat_new_001")
    r = client.get("/tables/patients")
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "patients"
    assert body["count"] == 1
    assert len(body["rows"]) == 1
    assert body["rows"][0]["patient_id"] == "pat_new_001"


def test_get_table_unknown_returns_404(client: TestClient) -> None:
    r = client.get("/tables/nonexistent_table")
    assert r.status_code == 404
    assert "nao encontrada" in r.json()["detail"].lower() or "não encontrada" in r.json()["detail"].lower()


def test_get_row_finds_by_pk(client: TestClient) -> None:
    _seed_patient(client, "pat_new_007")
    r = client.get("/tables/patients/pat_new_007")
    assert r.status_code == 200
    body = r.json()
    assert body["table"] == "patients"
    assert body["pkey"] == "pat_new_007"
    assert body["data"]["name"] == "Maria da Silva"


def test_get_row_unknown_pk_returns_404(client: TestClient) -> None:
    _seed_patient(client, "pat_new_001")
    r = client.get("/tables/patients/pat_does_not_exist")
    assert r.status_code == 404


def test_get_row_unknown_table_returns_404(client: TestClient) -> None:
    r = client.get("/tables/no_table/foo")
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------


def test_stats_returns_totals_and_recent_events(client: TestClient, tmp_path: Path) -> None:
    _seed_patient(client, "pat_new_001")
    append_event(
        ObservabilityEvent(
            event_id=new_event_id(),
            event_type="pdf_import_completed",
            timestamp=now_iso(),
            severity="info",
            source="pdf_wizard",
            summary="test event",
            metadata={"plan_id": "plan_x"},
        ),
        path=tmp_path / "events.jsonl",
    )
    r = client.get("/stats")
    assert r.status_code == 200
    body = r.json()
    assert body["backend"] == "csv"
    assert body["tables"]["patients"]["count"] == 1
    assert body["total_rows"] >= 1
    assert body["recent_events"][0]["summary"] == "test event"


# ---------------------------------------------------------------------------
# Patient snapshot
# ---------------------------------------------------------------------------


def test_patient_snapshot_returns_all_related_tables(client: TestClient) -> None:
    _seed_patient(client, "pat_new_001")
    # Plan + item + expected_appointment + execution_summary + patient_goal
    append_row(
        "treatment_plans",
        {
            "plan_id": "plan_new_001",
            "patient_id": "pat_new_001",
            "issue_date": "2026-07-01",
            "status": "active",
            "main_goal": "Emagrecimento",
        },
    )
    append_row(
        "treatment_plan_items",
        {
            "plan_item_id": "item_new_001",
            "plan_id": "plan_new_001",
            "patient_id": "pat_new_001",
            "raw_name": "Aplicacao Morpheus",
            "sessions_expected": 3,
            "periodicity_days": 7,
        },
    )
    append_row(
        "expected_appointments",
        {
            "expected_appointment_id": "ea_new_001",
            "patient_id": "pat_new_001",
            "plan_id": "plan_new_001",
            "plan_item_id": "item_new_001",
            "session_index": 1,
            "expected_date": "2026-07-01",
            "status": "planned",
            "source": "pdf_wizard",
        },
    )
    r = client.get("/patients/pat_new_001/snapshot")
    assert r.status_code == 200
    body = r.json()
    assert body["patient_id"] == "pat_new_001"
    assert body["patient"]["name"] == "Maria da Silva"
    assert len(body["treatment_plans"]) == 1
    assert len(body["treatment_plan_items"]) == 1
    assert len(body["expected_appointments"]) == 1
    # Tabelas sem dados: listas vazias (nao None)
    assert body["appointments"] == []
    assert body["execution_summary"] == []
    assert body["patient_goals"] == []


def test_patient_snapshot_unknown_patient_returns_null_patient(client: TestClient) -> None:
    r = client.get("/patients/pat_does_not_exist/snapshot")
    assert r.status_code == 200
    body = r.json()
    assert body["patient_id"] == "pat_does_not_exist"
    assert body["patient"] is None
    assert body["treatment_plans"] == []
    assert body["expected_appointments"] == []


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


def test_events_recent_returns_empty_when_no_events(client: TestClient) -> None:
    r = client.get("/events/recent")
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 0
    assert body["events"] == []


def test_events_recent_returns_tail_reversed(client: TestClient, tmp_path: Path) -> None:
    # Append 5 eventos em ordem
    for i in range(5):
        append_event(
            ObservabilityEvent(
                event_id=new_event_id(),
                event_type="pdf_import_completed",
                timestamp=now_iso(),
                severity="info",
                source="pdf_wizard",
                summary=f"event {i}",
                metadata={"i": i},
            ),
            path=tmp_path / "events.jsonl",
        )
    r = client.get("/events/recent?limit=3")
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 3
    # Ordem inversa: event 4, 3, 2 (ultimo inserido primeiro)
    summaries = [e["summary"] for e in body["events"]]
    assert summaries == ["event 4", "event 3", "event 2"]


def test_events_recent_limit_param_validated(client: TestClient) -> None:
    # ``limit=0`` deve ser rejeitado (ge=1)
    r = client.get("/events/recent?limit=0")
    assert r.status_code == 422
    # ``limit=99999`` deve ser rejeitado (le=500)
    r = client.get("/events/recent?limit=99999")
    assert r.status_code == 422