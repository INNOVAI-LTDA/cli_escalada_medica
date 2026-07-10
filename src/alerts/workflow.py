"""MVP Jornada Clinica -- Fase 6 (workflow state machine).

Motivacao (``docs/mvp_plano.md`` Secao 3 Fase 6, linha 161):

  "...workflow state machine: ``open -> justified -> closed``, com
  ``closed -> reopened``."

Este modulo implementa a **state machine pura** (N7 E5 -- funcao
levanta TypeError para inputs invalidos; caller decide o que fazer
com a mensagem de erro PT-BR). O state machine e' chamado pela UI
apos o usuario clicar "Justificar" / "Fechar" / "Reabrir" e o
validator (``justification.py``) aprovar o texto.

Tabela de transicoes (D2 + D-Reopen do plano):

  ==============  =========  ===========  ===================================
  status atual    action     novo status  payload esperado
  ==============  =========  ===========  ===================================
  ``open``        ``justify`` ``justified`` ``{text: str, actor: str}``
  ``justified``   ``close``   ``closed``    ``{actor: str}``
  ``closed``      ``reopen``  ``open``      ``{reason: str, actor: str}``
  qualquer outro  qualquer   ``(current)`` erro: "transicao invalida ..."
  ==============  =========  ===========  ===================================

Por que ``reopened`` NAO aparece como estado estavel (D2):
  ``reopened`` e' um **estado transitorio** -- o boundary N7 E6
  (``audit.append_audit_entry``) registra a transicao
  ``closed -> reopened -> open`` em **2 audit entries** (action='reopened'
  + action='open') preservando o evento no historico sem precisar
  manter o status como estavel. Isso simplifica o state machine
  puro e a UI (4 tabs de status: Abertos / Justificados / Fechados
  / Reabertos -- mas "Reabertos" e' derivado de ``audit.action='reopened'``
  nos ultimos X dias, nao do status atual).

API publica:
  * :func:`next_status` -- state machine pura
    ``(current, action, **payload) -> (new_status, error_msg)``.
  * :data:`ALLOWED_STATUSES` -- tupla dos 3 status estaveis do MVP.
    (Nota: ``reopened`` nao entra -- e' transitorio.)
  * :data:`ALLOWED_ACTIONS` -- tupla das 3 acoes do UI.

Mensagens em **PT-BR** (N7 E5 -- mensagem vai para ``st.error``).

Coexistencia com Caminho B:
  * O state machine **so' opera em status MVP** (``open``/``justified``
    /``closed``). Caminho B usa ``status='Aberto'``/``'Em analise'``/
    ``'Resolvido'`` (PT-BR capitalized) -- a UI nao chama este
    state machine para eles. Quem cuida da "traducao" e' a UI
    (Fase 6 Commit 2) via filtro de origem.
"""
from __future__ import annotations

from typing import Final

# ---------------------------------------------------------------------------
# Constantes canonicas
# ---------------------------------------------------------------------------

#: Status estaveis do MVP (os unicos que aparecem na coluna ``alerts.status``
#: apos o boundary N7 E6 escrever). ``reopened`` e' transitorio -- ver docstring
#: do modulo.
ALLOWED_STATUSES: Final[tuple[str, ...]] = ("open", "justified", "closed")

#: Acoes expostas pela UI. Cada uma corresponde a um botao no
#: ``src/pages/alertas.py``: "Justificar" / "Fechar" / "Reabrir".
ALLOWED_ACTIONS: Final[tuple[str, ...]] = ("justify", "close", "reopen")

#: Acoes que **resetam** ``justification_text`` ao aplicar. Usado
#: pelo boundary N7 E6 (nao por este modulo puro) para saber quais
#: campos limpar. Documentado para referencia em outros modulos.
ACTIONS_THAT_CLEAR_JUSTIFICATION: Final[frozenset[str]] = frozenset({"reopen"})


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------


def _payload_required_for(action: str) -> tuple[str, ...]:
    """Tupla de chaves que ``action`` exige em ``**payload``.

    Helper privado -- facilita a validacao centralizada em
    :func:`next_status`. Single source of truth.
    """
    if action == "justify":
        return ("text", "actor")
    if action == "close":
        return ("actor",)
    if action == "reopen":
        return ("reason", "actor")
    raise ValueError(f"acao desconhecida: {action!r}")


def _is_status_valido(status: str) -> bool:
    """``status`` e' um dos :data:`ALLOWED_STATUSES`?"""
    return status in ALLOWED_STATUSES


# ---------------------------------------------------------------------------
# API publica
# ---------------------------------------------------------------------------


