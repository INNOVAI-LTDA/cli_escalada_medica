"""MVP Jornada Clinica -- Fase 6 (audit boundary).

Motivacao (``docs/mvp_plano.md`` Secao 3 Fase 6, linha 162):

  "escreve em ``alert_audit_log`` -- append-only"

Este modulo implementa o **boundary N7 E6** que escreve e le da
tabela ``alert_audit_log``. A tabela tem 6 colunas (D12 do plano):

  ============= ===================================================
  coluna        descricao
  ============= ===================================================
  ``audit_id``  PK -- ``audit_new_NNN`` via ``next_id("audit_new")``
  ``alert_id``  FK logica (sem constraint) -- ``jorn_*`` ou ``freq_*``
  ``action``    ``created`` / ``justified`` / ``closed`` / ``reopened``
  ``actor``     texto livre -- quem fez a acao
  ``timestamp`` ISO datetime (ISO 8601 com segundos)
  ``payload``   JSON com snapshot da row ``alerts`` no momento da acao
  ============= ===================================================

Por que JSON no ``payload`` (D5): replay/debug robusto sem parsear
texto livre. Caller serializa via ``json.dumps(payload_dict,
ensure_ascii=False, sort_keys=True)`` -- UTF-8 explicito para
acentos PT-BR sobreviverem ao cp1252 do Streamlit Community Cloud
(mesmo principio de Fase 5).

Arquitetura (espelha :mod:`src.alerts.persistence` da Fase 5):
  * :func:`append_audit_entry` -- boundary write. Captura
    ``FileNotFoundError`` / ``PermissionError`` / ``OSError`` /
    ``(ValueError, TypeError, KeyError)``. Loga em PT-BR. Retorna
    ``1`` (sucesso) ou ``0`` (falha). NAO levanta.
  * :func:`read_audit_history` -- boundary read. Filtra por
    ``alert_id``, ordena por ``timestamp`` DESC. Retorna
    DataFrame com 6 colunas. Falha de I/O => DataFrame vazio +
    logger.error PT-BR.

Sync com :mod:`src.alerts.persistence` (Fase 5, estendido em Commit 2):
  ``sync_alerts`` chama :func:`append_audit_entry` quando insere
  alerta novo (D9 do plano). Mantem o rastro de origem
  (action='created', actor='sync_alerts') para todos os alertas MVP
  gerados pos-Fase 6.

Coexistencia com Caminho B:
  * Caminho B NAO escreve em ``alert_audit_log`` (boundary write so'
    para MVP). Logs do Caminho B continuam sendo o proprio
    ``alerts.status='Aberto'`` (freeform).

Imports lazy:
  ``append_row`` / ``next_id`` / ``load_table`` sao importados DENTRO
  das funcoes (e nao no topo do modulo) para que monkeypatch em
  ``src.data_layer.append_row`` funcione nos testes
  ``tests/test_alerts_audit.py`` (boundary pattern de
  :mod:`src.alerts.persistence`).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas as pd

#: Logger do modulo -- boundary N7 E6 usa logger.error PT-BR.
logger = logging.getLogger(__name__)

#: Tabela do data layer. Constante para evitar typo silencioso.
_TABLE: str = "alert_audit_log"

#: Threshold para logar entries individuais (abaixo) vs batch summary
#: (acima). Espelha ``_DEBUG_LOG_THRESHOLD`` de
#: :mod:`src.alerts.persistence`.
_DEBUG_LOG_THRESHOLD: int = 10


# ---------------------------------------------------------------------------
# API publica
# ---------------------------------------------------------------------------


def append_audit_entry(
    alert_id: str,
    action: str,
    actor: str,
    payload: dict[str, Any],
) -> int:
    """Append row em ``alert_audit_log`` (N7 E6 -- nunca levanta).

    Args:
      alert_id: ``alert_id`` do alerta alvo (``jorn_*`` ou ``freq_*``).
      action: acao registrada. Valores MVP: ``created``,
        ``justified``, ``closed``, ``reopened``. Caminho B NAO usa
        esta funcao.
      actor: quem fez a acao. Texto livre (UI usa ``st.text_input``).
        Para acoes automaticas (ex.: ``sync_alerts``) pode ser o
        proprio nome do boundary.
      payload: dict com snapshot da row ``alerts`` no momento da
        acao. Serializado via ``json.dumps(..., ensure_ascii=False,
        sort_keys=True)`` para preservar UTF-8 (acentos PT-BR).

    Returns:
      ``1`` em caso de sucesso, ``0`` em caso de falha (com
      ``logger.error`` PT-BR). NUNCA levanta -- caller (UI)
      verifica o retorno para decidir se mostra ``st.error``.

    N7 E6: erros de I/O sao capturados e logados em PT-BR:

      * ``FileNotFoundError`` -- "Arquivo de audit nao encontrado".
      * ``PermissionError`` -- "Sem permissao para escrever audit".
      * ``OSError`` -- "Erro de I/O ao escrever audit".
      * ``(ValueError, TypeError, KeyError)`` -- "Dados invalidos
        ao escrever audit" (schema mismatch ou payload nao
        serializavel).
    """
    if not isinstance(payload, dict):
        # Defense-in-depth: a UI sempre passa dict, mas o boundary
        # NAO confia. Loga e retorna 0.
        logger.error(
            "Payload de audit deve ser dict; recebi %s para alerta %s. "
            "Verifique o caller de append_audit_entry.",
            type(payload).__name__, alert_id,
        )
        return 0

    try:
        # Serializa payload preservando UTF-8 (acentos PT-BR).
        payload_json = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, default=str,
        )
    except (TypeError, ValueError) as exc:
        logger.error(
            "Falha ao serializar payload JSON para audit do alerta "
            "%s: %s. Verifique se o payload so' contem tipos "
            "JSON-compativeis (str/int/float/bool/None/list/dict).",
            alert_id, exc,
        )
        return 0

    # ISO 8601 com segundos -- mesmo formato usado em persistence.py
    # para ``last_checked_at`` (boundary consistencia).
    timestamp_iso = datetime.now().isoformat(sep=" ", timespec="seconds")

    # Lazy import -- permite monkeypatch em testes que substituem
    # ``src.data_layer.append_row`` / ``next_id``. Mesma justificativa
    # de :mod:`src.alerts.persistence`.
    from src.data_layer import append_row, next_id

    try:
        audit_id = next_id("audit_new")
    except (FileNotFoundError, PermissionError, OSError) as exc:
        logger.error(
            "Falha ao gerar audit_id para alerta %s: %s. Verifique "
            "se a pasta de dados existe e tem permissao de leitura.",
            alert_id, exc,
        )
        return 0
    except (ValueError, TypeError, KeyError) as exc:
        logger.error(
            "Dados invalidos ao gerar audit_id para alerta %s: %s. "
            "Verifique o data layer (next_id) e o schema de "
            "alert_audit_log.",
            alert_id, exc,
        )
        return 0

    row = {
        "audit_id": audit_id,
        "alert_id": alert_id,
        "action": action,
        "actor": actor,
        "timestamp": timestamp_iso,
        "payload": payload_json,
    }

    try:
        append_row(_TABLE, row)
    except FileNotFoundError as exc:
        logger.error(
            "Arquivo de alert_audit_log nao encontrado ao inserir "
            "audit do alerta %s: %s. Verifique se a pasta de dados "
            "existe.",
            alert_id, exc,
        )
        return 0
    except PermissionError as exc:
        logger.error(
            "Sem permissao para escrever alert_audit_log (%s, alerta "
            "%s): %s. Contate o administrador do sistema.",
            audit_id, alert_id, exc,
        )
        return 0
    except OSError as exc:
        logger.error(
            "Erro de I/O ao inserir audit do alerta %s: %s. "
            "Verifique o disco e tente novamente.",
            alert_id, exc,
        )
        return 0
    except (ValueError, TypeError, KeyError) as exc:
        logger.error(
            "Dados invalidos ao inserir audit do alerta %s: %s. "
            "Verifique se a row tem todos os campos do schema "
            "alert_audit_log (6 colunas: audit_id, alert_id, action, "
            "actor, timestamp, payload).",
            alert_id, exc,
        )
        return 0

    logger.info(
        "Audit registrado: %s | alerta=%s | acao=%s | ator=%s",
        audit_id, alert_id, action, actor,
    )
    return 1


def read_audit_history(alert_id: str) -> pd.DataFrame:
    """Le historico de audit de um alerta (N7 E6 -- nunca levanta).

    Args:
      alert_id: ``alert_id`` do alerta alvo.

    Returns:
      DataFrame com 6 colunas (``audit_id``, ``alert_id``, ``action``,
      ``actor``, ``timestamp``, ``payload``), filtrado por
      ``alert_id`` e ordenado por ``timestamp`` DESC (mais recente
      primeiro). Retorna **DataFrame vazio** em caso de:

        * Tabela vazia (alerta sem historico -- caso comum para
          alertas pre-Fase 6).
        * Falha de I/O (logger.error PT-BR, retorna DataFrame vazio).

      Caller (UI) usa ``history.empty`` para decidir se mostra
      "Sem historico registrado" ou a tabela.

    N7 E6: mesma estrutura de captura que
    :func:`append_audit_entry`. NUNCA levanta -- UI sempre
    recebe um DataFrame (vazio ou populado).
    """
    import pandas as pd  # lazy -- preserva cold start

    empty_df = pd.DataFrame(columns=[
        "audit_id", "alert_id", "action", "actor", "timestamp", "payload",
    ])

    if not isinstance(alert_id, str) or not alert_id.strip():
        logger.error(
            "read_audit_history: alert_id deve ser str nao-vazia; "
            "recebi %r. Retornando DataFrame vazio.",
            alert_id,
        )
        return empty_df

    # Lazy import -- permite monkeypatch em testes.
    from src.data_layer import load_table

    try:
        df = load_table(_TABLE)
    except FileNotFoundError as exc:
        logger.error(
            "Arquivo de alert_audit_log nao encontrado ao ler "
            "historico do alerta %s: %s. A tabela sera criada "
            "no proximo sync_alerts. Retornando DataFrame vazio.",
            alert_id, exc,
        )
        return empty_df
    except PermissionError as exc:
        logger.error(
            "Sem permissao para ler alert_audit_log (alerta %s): "
            "%s. Contate o administrador.",
            alert_id, exc,
        )
        return empty_df
    except OSError as exc:
        logger.error(
            "Erro de I/O ao ler historico do alerta %s: %s. "
            "Retornando DataFrame vazio.",
            alert_id, exc,
        )
        return empty_df
    except (ValueError, TypeError, KeyError) as exc:
        logger.error(
            "Dados invalidos ao ler alert_audit_log (alerta %s): %s. "
            "Verifique o schema (6 colunas).",
            alert_id, exc,
        )
        return empty_df

    if df.empty:
        return empty_df

    # Filtrar por alert_id (string match) e ordenar DESC.
    if "alert_id" not in df.columns or "timestamp" not in df.columns:
        logger.error(
            "alert_audit_log nao tem colunas esperadas (alert_id, "
            "timestamp). Schema atual: %s. Retornando DataFrame "
            "vazio.",
            df.columns.tolist(),
        )
        return empty_df

    mask = df["alert_id"].astype(str) == alert_id
    history = df.loc[mask].copy()
    if history.empty:
        return empty_df

    # Ordena por timestamp DESC. Coerce para datetime com errors='coerce'
    # para nao quebrar se houver valor malformado.
    history["_ts"] = (
        history["timestamp"].astype(str).map(_safe_to_datetime)
    )
    history = history.sort_values("_ts", ascending=False, na_position="last")
    history = history.drop(columns=["_ts"]).reset_index(drop=True)
    return history


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------


def _safe_to_datetime(value: object) -> datetime | None:
    """Coerce valor arbitrario para ``datetime``; retorna ``None`` se falhar.

    Usado por :func:`read_audit_history` para ordenar por timestamp sem
    levantar excecao em caso de string malformada (logger.error ja'
    foi chamado upstream).
    """
    import pandas as pd

    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return pd.to_datetime(value, errors="coerce").to_pydatetime()
    except (ValueError, TypeError):
        return None


__all__ = [
    "append_audit_entry",
    "read_audit_history",
]
