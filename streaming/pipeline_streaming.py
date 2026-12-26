"""
Pipeline de STREAMING (Apache Beam en Dataflow) para RetailSmart.

Flujo:  Pub/Sub (clics del sitio)  ->  Dataflow  ->  BigQuery
  1. Lee los eventos JSON de la suscripcion de Pub/Sub.
  2. LIMPIEZA: descarta lo que no es JSON valido, le faltan campos, trae
     un tipo de evento desconocido, un precio negativo o una fecha mala.
     Esos eventos NO se pierden: van a retail_silver.eventos_stream_errores
     con el motivo del rechazo.
  3. ENRIQUECIMIENTO: normaliza el pais (Brasil -> Brazil, ...), la
     categoria (minusculas con _), agrega la region del mundo y la hora
     de ingesta.
  4. Escribe cada evento limpio en retail_silver.eventos_stream.
  5. AGREGA en ventanas fijas de 1 minuto (tiempo del evento) por
     categoria: eventos, vistas, carritos, compras, ingresos en USD y
     tasa de conversion -> retail_gold.metricas_tiempo_real.

Ejecucion en Dataflow (ver guia):
  python pipeline_streaming.py \
    --runner=DataflowRunner --project=PROJECT --region=us-central1 \
    --temp_location=gs://BUCKET/dataflow/temp \
    --staging_location=gs://BUCKET/dataflow/staging \
    --job_name=clickstream-retailsmart --streaming \
    --num_workers=1 --max_num_workers=1 \
    --subscription=projects/PROJECT/subscriptions/clickstream-sub \
    --bq_project=PROJECT
"""
import argparse
import json
from datetime import datetime, timezone

import apache_beam as beam
from apache_beam import window
from apache_beam.options.pipeline_options import PipelineOptions, StandardOptions

TIPOS_VALIDOS = {"view", "add_to_cart", "purchase"}
CAMPOS_REQUERIDOS = ["event_id", "ts", "session_id", "event_type",
                     "product_category", "price_usd", "country"]

# Misma normalizacion de pais que ventas_unificadas
PAIS_NORMALIZADO = {"Brasil": "Brazil", "España": "Spain", "Deutschland": "Germany",
                    "EIRE": "Ireland", "RSA": "South Africa", "USA": "United States"}

# Misma region del mundo que retail_gold.dim_geografia
REGION = {
    "Europa": {"United Kingdom", "France", "Netherlands", "Germany", "Norway", "Ireland",
               "Switzerland", "Spain", "Poland", "Portugal", "Italy", "Belgium",
               "Austria", "Sweden", "Denmark", "Finland", "Greece"},
    "America Latina": {"Brazil", "Colombia", "Mexico", "Peru", "Chile", "Argentina"},
    "Norteamerica": {"United States", "Canada"},
    "Asia": {"Japan", "China", "South Korea", "Hong Kong", "Singapore"},
    "Oceania": {"Australia"},
}

SCHEMA_EVENTOS = ",".join([
    "event_id:STRING", "event_ts:TIMESTAMP", "session_id:STRING", "user_id:STRING",
    "event_type:STRING", "categoria:STRING", "price_usd:FLOAT", "pais:STRING",
    "region_mundial:STRING", "device:STRING", "ingest_ts:TIMESTAMP",
])
SCHEMA_ERRORES = "mensaje:STRING,motivo:STRING,ingest_ts:TIMESTAMP"
SCHEMA_METRICAS = ",".join([
    "ventana_inicio:TIMESTAMP", "ventana_fin:TIMESTAMP", "categoria:STRING",
    "eventos:INTEGER", "vistas:INTEGER", "carritos:INTEGER", "compras:INTEGER",
    "ingresos_usd:FLOAT", "tasa_conversion:FLOAT",
])


def ahora_iso():
    return datetime.now(timezone.utc).isoformat()


def region_de(pais):
    for region, paises in REGION.items():
        if pais in paises:
            return region
    return "Sin especificar"