def next_status(
    current: str,
    action: str,
    **payload: object,
) -> tuple[str, str]:
    """State machine puro ``current + action -> (new, error)``.

    Args:
      current: status atual do alerta (``"open"``, ``"justified"``
        ou ``"closed"``). Aceita tambem ``"reopened"`` ou
        valores do Caminho B (``"Aberto"``, etc.) -- mas o resultado
        sera' **erro de status invalido**.
      action: acao solicitada (``"justify"``, ``"close"`` ou
        ``"reopen"``).
      **payload: campos exigidos pela acao (``text``/``actor``/
        ``reason``). Validacao por chave + valor nao-vazio.

    Returns:
      Tupla ``(new_status, error_msg)``:
        * Sucesso: ``(new_status, "")``.
        * Erro de status: ``(current, "Status invalido: ..." )``.
        * Erro de acao: ``(current, "Acao invalida: ..." )``.
        * Erro de payload: ``(current, "Payload incompleto: ..." )``.
        * Erro de transicao: ``(current, "Transicao invalida: ..." )``.

    Raises:
      TypeError: se ``current`` ou ``action`` nao forem ``str``.

    Examples:
      >>> next_status("open", "justify", text="viagem 2026-08-01", actor="dra.ana")
      ('justified', '')
      >>> next_status("justified", "close", actor="dra.ana")
      ('closed', '')
      >>> next_status("closed", "reopen", reason="paciente pediu", actor="dra.ana")
      ('open', '')
      >>> next_status("open", "close", actor="dra.ana")
      ('open', 'Transicao invalida: open -> close. Esperado: justify.')

    Note:
      Este modulo NAO chama validators (``justification.validate_*``)
      -- a UI chama o validator ANTES de chamar ``next_status`` para
      mostrar feedback detalhado do erro (chars min, tag ausente,
      etc.). ``next_status`` so' confere o payload minimo.

      Caller (UI de alertas):
        1. ``ok, err = validate_justification(text, actor)``
        2. ``if not ok: st.error(err); return``
        3. ``new, err = next_status(alert.status, 'justify',
                                       text=text, actor=actor)``
        4. ``if err: st.error(err); return`` (impossivel se validate_ok)
        5. ``persistence.set_justification(alert_id, text, actor)``
    """
    if not isinstance(current, str):
        raise TypeError(
            f"current deve ser str; recebi {type(current).__name__}. "
            "Verifique o caller que extraiu alert.status do DataFrame."
        )
    if not isinstance(action, str):
        raise TypeError(
            f"action deve ser str; recebi {type(action).__name__}. "
            "Verifique o caller que mapeou o botao clicado."
        )

    # Valida status (current).
    if not _is_status_valido(current):
        # Caminho B ou valor inesperado -- mensagem robusta.
        status_list = ", ".join(repr(s) for s in ALLOWED_STATUSES)
        return current, (
            f"Status invalido: {current!r}. "
            f"O workflow MVP aceita apenas {status_list}. "
            f"Alertas do Caminho B (status PT-BR como 'Aberto') "
            f"sao gerenciados por outra rotina."
        )

    # Valida action.
    if action not in ALLOWED_ACTIONS:
        actions_list = ", ".join(ALLOWED_ACTIONS)
        return current, (
            f"Acao invalida: {action!r}. "
            f"Acoes esperadas: {actions_list}."
        )

    # Valida payload (chaves requeridas + valores nao-vazios).
    required = _payload_required_for(action)
    missing: list[str] = []
    empty: list[str] = []
    for key in required:
        if key not in payload:
            missing.append(key)
            continue
        valor = payload[key]
        if not isinstance(valor, str) or not valor.strip():
            empty.append(key)
    if missing or empty:
        parts: list[str] = []
        if missing:
            parts.append(f"faltando {missing}")
        if empty:
            parts.append(f"vazias {empty}")
        detail = "; ".join(parts)
        return current, (
            f"Payload incompleto para acao {action!r}: {detail}. "
            f"Campos exigidos: {list(required)}."
        )

    # Tabela de transicoes.
    if current == "open" and action == "justify":
        return "justified", ""
    if current == "justified" and action == "close":
        return "closed", ""
    if current == "closed" and action == "reopen":
        # ``reopened`` e' transitorio -- state machine puro vai direto para 'open'.
        # O boundary N7 E6 registra ``action='reopened'`` no audit **antes** de
        # aplicar este ``next_status`` no DataFrame, preservando o evento.
        return "open", ""

    # Transicao invalida -- monta mensagem com acoes validas a partir de
    # ``current`` para UX mais claro.
    acoes_validas: list[str] = []
    if current == "open":
        acoes_validas = ["justify"]
    elif current == "justified":
        acoes_validas = ["close"]
    elif current == "closed":
        acoes_validas = ["reopen"]
    actions_str = ", ".join(acoes_validas) if acoes_validas else "nenhuma"
    return current, (
        f"Transicao invalida: {current!r} nao pode receber "
        f"{action!r}. Acoes esperadas a partir de {current!r}: "
        f"{actions_str}."
    )


__all__ = [
    "ACTIONS_THAT_CLEAR_JUSTIFICATION",
    "ALLOWED_ACTIONS",
    "ALLOWED_STATUSES",
    "next_status",
]
