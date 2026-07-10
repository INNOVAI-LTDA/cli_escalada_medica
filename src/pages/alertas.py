"""Alerts page."""
from __future__ import annotations

import html
from urllib.parse import quote

import pandas as pd
import streamlit as st


CATEGORIES = ["Todos", "Enfermagem", "Médica", "Comercial", "Nutrição", "Frequência"]
PRIORITY_ORDER = {"Alta": 0, "Média": 1, "Baixa": 2}

# Status tabs (Fase 6, D8 -- 2º nivel apos as CATEGORIES pills).
# "Todos" conta qualquer status. Os 4 status seguintes sao MVP (open /
# justified / closed / reopened). Caminho B (status PT-BR livre:
# "Aberto" / "Em analise" / "Resolvido") entra em "Todos" ou via
# filtro secundario -- as tabs MVP sao o caminho critico do workflow.
STATUS_TABS = [
    ("Todos", "Todos"),
    ("Abertos", "open"),
    ("Justificados", "justified"),
    ("Fechados", "closed"),
    ("Reabertos", "reopened"),
]


def _alertas_css() -> str:
    return """
        <style>
            .alertas-page-title {
                color: #111827;
                font-size: 1.15rem;
                font-weight: 750;
                line-height: 1.2;
                margin: 0 0 0.5rem;
            }

            .alertas-caption {
                color: #64748b;
                font-size: 0.78rem;
                margin: 0 0 0.72rem;
            }

            .alertas-tabs {
                display: flex;
                flex-wrap: wrap;
                gap: 0.4rem;
                margin: 0.2rem 0 0.7rem;
            }

            .alertas-tab {
                align-items: center;
                background: #ffffff;
                border: 1px solid #e5e7eb;
                border-radius: 999px;
                color: #334155;
                display: inline-flex;
                font-size: 0.74rem;
                font-weight: 650;
                gap: 0.4rem;
                padding: 0.32rem 0.78rem;
            }

            .alertas-tab.is-active {
                background: #0f172a;
                border-color: #0f172a;
                color: #ffffff;
            }

            .alertas-tab-count {
                background: #f1f5f9;
                border-radius: 999px;
                color: #475569;
                font-size: 0.68rem;
                font-weight: 700;
                padding: 0.05rem 0.42rem;
            }

            .alertas-tab.is-active .alertas-tab-count {
                background: #1e293b;
                color: #e2e8f0;
            }

            .alertas-tab-button-row > div[data-testid="stButton"] {
                margin-top: -2.4rem;
            }

            div[data-testid="stButton"] > button.alertas-tab-button {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 999px;
                color: transparent;
                cursor: pointer;
                font-size: 0.74rem;
                font-weight: 650;
                min-height: 1.9rem;
                padding: 0.2rem 0.78rem;
            }

            div[data-testid="stButton"] > button.alertas-tab-button:hover {
                background: transparent;
                border-color: transparent;
                color: transparent;
            }

            div[data-testid="stButton"] > button.alertas-tab-button:focus {
                outline: none;
            }

            .alertas-secondary {
                display: flex;
                gap: 0.7rem;
                margin: 0.4rem 0 0.7rem;
            }

            .alertas-table-shell {
                background: #ffffff;
                border: 1px solid #e5e7eb;
                border-radius: 6px;
                margin-top: 0.32rem;
                overflow: hidden;
                padding: 0.4rem;
            }

            .alertas-table-header {
                background: #f8fafc;
                border-bottom: 1px solid #e5e7eb;
                color: #0f172a;
                display: flex;
                font-size: 0.68rem;
                font-weight: 750;
                gap: 0.6rem;
                line-height: 1.15;
                padding: 0.5rem 0.7rem;
            }

            .alertas-table-header > div {
                white-space: nowrap;
            }

            .alertas-row {
                align-items: center;
                border-bottom: 1px solid #edf2f7;
                color: #1f2937;
                display: flex;
                font-size: 0.74rem;
                gap: 0.6rem;
                line-height: 1.2;
                padding: 0.5rem 0.7rem;
            }

            .alertas-row:last-child {
                border-bottom: none;
            }

            .alertas-row:hover {
                background: #f8fbff;
            }

            .alertas-cell-paciente { flex: 2.2; font-weight: 650; color: #0f172a; }
            .alertas-name-link {
                color: #0f172a;
                display: inline-block;
                font-weight: 700;
                padding: 0.36rem 0.5rem;
                text-decoration: none;
            }

            .alertas-name-link:hover {
                color: #2563eb;
                cursor: pointer;
                text-decoration: underline;
            }

            .alertas-name-link:focus-visible {
                border-radius: 4px;
                outline: 2px solid #2563eb;
                outline-offset: 2px;
            }
            .alertas-cell-tipo { flex: 2.0; color: #1f2937; }
            .alertas-cell-desc { flex: 3.2; color: #475569; }
            .alertas-cell-prio { flex: 1.0; }
            .alertas-cell-data { flex: 1.0; color: #334155; }
            .alertas-cell-status { flex: 1.2; }
            .alertas-cell-actions { flex: 2.2; }
            .alertas-cell-action { flex: 0.9; display: flex; justify-content: flex-end; }

            .alertas-badge {
                border-radius: 999px;
                display: inline-flex;
                font-size: 0.68rem;
                font-weight: 750;
                line-height: 1;
                padding: 0.22rem 0.55rem;
            }

            .alertas-prio-alta { background: #fee2e2; color: #b91c1c; }
            .alertas-prio-media { background: #fef3c7; color: #b45309; }
            .alertas-prio-baixa { background: #dcfce7; color: #166534; }

            /* Categoria "Frequência" (alertas automáticos de comparecimento --
               Fase 5, originados em ``src/core/alerts.py::detect_frequency_alerts``).
               Indigo para diferenciar visualmente do vermelho/âmbar/verde das
               prioridades (não compete pela mesma atenção semantica). */
            .alertas-category-frequency {
                background: #e0e7ff;
                color: #3730a3;
                margin-right: 0.32rem;
            }

            .alertas-status-aberto { background: #fee2e2; color: #b91c1c; }
            .alertas-status-andamento { background: #dbeafe; color: #1d4ed8; }
            .alertas-status-analise { background: #fef3c7; color: #b45309; }
            .alertas-status-default { background: #e5e7eb; color: #374151; }
            /* MVP statuses (Fase 6 -- ``open`` / ``justified`` /
               ``closed`` / ``reopened``). Cores neutras para nao competir
               com as prioridades (vermelho/âmbar/azul). */
            .alertas-status-open { background: #fee2e2; color: #b91c1c; }
            .alertas-status-justified { background: #dbeafe; color: #1d4ed8; }
            .alertas-status-closed { background: #e5e7eb; color: #374151; }
            .alertas-status-reopened { background: #fef3c7; color: #b45309; }

            .alertas-empty {
                color: #64748b;
                font-size: 0.82rem;
                padding: 1.4rem;
                text-align: center;
            }

            .alertas-footer {
                align-items: center;
                display: flex;
                justify-content: center;
                margin-top: 0.82rem;
            }

            div[data-testid="stButton"] > button.alertas-footer-button {
                background: transparent;
                border: none;
                color: #2563eb;
                font-size: 0.78rem;
                font-weight: 650;
                min-height: 1.7rem;
                padding: 0.2rem 0.6rem;
            }

            div[data-testid="stButton"] > button.alertas-footer-button:hover {
                color: #1d4ed8;
                text-decoration: underline;
            }

            /* Status tabs (Fase 6, D8 -- 2o nivel). Reusa o pattern
               visual das CATEGORIES pills mas com tamanho menor
               para sinalizar hierarquia. */
            .alertas-status-tabs {
                display: flex;
                flex-wrap: wrap;
                gap: 0.32rem;
                margin: 0 0 0.6rem;
            }

            .alertas-status-tab {
                align-items: center;
                background: #ffffff;
                border: 1px solid #e5e7eb;
                border-radius: 999px;
                color: #475569;
                display: inline-flex;
                font-size: 0.7rem;
                font-weight: 600;
                gap: 0.32rem;
                padding: 0.24rem 0.62rem;
            }

            .alertas-status-tab.is-active {
                background: #1e293b;
                border-color: #1e293b;
                color: #ffffff;
            }

            .alertas-status-tab-count {
                background: #f1f5f9;
                border-radius: 999px;
                color: #475569;
                font-size: 0.66rem;
                font-weight: 700;
                padding: 0.04rem 0.38rem;
            }

            .alertas-status-tab.is-active .alertas-status-tab-count {
                background: #334155;
                color: #f8fafc;
            }

            /* Action buttons na tabela (Fase 6, Justificar / Reabrir /
               Ver historico). Wrapper com flex horizontal. */
            .alertas-actions {
                align-items: center;
                display: flex;
                flex-wrap: wrap;
                gap: 0.32rem;
                justify-content: flex-end;
            }

            /* Pills visuais sobre as quais os ``st.button`` overlay sao
               renderizados. Sao elementos puros (sem callback) -- o
               onclick real vem dos botoes transparentes via classe
               ``alertas-tab-button-row`` (mesmo pattern dos category
               tabs). */
            .alertas-action-pill {
                align-items: center;
                background: #ffffff;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                color: #0f172a;
                display: inline-flex;
                font-size: 0.7rem;
                font-weight: 600;
                padding: 0.18rem 0.6rem;
            }

            .alertas-action-pill.alertas-action-primary {
                background: #0f172a;
                border-color: #0f172a;
                color: #ffffff;
            }

            div[data-testid="stButton"] > button.alertas-action {
                background: #ffffff;
                border: 1px solid #cbd5e1;
                border-radius: 6px;
                color: #0f172a;
                font-size: 0.7rem;
                font-weight: 600;
                min-height: 1.6rem;
                padding: 0.18rem 0.6rem;
            }

            div[data-testid="stButton"] > button.alertas-action:hover {
                background: #f1f5f9;
                border-color: #94a3b8;
            }

            div[data-testid="stButton"] > button.alertas-action-primary {
                background: #0f172a;
                border-color: #0f172a;
                color: #ffffff;
            }

            div[data-testid="stButton"] > button.alertas-action-primary:hover {
                background: #1e293b;
                border-color: #1e293b;
            }
        </style>
        """


