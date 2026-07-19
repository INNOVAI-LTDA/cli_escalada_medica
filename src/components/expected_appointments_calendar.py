"""Render the patient's expected appointment schedule as a month-tabbed grid.

This is the **Fase 3.6 follow-up** replacement for the horizontal
Gantt: instead of a continuous timeline you scroll left/right, the
calendar shows a **monthly grid** with one tab per month. The
operator reads the density of a single month at a glance (which
days have appointments, which items are stacked on the same day).

Per tab:

- **Rows:** one per ``plan_item_id`` that has at least one
  appointment in this month (sorted by the label).
- **Columns:** only the days of the month that have a planned
  appointment for *any* item — empty days are not shown, so the
  table stays compact even on sparse plans.
- **Header:** ``DD-MMM`` (e.g. ``08-Jul``), with MMM in pt-BR
  abbreviations.
- **Cells:** coloured by the **dominant status** when 1+ session
  is planned for that (item, day) pair:

  - ``atendido`` (actual_date set) — green
  - ``planned`` (pending, future or no sync yet) — amber
  - ``atrasado`` (missed, expected_date passed without roll) — red

  If more than 1 session lands on the same day, the worst
  status wins (``atrasado`` > ``planned`` > ``atendido``) and the
  cell shows the count ``N`` so the operator can spot the
  overloaded days immediately. Empty cells are blank.

  The status-aware palette lets the operator scan a month for
  red (missed) sessions at a glance, instead of having to
  hover every green cell to read ``(real DD/MM)``.
- **Tooltip:** session count, expected date, actual date. The
  cell colour already encodes the status, so the tooltip stays
  compact (status string would just be visual noise).

**Tabs limit:** the calendar builds one tab per month from the
first appointment's month through the **last session of the
longest item** — i.e. the last month with any appointment for
any item. This matches the user's brief ("até o MMM/AA da última
sessão do item mais longo do plano") and prevents a long tail of
empty months from cluttering the tab strip.

The renderer is a **pure function** (no Streamlit imports) and
returns an HTML fragment for a single month. The caller
(``ficha_paciente.py``) wires the tabs via Streamlit's
``st.tabs(...)``, calling this function once per tab — keeping
the rendering unit-testable in plain pytest without booting
Streamlit.

Status colours are status-aware: ``atendido`` is green,
``planned`` (pending) is amber, ``atrasado`` (missed) is red.
Empty cells are blank. ``agendado`` (legacy pre-sync status)
collapses to green for back-compat with fixtures / older
imports that pre-date the Jornada Fase 4 sync.
"""
from __future__ import annotations

import html
from typing import Iterable

import pandas as pd


# Portuguese month abbreviations used in column headers and tab
# labels. 3-letter codes match the user-facing spec "DD-MMM" /
# "MMM/AA".
_MONTH_ABBR_PT: tuple[str, ...] = (
    "Jan", "Fev", "Mar", "Abr", "Mai", "Jun",
    "Jul", "Ago", "Set", "Out", "Nov", "Dez",
)


# Visual constants — kept module-level so the test can compare
# against them without scraping inline CSS.
_COLOR_PREVISTO_BG = "#dcfce7"   # light green cell background (atendido)
_COLOR_PREVISTO_FG = "#15803d"   # dark green text / counter
_COLOR_EMPTY_BG = "#ffffff"      # blank cells
_COLOR_HEADER_BG = "#f8fafc"     # day-strip header
_COLOR_ROW_ALT_BG = "#fafafa"    # zebra striping

# Status-aware palette (Fase 6 UX follow-up: missed / pending must
# be visually distinct, not just hover-only).
_COLOR_ATENDIDO_BG = "#dcfce7"   # green — session was rolled (attended)
_COLOR_ATRASADO_BG = "#fecaca"   # red   — session was missed
_COLOR_PLANNED_BG = "#fef3c7"    # amber — session is still pending

# Status keys (kept as constants so callers / tests can import them
# instead of duplicating string literals).
STATUS_ATENDIDO = "atendido"
STATUS_ATRASADO = "atrasado"
STATUS_PLANNED = "planned"

