"""API contra un cliente de BigQuery simulado."""
from datetime import datetime, timezone

import pytest

VENTAS = ["/ventas/kpis", "/ventas/mensual", "/ventas/serie-mensual",
          "/ventas/resumen-fuentes", "/ventas/top-categorias", "/ventas/top-paises"]
TIEMPO_REAL = ["/tiempo-real/metricas", "/tiempo-real/resumen",
               "/tiempo-real/por-minuto", "/tiempo-real/por-categoria"]


@pytest.mark.parametrize("ruta", VENTAS)
def test_filtros_van_como_parametros(api, bq, ruta):
    bq.filas = [{"ventas_usd": 1.0}]
    malicioso = "x' OR 1=1 --"
    r = api.get(ruta, params={"anio": 2017, "fuente": "olist", "pais": malicioso})
    assert r.status_code == 200
    sql, params, _ = bq.consultas[0]
    assert malicioso not in sql
    assert (params["anio"], params["fuente"], params["pais"]) == (2017, "olist", malicioso)
    for nombre in params:
        assert f"@{nombre}" in sql


@pytest.mark.parametrize("ruta", VENTAS + ["/ventas/filtros"])
def test_ventas_solo_lee_la_vista_de_consumo(api, bq, ruta):
    bq.filas = [{"anio": 2017, "fuente": "olist", "pais": "Brazil"}]
    api.get(ruta)
    sql = bq.consultas[0][0]
    assert "retail_analitica.v_ventas_mensual" in sql
    assert "retail_gold" not in sql and "retail_silver" not in sql


@pytest.mark.parametrize("ruta", TIEMPO_REAL)
def test_tiempo_real_usa_los_minutos_pedidos(api, bq, ruta):
    bq.filas = [{"eventos": 3}]
    assert api.get(ruta, params={"minutos": 15}).json()["minutos"] == 15
    sql, params, _ = bq.consultas[0]
    assert "retail_gold.metricas_tiempo_real" in sql
    assert params == {"minutos": 15}


@pytest.mark.parametrize("ruta", ["/ventas/mensual?limite=0", "/ventas/top-paises?top=51",
                                  "/ventas/kpis?anio=abc", "/tiempo-real/resumen?minutos=0"])
def test_parametros_invalidos_no_llegan_a_bigquery(api, bq, ruta):
    assert api.get(ruta).status_code == 422
    assert bq.consultas == []


def test_filtros_devuelve_las_listas(api, bq):
    bq.filas = [{"anios": [2020, 2017], "fuentes": ["olist"], "paises": ["Brazil"],
                 "categorias": ["Jeans"]}]
    assert api.get("/ventas/filtros").json() == bq.filas[0]


def test_fechas_en_iso(api, bq):
    bq.filas = [{"ventana_inicio": datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)}]
    datos = api.get("/tiempo-real/por-minuto").json()["datos"]
    assert datos == [{"ventana_inicio": "2026-12-25T10:00:00+00:00"}]


@pytest.mark.parametrize("segundos,activo", [(0, True), (180, True), (181, False), (None, False)])
def test_estado_del_streaming(api, bq, segundos, activo):
    bq.filas = [{"ultima_ventana": None, "segundos": segundos}]
    r = api.get("/tiempo-real/estado").json()
    assert r["activo"] is activo
    assert r["segundos_desde_ultima"] == segundos


def test_error_de_bigquery_da_502_sin_detalle_interno(api, bq):
    bq.error = PermissionError("cuenta secreta@proyecto sin permiso")
    r = api.get("/ventas/kpis")
    assert r.status_code == 502
    assert "PermissionError" in r.json()["detail"]
    assert "secreta" not in r.text


def test_cache_distingue_parametros_y_no_guarda_errores(api, bq):
    bq.error = RuntimeError("temporal")
    assert api.get("/ventas/kpis").status_code == 502
    bq.error, bq.filas = None, [{"ventas_usd": 1.0}]
    api.get("/ventas/kpis")
    api.get("/ventas/kpis")
    assert len(bq.consultas) == 2          # el error y una sola consulta buena
    api.get("/ventas/kpis?anio=2018")
    assert len(bq.consultas) == 3


def test_consultas_con_tope_de_bytes(api, bq):
    bq.filas = [{"ok": 1}]
    assert api.get("/salud").json() == {"estado": "ok", "bigquery": True}
    assert bq.consultas[0][2].maximum_bytes_billed == 1024 ** 3


def test_panel_y_estaticos(api, bq):
    html = api.get("/panel")
    assert html.status_code == 200 and "<h1>RetailSmart</h1>" in html.text and "Grupo" not in html.text
    for archivo in ("panel.js", "estilos.css"):
        assert f"/static/{archivo}" in html.text
        assert api.get(f"/static/{archivo}").status_code == 200
    assert bq.consultas == []
