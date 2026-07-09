"""Testes do classificador de severidade (MVP Jornada Clinica Fase 5).

Cobertura: 8 testes puros (N7 E5 -- funcao levanta, NAO captura).
Sao deterministicos (sem ``date.today()`` implicito) -- fixture
``REFERENCE_DATE`` fixada em 2026-06-23 (mesmo padrao de
``tests/test_core_jornada.py:54-56``).

LGPD: zero I/O, zero fixtures de ``data/csv/``. Todos os parametros
sao strings literais no proprio teste.

Cenarios:
  1-3: matriz §9 casada (injetavel+semanal, MV+semanal, prof+mensal) ->
        tupla com severity=high + categoria especifica.
  4-5: matriz §9 fora do template (injetavel mensal, prof semanal) ->
        fallback medium + "Status pendente".
  6:   input invalido (strings vazias) -> ValueError PT-BR.
  7:   categoria nao-listada + dose unica -> fallback medium.
  8:   formatacao da descricao (substituicao de ``{}`` pela data ISO).
"""
from __future__ import annotations

from typing import Final

import pytest

from src.alerts.severity import (
    CATEGORY_SESSAO_PERDIDA_INJETAVEL,
    CATEGORY_SESSAO_PERDIDA_PROFISSIONAL,
    CATEGORY_STATUS_PENDENTE,
    classify,
    severity_to_priority,
)

#: Data de referencia fixada para todos os testes -- mesmos 60s do
#: :data:`tests.test_core_jornada.REFERENCE_DATE`. Nao e' usada por
#: :func:`classify` diretamente (a funcao recebe
#: ``expected_date_iso`` opcional) mas documenta o "now" do teste.
REFERENCE_DATE: Final[str] = "2026-06-23"


# ---------------------------------------------------------------------------
# Casamentos canonicos da matriz §9 (linhas 1-3)
# ---------------------------------------------------------------------------


def test_classify_injetaveis_semanal_retorna_sessao_perdida_injetavel():
    """Linha 1 da matriz §9: injetavel Semanal -> high, enfermagem."""
    severity, owner, category, description = classify(
        "Injetaveis", "Semanal", expected_date_iso=REFERENCE_DATE,
    )
    assert severity == "high"
    assert owner == "enfermagem"
    assert category == CATEGORY_SESSAO_PERDIDA_INJETAVEL
    assert REFERENCE_DATE in description
    assert "enferm" in description.lower()  # mencao a equipe


def test_classify_medicamento_manipulado_semanal_e_injetavel():
    """Linha 2 da matriz §9: MV Semanal -> mesmo bucket da linha 1."""
    severity, owner, category, description = classify(
        "Medicamento manipulado", "Semanal", expected_date_iso=REFERENCE_DATE,
    )
    assert severity == "high"
    assert owner == "enfermagem"
    assert category == CATEGORY_SESSAO_PERDIDA_INJETAVEL
    assert REFERENCE_DATE in description


def test_classify_acompanhamento_profissional_mensal_e_sessao_perdida_profissional():
    """Linha 3 da matriz §9: profissional Mensal -> high, agendamento."""
    severity, owner, category, description = classify(
        "Acompanhamento profissional",
        "Mensal",
        expected_date_iso=REFERENCE_DATE,
    )
    assert severity == "high"
    assert owner == "agendamento"
    assert category == CATEGORY_SESSAO_PERDIDA_PROFISSIONAL
    assert REFERENCE_DATE in description
    assert "agendamento" in description.lower() or "profissional" in description.lower()


# ---------------------------------------------------------------------------
# Fallback (linha 4 da matriz §9 -- "Status permanece agendado/atrasado")
# ---------------------------------------------------------------------------


def test_classify_injetaveis_mensal_cai_em_status_pendente():
    """Fora do template (injetavel mas nao-semanal) -> fallback medium."""
    severity, owner, category, description = classify(
        "Injetaveis", "Mensal", expected_date_iso=REFERENCE_DATE,
    )
    assert severity == "medium"
    assert owner == "enfermagem"
    assert category == CATEGORY_STATUS_PENDENTE
    assert REFERENCE_DATE in description


