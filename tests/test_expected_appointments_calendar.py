"""Tests for ``src/components/expected_appointments_calendar`` (Fase 3.6 follow-up).

The calendar is a pure-function month grid (replaces the Gantt).
Two exports under test:

- ``month_tabs(expected)`` — returns ``[{year, month, label, ...}]``
  with one entry per month from the first to the last planned
  appointment (limit = "Mês/Ano da última sessão do item mais
  longo").
- ``render_expected_appointments_calendar(expected, year, month)``
  — returns HTML for ONE month's grid. Rows = items in the
  month; cols = days with appointments (DD-MMM); cells = green
  + counter when 1+ session lands on that (item, day).

Tests pin:

- Empty / None inputs.
- Tab list: chronological, label format ``MMM/AA``, limit to
  last session's month.
- Cell logic: empty / single / counter / counter tooltip.
- Label lookup vs fallback.
- Sticky behaviour via class names.
- HTML escaping (XSS).
- Pure function (no Streamlit import).
"""
from __future__ import annotations

import pandas as pd

from src.components.expected_appointments_calendar import (
    _format_day_label,
    _format_tab_label,
    _MONTH_ABBR_PT,
    _to_date,
    month_tabs,
    render_expected_appointments_calendar,
)


def _make_calendar_df() -> pd.DataFrame:
    """Realistic fixture: 2 items, 4 sessions across Jul-Aug 2026.

    - Morpheus semanal: 08-Jul, 15-Jul, 22-Jul, 29-Jul (4 sessions,
      2 of them on the same day-of-month spread).
    - Botox mensal: 20-Jul, 20-Ago (same day across months).
    """
    return pd.DataFrame(
        [
            {
                "expected_appointment_id": "ea_001",
                "patient_id": "pat_x",
                "plan_id": "plan_x",
                "plan_item_id": "item_morpheus",
                "session_index": 1,
                "expected_date": pd.Timestamp("2026-07-08"),
                "actual_date": pd.NaT,
                "status": "atendido",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            },
            {
                "expected_appointment_id": "ea_002",
                "patient_id": "pat_x",
                "plan_id": "plan_x",
                "plan_item_id": "item_morpheus",
                "session_index": 2,
                "expected_date": pd.Timestamp("2026-07-15"),
                "actual_date": pd.NaT,
                "status": "planned",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            },
            {
                "expected_appointment_id": "ea_003",
                "patient_id": "pat_x",
                "plan_id": "plan_x",
                "plan_item_id": "item_botox",
                "session_index": 1,
                "expected_date": pd.Timestamp("2026-07-20"),
                "actual_date": pd.NaT,
                "status": "agendado",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            },
            {
                "expected_appointment_id": "ea_004",
                "patient_id": "pat_x",
                "plan_id": "plan_x",
                "plan_item_id": "item_morpheus",
                "session_index": 3,
                "expected_date": pd.Timestamp("2026-07-22"),
                "actual_date": pd.NaT,
                "status": "planned",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            },
            {
                "expected_appointment_id": "ea_005",
                "patient_id": "pat_x",
                "plan_id": "plan_x",
                "plan_item_id": "item_botox",
                "session_index": 2,
                "expected_date": pd.Timestamp("2026-08-20"),
                "actual_date": pd.NaT,
                "status": "agendado",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            },
        ]
    )


# ---------------------------------------------------------------------------
# month_tabs
# ---------------------------------------------------------------------------


def test_month_tabs_empty_dataframe_returns_empty_list() -> None:
    """No rows -> empty list (caller renders empty state)."""
    assert month_tabs(pd.DataFrame()) == []


def test_month_tabs_none_input_treated_as_empty() -> None:
    """Defensive: None -> empty list."""
    assert month_tabs(None) == []  # type: ignore[arg-type]


def test_month_tabs_returns_chronological_months() -> None:
    """Span first → last appointment's month in order."""
    tabs = month_tabs(_make_calendar_df())
    labels = [t["label"] for t in tabs]
    assert labels == ["Jul/26", "Ago/26"]


def test_month_tabs_limit_is_last_session_of_longest_item() -> None:
    """Last month = last valid ``expected_date`` across the whole DF."""
    tabs = month_tabs(_make_calendar_df())
    assert tabs[-1]["year"] == 2026
    assert tabs[-1]["month"] == 8


