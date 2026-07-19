"""MVP Jornada Clínica Excel importer — Fase 2.

Imports ``.xlsx`` workbooks of patient appointment schedules and persists
them to the data layer (``appointments`` + ``appointment_items``),
classifying each ``Agendamento`` fragment against the canonical 5-item
plan via :mod:`plan_catalog`.

Public API:
- :class:`AppointmentDraft`, :class:`FragmentClassification`,
  :class:`ExcelImportSummary` — pure types (from :mod:`types`).
- :func:`parse_xlsx` — read a workbook into a list of ``AppointmentDraft``.
- :func:`classify_fragments`, :func:`classify_row` — pure fragment
  classification.
- :func:`persist_drafts` — boundary layer (writes via the data layer).

Sub-modules:
- :mod:`plan_catalog` — canonical 5-item plan + session-suffix attribution.
- :mod:`text_utils` — PT-BR datetime parsing + fragment splitting.
- :mod:`classify` — fragment-level + row-level classification (pure).
- :mod:`parse` — workbook → ``AppointmentDraft`` list.
- :mod:`persist` — ``AppointmentDraft`` list → data layer writes.
"""
from __future__ import annotations

from .types import (
    AppointmentDraft,
    ExcelImportSummary,
    FragmentClassification,
)

__all__ = [
    "AppointmentDraft",
    "ExcelImportSummary",
    "FragmentClassification",
]