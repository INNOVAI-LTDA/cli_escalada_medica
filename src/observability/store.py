"""Store de eventos de observabilidade em JSONL.

Append-only por design (mesma politica do ``alert_audit_log``).
Cada linha do arquivo e' um JSON com um :class:`ObservabilityEvent`
serializado. O caminho default e' ``data/observability/events.jsonl``
(relativo ao cwd da aplicacao). Para testes, passe ``path=tmp_path``
explicitamente.

N7: engole erros de IO (disco cheio, dir read-only, permissao
negada) retornando ``None``/``[]`` para nao quebrar o wizard.
Logs de erro vao via ``logging.warning`` (o wizard ja' configura
o logger raiz com o nome ``src.observability``).
"""
from __future__ import annotations

import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any

from src.observability.types import ObservabilityEvent

_LOG = logging.getLogger("src.observability")

DEFAULT_PATH = Path("data") / "observability" / "events.jsonl"


def append_event(
    event: ObservabilityEvent,
    *,
    path: Path | None = None,
) -> None:
    """Append um evento ao JSONL. Cria diretorio se faltar.

    Falhas de IO sao engole silenciosamente (log ``warning``) para
    nao quebrar o wizard quando o disco esta' cheio ou ``data/`` e'
    read-only. O caller pode verificar sucesso lendo o arquivo
    depois, mas em geral confia que o evento foi persistido (a
    perda de um evento de observabilidade nao e' critica).
    """
    target = path or DEFAULT_PATH
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _LOG.warning("observability: nao foi possivel criar diretorio %s: %s", target.parent, exc)
        return
    try:
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(event), ensure_ascii=False, default=_json_default) + "\n")
    except OSError as exc:
        _LOG.warning("observability: nao foi possivel escrever em %s: %s", target, exc)


def read_events(
    *,
    path: Path | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Le eventos do JSONL. Sem ``limit`` retorna todos.

    Ordenacao: ordem de insercao (mais antigo primeiro). Para
    "mais recentes primeiro" use ``events[::-1][-limit:]`` no
    caller, ou passe ``limit`` e inverta no caller.

    Linhas malformadas (JSON invalido) sao puladas silenciosamente
    (defesa contra corrupcao parcial).
    """
    target = path or DEFAULT_PATH
    if not target.exists():
        return []
    try:
        with target.open("r", encoding="utf-8") as fh:
            lines = fh.readlines()
    except OSError as exc:
        _LOG.warning("observability: nao foi possivel ler %s: %s", target, exc)
        return []
    events: list[dict[str, Any]] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            # Linha corrompida: pula mas nao quebra a leitura.
            continue
    if limit is not None:
        # Tail: ultimos N (mais recentes).
        events = events[-limit:]
    return events


def clear_events(*, path: Path | None = None) -> None:
    """Apaga o arquivo de eventos. Para testes/dev cleanup.

    Nao levanta se o arquivo nao existir (``Path.unlink`` com
    ``missing_ok=True``).
    """
    target = path or DEFAULT_PATH
    try:
        target.unlink(missing_ok=True)
    except OSError as exc:
        _LOG.warning("observability: nao foi possivel limpar %s: %s", target, exc)


def _json_default(obj: Any) -> Any:
    """Fallback para tipos nao-serializaveis em :func:`json.dumps`.

    Suporta ``pd.Timestamp``, ``pd.Timedelta`` e ``datetime``
    (com tz ou naive). Outros tipos levantam ``TypeError``.
    """
    # ``pd.Timestamp`` e' subclasse de ``datetime`` no pandas.
    try:
        import pandas as pd
        if isinstance(obj, pd.Timestamp):
            return obj.isoformat()
    except ImportError:
        pass
    try:
        import pandas as pd
        if isinstance(obj, pd.Timedelta):
            return obj.total_seconds()
    except ImportError:
        pass
    import datetime as _dt
    if isinstance(obj, _dt.datetime):
        return obj.isoformat()
    if isinstance(obj, _dt.date):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")