def _format_date(value: object) -> str:
    date = pd.to_datetime(value, errors="coerce")
    if pd.isna(date):
        return "--"
    return date.strftime("%d/%m/%Y")


def _priority_class(priority: str) -> str:
    normalized = (priority or "").lower()
    if normalized == "alta":
        return "alertas-prio-alta"
    if normalized in {"média", "media"}:
        return "alertas-prio-media"
    return "alertas-prio-baixa"


def _category_class(category: str) -> str | None:
    """CSS class para a badge de categoria, ou ``None`` se categoria neutra.

    Categorias "tradicionais" (Enfermagem/Médica/Comercial/Nutrição) NAO
    ganham badge propria -- a diferenciacao ja' vem do filtro ativo no
    header (chip "is-active" na tab). Apenas categorias com semantica
    operacional especial ganham pill na linha. Por enquanto: so'
    ``"Frequência"`` (alertas automaticos de comparecimento da Fase 3/5).

    Args:
        category: Valor da coluna ``category`` do alerta. Comparacao
            case/accent-insensitive via ``_strip_accents`` para tolerar
            dados do v1 com encoding cp1252/acentos faltando.

    Returns:
        CSS class string (ex.: ``"alertas-category-frequency"``) ou
        ``None`` se a categoria e' neutra (nao renderiza pill).
    """
    from src.core.mapping import _strip_accents  # lazy: alertas.py e' UI

    normalized = _strip_accents((category or "").lower())
    if normalized == "frequencia":
        return "alertas-category-frequency"
    return None


