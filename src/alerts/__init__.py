"""MVP Jornada Clinica -- Fase 5 (alert generator).

Motivacao (``docs/mvp_plano.md`` Secao 3 Fase 5 + sec. 9 da ata
``docs/cliente_reuniao_2026-06-30.md``):
  Apos a Fase 4 entregar a janela rolante em ``expected_appointments``,
  a Fase 5 cruza ``expected_appointments x appointments x
  treatment_plan_items`` para emitir alertas nas 4 primeiras condicoes
  da matriz §9. As 2 ultimas (catalogo / nomenclatura) entram na Fase
  7 (calibragem) porque dependem do import Excel.

Arquitetura (espelha :mod:`src.jornada` da Fase 4):
  * :mod:`src.alerts.types`          -- dataclass ``AlertRecord`` (frozen)
    + ``Severity`` / ``OwnerRole`` Literals.
  * :mod:`src.alerts.severity`       -- funcao PURA :func:`classify`
    (matriz §9). Zero I/O.
  * :mod:`src.alerts.generator`      -- funcao PURA
    :func:`generate_alerts_from_jornada` (cruzamento das 3 tabelas).
    Adicionada no Commit 2.
  * :mod:`src.alerts.persistence`    -- boundary N7 E6
    :func:`sync_alerts`. Persiste via ``src.data_layer``. Importada
    lazy (PEP 562) para nao bloquear este commit quando o modulo
    ainda nao existe.

Schema (apos extensao Fase 5 -- ver :mod:`src.schemas`):
  * 10 colunas v1 + 7 colunas Fase 5 (``severity``, ``owner_role``,
    ``last_checked_at``, ``justification_text``, ``justification_by``,
    ``justification_at``, ``reopen_reason``).
  * ``status`` reusado (decisao D6 -- coexiste com ``"Aberto"`` /
    ``"Em analise"`` / ``"Resolvido"`` do Caminho B).

API publica:
  * :func:`classify` -- mapeia ``(item_category, frequency_type)`` em
    ``(severity, owner_role, alert_category, description)``. Matriz §9.
  * :func:`severity_to_priority` -- converte EN -> PT-BR (``"Alta"`` /
    ``"Media"`` / ``"Baixa"``) para a coluna ``priority`` da UI.
  * :func:`generate_alerts_from_jornada` (Commit 2) -- cruzado das 3
    tabelas.
  * :func:`sync_alerts` (Commit 2) -- boundary idempotente por
    ``(patient_id, plan_item_id, expected_date, status)``.

Coexistencia com Caminho B:
  * :func:`src.core.alerts.detect_frequency_alerts` (Caminho B Fase 3)
    escreve ``alerts`` com ``alert_id = "freq_*"``, ``category =
    "Frequencia"``.
  * MVP Fase 5 escreve ``alerts`` com ``alert_id = "jorn_*"``
    (decisao D10), ``category`` em ``CATEGORY_*``. Sem colisao.
"""
from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

from src.alerts import severity, types
from src.alerts.severity import (
    CATEGORY_PACIENTE_AUSENTE_EXCEL,
    CATEGORY_SESSAO_PERDIDA_INJETAVEL,
    CATEGORY_SESSAO_PERDIDA_PROFISSIONAL,
    CATEGORY_STATUS_PENDENTE,
    classify,
    severity_to_priority,
)
from src.alerts.types import AlertRecord, OwnerRole, Severity

if TYPE_CHECKING:
    # PEP 562 -- resolvido via __getattr__ em runtime. Commit 2 (Fase 5)
    # adiciona :mod:`src.alerts.generator` e :mod:`src.alerts.persistence`.
    # Commit 2 (Fase 6) adiciona :mod:`src.alerts.{justification,workflow,audit}`.
    from src.alerts.audit import append_audit_entry, read_audit_history
    from src.alerts.generator import generate_alerts_from_jornada
    from src.alerts.justification import (
        MIN_JUSTIFICATION_CHARS,
        MIN_REOPEN_CHARS,
        REQUIRED_JUSTIFICATION_TAGS,
        validate_justification,
        validate_reopen_reason,
    )
    from src.alerts.persistence import sync_alerts
    from src.alerts.workflow import (
        ACTIONS_THAT_CLEAR_JUSTIFICATION,
        ALLOWED_ACTIONS,
        ALLOWED_STATUSES,
        next_status,
    )

