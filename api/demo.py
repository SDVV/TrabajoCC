"""
Datos de EJEMPLO para MODO_DEMO=1: permiten ver el panel sin GCP.

No son datos reales. Se generan con semilla fija, imitando el periodo, los
paises y el volumen aproximado de cada fuente. Cada funcion devuelve las
mismas columnas que la consulta equivalente de main.py.
"""
import math
import random
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache

REGIONES = {
    "Brazil": "America Latina", "Colombia": "America Latina",
    "United States": "Norteamerica",
    "China": "Asia", "Japan": "Asia", "South Korea": "Asia",
    "Australia": "Oceania",
}  # el resto de los paises de ejemplo es Europa

# fuente: (primer mes, ultimo mes, ventas totales USD, ticket, crecimiento, paises, categorias)
FUENTES = {
    "online_retail_uci": (
        (2010, 12), (2011, 12), 17_000_000, 850, 0.6,
        {"United Kingdom": 84, "Netherlands": 3, "Ireland": 3, "Germany": 2.5,
         "France": 2.2, "Australia": 1.4, "Spain": 0.7, "Switzerland": 0.6},
        {"Sin Categoria": 1}),
    "olist": (
        (2016, 10), (2018, 8), 3_900_000, 40, 2.0,
        {"Brazil": 1},
        {"Health Beauty": 12, "Watches Gifts": 11, "Bed Bath Table": 10, "Sports Leisure": 9,
         "Computers Accessories": 9, "Furniture Decor": 7, "Cool Stuff": 6, "Housewares": 6,
         "Auto": 6, "Garden Tools": 5, "Toys": 5, "Baby": 4, "Perfumery": 4, "Telephony": 3}),
    "thelook": (
        (2019, 1), (2026, 12), 8_100_000, 62, 3.2,
        {"China": 34, "United States": 22, "Brazil": 15, "South Korea": 5, "France": 5,
         "United Kingdom": 5, "Germany": 4, "Spain": 4, "Japan": 2.5, "Australia": 2,
         "Belgium": 1, "Poland": 0.3, "Colombia": 0.1},
        {"Outerwear & Coats": 13, "Jeans": 12, "Sweaters": 8, "Suits & Sport Coats": 7,
         "Swim": 6, "Fashion Hoodies & Sweatshirts": 6, "Shorts": 5, "Sleep & Lounge": 5,
         "Dresses": 5, "Tops & Tees": 5, "Active": 5, "Intimates": 4, "Accessories": 4}),
}


@lru_cache(maxsize=1)
def ventas() -> tuple:
    """Filas con las columnas de v_ventas_mensual que usa la API."""
    azar = random.Random(2026)
    filas = []
    for fuente, (ini, fin, total, ticket, crecimiento, paises, categorias) in FUENTES.items():
        n = (fin[0] - ini[0]) * 12 + fin[1] - ini[1] + 1
        pesos = []
        for i in range(n):
            mes = (ini[1] - 1 + i) % 12 + 1
            campania = 1.35 if mes == 11 else 1.15 if mes == 12 else 1.0
            for pais, pp in paises.items():
                for cat, pc in categorias.items():
                    peso = (math.exp(crecimiento * i / n) * campania
                            * pp * pc * azar.uniform(0.8, 1.2))
                    pesos.append((i, mes, pais, cat, peso))
        suma = sum(p[-1] for p in pesos)
        for i, mes, pais, cat, peso in pesos:
            usd = round(total * peso / suma, 2)
            pedidos = max(1, round(usd / ticket))
            anio = ini[0] + (ini[1] - 1 + i) // 12
            filas.append({
                "anio_mes": f"{anio}-{mes:02d}", "anio": anio, "mes": mes, "fuente": fuente,
                "pais": pais, "region_mundial": REGIONES.get(pais, "Europa"), "categoria": cat,
                "pedidos": pedidos,
                "unidades": pedidos * (260 if fuente == "online_retail_uci" else 1),
                "ventas_usd": usd,
            })
    return tuple(filas)


def _filtrar(anio=None, fuente=None, pais=None) -> list:
    return [f for f in ventas()
            if (anio is None or f["anio"] == anio)
            and (fuente is None or f["fuente"] == fuente)
            and (pais is None or f["pais"] == pais)]


