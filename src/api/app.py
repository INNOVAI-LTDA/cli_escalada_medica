"""FastAPI app para observabilidade do MAP (Fase 3 MVP Jornada Clinica).

Stateless HTTP server que expoe o data layer + JSONL de eventos.
Nao toca em Streamlit (cold start preservado). Nao toca em
psycopg/Postgres alem do que :func:`src.data_layer.load_all` ja'
faz (lazy).

Endpoints:
- ``GET /``                          — info do servico + lista endpoints
- ``GET /health``                    — health check + count de eventos
- ``GET /tables``                    — lista tabelas com count
- ``GET /tables/{name}``             — rows de uma tabela (json)
- ``GET /tables/{name}/{pkey}``      — row por PK
- ``GET /stats``                     — contagens agregadas + ultimos 5 eventos
- ``GET /patients/{patient_id}/snapshot`` — todas as tabelas do paciente
- ``GET /events/recent``             — tail do JSONL

Como rodar:
    uvicorn src.api.app:app --host 127.0.0.1 --port 8765

Como usar:
    curl http://127.0.0.1:8765/tables | jq
    curl http://127.0.0.1:8765/patients/pat_new_001/snapshot | jq
    curl http://127.0.0.1:8765/events/recent?limit=10 | jq

N7: todos os endpoints engolem erros internos e retornam
HTTPException com mensagem PT-BR (sem stacktrace). Em caso
de erro grave (data layer indisponivel, IO quebrado), o
status ``/health`` muda para ``degraded``.
"""
from __future__ import annotations

import datetime as _dt
import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Query

from src.api.dependencies import get_active_backend, get_data_layer_path
from src.api.schemas import (
    EventsResponse,
    HealthResponse,
    PatientSnapshot,
    RootResponse,
    SingleRow,
    StatsResponse,
    TableData,
    TableInfo,
    TablesList,
)
from src.data_layer import load_all, load_table
from src.observability import read_events
from src.observability.store import DEFAULT_PATH as EVENTS_PATH
from src.schemas import EXPECTED_SCHEMAS

_LOG = logging.getLogger("src.api")