__version__ = "0.1.0"


# ---------------------------------------------------------------------------
# PEP 562 lazy module attribute access
# ---------------------------------------------------------------------------
# Quando o usuario faz ``from src.alerts import sync_alerts`` ou
# ``import src.alerts; src.alerts.sync_alerts()``, Python cai neste
# __getattr__ ANTES de levantar AttributeError. Permite que
# :mod:`src.alerts.generator` e :mod:`src.alerts.persistence` sejam
# adicionados em Commit 2 sem quebrar este __init__.py do Commit 1.


_LAZY_ATTRS: dict[str, str] = {
    "generate_alerts_from_jornada": "src.alerts.generator",
    "sync_alerts": "src.alerts.persistence",
    "generator": "src.alerts.generator",
    "persistence": "src.alerts.persistence",
    # Fase 6 Commit 2: justification, workflow, audit.
    "validate_justification": "src.alerts.justification",
    "validate_reopen_reason": "src.alerts.justification",
    "MIN_JUSTIFICATION_CHARS": "src.alerts.justification",
    "MIN_REOPEN_CHARS": "src.alerts.justification",
    "REQUIRED_JUSTIFICATION_TAGS": "src.alerts.justification",
    "next_status": "src.alerts.workflow",
    "ALLOWED_STATUSES": "src.alerts.workflow",
    "ALLOWED_ACTIONS": "src.alerts.workflow",
    "ACTIONS_THAT_CLEAR_JUSTIFICATION": "src.alerts.workflow",
    "append_audit_entry": "src.alerts.audit",
    "read_audit_history": "src.alerts.audit",
    "justification": "src.alerts.justification",
    "workflow": "src.alerts.workflow",
    "audit": "src.alerts.audit",
}


def __getattr__(name: str) -> Any:  # noqa: D401, ANN202, ANN401 -- PEP 562 protocol
    """Resolve atributos lazy. Adicionados em Commit 2 (Fase 5) e Commit 2 (Fase 6)."""
    module_path = _LAZY_ATTRS.get(name)
    if module_path is None:
        raise AttributeError(f"module 'src.alerts' has no attribute {name!r}")
    module = importlib.import_module(module_path)
    value = getattr(module, name)
    # Cacheia no namespace do modulo para proximas chamadas (evita re-import).
    globals()[name] = value
    return value


__all__ = [
    "__version__",
    # Types
    "AlertRecord",
    "OwnerRole",
    "Severity",
    # Severity classifier + constants
    "CATEGORY_PACIENTE_AUSENTE_EXCEL",
    "CATEGORY_SESSAO_PERDIDA_INJETAVEL",
    "CATEGORY_SESSAO_PERDIDA_PROFISSIONAL",
    "CATEGORY_STATUS_PENDENTE",
    "classify",
    "severity_to_priority",
    # Pure function (Commit 2 Fase 5 -- lazy via PEP 562)
    "generate_alerts_from_jornada",
    # Boundary (Commit 2 Fase 5 -- lazy via PEP 562)
    "sync_alerts",
    # Pure validators (Commit 2 Fase 6 -- lazy via PEP 562)
    "validate_justification",
    "validate_reopen_reason",
    "MIN_JUSTIFICATION_CHARS",
    "MIN_REOPEN_CHARS",
    "REQUIRED_JUSTIFICATION_TAGS",
    # Pure state machine (Commit 2 Fase 6 -- lazy via PEP 562)
    "next_status",
    "ALLOWED_STATUSES",
    "ALLOWED_ACTIONS",
    "ACTIONS_THAT_CLEAR_JUSTIFICATION",
    # Boundary (Commit 2 Fase 6 -- lazy via PEP 562)
    "append_audit_entry",
    "read_audit_history",
    # Submodules
    "audit",
    "generator",
    "justification",
    "persistence",
    "severity",
    "types",
    "workflow",
]
