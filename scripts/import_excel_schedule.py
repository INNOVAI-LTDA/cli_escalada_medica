"""scripts/import_excel_schedule.py -- importa agendamentos via Excel no data layer.

Le um workbook ``.xlsx`` (Agendamentos) com a coluna ``Codigo`` como
PK natural e classifica cada fragmento da coluna ``Agendamento``
contra o catalogo do plano (ver ``src.excel_importer.plan_catalog``).
Insere em ``appointments`` + ``appointment_items`` via
:func:`src.excel_importer.persist.persist_drafts`.

Uso
---

    # Importa planilha ``Agendamentos Laercio.xlsx`` (default cwd)
    python scripts/import_excel_schedule.py --xlsx path/to/agendamentos.xlsx

    # So parse + stats, sem gravar nada
    python scripts/import_excel_schedule.py --xlsx path/to/agendamentos.xlsx --dry-run

    # Forca o patient_id (em vez de resolver via coluna "Paciente")
    python scripts/import_excel_schedule.py --xlsx planilha.xlsx --patient-id pat_new_007

Colunas obrigatorias no workbook
--------------------------------

``Codigo`` (PK de idempotencia), ``Data`` (``"DD/MM/YYYY HH:MM - HH:MM"``),
``Agendamento`` (lista de fragmentos separados por virgula). Colunas
opcionais: ``Paciente``, ``Telefone``, ``Orcamento``, ``Origem``.

Linhas com ``Codigo`` ou ``Data`` vazios sao puladas (warning PT-BR).
Linhas com fragmentos que classificam como ``out-of-scope``
(NOVA/AVULSA, Pre/Pos, PROTOCOLO/PLANO sem preambulo, sessao
desconhecida, prefixo desconhecido) ainda assim sao inseridas em
``appointments`` -- a visita aconteceu -- mas com zero items em
``appointment_items``.

Nao-destrutivo no sentido de "apaga dados": a persistencia e'
idempotente em ``appointment_code`` (PK natural). Re-rodar com a
mesma planilha nao duplica.

Exit codes:
  0 -- OK (linhas processadas, com ou sem erros por linha)
  1 -- argumentos invalidos
  2 -- erro de I/O (arquivo nao encontrado, sem permissao, invalido)
  3 -- workbook sem colunas obrigatorias
  4 -- erro no data layer
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from src.excel_importer.classify import classify_fragments
from src.excel_importer.parse import parse_xlsx
from src.excel_importer.persist import persist_drafts

logger = logging.getLogger(__name__)


def _parse_args() -> argparse.Namespace:
    """CLI args. --xlsx e' obrigatorio."""
    p = argparse.ArgumentParser(
        prog="import_excel_schedule.py",
        description=(
            "Importa workbook .xlsx de agendamentos no data layer ativo. "
            "Idempotente: re-rodar com a mesma planilha nao duplica."
        ),
    )
    p.add_argument(
        "--xlsx",
        required=True,
        type=Path,
        help="Caminho do workbook .xlsx de entrada.",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Apenas parseia e mostra estatisticas; nao grava nada.",
    )
    p.add_argument(
        "--patient-id",
        type=str,
        default=None,
        help=(
            "Forca o patient_id em vez de resolver via coluna 'Paciente'. "
            "Util quando a planilha nao tem coluna Paciente, ou quando o "
            "operador ja' sabe o ID do paciente."
        ),
    )
    return p.parse_args()


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    args = _parse_args()

    # 1. Parse do workbook (ExcelImportError vem de text_utils; o parse
    # converte erros do openpyxl nele).
    try:
        drafts = parse_xlsx(args.xlsx)
    except FileNotFoundError as exc:
        print(f"[ERROR] Arquivo nao encontrado: {exc}", file=sys.stderr)
        return 2
    except PermissionError as exc:
        print(f"[ERROR] Sem permissao de leitura: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        # Workbook sem colunas obrigatorias (PT-BR)
        print(f"[ERROR] Workbook invalido: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:
        # Demais erros (incluindo ExcelImportError). Para N7, manter o
        # type/exc para o operador investigar; o caller ja' logou PT-BR.
        print(
            f"[ERROR] Falha ao parsear workbook: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2

    # 2. Stats do parse
    print(
        f">>> Parse: {len(drafts)} agendamentos lidos do workbook.",
        flush=True,
    )

    # 3. Classificacao por linha (puro, nao toca data layer). O
    # resultado e' uma lista de pares ``(draft, classifications)`` na
    # MESMA ORDEM dos drafts -- evita o bug de usar
    # ``appointment_code`` como chave (o workbook pode ter o mesmo
    # codigo em duas linhas: 1 in-scope + 1 pre/pos para a mesma
    # visita, por exemplo).
    pairs: list[tuple] = [
        (draft, classify_fragments(draft.fragments)) for draft in drafts
    ]

    in_scope = sum(
        1 for _, classifications in pairs
        if any(c.plan_item_ids for c in classifications)
    )
    out_scope = len(pairs) - in_scope
    print(
        f">>> Classificacao: {in_scope} visitas in-scope, "
        f"{out_scope} visitas out-of-scope.",
        flush=True,
    )

    if args.dry_run:
        print(
            ">>> --dry-run: nenhuma gravacao no data layer foi feita.",
            flush=True,
        )
        return 0

    # 4. Persistencia
    try:
        summary = persist_drafts(
            pairs,
            dry_run=False,
            patient_id_override=args.patient_id,
        )
    except Exception as exc:
        # persist_drafts engole erros por linha; isto e' um erro top-level
        # (ex.: data layer indisponivel, schema invalido).
        logging.error("persist_drafts falhou no top-level: %s", exc)
        print(
            f"[ERROR] Falha no data layer: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 4

    # 5. Resumo
    print(
        f">>> Persistencia: {summary.appointments_inserted} appointments inseridos, "
        f"{summary.appointments_idempotent_skipped} ja' existentes (no-op), "
        f"{summary.items_inserted} items inseridos, "
        f"{summary.appointments_skipped_no_code} linhas puladas.",
        flush=True,
    )
    if summary.out_of_scope_reasons:
        reasons_str = ", ".join(
            f"{reason}={count}"
            for reason, count in sorted(summary.out_of_scope_reasons.items())
        )
        print(f">>> Out-of-scope reasons: {reasons_str}.", flush=True)
    if summary.patient_id_resolved:
        print(
            f">>> Patient resolved: {summary.patient_id_resolved}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())