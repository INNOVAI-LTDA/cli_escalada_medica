"""Tests for ``src/components/expected_appointments_table`` (Fase 3.6).

The renderer is a pure function that takes a filtered
``expected_appointments`` DataFrame and returns an HTML fragment.
Tests pin the contract:

- Empty / None DataFrame -> empty-state HTML (no table).
- Sorted ascending by ``expected_date`` (NaT last).
- 7 columns: # | Item | Data prevista | Item do plano | Sessão | Data real | Status.
- Status pill class maps expected literals (atendido / planned / etc.).
- Date format: ``dd/mm/yyyy`` (PT-BR), ``"-"`` for missing.
- Footer summary counts attended / pending correctly.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from src.components.expected_appointments_table import (
    _format_date,
    _or_dash,
    _status_pill_class,
    render_expected_appointments_table,
)


def _make_expected_df() -> pd.DataFrame:
    """Sample of expected_appointments rows for 2 items of one plan."""
    return pd.DataFrame(
        [
            {
                "expected_appointment_id": "ea_new_001",
                "patient_id": "pat_new_001",
                "plan_id": "plan_new_001",
                "plan_item_id": "item_new_001",
                "session_index": 1,
                "expected_date": pd.Timestamp("2026-07-08"),
                "actual_date": pd.NaT,
                "status": "planned",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            },
            {
                "expected_appointment_id": "ea_new_002",
                "patient_id": "pat_new_001",
                "plan_id": "plan_new_001",
                "plan_item_id": "item_new_001",
                "session_index": 2,
                "expected_date": pd.Timestamp("2026-07-15"),
                "actual_date": pd.NaT,
                "status": "agendado",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            },
            {
                "expected_appointment_id": "ea_new_003",
                "patient_id": "pat_new_001",
                "plan_id": "plan_new_001",
                "plan_item_id": "item_new_002",
                "session_index": 1,
                "expected_date": pd.Timestamp("2026-07-10"),
                "actual_date": pd.Timestamp("2026-07-10"),
                "status": "atendido",
                "last_actual_date": pd.Timestamp("2026-07-10"),
                "source": "pdf_wizard",
            },
            {
                "expected_appointment_id": "ea_new_004",
                "patient_id": "pat_new_001",
                "plan_id": "plan_new_001",
                "plan_item_id": "item_new_002",
                "session_index": 2,
                "expected_date": pd.NaT,
                "actual_date": pd.NaT,
                "status": "cancelado",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            },
        ]
    )


def test_empty_dataframe_returns_empty_state() -> None:
    """No rows -> empty-state HTML, no <table>."""
    html_out = render_expected_appointments_table(pd.DataFrame())
    assert "<table" not in html_out
    assert "Nenhuma sessão prevista" in html_out


def test_none_returns_empty_state() -> None:
    """None input is treated as empty (defensive)."""
    html_out = render_expected_appointments_table(None)  # type: ignore[arg-type]
    assert "<table" not in html_out
    assert "Nenhuma sessão prevista" in html_out


def test_renders_seven_columns() -> None:
    """Header has exactly 7 columns."""
    import re
    html_out = render_expected_appointments_table(_make_expected_df())
    # Count <th> in thead: each header is ``<th>label</th>`` or
    # ``<th class="num">label</th>`` — regex captures both forms.
    th_matches = re.findall(r"<th(?:\s[^>]*)?>", html_out)
    assert len(th_matches) == 7, f"expected 7 <th>, got {len(th_matches)}"
    # Spot-check each header label
    for label in ("#", "Item", "Data prevista", "Item do plano", "Sessão", "Data real", "Status"):
        assert label in html_out, f"missing header: {label}"


def test_rows_sorted_ascending_by_expected_date() -> None:
    """Dates in ascending order; NaT last."""
    html_out = render_expected_appointments_table(_make_expected_df())
    # Each row carries a data-ea-id attribute holding the id; we
    # use those to assert order. Expected: 001 (07-08) < 003 (07-10)
    # < 002 (07-15) < 004 (NaT -> last).
    pos_001 = html_out.find('data-ea-id="ea_new_001"')
    pos_003 = html_out.find('data-ea-id="ea_new_003"')
    pos_002 = html_out.find('data-ea-id="ea_new_002"')
    pos_004 = html_out.find('data-ea-id="ea_new_004"')
    assert -1 < pos_001 < pos_003 < pos_002 < pos_004, (
        f"order wrong: 001={pos_001} 003={pos_003} 002={pos_002} 004={pos_004}"
    )


def test_status_pill_class_mapping() -> None:
    """Status literals map to expected CSS classes."""
    assert _status_pill_class("atendido") == "is-done"
    assert _status_pill_class("confirmado") == "is-active"
    assert _status_pill_class("planned") == "is-pending"
    assert _status_pill_class("agendado") == "is-pending"
    assert _status_pill_class("atrasado") == "is-pending"
    assert _status_pill_class("reagendado") == "is-pending"
    assert _status_pill_class("pendente") == "is-pending"
    assert _status_pill_class("cancelado") == "is-neutral"
    assert _status_pill_class("") == "is-neutral"
    assert _status_pill_class(None) == "is-neutral"  # type: ignore[arg-type]


def test_status_pill_is_case_insensitive() -> None:
    """'ATENDIDO' / 'Atendido' both map to is-done."""
    assert _status_pill_class("ATENDIDO") == "is-done"
    assert _status_pill_class("Atendido") == "is-done"


def test_format_date_pd_timestamp() -> None:
    """pd.Timestamp renders as dd/mm/yyyy."""
    assert _format_date(pd.Timestamp("2026-07-08")) == "08/07/2026"


def test_format_date_iso_strings() -> None:
    """ISO date and datetime strings render as dd/mm/yyyy."""
    assert _format_date("2026-07-08") == "08/07/2026"
    assert _format_date("2026-07-08 14:30:00") == "08/07/2026"
    assert _format_date("2026-07-08T14:30:00") == "08/07/2026"


def test_format_date_missing() -> None:
    """None / NaT / empty -> '-'."""
    assert _format_date(None) == "-"
    assert _format_date(pd.NaT) == "-"
    assert _format_date("") == "-"
    assert _format_date("   ") == "-"


def test_format_date_datetime_object() -> None:
    """datetime.date / datetime.datetime render via strftime."""
    assert _format_date(dt.date(2026, 7, 8)) == "08/07/2026"
    assert _format_date(dt.datetime(2026, 7, 8, 14, 30)) == "08/07/2026"


def test_or_dash_missing() -> None:
    """None / NaT / empty string -> '-'."""
    assert _or_dash(None) == "-"
    assert _or_dash(pd.NaT) == "-"
    assert _or_dash("") == "-"
    assert _or_dash("   ") == "-"
    assert _or_dash(float("nan")) == "-"


def test_or_dash_present() -> None:
    """Present values render as-is (stripped)."""
    assert _or_dash("hello") == "hello"
    assert _or_dash("  trim me  ") == "trim me"
    assert _or_dash(42) == "42"


def test_footer_summary_counts_attended_and_pending() -> None:
    """Footer shows total / attended / pending counts correctly."""
    html_out = render_expected_appointments_table(_make_expected_df())
    # 4 rows total: 1 atendido + 1 cancelado + 2 pendentes
    # (planned + agendado). ``cancelado`` is excluded from the
    # pending count (operator already knows it's dropped).
    assert "4 sessões previstas" in html_out
    assert "1 atendidas" in html_out
    assert "2 pendentes" in html_out


def test_item_label_lookup_overrides_raw_name() -> None:
    """When ``item_label_lookup`` is provided, label resolves to mapped name."""
    html_out = render_expected_appointments_table(
        _make_expected_df(),
        item_label_lookup={
            "item_new_001": "MORPHEUS (canonical)",
            "item_new_002": "BOTOX (canonical)",
        },
    )
    assert "MORPHEUS (canonical)" in html_out
    assert "BOTOX (canonical)" in html_out


def test_item_label_lookup_partial_falls_back_to_raw_name() -> None:
    """If lookup doesn't cover a plan_item_id, fall back to raw_item_name."""
    df = _make_expected_df().copy()
    df["raw_item_name"] = "Aplicacao Morpheus"  # not present in original df
    df["plan_item_id"] = "item_new_999"  # not in lookup
    html_out = render_expected_appointments_table(
        df,
        item_label_lookup={"item_new_001": "MORPHEUS (canonical)"},
    )
    assert "Aplicacao Morpheus" in html_out