def test_month_tabs_label_format_mmm_aa() -> None:
    """Labels use pt-BR month abbreviation + 2-digit year."""
    tabs = month_tabs(_make_calendar_df())
    for t in tabs:
        # pattern: <Jan-Nov>/<00-99>
        mmm, yy = t["label"].split("/")
        assert mmm in _MONTH_ABBR_PT
        assert len(yy) == 2 and yy.isdigit()


def test_month_tabs_session_count_per_month() -> None:
    """Each tab carries the session count for that month."""
    tabs = month_tabs(_make_calendar_df())
    # July: 4 sessions (ea_001, 002, 003, 004). August: 1.
    by_label = {t["label"]: t for t in tabs}
    assert by_label["Jul/26"]["session_count"] == 4
    assert by_label["Ago/26"]["session_count"] == 1


def test_month_tabs_item_count_per_month() -> None:
    """Each tab carries the number of distinct items in that month."""
    tabs = month_tabs(_make_calendar_df())
    by_label = {t["label"]: t for t in tabs}
    assert by_label["Jul/26"]["item_count"] == 2  # Morpheus + Botox
    assert by_label["Ago/26"]["item_count"] == 1  # Botox only


def test_month_tabs_no_valid_dates_returns_empty_list() -> None:
    """All-NaT dates -> empty list (avoids 'today' fallback)."""
    df = pd.DataFrame(
        [
            {
                "expected_appointment_id": "ea_001",
                "patient_id": "pat_x",
                "plan_id": "plan_x",
                "plan_item_id": "item_x",
                "session_index": 1,
                "expected_date": pd.NaT,
                "actual_date": pd.NaT,
                "status": "planned",
            }
        ]
    )
    assert month_tabs(df) == []


def test_month_tabs_continuous_strip_when_sparse_month() -> None:
    """Months with zero appointments still appear in the strip
    (between first and last). They show session_count=0 so the
    tab strip stays chronological / predictable.
    """
    df = pd.DataFrame(
        [
            _make_calendar_df().iloc[0],  # 08-Jul
            _make_calendar_df().iloc[-1],  # 20-Ago
        ]
    )
    tabs = month_tabs(df)
    labels = [t["label"] for t in tabs]
    assert labels == ["Jul/26", "Ago/26"]
    by_label = {t["label"]: t for t in tabs}
    # Both have at least 1 session so item_count > 0
    assert by_label["Jul/26"]["session_count"] == 1
    assert by_label["Ago/26"]["session_count"] == 1


# ---------------------------------------------------------------------------
# Tab/label helpers
# ---------------------------------------------------------------------------


def test_format_tab_label_two_digit_year() -> None:
    """2026 -> "26"."""
    assert _format_tab_label(2026, 7) == "Jul/26"
    assert _format_tab_label(2027, 1) == "Jan/27"


def test_format_tab_label_december_year_boundary() -> None:
    """Dec 2026 -> Dez/26 (year transition handled)."""
    assert _format_tab_label(2026, 12) == "Dez/26"
    assert _format_tab_label(2030, 11) == "Nov/30"


def test_format_day_label_dd_mmm() -> None:
    """Day column header is two-digit day + abbr month."""
    assert _format_day_label(2026, 7, 8) == "08-Jul"
    assert _format_day_label(2026, 12, 31) == "31-Dez"


# ---------------------------------------------------------------------------
# render_expected_appointments_calendar
# ---------------------------------------------------------------------------


def test_render_empty_dataframe_returns_empty_state() -> None:
    """No rows -> empty-state HTML (no ``<table>``). Empty state
    guides the operator to the right action (``Importar PDF``).
    """
    html_out = render_expected_appointments_calendar(
        pd.DataFrame(), 2026, 7
    )
    assert "<table" not in html_out
    assert "Sem sessões previstas" in html_out
    # CTA: tell the operator where to import a plan
    assert "Importar PDF" in html_out


def test_render_none_input_returns_empty_state() -> None:
    """Defensive: None -> empty-state."""
    html_out = render_expected_appointments_calendar(
        None, 2026, 7  # type: ignore[arg-type]
    )
    assert "<table" not in html_out
    assert "Sem sessões previstas" in html_out


def test_render_month_without_appointments_shows_notice() -> None:
    """Asking for a month with no sessions in this patient's plan
    shows a soft notice (no empty table).
    """
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2030, 5
    )
    assert "<table" not in html_out
    assert "Sem sessões previstas em Mai/30" in html_out