def _agrupar(filas, claves, medidas) -> list:
    grupos = defaultdict(lambda: [0] * len(medidas))
    for f in filas:
        acumulado = grupos[tuple(f[c] for c in claves)]
        for i, m in enumerate(medidas):
            acumulado[i] += f[m]
    return [{**dict(zip(claves, k)),
             **{m: round(v, 2) for m, v in zip(medidas, vals)}} for k, vals in grupos.items()]


def filtros() -> dict:
    return {
        "anios": sorted({f["anio"] for f in ventas()}, reverse=True),
        "fuentes": sorted({f["fuente"] for f in ventas()}),
        "paises": sorted({f["pais"] for f in ventas()}),
        "categorias": sorted({f["categoria"] for f in ventas()}),
    }


def kpis(anio=None, fuente=None, pais=None) -> dict:
    filas = _filtrar(anio, fuente, pais)
    if not filas:
        return {"ventas_usd": None, "pedidos": None, "unidades": None,
                "ticket_promedio_usd": None, "paises": 0, "desde": None, "hasta": None}
    usd = sum(f["ventas_usd"] for f in filas)
    pedidos = sum(f["pedidos"] for f in filas)
    return {
        "ventas_usd": round(usd, 2), "pedidos": pedidos,
        "unidades": sum(f["unidades"] for f in filas),
        "ticket_promedio_usd": round(usd / pedidos, 2),
        "paises": len({f["pais"] for f in filas}),
        "desde": min(f["anio_mes"] for f in filas), "hasta": max(f["anio_mes"] for f in filas),
    }


def ventas_mensual(anio=None, fuente=None, pais=None, categoria=None, limite=100) -> list:
    filas = [f for f in _filtrar(anio, fuente, pais)
             if categoria is None or categoria.lower() in f["categoria"].lower()]
    datos = _agrupar(filas, ["anio_mes", "fuente", "pais", "region_mundial", "categoria"],
                     ["pedidos", "unidades", "ventas_usd"])
    datos.sort(key=lambda d: d["ventas_usd"], reverse=True)
    datos.sort(key=lambda d: d["anio_mes"], reverse=True)
    return datos[:limite]


def serie_mensual(anio=None, fuente=None, pais=None) -> list:
    datos = _agrupar(_filtrar(anio, fuente, pais), ["anio_mes", "fuente"],
                     ["pedidos", "ventas_usd"])
    return sorted(datos, key=lambda d: (d["anio_mes"], d["fuente"]))


def resumen_fuentes(anio=None, fuente=None, pais=None) -> list:
    filas = _filtrar(anio, fuente, pais)
    datos = _agrupar(filas, ["fuente"], ["pedidos", "unidades", "ventas_usd"])
    for d in datos:
        meses = [f["anio_mes"] for f in filas if f["fuente"] == d["fuente"]]
        d["desde"], d["hasta"] = min(meses), max(meses)
    return sorted(datos, key=lambda d: d["ventas_usd"], reverse=True)


def ranking(dimension, anio=None, fuente=None, pais=None, top=10) -> list:
    datos = _agrupar(_filtrar(anio, fuente, pais), [dimension], ["ventas_usd", "unidades"])
    return sorted(datos, key=lambda d: d["ventas_usd"], reverse=True)[:top]


def demanda(categoria=None, pais=None, top=10) -> list:
    buscada = categoria.replace("_", " ").lower() if categoria is not None else None
    filas = [f for f in _filtrar(pais=pais) if buscada is None or f["categoria"].lower() == buscada]
    totales = {d["categoria"]: d["unidades"] for d in _agrupar(filas, ["categoria"], ["unidades"])}
    principales = sorted(totales, key=lambda c: (-totales[c], c))[:top]
    datos = _agrupar([f for f in filas if f["categoria"] in principales],
                     ["categoria", "anio_mes"], ["unidades", "ventas_usd"])
    return sorted(datos, key=lambda d: (principales.index(d["categoria"]), d["anio_mes"]))


def reporte_kpis(anio=None) -> list:
    anual = {(d["anio"], d["fuente"]): d
             for d in _agrupar(ventas(), ["anio", "fuente"], ["ventas_usd", "pedidos"])}
    for clave, d in anual.items():
        d["meses"] = len({f["mes"] for f in ventas() if (f["anio"], f["fuente"]) == clave})
    datos = []
    for (a, fuente), d in anual.items():
        if anio is not None and a != anio:
            continue
        previo = anual.get((a - 1, fuente))
        antes = previo["ventas_usd"] if previo else None
        datos.append({
            "anio": a, "fuente": fuente, "ventas_usd": d["ventas_usd"], "pedidos": d["pedidos"],
            "ticket_promedio_usd": round(d["ventas_usd"] / d["pedidos"], 2),
            "ventas_anio_anterior_usd": antes,
            "crecimiento_ventas_pct": round(100 * (d["ventas_usd"] - antes) / antes, 1) if antes else None,
            "meses": d["meses"], "meses_anio_anterior": previo["meses"] if previo else None,
            "comparable": bool(previo) and d["meses"] == previo["meses"],
        })
    return sorted(datos, key=lambda d: (-d["anio"], -d["ventas_usd"]))


