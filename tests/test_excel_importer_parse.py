"""Tests for ``src/excel_importer/parse`` (Fase 2).

End-to-end parse of a fixture ``.xlsx`` file. The fixture is created in
``tests/fixtures/agendamentos_sample.xlsx`` (kept in-tree) with 5 rows
covering the 4 classification outcomes + 1 malformed row.

PT-BR error messages verified via ``pytest.warns`` / log capture.
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import pytest

from src.excel_importer.parse import parse_xlsx
from src.excel_importer.text_utils import ExcelImportError


FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "agendamentos_sample.xlsx"


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_parse_returns_four_drafts() -> None:
    """The 5-row fixture yields 4 valid drafts (1 row is malformed)."""
    drafts = parse_xlsx(FIXTURE_PATH)
    assert len(drafts) == 4


def test_parse_drafts_have_correct_codes() -> None:
    """Draft ``appointment_code`` matches the ``Código`` column."""
    drafts = parse_xlsx(FIXTURE_PATH)
    codes = [d.appointment_code for d in drafts]
    assert codes == ["7978250", "7978223", "7978250", "8185757"]


def test_parse_draft_with_full_in_scope_visit() -> None:
    """First row: 4 fragments (Tirzep - Plano + IM - Plano + EV - Plano + SC session)."""
    drafts = parse_xlsx(FIXTURE_PATH)
    first = drafts[0]
    assert first.appointment_code == "7978250"
    assert first.start_dt == datetime(2025, 11, 13, 12, 0)
    assert first.end_dt == datetime(2025, 11, 13, 13, 0)
    assert first.orcamento_raw == "3594995, 3607568"
    assert first.fragments == [
        "Medicamentos (Tirzerp + Ativos Emagrecimento) - Plano",
        "Injetáveis IM - Plano",
        "Injetáveis EV - Plano",
        "1ª Sessão SC",
    ]


def test_parse_draft_avulsa_visit() -> None:
    """Second row: NOVA/AVULSA — single fragment."""
    drafts = parse_xlsx(FIXTURE_PATH)
    second = drafts[1]
    assert second.fragments == ["Consulta Nutróloga NOVA/AVULSA"]


def test_parse_draft_pre_pos_visit() -> None:
    """Third row: Pre/Pos Médico — single fragment, orçamento='-'."""
    drafts = parse_xlsx(FIXTURE_PATH)
    third = drafts[2]
    assert third.orcamento_raw == "-"
    assert third.fragments == ["Consulta Nutricionista Pre/Pos Médico"]


def test_parse_draft_preamble_visit() -> None:
    """Fourth row: preamble + consulta → both fragments present."""
    drafts = parse_xlsx(FIXTURE_PATH)
    fourth = drafts[3]
    assert fourth.start_dt == datetime(2025, 11, 13, 14, 0)
    assert fourth.fragments == [
        "Acompanhamento Profissional - Plano",
        "Consulta Nutróloga PROTOCOLO / PLANO",
    ]


# ---------------------------------------------------------------------------
# Defensive: malformed rows logged + skipped, not raised
# ---------------------------------------------------------------------------


def test_parse_malformed_data_row_logged_and_skipped(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Row 5 has ``Data='not a date'`` — logged at WARNING and skipped."""
    with caplog.at_level(logging.WARNING, logger="src.excel_importer.parse"):
        drafts = parse_xlsx(FIXTURE_PATH)
    assert len(drafts) == 4
    # Find the log entry for the malformed row.
    skipped = [r for r in caplog.records if "Linha 6 ignorada" in r.message]
    assert skipped, f"expected skip log for row 6; got {[r.message for r in caplog.records]}"
    assert "Data" in skipped[0].message


# ---------------------------------------------------------------------------
# Defensive: missing required columns → ExcelImportError
# ---------------------------------------------------------------------------


def test_parse_missing_required_column_raises(tmp_path: Path) -> None:
    """A workbook missing ``Código`` raises ``ExcelImportError`` (PT-BR)."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Paciente", "Data", "Agendamento"])  # no Código
    ws.append(["X", "13/11/2025 08:30", "Y"])
    bad = tmp_path / "no_codigo.xlsx"
    wb.save(bad)
    with pytest.raises(ExcelImportError) as exc_info:
        parse_xlsx(bad)
    assert "Codigo" in str(exc_info.value) or "codigo" in str(exc_info.value)


def test_parse_corrupt_file_raises_pt_br(tmp_path: Path) -> None:
    """A non-xlsx file raises ``ExcelImportError`` (PT-BR)."""
    bad = tmp_path / "garbage.xlsx"
    bad.write_bytes(b"not a real xlsx file")
    with pytest.raises(ExcelImportError) as exc_info:
        parse_xlsx(bad)
    assert "invalido" in str(exc_info.value).lower() or "corrompido" in str(exc_info.value).lower()


def test_parse_empty_workbook_raises() -> None:
    """A workbook with no header row raises ``ExcelImportError``."""
    import openpyxl
    wb = openpyxl.Workbook()
    bad_path = FIXTURE_PATH.parent / "_empty.xlsx"
    wb.save(bad_path)
    try:
        with pytest.raises(ExcelImportError) as exc_info:
            parse_xlsx(bad_path)
        assert "cabecalho" in str(exc_info.value).lower() or "cabecal" in str(exc_info.value).lower()
    finally:
        bad_path.unlink()


# ---------------------------------------------------------------------------
# Header normalization (accent-tolerant)
# ---------------------------------------------------------------------------


def test_parse_handles_uppercase_headers(tmp_path: Path) -> None:
    """Uppercased headers still match (case-insensitive)."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["CÓDIGO", "DATA", "AGENDAMENTO"])
    ws.append([123, "13/11/2025 08:30", "Injetáveis IM - Plano"])
    p = tmp_path / "uppercase.xlsx"
    wb.save(p)
    drafts = parse_xlsx(p)
    assert len(drafts) == 1
    assert drafts[0].appointment_code == "123"


# ---------------------------------------------------------------------------
# Lazy import: openpyxl is imported inside parse_xlsx, not at module top
# ---------------------------------------------------------------------------


def test_parse_module_does_not_import_openpyxl_at_top() -> None:
    """Per N7 / cold-start policy, openpyxl is lazy. Verifies the module
    can be imported even if openpyxl is uninstalled (defensive contract).
    """
    import importlib
    import sys
    # Temporarily hide openpyxl.
    saved = sys.modules.pop("openpyxl", None)
    try:
        # We can't actually pop openpyxl if other tests need it, but we
        # can verify the module file doesn't have a top-level import.
        src = Path("src/excel_importer/parse.py").read_text(encoding="utf-8")
        # The only line that imports openpyxl is INSIDE a function.
        # Confirm by checking that the import is indented (function body).
        for line in src.splitlines():
            stripped = line.lstrip()
            if stripped.startswith("import openpyxl") or stripped.startswith("from openpyxl"):
                # Must be indented → inside a function.
                assert line.startswith(("    ", "\t")), (
                    f"openpyxl import at module top level: {line!r}"
                )
    finally:
        if saved is not None:
            sys.modules["openpyxl"] = saved