class LimpiarYEnriquecer(beam.DoFn):
    """Valida cada mensaje; los validos salen enriquecidos, los demas a 'errores'."""
    ERRORES = "errores"

    def process(self, mensaje):
        texto = mensaje.decode("utf-8", errors="replace") if isinstance(mensaje, bytes) else str(mensaje)
        try:
            ev = json.loads(texto)
            if not isinstance(ev, dict):
                raise ValueError("el mensaje no es un objeto JSON")
            faltan = [c for c in CAMPOS_REQUERIDOS if ev.get(c) in (None, "")]
            if faltan:
                raise ValueError("faltan campos: " + ", ".join(faltan))
            if ev["event_type"] not in TIPOS_VALIDOS:
                raise ValueError("tipo de evento desconocido: " + str(ev["event_type"]))
            precio = float(ev["price_usd"])
            if precio < 0:
                raise ValueError("precio negativo")
            ts = datetime.fromisoformat(str(ev["ts"]).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
        except Exception as e:  # noqa: BLE001 - cualquier problema es un rechazo
            yield beam.pvalue.TaggedOutput(self.ERRORES, {
                "mensaje": texto[:1000], "motivo": str(e)[:300], "ingest_ts": ahora_iso(),
            })
            return

        pais = PAIS_NORMALIZADO.get(ev["country"], ev["country"])
        limpio = {
            "event_id": str(ev["event_id"]),
            "event_ts": ts.isoformat(),
            "session_id": str(ev["session_id"]),
            "user_id": str(ev["user_id"]) if ev.get("user_id") not in (None, "") else None,
            "event_type": ev["event_type"],
            "categoria": str(ev["product_category"]).strip().lower().replace(" ", "_"),
            "price_usd": round(precio, 2),
            "pais": pais,
            "region_mundial": region_de(pais),
            "device": ev.get("device"),
            "ingest_ts": ahora_iso(),
        }
        # El timestamp del evento (no el de llegada) define su ventana de 1 minuto
        yield window.TimestampedValue(limpio, ts.timestamp())


class MetricasCategoria(beam.CombineFn):
    """Cuenta eventos por tipo y suma ingresos (solo compras) dentro de la ventana."""

    def create_accumulator(self):
        return {"eventos": 0, "vistas": 0, "carritos": 0, "compras": 0, "ingresos_usd": 0.0}

    def add_input(self, acc, ev):
        acc["eventos"] += 1
        if ev["event_type"] == "view":
            acc["vistas"] += 1
        elif ev["event_type"] == "add_to_cart":
            acc["carritos"] += 1
        elif ev["event_type"] == "purchase":
            acc["compras"] += 1
            acc["ingresos_usd"] += ev["price_usd"]
        return acc

    def merge_accumulators(self, accs):
        total = self.create_accumulator()
        for a in accs:
            for k in total:
                total[k] += a[k]
        return total

    def extract_output(self, acc):
        return acc


class AgregarVentana(beam.DoFn):
    def process(self, elemento, ventana=beam.DoFn.WindowParam):
        categoria, m = elemento
        yield {
            "ventana_inicio": ventana.start.to_utc_datetime().replace(tzinfo=timezone.utc).isoformat(),
            "ventana_fin": ventana.end.to_utc_datetime().replace(tzinfo=timezone.utc).isoformat(),
            "categoria": categoria,
            "eventos": m["eventos"],
            "vistas": m["vistas"],
            "carritos": m["carritos"],
            "compras": m["compras"],
            "ingresos_usd": round(m["ingresos_usd"], 2),
            "tasa_conversion": round(m["compras"] / m["vistas"], 4) if m["vistas"] else 0.0,
        }


def construir(p, mensajes, escribir_eventos, escribir_errores, escribir_metricas):
    """Arma el grafo; las 3 salidas se inyectan para poder probarlo sin GCP."""
    resultado = mensajes | "Limpiar y enriquecer" >> beam.ParDo(
        LimpiarYEnriquecer()).with_outputs(LimpiarYEnriquecer.ERRORES, main="validos")
    validos = resultado.validos
    errores = resultado[LimpiarYEnriquecer.ERRORES]

    validos | "Escribir eventos" >> escribir_eventos
    errores | "Escribir errores" >> escribir_errores
    (validos
     | "Ventana 1 minuto" >> beam.WindowInto(window.FixedWindows(60))
     | "Clave categoria" >> beam.Map(lambda ev: (ev["categoria"], ev))
     | "Metricas" >> beam.CombinePerKey(MetricasCategoria())
     | "Formatear ventana" >> beam.ParDo(AgregarVentana())
     | "Escribir metricas" >> escribir_metricas)


def a_bigquery(tabla, schema):
    return beam.io.WriteToBigQuery(
        tabla,
        schema=schema,
        method=beam.io.WriteToBigQuery.Method.STREAMING_INSERTS,
        create_disposition=beam.io.BigQueryDisposition.CREATE_IF_NEEDED,
        write_disposition=beam.io.BigQueryDisposition.WRITE_APPEND,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--subscription", required=True,
                        help="projects/PROJECT/subscriptions/clickstream-sub")
    parser.add_argument("--bq_project", required=True)
    args, beam_args = parser.parse_known_args()

    opciones = PipelineOptions(beam_args, save_main_session=True)
    opciones.view_as(StandardOptions).streaming = True

    bq = args.bq_project
    p = beam.Pipeline(options=opciones)
    mensajes = p | "Leer Pub/Sub" >> beam.io.ReadFromPubSub(subscription=args.subscription)
    construir(
        p, mensajes,
        a_bigquery(f"{bq}:retail_silver.eventos_stream", SCHEMA_EVENTOS),
        a_bigquery(f"{bq}:retail_silver.eventos_stream_errores", SCHEMA_ERRORES),
        a_bigquery(f"{bq}:retail_gold.metricas_tiempo_real", SCHEMA_METRICAS),
    )
    # En Dataflow, run() envia el job y vuelve enseguida: el job sigue corriendo
    # en la nube hasta que se cancele (ver detener_streaming.sh).
    resultado = p.run()
    print("Job enviado. Estado:", resultado.state)


if __name__ == "__main__":
    main()
