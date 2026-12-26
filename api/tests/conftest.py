import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main  # noqa: E402


class BigQuerySimulado:
    """Reemplaza a bigquery.Client: guarda cada consulta y devuelve filas fijas."""

    def __init__(self):
        self.filas, self.error, self.consultas = [], None, []

    def query(self, sql, job_config=None):
        self.consultas.append((sql, {p.name: p.value for p in job_config.query_parameters}, job_config))
        if self.error:
            raise self.error
        return self

    def result(self, timeout=None):
        return iter(self.filas)


@pytest.fixture
def bq(monkeypatch):
    simulado = BigQuerySimulado()
    monkeypatch.setattr(main, "MODO_DEMO", False)
    monkeypatch.setattr(main, "_cliente", simulado)
    main._cache.clear()
    yield simulado
    main._cache.clear()


@pytest.fixture
def api(bq):
    return TestClient(main.app)


@pytest.fixture
def api_demo(monkeypatch):
    def prohibido(*_, **__):
        raise AssertionError("el modo demo no debe conectarse a BigQuery")
    monkeypatch.setattr(main, "MODO_DEMO", True)
    monkeypatch.setattr(main, "cliente", prohibido)
    return TestClient(main.app)
