"""Persistence boundary for the alerts module (MVP Fase 5).

A funcao pura :func:`src.alerts.generator.generate_alerts_from_jornada`
produz ``list[AlertRecord]`` em memoria. Este modulo persiste esses
resultados na tabela ``alerts`` (estendida na Fase 5 com 7 colunas --
ver ``docs/mvp_plano.md`` sec. 4 e a decisao D6 do plano).

N7 (exception handling) -- **BOUNDARY FUNCTION** (N7 E6):
  :func:`sync_alerts` e' a unica funcao deste modulo. Ela captura
  excecoes da fronteira I/O (``FileNotFoundError``, ``PermissionError``,
  ``OSError``, ``ValueError`` do schema) e logam em PT-BR. NAO
  levantam -- o caller (UI Fase 6, script semanal Fase 8) recebe a
  contagem efetiva e decide o que fazer.

Idempotencia (D7 do plano):
  * Chave natural: ``(patient_id, plan_item_id, expected_date,
    status='open')``.
  * Boundary carrega ``alerts`` existentes, indexa pelas 4 chaves.
  * Para cada ``AlertRecord`` retornado pela pure:
    - Se ja existe row aberta (status='open') com mesma chave: chama
      :func:`update_row` em ``alerts`` para tocar ``last_checked_at``.
      Nao insere duplicata.
    - Senao: chama :func:`append_row` com PK = ``alert_id`` (ja' vem
      na row via hash D10 do plano).
  * Se existe row com ``status in {closed, justified, reopened}``
    para a mesma chave: pula (alerta ja' tratado pelo workflow Fase 6).
    Quando o workflow reabrir (status=reopened), re-sync alerta.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

import pandas as pd

from src.alerts.generator import generate_alerts_from_jornada
from src.alerts.types import AlertRecord

logger = logging.getLogger(__name__)

#: Limite para log de cada row inserida/atualizada. Quando o batch e'
#: maior, loga apenas o total (evita spam no log).
_DEBUG_LOG_THRESHOLD = 10

#: Colunas de data em ``alerts`` que vem como ``pd.Timestamp`` do data
#: layer (ver ``src/data_layer/csv_backend.py``). O boundary coerce para
#: ``datetime.date`` antes de construir o ``AlertRecord``.
_ALERT_DATE_COLUMNS = (
    "created_at",
    "last_checked_at",
    "justification_at",
)


# ---------------------------------------------------------------------------
# Public API -- sync_alerts
# ---------------------------------------------------------------------------


def sync_alerts(today: date | None = None) -> int:
    """Persiste alertas da pure :func:`generate_alerts_from_jornada`.

    Algoritmo (espelha :func:`src.jornada.persistence.sync_last_actual_dates`):
      1. Carrega ``data_layer.load_table('alerts')`` +
         ``data_layer.load_table('expected_appointments')`` +
         ``data_layer.load_table('appointments')`` +
         ``data_layer.load_table('treatment_plan_items')``.
      2. Chama :func:`generate_alerts_from_jornada` (pure).
      3. Indexa alerts existentes por
         ``(patient_id, plan_item_id, expected_date, status='open')``.
      4. Para cada ``AlertRecord`` retornado:
         a. Se ja existe row aberta com mesma chave:
            :func:`update_row` em ``alerts` para ``{last_checked_at}``.
         b. Senao: :func:`append_row` em ``alerts``.
         c. Captura erros de I/O e loga em PT-BR (N7 E6).
      5. Retorna count de operacoes (inserts + updates).

    Args:
      today: data de referencia para decisao "atrasado" e "paciente
        ausente". Default ``date.today()`` (mantido como parametro
        para injecao em testes deterministicos).

    Returns:
      Numero inteiro de rows efetivamente inseridas ou atualizadas.
      Erros individuais sao logados e NAO propagados.

    Note:
      Re-rodar a funcao e' idempotente: a pure
      :func:`generate_alerts_from_jornada` produz o mesmo
      ``list[AlertRecord]`` para mesmas entradas; alerts ja' em
      ``alerts`` com ``status='open'`` recebem apenas um
      ``last_checked_at`` updated (count=0 para esse subconjunto, mas
      ``update_row`` ainda e' chamado).
    """
    from src.data_layer import append_row, load_table, update_row

    if today is None:
        today = date.today()

    expected_df = load_table("expected_appointments")
    appointments_df = load_table("appointments")
    items_df = load_table("treatment_plan_items")
    alerts_df = load_table("alerts")

    if expected_df.empty:
        logger.info("sync_alerts: tabela expected_appointments vazia")
        return 0

    new_alerts = generate_alerts_from_jornada(
        expected_df, appointments_df, items_df, today,
    )

    if not new_alerts:
        logger.info("sync_alerts: nenhum alerta a persistir")
        return 0

    open_keys = _index_open_alerts(alerts_df)
    inserts = 0
    updates = 0
    failed = 0

    for alert in new_alerts:
        # Key para idempotencia -- expected_date None aparece na regra
        # "Paciente ausente no Excel" (Fase 5 / D8).
        key = (
            alert.patient_id,
            alert.plan_item_id,
            alert.expected_date,
        )
        existing_alert_id = open_keys.get(key)
        # ISO string para casar com o dtype TEXT da coluna ``last_checked_at``
        # no CSV backend. ``datetime.now()`` direto quebraria o coerce
        # do data layer.
        now_iso = datetime.now().isoformat(sep=" ", timespec="seconds")
        if existing_alert_id is not None:
            # Toque idempotente -- atualiza last_checked_at, nao insere.
            try:
                update_row(
                    "alerts",
                    "alert_id",
                    existing_alert_id,
                    {"last_checked_at": now_iso},
                )
                updates += 1
            except FileNotFoundError as exc:
                logger.error(
                    "Arquivo de alerts nao encontrado ao atualizar "
                    "last_checked_at de %s: %s. Verifique se a pasta "
                    "de dados existe.",
                    existing_alert_id, exc,
                )
                failed += 1
            except PermissionError as exc:
                logger.error(
                    "Sem permissao para escrever alerts (%s): %s. "
                    "Contate o administrador do sistema.",
                    existing_alert_id, exc,
                )
                failed += 1
            except OSError as exc:
                logger.error(
                    "Erro de I/O ao atualizar last_checked_at de %s: %s. "
                    "Verifique o disco e tente novamente.",
                    existing_alert_id, exc,
                )
                failed += 1
            except (ValueError, TypeError, KeyError) as exc:
                logger.error(
                    "Dados invalidos ao atualizar last_checked_at de "
                    "%s: %s. Verifique se a row tem todos os campos do "
                    "schema extendido (Fase 5 -- 7 colunas novas).",
                    existing_alert_id, exc,
                )
                failed += 1
            continue

        # Insert novo.
        inserted_row: dict | None = None
        try:
            inserted_row = _alert_to_row(alert, now_iso)
            append_row("alerts", inserted_row)
            inserts += 1
        except FileNotFoundError as exc:
            logger.error(
                "Arquivo de alerts nao encontrado ao inserir alerta %s: "
                "%s. Verifique se a pasta de dados existe.",
                alert.alert_id, exc,
            )
            failed += 1
        except PermissionError as exc:
            logger.error(
                "Sem permissao para escrever alerts (%s): %s. Contate o "
                "administrador do sistema.",
                alert.alert_id, exc,
            )
            failed += 1
        except OSError as exc:
            logger.error(
                "Erro de I/O ao inserir alerta %s: %s. Verifique o "
                "disco e tente novamente.",
                alert.alert_id, exc,
            )
            failed += 1
        except (ValueError, TypeError, KeyError) as exc:
            logger.error(
                "Dados invalidos ao inserir alerta %s: %s. Verifique se "
                "a row tem todos os campos do schema extendido (Fase 5 "
                "-- 7 colunas novas).",
                alert.alert_id, exc,
            )
            failed += 1

        # Fase 6 (D9): boundary escreve audit 'created' quando insere
        # alerta novo. Lazy import para nao criar dependencia circular
        # com :mod:`src.alerts.audit`. Falha de audit NAO quebra o
        # insert (N7 E6 -- cada boundary e' independente).
        if inserted_row is not None:
            try:
                from src.alerts.audit import append_audit_entry
            except ImportError as exc:
                logger.warning(
                    "Nao foi possivel importar src.alerts.audit "
                    "(Fase 6 nao instalada?): %s. Alerta persistido "
                    "sem audit 'created'.",
                    exc,
                )
            else:
                append_audit_entry(
                    alert_id=alert.alert_id,
                    action="created",
                    actor="sync_alerts",
                    payload={
                        "category": alert.category,
                        "severity": alert.severity,
                        "owner_role": alert.owner_role,
                        "expected_date": (
                            alert.expected_date.isoformat()
                            if alert.expected_date is not None
                            else None
                        ),
                        "patient_id": alert.patient_id,
                        "plan_id": alert.plan_id,
                        "plan_item_id": alert.plan_item_id,
                        "description": alert.description,
                    },
                )
                # ``append_audit_entry`` ja' loga e retorna 0 em caso
                # de falha -- aqui NAO precisa de try/except adicional.

    total_ops = inserts + updates
    if len(new_alerts) <= _DEBUG_LOG_THRESHOLD:
        logger.info(
            "sync_alerts: %d inseridos, %d atualizados, %d falhas",
            inserts, updates, failed,
        )
    else:
        logger.info(
            "sync_alerts (batch de %d): %d inseridos, %d atualizados, %d falhas",
            len(new_alerts), inserts, updates, failed,
        )
    return total_ops


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------


def _index_open_alerts(alerts_df: pd.DataFrame) -> dict[tuple[str, str, date | None], str]:
    """Constroi indice ``(patient_id, plan_item_id, expected_date) -> alert_id``
    para todas as rows com ``status='open'``.

    Outras statuses (``closed``, ``justified``, ``reopened``, e
    freeform PT-BR do Caminho B como ``"Aberto"``) NAO sao tocadas --
    alerta ja tratado pelo workflow.
    """
    out: dict[tuple[str, str, date | None], str] = {}
    if alerts_df.empty:
        return out
    for _, row in alerts_df.iterrows():
        if str(row.get("status") or "") != "open":
            continue
        patient_id = str(row.get("patient_id") or "")
        plan_item_id = str(row.get("plan_item_id") or "")
        if not patient_id or not plan_item_id:
            continue
        expected_raw = row.get("expected_date")
        if expected_raw is None or pd.isna(expected_raw):
            expected_date: date | None = None
        elif isinstance(expected_raw, pd.Timestamp):
            expected_date = expected_raw.date()
        elif isinstance(expected_raw, datetime):
            expected_date = expected_raw.date()
        elif isinstance(expected_raw, date):
            expected_date = expected_raw
        else:
            try:
                expected_date = pd.to_datetime(expected_raw).date()
            except (ValueError, TypeError):
                expected_date = None
        key = (patient_id, plan_item_id, expected_date)
        out[key] = str(row.get("alert_id") or "")
    return out


def _alert_to_row(
    alert: AlertRecord,
    now: datetime,
) -> dict[str, Any]:
    """Converte ``AlertRecord`` para o dict aceito por :func:`append_row`.

    Mantem a forma do schema v1 (10 colunas) + 9 colunas novas da
    Fase 5 (``plan_item_id``, ``expected_date``, ``severity``,
    ``owner_role``, ``last_checked_at``, ``justification_text``,
    ``justification_by``, ``justification_at``, ``reopen_reason``).
    Colunas da Fase 5 que NAO tem conteudo ficam como ``None``.
    """
    return {
        # v1 10 colunas (ordem de EXPECTED_SCHEMAS['alerts']).
        "alert_id": alert.alert_id,
        "patient_id": alert.patient_id,
        "plan_id": alert.plan_id,
        "category": alert.category,
        "alert_type": alert.category,  # espelha para UI (Caminho B usa)
        "description": alert.description,
        "priority": alert.priority,
        "status": alert.status,
        "created_at": now,
        "comment": None,
        # Fase 5 9 colunas novas (schema estendido; ver
        # EXPECTED_SCHEMAS['alerts']).
        "plan_item_id": alert.plan_item_id,
        "expected_date": alert.expected_date,
        "severity": alert.severity,
        "owner_role": alert.owner_role,
        "last_checked_at": now,
        "justification_text": None,
        "justification_by": None,
        "justification_at": None,
        "reopen_reason": None,
    }


__all__ = ["sync_alerts"]
