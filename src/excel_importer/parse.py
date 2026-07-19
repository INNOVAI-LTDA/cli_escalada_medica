"""Parse an MVP Jornada Clínica Excel workbook into ``AppointmentDraft`` rows.

This module owns the **only** ``openpyxl`` import in the package — kept
lazy (inside the function body) to preserve Streamlit cold start per the
N7 catalog entry in ``docs/exception_catalog.md`` §12.3.

Pure parsing:
- No writes to the data layer.
- No Streamlit dep.
- All errors are PT-BR ``ExcelImportError`` raised from
  :mod:`text_utils`.

The workbook is expected to be a single sheet (``Planilha1``) with at
least these columns (accent-tolerant via :func:`plan_catalog.strip_accents`):

- ``Código`` (PK for idempotency)
- ``Paciente`` (raw; resolved to ``patient_id`` in :mod:`persist`)
- ``Telefone`` (optional)
- ``Origem`` (optional, unused today)
- ``Orçamento`` (optional, comma-separated budget codes)
- ``Data`` (``"DD/MM/YYYY HH:MM - HH:MM"``)
- ``Agendamento`` (comma-separated fragments)

Missing required columns raise ``ExcelImportError`` (PT-BR).
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import IO, Union

from .plan_catalog import strip_accents
from .text_utils import (
    ExcelImportError,
    parse_br_datetime_range,
    split_fragments,
)
from .types import AppointmentDraft

logger = logging.getLogger(__name__)


# Canonical header keys (post-normalization). The workbook's headers may
# have accents / capitalization differences — we strip accents and
# lowercase before comparing.
_REQUIRED_HEADERS: tuple[str, ...] = (
    "codigo",   # Código
    "data",     # Data
    "agendamento",  # Agendamento
)
_OPTIONAL_HEADERS: tuple[str, ...] = (
    "paciente",  # Paciente
    "telefone",  # Telefone
    "orcamento",  # Orçamento
    "origem",    # Origem
)


def _normalize_header(value: object) -> str:
    """Lowercase + accent-fold for header comparison."""
    if value is None:
        return ""
    return strip_accents(str(value).strip().lower())


def _validate_headers(headers: list[str]) -> None:
    """Raise ``ExcelImportError`` (PT-BR) if any required header is missing.

    ``headers`` is the post-normalization list (lowercase + accent-folded).
    """
    missing = [h for h in _REQUIRED_HEADERS if h not in headers]
    if missing:
        readable = ", ".join(missing)
        raise ExcelImportError(
            f"Colunas obrigatorias ausentes na planilha: {readable}. "
            "Esperado: Código, Data, Agendamento (e idealmente Paciente, "
            "Telefone, Origem, Orçamento)."
        )


def _read_workbook(source: Union[str, Path, IO[bytes]]):
    """Open the workbook via openpyxl (lazy import)."""
    try:
        import openpyxl  # lazy per N7 catalog §12.3
    except ImportError as exc:  # pragma: no cover - import guard
        raise ExcelImportError(
            "Biblioteca openpyxl nao disponivel. "
            "Instale com: pip install openpyxl"
        ) from exc
    try:
        wb = openpyxl.load_workbook(source, read_only=True, data_only=True)
    except Exception as exc:
        # openpyxl raises a zoo of exceptions (InvalidFileException,
        # zipfile.BadZipFile, FileNotFoundError, PermissionError).
        # We normalize them into ExcelImportError (PT-BR).
        type_name = type(exc).__name__
        raise ExcelImportError(
            f"Arquivo Excel invalido ou corrompido: {type_name}. "
            "Verifique se e um .xlsx legitimo."
        ) from exc
    return wb


def parse_xlsx(
    source: Union[str, Path, IO[bytes]],
    *,
    logger: logging.Logger | None = None,
) -> list[AppointmentDraft]:
    """Parse an MVP Excel workbook into a list of :class:`AppointmentDraft`.

    Args:
        source: File path (``str`` / ``Path``) or file-like object
            (``io.BytesIO``, ``UploadFile``).
        logger: Optional logger for PT-BR messages (defaults to module
            logger).

    Returns:
        List of :class:`AppointmentDraft` for every data row whose
        ``Código`` and ``Data`` parsed successfully. Rows that fail to
        parse are logged + skipped — never raised.

    Raises:
        ExcelImportError: When the workbook is unreadable or the
        required columns (``Código``, ``Data``, ``Agendamento``) are
        missing. Headers missing → caller should treat as a hard error;
        per-row bad data is logged + skipped.
    """
    log = logger or logging.getLogger(__name__)
    wb = _read_workbook(source)
    try:
        ws = wb.active
        if ws is None:
            raise ExcelImportError("Planilha vazia ou sem aba ativa.")

        # Read header row.
        header_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), None)
        if not header_row:
            raise ExcelImportError("Planilha sem linha de cabecalho.")
        normalized_headers = [_normalize_header(h) for h in header_row]
        _validate_headers(normalized_headers)

        # Index headers → column positions.
        idx = {h: i for i, h in enumerate(normalized_headers)}

        drafts: list[AppointmentDraft] = []
        rows_iter = ws.iter_rows(min_row=2, values_only=True)
        for row_idx, row in enumerate(rows_iter, start=2):
            if row is None:
                continue
            try:
                draft = _row_to_draft(row, idx, log, row_idx)
            except ExcelImportError as exc:
                log.warning(
                    "Linha %d ignorada: %s", row_idx, exc,
                )
                continue
            if draft is not None:
                drafts.append(draft)
        return drafts
    finally:
        try:
            wb.close()
        except Exception:  # pragma: no cover - best-effort close
            pass


def _row_to_draft(
    row: tuple,
    idx: dict[str, int],
    log: logging.Logger,
    row_idx: int,
) -> AppointmentDraft | None:
    """Convert one Excel row to an :class:`AppointmentDraft`, or ``None`` if skipped.

    Returns ``None`` only when the row has no parseable content at all
    (all empty / ``None``). A row with content that fails a single field
    raises ``ExcelImportError`` (caller logs + skips).
    """
    def cell(col: str) -> object:
        pos = idx.get(col)
        if pos is None or pos >= len(row):
            return None
        return row[pos]

    # All-empty row? Skip silently.
    if all(_is_blank(cell(c)) for c in _REQUIRED_HEADERS):
        return None

    codigo_raw = cell("codigo")
    if codigo_raw is None or _is_blank(codigo_raw):
        raise ExcelImportError("Coluna 'Codigo' vazia.")
    codigo = str(int(codigo_raw)) if isinstance(codigo_raw, (int, float)) else str(codigo_raw).strip()
    if not codigo:
        raise ExcelImportError("Coluna 'Codigo' vazia apos normalizacao.")

    data_raw = cell("data")
    if data_raw is None or _is_blank(data_raw):
        raise ExcelImportError("Coluna 'Data' vazia.")
    start_dt, end_dt = parse_br_datetime_range(str(data_raw))

    age_raw = cell("agendamento")
    if age_raw is None or _is_blank(age_raw):
        raise ExcelImportError("Coluna 'Agendamento' vazia.")
    fragments = split_fragments(str(age_raw))

    paciente_raw = _cell_str(cell("paciente"))
    telefone = _cell_str(cell("telefone"))
    orcamento_raw = _cell_str(cell("orcamento"))

    return AppointmentDraft(
        appointment_code=codigo,
        paciente_raw=paciente_raw or "",
        telefone=telefone,
        orcamento_raw=orcamento_raw,
        start_dt=start_dt,
        end_dt=end_dt,
        fragments=fragments,
    )


def _is_blank(value: object) -> bool:
    """True if value is ``None``, empty string, or whitespace-only."""
    if value is None:
        return True
    if isinstance(value, float):
        import math
        return math.isnan(value)
    return not str(value).strip()


def _cell_str(value: object) -> str | None:
    """Best-effort stringification of a cell value, ``None`` if blank."""
    if value is None:
        return None
    if isinstance(value, float):
        import math
        if math.isnan(value):
            return None
    s = str(value).strip()
    return s if s else None


__all__ = [
    "parse_xlsx",
]