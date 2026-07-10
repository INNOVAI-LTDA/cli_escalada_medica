"""MVP Jornada Clinica -- Fase 6 (justification validator).

Motivacao (``docs/mvp_plano.md`` Secao 3 Fase 6 + sec. 6 da ata
``docs/cliente_reuniao_2026-06-30.md``):

  Apos a Fase 5 entregar os 4 alertas MVP, a Fase 6 fecha o ciclo
  com o workflow de justificativa. A ata §6 (linha 84) define que a
  "justificativa deve gerar log administrativo: quem justificou,
  quando, paciente, item afetado, motivo e, se houver, nova data
  combinada". A §8 (linha 103) e D8 do plano exigem: "Sem
  justificativa, nao avanca".

Este modulo oferece **validacao pura** (N7 E5 -- caller loga, NAO
captura) para o texto da justificativa antes de o UI boundary
prosseguir com a transicao ``open -> justified``.

Regras (alinhadas com ``docs/mvp_plano.md:160``):
  1. ``text.strip()`` deve ter **>= 10 chars** (N7 E5 -- limite
     inspirado na regra do Caminho B Fase 6, ajustada para o
     contexto da ata).
  2. ``text`` deve conter **uma tag de categoria PT-BR** em uma lista
     canonica: ``viagem``, ``remarcacao``, ``erro``, ``outro``. A
     deteccao e' **case-insensitive** e ignora acento (espelha
     ``src.core.mapping._strip_accents`` para ASCII-safety do log).
  3. ``actor.strip()`` deve ser nao-vazio (D-Actor da sessao de
     plan mode: texto livre via ``st.text_input``).

Mensagens em **PT-BR** (N7 E5 -- mensagem vai para ``st.error`` e
audit ``payload``; usuario final e' a equipe da clinica).

API publica:
  * :func:`validate_justification` -- (text, actor) -> ``(ok, error_msg)``.
  * :func:`validate_reopen_reason` -- (text) -> ``(ok, error_msg)``. Sem
    tag (reabertura e' excessao; ver D14 do plano).
  * :data:`REQUIRED_JUSTIFICATION_TAGS` -- tupla das 4 tags canonicas.
  * :data:`MIN_JUSTIFICATION_CHARS` / :data:`MIN_REOPEN_CHARS` -- limites.
  * :func:`_strip_accents_light` -- helper ASCII-safety para tags.

Coexistencia com Caminho B:
  * Caminho B **nao tem** workflow de justificativa (Caminho B/Fase 3
    escreve ``status="Aberto"`` e nunca atualiza). UI (Fase 6) so'
    aplica este validator em alertas MVP (``alert_id.startswith("jorn_")``).
"""
from __future__ import annotations

from typing import Final

# ---------------------------------------------------------------------------
# Constantes canonicas
# ---------------------------------------------------------------------------

#: Tags PT-BR aceitas na justificativa. Comparacao case-insensitive e
#: ignora acento (a UI mostra "Remarcacao" mas o validator compara
#: forma ASCII "remarcacao"). Tupla imutavel -- fonte da verdade para
#: a lista de tags reconhecidas no validator E no audit payload.
REQUIRED_JUSTIFICATION_TAGS: Final[tuple[str, ...]] = (
    "viagem",
    "remarcacao",
    "erro",
    "outro",
)

#: Tamanho minimo do texto da justificativa (chars apos strip).
#: Doc: ``docs/mvp_plano.md:160`` exige >= 10 chars. Constante frozen
#: para auditoria.
MIN_JUSTIFICATION_CHARS: Final[int] = 10

#: Tamanho minimo do ``reopen_reason``. Espelha o limite de
#: ``justification_text`` para consistencia (D14 do plano).
MIN_REOPEN_CHARS: Final[int] = 10


# ---------------------------------------------------------------------------
# Helpers internos
# ---------------------------------------------------------------------------


def _strip_accents_light(text: str) -> str:
    """Remove acentos PT-BR para comparacao ASCII-safe das tags.

    Implementacao minimalista -- so' normaliza as 5 vogais acentuadas
    + cedilha. Nao tenta cobrir todos os casos de Unicode; tags
    canonicas sao palavras simples sem caracteres compostos.

    Espelha o helper ``src.core.mapping._strip_accents`` sem importar
    o modulo (mantem ``justification.py`` puro -- zero side-effects).
    """
    out = text
    # ordem importa: "&" variantes primeiro para nao corromper "&" -> "a"
    out = out.replace("ã", "a").replace("á", "a").replace("à", "a")
    out = out.replace("é", "e").replace("ê", "e")
    out = out.replace("í", "i")
    out = out.replace("ó", "o").replace("ô", "o").replace("õ", "o")
    out = out.replace("ú", "u")
    out = out.replace("ç", "c")
    out = out.replace("Ã", "A").replace("Á", "A").replace("À", "A")
    out = out.replace("É", "E").replace("Ê", "E")
    out = out.replace("Í", "I")
    out = out.replace("Ó", "O").replace("Ô", "O").replace("Õ", "O")
    out = out.replace("Ú", "U")
    out = out.replace("Ç", "C")
    return out