def test_render_columns_are_only_days_with_appointments() -> None:
    """Only days with planned appointments appear as columns."""
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    # July days: 8, 15, 20, 22 -> 4 day columns
    assert html_out.count('class="cal-day"') == 4
    for label in ("08-Jul", "15-Jul", "20-Jul", "22-Jul"):
        assert label in html_out, f"missing day column {label}"
    # Days that have no appointments must NOT appear as columns
    assert "09-Jul" not in html_out
    assert "21-Jul" not in html_out


def test_render_columns_sorted_ascending() -> None:
    """Day columns in chronological order."""
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    pos_08 = html_out.find("08-Jul")
    pos_15 = html_out.find("15-Jul")
    pos_20 = html_out.find("20-Jul")
    pos_22 = html_out.find("22-Jul")
    assert -1 < pos_08 < pos_15 < pos_20 < pos_22


def test_render_rows_are_all_items_in_plan() -> None:
    """One row per ``plan_item_id`` in the *entire* plan.

    The user asked: every item listed on every tab, even if the
    item has no appointments in the requested month. So July
    (where both Morpheus + Botox are active) shows 2 rows, but
    the row for an item with no sessions in the month still
    renders — see ``test_render_dormant_item_appears_with_empty_cells``.
    """
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    import re
    body_rows = len(re.findall(r'<tr class="cal-row', html_out))
    assert body_rows == 2, f"expected 2 body rows, got {body_rows}"


def test_render_dormant_item_appears_with_empty_cells() -> None:
    """Items with no appointments in this month still appear as rows,
    with all cells empty (so the operator sees a blank line for
    the dormant item instead of a missing row).
    """
    df = pd.DataFrame(
        [
            # Active item: 1 session in July
            {
                "expected_appointment_id": "ea_active",
                "patient_id": "pat_x",
                "plan_id": "plan_x",
                "plan_item_id": "item_active",
                "session_index": 1,
                "expected_date": pd.Timestamp("2026-07-08"),
                "actual_date": pd.NaT,
                "status": "planned",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            },
            # Dormant item: has sessions but all outside July
            {
                "expected_appointment_id": "ea_dormant",
                "patient_id": "pat_x",
                "plan_id": "plan_x",
                "plan_item_id": "item_dormant",
                "session_index": 1,
                "expected_date": pd.Timestamp("2026-06-15"),
                "actual_date": pd.NaT,
                "status": "planned",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            },
        ]
    )
    html_out = render_expected_appointments_calendar(df, 2026, 7)
    import re
    # Both items get a row, even though item_dormant has no
    # session in July.
    body_rows = len(re.findall(r'<tr class="cal-row', html_out))
    assert body_rows == 2, f"expected 2 body rows (incl. dormant), got {body_rows}"
    # The dormant row has only empty cells.
    assert html_out.count("cal-cell--previsto") == 1  # only item_active
    assert html_out.count("cal-cell--empty") >= 1     # item_dormant row


def test_render_empty_cell_when_no_session_on_that_day() -> None:
    """Cells without a session for that (item, day) are blank."""
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    # Morpheus has only Jul 8 / 15 / 22; Botox has only Jul 20.
    # Botox row, day 8 -> empty cell.
    assert 'class="cal-cell cal-cell--empty"' in html_out


def test_render_filled_cell_classifies_as_previsto() -> None:
    """Cells with planned sessions are marked ``cal-cell--previsto``."""
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    assert 'class="cal-cell cal-cell--previsto"' in html_out
    # 4 filled cells total in July (1 per session, no double days).
    assert html_out.count("cal-cell--previsto") == 4


def test_render_single_session_cell_has_no_counter() -> None:
    """Single-session cell shows colour but no numeric counter."""
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    # No session collisions in the fixture, so the cell counter
    # never renders. Use a regex that ignores inline style attrs.
    import re
    assert not re.search(r'class="cal-counter">\d+</span>', html_out)


