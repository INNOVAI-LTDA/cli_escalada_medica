"""Snapshot + diff para observabilidade do data layer.

Um snapshot e' um dict leve que resume o estado de cada tabela:
``{table: {"count": N, "pkeys": ["pk_001", "pk_002", ...]}}``.

Guarda-se **apenas contagens + lista ordenada de PKeys**, nao as
rows inteiras, para:
- JSONL ficar pequeno (~5KB por snapshot, ~30KB por import com
  snapshots pre+pos).
- Diff ficar trivial: ``set(pkeys_before) - set(pkeys_after)``.
- Privacidade: rows com dados sensiveis (CPF, RG) nao sao
  serializadas (cross-ref com `docs/exception_catalog.md`).

N7: funcoes deste modulo chamam ``src.data_layer.load_all`` que
pode levantar IOError/PermissionError se o data layer estiver
indisponivel. O caller (wizard ou API) captura o erro; este
modulo propositalmente NAO engole erros (queremos saber se o
data layer quebrou).
"""
from __future__ import annotations

from typing import Any

from src.data_layer import load_all


def capture_snapshot(
    *,
    tables: tuple[str, ...] | None = None,
) -> dict[str, dict[str, Any]]:
    """Captura snapshot leve de uma ou mais tabelas do data layer.

    Por padrao, captura todas as tabelas retornadas por
    :func:`src.data_layer.load_all`. Pode-se passar uma tupla
    especifica (e.g. ``("patients", "treatment_plans")``) para
    reduzir o custo em chamadas repetidas.

    A coluna PK e' sempre a primeira de ``EXPECTED_SCHEMAS`` (o
    wizard e o CSV backend honram este contrato desde Fases
    0/2/2.5). Se a tabela estiver vazia ou ausente, retorna
    ``{"count": 0, "pkeys": []}`` (nao levanta).

    Returns:
        Dict ``{table_name: {"count": int, "pkeys": [str, ...]}}``.
    """
    all_data = load_all()
    if tables is None:
        tables = tuple(all_data.keys())
    snapshot: dict[str, dict[str, Any]] = {}
    for table_name in tables:
        df = all_data.get(table_name)
        if df is None:
            # Tabela desconhecida para o backend ativo
            # (e.g. CSV header-only apos Fase 2.5 vs Postgres
            # ainda nao bootstrapped). Sentinel explicito.
            snapshot[table_name] = {"count": 0, "pkeys": [], "missing": True}
            continue
        if df.empty:
            snapshot[table_name] = {"count": 0, "pkeys": []}
            continue
        pkey_col = df.columns[0]
        pkeys = df[pkey_col].astype(str).tolist()
        snapshot[table_name] = {
            "count": int(len(df)),
            # Sorted para diff estavel (ordem de iteracao do
            # DataFrame nao e' garantida no Postgres CSV fallback).
            "pkeys": sorted(pkeys),
        }
    return snapshot


def compute_diff(
    before: dict[str, dict[str, Any]],
    after: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Calcula diff entre dois snapshots.

    Para cada tabela (uniao dos keys de ambos), retorna:
        ``{"before_count": N, "after_count": M, "added": [...],
           "removed": [...]}``

    ``added`` e ``removed`` sao PKeys (strings ordenadas) que
    estavam em apenas um dos snapshots. Tabelas com ``missing``
    flag em qualquer lado sao marcadas com ``missing_*``.

    Returns:
        Dict ``{table_name: {"before_count", "after_count", "added",
                              "removed"}}``.
    """
    all_tables = sorted(set(before.keys()) | set(after.keys()))
    diff: dict[str, dict[str, Any]] = {}
    for table in all_tables:
        b = before.get(table, {"count": 0, "pkeys": [], "missing": True})
        a = after.get(table, {"count": 0, "pkeys": [], "missing": True})
        # PKeys sao sempre strings apos `capture_snapshot`.
        b_keys = set(b.get("pkeys") or [])
        a_keys = set(a.get("pkeys") or [])
        diff_entry: dict[str, Any] = {
            "before_count": int(b.get("count", 0) or 0),
            "after_count": int(a.get("count", 0) or 0),
            "added": sorted(a_keys - b_keys),
            "removed": sorted(b_keys - a_keys),
        }
        if b.get("missing") or a.get("missing"):
            diff_entry["missing_before"] = bool(b.get("missing"))
            diff_entry["missing_after"] = bool(a.get("missing"))
        diff[table] = diff_entry
    return diff


def has_changes(diff: dict[str, dict[str, Any]]) -> bool:
    """True se algum tabela teve linhas adicionadas ou removidas.

    Mudancas apenas de contagem (impossivel neste design, mas
    defensivo) tambem contam como mudanca.
    """
    return any(
        d.get("added") or d.get("removed") or d.get("before_count") != d.get("after_count")
        for d in diff.values()
    )


def summarize_diff(
    diff: dict[str, dict[str, Any]],
    *,
    only_changed: bool = True,
) -> dict[str, dict[str, Any]]:
    """Retorna versao resumida do diff para UI/API.

    Remove listas vazias (``added=[]``, ``removed=[]``) e omite
    tabelas sem mudanca quando ``only_changed=True``.
    """
    summary: dict[str, dict[str, Any]] = {}
    for table, d in diff.items():
        changed = bool(d.get("added")) or bool(d.get("removed"))
        if only_changed and not changed:
            continue
        entry: dict[str, Any] = {
            "before": d["before_count"],
            "after": d["after_count"],
        }
        if d.get("added"):
            entry["added"] = d["added"]
        if d.get("removed"):
            entry["removed"] = d["removed"]
        if d.get("missing_before") or d.get("missing_after"):
            entry["missing"] = {
                "before": d.get("missing_before", False),
                "after": d.get("missing_after", False),
            }
        summary[table] = entry
    return summary
