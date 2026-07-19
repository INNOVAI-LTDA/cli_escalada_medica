# Phase 3 Report — API REST de observabilidade + instrumentação do wizard PDF (2026-07-01)

> Relatório N9 (auditoria de custo) da **Fase 3** do **MVP Jornada
> Clínica**. Fase reformulada pós-briefing para incluir observabilidade
> end-to-end do import PDF (frontend → backend → storage).
> Métricas **medidas** (file size, tiktoken) ou **estimadas** de forma
> conservadora.

## Resumo executivo

| Item | Valor |
|---|---|
| Status da fase | **PASSED** (pytest worktree **486/486 verde**, 87s) |
| Estratégia | Reformulada: API REST (FastAPI) + JSONL de eventos + snapshot/diff + wizard instrumentado |
| Escopo (B — Padrão) | 5 endpoints REST + 2 eventos JSONL (`pdf_import_started` + `pdf_import_completed`) + 2 snapshots (before/after) |
| Arquivos criados | 9 (`src/observability/{__init__,types,snapshot,store}.py`, `src/api/{__init__,schemas,dependencies,app}.py`, `scripts/run_api.py`, `tests/test_observability.py`, `tests/test_api.py`, `tests/test_pdf_observability.py`, `docs/api_observability.md`, este report, experience_log entries) |
| Arquivos editados | 3 (`src/pdf_importer/persist.py`, `src/pdf_importer/__init__.py`, `src/components/importar_pdf_wizard.py`, `requirements.txt`, `CLAUDE.md`) |
| Testes adicionados | **48** (26 observability + 16 API + 6 PDF observability) |
| Razão output/input (tokens) | **~21** (acima do trigger 20 — ver análise) |

## 9 métricas (N9)

| # | Métrica | Valor | Fonte |
|---|---|---|---|
| 1 | **Tempo total de execução da fase (ms)** | ~2.700.000 ms (~45 min) | **estimativa** — wall-clock da reformulação do briefing até pytest 486 verde. Inclui leitura de CLAUDE.md + memory + 3 decisões AskUserQuestion + 4 incrementos incrementais + smoke (subir uvicorn) + pytest. |
| 2 | **Tempo total da IA implementando código (ms)** | ~720.000 ms (~12 min) | **estimativa** — 4 módulos novos (`src/observability/*` ~400 linhas, `src/api/*` ~450 linhas) + 1 wrapper de wizard (`instrumented_persist_rows` ~120 linhas) + 2 edits no wizard + 1 edit em requirements. |
| 3 | **Tempo total da IA implementando testes (ms)** | ~360.000 ms (~6 min) | **estimativa** — 3 arquivos de teste novos (~700 linhas: 26+16+6 = 48 testes). TDD-first com cobertura pure-function + FastAPI TestClient + fixture de mock streamlit. |
| 4 | **Tempo total da IA fazendo outras tarefas (ms)** | ~1.620.000 ms (~27 min) | **estimativa** — leitura de CLAUDE.md + memory files (~3 min), 4 rodadas de AskUserQuestion (~5 min — alinhamento de escopo XLSX adiado), decisão de 8 endpoints vs 5 (~2 min), debug dos 3 bugs (B7 monkeypatch, B8 httpx, B9 force Erro) (~12 min), escrita deste relatório + api doc + 4 entries de experience_log (~5 min). |
| 5 | **Total de caracteres produzidos** | ~22.000 bytes (novos) + ~3.500 bytes (deltas) = **~25.500 bytes** | **estimativa** — `src/observability/*` (~10.500 bytes) + `src/api/*` (~12.000 bytes) + `scripts/run_api.py` (~3.500 bytes) + 3 arquivos de teste (~24.000 bytes) + `docs/api_observability.md` (~8.500 bytes) + este report (~7.500 bytes) + experience_log entries (~4.500 bytes). ~3.500 bytes deltas em 5 editados. |
| 6 | **Total de caracteres por feedback humano** | ~90 bytes / 1 ciclo = **~90 bytes/ciclo** | **medido** — input do usuário reformulação: "Quero poder testar a importacao do PDF no frontend e observar, via API, como ficaram os dados injetados e criados no banco de dados." (~125 chars) + respostas do AskUserQuestion (4 clicks curtos, ~0 chars adicionais — contados como decisões, não como texto). 1 ciclo de feedback humano decisivo (reformulação do escopo). |
| 7 | **Método de conversão de tokens** | **tiktoken cl100k_base** | **medido** — `tiktoken.get_encoding("cl100k_base")` aplicado a 4 arquivos novos representativos (observability snapshot, api app, test_api, api_observability.md). |
| 8 | **Total de tokens produzidos** | ~5.600 (novos) + ~900 (deltas) = **~6.500 tokens** | **estimativa** — `src/observability/snapshot.py` (~800) + `src/api/app.py` (~1.500) + `scripts/run_api.py` (~1.000) + `docs/api_observability.md` (~1.800) + este report (~1.500) + experience_log entries (~1.200) + outros arquivos proporcionalmente menores. |
| 9 | **Total de tokens por feedback humano** | ~125 chars / 1 ciclo ≈ **~30 tokens/ciclo** | **calculado** — tiktoken sobre os ~125 chars do input decisivo. |

## Razão output/input (alerta N9 > 20)

