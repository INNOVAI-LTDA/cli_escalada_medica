"""Pure text helpers for the MVP Jornada Clínica Excel importer.

- :func:`parse_br_datetime` — ``"13/11/2025 08:30"`` → ``datetime``.
- :func:`parse_br_datetime_range` — ``"13/11/2025 08:30 - 09:30"`` → tuple.
- :func:`split_fragments` — split an ``Agendamento`` cell by comma while
  preserving any ``","`` inside decimal numbers (``"1,5 sessões"`` stays
  one fragment).

No I/O, no pandas, no openpyxl. PT-BR error messages (N7).
"""
from __future__ import annotations

import re
from datetime import datetime


# ---------------------------------------------------------------------------
# PT-BR datetime parsing
# ---------------------------------------------------------------------------


_BR_DATETIME_FORMATS: tuple[str, ...] = (
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d",
)


class ExcelImportError(ValueError):
    """Raised when an Excel cell cannot be parsed into a structured form.

    Errors are PT-BR per N7. Callers (parse + persist) catch this and
    log + skip, never bubble the raw traceback to the operator.
    """


def parse_br_datetime(value: str) -> datetime:
    """Parse a PT-BR date or datetime string into a ``datetime``.

    Accepts formats:
    - ``"13/11/2025 08:30"``
    - ``"13/11/2025 08:30:00"``
    - ``"13/11/2025"`` (time defaults to ``00:00``)
    - ISO ``"2025-11-13 08:30:00"`` / ``"2025-11-13"``

    Raises:
        ExcelImportError: When ``value`` is empty or unparseable. Message
            is PT-BR and includes the offending value (truncated).
    """
    if value is None:
        raise ExcelImportError("Data vazia na celula de agendamento.")
    s = str(value).strip()
    if not s:
        raise ExcelImportError("Data vazia na celula de agendamento.")
    for fmt in _BR_DATETIME_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    preview = s[:40] + ("..." if len(s) > 40 else "")
    raise ExcelImportError(
        f"Data em formato nao reconhecido: {preview!r}. "
        "Esperado DD/MM/YYYY HH:MM ou ISO 8601."
    )


# Range separator: ' - ' or '-' (single dash). Avoids splitting negative numbers
# by requiring at least one whitespace character around the dash.
_RANGE_SEP_RE = re.compile(r"\s+[-–—]\s+")


def parse_br_datetime_range(value: str) -> tuple[datetime, datetime | None]:
    """Parse a PT-BR datetime range string into ``(start, end)``.

    Accepts inputs like:
    - ``"13/11/2025 08:30 - 09:30"``
    - ``"13/11/2025 08:30 - 13/11/2025 09:30"`` (end has full date)
    - ``"13/11/2025 08:30"`` (no range → ``end`` is ``None``)

    The end time, when only ``HH:MM`` is provided, is composed using the
    start's date. The end date, when only ``HH:MM`` is provided, is the
    same as the start date.

    Raises:
        ExcelImportError: When either side of the range fails to parse.
    """
    s = str(value or "").strip()
    if not s:
        raise ExcelImportError("Data vazia na celula de agendamento.")
    if not _RANGE_SEP_RE.search(s):
        return parse_br_datetime(s), None
    parts = _RANGE_SEP_RE.split(s, maxsplit=1)
    if len(parts) != 2:
        raise ExcelImportError(f"Intervalo de data malformado: {s[:40]!r}.")
    start_str, end_str = parts[0].strip(), parts[1].strip()
    start = parse_br_datetime(start_str)
    # Try parsing end as a full datetime first; if it has only HH:MM,
    # fall back to composing with the start's date.
    try:
        end = parse_br_datetime(end_str)
    except ExcelImportError:
        # Try HH:MM with start's date.
        m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", end_str)
        if not m:
            raise ExcelImportError(
                f"Horario final malformado: {end_str!r}. "
                "Esperado HH:MM ou data completa."
            )
        from datetime import time
        hour, minute, second = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
        end = datetime.combine(start.date(), time(hour, minute, second))
    return start, end


# ---------------------------------------------------------------------------
# Fragment splitting (Agendamento column)
# ---------------------------------------------------------------------------


def split_fragments(value: str) -> list[str]:
    """Split an ``Agendamento`` cell by comma, preserving decimal commas.

    Examples (from the Laercio workbook):
    - ``"Injetáveis IM - Plano, 1ª Sessão IM"`` → ``["Injetáveis IM - Plano", "1ª Sessão IM"]``
    - ``"1,5 sessões"`` (one fragment with a decimal) — never seen in
      the source but kept as a defensive contract for the future.

    Each returned fragment is whitespace-stripped. Empty fragments
    (consecutive commas, leading/trailing commas) are dropped.
    """
    if value is None:
        return []
    s = str(value)
    # We split on ", " (comma + optional whitespace) — but only when the
    # comma is at the top level. The workbook's fragments don't nest, so
    # a plain split is enough; decimals like "1,5" are kept inside the
    # fragment by NOT splitting on a comma glued to digits.
    # Pragmatic rule: split on comma + space OR comma + end-of-string.
    out: list[str] = []
    for raw in re.split(r",\s+|(?<=[\D]),(?=\s|$)", s):
        stripped = raw.strip()
        if stripped:
            out.append(stripped)
    return out


__all__ = [
    "ExcelImportError",
    "parse_br_datetime",
    "parse_br_datetime_range",
    "split_fragments",
]