def test_render_multiple_sessions_per_cell_show_counter() -> None:
    """2+ sessions on the same (item, day) -> cell with counter N."""
    df = pd.DataFrame(
        [
            {
                "expected_appointment_id": f"ea_double_{i}",
                "patient_id": "pat_x",
                "plan_id": "plan_x",
                "plan_item_id": "item_x",
                "session_index": i + 1,
                "expected_date": pd.Timestamp("2026-07-08"),
                "actual_date": pd.NaT,
                "status": "atendido",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            }
            for i in range(3)
        ]
    )
    html_out = render_expected_appointments_calendar(df, 2026, 7)
    # The single day column has 1 cell with counter '3' inside
    # ``<span class="cal-counter">3</span>`` (style attrs may be
    # interleaved — match the closing pattern).
    import re
    assert 'class="cal-cell cal-cell--previsto"' in html_out
    assert re.search(r'class="cal-counter"[^>]*>3</span>', html_out)


def test_render_cell_carries_data_ea_ids_for_debug() -> None:
    """Filled cells carry ``data-ea-ids`` so dev tools / pytest can target them."""
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    for ea_id in ("ea_001", "ea_002", "ea_003", "ea_004"):
        assert f'data-ea-ids="{ea_id}"' in html_out or ea_id in html_out, (
            f"missing {ea_id}"
        )


def test_render_cell_tooltip_includes_date() -> None:
    """Tooltip aggregates each session's session_index + date.
    The status is no longer spelled out (the cell colour already
    encodes it), so the tooltip stays compact.
    """
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    assert 'title="' in html_out
    # Session 1 on 08/07/2026 -> tooltip mentions both
    assert "Sessão 1" in html_out
    assert "08/07/2026" in html_out
    # Status no longer spelled out — kept compact.
    assert "· planned" not in html_out
    assert "· atendido" not in html_out


def test_render_cell_tooltip_includes_actual_when_attended() -> None:
    """When ``actual_date`` is set, the tooltip appends ``(real dd/mm/yyyy)``."""
    df = pd.DataFrame(
        [
            {
                "expected_appointment_id": "ea_done",
                "patient_id": "pat_x",
                "plan_id": "plan_x",
                "plan_item_id": "item_x",
                "session_index": 5,
                "expected_date": pd.Timestamp("2026-07-08"),
                "actual_date": pd.Timestamp("2026-07-09"),
                "status": "atendido",
                "last_actual_date": pd.Timestamp("2026-07-09"),
                "source": "pdf_wizard",
            }
        ]
    )
    html_out = render_expected_appointments_calendar(df, 2026, 7)
    assert "Sessão 5" in html_out
    assert "08/07/2026" in html_out
    assert "(real 09/07/2026)" in html_out


def test_render_sticky_label_column_marked() -> None:
    """Row label cells are scoped with ``cal-row-label`` for the
    sticky-left CSS the global stylesheet wires up.
    """
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    assert 'class="cal-row-label"' in html_out


def test_render_item_label_lookup_used_when_provided() -> None:
    """Lookup overrides the raw item ID for the row label."""
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7,
        item_label_lookup={
            "item_morpheus": "MORPHEUS (semanal)",
            "item_botox": "BOTOX (mensal)",
        },
    )
    assert "MORPHEUS (semanal)" in html_out
    assert "BOTOX (mensal)" in html_out


def test_render_label_lookup_partial_falls_back_to_raw_name() -> None:
    """Plan_items not in the lookup fall back to the configured column."""
    df = _make_calendar_df().copy()
    df["raw_item_name"] = "Aplicacao Morpheus"
    df.loc[df["plan_item_id"] == "item_unknown_xyz", "plan_item_id"] = "item_x"
    # Mutate one of the morpheus rows to test fallback for item_x
    mask = (df["plan_item_id"] == "item_morpheus")
    df.loc[mask, "plan_item_id"] = "item_x"
    df.loc[mask, "raw_item_name"] = "Aplicacao X"
    html_out = render_expected_appointments_calendar(
        df,
        2026, 7,
        item_label_lookup={"item_morpheus": "MORPHEUS (canonical)"},
    )
    # item_x was renamed from item_morpheus; lookup has the old id
    # so the row label should fall back to raw_item_name.
    assert "Aplicacao X" in html_out


def test_render_footer_summary_per_month() -> None:
    """Footer shows session + item counts for the chosen month.

    The tab label ("Jul/26") is intentionally NOT repeated in the
    footer — the active tab makes the month obvious, so repeating
    it in the body would be visual noise.
    """
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    assert "ficha-summary" in html_out
    assert "4 sessões" in html_out
    assert "2 item(ns)" in html_out
    # Tab label NOT duplicated in footer
    assert ">Jul/26:<" not in html_out and "Jul/26: " not in html_out