def _detect_tag(text: str) -> str | None:
    """Procura a primeira tag canonica presente em ``text``.

    Retorna a tag canonical (minuscula, sem acento) ou ``None`` se
    nenhuma for encontrada. A busca e' substring-based -- qualquer
    ocorrencia em qualquer posicao casa. Case-insensitive e ignora
    acento.
    """
    normalized = _strip_accents_light(text).lower()
    for tag in REQUIRED_JUSTIFICATION_TAGS:
        if tag in normalized:
            return tag
    return None


# ---------------------------------------------------------------------------
# API publica
# ---------------------------------------------------------------------------


def validate_justification(
    text: str,
    actor: str,
) -> tuple[bool, str]:
    """Valida texto + actor da justificativa (N7 E5 -- funcao pura).

    Args:
      text: texto da justificativa (string do ``st.text_area``).
      actor: quem esta justificando (string do ``st.text_input``).

    Returns:
      Tupla ``(ok, mensagem)``. ``ok=True`` => ``mensagem=""``.
      ``ok=False`` => ``mensagem`` traz o motivo em PT-BR para
      exibir via ``st.error`` ou logar via N7 E6.

    Raises:
      TypeError: se ``text`` ou ``actor`` nao forem ``str``.

    Regras (executadas em ordem; primeira que falha retorna):
      1. ``text`` deve ser string.
      2. ``actor`` deve ser string.
      3. ``text.strip()`` >= :data:`MIN_JUSTIFICATION_CHARS` (10).
      4. ``text`` deve conter **uma** tag em
         :data:`REQUIRED_JUSTIFICATION_TAGS` (case-insensitive, sem
         acento).
      5. ``actor.strip()`` nao-vazio.

    Examples:
      >>> validate_justification("viagem - retorno 2026-08-01", "dra.ana")
      (True, '')
      >>> validate_justification("curto demais", "dra.ana")
      (False, 'Texto da justificativa deve ter pelo menos 10 caracteres.')
      >>> validate_justification("texto longo sem tag nenhuma", "dra.ana")
      (False, 'Texto deve conter uma tag de categoria.')

    LGPD / N7:
      Funcao pura -- zero I/O. Mensagens em PT-BR. Caller (UI/streamlit
      ou boundary N7 E6) loga a mensagem de erro.
    """
    if not isinstance(text, str):
        raise TypeError(
            f"text deve ser str; recebi {type(text).__name__}. "
            "Verifique o caller do st.text_area no UI de alertas."
        )
    if not isinstance(actor, str):
        raise TypeError(
            f"actor deve ser str; recebi {type(actor).__name__}. "
            "Verifique o caller do st.text_input no UI de alertas."
        )

    text_stripped = text.strip()
    if len(text_stripped) < MIN_JUSTIFICATION_CHARS:
        return False, (
            f"Texto da justificativa deve ter pelo menos "
            f"{MIN_JUSTIFICATION_CHARS} caracteres (sem contar "
            f"espacos nas pontas). "
            f"Recebi {len(text_stripped)} chars uteis."
        )

    tag_encontrada = _detect_tag(text)
    if tag_encontrada is None:
        tags_list = ", ".join(REQUIRED_JUSTIFICATION_TAGS)
        return False, (
            f"Texto deve conter uma tag de categoria: {tags_list}. "
            f"Nenhuma tag foi encontrada."
        )

    if not actor.strip():
        return False, (
            "Quem esta justificando nao pode ficar vazio. "
            "Preencha o campo 'Quem esta justificando?' com nome, "
            "login ou identificacao da pessoa."
        )

    return True, ""


def validate_reopen_reason(text: str) -> tuple[bool, str]:
    """Valida texto de reabertura -- sem tag de categoria (D14).

    Args:
      text: texto do motivo da reabertura (string de ``st.text_area``
        em UI de alertas).

    Returns:
      Tupla ``(ok, mensagem)``. Mesma convencao de
      :func:`validate_justification`.

    Raises:
      TypeError: se ``text`` nao for ``str``.

    Regras:
      1. ``text`` deve ser string.
      2. ``text.strip()`` >= :data:`MIN_REOPEN_CHARS` (10).

    Por que sem tag? D14 do plano explica: a tag e' overhead para
    reabertura (raro, edge case). A ``justification_text`` original
    ja carrega a tag do 1o fechamento; reabrir e' registrar **por
    que a justificativa anterior nao serve mais** -- texto puro.

    Examples:
      >>> validate_reopen_reason("paciente solicitou retorno")
      (True, '')
      >>> validate_reopen_reason("curto")
      (False, 'Motivo da reabertura deve ter pelo menos 10 caracteres.')
    """
    if not isinstance(text, str):
        raise TypeError(
            f"text deve ser str; recebi {type(text).__name__}. "
            "Verifique o caller do st.text_area no UI de alertas "
            "(botao Reabrir)."
        )

    text_stripped = text.strip()
    if len(text_stripped) < MIN_REOPEN_CHARS:
        return False, (
            f"Motivo da reabertura deve ter pelo menos "
            f"{MIN_REOPEN_CHARS} caracteres (sem contar espacos "
            f"nas pontas). "
            f"Recebi {len(text_stripped)} chars uteis."
        )

    return True, ""


__all__ = [
    "MIN_JUSTIFICATION_CHARS",
    "MIN_REOPEN_CHARS",
    "REQUIRED_JUSTIFICATION_TAGS",
    "validate_justification",
    "validate_reopen_reason",
]
