"""Tests for ``src/excel_importer/plan_catalog`` (Fase 1).

Pin the canonical 5-item plan + session-suffix attribution + preamble
constants. These constants are **the** source of truth for the MVP plan
structure; if any of them change, downstream importer + tests need a
deliberate review (not a silent drift).
"""
from __future__ import annotations

import pytest

from src.excel_importer.plan_catalog import (
    ACOMP_ITEM_ID,
    ACOMP_PREAMBLE,
    PLAN_ITEMS,
    SESSION_SUFFIX_TO_ITEM,
    lookup_plan_item,
    plan_item_raw_name,
    plan_item_sessions_expected,
    strip_accents,
)


# ---------------------------------------------------------------------------
# Constants: canonical 5-item plan
# ---------------------------------------------------------------------------


def test_plan_items_has_exactly_five_rows() -> None:
    """The Cliente's MVP plan has 5 items. Pinned so accidental row
    additions get caught in CI."""
    assert len(PLAN_ITEMS) == 5


def test_plan_items_ids_match_laercio_canonical() -> None:
    """The plan_item_ids must be ``item_new_001``..``item_new_005``."""
    ids = [pid for pid, _, _ in PLAN_ITEMS]
    assert ids == [
        "item_new_001",
        "item_new_002",
        "item_new_003",
        "item_new_004",
        "item_new_005",
    ]


def test_plan_items_session_counts_sum_to_77() -> None:
    """Total expected sessions = 77 (32 + 6 + 16 + 16 + 7)."""
    total = sum(count for _, _, count in PLAN_ITEMS)
    assert total == 77


def test_plan_items_individual_counts_match_cliente_pdf() -> None:
    """Per-item counts are what the Cliente's PDF declares."""
    by_id = {pid: count for pid, _, count in PLAN_ITEMS}
    assert by_id["item_new_001"] == 32  # Tirzep + ativos
    assert by_id["item_new_002"] == 6   # Manipulados
    assert by_id["item_new_003"] == 16  # IM
    assert by_id["item_new_004"] == 16  # EV
    assert by_id["item_new_005"] == 7   # Acompanhamento


def test_plan_items_names_match_canonical() -> None:
    """Names match the canonical labels used in the PDF and Excel headers."""
    by_id = {pid: name for pid, name, _ in PLAN_ITEMS}
    assert by_id["item_new_001"].startswith("Medicamentos")
    assert "Tirzerp" in by_id["item_new_001"]
    assert by_id["item_new_002"] == "Medicamentos Manipulados"
    assert by_id["item_new_003"] == "Injetáveis IM"
    assert by_id["item_new_004"] == "Injetáveis EV"
    assert by_id["item_new_005"] == "Acompanhamento Profissional"


# ---------------------------------------------------------------------------
# plan_item_sessions_expected / plan_item_raw_name lookup
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "plan_item_id,expected",
    [
        ("item_new_001", 32),
        ("item_new_002", 6),
        ("item_new_003", 16),
        ("item_new_004", 16),
        ("item_new_005", 7),
    ],
)
def test_plan_item_sessions_expected_known_ids(plan_item_id: str, expected: int) -> None:
    """Known IDs resolve to their declared count."""
    assert plan_item_sessions_expected(plan_item_id) == expected


def test_plan_item_sessions_expected_unknown_id_returns_none() -> None:
    """Unknown IDs return None (no exception — caller decides)."""
    assert plan_item_sessions_expected("item_new_999") is None
    assert plan_item_sessions_expected("") is None


@pytest.mark.parametrize(
    "plan_item_id,expected_name",
    [
        ("item_new_001", "Medicamentos (Tirzerp + Ativos Emagrecimento)"),
        ("item_new_005", "Acompanhamento Profissional"),
    ],
)
def test_plan_item_raw_name_known_ids(plan_item_id: str, expected_name: str) -> None:
    """Known IDs resolve to their canonical raw_name."""
    assert plan_item_raw_name(plan_item_id) == expected_name


def test_plan_item_raw_name_unknown_id_returns_none() -> None:
    """Unknown IDs return None."""
    assert plan_item_raw_name("item_unknown") is None


# ---------------------------------------------------------------------------
# Session-suffix attribution (domain rule: SC → Tirzep)
# ---------------------------------------------------------------------------


def test_session_suffix_sc_maps_to_tirzep() -> None:
    """``SC`` → item_new_001 (Tirzep is administered subcutaneously).
    This is the Cliente's domain rule (2026-07-17).
    """
    assert SESSION_SUFFIX_TO_ITEM["SC"] == "item_new_001"


