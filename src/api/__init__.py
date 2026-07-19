"""Modulo API REST para observabilidade do MAP (Fase 3 MVP Jornada Clinica).

Endpoints principais:
- GET /tables — lista todas as tabelas com contagem
- GET /tables/{name} — rows de uma tabela
- GET /tables/{name}/{pkey} — row por PK
- GET /stats — contagens + ultimos eventos
- GET /patients/{patient_id}/snapshot — todas as tabelas relacionadas a um paciente
- GET /events/recent — tail do JSONL de observabilidade
- GET /health — health check
- GET / — info do servico

Como rodar localmente:
    uvicorn src.api.app:app --host 127.0.0.1 --port 8765 --reload

O servidor e' stateless (le o data layer + o JSONL a cada request).
"""
from __future__ import annotations

from src.api.app import create_app

__all__ = ["create_app"]