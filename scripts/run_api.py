"""scripts/run_api.py — sobe a API REST de observabilidade do MAP.

Uso:
    # Default: 127.0.0.1:8765, sem reload
    python scripts/run_api.py

    # Dev mode com auto-reload
    python scripts/run_api.py --reload

    # Porta custom (e.g. coexistir com Streamlit em 8501)
    python scripts/run_api.py --port 9000

    # Backend CSV (dev offline; default e' postgres)
    DCLINIQUE_BACKEND=csv python scripts/run_api.py

Endpoints expostos (ver ``src/api/app.py``):
    GET /
    GET /health
    GET /tables
    GET /tables/{name}
    GET /tables/{name}/{pkey}
    GET /stats
    GET /patients/{patient_id}/snapshot
    GET /events/recent?limit=20

N7: o servidor e' stateless (le data layer + JSONL a cada request).
Nenhuma escrita via API — apenas leitura (read-only).

Nao expor o servidor na internet (0.0.0.0) sem reverse proxy +
autenticacao. Em PRD, manter localhost-only ou tunelar via SSH.
"""
from __future__ import annotations

import argparse
import sys


def _parse_args() -> argparse.Namespace:
    """CLI args do servidor."""
    p = argparse.ArgumentParser(
        prog="run_api.py",
        description=(
            "Sobe a API REST de observabilidade do MAP "
            "(MVP Jornada Clinica, Fase 3). Stateless; leitura-only."
        ),
    )
    p.add_argument(
        "--host",
        default="127.0.0.1",
        help="Interface de rede. Default: 127.0.0.1 (loopback). "
             "Use 0.0.0.0 apenas em ambiente controlado.",
    )
    p.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Porta TCP. Default: 8765 (diferente de 8501 do Streamlit).",
    )
    p.add_argument(
        "--reload",
        action="store_true",
        help="Reload automatico em file changes (dev only; usa mais CPU).",
    )
    return p.parse_args()


def main() -> int:
    args = _parse_args()
    try:
        import uvicorn
    except ImportError:
        print(
            "[ERROR] uvicorn nao instalado. Instale com: "
            "pip install 'uvicorn>=0.32,<1'",
            file=sys.stderr,
        )
        return 1

    # Lazy import para nao tocar o data layer ate' o uvicorn
    # comecar a fazer bind (acelera startup e evita mensagens
    # enganosas de IO error no startup).
    from src.api.app import app  # noqa: F401 (side-effect: app factory)

    print(
        f">>> Starting MAP Observability API on http://{args.host}:{args.port}",
        flush=True,
    )
    print(
        ">>> Endpoints: /  /health  /tables  /tables/{name}  "
        "/tables/{name}/{pkey}  /stats  "
        "/patients/{patient_id}/snapshot  /events/recent",
        flush=True,
    )
    print(">>> Press Ctrl+C to stop.", flush=True)

    try:
        uvicorn.run(
            "src.api.app:app",
            host=args.host,
            port=args.port,
            reload=args.reload,
            log_level="info",
        )
    except OSError as exc:
        # Porta ocupada ou permissao negada.
        print(f"[ERROR] Falha ao subir o servidor: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n>>> Server stopped.", flush=True)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())