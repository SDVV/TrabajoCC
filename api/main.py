"""
API de exposicion de datos - RetailSmart (Grupo 01, Parte 3)

Servicio FastAPI que corre en Cloud Run y consulta BigQuery.
Solo lee la capa de CONSUMO (vistas sin datos personales) y las metricas
de tiempo real que escribe el pipeline de Dataflow:

  retail_analitica.v_ventas_mensual    -> informes OLAP (lotes)
  retail_gold.metricas_tiempo_real      -> decisiones en tiempo real (streaming)

Endpoints:
  GET /                         informacion del servicio
  GET /salud                    prueba de vida (y de conexion a BigQuery)
  GET /ventas/filtros           valores disponibles para los filtros
  GET /ventas/kpis              ventas, pedidos y ticket promedio
  GET /ventas/mensual           detalle por mes, con filtros
  GET /ventas/serie-mensual     ventas por mes y fuente (grafico de linea)
  GET /ventas/resumen-fuentes   totales por fuente (Olist, TheLook, UCI)
  GET /ventas/top-categorias    ranking de categorias por ventas
  GET /ventas/top-paises        ranking de paises por ventas
  GET /tiempo-real/estado       indica si el streaming esta activo
  GET /tiempo-real/metricas     metricas por minuto y categoria
  GET /tiempo-real/resumen      totales de los ultimos N minutos
  GET /tiempo-real/por-minuto   totales por ventana de 1 minuto
  GET /tiempo-real/por-categoria  totales por categoria
  GET /app/tendencias           que destacar ahora en la app del cliente
  GET /inventario/demanda       demanda mensual por categoria y proyeccion
  GET /reportes/kpis            KPIs anuales por fuente y crecimiento
  GET /panel                    tablero web (static/index.html)
  GET /docs                     documentacion interactiva (Swagger)

Con MODO_DEMO=1 responde datos de ejemplo (demo.py) y no se conecta a BigQuery.
"""
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from google.cloud import bigquery

import demo

PROYECTO = os.environ.get("PROYECTO", "grupo01-retailsmart-global")
MODO_DEMO = os.environ.get("MODO_DEMO", "").strip().lower() in ("1", "true", "si")
VISTA_MENSUAL = f"`{PROYECTO}.retail_analitica.v_ventas_mensual`"
TABLA_TIEMPO_REAL = f"`{PROYECTO}.retail_gold.metricas_tiempo_real`"
ESTATICOS = Path(__file__).resolve().parent / "static"

# Las ventanas son de 1 minuto y se escriben al cerrarse: si la ultima termino
# hace mas de 3 minutos, el streaming esta detenido o no recibe eventos.
SEGUNDOS_ACTIVO = 180

# Cache corta en memoria: la API es publica y el panel consulta cada 10 s, asi
# varios navegadores abiertos no multiplican las consultas a BigQuery.
CACHE_OLAP_S = 300
CACHE_TIEMPO_REAL_S = 5
CACHE_MAX_ENTRADAS = 256
LIMITE_BYTES = 1024 ** 3        # tope de 1 GB facturable por consulta
ESPERA_CONSULTA_S = 30

log = logging.getLogger("retailsmart.api")

app = FastAPI(
    title="RetailSmart API",
    description="Capa de exposicion de datos de la plataforma RetailSmart "
                "(Medallion en BigQuery).",
    version="3.0.0",
)
app.mount("/static", StaticFiles(directory=ESTATICOS), name="static")

_cliente = None
_cache: dict = {}
_candado = threading.Lock()


def cliente() -> bigquery.Client:
    """Crea el cliente de BigQuery una sola vez (usa la cuenta de servicio de Cloud Run)."""
    global _cliente
    with _candado:
        if _cliente is None:
            _cliente = bigquery.Client(project=PROYECTO, location="US")
        return _cliente