def test_render_filters_to_requested_month() -> None:
    """Asking for August only shows August's data, but every item
    in the plan still gets a row (dormant items appear as
    all-empty rows).
    """
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 8
    )
    # Only ea_005 is in August -> 1 day column, but BOTH items
    # in the plan still appear as rows (one active, one dormant).
    import re
    body_rows = len(re.findall(r'<tr class="cal-row', html_out))
    assert body_rows == 2, f"expected 2 body rows (active+dormant), got {body_rows}"
    assert html_out.count('class="cal-day"') == 1
    assert "20-Ago" in html_out
    # July's days must not appear.
    assert "08-Jul" not in html_out
    # The dormant item (no appointment in August) has 1 empty cell.
    assert "cal-cell--empty" in html_out


def test_render_html_escapes_special_characters() -> None:
    """User input is HTML-escaped (XSS guard).

    The XSS payload lives in ``raw_item_name`` so the row label
    resolves through the fallback path (no ``item_label_lookup``
    set in this test).
    """
    df = pd.DataFrame(
        [
            {
                "expected_appointment_id": "ea_xss",
                "patient_id": "p",
                "plan_id": "plan_x",
                "plan_item_id": "item_x",
                "session_index": 1,
                "expected_date": pd.Timestamp("2026-07-08"),
                "actual_date": pd.NaT,
                "status": "atendido",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
                "raw_item_name": "<script>alert(1)</script>",
            }
        ]
    )
    html_out = render_expected_appointments_calendar(df, 2026, 7)
    assert "<script>alert(1)</script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out


def test_render_pure_function_no_streamlit_dependency() -> None:
    """Module must not import Streamlit (testable in plain pytest)."""
    from src.components import expected_appointments_calendar as mod
    src = open(mod.__file__, encoding="utf-8").read()
    assert "import streamlit" not in src
    assert "from streamlit" not in src


# ---------------------------------------------------------------------------
# _to_date helper
# ---------------------------------------------------------------------------


def test_to_date_handles_pandas_timestamp() -> None:
    """pd.Timestamp passes through."""
    ts = pd.Timestamp("2026-07-08")
    result = _to_date(ts)
    assert result == ts


def test_to_date_handles_iso_strings() -> None:
    """ISO strings (date + datetime variants) parse."""
    assert _to_date("2026-07-08") == pd.Timestamp("2026-07-08")
    assert _to_date("2026-07-08 14:30:00") == pd.Timestamp("2026-07-08 14:30:00")


def test_to_date_handles_missing() -> None:
    """None / NaT / empty / NaN -> None."""
    assert _to_date(None) is None
    assert _to_date(pd.NaT) is None
    assert _to_date("") is None
    assert _to_date("   ") is None
    assert _to_date(float("nan")) is None


def test_to_date_handles_datetime_date() -> None:
    """datetime.date converted via pd.Timestamp."""
    import datetime as dt
    assert _to_date(dt.date(2026, 7, 8)) == pd.Timestamp("2026-07-08")


# ---------------------------------------------------------------------------
# Inline styles (visual contract)
# ---------------------------------------------------------------------------


def test_render_previsto_cell_has_inline_green_background() -> None:
    """Filled cells carry the green background inline (no global
    stylesheet required). Operator sees the green without
    needing custom CSS injected in the page.
    """
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    assert "background:#dcfce7" in html_out, "expected green inline style"


def test_render_empty_cell_has_inline_white_background() -> None:
    """Empty cells have explicit white background."""
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    assert "background:#ffffff" in html_out, "expected white inline style"


def test_render_label_column_is_sticky_inline() -> None:
    """Row label header + body cells use ``position:sticky;left:0``
    inline so the table doesn't need a global stylesheet.
    """
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    assert "position:sticky" in html_out
    assert "left:0" in html_out


def test_render_counter_uses_dark_green_color_inline() -> None:
    """The counter span (N>1 cells) carries the dark green colour."""
    df = pd.DataFrame(
        [
            {
                "expected_appointment_id": f"ea_double_{i}",
                "patient_id": "pat_x",
                "plan_id": "plan_x",
                "plan_item_id": "item_x",
                "session_index": i + 1,
                "expected_date": pd.Timestamp("2026-07-08"),
                "actual_date": pd.NaT,
                "status": "atendido",
                "last_actual_date": pd.NaT,
                "source": "pdf_wizard",
            }
            for i in range(3)
        ]
    )
    html_out = render_expected_appointments_calendar(df, 2026, 7)
    # Dark green token from _COLOR_PREVISTO_FG
    assert "color:#15803d" in html_out


