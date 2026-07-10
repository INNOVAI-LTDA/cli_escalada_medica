"""Testes do validador puro de justificativas (MVP Fase 6).

Cobertura: 8 testes puros (N7 E5 -- funcao levanta, NAO captura)
para :func:`src.alerts.justification.validate_justification` e
:func:`src.alerts.justification.validate_reopen_reason`.

LGPD: zero I/O, zero fixtures de ``data/csv/``. Todos os parametros
sao strings sinteticas inline.

Cenarios cobertos:
  1: caminho feliz (texto + tag + actor).
  2: < 10 chars.
  3: 10+ chars sem tag.
  4: actor vazio.
  5: texto vazio.
  6: texto so' com espacos.
  7: tag com acento (normalizacao ASCII).
  8: validate_reopen_reason < 10 chars.
"""
from __future__ import annotations

import pytest

from src.alerts.justification import (
    MIN_JUSTIFICATION_CHARS,
    MIN_REOPEN_CHARS,
    REQUIRED_JUSTIFICATION_TAGS,
    validate_justification,
    validate_reopen_reason,
)

# ---------------------------------------------------------------------------
# 1: caminho feliz
# ---------------------------------------------------------------------------


def test_validate_justification_texto_longo_com_tag_e_actor_retorna_ok():
    """Texto com >= 10 chars + tag valida + actor nao-vazio."""
    ok, err = validate_justification(
        "viagem - retorno 2026-08-01",
        "dra.ana",
    )
    assert ok is True
    assert err == ""


def test_validate_justification_tag_remarcacao_com_acento_normalizada():
    """Tag acentuada "Remarcacao" deve casar via strip_accents_light."""
    ok, err = validate_justification(
        "Remarcação de consulta por solicitação do paciente",
        "dra.ana",
    )
    assert ok is True
    assert err == ""


def test_validate_justification_tag_erro_caixa_alta():
    """Tag em CAIXA_ALTA deve casar via lowercase."""
    ok, err = validate_justification(
        "ERRO no cadastro do item",
        "admin.joao",
    )
    assert ok is True
    assert err == ""


def test_validate_justification_min_chars_exatos():
    """Texto com exatamente MIN_JUSTIFICATION_CHARS + tag."""
    # 10 chars totais incluindo tag. "viagem" (6) + "-" (1) + "abc" (3) = 10.
    texto = "viagem-abc"
    assert len(texto) == MIN_JUSTIFICATION_CHARS
    ok, err = validate_justification(texto, "dra.ana")
    assert ok is True
    assert err == ""


# ---------------------------------------------------------------------------
# 2: < 10 chars
# ---------------------------------------------------------------------------


def test_validate_justification_texto_com_nove_chars_falha_com_msg_pt_br():
    """Texto com 9 chars uteis (< MIN_JUSTIFICATION_CHARS=10) deve falhar."""
    # "viagem" (6) + " ab" (3) = 9 chars -- dentro do limite da tag mas curto.
    texto = "viagem ab"
    assert len(texto.strip()) == 9
    ok, err = validate_justification(texto, "dra.ana")
    assert ok is False
    msg = err.lower()
    assert "10" in msg
    assert "caracteres" in msg or "chars" in msg
    assert "9" in msg  # reporta quantos chars recebeu


# ---------------------------------------------------------------------------
# 3: 10+ chars sem tag
# ---------------------------------------------------------------------------


def test_validate_justification_sem_tag_falha_apontando_tags_validas():
    """Texto longo sem nenhuma tag canonica deve falhar listando tags."""
    texto = "o paciente esteve ausente por motivo pessoal"  # 41 chars, sem tag
    ok, err = validate_justification(texto, "dra.ana")
    assert ok is False
    msg = err.lower()
    assert "tag" in msg
    # Mensagem deve listar as 4 tags.
    for tag in REQUIRED_JUSTIFICATION_TAGS:
        assert tag in msg, f"tag {tag!r} nao aparece na mensagem de erro"


# ---------------------------------------------------------------------------
# 4: actor vazio
# ---------------------------------------------------------------------------


