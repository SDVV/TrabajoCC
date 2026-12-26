# RetailSmart · Plataforma de datos en Google Cloud

Proyecto final del curso **Taller de Arquitectura Big Data**, Maestría en Data Science e IA, Universidad Científica del Sur.
**Docente:** Anita Quevedo · **Grupo 01:** Emmanuel Alejandro Mateo Caja, Saul Dennis Vallejos Vásquez

Esta es una plataforma analítica para la iniciativa *Lumina Retail* de RetailSmart. Integra tres fuentes heterogéneas (Olist, TheLook eCommerce y Online Retail UCI) con una arquitectura **Medallion** (Bronce → Plata → Oro) en BigQuery, procesamiento **por lotes** (Spark en Dataproc Serverless y SQL), procesamiento **en tiempo real** (Pub/Sub + Dataflow / Apache Beam), **gobierno de datos** y una **API de exposición** en Cloud Run.

## Arquitectura

```
 FUENTES                 INGESTA              PROCESAMIENTO                 ALMACENAMIENTO (BigQuery US)            EXPOSICIÓN
 ───────                 ───────              ─────────────                 ────────────────────────────            ──────────
 Olist (CSV) ──────┐
 Online Retail UCI ├──► Cloud Storage ──► BigQuery (tablas externas) ──► retail_bronze ─┐
 TheLook (público) ┘   (Data Lake)                                                      │
                                         Dataproc Serverless (PySpark) ──► retail_silver (Iceberg / BigLake)
                                         BigQuery SQL ─────────────────► retail_silver.ventas_unificadas
                                                                                        │
                                         BigQuery SQL ─────────────────► retail_gold (esquema estrella) ──► retail_analitica (vistas
                                                                                                                 enmascaradas, autorizadas)
 Simulador de clics ──► Pub/Sub ──► Dataflow (Apache Beam, ventanas de 1 min) ──► retail_silver.eventos_stream      │
                       (clickstream)                                         └──► retail_gold.metricas_tiempo_real  │
                                                                                                    │              │
                                                                                                    ▼              ▼
                                                                                        API FastAPI en Cloud Run  ──► Apps / tableros / modelos
                                                                                        (/ventas/*, /tiempo-real/*, /panel)
```

| Elemento | Valor |
|---|---|
| Proyecto GCP | `grupo01-retailsmart-global` |
| Data Lake | `gs://datalake-olistbr-ecommerce` (us-central1) |
| BigQuery | multirregión `US` |
| Cómputo | `us-central1` (Dataproc Serverless, Dataflow, Cloud Run) |

## Estructura del repositorio

```
retailsmart-gcp/
├── bronce/      recreate_bronze_us.sh   tablas externas sobre los CSV del bucket
│                copiar_thelook.sh       copia de TheLook (dataset público) a retail_bronze
├── plata/       bronze_to_silver.py     job PySpark (Dataproc Serverless) → fact_pedido_item (Iceberg)
│                ventas_unificadas.sql   integra las 3 fuentes con montos en USD
├── oro/         schema_oro.sql          esquema estrella: dim_tiempo, dim_geografia, dim_categoria,
│                                        dim_fuente, fact_ventas, agg_ventas_mensual
├── gobierno/    gobierno.sh             etiquetas, PII, vistas enmascaradas, vistas autorizadas, RLS
├── streaming/   setup_streaming.sh      APIs, tópico y suscripción de Pub/Sub, roles, entorno de Beam
│                pipeline_streaming.py   pipeline Apache Beam (limpieza, enriquecimiento, ventanas);
│                                        crea las tablas destino si no existen
│                simulador_clicks.py     generador de eventos de clics
│                lanzar_streaming.sh     envía el job a Dataflow
│                detener_streaming.sh    detiene el job (evita costos)
└── api/         main.py                 API FastAPI (capa de exposición)
                 demo.py                 datos de ejemplo para MODO_DEMO=1
                 static/                 tablero web: index.html, estilos.css, panel.js
                 tests/                  pruebas con pytest y un cliente de BigQuery simulado
                 Dockerfile, requirements.txt, requirements-dev.txt
                 desplegar_api.sh        despliegue en Cloud Run con cuenta de servicio propia
```

## Orden de ejecución (desde cero, en Cloud Shell)