def _status_class(status: str) -> str:
    """CSS class para a badge de status.

    Cobre 2 coexistências (Fase 6, D10):
      * MVP (Fase 5/6): open / justified / closed / reopened.
      * Caminho B: "Aberto" / "Em analise" / "Resolvido" (PT-BR livre).

    Comparacao case-insensitive + substring para tolerar variantes
    do Caminho B.
    """
    normalized = (status or "").lower().strip()
    # MVP statuses (Fase 6).
    if normalized == "open":
        return "alertas-status-open"
    if normalized == "justified":
        return "alertas-status-justified"
    if normalized == "closed":
        return "alertas-status-closed"
    if normalized == "reopened":
        return "alertas-status-reopened"
    # Caminho B (PT-BR freeform).
    if "aberto" in normalized:
        return "alertas-status-open"
    if "andamento" in normalized:
        return "alertas-status-andamento"
    if "análise" in normalized or "analise" in normalized:
        return "alertas-status-analise"
    if "resolvido" in normalized or "fechado" in normalized:
        return "alertas-status-closed"
    return "alertas-status-default"


def _category_counts(alerts: pd.DataFrame) -> dict[str, int]:
    counts: dict[str, int] = {"Todos": int(len(alerts))}
    for category in CATEGORIES[1:]:
        counts[category] = int((alerts["category"] == category).sum())
    return counts


