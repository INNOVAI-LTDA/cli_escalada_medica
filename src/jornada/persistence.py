"""Persistence boundary for the jornada module (MVP Fase 4).

Motivacao (``docs/mvp_plano.md`` Secao 3 Fase 4):
  As funcoes puras em :mod:`src.jornada.expected_dates` produzem
  ``list[ExpectedAppointment]`` / ``list[tuple[ExpectedAppointment, date]]``
  em memoria. Este modulo persiste esses resultados na tabela
  ``expected_appointments`` v1 (via :func:`src.data_layer.update_row` /
  :func:`src.data_layer.append_row`).

N7 (exception handling) -- **BOUNDARY FUNCTION** (N7 E6):
  :func:`sync_last_actual_dates` e :func:`sync_next_expected_dates` sao
  as unicas funcoes deste modulo. Elas capturam excecoes da fronteira
  I/O (``FileNotFoundError``, ``PermissionError``, ``OSError``,
  ``ValueError`` do schema) e logam em PT-BR. NAO levantam -- o caller
  (script semanal Fase 8, pagina Streamlit Fase 6) recebe a contagem
  efetiva e decide o que fazer.

Idempotencia (N7 + design):
  * :func:`sync_last_actual_dates` -- a funcao pura
    :func:`apply_last_actual_date` ja' pula rows com ``actual_date is
    not None``, entao rodar 2x produz o mesmo resultado (mesmo numero de
    updates, mesmos valores).
  * :func:`sync_next_expected_dates` -- antes de inserir uma row rolante
    com ``session_index = max+1``, verifica se ja' existe. Se sim, skip.
    Isso protege contra o caso "syn_last_actual roda 5x antes do syn_next".

Observability:
  A Fase 7 (calibragem) e Fase 8 (cron semanal) consomem o JSONL de
  ``src.observability.store.append_event`` para um dashboard. Commit 2
  nao emite eventos estruturados -- apenas ``logger.info`` / ``logger.error``.
  A integracao com ``append_event`` pode entrar em Commit futuro se
  houver demanda; hoje ``logger.info`` ja' e' suficiente para o operador
  humano seguir o que aconteceu.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

import pandas as pd

from src.jornada.expected_dates import (
    apply_actual_date_by_item,
    apply_last_actual_date,
    compute_next_expected_date,
)
from src.jornada.types import (
    ExpectedAppointment,
    RealAppointment,
    RealAppointmentItem,
)

if TYPE_CHECKING:
    from src.jornada.expected_dates import PeriodicityMap

logger = logging.getLogger(__name__)

#: Limite para log de cada row inserida/atualizada. Quando o batch e'
#: maior, loga apenas o total (evita spam no log).
_DEBUG_LOG_THRESHOLD = 10

#: Colunas de data em ``expected_appointments`` que vem como
#: ``pd.Timestamp`` do data layer (ver
#: ``src/data_layer/csv_backend.py:85``). O boundary coerce para
#: ``datetime.date`` antes de construir o ``ExpectedAppointment``.
_EXPECTED_DATE_COLUMNS = (
    "expected_date",
    "actual_date",
    "last_actual_date",
    "created_at",
    "updated_at",
)

#: Coluna de data em ``appointments`` que vem como ``pd.Timestamp``.
_APPOINTMENT_DATE_COLUMNS = ("appointment_start", "appointment_end")


# ---------------------------------------------------------------------------
# Public API -- sync_last_actual_dates
# ---------------------------------------------------------------------------


def sync_last_actual_dates(today: date | None = None) -> int:
    """Persiste matches entre ``appointments`` e ``expected_appointments``.

    Algoritmo:
      1. Carrega ``data_layer.load_table('expected_appointments')`` e
         ``data_layer.load_table('appointments')`` (DataFrames tipados).
      2. Converte cada row para :class:`ExpectedAppointment` /
         :class:`RealAppointment` (coerce ``pd.Timestamp`` -> ``date``
         ou ``datetime`` conforme o campo).
      3. Chama :func:`apply_last_actual_date` (pura).
      4. Para cada row retornada (apenas as alteradas):
         a. :func:`update_row` em ``expected_appointments`` com o diff
            ``{actual_date, last_actual_date, status}``.
         b. Captura erros de I/O e loga em PT-BR (N7 E6).
      5. Retorna o numero de rows efetivamente atualizadas.

    Args:
        today: data de referencia para a decisao "atrasado". Default
            ``date.today()`` (mantido como parametro para permitir
            injeção em testes deterministicos).

    Returns:
        Numero inteiro de rows efetivamente atualizadas. Erros
        individuais sao logados e NAO propagados.

    Note:
        Re-rodar a funcao e' idempotente: a pura
        :func:`apply_last_actual_date` pula rows com ``actual_date is
        not None``, entao o segundo run nao gera updates novos.
    """
    from src.data_layer import load_table, update_row

    if today is None:
        today = date.today()

    expected_df = load_table("expected_appointments")

    if expected_df.empty:
        logger.info("sync_last_actual_dates: tabela expected_appointments vazia")
        return 0

    expected = _df_to_expected(expected_df)

    # Fase 6: fallback chain entre o matcher 1-real-N-expected (novo)
    # e o matcher legado (1-real-1-expected). A regra:
    #   1. Tenta ler ``appointment_items``. Se houver ao menos 1 row
    #      com ``plan_item_id`` preenchido, usa o matcher novo.
    #   2. Caso contrario (tabela vazia, ou plan_item_id todo NULL,
    #      ou tabela inexistente em versoes antigas), faz fallback
    #      para o matcher legado lendo ``appointments``.
    real_items_df = _try_load_appointment_items()
    if _appointment_items_matchable(real_items_df):
        real_items = _df_to_real_items(real_items_df)
        logger.info(
            "sync_last_actual_dates: usando matcher 1-N (appointment_items, "
            "%d items com plan_item_id)",
            len(real_items),
        )
        updates = apply_actual_date_by_item(expected, real_items, today)
    else:
        appointments_df = load_table("appointments")
        real = _df_to_real(appointments_df)
        logger.info(
            "sync_last_actual_dates: usando matcher legado (appointments, "
            "%d sessoes; plan_item_id indisponivel)",
            len(real),
        )
        updates = apply_last_actual_date(expected, real, today)

    if not updates:
        logger.info("sync_last_actual_dates: nenhum match encontrado")
        return 0

    updated = 0
    failed = 0
    for u in updates:
        try:
            update_row(
                "expected_appointments",
                "expected_appointment_id",
                u.expected_appointment_id,
                {
                    "actual_date": u.actual_date,
                    "last_actual_date": u.last_actual_date,
                    "status": u.status,
                    "updated_at": datetime.now(),
                },
            )
            updated += 1
        except FileNotFoundError as exc:
            logger.error(
                "Arquivo de expected_appointments nao encontrado ao "
                "atualizar %s: %s. Verifique se a pasta de dados existe.",
                u.expected_appointment_id, exc,
            )
            failed += 1
        except PermissionError as exc:
            logger.error(
                "Sem permissao para escrever expected_appointments "
                "(%s): %s. Contate o administrador do sistema.",
                u.expected_appointment_id, exc,
            )
            failed += 1
        except OSError as exc:
            logger.error(
                "Erro de I/O ao atualizar expected_appointment %s: %s. "
                "Verifique o disco e tente novamente.",
                u.expected_appointment_id, exc,
            )
            failed += 1
        except (ValueError, TypeError, KeyError) as exc:
            logger.error(
                "Dados invalidos ao atualizar expected_appointment %s: %s. "
                "Verifique se a row tem todos os campos do schema.",
                u.expected_appointment_id, exc,
            )
            failed += 1

    if len(updates) <= _DEBUG_LOG_THRESHOLD:
        logger.info(
            "sync_last_actual_dates: %d atualizados, %d falhas", updated, failed
        )
    else:
        logger.info(
            "sync_last_actual_dates (batch de %d): %d atualizados, %d falhas",
            len(updates), updated, failed,
        )
    return updated


# ---------------------------------------------------------------------------
# Public API -- sync_next_expected_dates
# ---------------------------------------------------------------------------


def sync_next_expected_dates(
    today: date | None = None,
    *,
    periodicity_by_item: PeriodicityMap | None = None,
) -> int:
    """Materializa o proximo ``expected_date`` para cada item rolante.

    Algoritmo:
      1. Carrega ``expected_appointments`` (DataFrame).
      2. Converte para ``list[ExpectedAppointment]``.
      3. Chama :func:`compute_next_expected_date` (pura) com
         ``periodicity_by_item`` opcional.
      4. Para cada ``(anchor_row, next_date)`` retornada:
         a. Se ``next_date is None``: skip (D6 -- dose unica ou sem sessao).
         b. Senao, verifica se ja' existe uma row com mesmo
            ``(patient_id, plan_item_id, session_index = anchor.session_index + 1)``.
            Se sim: skip (idempotencia D7).
         c. Senao, monta nova row copiando os campos do anchor,
            incrementando ``session_index``, setando ``expected_date = next_date``,
            ``actual_date = None``, ``status = 'planned'``,
            ``last_actual_date = None``, ``source = 'system'``,
            e chama :func:`append_row` com PK mintado via ``next_id``.
      5. Retorna o numero de rows efetivamente inseridas.

    Args:
        today: data de referencia (default ``date.today()``).
        periodicity_by_item: lookup opcional
            ``(patient_id, plan_item_id) -> periodicity_days``. Use
            quando a periodicidade do item mudou desde o cadastro
            original (Q4 do plano).

    Returns:
        Numero inteiro de rows rolantes inseridas (0 a N). Nunca
        duplica: idempotencia via check de session_index.

    Note:
        ``last_actual_date = None`` na nova row rolante -- o anchor
        original mantem seu valor (a "ancora" e' imutavel; so' a
        ``expected_date`` da nova row muda). Quando a proxima sessao
        real casar, ``apply_last_actual_date` ira' preencher
        ``last_actual_date`` da nova row.
    """
    from src.data_layer import append_row, load_table, next_id

    if today is None:
        today = date.today()

    expected_df = load_table("expected_appointments")

    if expected_df.empty:
        logger.info("sync_next_expected_dates: tabela vazia")
        return 0

    expected = _df_to_expected(expected_df)
    next_rows = compute_next_expected_date(
        expected, today, periodicity_by_item=periodicity_by_item
    )

    if not next_rows:
        logger.info("sync_next_expected_dates: nenhum item rolante")
        return 0

    # Indexa rows existentes por (patient_id, plan_item_id, session_index)
    # para o check de idempotencia (D7).
    existing_keys = {
        (e.patient_id, e.plan_item_id, e.session_index) for e in expected
    }

    inserted = 0
    failed = 0
    for anchor, next_date in next_rows:
        if next_date is None:
            continue  # D6: sem period (dose unica)

        new_session_index = anchor.session_index + 1
        key = (anchor.patient_id, anchor.plan_item_id, new_session_index)
        if key in existing_keys:
            # Idempotencia: ja' existe rolante para este item. Skip.
            continue

        # Constroi a nova row copiando o anchor e ajustando os campos
        # rolantes. PK e' mintado no momento do append_row.
        new_row: dict[str, Any] = {
            "patient_id": anchor.patient_id,
            "plan_id": anchor.plan_id,
            "plan_item_id": anchor.plan_item_id,
            "session_index": new_session_index,
            "expected_date": next_date,
            "actual_date": None,
            "status": "planned",
            "last_actual_date": None,
            "source": "system",
            "created_at": datetime.now(),
            "updated_at": datetime.now(),
        }
        try:
            new_row["expected_appointment_id"] = next_id("expected_appointments")
            append_row("expected_appointments", new_row)
            inserted += 1
        except FileNotFoundError as exc:
            logger.error(
                "Arquivo de expected_appointments nao encontrado ao "
                "inserir rolante para %s/%s: %s. Verifique se a pasta "
                "de dados existe.",
                anchor.patient_id, anchor.plan_item_id, exc,
            )
            failed += 1
        except PermissionError as exc:
            logger.error(
                "Sem permissao para escrever expected_appointments "
                "(rolante %s/%s): %s. Contate o administrador.",
                anchor.patient_id, anchor.plan_item_id, exc,
            )
            failed += 1
        except OSError as exc:
            logger.error(
                "Erro de I/O ao inserir rolante para %s/%s: %s. "
                "Verifique o disco e tente novamente.",
                anchor.patient_id, anchor.plan_item_id, exc,
            )
            failed += 1
        except (ValueError, TypeError, KeyError) as exc:
            logger.error(
                "Dados invalidos ao inserir rolante para %s/%s: %s. "
                "Verifique o schema de expected_appointments.",
                anchor.patient_id, anchor.plan_item_id, exc,
            )
            failed += 1

    if len(next_rows) <= _DEBUG_LOG_THRESHOLD:
        logger.info(
            "sync_next_expected_dates: %d inseridos, %d falhas",
            inserted, failed,
        )
    else:
        logger.info(
            "sync_next_expected_dates (batch de %d): %d inseridos, %d falhas",
            len(next_rows), inserted, failed,
        )
    return inserted


# ---------------------------------------------------------------------------
# Helpers internos -- DataFrame -> dataclass
# ---------------------------------------------------------------------------


def _df_to_expected(df: pd.DataFrame) -> list[ExpectedAppointment]:
    """Converte ``expected_appointments`` DataFrame em ``list[ExpectedAppointment]``.

    Faz coerce de ``pd.Timestamp`` -> ``datetime.date`` (campos date) ou
    ``datetime`` (campos timestamp) conforme apropriado. Linhas com
    campos obrigatorios faltando sao puladas com ``logger.warning``
    (defensivo -- dados malformados nao devem derrubar o sync inteiro).
    """
    out: list[ExpectedAppointment] = []
    for _, row in df.iterrows():
        try:
            out.append(ExpectedAppointment(
                expected_appointment_id=str(row["expected_appointment_id"]),
                patient_id=str(row["patient_id"]),
                plan_id=str(row["plan_id"]),
                plan_item_id=str(row["plan_item_id"]),
                session_index=_to_int(row.get("session_index")),
                expected_date=_ts_to_date(row.get("expected_date")),
                actual_date=_ts_to_date_or_none(row.get("actual_date")),
                status=str(row.get("status") or ""),
                last_actual_date=_ts_to_date_or_none(row.get("last_actual_date")),
                source=str(row.get("source") or ""),
                created_at=_ts_to_datetime(row.get("created_at")),
                updated_at=_ts_to_datetime(row.get("updated_at")),
            ))
        except (KeyError, ValueError, TypeError) as exc:
            logger.warning(
                "Linha de expected_appointments pulada (dados invalidos): %s",
                exc,
            )
    return out


def _df_to_real(df: pd.DataFrame) -> list[RealAppointment]:
    """Converte ``appointments`` DataFrame em ``list[RealAppointment]``.

    Apenas ``appointment_id``, ``patient_id``, ``appointment_start`` e
    ``status`` sao necessarios para o matcher. Linhas com
    ``appointment_start`` ausente sao puladas (defensivo).
    """
    out: list[RealAppointment] = []
    if df.empty:
        return out
    for _, row in df.iterrows():
        start = row.get("appointment_start")
        if start is None or (isinstance(start, float) and pd.isna(start)):
            continue
        out.append(RealAppointment(
            appointment_id=str(row.get("appointment_id", "")),
            patient_id=str(row.get("patient_id", "")),
            appointment_start=_ts_to_datetime(start),
            status=str(row.get("status") or ""),
        ))
    return out


def _try_load_appointment_items() -> pd.DataFrame:
    """Carrega ``appointment_items`` com fallback tolerante a tabela ausente.

    Em versoes anteriores do schema a tabela nao existia; em versoes
    atuais ela pode existir mas estar vazia (header-only). Retornamos
    um DataFrame vazio nesses casos para que o caller escolha o
    caminho do matcher legado sem levantar excecao.

    Note:
        N7 E6: logamos a situacao mas NAO levantamos -- o caller
        decide o matcher via ``_appointment_items_matchable``.
    """
    from src.data_layer import load_table

    try:
        return load_table("appointment_items")
    except FileNotFoundError as exc:
        logger.info(
            "appointment_items nao existe no schema ativo "
            "(sem plan_item_id disponivel): %s. Usando matcher legado.",
            exc,
        )
        return pd.DataFrame()
    except (ValueError, KeyError) as exc:
        logger.warning(
            "appointment_items presente mas com schema invalido (%s). "
            "Usando matcher legado.",
            exc,
        )
        return pd.DataFrame()


def _appointment_items_matchable(df: pd.DataFrame) -> bool:
    """Decide se o matcher 1-N pode ser usado com este DataFrame.

    Criterio: ao menos 1 row com ``plan_item_id`` preenchido (NAO
    nulo e NAO string vazia). Sem isso, o matcher 1-N nao tem como
    agrupar por item e o matcher legado e' a unica opcao viavel.

    Args:
        df: DataFrame retornado por :func:`_try_load_appointment_items`.

    Returns:
        ``True`` se o matcher novo pode rodar, ``False`` se o caller
        deve fazer fallback para o matcher legado.
    """
    if df.empty:
        return False
    if "plan_item_id" not in df.columns:
        # Schema ainda nao atualizado (Fase 4 -- pre-Fase 4.5). Fallback
        # para o matcher legado; vai funcionar, so' perde a precisao 1-N.
        return False
    plan_item_ids = df["plan_item_id"]
    # ``dropna`` + strip tolerante: vazio / None / NaN / string "" -> todos
    # contam como "ausentes".
    populated = plan_item_ids.dropna().astype(str).str.strip()
    return bool((populated != "").any())


def _df_to_real_items(df: pd.DataFrame) -> list[RealAppointmentItem]:
    """Converte ``appointment_items`` DataFrame em ``list[RealAppointmentItem]``.

    Apenas rows com ``plan_item_id`` preenchido sao incluidas (as
    demais serao ignoradas pelo matcher de qualquer forma, mas
    evitamos custo de construcao). Linhas com ``appointment_start``
    ausente sao puladas (defensivo).
    """
    out: list[RealAppointmentItem] = []
    if df.empty:
        return out
    for _, row in df.iterrows():
        plan_item_id = row.get("plan_item_id")
        # Filtra plan_item_id ausente: o matcher novo exige a chave
        # ``(appointment_id, plan_item_id)`` populada.
        if plan_item_id is None or (
            isinstance(plan_item_id, float) and pd.isna(plan_item_id)
        ):
            continue
        plan_item_id_str = str(plan_item_id).strip()
        if not plan_item_id_str:
            continue

        start = row.get("appointment_start")
        if start is None or (isinstance(start, float) and pd.isna(start)):
            continue

        out.append(RealAppointmentItem(
            appointment_item_id=str(row.get("appointment_item_id", "")),
            appointment_id=str(row.get("appointment_id", "")),
            patient_id=str(row.get("patient_id", "")),
            plan_item_id=plan_item_id_str,
            appointment_start=_ts_to_datetime(start),
            status=str(row.get("status") or ""),
        ))
    return out


def _ts_to_date(value: Any) -> date:
    """Coerce ``pd.Timestamp`` / ``datetime`` / ``date`` para ``date``.

    Raises ``ValueError`` se valor ausente -- caller decide o que fazer.
    """
    # ``pd.isna`` cobre None, NaN float, e NaT (pd.NaT NAO e' None nem float).
    if pd.isna(value):
        raise ValueError(f"date value ausente: {value!r}")
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raise ValueError(f"tipo nao suportado para date: {type(value).__name__}")


def _ts_to_date_or_none(value: Any) -> date | None:
    """Versao tolerante a None / NaT para campos nullable."""
    # ``pd.isna`` cobre None, NaN float, e NaT (que nao e' None nem float).
    if pd.isna(value):
        return None
    try:
        return _ts_to_date(value)
    except (ValueError, TypeError):
        return None


def _ts_to_datetime(value: Any) -> datetime:
    """Coerce ``pd.Timestamp`` / ``datetime`` / ``date`` para ``datetime``.

    Se o valor ja' e' ``datetime``, retorna como esta'. Se for
    ``date``, combina com ``datetime.min.time()``.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        raise ValueError(f"datetime value ausente: {value!r}")
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    raise ValueError(f"tipo nao suportado para datetime: {type(value).__name__}")


def _to_int(value: Any) -> int:
    """Coerce ``Int64`` / ``int`` / ``float`` para ``int``.

    Raises ``ValueError`` se ausente ou NaN.
    """
    # ``pd.isna`` cobre None, NaN float, e pd.NA (Int64 nullable).
    if pd.isna(value):
        raise ValueError(f"int value ausente: {value!r}")
    return int(value)


__all__ = [
    "sync_last_actual_dates",
    "sync_next_expected_dates",
    # Helpers sao privados (prefixo _) -- nao exportados.
]
