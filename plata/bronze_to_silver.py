"""
Job PySpark para Dataproc Serverless (batch).
Lee Bronce (retail_bronze en BigQuery, tablas EXTERNAS sobre los CSV
de Cloud Storage) y escribe Plata (retail_silver, via BigLake/Iceberg):
limpia, deduplica, enriquece y cruza las 9 tablas de Olist en una
tabla ancha fact_pedido_item conformada.

=====================================================================
ALINEADO CON LA ARQUITECTURA FINAL (PPTX Entrega01): todo el proyecto
vive en la multirregion US (misma region que bigquery-public-data,
necesaria para integrar TheLook por CTAS mas adelante), y los
datasets se llaman retail_bronze / retail_silver / retail_gold (no
"lakehouse.plata/oro").

LECTURA DESDE BIGQUERY, NO DESDE LOS CSV CRUDOS DEL BUCKET: las 9
tablas de Olist viven en retail_bronze como tablas EXTERNAS (BigQuery
las expone como tabla, pero el dato real sigue en el CSV de Cloud
Storage). Como son externas y no tienen "conexion" de BigLake, NO se
pueden leer con la API directa de BigQuery Storage
(spark.read.format("bigquery").option("table", ...)) -- eso falla con
el error "Only external tables with connections can be read with the
Storage API". Por eso cada lectura de este script usa
.option("query", "SELECT ...") con viewsEnabled=true: eso le pide al
conector que corra la consulta DENTRO de BigQuery y guarde el
resultado en una tabla temporal (en MATERIALIZATION_DATASET) antes de
traerlo a Spark. Esa misma consulta aprovecha para castear las
columnas: en retail_bronze TODO esta declarado como STRING (son
tablas CSV sin tipos), asi que se corrige con SAFE_CAST (si una fila
trae un valor invalido, queda en NULL en vez de tumbar el job).
=====================================================================
  PROJECT_ID: tu project ID real (gcloud config get-value project)
  BUCKET: el bucket del dataset Olist (solo queda como referencia;
          este script ya NO lee directo del bucket, lee de BigQuery)
  REGION: la region de COMPUTO de Dataproc Serverless (ej. us-central1;
          debe ser una region contenida en la multirregion US)
  BQ_LOCATION: la ubicacion del dataset de BigQuery/Iceberg -> "US"
  MATERIALIZATION_DATASET: dataset de BigQuery (en US) donde el
          conector Spark-BigQuery escribe sus tablas temporales de
          lectura. Crealo una vez, con expiracion automatica de
          tabla para que no acumule basura:
            bq mk --dataset --location=US \
              --default_table_expiration=3600 \
              PROJECT_ID:retail_tmp_query
=====================================================================

Antes de correr este job necesitas 4 roles IAM en la cuenta de
servicio por defecto de Compute Engine
(PROJECT_NUMBER-compute@developer.gserviceaccount.com; PROJECT_NUMBER
se ve con "gcloud projects describe PROJECT_ID --format=value(projectNumber)"):

  roles/dataproc.worker      (para que Dataproc Serverless arranque)
  roles/bigquery.dataEditor  (escribir Iceberg + crear tablas temp.
                               de materializacion)
  roles/storage.objectAdmin  (leer/escribir en el bucket)
  roles/bigquery.jobUser     (correr las consultas de lectura de
                               retail_bronze -- bigquery.jobs.create)

  gcloud projects add-iam-policy-binding PROJECT_ID \
    --member="serviceAccount:PROJECT_NUMBER-compute@developer.gserviceaccount.com" \
    --role=roles/bigquery.jobUser

Envio a Dataproc Serverless (reemplaza BUCKET, PROJECT_ID, REGION y
BQ_LOCATION por los valores que configuraste abajo; si no tienes una
subred propia, omite la linea --subnet, Dataproc usa la subred
"default" de la region si existe).

IMPORTANTE: el catalogo Iceberg sobre BigLake/BigQuery Metastore NO
viene incluido en el runtime por defecto de Dataproc Serverless, por
eso el comando trae un --jars con 2 librerias necesarias (el runtime
de Iceberg para Spark, y el plugin de catalogo de BigQuery Metastore).
El conector Spark-BigQuery (el que usamos para leer retail_bronze) SI
viene incluido por defecto en Dataproc Serverless -- no necesita jar
aparte.

  gcloud dataproc batches submit pyspark \
    gs://BUCKET/jobs/bronze_to_silver.py \
    --batch=silver-$(date +%Y%m%d-%H%M) \
    --region=REGION \
    --deps-bucket=gs://BUCKET/deps \
    --jars=https://storage-download.googleapis.com/maven-central/maven2/org/apache/iceberg/iceberg-spark-runtime-3.5_2.12/1.6.1/iceberg-spark-runtime-3.5_2.12-1.6.1.jar,gs://spark-lib/bigquery/iceberg-bigquery-catalog-1.6.1-1.0.2.jar \
    --properties=spark.sql.catalog.lakehouse=org.apache.iceberg.spark.SparkCatalog,\
spark.sql.catalog.lakehouse.catalog-impl=org.apache.iceberg.gcp.bigquery.BigQueryMetastoreCatalog,\
spark.sql.catalog.lakehouse.gcp_project=PROJECT_ID,\
spark.sql.catalog.lakehouse.gcp_location=BQ_LOCATION,\
spark.sql.catalog.lakehouse.warehouse=gs://BUCKET/lakehouse/retail_silver \
    -- --fecha_proceso=2026-12-19
"""
import argparse
from pyspark.sql import SparkSession, functions as F