def _status_counts(alerts: pd.DataFrame) -> dict[str, int]:
    """Conta alertas por status MVP (Fase 6).

    Args:
      alerts: DataFrame com coluna ``status``.

    Returns:
      Dict ``{label_visivel: count}`` para todas as entradas em
      ``STATUS_TABS``. Caminho B (status PT-BR livre) NAO conta nas
      tabs MVP -- fica apenas em "Todos".
    """
    counts: dict[str, int] = {"Todos": int(len(alerts))}
    if alerts.empty or "status" not in alerts.columns:
        for _, label in STATUS_TABS[1:]:
            counts[label] = 0
        return counts
    statuses = alerts["status"].astype(str).str.lower().str.strip()
    for _, label in STATUS_TABS[1:]:
        counts[label] = int((statuses == label).sum())
    return counts


def _ensure_state() -> None:
    st.session_state.setdefault("alertas_category", "Todos")
    st.session_state.setdefault("alertas_status_tab", "Todos")
    st.session_state.setdefault("alertas_priority", "Todas")
    st.session_state.setdefault("alertas_status", "Todos")
    st.session_state.setdefault("alertas_query", "")


def _render_category_tabs(alerts: pd.DataFrame) -> None:
    counts = _category_counts(alerts)
    active = st.session_state.get("alertas_category", "Todos")

    chips = "".join(
        f'<span class="alertas-tab{" is-active" if category == active else ""}">'
        f'<span>{html.escape(category)}</span>'
        f'<span class="alertas-tab-count">{counts.get(category, 0)}</span>'
        "</span>"
        for category in CATEGORIES
    )
    st.markdown(f'<div class="alertas-tabs">{chips}</div>', unsafe_allow_html=True)

    # Overlay real (transparent) buttons on top of the visual chips so the
    # category filter remains clickable without disturbing the styled pills.
    st.markdown('<div class="alertas-tab-button-row">', unsafe_allow_html=True)
    cols = st.columns(len(CATEGORIES))
    for idx, category in enumerate(CATEGORIES):
        with cols[idx]:
            if st.button(
                category,
                key=f"alertas_tab_{category}",
            ):
                st.session_state["alertas_category"] = category
                st.rerun()
    st.markdown("</div>", unsafe_allow_html=True)


def _render_status_tabs(alerts: pd.DataFrame) -> None:
    """Tabs do 2o nivel (Fase 6, D8) -- filtro por status MVP.

    Estado guardado em ``st.session_state["alertas_status_tab"]`` (default
    "Todos"). As tabs sao botoes overlaying styled pills (mesmo pattern
    de ``_render_category_tabs``).
    """
    counts = _status_counts(alerts)
    active = st.session_state.get("alertas_status_tab", "Todos")

    chips = "".join(
        f'<span class="alertas-status-tab{" is-active" if label == active else ""}">'
        f'<span>{html.escape(label)}</span>'
        f'<span class="alertas-status-tab-count">{counts.get(label, 0)}</span>'
        "</span>"
        for label, _ in STATUS_TABS
    )
    st.markdown(
        f'<div class="alertas-status-tabs">{chips}</div>',
        unsafe_allow_html=True,
    )

    # Overlay real buttons.
    st.markdown('<div class="alertas-status-tab-button-row">', unsafe_allow_html=True)
    cols = st.columns(len(STATUS_TABS))
    for idx, (label, _value) in enumerate(STATUS_TABS):
        with cols[idx]:
            if st.button(label, key=f"alertas_status_tab_{label}"):
                st.session_state["alertas_status_tab"] = label
                st.rerun()
    st.markdown("</div>", unsafe_allow_html=True)


def _apply_filters(alerts: pd.DataFrame) -> pd.DataFrame:
    filtered = alerts.copy()
    category = st.session_state.get("alertas_category", "Todos")
    priority = st.session_state.get("alertas_priority", "Todas")
    status = st.session_state.get("alertas_status", "Todos")
    status_tab = st.session_state.get("alertas_status_tab", "Todos")
    query = (st.session_state.get("alertas_query", "") or "").strip().lower()

    if category != "Todos":
        filtered = filtered[filtered["category"] == category]
    if priority != "Todas":
        filtered = filtered[filtered["priority"] == priority]
    if status != "Todos":
        filtered = filtered[filtered["status"] == status]
    # Fase 6, D8: 2o nivel -- tab de status MVP.
    if status_tab != "Todos":
        filtered = filtered[filtered["status"].astype(str).str.lower() == status_tab]
    if query:
        filtered = filtered[filtered["name"].astype(str).str.lower().str.contains(query, na=False)]

    filtered = filtered.assign(
        _priority_rank=filtered["priority"].map(PRIORITY_ORDER).fillna(3),
    )
    return filtered.sort_values(
        ["_priority_rank", "created_at"], ascending=[True, False]
    ).drop(columns=["_priority_rank"])


