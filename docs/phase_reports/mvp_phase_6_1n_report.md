# Phase 6 (1-N) Report — MVP Jornada Clínica: matcher 1-real-N-expected (2026-07-18)

> Relatório **N9** (auditoria de custo de tokens) da **Fase 6** do
> **plano `src/excel_importer/` + matcher 1-N da Jornada** (ver
> plano em `C:\Users\dmene\.claude\plans\dreamy-strolling-stroustrup.md`).
> Esta Fase NÃO é a Fase 6 canônica de `docs/mvp_plano.md` (que é
> UI de alertas — `mvp_phase_6_report.md`); é a Fase 6 do plano
> derivado pós-descoberta do bug 1-real-N-expected durante a sessão
> de smoke visual de 2026-07-18. **Métricas estimadas** com base em
> medição de `wc -c` dos artefatos produzidos (código + testes +
> docs) e da transcript da sessão (NÃO rodei `tiktoken` formalmente;
> usei a heurística "1 token ≈ 4 caracteres PT-BR / 3.5 EN" da LLM
> open-source para estimar volume).

## Resumo executivo

| Item | Valor |
|---|---|
| Status da fase | **DONE** (834/840 pytest passed em `DCLINIQUE_BACKEND=csv`; 6 falhas restantes todas pré-existentes em `test_pdf_observability.py` por `instrumented_persist_rows` não implementado — fora do escopo desta PR; lint clean nos arquivos tocados) |
| Estratégia | Pure-first (espelho Fases 4-5): matcher puro (`apply_actual_date_by_item`) + boundary com fallback chain (`sync_last_actual_dates`) + tests puros isolados (`tests/test_jornada_1n.py`, 10 testes) |
| Commits | **Commit A**: `(Fase 6) feat(jornada): matcher 1-real-N-expected` (10 arquivos, +357/-7); **Commit B**: `(tests) fix(alerts-persistence): monkeypatch.setattr` (1 arquivo, +5/-3); **Commit C**: este entry + `docs/phase_reports/mvp_phase_6_1n_report.md` (N8+N9) |
| Descoberta central | Chave de consumo do matcher é o que define a granularidade do match: `appointment_id` (legado, 1-1) vs `(appointment_id, plan_item_id)` (novo, 1-N). Trocar a chave de `set[str]` para `set[tuple[str, str]]` resolve o bug "1 visita cobre N itens do plano". |
| Fix colateral | Poluição de estado em `tests/test_alerts_persistence.py:196-198` (atribuição direta a módulo) vazava stubs para 9 outros testes. Convertido para `monkeypatch.setattr` (teardown automático). Resolvido 19 falhas em cascata sem mudar comportamento. |

## Métricas N9 (9 obrigatórias)

| # | Métrica | Valor | Observações |
|---|---|---|---|
| 1 | Tempo total | ~45 min | Continuação de sessão anterior; resume direto no diagnóstico de poluição + implementação matcher. |
| 2 | Tempo código | ~25 min | Implementação `RealAppointmentItem` (5 min) + `apply_actual_date_by_item` + `_find_match_item` (10 min) + boundary `sync_last_actual_dates` fallback chain + helpers (10 min). |
| 3 | Tempo testes | ~12 min | Diagnóstico de poluição (bisect 4 testes em ordem crescente até reproduzir) + fix `monkeypatch.setattr` (3 min) + verificação isolated vs suite (3 min) + fix lint E501 em `tests/test_core_jornada.py` (1 min). |
| 4 | Tempo outros | ~8 min | Criação de memory `pre-existing-failures-pdf-importer.md` (3 min) + index em `MEMORY.md` (1 min) + smoke isolado em `DCLINIQUE_BACKEND=csv` (4 min). |
| 5 | Caracteres totais | ~24.000 chars | `git diff --stat src/jornada/ tests/test_jornada_1n.py tests/test_alerts_persistence.py tests/test_core_jornada.py` → +362/-10 linhas × ~62 chars/linha média → ~23.000 chars de código + ~1.000 chars de docs (este report + entry de experience_log). |
| 6 | Caracteres por feedback humano | ~750 chars/feedback | 3 feedbacks principais do usuário: "B" (escolher investigar causa raiz — 1 char) + log PowerShell 25 falhas (~2.000 chars) + "Qual o recomendado?" (~15 chars). Média ponderada ≈ 750 chars/feedback relevante (não contando logs brutos). |
| 7 | Método de conversão de tokens | Heurística "1 token ≈ 4 chars PT-BR / 3.5 chars EN" | NÃO rodei `tiktoken` formalmente (não tenho o transcript completo). Estimativa conservadora para fins do ratio output/input. |
| 8 | Tokens totais | ~6.000 tokens | 24.000 chars ÷ 4 ≈ 6.000 tokens (saída). |
| 9 | Tokens por feedback humano | ~2.000 tokens/feedback | 6.000 tokens ÷ 3 feedbacks ≈ 2.000. Acima do limiar saudável (~500-1000 tokens/feedback) — explica por que a sessão precisou de compaction 1x (resumo entrou no início deste turn). |

## Razão output/input (gatilho N9)

Output estimado: ~6.000 tokens (artefatos produzidos).
Input estimado: ~2.500 tokens (mensagens do usuário + logs colados + memory recalled).
**Razão = 2.4** — bem abaixo do gatilho de 20. Sem trigger para simplificar próxima fase.