def consultar(sql: str, parametros: list, cache_s: int = 0) -> list:
    """Ejecuta una consulta con parametros (evita inyeccion SQL) y devuelve filas como dict."""
    clave = (sql, tuple((p.name, p.value) for p in parametros))
    ahora = time.monotonic()
    if cache_s:
        with _candado:
            guardado = _cache.get(clave)
        if guardado and guardado[0] > ahora:
            return guardado[1]

    config = bigquery.QueryJobConfig(query_parameters=parametros,
                                     maximum_bytes_billed=LIMITE_BYTES)
    try:
        filas = cliente().query(sql, job_config=config).result(timeout=ESPERA_CONSULTA_S)
        resultado = [
            {k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in fila.items()}
            for fila in filas
        ]
    except Exception as e:
        # El detalle va a los registros de Cloud Run, no al navegador: la API es publica
        log.exception("Error consultando BigQuery")
        raise HTTPException(
            status_code=502,
            detail=f"Error consultando BigQuery ({type(e).__name__}). "
                   "El detalle esta en los registros del servicio.") from e

    if cache_s:
        with _candado:
            if len(_cache) >= CACHE_MAX_ENTRADAS:
                _cache.clear()
            _cache[clave] = (ahora + cache_s, resultado)
    return resultado


def entero(nombre: str, valor: Optional[int]) -> bigquery.ScalarQueryParameter:
    return bigquery.ScalarQueryParameter(nombre, "INT64", valor)


def texto(nombre: str, valor: Optional[str]) -> bigquery.ScalarQueryParameter:
    return bigquery.ScalarQueryParameter(nombre, "STRING", valor)


# Filtros comunes de los endpoints /ventas/*: un parametro en NULL no filtra
FILTRO_VENTAS = """(@anio IS NULL OR anio = @anio)
        AND (@fuente IS NULL OR fuente = @fuente)
        AND (@pais IS NULL OR pais = @pais)"""
FILTRO_MINUTOS = ("ventana_inicio >= "
                  "TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL @minutos MINUTE)")


def params_ventas(anio: Optional[int], fuente: Optional[str], pais: Optional[str]) -> list:
    return [entero("anio", anio), texto("fuente", fuente), texto("pais", pais)]


Anio = Query(None, description="Ej. 2017")
Fuente = Query(None, description="olist, thelook u online_retail_uci")
Pais = Query(None, description="Ej. Brazil")
Minutos = Query(30, ge=1, le=1440, description="Ultimos N minutos")


# --------------------------------------------------------------- servicio

@app.get("/")
def inicio():
    return {
        "servicio": "RetailSmart API",
        "proyecto": PROYECTO,
        "modo_demo": MODO_DEMO,
        "endpoints": ["/salud", "/ventas/filtros", "/ventas/kpis", "/ventas/mensual",
                      "/ventas/serie-mensual", "/ventas/resumen-fuentes",
                      "/ventas/top-categorias", "/ventas/top-paises",
                      "/tiempo-real/estado", "/tiempo-real/metricas",
                      "/tiempo-real/resumen", "/tiempo-real/por-minuto",
                      "/tiempo-real/por-categoria", "/app/tendencias",
                      "/inventario/demanda", "/reportes/kpis", "/panel", "/docs"],
    }


@app.get("/salud")
def salud():
    if MODO_DEMO:
        return {"estado": "ok", "bigquery": False, "modo_demo": True}
    filas = consultar("SELECT 1 AS ok", [])
    return {"estado": "ok", "bigquery": filas[0]["ok"] == 1}


@app.get("/panel", include_in_schema=False)
def panel():
    return FileResponse(ESTATICOS / "index.html", headers={"Cache-Control": "no-cache"})


# ------------------------------------------------------- historico (OLAP)

@app.get("/ventas/filtros")
def filtros():
    if MODO_DEMO:
        return demo.filtros()
    sql = f"""
      SELECT ARRAY_AGG(DISTINCT anio IGNORE NULLS ORDER BY anio DESC) AS anios,
             ARRAY_AGG(DISTINCT fuente IGNORE NULLS ORDER BY fuente) AS fuentes,
             ARRAY_AGG(DISTINCT pais IGNORE NULLS ORDER BY pais) AS paises,
             ARRAY_AGG(DISTINCT categoria IGNORE NULLS ORDER BY categoria) AS categorias
      FROM {VISTA_MENSUAL}"""
    return consultar(sql, [], CACHE_OLAP_S)[0]