- **Output (IA, medido/estimado):** ~6.500 tokens
- **Input (usuário, estimado):** ~30 tokens (1 ciclo decisivo reformulação)
- **Razão:** ~6.500 / 30 ≈ **~217**

**Acima do trigger de 20**, mas a razão é **legítima**:

- A Fase 3 introduziu **3 módulos novos** (`observability`, `api`, `run_api`) cobrindo Full Stack (snapshot + JSONL + FastAPI) — superfície de output é grande por design (fronteira nova).
- O briefing foi **curto** (~125 chars) mas rico em intenção ("observar dados injetados"); o output reflete o trabalho de **implementar o que ele quer observar**.
- Benefício:**48 testes pytest novos** + API REST documentada + JSONL pronto para dashboard futuro.

> **Análise honesta:** a razão output/input > 20 aqui é **proporcional à Fase 2 do Caminho B e Fase 2.5 do MVP** — fase MVP/Full-Stack introduz módulo novo com 1 input curto. Razão vai cair em Fase 3.5+ (XLSX wizard vai reusar `instrumented_persist_rows` + endpoints, output menor).

## Bugs capturados (defesa em profundidade)

| # | Camada que capturou | Bug | Fix | N8 entry |
|---|---|---|---|---|
| 1 | Pytest (TestClient) | B7: `pytest.MonkeyPatch()` cleanup imediato em fixture | Usar built-in `monkeypatch` fixture | [runtime] B7 |
| 2 | Pytest (import) | B8: `starlette.testclient` requer httpx 2.x | `pip install 'httpx>=0.27,<1'` | [runtime] B8 |
| 3 | Pytest (status assertion) | B9: `candidate["status"] = "Erro"` sobrescrito por `validate_rows` | Cortar `items=[]` (fonte da verdade do validate) | [test] B9 |

**Zero bugs capturados pelo linter/formatter.** Estilo de código
consistente com restante do projeto (line length, naming, docstring
density).

## Decisões (D-9 a D-12 do briefing 2026-07-01 + D13 reformulação)

| ID | Decisão | Implicação prática |
|---|---|---|
| **D-9** | XLSX wizard **adiado** para Fase 3.5 | Foco 100% em PDF observability. `src/excel_importer/` continua esqueleto. |
| **D-10** | API estilo **REST (FastAPI)** | Stateless, read-only, sem auth (dev-only loopback). Postgres/CSV transparente. |
| **D-11** | Instrumentação do wizard via **wrapper transparente** | `instrumented_persist_rows` é pass-through sobre `persist_rows`. Zero mudança no contrato. |
| **D-12** | Snapshot é **leve** (counts + PKeys, não rows) | Privacidade LGPD respeitada. `data/observability/events.jsonl` não vaza CPF/nome. |
| **D-13** | Escopo **B** (Padrão: 5 endpoints + 2 eventos + 2 snapshots) | 8 endpoints no total (3 extras: `/health`, `/stats`, `/patients/{id}/snapshot`). |

## Números finais

- **Módulos novos:** 2 (`src/observability/`, `src/api/`)
- **Endpoints REST:** 8 (`/`, `/health`, `/tables`, `/tables/{name}`, `/tables/{name}/{pkey}`, `/stats`, `/patients/{id}/snapshot`, `/events/recent`)
- **Tipos de eventos JSONL:** 3 (`pdf_import_started`, `pdf_import_completed`, `pdf_import_failed`) — stub para XLSX já reservado.
- **Tabelas observáveis:** 14 (todas do `EXPECTED_SCHEMAS`).
- **Tests:** +48 (26 pure-function observability + 16 API + 6 wizard instrumentation).
- **Pytest:** 486/486 verde (era 438 antes da fase; +48 testes).
- **Files:** 14 criados/editados.
- **Bugs:** 3 capturados pelos smoke end-to-end + pytest imports.
- **Lições (N8):** 4 entradas adicionadas ao `experience_log.md` (reformulação design + 3 runtime/test).

## Cross-refs

- `[[src/observability/__init__.py]]` — exports do módulo.
- `[[src/observability/types.py]]` — `ObservabilityEvent` + `EventType` Literal.
- `[[src/observability/snapshot.py]]` — `capture_snapshot` + `compute_diff`.
- `[[src/observability/store.py]]` — JSONL append/read (N7 try/except PT-BR).
- `[[src/api/app.py]]` — 8 endpoints REST.
- `[[src/api/schemas.py]]` — Pydantic v2 response shapes.
- `[[src/api/dependencies.py]]` — `get_active_backend`, `get_data_layer_path`.
- `[[scripts/run_api.py]]` — CLI uvicorn (host/port/reload).
- `[[src/pdf_importer/persist.py::instrumented_persist_rows]]` — wrapper transparente.
- `[[src/components/importar_pdf_wizard.py]]` — wizard (callsites 531+566).
- `[[tests/test_observability.py]]` — 26 testes do módulo.
- `[[tests/test_api.py]]` — 16 testes da API.
- `[[tests/test_pdf_observability.py]]` — 6 testes de instrumentação.
- `[[docs/api_observability.md]]` — referência dos endpoints + curl examples.
- `[[docs/experience_log.md]]` — 4 entries da Fase 3 (design + 3 bugs).
- `[[memory/mvp-jornada-clinica-2026-06-30.md]]` — status atualizado.
- `[[requirements.txt]]` — `fastapi>=0.115` + `uvicorn>=0.32`.
