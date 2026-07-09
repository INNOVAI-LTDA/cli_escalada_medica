"""Severity classifier for the alerts module (MVP Fase 5).

Implementa a matriz ``docs/cliente_reuniao_2026-06-30.md`` sec. 9
(``"Classificacao de alertas"``) que mapeia ``treatment_plan_items``
(category, frequency_type) -> ``(severity, owner_role,
alert_category, description)``.

N7 (exception handling) -- **FUNCAO PURA** (N7 E5):
  Esta funcao NAO captura excecoes internamente. Erros de tipo
  (``item_category=""``) sao levantados como ``ValueError`` com
  mensagem em PT-BR para o caller decidir. Logging, I/O e fallbacks
  silenciosos NAO acontecem aqui -- isso fica na camada de fronteira
  (:mod:`src.alerts.persistence`, N7 E6).

Tabela de mapeamento (cobertura Fase 5; demais casos caem no fallback
``"Status pendente"``):

  ============================  ===========  ===========  ====================================
  item.category (v1)            frequency    severity     categoria MVP
  ============================  ===========  ===========  ====================================
  ``"Injetaveis"``              ``"Semanal"``  ``"high"``  ``"Sessao perdida (injetavel)"``
  ``"Medicamento manipulado"``  ``"Semanal"``  ``"high"``  ``"Sessao perdida (injetavel)"``
  ``"Acompanhamento prof."``    ``"Mensal"``   ``"high"``  ``"Sessao perdida (profissional)"``
  outras combinacoes            *             ``"medium"`` ``"Status pendente"``
  ============================  ===========  ===========  ====================================

  (``owner_role`` segue ``enfermagem`` para injetaveis, ``agendamento``
  para profissional; ``enfermagem`` para ``"Status pendente"``.)

Texto sem acento nas constantes PT-BR: o ``alert_id`` (Fase 5 / D10)
usa prefixo ``"jorn_"`` e o resto e' hash ASCII (ver
:func:`src.alerts.generator._natural_key`). Strings PT-BR nas
constantes sao apenas para categorizacao e descricao -- fluem pela
UI como UTF-8 explicito (``tests/test_alertas.py`` ja valida UTF-8 no
``alert_type``).

Determinismo:
  Funcao pura -- sem I/O, sem ``date.today()`` implicito, sem ordem
  de dicionario que afete saida. Testes deterministicos em
  ``tests/test_alerts_severity.py``.
"""
from __future__ import annotations

from typing import Final

from src.alerts.types import AlertRecord, OwnerRole, Severity


# ---------------------------------------------------------------------------
# Constantes -- textos canonicos (sem acento nas chaves de dicionario para
# sobreviver ao cp1252 do Streamlit Community Cloud).
# ---------------------------------------------------------------------------

#: Categoria MVP para ``"Sessao perdida (injetavel)"``. Usada como
#: ``alerts.category`` quando items de injetavel/MV sem comparecimento
#: semanal extrapolam a graca de 1 dia (Matcher estrito Q5).
CATEGORY_SESSAO_PERDIDA_INJETAVEL: Final[str] = "Sessao perdida (injetavel)"

#: Categoria MVP para ``"Sessao perdida (profissional)"``.
CATEGORY_SESSAO_PERDIDA_PROFISSIONAL: Final[str] = (
    "Sessao perdida (profissional)"
)

#: Categoria MVP para ``"Status pendente"`` (fallback quando a condicao
#: da matriz nao casa em nenhuma das duas primeiras linhas).
CATEGORY_STATUS_PENDENTE: Final[str] = "Status pendente"

#: Categoria MVP para ``"Paciente ausente no Excel"`` (regra cross-table --
#: paciente tem expected_appointments e zero appointments). Setada pelo
#: :func:`src.alerts.generator._detect_patient_absence` (Fase 5 / Commit 2);
#: este modulo :mod:`severity` nao a emite.
CATEGORY_PACIENTE_AUSENTE_EXCEL: Final[str] = "Paciente ausente no Excel"

#: Templates de descricao PT-BR. Cada string tem pelo menos 10 chars
#: (validado pelo teste :func:`tests.test_alerts_severity.test_description_min_10_chars`).
#: ``{}`` e' substituido por data esperada (quando aplicavel).
_DESCRICAO_SESSAO_INJETAVEL: Final[str] = (
    "Sessao injetavel/medicamento esperada em {} nao foi atendida "
    "ate hoje. Verificar com a equipe de enfermagem."
)
_DESCRICAO_SESSAO_PROFISSIONAL: Final[str] = (
    "Consulta profissional mensal esperada em {} nao foi localizada. "
    "Confirmar com o agendamento."
)
_DESCRICAO_STATUS_PENDENTE: Final[str] = (
    "Status da sessao esperada em {} segue pendente alem do prazo "
    "previsto. A equipe tecnica deve atualizar."
)

#: Severidades.
_SEVERITY_HIGH: Final[Literal["high"]] = "high"
_SEVERITY_MEDIUM: Final[Literal["medium"]] = "medium"

#: Owner roles.
_OWNER_ENFERMAGEM: Final[Literal["enfermagem"]] = "enfermagem"
_OWNER_AGENDAMENTO: Final[Literal["agendamento"]] = "agendamento"


# ---------------------------------------------------------------------------
# classify
# ---------------------------------------------------------------------------