@app.get("/ventas/kpis")
def kpis(anio: Optional[int] = Anio, fuente: Optional[str] = Fuente,
         pais: Optional[str] = Pais):
    """La vista cuenta pedidos por categoria: un pedido con articulos de varias
    categorias suma una vez en cada una, asi que `pedidos` es una cota superior."""
    if MODO_DEMO:
        return demo.kpis(anio, fuente, pais)
    sql = f"""
      SELECT ROUND(SUM(ventas_usd), 2) AS ventas_usd,
             SUM(pedidos) AS pedidos, SUM(unidades) AS unidades,
             ROUND(SAFE_DIVIDE(SUM(ventas_usd), SUM(pedidos)), 2) AS ticket_promedio_usd,
             COUNT(DISTINCT pais) AS paises,
             MIN(anio_mes) AS desde, MAX(anio_mes) AS hasta
      FROM {VISTA_MENSUAL}
      WHERE {FILTRO_VENTAS}"""
    return consultar(sql, params_ventas(anio, fuente, pais), CACHE_OLAP_S)[0]


@app.get("/ventas/mensual")
def ventas_mensual(
    anio: Optional[int] = Anio,
    pais: Optional[str] = Pais,
    categoria: Optional[str] = Query(None, description="Texto que contenga la categoria"),
    fuente: Optional[str] = Fuente,
    limite: int = Query(100, ge=1, le=1000),
):
    if MODO_DEMO:
        filas = demo.ventas_mensual(anio, fuente, pais, categoria, limite)
    else:
        sql = f"""
      SELECT anio_mes, fuente, pais, region_mundial, categoria,
             SUM(pedidos) AS pedidos, SUM(unidades) AS unidades,
             ROUND(SUM(ventas_usd), 2) AS ventas_usd
      FROM {VISTA_MENSUAL}
      WHERE {FILTRO_VENTAS}
        AND (@categoria IS NULL OR LOWER(categoria) LIKE CONCAT('%', LOWER(@categoria), '%'))
      GROUP BY anio_mes, fuente, pais, region_mundial, categoria
      ORDER BY anio_mes DESC, ventas_usd DESC
      LIMIT @limite"""
        filas = consultar(sql, params_ventas(anio, fuente, pais)
                          + [texto("categoria", categoria), entero("limite", limite)],
                          CACHE_OLAP_S)
    return {"filas": len(filas), "datos": filas}


@app.get("/ventas/serie-mensual")
def serie_mensual(anio: Optional[int] = Anio, fuente: Optional[str] = Fuente,
                  pais: Optional[str] = Pais):
    if MODO_DEMO:
        return {"datos": demo.serie_mensual(anio, fuente, pais)}
    sql = f"""
      SELECT anio_mes, fuente, SUM(pedidos) AS pedidos,
             ROUND(SUM(ventas_usd), 2) AS ventas_usd
      FROM {VISTA_MENSUAL}
      WHERE {FILTRO_VENTAS}
      GROUP BY anio_mes, fuente ORDER BY anio_mes, fuente"""
    return {"datos": consultar(sql, params_ventas(anio, fuente, pais), CACHE_OLAP_S)}


@app.get("/ventas/resumen-fuentes")
def resumen_fuentes(anio: Optional[int] = Anio, fuente: Optional[str] = Fuente,
                    pais: Optional[str] = Pais):
    if MODO_DEMO:
        return {"datos": demo.resumen_fuentes(anio, fuente, pais)}
    sql = f"""
      SELECT fuente, SUM(pedidos) AS pedidos, SUM(unidades) AS unidades,
             ROUND(SUM(ventas_usd), 2) AS ventas_usd,
             MIN(anio_mes) AS desde, MAX(anio_mes) AS hasta
      FROM {VISTA_MENSUAL}
      WHERE {FILTRO_VENTAS}
      GROUP BY fuente ORDER BY ventas_usd DESC"""
    return {"datos": consultar(sql, params_ventas(anio, fuente, pais), CACHE_OLAP_S)}


def _ranking(dimension: str, anio, fuente, pais, top: int) -> dict:
    # `dimension` es un nombre de columna fijo del codigo, nunca viene del usuario
    if MODO_DEMO:
        return {"datos": demo.ranking(dimension, anio, fuente, pais, top)}
    sql = f"""
      SELECT {dimension}, ROUND(SUM(ventas_usd), 2) AS ventas_usd, SUM(unidades) AS unidades
      FROM {VISTA_MENSUAL}
      WHERE {FILTRO_VENTAS}
      GROUP BY {dimension} ORDER BY ventas_usd DESC LIMIT @top"""
    return {"datos": consultar(sql, params_ventas(anio, fuente, pais) + [entero("top", top)],
                               CACHE_OLAP_S)}


