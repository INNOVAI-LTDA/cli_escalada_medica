"""Pure functions for expected_appointments rolante (MVP Fase 4).

Implementa a regra Q9 (``docs/cliente_reuniao_2026-06-30.md``): cada
sessao real "anda a janela para frente" via ``last_actual_date``. A
proxima data esperada e' recalculada como ``last_actual_date +
periodicidade``, mesmo que a sessao real tenha sido antecipada.

N7 (exception handling) -- **FUNCOES PURAS** (N7 E5):
  Estas funcoes NAO capturam excecoes internamente. Erros de tipo
  (``today=None``, dataclass com campo faltando) sao deixados subir
  como ``TypeError`` / ``ValueError`` para o caller decidir. Logging,
  I/O e fallbacks silenciosos NAO acontecem aqui -- isso fica na
  camada de fronteira (:mod:`src.jornada.persistence`, N7 E6).

Performance:
  Algoritmos sao O(N) sobre ``expected`` + O(M) sobre ``real``. O matcher
  agrupa ``expected`` por ``(patient_id, plan_item_id)`` (O(N)) e percorre
  ``real`` uma vez por grupo. Para o volume atual (1 paciente com ~30
  rows em ``expected_appointments``, ~50 em ``appointments``), execucao
  fica bem abaixo de 5ms -- medido localmente.

Determinismo:
  ``today`` e' sempre parametro (nunca ``date.today()`` implicito). Isso
  torna as funcoes puras e testaveis deterministicamente (ver
  ``tests/test_core_jornada.py``).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta

from src.core.frequency import _to_date
from src.jornada.types import (
    ExpectedAppointment,
    RealAppointment,
    RealAppointmentItem,
)

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

#: Status que conta como "sessao atendida" para fins de match.
#: Mesmo valor canonico que :data:`src.core.frequency.ATTENDED_STATUS`
#: (``"Atendido"`` -- IClinic export usa capitalizacao).
ATTENDED_REAL_STATUS: str = "Atendido"

#: Status a ser escrito em ``expected_appointments.status`` apos match
#: de uma sessao real. Lowercase por convencao do schema v1
#: (``src/schemas.py:147-149``).
ROLLED_STATUS: str = "atendido"

#: Status a ser escrito quando ``expected_date + grace < today`` e nao
#: houve match. Lowercase (mesma whitelist).
MISSED_STATUS: str = "atrasado"

#: Status default do wizard PDF (Fase 2.5). Mantido para comparacoes
#: "a sessao ja' foi casada ou ainda e' planned?".
PLANNED_STATUS: str = "planned"

#: Graca em dias para o match (NAO tolerancia -- Q5 desconsidera tolerancia).
#: 1 dia absorve a diferenca de timezone entre ``appointments.appointment_start``
#: (datetime com hora) e ``expected_appointments.expected_date`` (date sem
#: hora). Sem a graca, um atendimento real as 23:30 do dia anterior ao
#: ``expected_date`` nao casaria.
MATCH_GRACE_DAYS: int = 1

#: Tipo da lookup opcional para periodicidade por item. ``None`` significa
#: sessao unica (sentinela Fase 2.5, ver ``src/pdf_importer/frequency.py``).
PeriodicityMap = dict[tuple[str, str], int | None]


# ---------------------------------------------------------------------------
# apply_last_actual_date
# ---------------------------------------------------------------------------


def apply_last_actual_date(
    expected: list[ExpectedAppointment],
    real: list[RealAppointment],
    today: date,
) -> list[ExpectedAppointment]:
    """Casa sessoes reais em ``expected`` e marca ``last_actual_date``.

    Algoritmo (por grupo ``(patient_id, plan_item_id)``):
      1. Ordena ``expected`` por ``session_index`` ASC.
      2. Filtra ``real`` para ``status == ATTENDED_REAL_STATUS`` e ordena
         por ``appointment_start`` ASC.
      3. Para cada row ``expected`` com ``actual_date is None``:
         a. Procura o primeiro ``real`` NAO consumido dentro de
            ``+/- MATCH_GRACE_DAYS`` de ``expected.expected_date``.
         b. Match: substitui por nova instancia com
            ``actual_date=real_date``, ``last_actual_date=real_date``,
            ``status=ROLLED_STATUS``.
         c. Sem match E ``expected_date + MATCH_GRACE_DAYS < today``:
            substitui por nova instancia com ``status=MISSED_STATUS``.
         d. Caso contrario: mantem a row original (NAO retorna -- so'
            retorna as rows alteradas).
      4. Rows ja' casadas (``actual_date is not None``) sao puladas
         (idempotencia -- rodar 2x produz mesmo resultado).

    Args:
        expected: lista de ``ExpectedAppointment`` (read-model).
        real: lista de ``RealAppointment``. Apenas os com
            ``status == ATTENDED_REAL_STATUS`` sao considerados.
        today: data de referencia para a decisao "atrasado".

    Returns:
        Nova lista de ``ExpectedAppointment`` representando APENAS as
        rows alteradas (match ou marcacao de atraso). Rows inalteradas
        NAO aparecem no retorno -- o caller (boundary) faz o merge com
        o estado existente via ``update_row`` por PK.

    Raises:
        TypeError: se ``today`` nao for ``datetime.date`` (N7 E5 -- pure).

    Note:
        Q5 ("desconsidere tolerancia") e' respeitada: o match usa
        ``MATCH_GRACE_DAYS`` (correcao de borda para timezone) e NAO
        uma janela de tolerancia. Tolerancia operacional pertence a'
        Fase 5 (alert generator).
    """
    if not isinstance(today, date):
        raise TypeError(
            f"today deve ser datetime.date (recebido: {type(today).__name__}; "
            f"valor: {today!r}). Verifique o caller -- o uso de None ou "
            f"string quebra o calculo de comparecimento silenciosamente."
        )

    # Filtra real por status antes de tudo -- evita processamento de
    # rows que nao vao casar (Cancelado, Agendado futuro, Atrasado).
    real_attended = sorted(
        (r for r in real if r.status == ATTENDED_REAL_STATUS),
        key=lambda r: _to_date(r.appointment_start),
    )

    # Indexa real por patient_id (O(M)); acesso O(1) por grupo.
    real_by_patient: dict[str, list[RealAppointment]] = defaultdict(list)
    for r in real_attended:
        real_by_patient[r.patient_id].append(r)

    # Agrupa expected por (patient_id, plan_item_id).
    expected_groups: dict[tuple[str, str], list[ExpectedAppointment]] = defaultdict(list)
    for e in expected:
        expected_groups[(e.patient_id, e.plan_item_id)].append(e)

    updates: list[ExpectedAppointment] = []
    consumed_real: set[str] = set()

    for (patient_id, plan_item_id), group in expected_groups.items():
        # Ordena por session_index ASC -- walk deterministico.
        group_sorted = sorted(group, key=lambda e: e.session_index)
        real_pool = list(real_by_patient.get(patient_id, []))

        for e in group_sorted:
            # Idempotencia: row ja' casada -> skip.
            if e.actual_date is not None:
                continue

            # Procura match no pool de real (primeiro nao-consumido
            # dentro de MATCH_GRACE_DAYS de expected.expected_date).
            match = _find_match(e, real_pool, consumed_real)

            if match is not None:
                consumed_real.add(match.appointment_id)
                real_date = _to_date(match.appointment_start)
                updates.append(
                    replace(
                        e,
                        actual_date=real_date,
                        last_actual_date=real_date,
                        status=ROLLED_STATUS,
                    )
                )
            elif (e.expected_date + timedelta(days=MATCH_GRACE_DAYS)) < today:
                # Sem match E passamos da graca -> marca como atrasado.
                updates.append(replace(e, status=MISSED_STATUS))
            # else: row ainda no prazo; caller NAO precisa fazer update.

    return updates


def _find_match(
    expected_row: ExpectedAppointment,
    real_pool: list[RealAppointment],
    consumed: set[str],
) -> RealAppointment | None:
    """Encontra o primeiro ``real`` nao-consumido dentro da graca.

    Args:
        expected_row: row esperada sendo casada.
        real_pool: pool de ``real`` ja' filtrado para o mesmo ``patient_id``
            e ordenado por ``appointment_start`` ASC.
        consumed: set de ``appointment_id`` ja' consumidos neste walk
            (evita duplo-casamento de uma sessao real em 2 expected rows).

    Returns:
        O ``RealAppointment`` casado, ou ``None`` se nenhum match.
    """
    target = expected_row.expected_date
    for r in real_pool:
        if r.appointment_id in consumed:
            continue
        r_date = _to_date(r.appointment_start)
        delta_days = abs((r_date - target).days)
        if delta_days <= MATCH_GRACE_DAYS:
            return r
        # Como real_pool esta' ordenado ASC, podemos parar quando
        # delta_days cresce demais -- mas somente se r_date > target
        # (i.e., ja' passamos do expected_date). Se r_date < target,
        # a sessao real foi antecipada e ainda pode haver matches
        # futuros.
        if r_date > target and delta_days > MATCH_GRACE_DAYS:
            # Se r_date - target > MATCH_GRACE_DAYS, qualquer r
            # posterior tera delta ainda maior (ordenado ASC).
            # Mas precisamos checar tambem r_date < target - MATCH_GRACE_DAYS
            # (muito antes). Em ambos os casos, podemos retornar None.
            break
    return None


# ---------------------------------------------------------------------------
# apply_actual_date_by_item (Fase 6 -- matcher 1-real-N-expected)
# ---------------------------------------------------------------------------


def apply_actual_date_by_item(
    expected: list[ExpectedAppointment],
    real_items: list[RealAppointmentItem],
    today: date,
) -> list[ExpectedAppointment]:
    """Casa items reais em ``expected`` (matcher 1-real-N-expected).

    Substitui :func:`apply_last_actual_date` quando o workbook Excel
    produz rows em ``appointment_items`` (uma row por servico prestado
    por visita). A chave de consumo e' ``(appointment_id, plan_item_id)``
    -- o mesmo ``appointment_id`` pode ser consumido N vezes, 1 por
    ``plan_item_id`` distinto.

    Diferenca vs :func:`apply_last_actual_date`:

    ============ ============================================ ======================================
    Aspecto       :func:`apply_last_actual_date` (legado)      :func:`apply_actual_date_by_item`
    ============ ============================================ ======================================
    Fonte         ``appointments``                            ``appointment_items``
    Granularidade 1 row de visita -> 1 expected                1 row de item -> 1 expected
    Chave consumo ``appointment_id``                          ``(appointment_id, plan_item_id)``
    Visitas mistas 1 visita cobre 1 item por visita (resto    1 visita cobre N items (Tirzep+IM+EV)
                  cai em ``atrasado``)
    ============ ============================================ ======================================

    Algoritmo (por grupo ``(patient_id, plan_item_id)``):
      1. Ordena ``expected`` por ``session_index`` ASC.
      2. Filtra ``real_items`` para ``status == ATTENDED_REAL_STATUS``
         e ordena por ``appointment_start`` ASC.
      3. Para cada row ``expected`` com ``actual_date is None``:
         a. Procura o primeiro ``real_item`` com o mesmo ``plan_item_id``
            NAO consumido dentro de ``+/- MATCH_GRACE_DAYS`` de
            ``expected.expected_date``.
         b. Match: substitui por nova instancia com
            ``actual_date=real_date``, ``last_actual_date=real_date``,
            ``status=ROLLED_STATUS``.
         c. Sem match E ``expected_date + MATCH_GRACE_DAYS < today``:
            substitui por nova instancia com ``status=MISSED_STATUS``.
         d. Caso contrario: mantem a row original (NAO retorna -- so'
            retorna as rows alteradas).
      4. Rows ja' casadas (``actual_date is not None``) sao puladas
         (idempotencia -- rodar 2x produz mesmo resultado).

    Args:
        expected: lista de ``ExpectedAppointment`` (read-model).
        real_items: lista de ``RealAppointmentItem``. Apenas os com
            ``status == ATTENDED_REAL_STATUS`` sao considerados.
        today: data de referencia para a decisao "atrasado".

    Returns:
        Nova lista de ``ExpectedAppointment`` representando APENAS as
        rows alteradas (match ou marcacao de atraso). Rows inalteradas
        NAO aparecem no retorno -- o caller (boundary) faz o merge com
        o estado existente via ``update_row`` por PK.

    Raises:
        TypeError: se ``today`` nao for ``datetime.date`` (N7 E5 -- pure).
    """
    if not isinstance(today, date):
        raise TypeError(
            f"today deve ser datetime.date (recebido: {type(today).__name__}; "
            f"valor: {today!r}). Verifique o caller -- o uso de None ou "
            f"string quebra o calculo de comparecimento silenciosamente."
        )

    # Filtra real_items por status antes de tudo -- evita processamento
    # de rows que nao vao casar (Cancelado, Agendado futuro, Atrasado).
    real_attended = sorted(
        (r for r in real_items if r.status == ATTENDED_REAL_STATUS),
        key=lambda r: _to_date(r.appointment_start),
    )

    # Indexa real_items por (patient_id, plan_item_id). O matcher
    # apenas consome real_items com o mesmo plan_item_id do expected,
    # entao o agrupamento evita varrer pool errado a cada expected.
    # NOTA: o pool aqui NAO e' deduplicado por (appointment_id,
    # plan_item_id) -- a deduplicacao acontece em runtime via
    # ``consumed_items`` abaixo (veja observacao sobre chaves
    # repetidas no mesmo ``appointment_id``).
    real_by_pair: dict[tuple[str, str], list[RealAppointmentItem]] = defaultdict(list)
    for r in real_attended:
        real_by_pair[(r.patient_id, r.plan_item_id)].append(r)

    # Agrupa expected por (patient_id, plan_item_id).
    expected_groups: dict[tuple[str, str], list[ExpectedAppointment]] = defaultdict(list)
    for e in expected:
        expected_groups[(e.patient_id, e.plan_item_id)].append(e)

    updates: list[ExpectedAppointment] = []
    # Chave de consumo: (appointment_id, plan_item_id). Mesmo
    # ``appointment_id`` pode aparecer varias vezes aqui, 1 por
    # ``plan_item_id`` distinto -- e' o coracao do fix 1-real-N.
    consumed_items: set[tuple[str, str]] = set()

    for (patient_id, plan_item_id), group in expected_groups.items():
        # Ordena por session_index ASC -- walk deterministico.
        group_sorted = sorted(group, key=lambda e: e.session_index)
        real_pool = list(real_by_pair.get((patient_id, plan_item_id), []))

        for e in group_sorted:
            # Idempotencia: row ja' casada -> skip.
            if e.actual_date is not None:
                continue

            # Procura match no pool de real_items (primeiro nao-consumido
            # dentro de MATCH_GRACE_DAYS de expected.expected_date).
            match = _find_match_item(e, real_pool, consumed_items)

            if match is not None:
                consumed_items.add((match.appointment_id, match.plan_item_id))
                real_date = _to_date(match.appointment_start)
                updates.append(
                    replace(
                        e,
                        actual_date=real_date,
                        last_actual_date=real_date,
                        status=ROLLED_STATUS,
                    )
                )
            elif (e.expected_date + timedelta(days=MATCH_GRACE_DAYS)) < today:
                # Sem match E passamos da graca -> marca como atrasado.
                updates.append(replace(e, status=MISSED_STATUS))
            # else: row ainda no prazo; caller NAO precisa fazer update.

    return updates


def _find_match_item(
    expected_row: ExpectedAppointment,
    real_pool: list[RealAppointmentItem],
    consumed: set[tuple[str, str]],
) -> RealAppointmentItem | None:
    """Encontra o primeiro ``real_item`` nao-consumido dentro da graca.

    Variante do :func:`_find_match` para o matcher 1-real-N: a chave
    de consumo e' ``(appointment_id, plan_item_id)`` (NAO apenas
    ``appointment_id``). Isso permite que a mesma visita real case com
    N expecteds diferentes, 1 por ``plan_item_id``.

    Args:
        expected_row: row esperada sendo casada.
        real_pool: pool de ``RealAppointmentItem`` ja' filtrado para o
            mesmo ``(patient_id, plan_item_id)`` e ordenado por
            ``appointment_start`` ASC.
        consumed: set de tuplas ``(appointment_id, plan_item_id)`` ja'
            consumidas neste walk.

    Returns:
        O ``RealAppointmentItem`` casado, ou ``None`` se nenhum match.
    """
    target = expected_row.expected_date
    target_pair = (expected_row.patient_id, expected_row.plan_item_id)
    for r in real_pool:
        # Defesa: o caller deveria ter filtrado o pool por
        # ``(patient_id, plan_item_id)``; pulamos qualquer item que
        # pertenca a outro par para garantir (ex.: dados antigos do
        # csv_importer onde plan_item_id e' NULL).
        if (r.patient_id, r.plan_item_id) != target_pair:
            continue
        if (r.appointment_id, r.plan_item_id) in consumed:
            continue
        r_date = _to_date(r.appointment_start)
        delta_days = abs((r_date - target).days)
        if delta_days <= MATCH_GRACE_DAYS:
            return r
        # Mesmo early-exit do _find_match: como real_pool esta'
        # ordenado ASC, quando r_date - target passa de MATCH_GRACE_DAYS
        # no lado "depois", nenhum match futuro eh' possivel.
        if r_date > target and delta_days > MATCH_GRACE_DAYS:
            break
    return None


# ---------------------------------------------------------------------------
# compute_next_expected_date
# ---------------------------------------------------------------------------


def compute_next_expected_date(
    expected: list[ExpectedAppointment],
    today: date,
    *,
    periodicity_by_item: PeriodicityMap | None = None,
) -> list[tuple[ExpectedAppointment, date | None]]:
    """Deriva o proximo ``expected_date`` para cada item (regra Q9).

    Algoritmo:
      1. Agrupa ``expected`` por ``(patient_id, plan_item_id)``.
      2. Para cada grupo, identifica a row com ``max(session_index)``
         que tenha ``last_actual_date is not None`` (a "ultima sessao
         real atendida" naquele item).
      3. Resolve ``period``:
         a. Se ``periodicity_by_item[(patient_id, plan_item_id)]`` existe
            no lookup explicito, usa esse valor.
         b. Senao, deriva do gap entre as 2 ultimas ``expected_date`` do
            grupo (caso normal -- o wizard PDF ja' gera N rows com
            offset regular).
      4. Se ``last_actual_date is None`` OU ``period is None`` (sentinela
         ``dose unica``): retorna ``None`` (sem rolante).
      5. Caso contrario: ``next = last_actual_date + period``.

    Args:
        expected: lista de ``ExpectedAppointment`` (estado atual,
            pos-``apply_last_actual_date``).
        today: data de referencia. NAO usada no calculo (mantida na
            assinatura por simetria com ``apply_last_actual_date``).
        periodicity_by_item: lookup opcional ``(patient_id, plan_item_id)
            -> periodicity_days``. Use quando a periodicidade do item
            mudou desde o cadastro original (cenario Q4 do plano).

    Returns:
        Lista de tuplas ``(row_referencia, next_expected_date_ou_None)``,
        uma por ``(patient_id, plan_item_id)`` com ``last_actual_date``
        preenchido. ``None`` na tupla significa "nao ha' proximo" (item
        sem periodicidade, ou sem sessoes reais ainda).

    Raises:
        TypeError: se ``today`` nao for ``datetime.date`` (N7 E5 -- pure).
    """
    if not isinstance(today, date):
        raise TypeError(
            f"today deve ser datetime.date (recebido: {type(today).__name__}; "
            f"valor: {today!r}). Verifique o caller -- o uso de None ou "
            f"string quebra o calculo de comparecimento silenciosamente."
        )

    groups: dict[tuple[str, str], list[ExpectedAppointment]] = defaultdict(list)
    for e in expected:
        groups[(e.patient_id, e.plan_item_id)].append(e)

    results: list[tuple[ExpectedAppointment, date | None]] = []
    for key, group in groups.items():
        # Encontra a row "mais recente atendida" -- maior session_index
        # com last_actual_date setado. Isso representa a ancora Q9.
        attended_rows = [e for e in group if e.last_actual_date is not None]
        if not attended_rows:
            # Item ainda nao tem sessao real -> sem rolante (D6).
            continue
        latest = max(attended_rows, key=lambda e: e.session_index)
        assert latest.last_actual_date is not None  # narrowing para type checker

        # Resolve period.
        if periodicity_by_item is not None and key in periodicity_by_item:
            period = periodicity_by_item[key]
        else:
            period = _derive_period(group)

        if period is None or period <= 0:
            # Dose unica (None) ou period invalido (0) -- sem rolante (D6).
            results.append((latest, None))
            continue

        next_date = latest.last_actual_date + timedelta(days=period)
        results.append((latest, next_date))

    return results


def _derive_period(group: list[ExpectedAppointment]) -> int | None:
    """Deriva ``periodicity_days`` a partir de 2 rows consecutivas do grupo.

    Usa a mediana dos gaps para robustez contra 1 outlier (ex.: wizard
    que gerou 1 row com offset errado). Para grupos com < 2 rows,
    retorna ``None`` (nao da' para derivar).
    """
    if len(group) < 2:
        return None
    sorted_group = sorted(group, key=lambda e: e.session_index)
    gaps: list[int] = []
    for prev, nxt in zip(sorted_group, sorted_group[1:]):
        gap = (nxt.expected_date - prev.expected_date).days
        if gap > 0:
            gaps.append(gap)
    if not gaps:
        return None
    # Mediana (sem numpy para manter o modulo puro-stdlib).
    sorted_gaps = sorted(gaps)
    mid = len(sorted_gaps) // 2
    if len(sorted_gaps) % 2 == 0:
        return (sorted_gaps[mid - 1] + sorted_gaps[mid]) // 2
    return sorted_gaps[mid]


__all__ = [
    # Constants
    "ATTENDED_REAL_STATUS",
    "ROLLED_STATUS",
    "MISSED_STATUS",
    "PLANNED_STATUS",
    "MATCH_GRACE_DAYS",
    "PeriodicityMap",
    # Pure functions
    "apply_last_actual_date",
    "compute_next_expected_date",
    # _find_match e _derive_period sao privados (prefixo _) -- nao exportados.
]
