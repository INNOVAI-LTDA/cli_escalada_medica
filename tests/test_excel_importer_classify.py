"""Tests for ``src/excel_importer/classify`` (Fase 2).

Pure-function tests. No fixtures, no pandas, no openpyxl. Each test
targets a single rule from the Cliente's domain knowledge.

Coverage matrix:
- Rule 1: ``<name> - Plano`` suffix → plan_item_id (with/without accents,
  unknown suffix → fora)
- Rule 2: ``Nª Sessão XX`` → SC/IM/EV attribution (with ordinal
  variants, ``- 2`` and ``-16X`` suffixes, unknown suffix → fora)
- Rule 3: ``Consulta ...`` → Acompanhamento preamble rule
- Rule 4: catch-all (avulsa, pre/pos, etc.)
- Row-level: observation tags + in-scope union + mixed rows
"""
from __future__ import annotations

import pytest

from src.excel_importer.classify import (
    RowClassification,
    classify_fragments,
    classify_row,
    count_reasons,
)
from src.excel_importer.types import FragmentClassification


# ---------------------------------------------------------------------------
# Rule 1: - Plano suffix → plan_item_id
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fragment,expected_pid",
    [
        ("Medicamentos (Tirzerp + Ativos Emagrecimento) - Plano", "item_new_001"),
        ("Medicamentos Manipulados - Plano", "item_new_002"),
        ("Injetáveis IM - Plano", "item_new_003"),
        ("Injetáveis EV - Plano", "item_new_004"),
        ("Acompanhamento Profissional - Plano", "item_new_005"),
    ],
)
def test_classify_plano_suffix_resolves_to_canonical_item(
    fragment: str, expected_pid: str,
) -> None:
    """All 5 ``- Plano`` suffixes resolve to their plan_item_id."""
    results = classify_fragments([fragment])
    assert len(results) == 1
    assert results[0].out_of_scope_reason is None
    assert results[0].plan_item_ids == [expected_pid]


def test_classify_plano_suffix_without_accents() -> None:
    """``Injetaveis IM - Plano`` (no accents) still resolves to item_new_003.

    The Cliente's workbook sometimes has accents, sometimes doesn't.
    """
    results = classify_fragments(["Injetaveis IM - Plano"])
    assert results[0].plan_item_ids == ["item_new_003"]
    assert results[0].out_of_scope_reason is None


def test_classify_plano_unknown_suffix_is_out_of_scope() -> None:
    """``Foo Bar - Plano`` (not in catalog) → out-of-scope, prefixo_desconhecido."""
    results = classify_fragments(["Foo Bar - Plano"])
    assert results[0].plan_item_ids == []
    assert results[0].out_of_scope_reason == "prefixo_desconhecido"


# ---------------------------------------------------------------------------
# Rule 2: Nª Sessão XX → SC/IM/EV
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fragment,expected_suffix,expected_pid",
    [
        ("1ª Sessão SC", "SC", "item_new_001"),  # Tirzep via SC
        ("24ª Sessão SC", "SC", "item_new_001"),
        ("1ª Sessão IM", "IM", "item_new_003"),
        ("9ª Sessão IM - 16X", "IM", "item_new_003"),
        ("15ª Sessão IM - 16x", "IM", "item_new_003"),
        ("1ª Sessão EV", "EV", "item_new_004"),
        ("1ª Sessão EV - 2", "EV", "item_new_004"),
        ("8ª Sessão EV - 2", "EV", "item_new_004"),
    ],
)
def test_classify_session_fragment(
    fragment: str, expected_suffix: str, expected_pid: str,
) -> None:
    """Session fragments attribute to the right item; ordinals + dosage
    markers (- 2, -16X) are tolerated.
    """
    results = classify_fragments([fragment])
    assert len(results) == 1
    assert results[0].out_of_scope_reason is None
    assert results[0].plan_item_ids == [expected_pid]
    assert results[0].session_attributions == [(expected_pid, expected_suffix)]


def test_classify_session_ordinal_variants() -> None:
    """Different ordinal markers (ª/º/o) are all accepted.

    The Cliente's workbook has ``ª`` (feminine), ``º`` (masculine), and
    letter ``o`` interchangeably. All three should resolve.
    """
    for frag in ["1ª Sessão IM", "1º Sessão IM", "1o Sessão IM", "1 Sessão IM"]:
        results = classify_fragments([frag])
        assert results[0].plan_item_ids == ["item_new_003"], f"failed for {frag!r}"