def _render_table(alerts: pd.DataFrame) -> None:
    if alerts.empty:
        st.markdown(
            '<div class="alertas-table-shell"><div class="alertas-empty">Nenhum alerta para os filtros selecionados.</div></div>',
            unsafe_allow_html=True,
        )
        return

    header_html = (
        '<div class="alertas-table-shell">'
        '<div class="alertas-table-header">'
        '<div style="flex:2.0">Paciente</div>'
        '<div style="flex:1.8">Tipo de alerta</div>'
        '<div style="flex:2.6">Descrição</div>'
        '<div style="flex:0.9">Prioridade</div>'
        '<div style="flex:0.9">Data</div>'
        '<div style="flex:1.2">Status</div>'
        '<div style="flex:2.2">Ações</div>'
        "</div>"
    )
    st.markdown(header_html, unsafe_allow_html=True)

    for _, row in alerts.iterrows():
        patient_id = str(row.get("patient_id", ""))
        name = str(row.get("name", ""))
        alert_id = str(row.get("alert_id", ""))
        alert_type = str(row.get("alert_type", ""))
        category = str(row.get("category", ""))
        description = str(row.get("description", ""))
        priority = str(row.get("priority", ""))
        status = str(row.get("status", ""))
        created_at = _format_date(row.get("created_at"))

        safe_name = html.escape(name) if name else "-"
        safe_pid = quote(patient_id, safe="")
        safe_type = html.escape(alert_type)
        safe_desc = html.escape(description)
        safe_priority = html.escape(priority)
        safe_status = html.escape(status)

        # Patient name is rendered as a navigation link that triggers the same
        # query-param flow used on the Pacientes page, so the click on the
        # name opens the patient record without a separate button.
        paciente_html = (
            f'<a class="alertas-name-link" '
            f'href="?nav=Ficha%20do%20Paciente&patient_id={safe_pid}" '
            f'target="_self" rel="noopener">{safe_name}</a>'
        )

        # Phase 5: pill da categoria (so' "Frequência" tem classe por enquanto)
        # ANTES do alert_type para destacar visualmente na coluna "Tipo".
        category_pill_html = ""
        cat_cls = _category_class(category)
        if cat_cls:
            category_pill_html = (
                f'<span class="alertas-badge {cat_cls}">'
                f'{html.escape(category)}'
                '</span>'
            )

        row_html = (
            '<div class="alertas-row">'
            f'<div class="alertas-cell-paciente">{paciente_html}</div>'
            f'<div class="alertas-cell-tipo">{category_pill_html}{safe_type}</div>'
            f'<div class="alertas-cell-desc">{safe_desc}</div>'
            f'<div class="alertas-cell-prio"><span class="alertas-badge {_priority_class(priority)}">{safe_priority}</span></div>'
            f'<div class="alertas-cell-data">{created_at}</div>'
            f'<div class="alertas-cell-status"><span class="alertas-badge {_status_class(status)}">{safe_status}</span></div>'
            f'<div class="alertas-cell-actions">{_render_action_buttons(alert_id, status)}</div>'
            "</div>"
        )
        st.markdown(row_html, unsafe_allow_html=True)

    st.markdown("</div>", unsafe_allow_html=True)


def _render_action_buttons(alert_id: str, status: str) -> str:
    """Renderiza os botoes de acao (Fase 6) para uma linha.

    Botoes overlay (mesmo pattern dos category tabs) -- sao retornados
    como spans com classes para CSS, e o ``st.button`` real e'
    renderizado DEPOIS pela :func:`_render_action_overlay`.
    Esta funcao so' retorna a representacao visual.
    """
    normalized = (status or "").lower().strip()
    items = []

    if normalized == "open":
        items.append(("Justificar", "primary", f"alertas_justify_{alert_id}"))
    if normalized == "justified":
        items.append(("Fechar", "primary", f"alertas_close_{alert_id}"))
    if normalized == "closed":
        items.append(("Reabrir", "default", f"alertas_reopen_{alert_id}"))

    if not items:
        return ""

    spans = "".join(
        f'<span class="alertas-action-pill alertas-action-{variant}" '
        f'data-key="{html.escape(key)}">{html.escape(label)}</span>'
        for label, variant, key in items
    )
    return f'<div class="alertas-actions">{spans}</div>'