# =====================================================================
# EDITA ESTO: reemplaza por los valores reales de tu proyecto compartido
# =====================================================================
PROJECT_ID = "grupo01-retailsmart-global"      # gcloud config get-value project
BUCKET = "datalake-olistbr-ecommerce"          # solo como referencia; ya no se lee directo del bucket
REGION = "us-central1"                         # region de computo de Dataproc Serverless
BQ_LOCATION = "US"                             # ubicacion del dataset BigQuery/Iceberg (multirregion, como TheLook)
MATERIALIZATION_DATASET = "retail_tmp_query"   # dataset (en US) para las tablas temporales de lectura; ver guia arriba
REGION_MAP = {
    "SP": "R1_Sao_Paulo", "RJ": "R2_RJ_ES", "ES": "R2_RJ_ES", "MG": "R3_Minas_Gerais",
    "PR": "R4_Sur", "SC": "R4_Sur", "RS": "R4_Sur",
    "MS": "R5_Centro_Oeste", "MT": "R5_Centro_Oeste", "GO": "R5_Centro_Oeste", "DF": "R5_Centro_Oeste",
    "BA": "R6_NE_Este", "SE": "R6_NE_Este", "AL": "R6_NE_Este", "PE": "R6_NE_Este", "PB": "R6_NE_Este",
    "RN": "R7_NE_Norte", "CE": "R7_NE_Norte", "PI": "R7_NE_Norte", "MA": "R7_NE_Norte",
    "PA": "R8_Norte", "AM": "R8_Norte", "AP": "R8_Norte", "RR": "R8_Norte", "RO": "R8_Norte",
    "AC": "R8_Norte", "TO": "R8_Norte",
}


def build_region_map_expr():
    m = F.create_map(*[F.lit(x) for pair in REGION_MAP.items() for x in pair])
    return m