def create_app() -> FastAPI:
    """Factory function. ``uvicorn src.api.app:app`` chama uma vez."""
    app = FastAPI(
        title="MAP Observability API",
        version="1.0.0",
        description=(
            "API REST para inspecionar o data layer do MAP apos "
            "import de PDF ou XLSX. Servidor stateless; cada "
            "request le o data layer + JSONL a fresco."
        ),
    )

    # -----------------------------------------------------------------------
    # Root + health
    # -----------------------------------------------------------------------

    @app.get("/", response_model=RootResponse)
    def root() -> RootResponse:
        return RootResponse(
            service="MAP Observability API",
            version="1.0.0",
            backend=get_active_backend(),
            endpoints=[
                "/health",
                "/tables",
                "/tables/{name}",
                "/tables/{name}/{pkey}",
                "/stats",
                "/patients/{patient_id}/snapshot",
                "/events/recent",
            ],
        )

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        try:
            events = read_events()
            return HealthResponse(
                status="ok",
                backend=get_active_backend(),
                data_dir=get_data_layer_path(),
                events_count=len(events),
                events_path=str(EVENTS_PATH),
            )
        except Exception as exc:
            _LOG.warning("health check falhou: %s", exc)
            # Ainda retornamos um response (200) mas com status='degraded'.
            return HealthResponse(
                status="degraded",
                backend=get_active_backend(),
                data_dir=get_data_layer_path(),
                events_count=0,
                events_path=str(EVENTS_PATH),
            )

    # -----------------------------------------------------------------------
    # Tables
    # -----------------------------------------------------------------------

    @app.get("/tables", response_model=TablesList)
    def list_tables() -> TablesList:
        try:
            all_data = load_all()
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"data layer indisponivel: {type(exc).__name__}: {exc}",
            ) from exc
        items: list[TableInfo] = []
        total = 0
        for table_name in EXPECTED_SCHEMAS:
            df = all_data.get(table_name)
            count = int(len(df)) if df is not None else 0
            total += count
            items.append(
                TableInfo(
                    name=table_name,
                    count=count,
                    schema_columns=EXPECTED_SCHEMAS[table_name],
                )
            )
        return TablesList(tables=items, total_count=total)

    @app.get("/tables/{name}", response_model=TableData)
    def get_table(name: str) -> TableData:
        if name not in EXPECTED_SCHEMAS:
            raise HTTPException(
                status_code=404,
                detail=(
                    f"Tabela '{name}' nao encontrada. "
                    f"Tabelas conhecidas: {sorted(EXPECTED_SCHEMAS.keys())}"
                ),
            )
        try:
            df = load_table(name)
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"data layer falhou ao ler '{name}': {type(exc).__name__}: {exc}",
            ) from exc
        columns = list(df.columns) if df is not None else EXPECTED_SCHEMAS[name]
        rows: list[dict[str, Any]] = []
        if df is not None and not df.empty:
            for _, row in df.iterrows():
                rows.append({col: _json_safe(row[col]) for col in df.columns})
        return TableData(name=name, columns=columns, rows=rows, count=len(rows))

    @app.get("/tables/{name}/{pkey}", response_model=SingleRow)
    def get_row(name: str, pkey: str) -> SingleRow:
        if name not in EXPECTED_SCHEMAS:
            raise HTTPException(
                status_code=404,
                detail=f"Tabela '{name}' nao encontrada",
            )
        try:
            df = load_table(name)
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"data layer falhou: {type(exc).__name__}: {exc}",
            ) from exc
        if df is None or df.empty:
            raise HTTPException(
                status_code=404,
                detail=f"Tabela '{name}' esta' vazia",
            )
        pk_col = df.columns[0]
        match = df[df[pk_col].astype(str) == pkey]
        if match.empty:
            raise HTTPException(
                status_code=404,
                detail=f"{name}.{pk_col}={pkey} nao encontrada",
            )
        row = match.iloc[0]
        return SingleRow(
            table=name,
            pkey=pkey,
            data={col: _json_safe(row[col]) for col in df.columns},
        )

    # -----------------------------------------------------------------------
    # Stats + patient snapshot
    # -----------------------------------------------------------------------

    @app.get("/stats", response_model=StatsResponse)
    def stats() -> StatsResponse:
        try:
            all_data = load_all()
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"data layer indisponivel: {type(exc).__name__}: {exc}",
            ) from exc
        tables_stats: dict[str, dict[str, Any]] = {}
        total = 0
        for table_name in EXPECTED_SCHEMAS:
            df = all_data.get(table_name)
            count = int(len(df)) if df is not None else 0
            tables_stats[table_name] = {"count": count}
            total += count
        events = read_events(limit=5)
        # Inverter: mais recente primeiro
        events_recent = list(reversed(events))
        return StatsResponse(
            generated_at=_now_iso(),
            backend=get_active_backend(),
            data_dir=get_data_layer_path(),
            tables=tables_stats,
            total_rows=total,
            recent_events=events_recent,
        )

    @app.get(
        "/patients/{patient_id}/snapshot",
        response_model=PatientSnapshot,
    )
    def patient_snapshot(patient_id: str) -> PatientSnapshot:
        try:
            all_data = load_all()
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"data layer indisponivel: {type(exc).__name__}: {exc}",
            ) from exc
        patients = all_data.get("patients")
        patient_row: dict[str, Any] | None = None
        if patients is not None and not patients.empty:
            match = patients[patients["patient_id"].astype(str) == patient_id]
            if not match.empty:
                patient_row = _row_to_dict(match.iloc[0])
        return PatientSnapshot(
            patient_id=patient_id,
            patient=patient_row,
            treatment_plans=_filter_to_list(
                all_data.get("treatment_plans"), "patient_id", patient_id
            ),
            treatment_plan_items=_filter_to_list(
                all_data.get("treatment_plan_items"), "patient_id", patient_id
            ),
            appointments=_filter_to_list(
                all_data.get("appointments"), "patient_id", patient_id
            ),
            expected_appointments=_filter_to_list(
                all_data.get("expected_appointments"), "patient_id", patient_id
            ),
            execution_summary=_filter_to_list(
                all_data.get("execution_summary"), "patient_id", patient_id
            ),
            patient_goals=_filter_to_list(
                all_data.get("patient_goals"), "patient_id", patient_id
            ),
        )

    # -----------------------------------------------------------------------
    # Events
    # -----------------------------------------------------------------------

    @app.get("/events/recent", response_model=EventsResponse)
    def events_recent(
        limit: int = Query(default=20, ge=1, le=500),
    ) -> EventsResponse:
        events = read_events(limit=limit)
        # Inverter: mais recente primeiro
        events = list(reversed(events))
        return EventsResponse(count=len(events), events=events)

    return app


# Singleton (uvicorn --app src.api.app:app)
app = create_app()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_safe(value: Any) -> Any:
    """Converte valores pandas/numpy/datetime para tipos JSON-safe.

    FastAPI/Pydantic v2 ja' lida com pandas.Timestamp e datetime
    (serializa via isoformat() default), mas alguns valores (NaT,
    NaN, Timedelta) precisam de tratamento explicito para evitar
    500 no response_render.
    """
    # NaT / NaN / None
    if value is None:
        return None
    try:
        import pandas as pd
        if pd.isna(value):
            return None
        if isinstance(value, pd.Timestamp):
            return value.isoformat()
        if isinstance(value, pd.Timedelta):
            return value.total_seconds()
    except ImportError:
        pass
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.isoformat()
    if isinstance(value, (_dt.timedelta,)):
        return value.total_seconds()
    return value


def _row_to_dict(row: Any) -> dict[str, Any]:
    """Converte uma row de pandas (Series) para dict JSON-safe."""
    return {col: _json_safe(row[col]) for col in row.index}


def _filter_to_list(
    df: Any,
    col: str,
    value: str,
) -> list[dict[str, Any]]:
    """Filtra um DataFrame por coluna == valor e retorna list[dict]."""
    if df is None or df.empty:
        return []
    if col not in df.columns:
        return []
    match = df[df[col].astype(str) == value]
    return [_row_to_dict(row) for _, row in match.iterrows()]


def _now_iso() -> str:
    """ISO 8601 UTC com precisao de milissegundos (sufixo Z)."""
    now = _dt.datetime.now(_dt.timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"