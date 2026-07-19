"""Importar Agendamentos (Excel) page.

Fase 7 do MVP Jornada Clinica: pagina dedicada para importar
workbooks .xlsx de agendamentos via :func:`render_importar_excel_wizard`.

A pagina e' minima (1 tela, 3 estagios -- upload/read/preview/import).
Casos de uso fora desse wizard (e.g. CLI para operacoes em batch) vao
via :mod:`scripts.import_excel_schedule`.
"""
from __future__ import annotations

import streamlit as st


def render(data) -> None:
    """Render da pagina. ``data`` e' ignorado -- o wizard opera contra
    o data layer via :func:`src.data_layer` diretamente, e o data
    recarregado vem via cache apos o import.
    """
    # Lazy import: o wizard so' importa openpyxl dentro da callback
    # "Ler Excel", entao esta pagina nao pesa o cold start.
    from src.components.importar_excel_wizard import render_importar_excel_wizard

    render_importar_excel_wizard()
