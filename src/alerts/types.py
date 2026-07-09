"""Domain types for the Alerts module (MVP Fase 5).

These dataclasses mirror the v1 ``alerts`` schema rows that the pure
generators emit (and the boundary persists). They are intentionally
**read-model only** -- they do not carry behavior, just data.

Schema reference: ``src/schemas.py:EXPECTED_SCHEMAS['alerts']`` (10 v1
colunas + 7 MVP-Fase-5 colunas -- ``severity``, ``owner_role``,
``last_checked_at``, ``justification_text``, ``justification_by``,
``justification_at``, ``reopen_reason``). Ver ``docs/mvp_plano.md``
sec. 4 linhas 207-214 e a decisao D6 do plano da Fase 5: a coluna
``status`` existente (freeform PT-BR: ``"Aberto"``, ``"Em analise"``,
``"Resolvido"`` vindas do Caminho B em ``src/core/alerts.py``) e'
reusada, nao recriada. MVP-Fase-5 sempre escreve ``"open"``.

Why frozen:
  Pure generators in :mod:`src.alerts.generator` (Fase 5 / Commit 2)
  retornam **novas** instancias. Imutabilidade via
  ``@dataclass(frozen=True)`` segue o padrao de
  :mod:`src.jornada.types` (Fase 4).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

#: Severidade canonica dos alertas MVP (Fase 5). Coexiste com a coluna
#: v1 ``priority`` (``"Alta"`` / ``"Media"`` / ``"Baixa"`` -- usada pela
#: UI Caminho B em ``src/pages/alertas.py:12``). Sao publicos
#: complementares: ``priority`` e' label visual PT-BR; ``severity`` e'
#: chave canonica EN para ordenacao e filtragem programatica.
Severity = Literal["high", "medium", "low"]

#: Papel responsavel pelo alerta. Mapeado da matriz sec. 9 da ata
#: (``docs/cliente_reuniao_2026-06-30.md``). ``"enfermagem"`` cobre
#: injetaveis/EV/IM; ``"agendamento"`` cobre profissional mensal e
#: ausencia no Excel; ``"admin"`` cobre catalogo e nomenclatura (estas
#: duas ltimas sao Fase 7).
OwnerRole = Literal["enfermagem", "agendamento", "admin"]


@dataclass(frozen=True)
class AlertRecord:
    """Read-model row para ``alerts`` (MVP Fase 5).

    Reflete a v1 ``EXPECTED_SCHEMAS['alerts']`` (10 cols) mais as 7
    cols novas da Fase 5. PK = ``alert_id`` com prefixo ``"jorn_"``
    (decisao D10 do plano -- namespace separado do ``"freq_"`` do
    Caminho B).

    Attributes:
      alert_id: PK sintetico (``"jorn_<natural_key_hash>"``). Ver
        :func:`src.alerts.generator._natural_key` para o formato do
        hash. ASCII-safe (sem acento) para sobreviver ao ``cp1252`` do
        Streamlit Community Cloud.
      patient_id: FK para ``patients``.
      plan_id: FK para ``treatment_plans`` (string v1).
      plan_item_id: FK para ``treatment_plan_items`` (``"item_new_NNN"``).
      expected_date: data ideal da sessao esperada que disparou o
        alerta. ``None`` para ``"Paciente ausente no Excel"`` (sem
        sessao especifica).
      category: motivo do alerta (PT-BR, freeform). Valores MVP:
        ``"Sessao perdida (injetavel)"``, ``"Sessao perdida
        (profissional)"``, ``"Status pendente"``, ``"Paciente ausente
        no Excel"``. Caminho B usa ``"Frequencia"`` -- sem colisao.
      severity: ver :data:`Severity`.
      owner_role: ver :data:`OwnerRole`.
      description: mensagem humana (PT-BR) com pelo menos 10 chars.
      status: reusa coluna v1; MVP sempre emite ``"open"``. Caminho B
        escreve ``"Aberto"`` / ``"Em analise"`` / ``"Resolvido"``.
        Default ``"open"`` casa com o CHECK proposto em
        ``docs/mvp_plano.md:209``.
      priority: label visual PT-BR (``"Alta"`` / ``"Media"`` /
        ``"Baixa"`` -- equivalente da :data:`severity`). Set pelo
        :func:`src.alerts.severity.classify` para compatibilidade com
        ``src/pages/alertas.py`` (Caminho B).
      last_checked_at: timestamp do toque idempotente (ver D7 do plano).
        ``None`` ate a boundary persistir.
      created_at: timestamp do insert inicial. ``None`` ate a
        boundary persistir.
    """

    alert_id: str
    patient_id: str
    plan_id: str
    plan_item_id: str
    expected_date: date | None
    category: str
    severity: Severity
    owner_role: OwnerRole
    description: str
    status: str = "open"
    priority: str = ""
    last_checked_at: datetime | None = None
    created_at: datetime | None = None


__all__ = [
    "AlertRecord",
    "OwnerRole",
    "Severity",
]
