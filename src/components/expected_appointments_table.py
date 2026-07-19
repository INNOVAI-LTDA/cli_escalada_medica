"""Render the patient's predicted appointment schedule in the Ficha.

The ``expected_appointments`` table (Fase 2.5 of the MVP Jornada
Clinica) materialises the plan's expected sessions: 1 row per
expected session per item, with ``expected_date`` calculated as
``plan.issue_date + (i-1) * item.periodicity_days``. This
component surfaces those rows in the Ficha do Paciente, between
the "Plano de tratamento" card and the "Resumo / Observacoes"
card, so the operator can see at a glance what the wizard
generated when the PDF was imported.

The renderer is a **pure function** (no Streamlit imports) that
takes a filtered ``expected_appointments`` DataFrame and returns
an HTML fragment. The caller (``ficha_paciente.py``) injects
the fragment via ``st.markdown(..., unsafe_allow_html=True)``.
The pure-function shape keeps the rendering unit-testable in
plain pytest without booting Streamlit.

Status pill colors mirror :func:`ficha_paciente._status_pill_class`
without importing it (cross-module coupling avoided): we map the
same canonical values (active / pending / done / neutral) based
on the ``status`` column's string value.
"""
from __future__ import annotations

import html
from typing import Iterable

import pandas as pd


# Status pill class — kept identical to ficha_paciente's mapping
# (intentionally duplicated, not imported, so this module stays
# importable in pure-pytest contexts without dragging Streamlit).
_STATUS_PILL_BY_KEY: dict[str, str] = {
    # active (in progress / completed-on-track)
    "em andamento": "is-active",
    "em tratamento": "is-active",
    "ativo": "is-active",
    "confirmado": "is-active",
    # pending (waiting)
    "pendente": "is-pending",
    "aguardando": "is-pending",
    "pausado": "is-pending",
    "agendado": "is-pending",
    "planned": "is-pending",
    "atrasado": "is-pending",
    "reagendado": "is-pending",
    # done
    "concluido": "is-done",
    "concluído": "is-done",
    "finalizado": "is-done",
    "atendido": "is-done",
    # neutral / unknown
    "cancelado": "is-neutral",
    "nao iniciado": "is-neutral",
    "não iniciado": "is-neutral",
}


def _status_pill_class(status: object) -> str:
    """Map a status string to a CSS pill class. ``"-"`` for unknown."""
    if status is None:
        return "is-neutral"
    if isinstance(status, float) and pd.isna(status):
        return "is-neutral"
    s = str(status).strip().lower()
    if not s:
        return "is-neutral"
    return _STATUS_PILL_BY_KEY.get(s, "is-neutral")


def _format_date(value: object) -> str:
    """Render a date as ``dd/mm/yyyy`` when possible, ``"-"`` otherwise.

    Accepts ``datetime.date``, ``pandas.Timestamp``, ISO strings
    (``"YYYY-MM-DD"`` or ``"YYYY-MM-DD HH:MM:SS"``), and ``None``/
    NaT/empty (all return ``"-"``). Anything we can't parse
    returns the input as a stripped string (so the cell never
    breaks the table layout with ``"None"`` / ``"NaT"``).
    """
    if value is None:
        return "-"
    # pd.NaT is its own type (NaTType, not float); pd.isna() catches it
    # AND any other "missing" sentinel (NaN floats, None, etc.).
    try:
        if pd.isna(value):
            return "-"
    except (TypeError, ValueError):
        pass
    if isinstance(value, pd.Timestamp):
        return value.strftime("%d/%m/%Y")
    if hasattr(value, "strftime"):  # datetime.date / datetime.datetime
        try:
            return value.strftime("%d/%m/%Y")
        except (ValueError, TypeError):
            return str(value)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return "-"
        # Try ISO formats (date only, or with time)
        for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                import datetime as _dt
                return _dt.datetime.strptime(s, fmt).strftime("%d/%m/%Y")
            except ValueError:
                continue
        return s
    return str(value).strip() or "-"


def _or_dash(value: object) -> str:
    """Render ``value`` as a stripped string, or ``"-"`` when missing."""
    if value is None:
        return "-"
    if isinstance(value, float) and pd.isna(value):
        return "-"
    if isinstance(value, str):
        s = value.strip()
        return s if s else "-"
    try:
        if pd.isna(value):
            return "-"
    except (TypeError, ValueError):
        pass
    s = str(value).strip()
    return s if s else "-"


def _safe_iter_rows(df: pd.DataFrame) -> Iterable[pd.Series]:
    """Iterate rows, gracefully handling the empty / None cases."""
    if df is None or df.empty:
        return []
    return [row for _, row in df.iterrows()]


