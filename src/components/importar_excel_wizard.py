"""Excel import wizard for the Agendamentos page.

Minimal 3-stage flow (MVP Jornada Clinica -- Fase 7):

  1. **Upload**: ``st.file_uploader`` aceita 1 arquivo ``.xlsx``
     do tipo ``Agendamentos``. Fora de qualquer ``st.form`` (file
     uploaders nao podem ser nested).
  2. **Preview**: clique em "Ler Excel" -- o wizard faz o parse
     via :func:`src.excel_importer.parse.parse_xlsx`, classifica
     cada fragmento via :func:`src.excel_importer.classify.classify_fragments`,
     e mostra uma tabela ``st.dataframe`` com 1 row por agendamento:
     ``Data | Codigo | In_Scope_Items | Out_of_Scope | Reasons``.
  3. **Importar tudo**: chama :func:`src.excel_importer.persist.persist_drafts`
     com a lista de pares ``(draft, classifications)`` na MESMA ORDEM
     do workbook. Se o paciente foi resolvido, abre a Ficha dele via
     :func:`src.navigation.open_patient` (deep-link, igual ao PDF
     wizard).

Cold start:
  ``openpyxl`` e' lazy -- importado dentro da callback "Ler Excel"
  para nao pesar o cold start do Streamlit. Se o pacote nao estiver
  instalado, o wizard captura o ``ImportError`` e mostra uma
  mensagem clara em PT-BR.

Idempotencia:
  :func:`persist_drafts` ja' e' idempotente em
  ``(appointment_code, appointment_start)``. Re-importar a mesma
  planilha e' no-op (a wizard usa o mesmo contador
  ``appointments_idempotent_skipped`` para o resumo).

N7 (exception handling):
  Todos os ``try/except`` capturam erros especificos e logam em
  PT-BR via ``logging``. O usuario nunca ve' stacktrace bruto --
  apenas mensagens de status e o resumo da importacao.

LGPD:
  Nenhum dado pessoal do workbook e' logado. Apenas contadores e
  IDs sinteticos vao para o ``logging.info`` -- segue o padrao do
  PDF wizard.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import pandas as pd
import streamlit as st

from src.components.empty_states import render_empty
from src.navigation import open_patient

logger = logging.getLogger(__name__)

_UPLOADER_KEY = "import_excel_files"
_READ_BUTTON_KEY = "import_excel_read"
_IMPORT_BUTTON_KEY = "import_excel_import"
_PREVIEW_KEY = "import_excel_preview"
_PATIENT_KEY = "import_excel_patient_id"
_TS_KEY = "import_excel_started_at"


def _now_ts() -> str:
    """ISO-ish timestamp for log filenames."""
    return time.strftime("%Y%m%dT%H%M%S")


def _wizard_css() -> str:
    """CSS minimo para o shell do wizard -- segue o padrao do PDF wizard."""
    return """
        <style>
            .import-excel-shell {
                border: 1px solid #e5e7eb;
                border-radius: 0.75rem;
                padding: 1.25rem 1.5rem;
                background-color: #ffffff;
            }
            .import-excel-title {
                margin: 0 0 0.5rem;
                font-size: 1.18rem;
                font-weight: 700;
                color: #1f2937;
            }
            .import-excel-subtitle {
                margin: 0 0 1rem;
                font-size: 0.92rem;
                color: #4b5563;
            }
            .import-excel-section {
                margin: 1rem 0 0.5rem;
                font-size: 0.95rem;
                font-weight: 600;
                color: #374151;
            }
        </style>
    """


def _build_preview_rows(
    drafts,
    classifications_by_draft: list[list],
) -> pd.DataFrame:
    """Constroi a tabela de preview.

    Args:
        drafts: lista de :class:`AppointmentDraft`.
        classifications_by_draft: lista paralela, mesma ordem, com
            a lista de :class:`FragmentClassification` por draft.

    Returns:
        DataFrame com colunas: ``Data``, ``Codigo``, ``Paciente``,
        ``In_Scope_Items``, ``Out_of_Scope``, ``Reasons``.
    """
    rows = []
    for draft, classifications in zip(drafts, classifications_by_draft):
        # Lista de plan_item_ids unicos in-scope para esse draft.
        in_scope_ids: list[str] = []
        for c in classifications:
            for pid in c.plan_item_ids:
                if pid not in in_scope_ids:
                    in_scope_ids.append(pid)
        # Reasons de out-of-scope (ex.: "avulsa", "pre_pos").
        reasons: list[str] = []
        for c in classifications:
            if c.out_of_scope_reason:
                reasons.append(c.out_of_scope_reason)
        rows.append({
            "Data": draft.start_dt.strftime("%d/%m/%Y %H:%M") if draft.start_dt else "",
            "Codigo": draft.appointment_code or "",
            "Paciente": draft.paciente_raw or "",
            "In_Scope_Items": ", ".join(in_scope_ids) if in_scope_ids else "—",
            "Out_of_Scope": "sim" if reasons else "não",
            "Reasons": ", ".join(reasons) if reasons else "",
        })
    return pd.DataFrame(rows)


def _handle_read_click(uploaded_file) -> None:
    """Callback do botao "Ler Excel". Faz parse + classify e guarda
    no session_state. NUNCA toca o data layer -- o usuario precisa
    revisar e clicar "Importar tudo".
    """
    st.session_state[_TS_KEY] = _now_ts()
    try:
        # Lazy import: openpyxl e' optional, pesado, e nao deve
        # pesar o cold start do Streamlit.
        from src.excel_importer.classify import classify_fragments
        from src.excel_importer.parse import parse_xlsx

        # Streamlit uploaded file: save to a temp path because
        # openpyxl can read Path but not SpooledTemporaryFile
        # reliably across pandas versions.
        tmp_dir = Path("data") / "test_logs"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = tmp_dir / f"excel_upload_{_now_ts()}.xlsx"
        tmp_path.write_bytes(uploaded_file.getbuffer())

        try:
            drafts = parse_xlsx(tmp_path)
        finally:
            # Cleanup defensivo: apaga o arquivo temporario mesmo
            # em caso de erro no parse.
            try:
                tmp_path.unlink()
            except OSError:
                pass

        if not drafts:
            st.session_state[_PREVIEW_KEY] = None
            st.session_state[_PATIENT_KEY] = None
            st.warning("Nenhum agendamento encontrado no workbook.")
            return

        classifications_by_draft = [
            classify_fragments(d.fragments) for d in drafts
        ]
        preview_df = _build_preview_rows(drafts, classifications_by_draft)
        # Salva tambem os drafts (sao dataclasses frozen; serializar
        # via _to_dict) + classifications (tambem dataclasses) para
        # o callback de import.
        drafts_payload = [
            {
                "appointment_code": d.appointment_code,
                "paciente_raw": d.paciente_raw,
                "telefone": d.telefone,
                "orcamento_raw": d.orcamento_raw,
                "start_dt": d.start_dt,
                "end_dt": d.end_dt,
                "fragments": list(d.fragments),
            }
            for d in drafts
        ]
        classifications_payload = [
            [
                {
                    "fragment": c.fragment,
                    "plan_item_ids": list(c.plan_item_ids),
                    "out_of_scope_reason": c.out_of_scope_reason,
                }
                for c in cls
            ]
            for cls in classifications_by_draft
        ]
        st.session_state[_PREVIEW_KEY] = {
            "drafts": drafts_payload,
            "classifications": classifications_payload,
            "df": preview_df,
        }
        # Reseta o patient_id alvo (sera preenchido no import).
        st.session_state[_PATIENT_KEY] = None
    except Exception as exc:
        logger.error(
            "Falha ao ler Excel: %s: %s", type(exc).__name__, exc,
        )
        st.session_state[_PREVIEW_KEY] = None
        st.session_state[_PATIENT_KEY] = None
        st.error(
            f"Erro ao ler o workbook: {type(exc).__name__}: {exc}. "
            "Verifique se o arquivo e' um .xlsx valido com as colunas "
            "Codigo, Data, Agendamento (e opcionalmente Paciente)."
        )


def _handle_import_click() -> None:
    """Callback do botao "Importar tudo". Persiste via persist_drafts.

    Captura erros por linha (N7 -- NUNCA aborta o batch inteiro);
    ao fim, abre a Ficha do paciente resolvido (deep-link).
    """
    preview = st.session_state.get(_PREVIEW_KEY)
    if not preview:
        st.warning("Leia o Excel primeiro antes de importar.")
        return

    try:
        from src.excel_importer.persist import persist_drafts
        from src.excel_importer.types import AppointmentDraft, FragmentClassification

        # Reconstroi as dataclasses a partir do payload serializado.
        drafts = [
            AppointmentDraft(
                appointment_code=d["appointment_code"],
                paciente_raw=d["paciente_raw"],
                telefone=d["telefone"],
                orcamento_raw=d["orcamento_raw"],
                start_dt=d["start_dt"],
                end_dt=d["end_dt"],
                fragments=list(d["fragments"]),
            )
            for d in preview["drafts"]
        ]
        classifications = [
            [
                FragmentClassification(
                    fragment=c["fragment"],
                    plan_item_ids=list(c["plan_item_ids"]),
                    out_of_scope_reason=c["out_of_scope_reason"],
                )
                for c in cls
            ]
            for cls in preview["classifications"]
        ]
        pairs = list(zip(drafts, classifications))

        summary = persist_drafts(pairs)

        # Salva o resumo no session_state para exibir depois do rerun.
        st.session_state["import_excel_last_summary"] = summary

        if summary.patient_id_resolved:
            st.session_state[_PATIENT_KEY] = summary.patient_id_resolved

        st.session_state[_PREVIEW_KEY] = None  # limpa preview

        # Deep-link para a Ficha do paciente resolvido.
        if summary.patient_id_resolved:
            open_patient(summary.patient_id_resolved)
    except Exception as exc:
        logger.error(
            "Falha ao persistir Excel: %s: %s", type(exc).__name__, exc,
        )
        st.error(
            f"Erro ao persistir os agendamentos: {type(exc).__name__}: {exc}. "
            "Verifique o data layer e tente novamente."
        )


def render_importar_excel_wizard() -> None:
    """Render do wizard minimalista (1 tela, 3 estagios)."""
    st.markdown(_wizard_css(), unsafe_allow_html=True)
    st.markdown(
        '<div class="import-excel-shell">'
        '<p class="import-excel-title">Importar agendamentos do Excel</p>'
        '<p class="import-excel-subtitle">Selecione a planilha .xlsx (Agendamentos) '
        'e revise o preview antes de persistir.</p>',
        unsafe_allow_html=True,
    )

    uploaded = st.file_uploader(
        "Selecione a planilha .xlsx",
        type=["xlsx"],
        accept_multiple_files=False,
        key=_UPLOADER_KEY,
    )
    if not uploaded:
        st.markdown("</div>", unsafe_allow_html=True)
        render_empty("Selecione um arquivo .xlsx para comecar.")
        return

    st.button(
        "Ler Excel",
        key=_READ_BUTTON_KEY,
        type="primary",
        on_click=_handle_read_click,
        args=(uploaded,),
    )

    preview = st.session_state.get(_PREVIEW_KEY)
    if not preview:
        st.markdown("</div>", unsafe_allow_html=True)
        return

    st.markdown(
        '<p class="import-excel-section">Preview dos agendamentos</p>',
        unsafe_allow_html=True,
    )
    st.dataframe(preview["df"], use_container_width=True)

    n_in_scope = int((preview["df"]["Out_of_Scope"] == "não").sum())
    n_out_scope = int((preview["df"]["Out_of_Scope"] == "sim").sum())
    st.markdown(
        f"**{n_in_scope}** visitas in-scope, **{n_out_scope}** out-of-scope.",
    )

    st.button(
        "Importar tudo",
        key=_IMPORT_BUTTON_KEY,
        type="primary",
        on_click=_handle_import_click,
    )

    # Resumo da ultima importacao (se houver) -- mostrado apos rerun
    # via session_state.
    summary = st.session_state.get("import_excel_last_summary")
    if summary is not None:
        st.success(
            f"Importacao concluida: {summary.appointments_inserted} "
            f"agendamentos inseridos, {summary.appointments_idempotent_skipped} "
            f"ja' existentes (no-op), {summary.items_inserted} itens do plano "
            f"cobertos, {summary.appointments_skipped_no_code} linhas puladas."
        )
        if summary.out_of_scope_reasons:
            reasons_str = ", ".join(
                f"{r}={c}" for r, c in sorted(summary.out_of_scope_reasons.items())
            )
            st.markdown(f"**Out-of-scope reasons:** {reasons_str}.")
        if summary.patient_id_resolved:
            st.markdown(
                f"Paciente resolvido: **{summary.patient_id_resolved}**. "
                "A Ficha sera aberta em instantes."
            )
        # Limpa o resumo apos exibir (evita re-exibir no proximo rerun
        # sem nova importacao).
        st.session_state["import_excel_last_summary"] = None

    st.markdown("</div>", unsafe_allow_html=True)
