"""Servicios para las apps del cliente: tendencias, demanda y reportes."""
import pytest

import main


@pytest.fixture
def diciembre(monkeypatch):
    monkeypatch.setattr(main, "_mes_actual", lambda: "2026-12")


def mes(anio_mes, unidades, categoria="Jeans"):
    return {"categoria": categoria, "anio_mes": anio_mes, "unidades": unidades,
            "ventas_usd": unidades * 10.0}


@pytest.mark.parametrize("ruta,enviados,tabla", [
    ("/app/tendencias", {"minutos": 20, "top": 3}, "retail_gold.metricas_tiempo_real"),
    ("/inventario/demanda", {"categoria": "x' OR 1=1 --", "pais": "Brazil", "top": 4},
     "retail_analitica.v_ventas_mensual"),
    ("/reportes/kpis", {"anio": 2018}, "retail_analitica.v_ventas_mensual"),
])
def test_consultas_parametrizadas(api, bq, ruta, enviados, tabla):
    assert api.get(ruta, params=enviados).status_code == 200
    sql, params, _ = bq.consultas[0]
    assert params == enviados and tabla in sql
    assert "OR 1=1" not in sql
    assert all(f"@{p}" in sql for p in enviados)


def test_tendencias_numera_los_puestos(api, bq):
    bq.filas = [{"categoria": "jeans"}, {"categoria": "swim"}]
    r = api.get("/app/tendencias").json()
    assert r["minutos"] == 15
    assert [(d["puesto"], d["categoria"]) for d in r["datos"]] == [(1, "jeans"), (2, "swim")]


def test_proyeccion_es_el_promedio_de_3_meses_completos(api, bq, diciembre):
    bq.filas = [mes("2026-08", 100), mes("2026-09", 10), mes("2026-10", 20),
                mes("2026-11", 30), mes("2026-12", 1)]
    d = api.get("/inventario/demanda").json()["datos"][0]
    assert d["proyeccion"] == {"anio_mes": "2026-12", "unidades": 20.0,
                               "ventas_usd": 200.0, "meses_usados": 3}
    assert d["promedio_mensual"]["unidades"] == 40.0          # sin el mes en curso
    assert [m["completo"] for m in d["serie"]] == [True] * 4 + [False]


def test_mes_sin_ventas_cuenta_como_cero_y_cruza_el_anio(api, bq, diciembre):
    bq.filas = [mes("2017-10", 30), mes("2017-12", 60)]
    d = api.get("/inventario/demanda").json()["datos"][0]
    assert [m["unidades"] for m in d["serie"]] == [30, 0, 60]
    assert (d["proyeccion"]["anio_mes"], d["proyeccion"]["unidades"]) == ("2018-01", 30.0)


def test_demanda_con_poca_historia(api, bq, diciembre):
    bq.filas = [mes("2026-11", 7, "Swim"), mes("2026-12", 5, "Jeans")]
    swim, jeans = api.get("/inventario/demanda").json()["datos"]
    assert swim["proyeccion"]["meses_usados"] == 1
    assert jeans["proyeccion"] == {"anio_mes": None, "unidades": None,
                                   "ventas_usd": None, "meses_usados": 0}


def test_demanda_sin_resultados(api, bq):
    assert api.get("/inventario/demanda?categoria=nada").json()["datos"] == []


def test_documentados_en_swagger(api):
    rutas = api.get("/openapi.json").json()["paths"]
    for ruta in ("/app/tendencias", "/inventario/demanda", "/reportes/kpis"):
        assert rutas[ruta]["get"]["tags"] == ["Apps del cliente"]
        assert rutas[ruta]["get"]["description"]


def test_demo_tendencias_ordenadas(api_demo):
    datos = api_demo.get("/app/tendencias?top=4").json()["datos"]
    compras = [d["compras"] for d in datos]
    assert len(datos) == 4 and compras == sorted(compras, reverse=True) and compras[-1] > 0


def test_demo_demanda_acepta_el_formato_del_streaming(api_demo):
    a = api_demo.get("/inventario/demanda", params={"categoria": "tops_&_tees"}).json()["datos"]
    b = api_demo.get("/inventario/demanda", params={"categoria": "Tops & Tees"}).json()["datos"]
    assert a == b and len(a) == 1


def test_demo_reporte_marca_anios_parciales(api_demo):
    olist = api_demo.get("/reportes/kpis?anio=2018").json()["datos"]
    assert [(d["fuente"], d["meses"], d["meses_anio_anterior"], d["comparable"])
            for d in olist] == [("olist", 8, 12, False)]
    assert api_demo.get("/reportes/kpis?anio=2019").json()["datos"][0]["crecimiento_ventas_pct"] is None
