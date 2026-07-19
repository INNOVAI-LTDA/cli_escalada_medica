"""MVP Jornada Clinica -- Fase 4 (rolante de expected_appointments).

Motivacao (``docs/mvp_plano.md`` Secao 3 Fase 4 + ``docs/cliente_reuniao_2026-06-30.md`` Q9):
  A regra Q9 ("cada sessao real anda a janela para frente") transforma a
  tabela ``expected_appointments`` (materializada estaticamente pelo wizard PDF
  na Fase 2.5) em um plano **rolante**: a proxima data esperada e' recalculada
  a partir de ``last_actual_date`` + periodicidade, mesmo que a sessao real
  tenha sido antecipada.

Arquitetura (espelha ``src/core/``):
  * :mod:`src.jornada.types`        -- dataclasses ``ExpectedAppointment`` e
    ``RealAppointment`` (read-model rows).
  * :mod:`src.jornada.expected_dates` -- funcoes PURAS (N7 E5). Zero I/O.
  * :mod:`src.jornada.persistence`  -- boundary function (N7 E6). I/O via
    ``src.data_layer`` (``update_row`` / ``append_row`` / ``next_id``).
    Importado lazy (PEP 562) para nao bloquear a Fase 4 / Commit 1
    quando o modulo persistence ainda nao existe.

API publica:
  * :func:`apply_last_actual_date` -- casa sessoes reais em
    ``expected_appointments`` e marca ``last_actual_date`` /
    ``actual_date`` / ``status='atendido'``. Marca ``status='atrasado'``
    para sessoes passadas do prazo (com graca de 1 dia para timezone).
  * :func:`compute_next_expected_date` -- deriva o **proximo**
    ``expected_date`` via Q9 (``last_actual_date + period``).
  * :func:`sync_last_actual_dates` -- boundary: persiste ``apply_last_actual_date``.
  * :func:`sync_next_expected_dates` -- boundary: materializa o proximo
    ``expected_date`` quando ``last_actual_date`` esta' preenchido.

Schema ref: ``src/schemas.py:153-166`` (12 colunas, ``source`` whitelist
``{pdf_wizard, excel_import, system}``, ``status`` whitelist
``{planned, agendado, atendido, atrasado, confirmado, reagendado, cancelado}``).
"""
from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

from src.jornada import expected_dates, types
from src.jornada.expected_dates import (
    ATTENDED_REAL_STATUS,
    MATCH_GRACE_DAYS,
    MISSED_STATUS,
    PLANNED_STATUS,
    ROLLED_STATUS,
    apply_actual_date_by_item,
    apply_last_actual_date,
    compute_next_expected_date,
)
from src.jornada.types import ExpectedAppointment, RealAppointment, RealAppointmentItem

if TYPE_CHECKING:
    # Importado apenas por type checkers; em runtime e' resolvido via
    # __getattr__ abaixo para evitar circular import / ModuleNotFoundError
    # enquanto o modulo persistence ainda nao existe (Fase 4 / Commit 1).
    from src.jornada.persistence import (
        sync_last_actual_dates,
        sync_next_expected_dates,
    )

__version__ = "0.1.0"


# ---------------------------------------------------------------------------
# PEP 562 lazy module attribute access
# ---------------------------------------------------------------------------
# Quando o usuario faz ``from src.jornada import sync_last_actual_dates`` ou
# ``import src.jornada; src.jornada.sync_last_actual_dates()``, Python cai
# neste __getattr__ ANTES de levantar AttributeError. Isso permite que o
# modulo ``persistence`` seja adicionado em um commit separado (Fase 4
# Commit 2) sem quebrar o __init__.py deste commit (Fase 4 Commit 1).
# ---------------------------------------------------------------------------


_LAZY_ATTRS: dict[str, str] = {
    "sync_last_actual_dates": "src.jornada.persistence",
    "sync_next_expected_dates": "src.jornada.persistence",
    "persistence": "src.jornada.persistence",
}


def __getattr__(name: str):  # noqa: D401 -- PEP 562 protocol
    """Resolve atributos lazy para o modulo ``persistence`` (N7 boundary)."""
    module_path = _LAZY_ATTRS.get(name)
    if module_path is None:
        raise AttributeError(f"module 'src.jornada' has no attribute {name!r}")
    module = importlib.import_module(module_path)
    value = getattr(module, name)
    # Cacheia no namespace do modulo para proximas chamadas (evita re-import).
    globals()[name] = value
    return value


__all__ = [
    "__version__",
    # Types
    "ExpectedAppointment",
    "RealAppointment",
    "RealAppointmentItem",
    # Constants
    "ATTENDED_REAL_STATUS",
    "MATCH_GRACE_DAYS",
    "MISSED_STATUS",
    "PLANNED_STATUS",
    "ROLLED_STATUS",
    # Pure functions
    "apply_actual_date_by_item",
    "apply_last_actual_date",
    "compute_next_expected_date",
    # Boundary functions (lazy via PEP 562)
    "sync_last_actual_dates",
    "sync_next_expected_dates",
    # Submodules
    "expected_dates",
    "persistence",
    "types",
]