def _render_action_overlay(alerts: pd.DataFrame) -> None:
    """Renderiza os ``st.button`` reais para cada acao (Fase 6).

    Espelha o pattern de :func:`_render_category_tabs`: botoes
    transparentes overlaying os ``span`` rendered por
    :func:`_render_action_buttons`. Cada acao abre um expander
    correspondente (Justificar / Reabrir / Ver historico).
    """
    if alerts.empty:
        return
    # Coletar unique (alert_id, status) para evitar duplicar botoes.
    rows = alerts[["alert_id", "status"]].drop_duplicates()
    for _, row in rows.iterrows():
        alert_id = str(row.get("alert_id", ""))
        status = str(row.get("status", "")).lower().strip()
        if not alert_id:
            continue
        if status == "open":
            if st.button(
                "Justificar",
                key=f"alertas_justify_{alert_id}",
                help="Abrir formulario de justificativa",
            ):
                _open_justification_form(alert_id)
        elif status == "justified":
            if st.button(
                "Fechar",
                key=f"alertas_close_{alert_id}",
                help="Fechar alerta justificado",
            ):
                _close_alert_action(alert_id)
        elif status == "closed":
            if st.button(
                "Reabrir",
                key=f"alertas_reopen_{alert_id}",
                help="Reabrir alerta fechado",
            ):
                _open_reopen_form(alert_id)


def _open_justification_form(alert_id: str) -> None:
    """Abre expander com form de justificativa (Fase 6, D-Actor).

    Validators (pure, N7 E5) -- boundary (N7 E6) so' persiste apos
    validacao OK. ``st.session_state["alertas_justify_target"]``
    guarda o alert_id selecionado ate' o submit.
    """
    st.session_state["alertas_justify_target"] = alert_id


def _close_alert_action(alert_id: str) -> None:
    """Abre expander para fechar alerta justificado (Fase 6)."""
    st.session_state["alertas_close_target"] = alert_id


def _open_reopen_form(alert_id: str) -> None:
    """Abre expander para reabrir alerta fechado (Fase 6, D-Reopen)."""
    st.session_state["alertas_reopen_target"] = alert_id


def _render_justification_form(alert: dict) -> None:
    """Expander com form de justificativa (Fase 6).

    Args:
      alert: ``dict`` com pelo menos ``alert_id``, ``patient_id``,
        ``category``, ``severity``, ``expected_date``.
    """
    alert_id = str(alert.get("alert_id", ""))
    with st.expander(f"Justificar alerta {alert_id}", expanded=False):
        st.write(
            f"**Paciente:** {alert.get('patient_id', '')}  |  "
            f"**Categoria:** {alert.get('category', '')}  |  "
            f"**Severidade:** {alert.get('severity', '')}"
        )
        actor = st.text_input(
            "Quem está justificando?",
            key=f"alertas_actor_{alert_id}",
        )
        text = st.text_area(
            "Motivo (>=10 chars, tag: viagem / remarcacao / erro / outro)",
            key=f"alertas_text_{alert_id}",
        )
        if st.button("Confirmar justificativa", key=f"alertas_submit_{alert_id}"):
            _handle_justification_submit(alert_id, actor, text)


def _handle_justification_submit(alert_id: str, actor: str, text: str) -> None:
    """Submit da justificativa (Fase 6) -- pure + boundary.

    Valida via :func:`src.alerts.justification.validate_justification`
    + :func:`src.alerts.workflow.next_status`, e so' entao chama
    boundary (N7 E6). Boundary falha -> ``st.error`` PT-BR.
    Sucesso -> ``st.success`` + ``st.rerun``.
    """
    # Lazy imports (UI -- preserva cold start).
    from src.alerts import (
        append_audit_entry,
        validate_justification,
    )
    from src.alerts.workflow import next_status
    from src.data_layer import load_table, update_row

    ok, err = validate_justification(text, actor)
    if not ok:
        st.error(err)
        return

    new_status, err = next_status(
        "open", "justify",
        justification_text=text, actor=actor,
    )
    if err:
        st.error(err)
        return

    # Boundary write (N7 E6 -- nunca levanta). Erro do data layer NAO
    # quebra a UI -- logger.error ja' foi chamado upstream.
    try:
        alerts_df = load_table("alerts")
        if alerts_df.empty or "alert_id" not in alerts_df.columns:
            st.error(
                "Não foi possível localizar o alerta no data layer. "
                "Contate o administrador."
            )
            return
        # update_row com update_row; falhar vira st.error.
        update_row(
            "alerts", "alert_id", alert_id,
            {
                "status": new_status,
                "justification_text": text,
                "justification_by": actor,
                "justification_at": pd.Timestamp.now().isoformat(sep=" ", timespec="seconds"),
            },
        )
    except (FileNotFoundError, PermissionError, OSError) as exc:
        st.error(
            f"Erro de I/O ao persistir justificativa: {exc}. "
            "Tente novamente ou contate o administrador."
        )
        return
    except (ValueError, TypeError, KeyError) as exc:
        st.error(
            f"Dados inválidos ao persistir justificativa: {exc}. "
            "Verifique o schema de alerts."
        )
        return

    # Audit (D9 + D11 -- boundary, N7 E6).
    rows_written = append_audit_entry(
        alert_id=alert_id,
        action="justified",
        actor=actor,
        payload={
            "old_status": "open",
            "new_status": new_status,
            "justification_text": text,
        },
    )
    if rows_written == 0:
        st.warning(
            "Justificativa persistida, mas auditoria não registrada. "
            "Consulte logs do data layer."
        )

    st.success(f"Alerta {alert_id} justificado.")
    st.session_state.pop("alertas_justify_target", None)
    st.rerun()