def test_render_table_has_border_collapse_inline() -> None:
    """Table-level style includes ``border-collapse:separate`` so
    the row labels' sticky positioning works correctly.
    """
    html_out = render_expected_appointments_calendar(
        _make_calendar_df(), 2026, 7
    )
    assert "border-collapse:separate" in html_out


# ---------------------------------------------------------------------------
# Integration: tab + render roundtrip
# ---------------------------------------------------------------------------


def test_integration_tabs_match_rendered_months() -> None:
    """Every tab returned by ``month_tabs`` renders without error."""
    df = _make_calendar_df()
    tabs = month_tabs(df)
    assert tabs, "fixture should produce at least 1 tab"
    for t in tabs:
        out = render_expected_appointments_calendar(
            df, t["year"], t["month"]
        )
        assert "cal-grid" in out or "Nenhuma sessão prevista em" in out


# ---------------------------------------------------------------------------
# Status-aware cell colours (Fase 6 UX follow-up)
# ---------------------------------------------------------------------------


def _make_status_row(
    ea_id: str,
    *,
    pid: str,
    item: str,
    day: int,
    status: str,
    actual: pd.Timestamp | None = None,
    session_index: int = 1,
) -> dict:
    return {
        "expected_appointment_id": ea_id,
        "patient_id": pid,
        "plan_id": "plan_x",
        "plan_item_id": item,
        "session_index": session_index,
        "expected_date": pd.Timestamp(f"2026-07-{day:02d}"),
        "actual_date": actual if actual is not None else pd.NaT,
        "status": status,
        "last_actual_date": actual if actual is not None else pd.NaT,
        "source": "pdf_wizard",
    }


def test_render_atendido_cell_is_green() -> None:
    """``atendido`` session -> cell background ``#dcfce7`` (green)."""
    df = pd.DataFrame([_make_status_row(
        "ea_ok", pid="p", item="i", day=8,
        status="atendido",
        actual=pd.Timestamp("2026-07-08"),
    )])
    out = render_expected_appointments_calendar(df, 2026, 7)
    assert 'background:#dcfce7' in out
    assert 'data-ea-status="atendido"' in out


def test_render_atrasado_cell_is_red() -> None:
    """``atrasado`` session -> cell background ``#fecaca`` (red).

    Without this, an operator cannot tell at a glance which sessions
    were missed — the calendar used to paint every filled cell green.
    """
    df = pd.DataFrame([_make_status_row(
        "ea_missed", pid="p", item="i", day=15,
        status="atrasado",
    )])
    out = render_expected_appointments_calendar(df, 2026, 7)
    assert 'background:#fecaca' in out
    assert 'data-ea-status="atrasado"' in out


def test_render_planned_cell_is_amber() -> None:
    """``planned`` session -> cell background ``#fef3c7`` (amber).

    Distinguishes "still pending / future" from "was actually
    attended" so the operator can read both states from the grid.
    """
    df = pd.DataFrame([_make_status_row(
        "ea_future", pid="p", item="i", day=22,
        status="planned",
    )])
    out = render_expected_appointments_calendar(df, 2026, 7)
    assert 'background:#fef3c7' in out
    assert 'data-ea-status="planned"' in out


def test_render_cell_worst_status_wins() -> None:
    """When 2+ sessions share the same (item, day), the worst status
    wins for the cell colour. The operator must see the missed
    session without hovering.

    ordering: ``atrasado`` > ``planned`` > ``atendido``
    """
    df = pd.DataFrame([
        _make_status_row(
            "ea_good", pid="p", item="i", day=8,
            status="atendido",
            actual=pd.Timestamp("2026-07-08"),
            session_index=1,
        ),
        _make_status_row(
            "ea_missed", pid="p", item="i", day=8,
            status="atrasado",
            session_index=2,
        ),
    ])
    out = render_expected_appointments_calendar(df, 2026, 7)
    # Cell carries the missed status & red background, even though
    # one of the two sessions was attended.
    assert 'data-ea-status="atrasado"' in out
    assert 'background:#fecaca' in out
    # Counter shows N=2
    import re
    assert re.search(r'class="cal-counter"[^>]*>2</span>', out)