def test_session_suffix_im_maps_to_injetaveis_im() -> None:
    """``IM`` → item_new_003 (Injetáveis IM)."""
    assert SESSION_SUFFIX_TO_ITEM["IM"] == "item_new_003"


def test_session_suffix_ev_maps_to_injetaveis_ev() -> None:
    """``EV`` → item_new_004 (Injetáveis EV)."""
    assert SESSION_SUFFIX_TO_ITEM["EV"] == "item_new_004"


def test_session_suffix_map_has_exactly_three_entries() -> None:
    """Pinned: only SC/IM/EV are recognised session suffixes today."""
    assert set(SESSION_SUFFIX_TO_ITEM.keys()) == {"SC", "IM", "EV"}


# ---------------------------------------------------------------------------
# Acompanhamento preamble (domain rule)
# ---------------------------------------------------------------------------


def test_acomp_preamble_is_canonical_string() -> None:
    """The preamble must be exactly the canonical form (accent + dash)."""
    assert ACOMP_PREAMBLE == "Acompanhamento Profissional - Plano"


def test_acomp_item_id_is_item_new_005() -> None:
    """Acompanhamento Profissional lives at item_new_005."""
    assert ACOMP_ITEM_ID == "item_new_005"


# ---------------------------------------------------------------------------
# Helpers: strip_accents / lookup_plan_item
# ---------------------------------------------------------------------------


def test_strip_accents_removes_diacritics() -> None:
    """``Injetáveis`` → ``Injetaveis`` (NFKD fold)."""
    assert strip_accents("Injetáveis IM") == "Injetaveis IM"
    assert strip_accents("Acompanhamento Profissional") == "Acompanhamento Profissional"
    # Verify the canonical 5 strip to the expected keys.
    assert strip_accents("Injetáveis IM").lower() == "injetaveis im"
    assert strip_accents("Acompanhamento Profissional").lower() == "acompanhamento profissional"


def test_strip_accents_preserves_ascii() -> None:
    """Pure-ASCII strings are returned unchanged."""
    assert strip_accents("Injetaveis IM") == "Injetaveis IM"
    assert strip_accents("") == ""


def test_lookup_plan_item_with_diacritics() -> None:
    """``Injetáveis IM`` resolves to item_new_003 even with accents."""
    result = lookup_plan_item("Injetáveis IM")
    assert result is not None
    assert result[0] == "item_new_003"
    assert result[1] == "Injetáveis IM"


def test_lookup_plan_item_without_diacritics() -> None:
    """``Injetaveis IM`` (no accents) also resolves to item_new_003.

    The Cliente's Excel sometimes has accents, sometimes doesn't —
    accent-tolerant matching is the contract.
    """
    result = lookup_plan_item("Injetaveis IM")
    assert result is not None
    assert result[0] == "item_new_003"


def test_lookup_plan_item_is_case_insensitive() -> None:
    """``INJETÁVEIS IM`` resolves too (case-insensitive lookup)."""
    result = lookup_plan_item("INJETÁVEIS IM")
    assert result is not None
    assert result[0] == "item_new_003"


@pytest.mark.parametrize(
    "suffix,expected_pid",
    [
        ("Medicamentos (Tirzerp + Ativos Emagrecimento)", "item_new_001"),
        ("Medicamentos Manipulados", "item_new_002"),
        ("Injetáveis IM", "item_new_003"),
        ("Injetáveis EV", "item_new_004"),
        ("Acompanhamento Profissional", "item_new_005"),
    ],
)
def test_lookup_plan_item_all_five_suffixes(suffix: str, expected_pid: str) -> None:
    """All 5 canonical suffixes resolve to the correct plan_item_id."""
    result = lookup_plan_item(suffix)
    assert result is not None
    assert result[0] == expected_pid


def test_lookup_plan_item_unknown_suffix_returns_none() -> None:
    """``Foo Bar`` is not a canonical suffix → None."""
    assert lookup_plan_item("Foo Bar") is None


def test_lookup_plan_item_empty_returns_none() -> None:
    """Defensive: empty / whitespace suffix → None (not exception)."""
    assert lookup_plan_item("") is None
    assert lookup_plan_item("   ") is None


def test_lookup_plan_item_strips_surrounding_whitespace() -> None:
    """``  Injetáveis IM  `` is treated as ``Injetáveis IM``."""
    result = lookup_plan_item("  Injetáveis IM  ")
    assert result is not None
    assert result[0] == "item_new_003"