def test_validate_justification_actor_vazio_falha():
    """Texto + tag OK, mas actor vazio deve falhar."""
    texto = "viagem - retorno 2026-08-01"
    ok, err = validate_justification(texto, "")
    assert ok is False
    msg = err.lower()
    assert "quem" in msg or "justificando" in msg or "vazio" in msg


def test_validate_justification_actor_apenas_whitespace_falha():
    """Actor com apenas espacos deve falhar (mesma mensagem, mas via strip)."""
    texto = "viagem - retorno 2026-08-01"
    ok, err = validate_justification(texto, "   ")
    assert ok is False
    assert "quem" in err.lower() or "vazio" in err.lower() or "justificando" in err.lower()


# ---------------------------------------------------------------------------
# 5-6: texto vazio / so' com espacos
# ---------------------------------------------------------------------------


def test_validate_justification_texto_vazio_falha_no_char_check():
    """Texto vazio deve falhar com a regra de min chars."""
    ok, err = validate_justification("", "dra.ana")
    assert ok is False
    msg = err.lower()
    assert "10" in msg or "caracteres" in msg


def test_validate_justification_texto_apenas_whitespace_falha():
    """Texto so' com espacos falha na regra de chars uteis."""
    ok, err = validate_justification("          ", "dra.ana")  # 10 espacos
    assert ok is False
    assert "10" in err or "caracteres" in err.lower()


# ---------------------------------------------------------------------------
# 7: bonus -- type validation
# ---------------------------------------------------------------------------


def test_validate_justification_text_nao_str_levanta_type_error_pt_br():
    """text como int (bug de caller) deve levantar TypeError (N7 E5)."""
    with pytest.raises(TypeError) as exc_info:
        validate_justification(123, "dra.ana")  # type: ignore[arg-type]
    msg = str(exc_info.value).lower()
    assert "text" in msg
    assert "str" in msg


def test_validate_justification_actor_nao_str_levanta_type_error_pt_br():
    """actor como None deve levantar TypeError (N7 E5)."""
    with pytest.raises(TypeError) as exc_info:
        validate_justification("viagem 2026-08-01", None)  # type: ignore[arg-type]
    msg = str(exc_info.value).lower()
    assert "actor" in msg
    assert "str" in msg


# ---------------------------------------------------------------------------
# 8: validate_reopen_reason
# ---------------------------------------------------------------------------


def test_validate_reopen_reason_texto_longo_sem_tag_retorna_ok():
    """Reopen reason >= MIN_REOPEN_CHARS sem tag obrigatoria."""
    ok, err = validate_reopen_reason(
        "paciente solicitou retorno antes do previsto",
    )
    assert ok is True
    assert err == ""


def test_validate_reopen_reason_curto_falha():
    """Reopen reason < MIN_REOPEN_CHARS deve falhar."""
    ok, err = validate_reopen_reason("curto")  # 5 chars
    assert ok is False
    msg = err.lower()
    assert "10" in msg
    assert "reabertura" in msg or "reabert" in msg


def test_validate_reopen_reason_vazio_falha():
    """Reopen reason vazio deve falhar com 0 chars reportados."""
    ok, err = validate_reopen_reason("")
    assert ok is False
    assert "0" in err  # reporta 0 chars uteis


def test_validate_reopen_reason_nao_str_levanta_type_error():
    """text nao-str deve levantar TypeError."""
    with pytest.raises(TypeError) as exc_info:
        validate_reopen_reason(42)  # type: ignore[arg-type]
    msg = str(exc_info.value).lower()
    assert "text" in msg
    assert "str" in msg


# ---------------------------------------------------------------------------
# constantes (regression -- protege contra mudanca acidental)
# ---------------------------------------------------------------------------


def test_min_justification_chars_e_10():
    """D7 do plano: limite documentado em 10 chars."""
    assert MIN_JUSTIFICATION_CHARS == 10


def test_min_reopen_chars_e_10():
    """D14 do plano: reopen usa o mesmo limite."""
    assert MIN_REOPEN_CHARS == 10


def test_required_tags_sao_4_canonicas():
    """Tags da ata §6 + D7 do plano. Protege contra reorder/rename acidental."""
    assert set(REQUIRED_JUSTIFICATION_TAGS) == {
        "viagem", "remarcacao", "erro", "outro",
    }