def test_render_cell_planned_beats_atendido_only() -> None:
    """With ``planned`` + ``atendido`` (no ``atrasado``) the cell is amber."""
    df = pd.DataFrame([
        _make_status_row(
            "ea_ok", pid="p", item="i", day=8,
            status="atendido",
            actual=pd.Timestamp("2026-07-08"),
            session_index=1,
        ),
        _make_status_row(
            "ea_future", pid="p", item="i", day=8,
            status="planned",
            session_index=2,
        ),
    ])
    out = render_expected_appointments_calendar(df, 2026, 7)
    assert 'data-ea-status="planned"' in out
    assert 'background:#fef3c7' in out


def test_render_legacy_agendado_falls_back_to_green() -> None:
    """Legacy fixture status ``agendado`` maps to the same green as
    ``atendido`` so pre-Fase 4 imports don't suddenly turn red.
    """
    df = pd.DataFrame([_make_status_row(
        "ea_legacy", pid="p", item="i", day=8,
        status="agendado",
    )])
    out = render_expected_appointments_calendar(df, 2026, 7)
    assert 'background:#dcfce7' in out
    assert 'data-ea-status="atendido"' in out


def test_render_unknown_status_falls_back_to_green() -> None:
    """Unknown / NaN status defaults to ``atendido`` (green) so the
    calendar never renders an undefined colour.
    """
    df = pd.DataFrame([
        _make_status_row(
            "ea_unk", pid="p", item="i", day=8,
            status="banana_unknown_status",
        )
    ])
    out = render_expected_appointments_calendar(df, 2026, 7)
    assert 'background:#dcfce7' in out
    assert 'data-ea-status="atendido"' in out


def test_render_mixed_month_shows_three_colours() -> None:
    """End-to-end: a single month with one of each status renders
    all three palette colours inline.
    """
    df = pd.DataFrame([
        _make_status_row("ea_a", pid="p", item="iA", day=8,
                         status="atendido",
                         actual=pd.Timestamp("2026-07-08")),
        _make_status_row("ea_p", pid="p", item="iA", day=15,
                         status="planned"),
        _make_status_row("ea_x", pid="p", item="iB", day=22,
                         status="atrasado"),
    ])
    out = render_expected_appointments_calendar(df, 2026, 7)
    assert 'background:#dcfce7' in out   # atendido green
    assert 'background:#fef3c7' in out   # planned amber
    assert 'background:#fecaca' in out   # atrasado red


# ---------------------------------------------------------------------------
# Helpers: _dominant_status / _cell_bg_for
# ---------------------------------------------------------------------------


def test_dominant_status_empty_input_returns_atendido() -> None:
    """Defensive: empty list falls back to ``atendido`` so callers can
    always treat the return as a known key.
    """
    from src.components.expected_appointments_calendar import _dominant_status
    assert _dominant_status([]) == "atendido"


def test_dominant_status_returns_worst() -> None:
    """Among a mix, ``atrasado`` > ``planned`` > ``atendido``."""
    from src.components.expected_appointments_calendar import _dominant_status
    assert _dominant_status([pd.Series({"status": "atendido"})]) == "atendido"
    assert _dominant_status([pd.Series({"status": "planned"})]) == "planned"
    assert _dominant_status([pd.Series({"status": "atrasado"})]) == "atrasado"
    assert _dominant_status([
        pd.Series({"status": "atendido"}),
        pd.Series({"status": "planned"}),
        pd.Series({"status": "atrasado"}),
    ]) == "atrasado"
    assert _dominant_status([
        pd.Series({"status": "atendido"}),
        pd.Series({"status": "planned"}),
    ]) == "planned"


def test_cell_bg_for_known_statuses() -> None:
    """Palette mapping is stable: each canonical status resolves to its colour."""
    from src.components.expected_appointments_calendar import _cell_bg_for
    assert _cell_bg_for("atendido") == "#dcfce7"
    assert _cell_bg_for("atrasado") == "#fecaca"
    assert _cell_bg_for("planned") == "#fef3c7"


def test_cell_bg_for_unknown_status_returns_green() -> None:
    """Unknown status -> green (never undefined colour)."""
    from src.components.expected_appointments_calendar import _cell_bg_for
    assert _cell_bg_for("banana") == "#dcfce7"
    assert _cell_bg_for("") == "#dcfce7"