def test_classify_session_unknown_suffix_is_out_of_scope() -> None:
    """``1ª Sessão XX`` (suffix not in {SC,IM,EV}) → out-of-scope,
    session_desconhecida.
    """
    results = classify_fragments(["1ª Sessão XX"])
    assert results[0].plan_item_ids == []
    assert results[0].out_of_scope_reason == "session_desconhecida"


def test_classify_session_records_attribution_pair() -> None:
    """``session_attributions`` carries (plan_item_id, suffix) for observability."""
    results = classify_fragments(["5ª Sessão SC"])
    assert results[0].session_attributions == [("item_new_001", "SC")]


# ---------------------------------------------------------------------------
# Rule 3: Consulta ... + preamble rule
# ---------------------------------------------------------------------------


def test_classify_consulta_without_preamble_is_out_of_scope() -> None:
    """``Consulta Nutróloga PROTOCOLO / PLANO`` alone (no preamble on
    the row) → out-of-scope, consulta_sem_preambulo.
    """
    results = classify_fragments(["Consulta Nutróloga PROTOCOLO / PLANO"])
    assert results[0].plan_item_ids == []
    assert results[0].out_of_scope_reason == "consulta_sem_preambulo"


def test_classify_consulta_with_preamble_resolves_to_acomp() -> None:
    """Same consulta fragment, but the row also contains the Acompanhamento
    preamble → upgrades to item_new_005 (Acompanhamento Profissional).
    """
    fragments = [
        "Acompanhamento Profissional - Plano",
        "Consulta Nutróloga PROTOCOLO / PLANO",
    ]
    results = classify_fragments(fragments)
    # The preamble itself resolves to item_new_005.
    assert results[0].plan_item_ids == ["item_new_005"]
    # The consulta gets upgraded because the preamble is present.
    assert results[1].plan_item_ids == ["item_new_005"]
    assert results[1].out_of_scope_reason is None


def test_classify_consulta_preamble_with_different_accent() -> None:
    """Preamble detection is accent-tolerant: ``Acompanhamento Profissional``
    with any accent variation still triggers the rule.
    """
    fragments = [
        "Acompanhamento Profissional - Plano",  # canonical
        "Consulta Nutricionista PROTOCOLO / PLANO",
    ]
    results = classify_fragments(fragments)
    assert results[1].plan_item_ids == ["item_new_005"]


def test_classify_consulta_case_insensitive_preamble() -> None:
    """Preamble detection is case-insensitive too."""
    fragments = [
        "ACOMPANHAMENTO PROFISSIONAL - PLANO",
        "Consulta Nutróloga PROTOCOLO / PLANO",
    ]
    results = classify_fragments(fragments)
    assert results[1].plan_item_ids == ["item_new_005"]


# ---------------------------------------------------------------------------
# Rule 4: catch-all (avulsa, pre_pos, other)
# ---------------------------------------------------------------------------


def test_classify_avulsa_is_tagged() -> None:
    """``Consulta Nutróloga NOVA/AVULSA`` → out-of-scope, avulsa."""
    results = classify_fragments(["Consulta Nutróloga NOVA/AVULSA"])
    assert results[0].plan_item_ids == []
    assert results[0].out_of_scope_reason == "avulsa"


def test_classify_pre_pos_medico_is_tagged() -> None:
    """``Consulta Nutricionista Pre/Pos Médico`` → out-of-scope, pre_pos_medico."""
    results = classify_fragments(["Consulta Nutricionista Pre/Pos Médico"])
    assert results[0].plan_item_ids == []
    assert results[0].out_of_scope_reason == "pre_pos_medico"


def test_classify_unknown_fragment_is_outro() -> None:
    """Anything that doesn't match rules 1–3 and isn't a known tag → outro."""
    results = classify_fragments(["Some Random Text"])
    assert results[0].out_of_scope_reason == "outro"


# ---------------------------------------------------------------------------
# Empty / defensive inputs
# ---------------------------------------------------------------------------


def test_classify_empty_list_returns_empty() -> None:
    """Empty input → empty output (no exception)."""
    assert classify_fragments([]) == []


