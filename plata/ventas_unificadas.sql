-- =====================================================================
-- ventas_unificadas: integra Olist + TheLook + Online Retail (UCI)
-- en un esquema comun (capa Plata, retail_silver, multirregion US).
-- Claves conformadas (deck Entrega01, slide 7): pais, mes (anio_mes),
-- categoria, monto en USD y codigo postal de 5 digitos.
-- Grano: una fila por linea de pedido (item vendido).
-- Se ejecuta en BigQuery (consola o "bq query"), location US.
-- =====================================================================

-- 1. Tipo de cambio de referencia (promedio anual aproximado, moneda -> USD).
--    Valores de referencia para el ejercicio academico; para uso real se
--    reemplazan por una fuente oficial (p. ej. series del banco central).
CREATE OR REPLACE TABLE `grupo01-retailsmart-global.retail_silver.tipo_cambio_usd` AS
SELECT * FROM UNNEST([
  STRUCT('BRL' AS moneda, 2016 AS anio, 1/3.49 AS usd_por_unidad),
  ('BRL', 2017, 1/3.19),
  ('BRL', 2018, 1/3.65),
  ('GBP', 2010, 1.55),
  ('GBP', 2011, 1.60),
  ('USD', NULL, 1.0)
]);

-- 2. Tabla unificada
CREATE OR REPLACE TABLE `grupo01-retailsmart-global.retail_silver.ventas_unificadas`
PARTITION BY DATE_TRUNC(fecha_venta, MONTH)
CLUSTER BY fuente, pais
AS
WITH
olist AS (
  SELECT
    'olist'                                   AS fuente,
    order_id                                  AS pedido_id,
    customer_unique_id                        AS cliente_id,
    'Brazil'                                  AS pais,
    LPAD(CAST(customer_zip_code_prefix AS STRING), 5, '0') AS codigo_postal,
    DATE(order_purchase_timestamp)            AS fecha_venta,
    product_category_name_english             AS categoria,
    1                                         AS cantidad,
    price                                     AS monto_original,
    'BRL'                                     AS moneda
  FROM `grupo01-retailsmart-global.retail_silver.fact_pedido_item`
  WHERE order_status NOT IN ('canceled', 'unavailable')
),
thelook AS (
  SELECT
    'thelook'                                 AS fuente,
    CAST(oi.order_id AS STRING)               AS pedido_id,
    CAST(oi.user_id AS STRING)                AS cliente_id,
    u.country                                 AS pais,
    LEFT(u.postal_code, 5)                    AS codigo_postal,
    DATE(oi.created_at)                       AS fecha_venta,
    LOWER(REPLACE(p.category, ' ', '_'))      AS categoria,
    1                                         AS cantidad,
    oi.sale_price                             AS monto_original,
    'USD'                                     AS moneda
  FROM `grupo01-retailsmart-global.retail_bronze.thelook_order_items` oi
  JOIN `grupo01-retailsmart-global.retail_bronze.thelook_products` p ON p.id = oi.product_id
  JOIN `grupo01-retailsmart-global.retail_bronze.thelook_users`    u ON u.id = oi.user_id
  WHERE oi.status NOT IN ('Cancelled', 'Returned')
),
uci AS (
  SELECT
    'online_retail_uci'                       AS fuente,
    InvoiceNo                                 AS pedido_id,
    NULLIF(REGEXP_REPLACE(CustomerID, r'\.0$', ''), '') AS cliente_id,
    Country                                   AS pais,
    CAST(NULL AS STRING)                      AS codigo_postal,
    DATE(SAFE_CAST(InvoiceDate AS TIMESTAMP)) AS fecha_venta,
    'sin_categoria'                           AS categoria,
    SAFE_CAST(Quantity AS INT64)              AS cantidad,
    SAFE_CAST(Quantity AS INT64) * SAFE_CAST(UnitPrice AS FLOAT64) AS monto_original,
    'GBP'                                     AS moneda
  FROM `grupo01-retailsmart-global.retail_bronze.Online_Retail_raw`
  -- Las facturas que empiezan con 'C' son anulaciones/devoluciones
  WHERE NOT STARTS_WITH(InvoiceNo, 'C')
    AND SAFE_CAST(Quantity AS INT64) > 0
    AND SAFE_CAST(UnitPrice AS FLOAT64) > 0
),
todas AS (
  SELECT * FROM olist
  UNION ALL SELECT * FROM thelook
  UNION ALL SELECT * FROM uci
)
SELECT
  t.fuente,
  t.pedido_id,
  t.cliente_id,
  -- Pais normalizado a nombre en ingles (TheLook y UCI usan variantes)
  CASE t.pais
    WHEN 'Brasil'      THEN 'Brazil'
    WHEN 'España'      THEN 'Spain'
    WHEN 'Deutschland' THEN 'Germany'
    WHEN 'EIRE'        THEN 'Ireland'
    WHEN 'RSA'         THEN 'South Africa'
    WHEN 'USA'         THEN 'United States'
    ELSE t.pais
  END                                         AS pais,
  t.codigo_postal,
  t.fecha_venta,
  FORMAT_DATE('%Y-%m', t.fecha_venta)         AS anio_mes,
  t.categoria,
  t.cantidad,
  t.moneda,
  ROUND(t.monto_original, 2)                  AS monto_original,
  ROUND(t.monto_original * tc.usd_por_unidad, 2) AS monto_usd
FROM todas t
LEFT JOIN `grupo01-retailsmart-global.retail_silver.tipo_cambio_usd` tc
  ON tc.moneda = t.moneda
 AND (tc.anio = EXTRACT(YEAR FROM t.fecha_venta) OR tc.moneda = 'USD')
WHERE t.fecha_venta IS NOT NULL;
