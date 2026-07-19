# API REST de Observabilidade — MVP Jornada Clínica (Fase 3)

> Documento curto com a referência dos endpoints da API REST
> adicionada na Fase 3 do MVP Jornada Clínica. Complementa
> `docs/cliente_reuniao_2026-06-30.md` e `docs/cliente_reuniao_2026-07-01.md`.

**Versão:** 1.0.0
**Stack:** FastAPI 0.115+ + uvicorn 0.32+
**Objetivo:** inspecionar o data layer do MAP depois de import
de PDF (e futuramente XLSX — Fase 3.5) sem precisar abrir o
Streamlit.

---

## Como subir

```bash
# Terminal 1: Streamlit (casca navegável)
streamlit run app.py

# Terminal 2: API REST (observabilidade)
DCLINIQUE_BACKEND=csv python scripts/run_api.py
# ou, contra Postgres Neon em PRD:
DCLINIQUE_BACKEND=postgres NEON_DSN=... python scripts/run_api.py
```

A API sobe em `http://127.0.0.1:8765` por padrão (loopback,
não exposta na internet). Porta customizável via `--port`.

## Autenticação

**Nenhuma.** A API é read-only e projetada para rodar em
loopback durante desenvolvimento / debugging. Para expor
externamente, adicione um reverse proxy (nginx, caddy) com
autenticação adequada — não está no escopo da Fase 3.

---

## Endpoints

### `GET /` — info do serviço

```bash
curl http://127.0.0.1:8765/ | jq
```

```json
{
  "service": "MAP Observability API",
  "version": "1.0.0",
  "backend": "csv",
  "endpoints": ["/health", "/tables", "/tables/{name}", "/tables/{name}/{pkey}",
                "/stats", "/patients/{patient_id}/snapshot", "/events/recent"]
}
```

### `GET /health` — health check

```bash
curl http://127.0.0.1:8765/health | jq
```

```json
{
  "status": "ok",
  "backend": "csv",
  "data_dir": "data/csv",
  "events_count": 47,
  "events_path": "data/observability/events.jsonl"
}
```

`status` é `"degraded"` se o data layer estiver com problema
(mas o endpoint sempre retorna 200 para o monitor saber que o
processo está vivo).

### `GET /tables` — lista tabelas com count

```bash
curl http://127.0.0.1:8765/tables | jq
```

```json
{
  "tables": [
    {"name": "patients", "count": 12, "schema_columns": ["patient_id", ...]},
    {"name": "treatment_plans", "count": 8, "schema_columns": [...]},
    ...
  ],
  "total_count": 234
}
```

Útil para ver "estado geral" depois de um import — confirma
que as 14 tabelas conhecidas estão respondendo.

### `GET /tables/{name}` — rows de uma tabela

```bash
curl http://127.0.0.1:8765/tables/patients | jq
curl http://127.0.0.1:8765/tables/expected_appointments | jq '.rows | length'
```

Resposta 404 se a tabela não existe. Resposta 503 se o data
layer falhou.

### `GET /tables/{name}/{pkey}` — row por PK

```bash
curl http://127.0.0.1:8765/tables/patients/pat_new_001 | jq
curl http://127.0.0.1:8765/tables/plans/plan_new_005 | jq
```

Resposta 404 se PK não encontrada. A coluna PK é sempre a
primeira de `EXPECTED_SCHEMAS` (invariante do projeto).

### `GET /stats` — contagens + eventos recentes

```bash
curl http://127.0.0.1:8765/stats | jq
```

```json
{
  "generated_at": "2026-07-01T18:30:45.123Z",
  "backend": "csv",
  "data_dir": "data/csv",
  "tables": {
    "patients": {"count": 12},
    "treatment_plans": {"count": 8},
    "expected_appointments": {"count": 24},
    ...
  },
  "total_rows": 234,
  "recent_events": [
    {"event_type": "pdf_import_completed", "summary": "Import OK: Maria (3 items)", ...},
    ...
  ]
}
```

Inclui os últimos 5 eventos de observabilidade. Use
`/events/recent` para uma janela maior.

### `GET /patients/{patient_id}/snapshot` — tabelas relacionadas a 1 paciente

```bash
curl http://127.0.0.1:8765/patients/pat_new_001/snapshot | jq
```