```bash
gcloud config set project grupo01-retailsmart-global

# 0. Datasets que los scripts dan por creados. Los roles IAM que necesita
#    Dataproc están en la cabecera de plata/bronze_to_silver.py
bq mk -f --dataset --location=US grupo01-retailsmart-global:retail_silver
bq mk -f --dataset --location=US grupo01-retailsmart-global:retail_gold
bq mk -f --dataset --location=US --default_table_expiration=3600 grupo01-retailsmart-global:retail_tmp_query

# 1. Bronce
bash bronce/recreate_bronze_us.sh
bash bronce/copiar_thelook.sh

# 2. Plata: job de Spark en Dataproc Serverless
gcloud storage cp plata/bronze_to_silver.py gs://datalake-olistbr-ecommerce/jobs/
gcloud dataproc batches submit pyspark gs://datalake-olistbr-ecommerce/jobs/bronze_to_silver.py \
  --batch=silver-$(date +%Y%m%d-%H%M) --region=us-central1 \
  --deps-bucket=gs://datalake-olistbr-ecommerce/deps \
  --jars=https://storage-download.googleapis.com/maven-central/maven2/org/apache/iceberg/iceberg-spark-runtime-3.5_2.12/1.6.1/iceberg-spark-runtime-3.5_2.12-1.6.1.jar,gs://spark-lib/bigquery/iceberg-bigquery-catalog-1.6.1-1.0.2.jar \
  --properties=spark.sql.catalog.lakehouse=org.apache.iceberg.spark.SparkCatalog,spark.sql.catalog.lakehouse.catalog-impl=org.apache.iceberg.gcp.bigquery.BigQueryMetastoreCatalog,spark.sql.catalog.lakehouse.gcp_project=grupo01-retailsmart-global,spark.sql.catalog.lakehouse.gcp_location=US,spark.sql.catalog.lakehouse.warehouse=gs://datalake-olistbr-ecommerce/lakehouse/retail_silver \
  -- --fecha_proceso=2026-12-21
bq query --use_legacy_sql=false --location=US < plata/ventas_unificadas.sql

# 3. Oro
bq query --use_legacy_sql=false --location=US < oro/schema_oro.sql

# 4. Streaming
bash streaming/setup_streaming.sh          # una sola vez
bash streaming/lanzar_streaming.sh         # tarda de 3 a 5 min en quedar Running
~/beam-env/bin/python streaming/simulador_clicks.py --project grupo01-retailsmart-global
bash streaming/detener_streaming.sh        # apagar siempre al terminar

# 5. Gobierno: siempre después de schema_oro.sql y, la primera vez, después de que el
#    streaming haya escrito datos (etiqueta la tabla eventos_stream, que crea Dataflow)
bash gobierno/gobierno.sh

# 6. API y tablero
bash api/desplegar_api.sh
```

## API y tablero (Cloud Run)

| Endpoint | Fuente | Uso |
|---|---|---|
| `GET /panel` | la propia API | tablero web (Histórico y Tiempo real) |
| `GET /ventas/filtros` | `v_ventas_mensual` | años, fuentes, países y categorías disponibles |
| `GET /ventas/kpis` | `v_ventas_mensual` | ventas, pedidos y ticket promedio |
| `GET /ventas/serie-mensual` | `v_ventas_mensual` | ventas por mes y fuente |
| `GET /ventas/resumen-fuentes` | `v_ventas_mensual` | totales por fuente |
| `GET /ventas/top-categorias?top=` | `v_ventas_mensual` | ranking de categorías |
| `GET /ventas/top-paises?top=` | `v_ventas_mensual` | ranking de países |
| `GET /ventas/mensual?categoria=&limite=` | `v_ventas_mensual` | detalle por mes, fuente, país y categoría |
| `GET /tiempo-real/estado` | `metricas_tiempo_real` | indica si el streaming está activo |
| `GET /tiempo-real/resumen?minutos=` | `metricas_tiempo_real` | KPIs de los últimos N minutos |
| `GET /tiempo-real/por-minuto?minutos=` | `metricas_tiempo_real` | eventos e ingresos por minuto |
| `GET /tiempo-real/por-categoria?minutos=` | `metricas_tiempo_real` | embudo e ingresos por categoría |
| `GET /tiempo-real/metricas?minutos=` | `metricas_tiempo_real` | métricas por minuto y categoría |
| `GET /salud` | `SELECT 1` | prueba de vida y conexión a BigQuery |
| `GET /docs` | — | documentación interactiva (Swagger) |

Salvo `/ventas/filtros`, todos los endpoints `/ventas/*` aceptan los filtros `anio`, `fuente` y `pais`.

**Tablero (`/panel`):** HTML, CSS y JavaScript en `api/static/`, con Chart.js, chartjs-chart-geo y los contornos de países de world-atlas desde cdn.jsdelivr.net (necesita internet).

- **Histórico (OLAP):** KPIs, ventas por mes y por fuente, mapa mundial, top 10 de países y categorías, y meses fuertes de cada año. Se filtra con los selectores o con un clic en el mapa, un país o una fuente.
- **Servicios para apps** (`/panel#apps`): los tres servicios de la sección siguiente, con la petición exacta que hace cada uno.
- **Tiempo real** (`/panel#tiempo-real`): últimos 15 minutos, con actualización cada 10 segundos. El streaming figura como activo si la última ventana cerró hace 3 minutos o menos.

### Servicios para las apps del cliente

En el caso, otro proveedor construye las apps de cliente y esta plataforma es el *Back-End Inteligente* que las alimenta. Cada servicio responde a una vertical:

| Vertical del caso | Endpoint | Qué decide la app con él | Fuente |
|---|---|---|---|
| Decisiones en tiempo real | `GET /app/tendencias?minutos=15&top=5` | qué categorías destacar ahora, según las compras e ingresos de los últimos minutos | `metricas_tiempo_real` |
| Planes diarios de inventario | `GET /inventario/demanda?categoria=&pais=&top=` | cuánto reponer: demanda mensual, promedio y proyección del mes siguiente | `v_ventas_mensual` |
| Informes operativos / OLAP | `GET /reportes/kpis?anio=` | cómo va cada fuente: ventas, pedidos, ticket y crecimiento contra el año anterior | `v_ventas_mensual` |

- **Tendencias:** solo incluye categorías con compras. Si `datos` llega vacío, la app muestra su contenido por defecto.
- **Demanda:** la proyección es el promedio móvil de los últimos 3 meses completos. El mes en curso no entra en el cálculo y los meses intermedios sin ventas cuentan como 0. Es una referencia simple, sin estacionalidad. Las categorías de Olist y UCI terminan en 2018 y 2011: su proyección corresponde al mes siguiente a ese cierre, no a la demanda actual.
- **Reportes:** `comparable: false` avisa que los dos años no tienen la misma cantidad de meses con ventas (por ejemplo, Olist 2018 contra 2017).
- La categoría de `/app/tendencias` se puede enviar tal cual a `/inventario/demanda`, para consultar la demanda de lo que es tendencia.

**Cómo leer las cifras:** la vista cuenta pedidos por categoría, así que un pedido con artículos de varias categorías suma una vez en cada una. Por eso el total de pedidos es una cota superior y el ticket promedio, una cota inferior.

**Seguridad:** la API usa su propia cuenta de servicio (`api-retailsmart@…`). Esa cuenta solo puede ejecutar consultas y leer la vista `v_ventas_mensual` y la tabla `metricas_tiempo_real`, así que nunca ve datos personales ni `fact_ventas` (que además tiene seguridad por filas). Las consultas usan parámetros, para evitar la inyección SQL. Como la API es pública, cada consulta tiene un tope de 1 GB facturable y los resultados se guardan en memoria (5 minutos en Histórico, 5 segundos en Tiempo real).

### Verlo en local, sin GCP

Con `MODO_DEMO=1` la API responde datos de ejemplo y no se conecta a BigQuery. El tablero lo avisa en el encabezado.

Windows (PowerShell):

```powershell
cd api
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:MODO_DEMO = "1"
.\.venv\Scripts\python.exe -m uvicorn main:app --port 8080
```

Linux, macOS o Cloud Shell:

```bash
cd api
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
MODO_DEMO=1 .venv/bin/python -m uvicorn main:app --port 8080
```

Abre <http://localhost:8080/panel>. Para usar los datos reales, quita `MODO_DEMO` y autentícate con `gcloud auth application-default login`.

**Pruebas:** dentro de `api/`, con el mismo entorno: `python -m pytest tests` (en Windows, `.\.venv\Scripts\python.exe -m pytest tests`).

## Gobierno de datos

- **Dominios y capas:** etiquetas `dominio`, `capa` y `sensibilidad` en cada dataset.
- **Clasificación PII:** `cliente_id`, `codigo_postal` y `user_id` están documentados y etiquetados con `contiene_pii=si`.
- **Enmascaramiento:** `v_ventas_detalle` expone el cliente como hash SHA-256 y el código postal truncado (`072XX`).
- **Vistas autorizadas:** los analistas leen `retail_analitica` sin tener acceso directo a `retail_gold`.
- **Seguridad por filas:** la política `filtro_por_fuente` en `fact_ventas`, controlada por `retail_gold.acceso_por_fuente`.

## Resultados verificados

| Indicador | Valor |
|---|---|
| Ventas integradas (`ventas_unificadas` / `fact_ventas`) | 778,071 líneas (UCI 530,104 · TheLook 135,866 · Olist 112,101) |
| Ventas totales normalizadas | USD 29,045,826 |
| `fact_pedido_item` (Spark → Iceberg) | 112,650 filas |
| Dimensiones | 41 países · 98 categorías · 3 fuentes |
| Latencia de streaming (clic → BigQuery) | 13 a 18 segundos |
| Calidad del streaming | 37 de 1,495 eventos rechazados (2.5%) y enviados a `eventos_stream_errores` |

## Costos

- Dataflow en streaming cobra mientras está encendido: `bash streaming/detener_streaming.sh` después de cada demo.
- Cloud Run escala a 0 instancias cuando no recibe peticiones.
- La estimación del primer año está en la presentación (GCP Pricing Calculator).

## Seguridad del repositorio

Este repositorio **no contiene credenciales**: no hay claves JSON ni archivos `.env`. Todos los servicios se autentican con las cuentas de servicio de GCP.
