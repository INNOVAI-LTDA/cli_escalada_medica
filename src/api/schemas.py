"""Pydantic models para a API REST (response schemas).

Pydantic v2 (FastAPI 0.115+). ``BaseModel`` simples; sem
``class Config`` legado. Docstrings em PT-BR para documentar
o schema no OpenAPI gerado em ``/docs``.

N7: nenhum model levanta excecao no ``__init__``. Validacao
acontece no FastAPI middleware (422 para body invalido, 404
para PK nao encontrada).
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class TableInfo(BaseModel):
    """Resumo de uma tabela (GET /tables)."""

    name: str = Field(..., description="Nome canonico da tabela (ex.: 'patients')")
    count: int = Field(..., description="Numero de rows atualmente")
    schema_columns: list[str] = Field(
        ..., description="Colunas em ordem do schema (src/schemas.py)"
    )


class TablesList(BaseModel):
    """Resposta de GET /tables."""

    tables: list[TableInfo]
    total_count: int = Field(..., description="Soma de count de todas as tabelas")


class TableData(BaseModel):
    """Resposta de GET /tables/{name} (tabela completa)."""

    name: str
    columns: list[str]
    rows: list[dict[str, Any]]
    count: int


class SingleRow(BaseModel):
    """Resposta de GET /tables/{name}/{pkey}."""

    table: str
    pkey: str
    data: dict[str, Any]


class PatientSnapshot(BaseModel):
    """Snapshot completo de um paciente (todas as tabelas relacionadas)."""

    patient_id: str
    patient: dict[str, Any] | None = Field(
        None, description="Row de ``patients`` ou None se nao encontrado"
    )
    treatment_plans: list[dict[str, Any]] = []
    treatment_plan_items: list[dict[str, Any]] = []
    appointments: list[dict[str, Any]] = []
    expected_appointments: list[dict[str, Any]] = []
    execution_summary: list[dict[str, Any]] = []
    patient_goals: list[dict[str, Any]] = []


class StatsResponse(BaseModel):
    """Resposta de GET /stats."""

    generated_at: str = Field(..., description="ISO 8601 UTC do momento da geracao")
    backend: str = Field(..., description="'csv' ou 'postgres'")
    data_dir: str = Field(..., description="Path do CSV dir ou 'postgres-neon'")
    tables: dict[str, dict[str, Any]] = Field(
        ..., description="{table: {'count': N}}"
    )
    total_rows: int
    recent_events: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Ultimos 5 eventos de observabilidade (mais recentes primeiro)",
    )


class EventsResponse(BaseModel):
    """Resposta de GET /events/recent."""

    count: int
    events: list[dict[str, Any]]


class HealthResponse(BaseModel):
    """Resposta de GET /health."""

    status: str = Field(..., description="'ok' ou 'degraded'")
    backend: str
    data_dir: str
    events_count: int = Field(..., description="Total de eventos no JSONL")
    events_path: str


class RootResponse(BaseModel):
    """Resposta de GET / (info do servico)."""

    service: str
    version: str
    backend: str
    endpoints: list[str]