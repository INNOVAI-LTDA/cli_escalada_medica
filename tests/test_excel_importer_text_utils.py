"""Tests for ``src/excel_importer/text_utils`` (Fase 2).

Pure PT-BR datetime + fragment-splitting helpers. No I/O, no fixtures.
"""
from __future__ import annotations

from datetime import datetime

import pytest

from src.excel_importer.text_utils import (
    ExcelImportError,
    parse_br_datetime,
    parse_br_datetime_range,
    split_fragments,
)


# ---------------------------------------------------------------------------
# parse_br_datetime
# ---------------------------------------------------------------------------


def test_parse_br_datetime_with_time() -> None:
    """``"13/11/2025 08:30"`` parses to a datetime with both date + time."""
    assert parse_br_datetime("13/11/2025 08:30") == datetime(2025, 11, 13, 8, 30)


def test_parse_br_datetime_with_seconds() -> None:
    """``"13/11/2025 08:30:00"`` accepts seconds."""
    assert parse_br_datetime("13/11/2025 08:30:00") == datetime(2025, 11, 13, 8, 30, 0)


def test_parse_br_datetime_date_only() -> None:
    """``"13/11/2025"`` (date only) parses to midnight."""
    assert parse_br_datetime("13/11/2025") == datetime(2025, 11, 13, 0, 0)


def test_parse_br_datetime_iso_format() -> None:
    """ISO format (``2025-11-13`` / ``2025-11-13 08:30``) is also accepted."""
    assert parse_br_datetime("2025-11-13") == datetime(2025, 11, 13, 0, 0)
    assert parse_br_datetime("2025-11-13 08:30:00") == datetime(2025, 11, 13, 8, 30)


def test_parse_br_datetime_strips_whitespace() -> None:
    """Leading/trailing whitespace is tolerated."""
    assert parse_br_datetime("  13/11/2025 08:30  ") == datetime(2025, 11, 13, 8, 30)


def test_parse_br_datetime_invalid_raises_pt_br() -> None:
    """Unparseable input raises ``ExcelImportError`` with PT-BR message."""
    with pytest.raises(ExcelImportError) as exc_info:
        parse_br_datetime("not a date")
    assert "nao reconhecido" in str(exc_info.value).lower() or "reconhecido" in str(exc_info.value)


def test_parse_br_datetime_empty_raises() -> None:
    """Empty / None input raises (defensive)."""
    with pytest.raises(ExcelImportError):
        parse_br_datetime("")
    with pytest.raises(ExcelImportError):
        parse_br_datetime("   ")
    with pytest.raises(ExcelImportError):
        parse_br_datetime(None)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# parse_br_datetime_range
# ---------------------------------------------------------------------------


def test_parse_range_with_full_start_and_end() -> None:
    """``"13/11/2025 08:30 - 09:30"`` → start + end (same date)."""
    start, end = parse_br_datetime_range("13/11/2025 08:30 - 09:30")
    assert start == datetime(2025, 11, 13, 8, 30)
    assert end == datetime(2025, 11, 13, 9, 30)


def test_parse_range_with_full_dates() -> None:
    """Range where end has full date: ``"13/11/2025 22:00 - 14/11/2025 02:00"``."""
    start, end = parse_br_datetime_range("13/11/2025 22:00 - 14/11/2025 02:00")
    assert start == datetime(2025, 11, 13, 22, 0)
    assert end == datetime(2025, 11, 14, 2, 0)


def test_parse_range_without_separator_returns_none_end() -> None:
    """A plain datetime (no range separator) returns ``(start, None)``."""
    start, end = parse_br_datetime_range("13/11/2025 08:30")
    assert start == datetime(2025, 11, 13, 8, 30)
    assert end is None


def test_parse_range_tolerates_em_dash() -> None:
    """Unicode dashes (–, —) work as range separators too."""
    start, end = parse_br_datetime_range("13/11/2025 08:30 — 09:30")
    assert start == datetime(2025, 11, 13, 8, 30)
    assert end == datetime(2025, 11, 13, 9, 30)


def test_parse_range_invalid_end_raises_pt_br() -> None:
    """End time that's neither a date nor HH:MM raises PT-BR error."""
    with pytest.raises(ExcelImportError) as exc_info:
        parse_br_datetime_range("13/11/2025 08:30 - invalid")
    assert "malformado" in str(exc_info.value).lower()


def test_parse_range_empty_raises() -> None:
    """Empty range input raises."""
    with pytest.raises(ExcelImportError):
        parse_br_datetime_range("")


# ---------------------------------------------------------------------------
# split_fragments
# ---------------------------------------------------------------------------


def test_split_two_fragments() -> None:
    """Two comma-separated fragments split cleanly."""
    assert split_fragments("Injetáveis IM - Plano, 1ª Sessão IM") == [
        "Injetáveis IM - Plano",
        "1ª Sessão IM",
    ]


def test_split_many_fragments() -> None:
    """Many fragments in one cell all split out, in order."""
    fragments = split_fragments(
        "Medicamentos (Tirzerp + Ativos Emagrecimento) - Plano, "
        "Injetáveis IM - Plano, "
        "Injetáveis EV - Plano, "
        "1ª Sessão EV, "
        "1ª Sessão EV - 2, "
        "1ª Sessão IM, "
        "1ª Sessão SC",
    )
    assert fragments == [
        "Medicamentos (Tirzerp + Ativos Emagrecimento) - Plano",
        "Injetáveis IM - Plano",
        "Injetáveis EV - Plano",
        "1ª Sessão EV",
        "1ª Sessão EV - 2",
        "1ª Sessão IM",
        "1ª Sessão SC",
    ]


def test_split_drops_empty_fragments() -> None:
    """Consecutive commas or leading/trailing commas yield no empty entries."""
    assert split_fragments(", , Injetáveis IM - Plano, ,") == [
        "Injetáveis IM - Plano",
    ]


def test_split_strips_whitespace_per_fragment() -> None:
    """Whitespace around each fragment is stripped."""
    assert split_fragments("  A - Plano  ,  1ª Sessão IM  ") == [
        "A - Plano",
        "1ª Sessão IM",
    ]


def test_split_handles_leading_space_on_first_fragment() -> None:
    """The Cliente's r04 row has ``" Medicamentos(...)..."`` with a leading
    space; the splitter must strip it.
    """
    fragments = split_fragments(
        " Medicamentos (Tirzerp + Ativos Emagrecimento) - Plano, "
        "Injetáveis IM - Plano",
    )
    assert fragments[0] == "Medicamentos (Tirzerp + Ativos Emagrecimento) - Plano"


def test_split_empty_returns_empty() -> None:
    """Empty / None input returns empty list."""
    assert split_fragments("") == []
    assert split_fragments("   ") == []
    assert split_fragments(None) == []  # type: ignore[arg-type]


def test_split_single_fragment_returns_one() -> None:
    """A single fragment (no comma) returns a 1-element list."""
    assert split_fragments("Acompanhamento Profissional - Plano") == [
        "Acompanhamento Profissional - Plano",
    ]