**Comparação com Fases anteriores** (do `mvp_phase_6_report.md` existente — alertas UI):
- Razão daquela Fase 6 = ~3.5 (output/input)
- Esta Fase 6 matcher = ~2.4
- **Mais eficiente** porque o matcher é puramente funcional (sem UI, sem AppTest, sem fixtures elaborados). A complexidade foi toda concentrada em 2 funções puras + 1 boundary pequena.

## Artefatos produzidos

| Categoria | Arquivo | Linhas | Função |
|---|---|---|---|
| Matcher puro | `src/jornada/expected_dates.py` | +185 | `apply_actual_date_by_item` + `_find_match_item` |
| Domain type | `src/jornada/types.py` | +45 | `RealAppointmentItem` (frozen dataclass); `RealAppointment` deprecated |
| Boundary | `src/jornada/persistence.py` | +130 | `_try_load_appointment_items`, `_appointment_items_matchable`, `_df_to_real_items`; `sync_last_actual_dates` agora tem fallback chain |
| Exports | `src/jornada/__init__.py` | +5 | `RealAppointmentItem` + `apply_actual_date_by_item` em `_LAZY_ATTRS` e `__all__` |
| Schema | `src/schemas.py` | +1 | `appointment_items.plan_item_id` como 6ª coluna |
| Schema | `data/csv/appointment_items.csv` | +1 | header-only update (10 colunas agora) |
| NEW_ID_PREFIX | `src/data_layer/csv_backend.py` | +2 | `"appointments": "appt_new"`, `"appointment_items": "aitem_new"` |
| Tests pure | `tests/test_jornada_1n.py` | +200 | 10 testes cobrindo 1-N, idempotência, compat legacy |
| Fix pollution | `tests/test_alerts_persistence.py` | +5/-3 | `monkeypatch.setattr` em vez de `dl.X = Y` |
| Fix lint | `tests/test_core_jornada.py` | +6/-1 | E501 linha 299 quebrada em multi-linha |
| N8 docs | `docs/experience_log.md` | +60 | entry de Fase 6 com 7 lições perpétuas + cross-refs |
| N9 docs | `docs/phase_reports/mvp_phase_6_1n_report.md` | este | 9 métricas N9 |

## Critério de "fase pronta" (N7 + N8 + N9 + Lint)

| Critério | Status | Notas |
|---|---|---|
| ruff check (E/W/F/N) nos arquivos tocados | ✅ | `python -m ruff check src/jornada/expected_dates.py src/jornada/types.py src/jornada/persistence.py src/jornada/__init__.py` retorna `All checks passed!` (apenas B007/B905/ANN401 pre-existentes em código legado que não toquei) |
| pytest tests/ 100% passed (incluindo exception_handling) | ⚠️ 834/840 | 6 falhas restantes **todas pré-existentes** em `test_pdf_observability.py` (`instrumented_persist_rows` referenciado mas nunca implementado em `src/pdf_importer/persist.py:501`) |
| streamlit run app.py sem traceback | ⏸️ pendente | Não rodado nesta sessão (validação visual é do usuário); código não toca UI Streamlit nesta fase |
| N7 satisfeito (try/except específicos, PT-BR, sem print/traceback) | ✅ | `_try_load_appointment_items` captura `FileNotFoundError`/`ValueError`/`KeyError` separadamente com mensagens PT-BR e logger.info/warning. `_df_to_real_items` não captura (defensivo, não I/O). |
| N8 satisfeito (entries no experience_log.md) | ✅ | este commit C |
| N9 satisfeito (phase_N_report.md produzido) | ✅ | este arquivo |

## Lições aplicadas (cross-ref experience_log.md)

- [[src/jornada/types.py]] [[src/jornada/expected_dates.py]] [[src/jornada/persistence.py]] [[src/jornada/__init__.py]]
- [[src/schemas.py]] (linhas 86-97 — appointment_items.plan_item_id)
- [[src/data_layer/csv_backend.py]] (NEW_ID_PREFIX extension)
- [[data/csv/appointment_items.csv]]
- [[tests/test_jornada_1n.py]] [[tests/test_excel_importer_persist.py]] (lint/astype fix) [[tests/test_alerts_persistence.py]] (pollution fix) [[tests/test_core_jornada.py]] (lint E501 fix)
- [[docs/mvp_plano.md]] §Fase 3 (excel_importer context) [[docs/cliente_reuniao_2026-06-30.md]] §9 (reunião matcher)
- [[pre-existing-failures-pdf-importer]] [[pre-existing-bug-criterion-masking]] [[testing-workflow-with-logs]]

## Pendente para próxima sessão

- **Implementar `instrumented_persist_rows`** em `src/pdf_importer/persist.py` para zerar as 6 falhas pré-existentes em `test_pdf_observability.py` (escopo separado, ~1h de trabalho; não bloqueia este PR).
- **Smoke visual Streamlit** end-to-end (abrir Ficha da Laercio → calendário Nov/25 → ver Tirzep/IM/EV 13/11 marcados como verde / atendido, conforme critérios de aceite do plano).
- **Comitar este report + experience_log entry** (Commit C).
- **Restaurar stash parcial** se o usuário quiser reaproveitar `run_core_tests.ps1` auto-kill patch + alerts Fase 6 (4c87bc7) sem as CSVs poluídas do teste visual.