def main(fecha_proceso: str):
    spark = (SparkSession.builder
             .appName(f"bronce_a_plata_{fecha_proceso}")
             .getOrCreate())

    def leer_bq(nombre_tabla, casts=None):
        """
        Lee una tabla de retail_bronze via el conector Spark-BigQuery.
        Como son tablas EXTERNAS (CSV en GCS, sin conexion BigLake),
        se usa el modo "query" (no .option("table", ...), que falla
        con "Only external tables with connections can be read with
        the Storage API"). "casts" es un dict columna -> tipo BigQuery
        para corregir el STRING crudo con el que vienen declaradas
        todas las columnas de estas tablas externas.
        """
        tabla = f"`{PROJECT_ID}.retail_bronze.{nombre_tabla}`"
        if casts:
            cast_cols = ", ".join(f"SAFE_CAST({c} AS {t}) AS {c}" for c, t in casts.items())
            excluir = ", ".join(casts.keys())
            sql = f"SELECT * EXCEPT({excluir}), {cast_cols} FROM {tabla}"
        else:
            sql = f"SELECT * FROM {tabla}"
        return (spark.read.format("bigquery")
                .option("query", sql)
                .option("viewsEnabled", "true")
                .option("materializationDataset", MATERIALIZATION_DATASET)
                .option("project", PROJECT_ID)
                .load())

    # Las fechas y los numeros se castean aqui mismo en la consulta a
    # BigQuery (SAFE_CAST), ya no con F.to_timestamp en Spark: en
    # retail_bronze todo llega como STRING puro, asi que el cast tiene
    # que pasar antes de que el resto del script use estas columnas
    # como timestamp o numero.
    orders = leer_bq("orders_raw", casts={
        "order_purchase_timestamp": "TIMESTAMP",
        "order_approved_at": "TIMESTAMP",
        "order_delivered_carrier_date": "TIMESTAMP",
        "order_delivered_customer_date": "TIMESTAMP",
        "order_estimated_delivery_date": "TIMESTAMP",
    })
    items = leer_bq("order_items_raw", casts={
        "order_item_id": "INT64",
        "price": "FLOAT64",
        "freight_value": "FLOAT64",
        "shipping_limit_date": "TIMESTAMP",
    })
    customers = leer_bq("customers_raw")
    products = leer_bq("products_raw", casts={
        "product_weight_g": "FLOAT64",
        "product_length_cm": "FLOAT64",
        "product_height_cm": "FLOAT64",
        "product_width_cm": "FLOAT64",
    })
    sellers = leer_bq("sellers_raw")
    payments = leer_bq("order_payments_raw", casts={
        "payment_sequential": "INT64",
        "payment_installments": "INT64",
        "payment_value": "FLOAT64",
    })
    reviews = leer_bq("order_reviews_raw", casts={
        "review_score": "FLOAT64",
        "review_creation_date": "TIMESTAMP",
        "review_answer_timestamp": "TIMESTAMP",
    })
    cat = leer_bq("product_category_translation_raw")
    geo = leer_bq("geolocation_raw", casts={
        "geolocation_lat": "FLOAT64",
        "geolocation_lng": "FLOAT64",
    })

    # --- 1. Limpieza: geolocalizacion (26% de filas duplicadas) ---
    # Un centroide por prefijo postal via mediana de lat/lng; evita el
    # sesgo de usar el promedio con outliers de geocodificacion.
    geo_centroid = (geo.groupBy("geolocation_zip_code_prefix")
                       .agg(F.expr("percentile_approx(geolocation_lat, 0.5)").alias("lat"),
                            F.expr("percentile_approx(geolocation_lng, 0.5)").alias("lng"),
                            F.first("geolocation_city").alias("city"),
                            F.first("geolocation_state").alias("state")))

    # --- 2. Limpieza: productos sin categoria (610 filas) ---
    products_clean = (products
                       .join(cat, "product_category_name", "left")
                       .withColumn("product_category_name_english",
                                   F.coalesce(F.col("product_category_name_english"),
                                              F.lit("sin_categoria")))
                       .select("product_id", "product_category_name_english",
                               "product_weight_g", "product_length_cm",
                               "product_height_cm", "product_width_cm"))

    # --- 3. Enriquecimiento: region logistica por estado del cliente ---
    customers_enr = customers.withColumn(
        "region_logistica", build_region_map_expr()[F.col("customer_state")]
    )

    # --- 4. Calidad: pedidos sin items quedan marcados, no se descartan ---
    # (775 casos reales). Se resuelve con un join, nunca con collect().
    item_ids = items.select("order_id").distinct().withColumn("tiene_items", F.lit(True))
    orders_tagged = orders.join(item_ids, "order_id", "left").withColumn(
        "tiene_items", F.coalesce(F.col("tiene_items"), F.lit(False))
    )

    # --- 5. Calidad: descuadre pago vs (item + flete), tolerancia 0.5 ---
    item_totales = items.groupBy("order_id").agg(
        F.sum("price").alias("total_items"), F.sum("freight_value").alias("total_flete")
    )
    pago_totales = payments.groupBy("order_id").agg(F.sum("payment_value").alias("total_pagado"))
    cuadre = (item_totales.join(pago_totales, "order_id", "inner")
              .withColumn("esperado", F.col("total_items") + F.col("total_flete"))
              .withColumn("descuadre", F.abs(F.col("total_pagado") - F.col("esperado")))
              .withColumn("pago_valido", F.col("descuadre") <= 0.5)
              .select("order_id", "pago_valido", "descuadre"))

    # --- 6. Cruce multifuente -> fact_pedido_item conformada ---
    resena_media = reviews.groupBy("order_id").agg(F.avg("review_score").alias("review_score"))

    fact_pedido_item = (items
        .join(orders_tagged, "order_id", "left")
        .join(products_clean, "product_id", "left")
        .join(sellers, "seller_id", "left")
        .join(customers_enr, "customer_id", "left")
        .join(cuadre, "order_id", "left")
        .join(resena_media, "order_id", "left")
        .withColumn("entrega_tardia",
                    F.col("order_delivered_customer_date") > F.col("order_estimated_delivery_date"))
        .withColumn("fecha_proceso", F.lit(fecha_proceso))
        .withColumn("anio_mes", F.date_format("order_purchase_timestamp", "yyyy-MM")))

    # --- 7. Escritura Plata: Iceberg via BigLake, particionado por mes ---
    (fact_pedido_item.writeTo("lakehouse.retail_silver.fact_pedido_item")
        .using("iceberg")
        .partitionedBy("anio_mes")
        .tableProperty("write.format.default", "parquet")
        .createOrReplace())

    geo_centroid.writeTo("lakehouse.retail_silver.dim_geografia_centroide").using("iceberg").createOrReplace()

    spark.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fecha_proceso", required=True)
    args = parser.parse_args()
    main(args.fecha_proceso)