def classify(
    item_category: str,
    frequency_type: str,
    *,
    expected_date_iso: str | None = None,
) -> tuple[Severity, OwnerRole, str, str]:
    """Mapeia (item.category, frequency_type) -> matriz §9 da ata.

    Args:
      item_category: valor da coluna ``treatment_plan_items.category``
        (v1 PT-BR). Em producao: ``"Injetaveis"``, ``"Medicamento
        manipulado"``, ``"Acompanhamento profissional"``, etc.
      frequency_type: valor da coluna ``treatment_plan_items.frequency_type``
        (ex.: ``"Semanal"``, ``"Mensal"``, ``"Diaria"``, ``"Dose unica"``).
      expected_date_iso: data esperada no formato ISO ``"YYYY-MM-DD"``
        (opcional). Quando fornecida, e' interpolada na descricao;
        senao, a descricao fica generica (sem a data). Como Fase 5
        emite o alerta **antes** de decidir a data, esta funcao nao
        exige o parametro; :func:`src.alerts.generator.generate_alerts_from_jornada`
        (Commit 2) passa a data quando disponivel.

    Returns:
      Tupla ``(severity, owner_role, category, description)``. O
      caller grava ``category`` e ``description`` em
      ``AlertRecord``.

    Raises:
      TypeError: se ``item_category`` ou ``frequency_type`` nao forem
        ``str``.
      ValueError: se algum dos dois parametros for string vazia ou
        ``None``. Mensagem em PT-BR (N7 E5 -- caller loga e decide).

    Note:
      Defaults de retorno quando a combinacao (category, frequency)
      NAO esta na matriz §9 das duas primeiras linhas: severity=medium,
      owner_role=enfermagem, category="Status pendente". Isso
      preserva o principio de que **toda** sessao esperada com graca
      vencida gera alerta -- a equipe tecnica decide se vale a pena.
    """
    if not isinstance(item_category, str):
        raise TypeError(
            f"item_category deve ser str; recebi {type(item_category).__name__}. "
            "Verifique o caller que construiu o dict de treatment_plan_items."
        )
    if not isinstance(frequency_type, str):
        raise TypeError(
            f"frequency_type deve ser str; recebi {type(frequency_type).__name__}. "
            "Verifique o caller que construiu o dict de treatment_plan_items."
        )
    if not item_category.strip():
        raise ValueError(
            "item_category nao pode ser vazio. "
            "Item sem categoria classificada cai no fallback 'Status pendente' "
            "(decisao D8 do plano Fase 5); passar string vazia e' erro de caller."
        )
    if not frequency_type.strip():
        raise ValueError(
            "frequency_type nao pode ser vazio. "
            "Item sem frequencia classificada cai no fallback 'Status pendente' "
            "(decisao D8 do plano Fase 5); passar string vazia e' erro de caller."
        )

    categoria_normalizada = item_category.strip().lower()
    frequencia_normalizada = frequency_type.strip().lower()

    # Linhas 1-2 da matriz §9 -- injetaveis/MV semanais.
    if categoria_normalizada in {"injetaveis", "medicamento manipulado"}:
        if frequencia_normalizada == "semanal":
            return (
                _SEVERITY_HIGH,
                _OWNER_ENFERMAGEM,
                CATEGORY_SESSAO_PERDIDA_INJETAVEL,
                _fmt_descricao(_DESCRICAO_SESSAO_INJETAVEL, expected_date_iso),
            )

    # Linha 3 da matriz -- profissional mensal.
    if categoria_normalizada == "acompanhamento profissional":
        if frequencia_normalizada == "mensal":
            return (
                _SEVERITY_HIGH,
                _OWNER_AGENDAMENTO,
                CATEGORY_SESSAO_PERDIDA_PROFISSIONAL,
                _fmt_descricao(_DESCRICAO_SESSAO_PROFISSIONAL, expected_date_iso),
            )

    # Fallback (linha 4 da matriz -- "Status permanece agendado/atrasado").
    # Cobre: (a) injetavel mensal, (b) profissional semanal, (c) item
    # com categoria nao-classificada ("Diaria", "dose unica", etc.).
    return (
        _SEVERITY_MEDIUM,
        _OWNER_ENFERMAGEM,
        CATEGORY_STATUS_PENDENTE,
        _fmt_descricao(_DESCRICAO_STATUS_PENDENTE, expected_date_iso),
    )


def severity_to_priority(severity: Severity) -> str:
    """Traduz severity EN -> priority PT-BR para UI ``src/pages/alertas.py``.

    Args:
      severity: chave canonica ``"high"`` / ``"medium"`` / ``"low"``.

    Returns:
      String PT-BR usada pela coluna ``priority`` da tabela ``alerts``
      (mesmo padrao de ``src/core/alerts.py`` e do filtro
      ``PRIORITY_ORDER`` em ``src/pages/alertas.py:12``).
    """
    if severity == "high":
        return "Alta"
    if severity == "medium":
        return "Media"
    return "Baixa"


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------


def _fmt_descricao(template: str, expected_date_iso: str | None) -> str:
    """Insere a data ISO no ``{}`` do template ou retorna o template cru.

    Quando ``expected_date_iso`` e' ``None`` (caso comum durante testes
    de :func:`classify` puro), o ``{}`` permanece literalmente como
    placeholder -- a :func:`src.alerts.generator.generate_alerts_from_jornada`
    (Commit 2) substitui depois via :func:`str.format`. Chamadas com
    data ja preenchida (testes integrados no Commit 2) recebem a string
    formatada.
    """
    if expected_date_iso is None:
        return template
    try:
        return template.format(expected_date_iso)
    except (IndexError, KeyError, ValueError):
        # Template nao tem ``{}`` -- retorna cru. Defensivo: nao
        # levanta porque e' formatacao de mensagem, nao logica.
        return template


__all__ = [
    "CATEGORY_PACIENTE_AUSENTE_EXCEL",
    "CATEGORY_SESSAO_PERDIDA_INJETAVEL",
    "CATEGORY_SESSAO_PERDIDA_PROFISSIONAL",
    "CATEGORY_STATUS_PENDENTE",
    "classify",
    "severity_to_priority",
]
