"""Pure generator for jornada-based alerts (MVP Fase 5).

Cruzamento das 3 tabelas ``expected_appointments`` x
``appointments`` x ``treatment_plan_items`` -> ``list[AlertRecord]``.

N7 (exception handling) -- **FUNCAO PURA** (N7 E5):
  Esta funcao NAO captura excecoes internamente. Erros de
  tipo/estrutura (ex.: ``today`` nao-``date``) sao deixados subir como
  ``TypeError`` para o caller decidir. Logging, I/O e fallbacks
  silenciosos NAO acontecem aqui -- isso fica na camada de fronteira
  (:mod:`src.alerts.persistence`, N7 E6).

Origem dos dados:
  * ``expected_df`` -- tabela ``expected_appointments`` (12 colunas,
    ver :data:`src.schemas.EXPECTED_SCHEMAS['expected_appointments']`).
    Materializada pelo wizard PDF (Fase 2.5) e rolante via Fase 4.
  * ``appointments_df`` -- tabela ``appointments`` (10 colunas,
    :data:`src.schemas.EXPECTED_SCHEMAS['appointments']`). Vazia ate
    Fase 3 (excel_importer) popular.
  * ``items_df`` -- tabela ``treatment_plan_items`` (12 colunas,
    :data:`src.schemas.EXPECTED_SCHEMAS['treatment_plan_items']`).

Algoritmo:
  1. Tipar ``expected_df``: ``expected_date``, ``last_actual_date``
     viram ``pd.Timestamp`` (ja vem do CSV backend via ``load_table``)
     e sao coercidos para ``date`` na iteracao.
  2. Groupar ``expected`` por ``(patient_id, plan_item_id)``. Para
     cada grupo, pegar ``item_meta`` (categoria + frequency_type).
  3. Para cada row ``e`` com ``last_actual_date is None`` e
     ``(today - e.expected_date).days > MATCH_GRACE_DAYS`` (espelha
     :func:`src.jornada.expected_dates.apply_last_actual_date`):
     invocar :func:`src.alerts.severity.classify` e emitir um
     ``AlertRecord``.
  4. Para cada ``patient_id`` em ``expected``:
     ``expected_max = max(expected_date)``. Se
     ``appointments_df.empty OU zero rows desse patient`` E
     ``days_since_max > PATIENT_ABSENCE_THRESHOLD_DAYS``: emitir
     ``AlertRecord(category="Paciente ausente no Excel", ...)``.
  5. Dedupe interno: alertas com mesma
     ``(patient_id, plan_item_id, expected_date)`` -- manter o de
     maior severity; tiebreaker "Sessao perdida" > "Status pendente"
     > "Paciente ausente" (a regra 4 e' mais especifica, precede).
  6. Retorna ``list[AlertRecord]``.

Determinismo:
  ``today`` e' sempre parametro (nunca ``date.today()`` implicito).
  Tests em ``tests/test_alerts_generator.py`` fixam ``today`` em
  ``date(2026, 7, 9)`` (mesmo padrao de Fase 4 ``REFERENCE_DATE``).
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import date, datetime
from typing import Final

import pandas as pd

from src.alerts.severity import (
    CATEGORY_PACIENTE_AUSENTE_EXCEL,
    CATEGORY_SESSAO_PERDIDA_INJETAVEL,
    CATEGORY_SESSAO_PERDIDA_PROFISSIONAL,
    classify,
    severity_to_priority,
)
from src.alerts.types import AlertRecord
from src.jornada.expected_dates import MATCH_GRACE_DAYS

#: Threshold (em dias) para a regra "Paciente ausente no Excel" (D8 do
#: plano). Quando o paciente tem expected_appointments mas nenhuma
#: row em ``appointments`` e a maior expected_date esta' atrasada
#: mais que este threshold, gera alerta de ausencia. 30 dias = uma
#: janela mensal razoavel (sessoes Semanais tendem a ter ~4 matches
#: em 30 dias; sessoes Mensais tem 1).
PATIENT_ABSENCE_THRESHOLD_DAYS: Final[int] = 30

#: Tiebreaker de dedupe interno: ordem de "especificidade" das
#: categorias MVP. ``"Sessao perdida (injetavel)"`` e
#: ``"Sessao perdida (profissional)"`` sao mais especificas que
#: ``"Status pendente"`` (cobrem o motivo exato -- injetavel vs.
#: profissional vs. generico).
_DEDUPE_ORDER: Final[tuple[str, ...]] = (
    CATEGORY_SESSAO_PERDIDA_INJETAVEL,
    CATEGORY_SESSAO_PERDIDA_PROFISSIONAL,
    "Status pendente",  # espelha CATEGORY_STATUS_PENDENTE em :mod:`severity`
    CATEGORY_PACIENTE_AUSENTE_EXCEL,
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate_alerts_from_jornada(
    expected_df: pd.DataFrame,
    appointments_df: pd.DataFrame,
    items_df: pd.DataFrame,
    today: date,
) -> list[AlertRecord]:
    """Cruza as 3 tabelas e emite ``AlertRecord`` (lista, ordem estavel).

    Args:
      expected_df: DataFrame da tabela ``expected_appointments``. Schema
        minimo (12 colunas) -- ver
        :data:`src.schemas.EXPECTED_SCHEMAS['expected_appointments']`.
        Colunas relevantes para esta funcao:
        ``patient_id``, ``plan_id``, ``plan_item_id``, ``expected_date``,
        ``last_actual_date``.
      appointments_df: DataFrame da tabela ``appointments``. Schema
        minimo (10 colunas). Colunas relevantes: ``patient_id``,
        ``appointment_id``, ``appointment_start``, ``status``.
        Vazio em modo default (Fase 3 ainda nao roda em prod).
      items_df: DataFrame da tabela ``treatment_plan_items``. Schema
        minimo (12 colunas). Colunas relevantes: ``plan_item_id``,
        ``category``, ``frequency_type``.
      today: data de referencia para "sessao atrasada" e "paciente
        ausente". Testes deterministicos usam
        ``date(2026, 7, 9)``.

    Returns:
      Lista de ``AlertRecord``. Pode ser vazia. Ordem de emissao:
      regra 3 (sessoes) primeiro, agrupada por (patient, item), depois
      regra 4 (pacientes ausentes). Dedupe interno nao reordena.

    Raises:
      TypeError: se ``today`` nao for ``datetime.date``.
      ValueError: se ``today`` for ``date`` no futuro alem do aceitavel
        (defensivo -- garante comparacoes ``(today -
        e.expected_date).days`` faceis). Em pratica, NAO dispara --
        qualquer ``date`` passa.

    Note:
      Funcao PURA. NAO faz I/O. NAO loga. NAO captura excecoes (N7 E5).
      Toda persistencia fica em
      :func:`src.alerts.persistence.sync_alerts` (N7 E6).
    """
    if not isinstance(today, date) or isinstance(today, datetime):
        raise TypeError(
            f"today deve ser datetime.date; recebi {type(today).__name__}. "
            "Verifique o caller (espera-se date(YYYY, MM, DD) )."
        )
    if expected_df is None or items_df is None or appointments_df is None:
        raise TypeError(
            "expected_df, appointments_df, items_df devem ser pd.DataFrame "
            "(nao None). Verifique o caller que carrega as 3 tabelas."
        )

    if expected_df.empty:
        return []

    expected_df = _coerce_expected_df(expected_df)
    items_index = _build_items_index(items_df)
    patients_with_appointments = _patients_with_appointments(appointments_df)

    alerts: list[AlertRecord] = []
    alerts.extend(
        _detect_session_alerts(expected_df, items_index, today)
    )
    alerts.extend(
        _detect_patient_absence_alerts(
            expected_df, appointments_df, patients_with_appointments, today,
        )
    )
    return _dedupe_internal(alerts)


# ---------------------------------------------------------------------------
# Helpers -- coerce DataFrames e construir indices
# ---------------------------------------------------------------------------


def _coerce_expected_df(df: pd.DataFrame) -> pd.DataFrame:
    """Garante que ``expected_date`` e ``last_actual_date`` sao ``Timestamp``.

    O CSV backend ja devolve ``pd.Timestamp`` via
    :func:`src.data_layer.csv_backend.load_table`. Esta funcao e'
    defensiva: aceita ``date`` / ``str`` e normaliza.
    """
    out = df.copy()
    for col in ("expected_date", "last_actual_date"):
        if col not in out.columns:
            out[col] = pd.NaT
        if not pd.api.types.is_datetime64_any_dtype(out[col]):
            out[col] = pd.to_datetime(out[col], errors="coerce")
    return out


def _build_items_index(
    items_df: pd.DataFrame,
) -> dict[str, dict[str, str]]:
    """Indexa items por ``plan_item_id`` -> ``{category, frequency_type}``.

    Itens duplicados (mesmo ``plan_item_id``) sao colapsados -- o ultimo
    vence (mesma politica de :func:`src.jornada.expected_dates.compute_next_expected_date`).
    """
    if items_df.empty:
        return {}
    index: dict[str, dict[str, str]] = {}
    for _, row in items_df.iterrows():
        plan_item_id = str(row.get("plan_item_id") or "")
        if not plan_item_id:
            continue
        index[plan_item_id] = {
            "category": str(row.get("category") or ""),
            "frequency_type": str(row.get("frequency_type") or ""),
        }
    return index


def _patients_with_appointments(appointments_df: pd.DataFrame) -> set[str]:
    """Retorna set de ``patient_id`` que tem pelo menos 1 row em appointments."""
    if appointments_df.empty or "patient_id" not in appointments_df.columns:
        return set()
    return {
        str(pid) for pid in appointments_df["patient_id"].dropna().unique().tolist()
    }


# ---------------------------------------------------------------------------
# Helpers -- deteccao das 4 condicoes
# ---------------------------------------------------------------------------


def _detect_session_alerts(
    expected_df: pd.DataFrame,
    items_index: dict[str, dict[str, str]],
    today: date,
) -> list[AlertRecord]:
    """Regra 3 do algoritmo: sessoes passadas sem atendimento.

    Para cada row de ``expected_df`` com ``last_actual_date is None``
    e ``expected_date + MATCH_GRACE_DAYS < today``: chama
    :func:`classify` com a categoria/frequencia do item e emite um
    ``AlertRecord``.

    ``alert_id`` e' deterministico (D7 + D10 do plano) -- hash SHA-256
    truncado da chave natural ``(patient_id, plan_item_id,
    expected_date, category)``. Mesmo hash para mesmas condicoes ->
    idempotente na fronteira via :func:`src.alerts.persistence.sync_alerts`.
    """
    alerts: list[AlertRecord] = []
    grouped = expected_df.groupby(
        ["patient_id", "plan_item_id"], sort=True, dropna=False,
    )
    for (patient_id, plan_item_id), group in grouped:
        item_meta = items_index.get(str(plan_item_id), {})
        item_category = item_meta.get("category", "") or ""
        item_freq = item_meta.get("frequency_type", "") or ""

        group_sorted = group.sort_values("expected_date", ascending=True)
        for _, row in group_sorted.iterrows():
            last_actual = row["last_actual_date"]
            if pd.notna(last_actual):
                continue  # ja' atendido -- skip (D4 da Fase 4 espelha)

            expected_date_obj = row["expected_date"]
            if pd.isna(expected_date_obj):
                continue  # defensivo
            if isinstance(expected_date_obj, pd.Timestamp):
                expected_date_obj = expected_date_obj.date()
            elif not isinstance(expected_date_obj, date):
                continue

            days_past = (today - expected_date_obj).days
            if days_past <= MATCH_GRACE_DAYS:
                continue  # dentro da graca de 1 dia (Q5 + D2 do plano)

            expected_date_iso = expected_date_obj.isoformat()
            severity_v, owner_v, category_v, description_v = classify(
                item_category,
                item_freq,
                expected_date_iso=expected_date_iso,
            )
            priority_label = severity_to_priority(severity_v)

            alert_id = _natural_key_hash(
                str(patient_id), str(plan_item_id),
                expected_date_iso, category_v,
            )
            alerts.append(AlertRecord(
                alert_id=alert_id,
                patient_id=str(patient_id),
                plan_id=str(row.get("plan_id") or ""),
                plan_item_id=str(plan_item_id),
                expected_date=expected_date_obj,
                category=category_v,
                severity=severity_v,
                owner_role=owner_v,
                description=description_v,
                status="open",
                priority=priority_label,
            ))
    return alerts


def _detect_patient_absence_alerts(
    expected_df: pd.DataFrame,
    appointments_df: pd.DataFrame,
    patients_with_appointments: set[str],
    today: date,
) -> list[AlertRecord]:
    """Regra 4 do algoritmo: paciente com expected mas sem appointments.

    Condicao: ``patient_id`` em ``expected_df`` ∧ ``patient_id`` NAO
    em ``patients_with_appointments`` (ou appointments vazio) ∧
    ``max(expected_date)`` atrasado mais que
    :data:`PATIENT_ABSENCE_THRESHOLD_DAYS` dias.

    ``expected_date=None`` no ``AlertRecord`` (sem sessao especifica -- a
    ausencia cobre o agregado do paciente).
    """
    alerts: list[AlertRecord] = []
    if expected_df.empty:
        return alerts

    expected_df_sorted = expected_df.dropna(subset=["expected_date"])
    patient_max_date: dict[str, date] = {}
    patient_plan: dict[str, str] = {}  # plan_id do max(row) por paciente
    patient_plan_item: dict[str, str] = {}  # plan_item_id generico ('' = agregado)
    for patient_id, group in expected_df_sorted.groupby("patient_id", sort=True):
        max_row = group.loc[group["expected_date"].idxmax()]
        max_ts = max_row["expected_date"]
        if isinstance(max_ts, pd.Timestamp):
            max_date = max_ts.date()
        elif isinstance(max_ts, date):
            max_date = max_ts
        else:
            continue
        patient_max_date[str(patient_id)] = max_date
        patient_plan[str(patient_id)] = str(max_row.get("plan_id") or "")
        patient_plan_item[str(patient_id)] = str(max_row.get("plan_item_id") or "")

    for patient_id, max_date in patient_max_date.items():
        if patient_id in patients_with_appointments:
            continue  # tem appointment -- nao e' "ausente"
        days_since_max = (today - max_date).days
        if days_since_max <= PATIENT_ABSENCE_THRESHOLD_DAYS:
            continue  # dentro do threshold

        description = (
            f"Paciente com plano de tratamento vigente mas sem registros em "
            f"appointments ha {days_since_max} dias (ultima expected_date: "
            f"{max_date.isoformat()}). Verificar cruzamento com Excel."
        )
        alert_id = _natural_key_hash(
            patient_id,
            patient_plan_item[patient_id],
            max_date.isoformat(),
            CATEGORY_PACIENTE_AUSENTE_EXCEL,
        )
        alerts.append(AlertRecord(
            alert_id=alert_id,
            patient_id=patient_id,
            plan_id=patient_plan[patient_id],
            plan_item_id=patient_plan_item[patient_id],
            expected_date=None,
            category=CATEGORY_PACIENTE_AUSENTE_EXCEL,
            severity="high",
            owner_role="agendamento",
            description=description,
            status="open",
            priority="Alta",
        ))
    return alerts


# ---------------------------------------------------------------------------
# Helpers -- dedupe interno e hash
# ---------------------------------------------------------------------------


def _dedupe_internal(alerts: list[AlertRecord]) -> list[AlertRecord]:
    """Dedup por ``(patient_id, plan_item_id, expected_date)``.

    Quando dois alertas casam a mesma chave, vence:
      1. Maior severity (high > medium > low).
      2. Tiebreaker: categoria MAIS especifica
         (Sessao perdida > Status pendente > Paciente ausente).
    """
    if not alerts:
        return alerts

    severity_rank = {"high": 3, "medium": 2, "low": 1}
    category_rank = {cat: -idx for idx, cat in enumerate(_DEDUPE_ORDER)}

    buckets: dict[
        tuple[str, str, date | None],
        list[AlertRecord],
    ] = defaultdict(list)
    for a in alerts:
        key = (a.patient_id, a.plan_item_id, a.expected_date)
        buckets[key].append(a)

    out: list[AlertRecord] = []
    # Itera em ordem de primeira ocorrencia para preservar ordem
    # estavel de emissao (importante para testes).
    seen_keys: set[tuple[str, str, date | None]] = set()
    for a in alerts:
        key = (a.patient_id, a.plan_item_id, a.expected_date)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        candidates = buckets[key]
        winner = max(
            candidates,
            key=lambda c: (
                severity_rank.get(c.severity, 0),
                category_rank.get(c.category, -100),
            ),
        )
        out.append(winner)
    return out


def _natural_key_hash(
    patient_id: str,
    plan_item_id: str,
    expected_date_iso: str,
    category: str,
) -> str:
    """Hash SHA-256 truncado da chave natural para ``alert_id``.

    Decisao D10: prefixo ``"jorn_"`` namespace separado do ``"freq_"``
    (Caminho B) e do ``"alert_new_"`` (auto-increment v1). O hash
    ASCII-safe garante cp1252 (Streamlit Community Cloud) sem perder
    rastreabilidade.

    Estabilidade: mesmas entradas produzem mesmo hash. O boundary
    (sync_alerts) usa este ``alert_id`` como PK literal de
    :func:`src.data_layer.append_row`.
    """
    raw = f"{patient_id}|{plan_item_id}|{expected_date_iso}|{category}"
    h = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return f"jorn_{h[:16]}"


__all__ = [
    "PATIENT_ABSENCE_THRESHOLD_DAYS",
    "generate_alerts_from_jornada",
]