def render_expected_appointments_table(
    expected: pd.DataFrame,
    *,
    item_label_lookup: dict[str, str] | None = None,
    plan_item_label_fallback: str = "raw_item_name",
) -> str:
    """Return an HTML fragment rendering the patient's expected sessions.

    Args:
        expected: ``expected_appointments`` rows filtered to one patient
            (any column order is fine — the renderer looks up by name).
            Empty / None returns an empty-state HTML fragment.
        item_label_lookup: optional ``plan_item_id -> human-readable name``
            mapping. When provided, the table shows the resolved name
            instead of the raw ``raw_item_name`` column. Used by callers
            that want to surface canonical catalog names (Fase 3.5+).
        plan_item_label_fallback: column name to use for the per-row
            label when ``item_label_lookup`` is absent or doesn't have
            the row's ``plan_item_id``. Defaults to ``"raw_item_name"``.

    Returns:
        HTML fragment ready for ``st.markdown(..., unsafe_allow_html=True)``.
        Includes a 7-column table:
            | # | Item | Data prevista | Frequência | Status | Sessão # | Atualizado |
        plus a footer summary line ("N sessões previstas, M atendidas").
    """
    rows = list(_safe_iter_rows(expected))

    if not rows:
        return (
            '<p class="ficha-summary">'
            "Nenhuma sessão prevista para este paciente. "
            "Importe o PDF do plano ou verifique a "
            "<code>expected_appointments</code>."
            "</p>"
        )

    # Sort by expected_date ascending (NaT last) so the operator
    # reads the schedule chronologically. The (session_index, expected_date)
    # tie-breaker keeps multi-item schedules aligned when two items
    # share the same date.
    def _sort_key(r: pd.Series):
        d = r.get("expected_date")
        if d is None or (isinstance(d, float) and pd.isna(d)) or (
            isinstance(d, pd.Timestamp) and pd.isna(d)
        ):
            ts = pd.Timestamp.max
        elif isinstance(d, pd.Timestamp):
            ts = d
        elif hasattr(d, "timestamp"):
            ts = pd.Timestamp(d)
        else:
            ts = pd.Timestamp.max
        try:
            si = int(r.get("session_index")) if pd.notna(r.get("session_index")) else 10**6
        except (TypeError, ValueError):
            si = 10**6
        return (ts, si)

    rows.sort(key=_sort_key)

    # Per-row counters for the footer summary.
    total = len(rows)
    attended = 0
    pending = 0
    rows_html: list[str] = []
    for idx, row in enumerate(rows, start=1):
        # Label resolution: prefer item_label_lookup, fall back to
        # the configured fallback column, fall back to "-".
        plan_item_id = _or_dash(row.get("plan_item_id"))
        if item_label_lookup and plan_item_id in item_label_lookup:
            label = html.escape(item_label_lookup[plan_item_id])
        else:
            label = html.escape(_or_dash(row.get(plan_item_label_fallback)))

        expected_date = _format_date(row.get("expected_date"))
        actual_date = _format_date(row.get("actual_date"))
        status = _or_dash(row.get("status"))
        pill = _status_pill_class(status)
        session_index = _or_dash(row.get("session_index"))
        source = _or_dash(row.get("source"))
        last_actual = _format_date(row.get("last_actual_date"))

        # Tally for footer
        s_lower = status.strip().lower()
        if s_lower == "atendido":
            attended += 1
        elif s_lower and s_lower != "cancelado":
            # planned / agendado / atrasado / reagendado / confirmado /
            # pendente / em andamento / etc. all count as "still pending".
            pending += 1

        rows_html.append(
            "<tr>"
            f' data-ea-id="{html.escape(_or_dash(row.get("expected_appointment_id")))}"'
            f'><td class="num">{idx}</td>'
            f"<td>{label}</td>"
            f"<td>{html.escape(expected_date)}</td>"
            f"<td>{html.escape(_or_dash(row.get('plan_item_id')))}</td>"
            f'<td class="num">{html.escape(session_index)}</td>'
            f"<td>{html.escape(actual_date)}</td>"
            f'<td><span class="ficha-status-pill {pill}">{html.escape(status)}</span></td>'
            "</tr>"
        )

    table_html = (
        '<table class="ficha-plan-table">'
        "<thead><tr>"
        '<th class="num">#</th>'
        "<th>Item</th>"
        "<th>Data prevista</th>"
        "<th>Item do plano</th>"
        '<th class="num">Sessão</th>'
        "<th>Data real</th>"
        "<th>Status</th>"
        "</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody>"
        "</table>"
    )

    # Footer: "N previstas, M atendidas, K pendentes".
    summary = (
        f'<p class="ficha-summary">'
        f"{total} sessões previstas · "
        f'<span style="color:#15803d;font-weight:700">{attended} atendidas</span> · '
        f'<span style="color:#b45309;font-weight:700">{pending} pendentes</span>'
        "</p>"
    )

    return table_html + summary