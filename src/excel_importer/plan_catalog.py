"""Canonical catalog of plan items for the Laercio MVP plan.

This module is the **single source of truth** for the 5-item plan structure
that the MVP Jornada Clínica Excel importer classifies against. Both the
importer (``src.excel_importer``) and tests consume these constants — never
hard-code the item IDs, expected session counts, or session-suffix map
elsewhere.

The plan structure is fixed by the Cliente (D1) at 2026-07-17:

| Item ID       | Name (canonical)                                  | Sessões esperadas |
|---------------|---------------------------------------------------|-------------------|
| item_new_001  | Medicamentos (Tirzerp + Ativos Emagrecimento)     | 32                |
| item_new_002  | Medicamentos Manipulados                          | 6                 |
| item_new_003  | Injetáveis IM                                     | 16                |
| item_new_004  | Injetáveis EV                                     | 16                |
| item_new_005  | Acompanhamento Profissional                       | 7                 |

Total expected sessions: 77.

**Domain rule (Cliente, 2026-07-17):** ``SC`` (subcutaneous) sessions
attribute to ``item_new_001`` (Tirzerp) because Tirzep is administered
subcutaneously. ``IM`` and ``EV`` are their own items. See
``docs/cliente_reuniao_2026-06-30.md`` for the rule origin.

**Preamble rule (Cliente, 2026-07-17):** ``Consulta ... PROTOCOLO / PLANO``
in an Excel row is part of ``Acompanhamento Profissional`` ONLY IF the same
row also contains the preamble ``Acompanhamento Profissional - Plano``.
Without the preamble, the consulta is out of scope (``Fora do Plano``).
"""
from __future__ import annotations

import unicodedata


# ---------------------------------------------------------------------------
# Canonical plan item table
# ---------------------------------------------------------------------------

#: Canonical plan items for the Laercio MVP plan. Each row is
#: ``(plan_item_id, raw_name, sessions_expected)``. ``raw_name`` is the
#: suffix that appears in the Excel ``Agendamento`` column before ``- Plano``
#: (e.g. ``"Medicamentos (Tirzerp + Ativos Emagrecimento) - Plano"`` →
#: ``"Medicamentos (Tirzerp + Ativos Emagrecimento)"``).
PLAN_ITEMS: tuple[tuple[str, str, int], ...] = (
    ("item_new_001", "Medicamentos (Tirzerp + Ativos Emagrecimento)", 32),
    ("item_new_002", "Medicamentos Manipulados", 6),
    ("item_new_003", "Injetáveis IM", 16),
    ("item_new_004", "Injetáveis EV", 16),
    ("item_new_005", "Acompanhamento Profissional", 7),
)


def plan_item_sessions_expected(plan_item_id: str) -> int | None:
    """Return the expected session count for a plan item, or ``None``.

    Looks up by ``plan_item_id`` in :data:`PLAN_ITEMS`. Returns ``None`` for
    unknown IDs (does not raise — the caller decides whether to error).
    """
    for pid, _, count in PLAN_ITEMS:
        if pid == plan_item_id:
            return count
    return None


def plan_item_raw_name(plan_item_id: str) -> str | None:
    """Return the canonical ``raw_name`` for a plan item, or ``None``."""
    for pid, name, _ in PLAN_ITEMS:
        if pid == plan_item_id:
            return name
    return None


# ---------------------------------------------------------------------------
# Session-suffix attribution (domain rule)
# ---------------------------------------------------------------------------

#: Maps the session-suffix fragment (``SC`` / ``IM`` / ``EV``) to the plan
#: item ID it counts toward. SC → Tirzep is the Cliente's domain decision
#: (Tirzep is administered subcutaneously). IM/EV are their own items.
SESSION_SUFFIX_TO_ITEM: dict[str, str] = {
    "SC": "item_new_001",  # SC = Tirzep (subcutaneous)
    "IM": "item_new_003",
    "EV": "item_new_004",
}


# ---------------------------------------------------------------------------
# Acompanhamento preamble (domain rule)
# ---------------------------------------------------------------------------

#: Preamble fragment that promotes ``Consulta ... PROTOCOLO / PLANO``
#: fragments on the same Excel row into ``item_new_005``.
#: Without this preamble in the row, the consulta is out of scope.
ACOMP_PREAMBLE: str = "Acompanhamento Profissional - Plano"

#: Plan item ID for the Acompanhamento Profissional item.
ACOMP_ITEM_ID: str = "item_new_005"


# ---------------------------------------------------------------------------
# Helpers (pure)
# ---------------------------------------------------------------------------

def strip_accents(s: str) -> str:
    """ASCII-fold ``s`` via NFKD normalization.

    Matching keys for ``- Plano`` suffixes use this so that
    ``"Injetáveis IM"`` and ``"Injetaveis IM"`` resolve to the same lookup
    entry. Display strings keep their original accents.

    Public (no leading underscore) because ``src/csv_importer/parse.py``
    exports a similar helper under the same name — re-using one name keeps
    the cross-importer vocabulary consistent.
    """
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


# Internal lookup table built from PLAN_ITEMS so callers don't have to
# rebuild it on every call.
_PLAN_SUFFIX_LOOKUP: dict[str, tuple[str, str]] = {
    strip_accents(name.lower()): (pid, name)
    for pid, name, _ in PLAN_ITEMS
}


def lookup_plan_item(suffix: str) -> tuple[str, str] | None:
    """Resolve a plan-item ``- Plano`` suffix to ``(plan_item_id, raw_name)``.

    ``suffix`` is the text that appears before ``- Plano`` in an Excel
    ``Agendamento`` fragment, e.g. ``"Injetáveis IM"`` (matched against
    :data:`PLAN_ITEMS` accent-tolerant). Returns ``None`` when the suffix
    is not one of the canonical 5 — the caller treats it as out-of-scope.

    Empty / whitespace-only input returns ``None`` (defensive — empty
    fragments are skipped upstream in ``parse.split_fragments``).
    """
    if not suffix:
        return None
    key = strip_accents(suffix.strip().lower())
    if not key:
        return None
    return _PLAN_SUFFIX_LOOKUP.get(key)


__all__ = [
    "PLAN_ITEMS",
    "SESSION_SUFFIX_TO_ITEM",
    "ACOMP_PREAMBLE",
    "ACOMP_ITEM_ID",
    "plan_item_sessions_expected",
    "plan_item_raw_name",
    "strip_accents",
    "lookup_plan_item",
]