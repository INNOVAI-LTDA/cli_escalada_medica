"""Testes do state machine puro do workflow de alertas (MVP Fase 6).

Cobertura: 10 testes puros (N7 E5 -- funcao levanta, NAO captura)
para :func:`src.alerts.workflow.next_status`.

LGPD: zero I/O, zero fixtures de ``data/csv/``. Todos os parametros
sao strings + dict sinteticos inline.

Cenarios cobertos:
  1: open + justify -> justified.
  2: justified + close -> closed.
  3: closed + reopen -> open (reset).
  4: open + close (transicao invalida).
  5: justified + justify (nao permite re-justificar).
  6: closed + close (nao permite re-fechar direto).
  7: status invalido (Caminho B 'Aberto').
  8: action desconhecida.
  9: justify sem text no payload.
  10: reopen sem reason no payload.
"""
from __future__ import annotations

import pytest

from src.alerts.workflow import (
    ALLOWED_ACTIONS,
    ALLOWED_STATUSES,
    next_status,
)

# ---------------------------------------------------------------------------
# 1-3: caminho feliz -- 3 transicoes validas
# ---------------------------------------------------------------------------


def test_open_justify_retorna_justified():
    """open + justify -> justified (caminho principal da Fase 6)."""
    new, err = next_status(
        "open", "justify", text="viagem - retorno 2026-08-01", actor="dra.ana",
    )
    assert new == "justified"
    assert err == ""


def test_justified_close_retorna_closed():
    """justified + close -> closed (fecha o alerta)."""
    new, err = next_status("justified", "close", actor="dra.ana")
    assert new == "closed"
    assert err == ""


def test_closed_reopen_retorna_open():
    """closed + reopen -> open (reseta; D-Reopen do plano).

    ``reopened`` e' estado transitorio -- state machine puro vai
    direto para 'open'. O boundary N7 E6 preserva o evento
    ``action='reopened'`` separadamente no audit.
    """
    new, err = next_status(
        "closed", "reopen", reason="paciente solicitou retorno", actor="dra.ana",
    )
    assert new == "open"
    assert err == ""


# ---------------------------------------------------------------------------
# 4-6: transicoes invalidas (devem rejeitar com mensagem PT-BR)
# ---------------------------------------------------------------------------


def test_open_close_e_transicao_invalida_nao_pula_justificativa():
    """open + close -> open + erro (NÃO pode pular para closed)."""
    new, err = next_status("open", "close", actor="dra.ana")
    assert new == "open"
    assert err != ""
    msg = err.lower()
    assert "transicao" in msg or "inv" in msg
    assert "open" in msg
    # Mensagem deve listar a acao valida a partir de 'open'.
    assert "justify" in msg


def test_justified_nao_pode_re_justificar():
    """justified + justify -> justified + erro (NÃO permite re-justificar)."""
    new, err = next_status(
        "justified", "justify", text="nova justificativa tentativa", actor="dra.ana",
    )
    assert new == "justified"
    assert "transicao" in err.lower() or "inv" in err.lower()


def test_closed_nao_pode_re_fechar_direto():
    """closed + close -> closed + erro (precisa reabrir antes)."""
    new, err = next_status("closed", "close", actor="dra.ana")
    assert new == "closed"
    assert "transicao" in err.lower() or "inv" in err.lower()


# ---------------------------------------------------------------------------
# 7-8: status / action invalidos
# ---------------------------------------------------------------------------


def test_status_invalido_como_caminho_b_aberto_rejeitado():
    """Status 'Aberto' (Caminho B) NAO passa no state machine MVP.

    A UI filtra por origem antes de chamar; defense-in-depth aqui.
    """
    new, err = next_status("Aberto", "justify", text="viagem", actor="dra.ana")
    # Mensagem retornada -- valor de current preservado para caller.
    assert new == "Aberto"
    assert "status invalido" in err.lower() or "inv" in err.lower()


def test_action_desconhecida_rejeitada():
    """action 'foo' nao esta em ALLOWED_ACTIONS."""
    new, err = next_status("open", "foo", text="x", actor="dra.ana")
    assert new == "open"
    msg = err.lower()
    assert "acao invalida" in msg or "inv" in msg
    # Lista as 3 acoes validas na mensagem.
    for action in ALLOWED_ACTIONS:
        assert action in msg, f"acao {action!r} nao aparece no erro"


# ---------------------------------------------------------------------------
# 9-10: payload incompleto
# ---------------------------------------------------------------------------


def test_justify_sem_text_no_payload_falha():
    """justify exige 'text' e 'actor'. Falta 'text' -> erro."""
    new, err = next_status("open", "justify", actor="dra.ana")
    assert new == "open"
    msg = err.lower()
    assert "payload" in msg
    assert "text" in msg
    # NUNCA levanta (N7 E5); sempre retorna (current, erro_pt_br).


def test_reopen_sem_reason_no_payload_falha():
    """reopen exige 'reason' e 'actor'. Falta 'reason' -> erro."""
    new, err = next_status("closed", "reopen", actor="dra.ana")
    assert new == "closed"
    msg = err.lower()
    assert "payload" in msg
    assert "reason" in msg


def test_justify_com_actor_vazio_falha():
    """actor e' string mas so' com espacos -> trata como vazio."""
    new, err = next_status("open", "justify", text="viagem 2026-08-01", actor="   ")
    assert new == "open"
    assert "vazias" in err.lower() or "vazia" in err.lower() or "actor" in err.lower()


# ---------------------------------------------------------------------------
# type validation (N7 E5)
# ---------------------------------------------------------------------------


def test_current_nao_str_levanta_type_error_pt_br():
    """current como None -> TypeError (N7 E5)."""
    with pytest.raises(TypeError) as exc_info:
        next_status(None, "justify", text="x", actor="a")  # type: ignore[arg-type]
    msg = str(exc_info.value).lower()
    assert "current" in msg
    assert "str" in msg
    assert "caller" in msg or "verifi" in msg


def test_action_nao_str_levanta_type_error():
    """action como int -> TypeError (N7 E5)."""
    with pytest.raises(TypeError) as exc_info:
        next_status("open", 42, text="x", actor="a")  # type: ignore[arg-type]
    msg = str(exc_info.value).lower()
    assert "action" in msg
    assert "str" in msg


# ---------------------------------------------------------------------------
# constantes (regression)
# ---------------------------------------------------------------------------


def test_allowed_statuses_sao_3_status_estaveis():
    """3 status estaveis do MVP: open, justified, closed.

    ``reopened`` nao entra -- e' transitorio (D2 do plano).
    """
    assert set(ALLOWED_STATUSES) == {"open", "justified", "closed"}


def test_allowed_actions_sao_3_acoes():
    """3 acoes: justify, close, reopen."""
    assert set(ALLOWED_ACTIONS) == {"justify", "close", "reopen"}


def test_closed_reopen_eh_valido_e_nao_passa_por_justified():
    """Sanity: o caminho de reabertura NAO exige 'justified' intermediario.

    Importante porque a UI so' mostra 'Reabrir' em alertas ``closed``.
    Se o state machine exigisse passar por ``justified``, o caller
    teria que chamar ``next_status('closed', 'justify', ...)`` antes
    -- o que nao faz sentido.
    """
    new, err = next_status(
        "closed", "reopen", reason="texto longo o suficiente aqui", actor="dra.ana",
    )
    assert new == "open"
    assert err == ""