@app.get("/ventas/top-categorias")
def top_categorias(anio: Optional[int] = Anio, fuente: Optional[str] = Fuente,
                   pais: Optional[str] = Pais, top: int = Query(10, ge=1, le=50)):
    return _ranking("categoria", anio, fuente, pais, top)


@app.get("/ventas/top-paises")
def top_paises(anio: Optional[int] = Anio, fuente: Optional[str] = Fuente,
               pais: Optional[str] = Pais, top: int = Query(10, ge=1, le=50)):
    return _ranking("pais", anio, fuente, pais, top)


# ------------------------------------------------------------ tiempo real

@app.get("/tiempo-real/estado")
def estado_streaming():
    """Mira la ultima ventana escrita por Dataflow, sin importar su antiguedad."""
    if MODO_DEMO:
        fila = demo.ultima_ventana()
    else:
        fila = consultar(f"""
      SELECT MAX(ventana_fin) AS ultima_ventana,
             TIMESTAMP_DIFF(CURRENT_TIMESTAMP(), MAX(ventana_fin), SECOND) AS segundos
      FROM {TABLA_TIEMPO_REAL}""", [], CACHE_TIEMPO_REAL_S)[0]
    segundos = fila["segundos"]
    return {
        "activo": segundos is not None and segundos <= SEGUNDOS_ACTIVO,
        "ultima_ventana": fila["ultima_ventana"],
        "segundos_desde_ultima": segundos,
    }


@app.get("/tiempo-real/metricas")
def metricas_tiempo_real(minutos: int = Minutos):
    if MODO_DEMO:
        filas = demo.metricas(minutos)[:500]
    else:
        sql = f"""
      SELECT ventana_inicio, ventana_fin, categoria, eventos, vistas, carritos,
             compras, ROUND(ingresos_usd, 2) AS ingresos_usd,
             ROUND(tasa_conversion, 4) AS tasa_conversion
      FROM {TABLA_TIEMPO_REAL}
      WHERE {FILTRO_MINUTOS}
      ORDER BY ventana_inicio DESC, ingresos_usd DESC
      LIMIT 500"""
        filas = consultar(sql, [entero("minutos", minutos)], CACHE_TIEMPO_REAL_S)
    return {"minutos": minutos, "filas": len(filas), "datos": filas}


@app.get("/tiempo-real/resumen")
def resumen_tiempo_real(minutos: int = Minutos):
    if MODO_DEMO:
        return {"minutos": minutos, **demo.resumen_tiempo_real(minutos)}
    sql = f"""
      SELECT COUNT(DISTINCT ventana_inicio) AS ventanas,
             SUM(eventos) AS eventos, SUM(vistas) AS vistas,
             SUM(carritos) AS carritos, SUM(compras) AS compras,
             ROUND(SUM(ingresos_usd), 2) AS ingresos_usd,
             ROUND(SAFE_DIVIDE(SUM(compras), SUM(vistas)), 4) AS tasa_conversion,
             MAX(ventana_fin) AS ultima_ventana
      FROM {TABLA_TIEMPO_REAL}
      WHERE {FILTRO_MINUTOS}"""
    return {"minutos": minutos,
            **consultar(sql, [entero("minutos", minutos)], CACHE_TIEMPO_REAL_S)[0]}


@app.get("/tiempo-real/por-minuto")
def tiempo_real_por_minuto(minutos: int = Minutos):
    if MODO_DEMO:
        return {"minutos": minutos, "datos": demo.por_minuto(minutos)}
    sql = f"""
      SELECT ventana_inicio, SUM(eventos) AS eventos, SUM(compras) AS compras,
             ROUND(SUM(ingresos_usd), 2) AS ingresos_usd
      FROM {TABLA_TIEMPO_REAL}
      WHERE {FILTRO_MINUTOS}
      GROUP BY ventana_inicio ORDER BY ventana_inicio"""
    return {"minutos": minutos,
            "datos": consultar(sql, [entero("minutos", minutos)], CACHE_TIEMPO_REAL_S)}