# Back-compat: legacy status strings used by fixtures / pre-Fase 4
# imports collapse to the same green as ``atendido`` so the calendar
# doesn't suddenly turn red on rows that pre-date the sync.
_STATUS_BG_BY_KEY: dict[str, str] = {
    STATUS_ATENDIDO: _COLOR_ATENDIDO_BG,
    STATUS_ATRASADO: _COLOR_ATRASADO_BG,
    STATUS_PLANNED: _COLOR_PLANNED_BG,
    # Legacy aliases (kept green so existing fixtures don't surprise).
    "agendado": _COLOR_ATENDIDO_BG,
    "realizado": _COLOR_ATENDIDO_BG,
    "concluido": _COLOR_ATENDIDO_BG,
}

# Worst-status-wins ordering for cells with multiple sessions on the
# same (item, day). A single missed session is enough to flag the day
# red — the operator needs to see it without hovering.
_STATUS_RANK: dict[str, int] = {
    STATUS_ATENDIDO: 0,
    STATUS_PLANNED: 1,
    STATUS_ATRASADO: 2,
    # Legacy / unknown statuses default to the lowest rank (treated
    # as green).
    "agendado": 0,
    "realizado": 0,
    "concluido": 0,
}


def _dominant_status(sessions: list[pd.Series]) -> str:
    """Pick the worst status among the sessions of a (item, day) cell.

    "Worst" = the one the operator most needs to surface at a glance:

    - any ``atrasado`` -> cell turns red (missed day needs attention)
    - else any ``planned`` -> amber (still pending)
    - else any ``atendido`` / legacy -> green (all good)

    Empty input falls back to ``STATUS_ATENDIDO`` so callers can
    always treat the return as a known key.
    """
    if not sessions:
        return STATUS_ATENDIDO
    worst_key = STATUS_ATENDIDO
    worst_rank = -1
    for s in sessions:
        st = s.get("status")
        if st is None or (isinstance(st, float) and pd.isna(st)):
            continue
        key = str(st).strip().lower()
        rank = _STATUS_RANK.get(key, 0)
        if rank > worst_rank:
            worst_rank = rank
            worst_key = key
    # Normalize legacy keys back to the canonical STATUS_ATENDIDO so
    # downstream lookups always hit a known palette entry.
    if worst_key in ("agendado", "realizado", "concluido"):
        return STATUS_ATENDIDO
    if worst_key not in _STATUS_BG_BY_KEY:
        return STATUS_ATENDIDO
    return worst_key


def _cell_bg_for(status_key: str) -> str:
    """Resolve a status key to its inline background colour token.

    Unknown keys fall back to the green (``atendido``) so the
    calendar never renders an undefined colour.
    """
    return _STATUS_BG_BY_KEY.get(status_key, _COLOR_ATENDIDO_BG)


def _to_date(value: object) -> pd.Timestamp | None:
    """Coerce arbitrary values to ``pd.Timestamp``; ``None`` for missing."""
    if value is None:
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    if isinstance(value, pd.Timestamp):
        return pd.NaT if pd.isna(value) else value
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        # First try the common formats; fall back to pandas parser.
        for fmt in (
            "%Y-%m-%d",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M:%S.%f",
        ):
            try:
                import datetime as _dt
                return pd.Timestamp(_dt.datetime.strptime(s, fmt))
            except ValueError:
                continue
        try:
            return pd.Timestamp(s)
        except (ValueError, TypeError):
            return None
    if hasattr(value, "year") and hasattr(value, "month") and hasattr(value, "day"):
        try:
            return pd.Timestamp(value)
        except (ValueError, TypeError):
            return None
    try:
        return pd.Timestamp(value)
    except (ValueError, TypeError):
        return None


def _format_day_label(year: int, month: int, day: int) -> str:
    """Render column header as ``DD-MMM`` (e.g. ``08-Jul``)."""
    return f"{day:02d}-{_MONTH_ABBR_PT[month - 1]}"


def _format_tab_label(year: int, month: int) -> str:
    """Render tab label as ``MMM/AA`` (e.g. ``Jul/26``)."""
    return f"{_MONTH_ABBR_PT[month - 1]}/{year % 100:02d}"


def _safe_iter_rows(df: pd.DataFrame) -> Iterable[pd.Series]:
    """Iterate rows, treating ``None`` / empty as an empty list."""
    if df is None or df.empty:
        return []
    return [row for _, row in df.iterrows()]