# ------------------------------------------------------------ tiempo real
# Mismas categorias y precios base que streaming/simulador_clicks.py, ya
# normalizadas como las escribe el pipeline.
PRECIO_BASE = {"jeans": 55, "tops_&_tees": 25, "sweaters": 60, "outerwear_&_coats": 120,
               "shorts": 30, "dresses": 70, "accessories": 20, "swim": 35,
               "sleep_&_lounge": 40, "active": 45}
MEDIDAS_TR = ["eventos", "vistas", "carritos", "compras", "ingresos_usd"]


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _ultimo_cierre() -> datetime:
    """Fin de la ultima ventana ya cerrada y escrita (15 s de latencia simulada)."""
    return (_ahora() - timedelta(seconds=15)).replace(second=0, microsecond=0)


def _minuto(inicio: datetime) -> list:
    """Metricas de un minuto; la semilla es el minuto, asi no cambian al refrescar."""
    azar = random.Random(int(inicio.timestamp()))
    filas = []
    for categoria, precio in PRECIO_BASE.items():
        eventos = azar.randint(20, 40)
        tipos = azar.choices(["vistas", "carritos", "compras"], [80, 15, 5], k=eventos)
        compras = tipos.count("compras")
        vistas = tipos.count("vistas")
        filas.append({
            "ventana_inicio": inicio.isoformat(),
            "ventana_fin": (inicio + timedelta(minutes=1)).isoformat(),
            "categoria": categoria, "eventos": eventos, "vistas": vistas,
            "carritos": tipos.count("carritos"), "compras": compras,
            "ingresos_usd": round(sum(precio * azar.uniform(0.6, 1.6)
                                      for _ in range(compras)), 2),
            "tasa_conversion": round(compras / vistas, 4) if vistas else 0.0,
        })
    return sorted(filas, key=lambda f: f["ingresos_usd"], reverse=True)


def metricas(minutos: int) -> list:
    desde = _ahora() - timedelta(minutes=minutos)
    inicio = _ultimo_cierre() - timedelta(minutes=1)
    filas = []
    while inicio >= desde:
        filas += _minuto(inicio)
        inicio -= timedelta(minutes=1)
    return filas


def _tasa(d: dict) -> float:
    return round(d["compras"] / d["vistas"], 4) if d["vistas"] else None


def resumen_tiempo_real(minutos: int) -> dict:
    filas = metricas(minutos)
    if not filas:
        return {"ventanas": 0, **dict.fromkeys(MEDIDAS_TR), "tasa_conversion": None,
                "ultima_ventana": None}
    total = _agrupar(filas, [], MEDIDAS_TR)[0]
    return {"ventanas": len({f["ventana_inicio"] for f in filas}), **total,
            "tasa_conversion": _tasa(total),
            "ultima_ventana": max(f["ventana_fin"] for f in filas)}


def por_minuto(minutos: int) -> list:
    datos = _agrupar(metricas(minutos), ["ventana_inicio"],
                     ["eventos", "compras", "ingresos_usd"])
    return sorted(datos, key=lambda d: d["ventana_inicio"])


def por_categoria(minutos: int) -> list:
    datos = _agrupar(metricas(minutos), ["categoria"], MEDIDAS_TR)
    for d in datos:
        d["tasa_conversion"] = _tasa(d)
    return sorted(datos, key=lambda d: (d["ingresos_usd"], d["eventos"]), reverse=True)


def tendencias(minutos: int, top: int) -> list:
    datos = [{c: d[c] for c in ("categoria", "compras", "ingresos_usd", "vistas", "tasa_conversion")}
             for d in por_categoria(minutos) if d["compras"] > 0]
    return sorted(datos, key=lambda d: (-d["compras"], -d["ingresos_usd"], d["categoria"]))[:top]


def ultima_ventana() -> dict:
    fin = _ultimo_cierre()
    return {"ultima_ventana": fin.isoformat(),
            "segundos": int((_ahora() - fin).total_seconds())}