@app.get("/tiempo-real/por-categoria")
def tiempo_real_por_categoria(minutos: int = Minutos):
    if MODO_DEMO:
        return {"minutos": minutos, "datos": demo.por_categoria(minutos)}
    sql = f"""
      SELECT categoria, SUM(eventos) AS eventos, SUM(vistas) AS vistas,
             SUM(carritos) AS carritos, SUM(compras) AS compras,
             ROUND(SUM(ingresos_usd), 2) AS ingresos_usd,
             ROUND(SAFE_DIVIDE(SUM(compras), SUM(vistas)), 4) AS tasa_conversion
      FROM {TABLA_TIEMPO_REAL}
      WHERE {FILTRO_MINUTOS}
      GROUP BY categoria ORDER BY ingresos_usd DESC, eventos DESC"""
    return {"minutos": minutos,
            "datos": consultar(sql, [entero("minutos", minutos)], CACHE_TIEMPO_REAL_S)}


# ------------------------------------ servicios para las apps del cliente
# El caso separa el front (otro proveedor) del "Back-End Inteligente" (este).
# Cada endpoint responde a una vertical del caso.

@app.get("/app/tendencias", tags=["Apps del cliente"],
         summary="Qué destacar ahora en la app (Decisiones en tiempo real)")
def tendencias(minutos: int = Query(15, ge=1, le=1440, description="Últimos N minutos"),
               top: int = Query(5, ge=1, le=50, description="Cantidad de categorías")):
    """Categorías con más compras en los últimos N minutos; los empates se ordenan
    por ingresos. Solo aparecen categorías con al menos una compra: si `datos` llega
    vacío, la app debe mostrar su contenido por defecto."""
    if MODO_DEMO:
        filas = demo.tendencias(minutos, top)
    else:
        sql = f"""
      SELECT categoria, SUM(compras) AS compras,
             ROUND(SUM(ingresos_usd), 2) AS ingresos_usd, SUM(vistas) AS vistas,
             ROUND(SAFE_DIVIDE(SUM(compras), SUM(vistas)), 4) AS tasa_conversion
      FROM {TABLA_TIEMPO_REAL} t
      WHERE {FILTRO_MINUTOS}
      GROUP BY categoria
      HAVING SUM(t.compras) > 0
      ORDER BY compras DESC, ingresos_usd DESC, categoria
      LIMIT @top"""
        filas = consultar(sql, [entero("minutos", minutos), entero("top", top)],
                          CACHE_TIEMPO_REAL_S)
    return {"minutos": minutos,
            "datos": [{"puesto": i, **f} for i, f in enumerate(filas, 1)]}


MESES_PROYECCION = 3


def _mes_siguiente(anio_mes: str) -> str:
    anio, mes = map(int, anio_mes.split("-"))
    return f"{anio + mes // 12}-{mes % 12 + 1:02d}"


def _mes_actual() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _demanda(categoria: str, filas: list) -> dict:
    """Serie mensual de una categoria (filas ordenadas por mes), promedio y proyeccion."""
    por_mes = {f["anio_mes"]: f for f in filas}
    serie, mes, actual = [], filas[0]["anio_mes"], _mes_actual()
    while mes <= filas[-1]["anio_mes"]:
        f = por_mes.get(mes, {"unidades": 0, "ventas_usd": 0})   # mes sin ventas = demanda 0
        serie.append({"anio_mes": mes, "unidades": f["unidades"],
                      "ventas_usd": f["ventas_usd"], "completo": mes < actual})
        mes = _mes_siguiente(mes)

    completos = [m for m in serie if m["completo"]]
    ultimos = completos[-MESES_PROYECCION:]

    def promedio(meses: list) -> dict:
        n = len(meses)
        return {"unidades": round(sum(m["unidades"] for m in meses) / n, 1) if n else None,
                "ventas_usd": round(sum(m["ventas_usd"] for m in meses) / n, 2) if n else None}

    return {
        "categoria": categoria,
        "promedio_mensual": promedio(completos),
        "proyeccion": {"anio_mes": _mes_siguiente(ultimos[-1]["anio_mes"]) if ultimos else None,
                       **promedio(ultimos), "meses_usados": len(ultimos)},
        "serie": serie,
    }


@app.get("/inventario/demanda", tags=["Apps del cliente"],
         summary="Demanda por categoría y proyección (Planes diarios de inventario)")