def month_tabs(expected: pd.DataFrame) -> list[dict]:
    """Compute the month tabs to render, from the first to the last month.

    Returns a list of ``{"year": int, "month": int, "label": str,
    "session_count": int, "item_count": int}`` in chronological
    order. Months with no appointments at all are skipped — the
    user said the limit is the last session of the longest item,
    not a continuous calendar strip. The "last month" is the
    month of the latest valid ``expected_date`` across the entire
    DataFrame, which by construction equals "the last session of
    the longest item".

    Empty / None input -> empty list (caller decides what to do).
    """
    if expected is None or expected.empty:
        return []

    valid: list[pd.Timestamp] = []
    for v in expected.get("expected_date", []):
        d = _to_date(v)
        if d is not None and not pd.isna(d):
            valid.append(d)

    if not valid:
        return []

    earliest = min(valid)
    latest = max(valid)

    # Bucket: count sessions per (year, month) AND track which
    # items appeared in each month, so the tab strip shows
    # session_count + item_count summaries (helpful for at-a-glance
    # density comparison).
    buckets: dict[tuple[int, int], dict] = {}
    for r in _safe_iter_rows(expected):
        d = _to_date(r.get("expected_date"))
        if d is None or pd.isna(d):
            continue
        key = (int(d.year), int(d.month))
        bucket = buckets.setdefault(
            key,
            {
                "year": int(d.year),
                "month": int(d.month),
                "sessions": 0,
                "items": set(),
            },
        )
        bucket["sessions"] += 1
        pid = r.get("plan_item_id")
        if pid is not None and not (isinstance(pid, float) and pd.isna(pid)):
            bucket["items"].add(str(pid))

    # Walk every month between earliest and latest (inclusive),
    # not just the buckets — this keeps the tab strip continuous
    # (no gaps when an item has a month with no appointments).
    months: list[dict] = []
    y, m = int(earliest.year), int(earliest.month)
    ly, lm = int(latest.year), int(latest.month)
    while (y, m) <= (ly, lm):
        bucket = buckets.get((y, m), {"sessions": 0, "items": set()})
        months.append(
            {
                "year": y,
                "month": m,
                "label": _format_tab_label(y, m),
                "session_count": bucket["sessions"],
                "item_count": len(bucket["items"]),
            }
        )
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1

    return months


