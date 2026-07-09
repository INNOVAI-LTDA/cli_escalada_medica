"""N7 AST scan tests for the jornada module (MVP Fase 4 Commit 2).

Estende os padroes de :mod:`tests.test_exception_handling` para cobrir:

  * ``src/jornada/*.py`` -- sem ``except:`` nu, sem ``print(`` / ``traceback``.
  * ``src/jornada/expected_dates.py`` + ``src/jornada/types.py`` -- funcoes
    puras NAO tem ``try/except`` interno (sao a fronteira N7 E5).
  * Mensagens de TypeError nativo em jornada estao em PT-BR.

Esses testes sao parte da politica N7 do Caminho B (ver
``docs/caminho_b_plano.md`` §2) e sao mirroring dos testes existentes
para ``src/core/``.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from src.jornada import (
    apply_last_actual_date,
    compute_next_expected_date,
)


# ---------------------------------------------------------------------------
# Glob paths para o AST scan
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parent.parent
_JORNADA_DIR = _REPO_ROOT / "src" / "jornada"
_JORNADA_PURE_FILES = (
    _JORNADA_DIR / "expected_dates.py",
    _JORNADA_DIR / "types.py",
)
_JORNADA_ALL_FILES = tuple(_JORNADA_DIR.glob("*.py"))


# ---------------------------------------------------------------------------
# Helpers -- mirror dos existentes em tests/test_exception_handling.py
# ---------------------------------------------------------------------------


def _collect_bare_excepts(path: Path) -> list[tuple[int, str]]:
    """Coleta todos os ``except:`` ou ``except Exception:`` no arquivo."""
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                line = src.count("\n", 0, node.lineno - 1) + 1
                out.append((node.lineno, "bare except:"))
            elif isinstance(node.type, ast.Name) and node.type.id == "Exception":
                line = src.count("\n", 0, node.lineno - 1) + 1
                out.append((node.lineno, "except Exception:"))
    return out


def _collect_print_calls(path: Path) -> list[tuple[int, str]]:
    """Coleta todas as chamadas ``print(`` (incluindo ``print(...)`` aninhadas)."""
    src = path.read_text(encoding="utf-8")
    out: list[tuple[int, str]] = []
    for m in re.finditer(r"\bprint\s*\(", src):
        # Ignora strings (defensivo: nao deve ter, mas...
        line = src.count("\n", 0, m.start()) + 1
        out.append((line, m.group(0)))
    return out


def _collect_traceback_calls(path: Path) -> list[tuple[int, str]]:
    """Coleta ``traceback.print_exc(`` e variantes."""
    src = path.read_text(encoding="utf-8")
    out: list[tuple[int, str]] = []
    for m in re.finditer(r"\btraceback\.", src):
        line = src.count("\n", 0, m.start()) + 1
        out.append((line, "traceback.*"))
    return out


def _collect_try_blocks(path: Path) -> list[tuple[int, int]]:
    """Coleta ranges (start_line, end_line) de todos os blocos try em path."""
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    out: list[tuple[int, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Try):
            end = getattr(node, "end_lineno", node.lineno)
            out.append((node.lineno, end or node.lineno))
    return out


# ---------------------------------------------------------------------------
# Testes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", _JORNADA_ALL_FILES, ids=lambda p: p.name)
def test_jornada_no_bare_except(path: Path) -> None:
    """Nenhum ``except:`` ou ``except Exception:`` em src/jornada/*.py."""
    found = _collect_bare_excepts(path)
    assert not found, (
        f"{path.name} tem except nu: {found!r}. "
        f"N7 E6: usar classe de excecao especifica."
    )


@pytest.mark.parametrize("path", _JORNADA_ALL_FILES, ids=lambda p: p.name)
def test_jornada_logging_not_print(path: Path) -> None:
    """Nenhum ``print(`` em src/jornada/*.py. Logging via ``logging`` apenas."""
    found = _collect_print_calls(path)
    assert not found, (
        f"{path.name} tem print(): {found!r}. "
        f"N7: usar logger.info / logger.error."
    )


@pytest.mark.parametrize("path", _JORNADA_ALL_FILES, ids=lambda p: p.name)
def test_jornada_no_traceback_prints(path: Path) -> None:
    """Nenhum ``traceback.print_exc()`` em src/jornada/*.py."""
    found = _collect_traceback_calls(path)
    assert not found, (
        f"{path.name} chama traceback.*: {found!r}. "
        f"N7: nunca expor stacktrace bruto; deixar logging capturar."
    )


@pytest.mark.parametrize("path", _JORNADA_PURE_FILES, ids=lambda p: p.name)
def test_jornada_pure_files_have_no_try_except(path: Path) -> None:
    """``expected_dates.py`` e ``types.py`` NAO tem try/except (N7 E5 -- pure)."""
    found = _collect_try_blocks(path)
    assert not found, (
        f"{path.name} tem try/except (linhas {found!r}). "
        f"Funcoes puras devem levantar excecoes nativas; "
        f"tratamento fica em persistence.py (N7 E6)."
    )


def test_jornada_apply_type_error_is_portuguese() -> None:
    """TypeError de ``apply_last_actual_date`` tem mensagem em PT-BR."""
    with pytest.raises(TypeError) as exc_info:
        apply_last_actual_date([], [], None)  # type: ignore[arg-type]
    msg = str(exc_info.value).lower()
    assert "today" in msg
    assert "date" in msg
    # PT-BR: tolera encoding sem acento.
    assert "verifique" in msg or "caller" in msg


def test_jornada_compute_next_type_error_is_portuguese() -> None:
    """TypeError de ``compute_next_expected_date`` tem mensagem em PT-BR."""
    with pytest.raises(TypeError) as exc_info:
        compute_next_expected_date([], None)  # type: ignore[arg-type]
    msg = str(exc_info.value).lower()
    assert "today" in msg
    assert "date" in msg
    assert "verifique" in msg or "caller" in msg


def test_jornada_persistence_uses_logger_not_print() -> None:
    """``persistence.py`` importa ``logging`` (boundary N7 E6)."""
    import src.jornada.persistence as p

    src = Path(p.__file__).read_text(encoding="utf-8")
    assert "import logging" in src
    assert "logging.getLogger" in src
    # Confirma que NAO tem print
    assert not _collect_print_calls(Path(p.__file__))