def test_plan_item_label_fallback_column() -> None:
    """``plan_item_label_fallback`` controls which column is used."""
    df = _make_expected_df().copy()
    df["canonical_name"] = "MORPHEUS-3D (canon)"
    df["raw_item_name"] = "morpheus (raw)"
    html_out = render_expected_appointments_table(
        df,
        plan_item_label_fallback="canonical_name",
    )
    # canonical_name column wins over raw_item_name
    assert "MORPHEUS-3D (canon)" in html_out


def test_html_escapes_special_characters() -> None:
    """User input is HTML-escaped to prevent XSS."""
    df = pd.DataFrame(
        [
            {
                "expected_appointment_id": "ea_new_001",
                "patient_id": "pat_x",
                "plan_id": "plan_x",
                "plan_item_id": "item_x",
                "session_index": 1,
                "expected_date": pd.Timestamp("2026-07-08"),
                "actual_date": pd.NaT,
                "status": "<script>alert('xss')</script>",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            }
        ]
    )
    html_out = render_expected_appointments_table(df)
    assert "<script>alert" not in html_out
    assert "&lt;script&gt;" in html_out


def test_pure_function_no_streamlit_dependency() -> None:
    """Renderer imports no Streamlit — usable in plain pytest."""
    import sys
    # Make sure streamlit isn't pulled in by importing the module
    from src.components import expected_appointments_table as mod
    src = open(mod.__file__).read()
    assert "import streamlit" not in src
    assert "from streamlit" not in src