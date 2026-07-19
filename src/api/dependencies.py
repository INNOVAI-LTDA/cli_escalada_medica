"""Helpers para resolver o backend do data layer ativo.

A API REST e' stateless: cada request le o data layer via
:func:`src.data_layer.load_all` / :func:`src.data_layer.load_table`.
Os testes que usam ``csv_dir`` fixture ja' redirecionam
``_csv_dir_callable`` via monkeypatch, entao nao precisamos
fazer nada extra aqui.

A funcao :func:`get_active_backend` expoe o nome do backend
(``"csv"`` ou ``"postgres"``) para o response do ``/health`` e
``/``. A funcao :func:`get_data_layer_path` expoe o path do
diretorio CSV (``data/csv/``) ou o sentinel ``postgres-neon``.
"""
from __future__ import annotations

import os

from src.data_layer import csv_dir


def get_active_backend() -> str:
    """Nome do backend ativo (env ``DCLINIQUE_BACKEND``).

    Default em :mod:`src.data_layer` e' ``"postgres"``. Em
    dev offline e em testes, ``DCLINIQUE_BACKEND=csv`` e' setado
    via :func:`scripts.run_api` wrapper ou direto no env.
    """
    return os.environ.get("DCLINIQUE_BACKEND", "postgres")


def get_data_layer_path() -> str:
    """Path do CSV dir (``csv`` mode) ou sentinel (``postgres-neon``).

    Usa :func:`src.data_layer.csv_dir` que e' um shim que roteia
    para ``backend.csv_dir`` (csv) ou ``backend.data_dir``
    (postgres).
    """
    return str(csv_dir())