def render_expected_appointments_calendar(
    expected: pd.DataFrame,
    year: int,
    month: int,
    *,
    item_label_lookup: dict[str, str] | None = None,
    plan_item_label_fallback: str = "raw_item_name",
) -> str:
    """Return an HTML fragment rendering one month's appointment grid.

    Args:
        expected: ``expected_appointments`` rows filtered to one
            patient (any column order; looked up by name).
        year: 4-digit year for this tab.
        month: 1-12 month for this tab.
        item_label_lookup: optional ``plan_item_id -> human-readable name``
            mapping used to label the row column.
        plan_item_label_fallback: column name to use as label when
            ``item_label_lookup`` does not cover a ``plan_item_id``.

    Returns:
        HTML fragment with one table:

        | Item | DD-MMM₁ | DD-MMM₂ | ... |
        | A   |  🟢    |         |     |
        | B   |        |  🟢2    |     |

        Plus a per-month footer ("N sessões, M itens") and inline
        ``data-ea-ids`` on filled cells for debugging.

    Empty / None input returns the empty-state HTML (no table).
    If the chosen month has no appointments at all (e.g. the tab
    exists because the longest item ends later, but this particular
    month is a gap month), a "no sessions in this month" notice is
    rendered instead of an empty table.
    """
    if expected is None or expected.empty:
        return (
            '<p class="ficha-summary">'
            "Sem sessões previstas. Importe um PDF de plano em "
            "<strong>Importar PDF</strong> para gerar a agenda."
            "</p>"
        )

    # Filter rows to this month. ``plan_item_id`` keys are kept as
    # strings for consistent lookup.
    rows_in_month: list[pd.Series] = []
    for r in _safe_iter_rows(expected):
        d = _to_date(r.get("expected_date"))
        if d is None or pd.isna(d):
            continue
        if int(d.year) == year and int(d.month) == month:
            rows_in_month.append(r)

    if not rows_in_month:
        return (
            f'<p class="ficha-summary">'
            f"Sem sessões previstas em {_format_tab_label(year, month)}."
            "</p>"
        )

    # All items in the *entire* DataFrame (not just this month).
    # The user asked for every item to appear on every tab so the
    # operator can see at a glance which items are dormant in a
    # given month (e.g. weekly sessions that finished in the
    # previous month, or monthly items with a gap).
    all_grouped: dict[str, list[pd.Series]] = {}
    for r in _safe_iter_rows(expected):
        pid = r.get("plan_item_id")
        if pid is None or (isinstance(pid, float) and pd.isna(pid)):
            continue
        all_grouped.setdefault(str(pid), []).append(r)

    # ``rows_in_month`` grouped by item, so the cell resolver can
    # look up which (item, day) pairs have sessions in THIS month.
    grouped_in_month: dict[str, list[pd.Series]] = {}
    for r in rows_in_month:
        pid = r.get("plan_item_id")
        if pid is None or (isinstance(pid, float) and pd.isna(pid)):
            continue
        grouped_in_month.setdefault(str(pid), []).append(r)

    def _label_for(pid_str: str) -> str:
        if item_label_lookup and pid_str in item_label_lookup:
            return item_label_lookup[pid_str]
        # Fall back to ``plan_item_label_fallback`` column on the
        # first row that has a non-empty value for that item,
        # looking in the entire DataFrame (not just this month)
        # so a dormant item still resolves to a label.
        for row in all_grouped.get(pid_str, []):
            raw = row.get(plan_item_label_fallback)
            if raw is None or (isinstance(raw, float) and pd.isna(raw)):
                continue
            s = str(raw).strip()
            if s:
                return s
        return "-"

    items = sorted(
        all_grouped.keys(),
        key=lambda pid: (
            _label_for(pid).lower(),
            pid,
        ),
    )

    # Days: only days with at least one appointment in this month
    # (per the user's brief: "dias do mês que possuem um
    # agendamento previsto"). Sorted ascending.
    days_with_appointments = sorted(
        {
            int(_to_date(r.get("expected_date")).day)
            for r in rows_in_month
        }
    )

    # Build a lookup: (plan_item_id, day) -> list[Series] (all
    # sessions for that pair, in input order).
    cell_rows: dict[tuple[str, int], list[pd.Series]] = {}
    for r in rows_in_month:
        pid = r.get("plan_item_id")
        d = _to_date(r.get("expected_date"))
        if pid is None or d is None:
            continue
        key = (str(pid), int(d.day))
        cell_rows.setdefault(key, []).append(r)

    # ---- HTML rendering ----
    # Header row: item label + day columns. Inline styles only —
    # the Streamlit page does not ship a global stylesheet for
    # the calendar classes, so the visual contract (green cells,
    # zebra rows, sticky label column) is enforced inline to keep
    # the renderer self-contained.
    _LABEL_CELL_STYLE = (
        f"background:{_COLOR_HEADER_BG};font-weight:700;"
        "text-align:left;padding:0.4rem 0.6rem;"
        "border-bottom:1px solid #e2e8f0;"
        "position:sticky;left:0;z-index:1;"
    )
    _DAY_HEADER_STYLE = (
        f"background:{_COLOR_HEADER_BG};font-weight:600;"
        "text-align:center;padding:0.4rem 0.5rem;"
        "border-bottom:1px solid #e2e8f0;"
        "min-width:54px;"
    )
    _CELL_EMPTY_STYLE = (
        f"background:{_COLOR_EMPTY_BG};min-width:54px;height:28px;"
        "border-bottom:1px solid #f1f5f9;"
    )
    _CELL_PREVISTO_STYLE_BASE = (
        "min-width:54px;height:28px;"
        "border-bottom:1px solid #f1f5f9;text-align:center;"
        "vertical-align:middle;"
    )
    _ROW_LABEL_STYLE_BASE = (
        "text-align:left;padding:0.4rem 0.6rem;font-weight:600;"
        "border-bottom:1px solid #f1f5f9;position:sticky;left:0;"
        "z-index:1;min-width:140px;"
    )
    _COUNTER_STYLE = (
        f"color:{_COLOR_PREVISTO_FG};font-weight:700;"
        "font-size:0.85rem;line-height:1;"
    )

    head_cells: list[str] = [
        f'<th class="cal-row-label" style="{_LABEL_CELL_STYLE}">Item</th>'
    ]
    for day in days_with_appointments:
        head_cells.append(
            f'<th class="cal-day" style="{_DAY_HEADER_STYLE}" '
            f'title="{html.escape(_format_day_label(year, month, day))}">'
            f"{html.escape(_format_day_label(year, month, day))}"
            "</th>"
        )

    # Body rows: one per item in the *entire* plan (not just this
    # month). Items with no appointments in this month render
    # with all-empty cells so the operator can see at a glance
    # which items are dormant.
    body_rows_html: list[str] = []
    for row_idx, pid in enumerate(items):
        zebra_bg = _COLOR_ROW_ALT_BG if row_idx % 2 == 1 else _COLOR_EMPTY_BG
        row_label_style = _ROW_LABEL_STYLE_BASE + f"background:{zebra_bg};"
        cells = [
            f'<th class="cal-row-label" style="{row_label_style}" scope="row">'
            f"{html.escape(_label_for(pid))}</th>"
        ]
        for day in days_with_appointments:
            sessions = cell_rows.get((pid, day), [])
            if not sessions:
                cells.append(
                    f'<td style="{_CELL_EMPTY_STYLE}" '
                    f'class="cal-cell cal-cell--empty"></td>'
                )
                continue

            # Cell colour encodes the dominant status among this
            # (item, day)'s sessions (worst wins: atrasado > planned
            # > atendido). This lets the operator scan the grid for
            # red (missed) cells without hovering every green one.
            dom_status = _dominant_status(sessions)
            cell_bg = _cell_bg_for(dom_status)

            # Build a compact tooltip: "Sessão N · dd/mm/yyyy" —
            # the cell colour already encodes the status, and the
            # month/tab is visible above, so re-stating either just
            # makes the tooltip verbose.
            tooltip_parts: list[str] = []
            ea_ids: list[str] = []
            for s in sessions:
                si = s.get("session_index")
                expected_d = _to_date(s.get("expected_date"))
                actual_d = _to_date(s.get("actual_date"))
                expected_label = (
                    expected_d.strftime("%d/%m/%Y") if expected_d is not None else "-"
                )
                actual_label = (
                    actual_d.strftime("%d/%m/%Y") if actual_d is not None else None
                )
                si_str = str(int(si)) if si is not None and pd.notna(si) else "-"
                suffix = f" (real {actual_label})" if actual_label else ""
                tooltip_parts.append(f"Sessão {si_str} · {expected_label}{suffix}")
                ea = s.get("expected_appointment_id")
                if ea is not None and not (isinstance(ea, float) and pd.isna(ea)):
                    ea_ids.append(str(ea))

            count = len(sessions)
            counter_html = (
                f'<span style="{_COUNTER_STYLE}" class="cal-counter">{count}</span>'
                if count > 1
                else ""
            )
            tooltip = "\n".join(tooltip_parts)
            ea_ids_attr = ",".join(html.escape(eid) for eid in ea_ids)
            # data-ea-ids holds comma-separated ids (escaped); for
            # a single session this is just one id (consistent
            # format makes it easier to test / parse).
            # ``data-ea-status`` carries the dominant status key so
            # dev tools / tests can target cells by status without
            # parsing the inline style.
            cell_style = _CELL_PREVISTO_STYLE_BASE + f"background:{cell_bg};"
            cells.append(
                f'<td style="{cell_style}" '
                f'class="cal-cell cal-cell--previsto" '
                f'data-ea-status="{html.escape(dom_status)}" '
                f'data-ea-ids="{ea_ids_attr}" '
                f'title="{html.escape(tooltip)}">'
                f"{counter_html}</td>"
            )

        body_rows_html.append(
            f'<tr class="cal-row{" cal-row--alt" if row_idx % 2 == 1 else ""}">'
            + "".join(cells)
            + "</tr>"
        )

    # Footer: per-month summary. The tab label is already in the
    # sticky header above so we don't repeat it here — just count.
    total_sessions = sum(len(v) for v in cell_rows.values())

    html_out = (
        '<table class="cal-grid" '
        'style="border-collapse:separate;border-spacing:0;'
        'width:100%;font-size:0.9rem;">'
        "<thead><tr>"
        + "".join(head_cells)
        + "</tr></thead>"
        f"<tbody>{''.join(body_rows_html)}</tbody>"
        "</table>"
        f'<p class="ficha-summary">'
        f'<span style="color:{_COLOR_PREVISTO_FG};font-weight:700">'
        f"{total_sessions} sessões</span>"
        f" · {len(items)} item(ns)"
        "</p>"
    )
    return html_out