```json
{
  "patient_id": "pat_new_001",
  "patient": {"patient_id": "pat_new_001", "name": "Maria da Silva", ...},
  "treatment_plans": [{"plan_id": "plan_new_001", ...}],
  "treatment_plan_items": [...],
  "appointments": [...],
  "expected_appointments": [...],
  "execution_summary": [...],
  "patient_goals": [...]
}
```

Útil para debug: "importei o PDF da Maria, o que efetivamente
foi persistido nas 7 tabelas relacionadas?". Lista vazia para
tabelas sem rows desse paciente (em vez de `null`).

### `GET /events/recent?limit=20` — tail do JSONL de observabilidade

```bash
curl 'http://127.0.0.1:8765/events/recent?limit=10' | jq
```

Retorna os últimos N eventos (1 ≤ N ≤ 500), **mais recente
primeiro**. Cada evento tem shape:

```json
{
  "event_id": "obs_a3f9c812d4e0",
  "event_type": "pdf_import_completed",
  "timestamp": "2026-07-01T18:30:45.123Z",
  "severity": "info",
  "source": "pdf_wizard",
  "summary": "Import OK: Maria (3 items)",
  "metadata": {
    "patient_id": "pat_new_001",
    "plan_id": "plan_new_001",
    "items_count": 3,
    "rows_added_total": 5
  },
  "snapshot_before": {"patients": {"count": 11, "pkeys": [...]}, ...},
  "snapshot_after": {"patients": {"count": 12, "pkeys": [...]}, ...},
  "diff": {"patients": {"before_count": 11, "after_count": 12, "added": ["pat_new_001"], "removed": []}, ...},
  "error": null
}
```

---

## JSONL de eventos (storage)

Eventos são append-only em `data/observability/events.jsonl`.
Cada linha é um JSON com o schema acima. O arquivo é
gitignored (não commitar).

```bash
# Inspecionar últimos eventos sem subir a API:
tail -5 data/observability/events.jsonl | jq

# Limpar (dev only):
rm data/observability/events.jsonl
```

Tipos de eventos conhecidos (`event_type`):
- `pdf_import_started` — emitido antes de `persist_rows` rodar
- `pdf_import_completed` — emitido após sucesso (carrega diff)
- `pdf_import_failed` — emitido após exceção (carrega error)

---

## Workflow típico (debug pós-import PDF)

```bash
# 1. Sobe o Streamlit e importa um PDF via UI
streamlit run app.py

# 2. Num terminal separado, sobe a API
python scripts/run_api.py

# 3. Verifica se o import gerou os eventos esperados
curl 'http://127.0.0.1:8765/events/recent?limit=5' | jq '.events[] | {ts: .timestamp, type: .event_type, summary: .summary, rows_added: .metadata.rows_added_total}'

# 4. Inspeciona o snapshot completo do paciente recém-importado
curl http://127.0.0.1:8765/patients/pat_new_001/snapshot | jq

# 5. Compara contagens com esperado
curl http://127.0.0.1:8765/stats | jq '.tables | {patients, treatment_plans, expected_appointments}'
```

---

## Limitações conhecidas

- **Sem auth.** Não expor em 0.0.0.0.
- **Sem paginação** em `/tables/{name}`. Tabelas grandes (>5k
  rows) retornam payload grande — use filtros antes de
  considerar paginação (próxima fase).
- **Sem OpenAPI UI** em `/docs` (desabilitado por simplicidade;
  ative passando `docs_url="/docs"` no `FastAPI(...)` se
  precisar).
- **Snapshot diff é leve** (apenas contagens + PKeys, não rows).
  Para inspecionar rows específicas use `/tables/{name}` ou
  `/tables/{name}/{pkey}`.
- **Backend CSV**: o `data_dir` mostra `data/csv`. Em Postgres
  mostra `postgres-neon` (sentinel).

---

## Cross-refs

- `[[src/api/app.py]]` — implementação dos endpoints
- `[[src/api/schemas.py]]` — Pydantic models (response shapes)
- `[[src/observability/__init__.py]]` — módulo de observabilidade
- `[[src/observability/store.py]]` — JSONL append/read
- `[[scripts/run_api.py]]` — CLI para subir o servidor
- `[[docs/cliente_reuniao_2026-07-01.md]]` — decisão do cliente
  sobre observabilidade do PDF
- `[[memory/mvp-jornada-clinica-2026-06-30.md]]` — status da Fase 3
- `[[docs/phase_reports/mvp_phase_3_report.md]]` — métricas N9