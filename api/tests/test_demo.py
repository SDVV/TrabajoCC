"""MODO_DEMO: mismas respuestas que BigQuery en forma, sin conectarse a GCP."""
import pytest

import demo


def get(api, ruta, **params):
    r = api.get(ruta, params=params)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("ruta", [
    "/", "/salud", "/ventas/filtros", "/ventas/kpis", "/ventas/mensual", "/ventas/serie-mensual",
    "/ventas/resumen-fuentes", "/ventas/top-categorias", "/ventas/top-paises",
    "/tiempo-real/estado", "/tiempo-real/metricas", "/tiempo-real/resumen",
    "/tiempo-real/por-minuto", "/tiempo-real/por-categoria"])
def test_todo_responde_sin_bigquery(api_demo, ruta):
    assert get(api_demo, ruta)


def test_los_totales_cuadran_entre_endpoints(api_demo):
    total = get(api_demo, "/ventas/kpis")["ventas_usd"]
    for ruta in ("/ventas/serie-mensual", "/ventas/resumen-fuentes"):
        suma = sum(d["ventas_usd"] for d in get(api_demo, ruta)["datos"])
        assert suma == pytest.approx(total, abs=1)


def test_filtros(api_demo):
    k = get(api_demo, "/ventas/kpis", anio=2017, fuente="olist", pais="Brazil")
    assert (k["desde"], k["hasta"], k["paises"]) == ("2017-01", "2017-12", 1)
    assert [d["fuente"] for d in get(api_demo, "/ventas/resumen-fuentes", anio=2017)["datos"]] == ["olist"]


def test_combinacion_sin_ventas(api_demo):
    k = get(api_demo, "/ventas/kpis", anio=2017, fuente="thelook")
    assert k["ventas_usd"] is None
    assert set(k) == set(get(api_demo, "/ventas/kpis"))
    assert get(api_demo, "/ventas/serie-mensual", anio=2017, fuente="thelook")["datos"] == []


def test_ranking_ordenado_y_limitado(api_demo):
    datos = get(api_demo, "/ventas/top-paises", top=5)["datos"]
    montos = [d["ventas_usd"] for d in datos]
    assert len(datos) == 5 and montos == sorted(montos, reverse=True)


def test_tiempo_real_coherente(api_demo):
    assert get(api_demo, "/tiempo-real/estado")["activo"] is True
    r = demo.resumen_tiempo_real(15)
    assert 13 <= r["ventanas"] <= 15   # las ultimas pueden no haberse escrito aun
    assert r["vistas"] + r["carritos"] + r["compras"] == r["eventos"]
    assert r["vistas"] > r["carritos"] > r["compras"]


def test_resumen_sin_ventanas_cerradas(monkeypatch):
    monkeypatch.setattr(demo, "metricas", lambda _: [])
    assert demo.resumen_tiempo_real(1)["eventos"] is None