def _render_close_form(alert: dict) -> None:
    """Expander para fechar alerta justificado (Fase 6)."""
    alert_id = str(alert.get("alert_id", ""))
    with st.expander(f"Fechar alerta {alert_id}", expanded=False):
        st.write(
            f"**Justificativa atual:** {alert.get('justification_text', '')}"
        )
        actor = st.text_input(
            "Quem está fechando?",
            key=f"alertas_close_actor_{alert_id}",
        )
        if st.button("Confirmar fechamento", key=f"alertas_close_submit_{alert_id}"):
            _handle_close_submit(alert_id, actor, alert.get("justification_text", ""))


def _handle_close_submit(alert_id: str, actor: str, justification_text: str) -> None:
    """Submit do fechamento (Fase 6) -- pure + boundary."""
    if not (actor or "").strip():
        st.error("Informe quem está fechando.")
        return
    from src.alerts import append_audit_entry
    from src.alerts.workflow import next_status
    from src.data_layer import update_row

    new_status, err = next_status("justified", "close", actor=actor)
    if err:
        st.error(err)
        return

    try:
        update_row(
            "alerts", "alert_id", alert_id,
            {"status": new_status},
        )
    except (FileNotFoundError, PermissionError, OSError, ValueError, TypeError, KeyError) as exc:
        st.error(f"Erro ao fechar alerta: {exc}")
        return

    append_audit_entry(
        alert_id=alert_id,
        action="closed",
        actor=actor,
        payload={"old_status": "justified", "new_status": new_status},
    )
    st.success(f"Alerta {alert_id} fechado.")
    st.session_state.pop("alertas_close_target", None)
    st.rerun()


def _render_reopen_form(alert: dict) -> None:
    """Expander para reabrir alerta fechado (Fase 6, D-Reopen)."""
    alert_id = str(alert.get("alert_id", ""))
    with st.expander(f"Reabrir alerta {alert_id}", expanded=False):
        actor = st.text_input(
            "Quem está reabrindo?",
            key=f"alertas_reopen_actor_{alert_id}",
        )
        reason = st.text_area(
            "Motivo da reabertura (>=10 chars)",
            key=f"alertas_reopen_reason_{alert_id}",
        )
        if st.button("Confirmar reabertura", key=f"alertas_reopen_submit_{alert_id}"):
            _handle_reopen_submit(alert_id, actor, reason)


def _handle_reopen_submit(alert_id: str, actor: str, reason: str) -> None:
    """Submit da reabertura (Fase 6, D-Reopen) -- pure + boundary."""
    from src.alerts import append_audit_entry, validate_reopen_reason
    from src.alerts.workflow import next_status
    from src.data_layer import update_row

    ok, err = validate_reopen_reason(reason)
    if not ok:
        st.error(err)
        return

    if not (actor or "").strip():
        st.error("Informe quem está reabrindo.")
        return

    new_status, err = next_status("closed", "reopen", reopen_reason=reason, actor=actor)
    if err:
        st.error(err)
        return

    try:
        update_row(
            "alerts", "alert_id", alert_id,
            {
                "status": new_status,  # "open"
                "reopen_reason": reason,
                "justification_text": None,  # reset (D-Reopen)
            },
        )
    except (FileNotFoundError, PermissionError, OSError, ValueError, TypeError, KeyError) as exc:
        st.error(f"Erro ao reabrir alerta: {exc}")
        return

    # D-Reopen: 2 audit entries: 'reopened' + 'open' (mesmo timestamp).
    from datetime import datetime
    ts = datetime.now().isoformat(sep=" ", timespec="seconds")
    append_audit_entry(
        alert_id=alert_id,
        action="reopened",
        actor=actor,
        payload={"old_status": "closed", "reopen_reason": reason},
    )
    append_audit_entry(
        alert_id=alert_id,
        action="open",
        actor=actor,
        payload={"reopen_reason": reason, "timestamp_reset": ts},
    )
    st.success(f"Alerta {alert_id} reaberto (status resetado para 'open').")
    st.session_state.pop("alertas_reopen_target", None)
    st.rerun()