def test_classify_acompanhamento_profissional_semanal_cai_em_status_pendente():
    """Fora do template (profissional mas nao-mensal) -> fallback medium."""
    severity, owner, category, description = classify(
        "Acompanhamento profissional",
        "Semanal",
        expected_date_iso=REFERENCE_DATE,
    )
    assert severity == "medium"
    assert owner == "enfermagem"
    assert category == CATEGORY_STATUS_PENDENTE


# ---------------------------------------------------------------------------
# Validacao de input (N7 E5 -- funcao pura levanta)
# ---------------------------------------------------------------------------


def test_classify_strings_vazias_levantam_value_error_pt_br():
    """Inputs ``""`` em qualquer campo -> ValueError (PT-BR)."""
    with pytest.raises(ValueError) as excinfo_inj:
        classify("", "Semanal")
    assert "item_category" in str(excinfo_inj.value).lower()
    assert "vazio" in str(excinfo_inj.value).lower()

    with pytest.raises(ValueError) as excinfo_freq:
        classify("Injetaveis", "")
    assert "frequency_type" in str(excinfo_freq.value).lower()
    assert "vazio" in str(excinfo_freq.value).lower()


def test_classify_categoria_nao_listada_com_dose_unica_cai_em_status_pendente():
    """Categoria exotica + dose unica -> fallback medium (decisao D8).

    A regra "Sessao perdida (injetavel)" exige Semanal -- dose unica
    cai no fallback "Status pendente" independentemente da categoria.
    """
    severity, owner, category, _ = classify(
        "Categoria exotica nunca vista", "Dose unica",
    )
    assert severity == "medium"
    assert owner == "enfermagem"  # owner do fallback
    assert category == CATEGORY_STATUS_PENDENTE


# ---------------------------------------------------------------------------
# Formatacao da descricao + helpers de prioridade
# ---------------------------------------------------------------------------


def test_description_min_10_chars_pt_br():
    """Descricao tem pelo menos 10 chars para passar gate de UI Fase 6."""
    for categoria_v1 in ("Injetaveis", "Medicamento manipulado",
                         "Acompanhamento profissional", "Categoria nova"):
        for freq in ("Semanal", "Mensal", "Diaria", "Dose unica"):
            _, _, _, description = classify(
                categoria_v1, freq, expected_date_iso=REFERENCE_DATE,
            )
            assert len(description) >= 10, (
                f"Descricao muito curta para ({categoria_v1}, {freq}): "
                f"{description!r}"
            )
            # Pelo menos uma palavra PT-BR esperada (token comum).
            tokens_pt_br = {
                "sessao", "consulta", "status", "verificar", "confirmar",
                "atualizar", "hoje", "equipe", "previsto",
            }
            assert any(tok in description.lower() for tok in tokens_pt_br), (
                f"Descricao sem tokens PT-BR conhecidos: {description!r}"
            )


# ---------------------------------------------------------------------------
# Bonus: test_type_errors_pt_br + severity_to_priority
# ---------------------------------------------------------------------------


def test_classify_inputs_nao_string_levantam_type_error_pt_br():
    """Inputs de tipo errado -> TypeError com mensagem PT-BR (N7)."""
    with pytest.raises(TypeError) as excinfo_cat:
        classify(123, "Semanal")  # type: ignore[arg-type]
    msg_cat = str(excinfo_cat.value).lower()
    assert "item_category" in msg_cat
    assert "str" in msg_cat

    with pytest.raises(TypeError) as excinfo_freq:
        classify("Injetaveis", None)  # type: ignore[arg-type]
    msg_freq = str(excinfo_freq.value).lower()
    assert "frequency_type" in msg_freq
    assert "str" in msg_freq


def test_severity_to_priority_mapeia_en_para_pt_br_para_ui():
    """EN severity -> PT-BR priority para coluna ``priority`` da UI."""
    assert severity_to_priority("high") == "Alta"
    assert severity_to_priority("medium") == "Media"
    assert severity_to_priority("low") == "Baixa"