def demanda(
    categoria: Optional[str] = Query(None, description="Nombre completo, sin distinguir mayúsculas. "
                                     "Acepta también el formato del streaming (tops_&_tees)"),
    pais: Optional[str] = Pais,
    top: int = Query(10, ge=1, le=50, description="Si no se indica categoría, "
                     "cuántas devolver (las de más unidades)"),
):
    """Unidades y ventas por mes de cada categoría, su promedio mensual y la proyección
    del mes siguiente al último mes completo (promedio móvil de 3 meses).

    - Los meses intermedios sin ventas cuentan como 0.
    - El mes en curso aparece en la serie con `completo: false` y no entra en los promedios.
    - `proyeccion.anio_mes` depende de la última venta de la categoría: las de Olist
      terminan en 2018, así que su proyección no describe la demanda actual."""
    if MODO_DEMO:
        filas = demo.demanda(categoria, pais, top)
    else:
        sql = f"""
      WITH mensual AS (
        SELECT categoria, anio_mes, SUM(unidades) AS unidades,
               ROUND(SUM(ventas_usd), 2) AS ventas_usd
        FROM {VISTA_MENSUAL}
        WHERE (@pais IS NULL OR pais = @pais)
          AND (@categoria IS NULL
               OR LOWER(categoria) = LOWER(REPLACE(@categoria, '_', ' ')))
        GROUP BY categoria, anio_mes
      ), principales AS (
        SELECT categoria, SUM(unidades) AS total FROM mensual
        GROUP BY categoria ORDER BY total DESC, categoria LIMIT @top
      )
      SELECT m.categoria, m.anio_mes, m.unidades, m.ventas_usd
      FROM mensual m JOIN principales p ON p.categoria = m.categoria
      ORDER BY p.total DESC, m.categoria, m.anio_mes"""
        filas = consultar(sql, [texto("categoria", categoria), texto("pais", pais),
                                entero("top", top)], CACHE_OLAP_S)
    grupos: dict = {}
    for f in filas:
        grupos.setdefault(f["categoria"], []).append(f)
    return {"pais": pais, "metodo": "promedio movil de 3 meses",
            "datos": [_demanda(c, fs) for c, fs in grupos.items()]}


@app.get("/reportes/kpis", tags=["Apps del cliente"],
         summary="KPIs anuales por fuente (Informes operativos / OLAP)")
def reporte_kpis(anio: Optional[int] = Query(None, description="Ej. 2018. Sin año devuelve todos")):
    """Ventas, pedidos y ticket promedio por fuente, con el crecimiento de las ventas
    contra el año anterior (en %, `null` si no hay año anterior).

    `comparable` es `false` cuando los dos años no tienen la misma cantidad de meses con
    ventas (Olist 2018 llega hasta agosto, por ejemplo): ese crecimiento no es un
    año contra año real. Los pedidos se cuentan por categoría, igual que en `/ventas/kpis`."""
    if MODO_DEMO:
        return {"anio": anio, "datos": demo.reporte_kpis(anio)}
    sql = f"""
      WITH anual AS (
        SELECT anio, fuente, SUM(ventas_usd) AS ventas, SUM(pedidos) AS pedidos,
               COUNT(DISTINCT anio_mes) AS meses
        FROM {VISTA_MENSUAL}
        WHERE (@anio IS NULL OR anio IN (@anio, @anio - 1))
        GROUP BY anio, fuente
      )
      SELECT a.anio, a.fuente, ROUND(a.ventas, 2) AS ventas_usd, a.pedidos,
             ROUND(SAFE_DIVIDE(a.ventas, a.pedidos), 2) AS ticket_promedio_usd,
             ROUND(p.ventas, 2) AS ventas_anio_anterior_usd,
             ROUND(100 * SAFE_DIVIDE(a.ventas - p.ventas, p.ventas), 1) AS crecimiento_ventas_pct,
             a.meses, p.meses AS meses_anio_anterior,
             IFNULL(a.meses = p.meses, FALSE) AS comparable
      FROM anual a
      LEFT JOIN anual p ON p.fuente = a.fuente AND p.anio = a.anio - 1
      WHERE (@anio IS NULL OR a.anio = @anio)
      ORDER BY a.anio DESC, ventas_usd DESC"""
    return {"anio": anio, "datos": consultar(sql, [entero("anio", anio)], CACHE_OLAP_S)}