def test_classify_preserves_input_order() -> None:
    """Output fragments are in the same order as input."""
    fragments = [
        "Injetáveis IM - Plano",
        "1ª Sessão EV",
        "Consulta Nutróloga NOVA/AVULSA",
    ]
    results = classify_fragments(fragments)
    assert [r.fragment for r in results] == fragments


# ---------------------------------------------------------------------------
# Row-level: observation tags + in-scope union
# ---------------------------------------------------------------------------


def test_classify_row_mixed_in_scope_and_out_of_scope() -> None:
    """A row with one in-scope fragment + one out-of-scope fragment has
    no observation tag (mirrors legacy _normalize.py behaviour).
    """
    row = classify_row([
        "Injetáveis IM - Plano",  # in-scope
        "Consulta Nutróloga NOVA/AVULSA",  # out-of-scope
    ])
    assert row.observations == []
    assert row.in_scope_plan_item_ids == ["item_new_003"]


def test_classify_row_only_avulsa_gets_avulsa_tag() -> None:
    """Row with only NOVA/AVULSA → observation 'avulsa'."""
    row = classify_row(["Consulta Nutróloga NOVA/AVULSA"])
    assert row.observations == ["avulsa"]


def test_classify_row_only_protocolo_sem_preambulo() -> None:
    """Row with only PROTOCOLO/PLANO consulta (no preamble) →
    observation 'consulta PROTOCOLO/PLANO sem preambulo'.
    """
    row = classify_row(["Consulta Nutróloga PROTOCOLO / PLANO"])
    assert row.observations == ["consulta PROTOCOLO/PLANO sem preambulo"]


def test_classify_row_only_pre_pos_medico() -> None:
    """Row with only Pre/Pos consulta → observation 'pre/pos medico'."""
    row = classify_row(["Consulta Nutricionista Pre/Pos Médico"])
    assert row.observations == ["pre/pos medico"]


def test_classify_row_in_scope_union_dedupes() -> None:
    """Two fragments mapping to the same item → union is 1 entry, not 2."""
    row = classify_row([
        "Injetáveis IM - Plano",  # → item_new_003
        "1ª Sessão IM",           # → item_new_003
    ])
    assert row.in_scope_plan_item_ids == ["item_new_003"]


def test_classify_row_in_scope_union_multiple_items() -> None:
    """Multiple in-scope fragments across items → union preserves first-seen order."""
    row = classify_row([
        "Injetáveis IM - Plano",  # item_new_003
        "Injetáveis EV - Plano",  # item_new_004
        "1ª Sessão SC",           # item_new_001
    ])
    assert row.in_scope_plan_item_ids == ["item_new_003", "item_new_004", "item_new_001"]


def test_classify_row_laercio_real_visit() -> None:
    """Sanity check on the r04 row from the Laercio workbook (13/11/2025):
    7 fragments; 3 are ``- Plano`` declarations, 4 are session fragments.
    Union = item_new_001 + item_new_003 + item_new_004. No observation.
    """
    fragments = [
        "Medicamentos (Tirzerp + Ativos Emagrecimento) - Plano",
        "Injetáveis IM - Plano",
        "Injetáveis EV - Plano",
        "1ª Sessão EV",
        "1ª Sessão EV - 2",
        "1ª Sessão IM",
        "1ª Sessão SC",
    ]
    row = classify_row(fragments)
    assert set(row.in_scope_plan_item_ids) == {
        "item_new_001", "item_new_003", "item_new_004",
    }
    assert row.observations == []
    assert all(r.out_of_scope_reason is None for r in row.fragment_results)


# ---------------------------------------------------------------------------
# count_reasons helper
# ---------------------------------------------------------------------------


def test_count_reasons_counts_only_out_of_scope() -> None:
    """In-scope fragments are not counted."""
    classifications = classify_fragments([
        "Injetáveis IM - Plano",  # in-scope
        "Consulta Nutróloga NOVA/AVULSA",  # avulsa
        "Consulta Nutricionista Pre/Pos Médico",  # pre_pos_medico
    ])
    counts = count_reasons(classifications)
    assert counts == {"avulsa": 1, "pre_pos_medico": 1}


def test_count_reasons_empty_input() -> None:
    """Empty input → empty Counter."""
    assert dict(count_reasons([])) == {}