def _render_history_expander(alert_id: str) -> None:
    """Expander com historico de audit (Fase 6, D9 + D11)."""
    with st.expander(f"Histórico do alerta {alert_id}", expanded=False):
        from src.alerts import read_audit_history

        history = read_audit_history(alert_id)
        if history.empty:
            st.write("Sem histórico registrado.")
            return
        st.dataframe(
            history[["timestamp", "action", "actor"]],
            hide_index=True,
            use_container_width=True,
        )
        for _, row in history.iterrows():
            with st.expander(
                f"{row.get('timestamp', '')} — {row.get('action', '')}",
                expanded=False,
            ):
                st.code(str(row.get("payload", "{}")), language="json")


def _render_secondary_filters(alerts: pd.DataFrame) -> None:
    priority_options = ["Todas", "Alta", "Média", "Baixa"]
    cols = st.columns([1, 1, 1.4, 1.4])
    cols[0].selectbox("Prioridade", priority_options, key="alertas_priority")
    # ``alertas_status`` legado (PT-BR livre do Caminho B) continua.
    status_options = ["Todos"] + sorted(alerts["status"].dropna().unique().tolist())
    cols[1].selectbox("Status (legado)", status_options, key="alertas_status")
    cols[2].text_input("Buscar paciente", placeholder="Buscar por nome...", key="alertas_query")


def render(data):
    _ensure_state()
    st.markdown(_alertas_css(), unsafe_allow_html=True)

    st.markdown('<h1 class="alertas-page-title">Alertas</h1>', unsafe_allow_html=True)
    st.markdown(
        '<p class="alertas-caption">MVP Jornada Clínica — alertas gerados a partir da matriz §9, com workflow de justificativa (Fase 5 + 6).</p>',
        unsafe_allow_html=True,
    )

    patients = data["patients"][["patient_id", "name"]]
    alerts = data["alerts"].merge(patients, on="patient_id", how="left")

    _render_category_tabs(alerts)
    _render_status_tabs(alerts)
    _render_secondary_filters(alerts)
    filtered = _apply_filters(alerts)
    _render_table(filtered)
    _render_action_overlay(filtered)

    # Forms de workflow (Fase 6) -- abertos quando usuario clica nos
    # botoes de acao. Lazy load do alerta pelo ``alert_id`` -- usa
    # ``data["alerts"]`` direto (mesma fonte do CSV) para preservar
    # o caminho offline e funcionar em AppTest sem stubs adicionais.
    alerts_full = data["alerts"]
    if not alerts_full.empty and "alert_id" in alerts_full.columns:
        alerts_by_id = {
            a.get("alert_id"): a
            for a in alerts_full.to_dict(orient="records")
        }

        target = st.session_state.pop("alertas_justify_target", None)
        if target and target in alerts_by_id:
            _render_justification_form(alerts_by_id[target])

        target = st.session_state.pop("alertas_close_target", None)
        if target and target in alerts_by_id:
            _render_close_form(alerts_by_id[target])

        target = st.session_state.pop("alertas_reopen_target", None)
        if target and target in alerts_by_id:
            _render_reopen_form(alerts_by_id[target])

        # Historico -- sempre visivel para alertas MVP com prefix
        # ``jorn_*`` (Fase 6 -- convivência com Caminho B ``freq_*``).
        if not filtered.empty:
            with st.expander("Histórico de auditoria", expanded=False):
                for _, row in filtered.iterrows():
                    aid = str(row.get("alert_id", ""))
                    if aid.startswith("jorn_"):
                        _render_history_expander(aid)

    # Footer link: resets the secondary filters and category, matching the
    # "Ver todos os alertas →" affordance shown in the layout reference.
    st.markdown('<div class="alertas-footer">', unsafe_allow_html=True)
    if st.button(
        "Ver todos os alertas →",
        key="alertas_view_all",
    ):
        st.session_state["alertas_category"] = "Todos"
        st.session_state["alertas_status_tab"] = "Todos"
        st.session_state["alertas_priority"] = "Todas"
        st.session_state["alertas_status"] = "Todos"
        st.session_state["alertas_query"] = ""
        st.rerun()
    st.markdown("</div>", unsafe_allow_html=True)
