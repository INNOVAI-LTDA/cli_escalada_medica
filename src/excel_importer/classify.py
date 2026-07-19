"""Pure classification of ``Agendamento`` fragments into plan items.

This is the heart of the MVP Jornada Clínica importer: it takes the
comma-separated fragments in one Excel ``Agendamento`` cell and decides
which plan items each fragment counts toward (or marks it out-of-scope).

**Pure** — no I/O, no pandas, no openpyxl. Reusable from the CLI,
the Streamlit wizard, and tests.

The classification rules come from ``docs/cliente_reuniao_2026-06-30.md``
and the 2026-07-17 Cliente clarifications. See ``plan_catalog`` for the
canonical PLAN_ITEMS, SESSION_SUFFIX_TO_ITEM, ACOMP_PREAMBLE constants.

**Per-fragment decision tree (priority order):**

1. ``<name> - Plano`` suffix → resolve via :func:`plan_catalog.lookup_plan_item`.
   - Match → fragment is in-scope; ``plan_item_ids = [resolved_id]``.
   - No match → fragment is out-of-scope; reason ``"prefixo_desconhecido"``.
2. ``Nª Sessão XX`` (XX ∈ {SC, IM, EV}) → session attribution rule.
   - Known suffix → in-scope; ``plan_item_ids = [SESSION_SUFFIX_TO_ITEM[XX]]``.
   - Unknown suffix → out-of-scope; reason ``"session_desconhecida"``.
3. ``Consulta ...`` fragment → :data:`ACOMP_PREAMBLE` rule.
   - Row contains the preamble AND the consulta fragment → in-scope for
     :data:`ACOMP_ITEM_ID`.
   - Otherwise → out-of-scope; reason ``"consulta_sem_preambulo"``.
4. Anything else → out-of-scope; reason ``"outro"``.

**Out-of-scope reasons** (see tests):
- ``"avulsa"`` — fragment contains ``"NOVA/AVULSA"``.
- ``"pre_pos_medico"`` — fragment contains ``"Pre/Pos"`` or ``"Pre / Pos"``.
- ``"consulta_sem_preambulo"`` — ``Consulta PROTOCOLO/PLANO`` fragment
  on a row that does NOT contain the ``Acompanhamento Profissional - Plano``
  preamble.
- ``"session_desconhecida"`` — session suffix not in {SC, IM, EV}.
- ``"prefixo_desconhecido"`` — ``<name> - Plano`` suffix not in catalog.
- ``"outro"`` — anything else (e.g. malformed fragment).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from .plan_catalog import (
    ACOMP_ITEM_ID,
    ACOMP_PREAMBLE,
    SESSION_SUFFIX_TO_ITEM,
    lookup_plan_item,
    strip_accents,
)
from .types import FragmentClassification


# ---------------------------------------------------------------------------
# Regexes
# ---------------------------------------------------------------------------

#: Matches ``<name> - Plano`` (case-insensitive, accent-tolerant via
#: :func:`plan_catalog.strip_accents`). Group 1 = ``<name>``.
_RE_PLANO_SUFFIX = re.compile(r"^(.*?)\s+-\s+plano\s*$", re.IGNORECASE)

#: Matches ``Nª Sessão XX`` where XX is the suffix (SC/IM/EV/anything).
#: Accepts feminine ordinal ``ª`` (U+00AA), masculine ordinal ``º`` (U+00BA),
#: and letter ``o`` (Cliente's source workbook has all three).
#: Optional ``- 2`` and ``-16X`` / ``-16x`` markers after the suffix.
#: Group 1 = suffix (uppercased).
_RE_SESSION = re.compile(
    r"^\d+\s*[ªºo]?\s*Sess[aã]o\s+([A-Za-z]+)(?:\s*-\s*\S+)?\s*$",
    re.IGNORECASE,
)

#: Matches ``Consulta ...`` (anything after the word).
_RE_CONSULTA = re.compile(r"^Consulta\s+.+$", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Row-level classification (one row → many fragments + observation)
# ---------------------------------------------------------------------------


@dataclass
class RowClassification:
    """Result of classifying every fragment in one Excel row.

    Attributes:
        fragment_results: One :class:`FragmentClassification` per fragment
            (in input order).
        observations: Free-text tags for the row, computed only when the
            row is *only* out-of-scope fragments. Examples:
            ``"avulsa"``, ``"consulta PROTOCOLO/PLANO sem preambulo"``,
            ``"pre/pos medico"``. Empty when the row has at least one
            in-scope fragment.
        in_scope_plan_item_ids: Union of all in-scope ``plan_item_ids``
            across the row's fragments (de-duped, order preserved).
    """

    fragment_results: list[FragmentClassification] = field(default_factory=list)
    observations: list[str] = field(default_factory=list)
    in_scope_plan_item_ids: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Fragment-level helpers (pure)
# ---------------------------------------------------------------------------


def _session_suffix(fragment: str) -> str | None:
    """Return uppercase suffix (``"SC"`` / ``"IM"`` / ``"EV"``) from a
    ``Nª Sessão XX`` fragment, or ``None`` if not a session fragment.
    """
    m = _RE_SESSION.match(fragment)
    return m.group(1).upper() if m else None


def _classify_one_fragment(fragment: str) -> FragmentClassification:
    """Classify a single fragment against rules 1–4 above.

    Returns a :class:`FragmentClassification` describing the outcome.

    Rule order matters: specific reasons (``avulsa``, ``pre_pos_medico``)
    must be checked before the generic ``Consulta ...`` rule, because
    ``"Consulta Nutróloga NOVA/AVULSA"`` matches the consulta regex but
    is more specifically tagged as ``avulsa``. See ``tests/test_excel_importer_classify.py``.
    """
    # Rule 1: <name> - Plano
    m_plano = _RE_PLANO_SUFFIX.match(fragment)
    if m_plano:
        suffix = m_plano.group(1).strip()
        hit = lookup_plan_item(suffix)
        if hit is not None:
            return FragmentClassification(
                fragment=fragment,
                plan_item_ids=[hit[0]],
            )
        return FragmentClassification(
            fragment=fragment,
            out_of_scope_reason="prefixo_desconhecido",
        )

    # Rule 2: Nª Sessão XX
    suf = _session_suffix(fragment)
    if suf is not None:
        pid = SESSION_SUFFIX_TO_ITEM.get(suf)
        if pid is not None:
            return FragmentClassification(
                fragment=fragment,
                plan_item_ids=[pid],
                session_attributions=[(pid, suf)],
            )
        return FragmentClassification(
            fragment=fragment,
            out_of_scope_reason="session_desconhecida",
        )

    # Rule 3: catch-all tags BEFORE the Consulta rule (specific wins).
    # "Consulta Nutróloga NOVA/AVULSA" is more specifically 'avulsa'.
    if "NOVA/AVULSA" in fragment or "AVULSA" in fragment:
        return FragmentClassification(
            fragment=fragment,
            out_of_scope_reason="avulsa",
        )
    if "Pre/Pos" in fragment or "Pre / Pos" in fragment:
        return FragmentClassification(
            fragment=fragment,
            out_of_scope_reason="pre_pos_medico",
        )

    # Rule 4: Consulta ... (handled at row level — needs preamble context).
    if _RE_CONSULTA.match(fragment):
        # Row-level pass decides in_scope vs out_of_scope based on preamble.
        # Here we return an unresolved classification; classify_row() will
        # upgrade it if the preamble is present.
        return FragmentClassification(
            fragment=fragment,
            out_of_scope_reason="consulta_sem_preambulo",
        )

    # Rule 5: anything else
    return FragmentClassification(
        fragment=fragment,
        out_of_scope_reason="outro",
    )


# ---------------------------------------------------------------------------
# Row-level classification (one Excel row)
# ---------------------------------------------------------------------------


def _has_acomp_preamble(fragments: list[str]) -> bool:
    """Return True if any fragment equals (accent-tolerant) the preamble."""
    needle = strip_accents(ACOMP_PREAMBLE.lower())
    return any(strip_accents(f.lower()) == needle for f in fragments)


def classify_fragments(fragments: list[str]) -> list[FragmentClassification]:
    """Classify a list of fragments from one Excel row.

    Returns one :class:`FragmentClassification` per fragment, in order.

    Public entry point. Use :func:`classify_row` if you also need the
    row-level observation tags (avulsa / pre/pos / sem-preambulo).
    """
    has_preamble = _has_acomp_preamble(fragments)
    results: list[FragmentClassification] = []
    for frag in fragments:
        cls = _classify_one_fragment(frag)
        # Upgrade consulta fragments if the preamble is on this row.
        if (
            has_preamble
            and _RE_CONSULTA.match(frag)
            and cls.out_of_scope_reason == "consulta_sem_preambulo"
        ):
            cls = FragmentClassification(
                fragment=frag,
                plan_item_ids=[ACOMP_ITEM_ID],
            )
        results.append(cls)
    return results


def classify_row(fragments: list[str]) -> RowClassification:
    """Classify all fragments of one Excel row + compute observation tags.

    Observations are produced **only** when the row has zero in-scope
    fragments — mixed rows (e.g. ``Injetáveis IM - Plano, 1ª Sessão EV``)
    are left without an observation, mirroring the legacy ``_normalize.py``
    behaviour at lines 159-168.

    The returned ``RowClassification.in_scope_plan_item_ids`` is the union
    of in-scope item IDs across the row (de-duped, first-seen order).
    """
    classifications = classify_fragments(fragments)
    in_scope: list[str] = []
    seen: set[str] = set()
    for c in classifications:
        for pid in c.plan_item_ids:
            if pid not in seen:
                seen.add(pid)
                in_scope.append(pid)

    observations: list[str] = []
    only_fora = not in_scope
    if only_fora and classifications:
        fora_frags = [c.fragment for c in classifications]
        if any("NOVA/AVULSA" in f for f in fora_frags):
            observations.append("avulsa")
        elif any("PROTOCOLO" in f for f in fora_frags):
            observations.append("consulta PROTOCOLO/PLANO sem preambulo")
        elif any("Pre/Pos" in f or "Pre / Pos" in f for f in fora_frags):
            observations.append("pre/pos medico")

    return RowClassification(
        fragment_results=classifications,
        observations=observations,
        in_scope_plan_item_ids=in_scope,
    )


# ---------------------------------------------------------------------------
# Counter helper (used by tests + observability)
# ---------------------------------------------------------------------------


def count_reasons(classifications: list[FragmentClassification]) -> Counter:
    """Count out-of-scope reasons across a list of classifications.

    In-scope fragments (those with ``out_of_scope_reason is None``) are
    not counted.
    """
    c: Counter = Counter()
    for cls in classifications:
        if cls.out_of_scope_reason is not None:
            c[cls.out_of_scope_reason] += 1
    return c


__all__ = [
    "RowClassification",
    "classify_fragments",
    "classify_row",
    "count_reasons",
]