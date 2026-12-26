-- =====================================================================
-- Capa Oro (retail_gold, multirregion US): esquema estrella para
-- consumo analitico (Looker / Vertex AI), construido sobre
-- retail_silver.ventas_unificadas (Olist + TheLook + UCI).
--   Dimensiones: dim_tiempo, dim_geografia, dim_categoria, dim_fuente
--   Hechos:      fact_ventas (grano: una linea de pedido)
--   Agregado:    agg_ventas_mensual (para tableros)
-- Las claves sustitutas se generan con FARM_FINGERPRINT (deterministas:
-- el mismo valor siempre da la misma clave, sin tablas de secuencias).
-- =====================================================================

-- 1. dim_tiempo: un dia por fila, cubre todo el rango de ventas
CREATE OR REPLACE TABLE `grupo01-retailsmart-global.retail_gold.dim_tiempo` AS
SELECT
  CAST(FORMAT_DATE('%Y%m%d', d) AS INT64)       AS fecha_key,
  d                                             AS fecha,
  EXTRACT(YEAR FROM d)                          AS anio,
  EXTRACT(QUARTER FROM d)                       AS trimestre,
  EXTRACT(MONTH FROM d)                         AS mes,
  FORMAT_DATE('%Y-%m', d)                       AS anio_mes,
  CASE EXTRACT(MONTH FROM d)
    WHEN 1 THEN 'Enero' WHEN 2 THEN 'Febrero' WHEN 3 THEN 'Marzo'
    WHEN 4 THEN 'Abril' WHEN 5 THEN 'Mayo' WHEN 6 THEN 'Junio'
    WHEN 7 THEN 'Julio' WHEN 8 THEN 'Agosto' WHEN 9 THEN 'Septiembre'
    WHEN 10 THEN 'Octubre' WHEN 11 THEN 'Noviembre' ELSE 'Diciembre'
  END                                           AS nombre_mes,
  EXTRACT(DAYOFWEEK FROM d)                     AS dia_semana,
  EXTRACT(DAYOFWEEK FROM d) IN (1, 7)           AS es_fin_de_semana
FROM UNNEST(GENERATE_DATE_ARRAY(
  (SELECT MIN(fecha_venta) FROM `grupo01-retailsmart-global.retail_silver.ventas_unificadas`),
  (SELECT MAX(fecha_venta) FROM `grupo01-retailsmart-global.retail_silver.ventas_unificadas`)
)) AS d;

-- 2. dim_geografia: un pais por fila, con region mundial
CREATE OR REPLACE TABLE `grupo01-retailsmart-global.retail_gold.dim_geografia` AS
SELECT
  FARM_FINGERPRINT(pais) AS pais_key,
  pais,
  CASE
    WHEN pais IN ('United Kingdom','France','Netherlands','Germany','Norway','Ireland',
                  'Switzerland','Spain','Poland','Portugal','Italy','Belgium','Lithuania',
                  'Iceland','Channel Islands','Denmark','Cyprus','Sweden','Austria',
                  'Finland','Greece','Czech Republic','European Community','Malta') THEN 'Europa'
    WHEN pais IN ('Brazil','Colombia')                                         THEN 'America Latina'
    WHEN pais IN ('United States','Canada')                                    THEN 'Norteamerica'
    WHEN pais IN ('Japan','China','South Korea','Hong Kong','Singapore')       THEN 'Asia'
    WHEN pais IN ('Israel','Bahrain','Lebanon','United Arab Emirates','Saudi Arabia') THEN 'Medio Oriente'
    WHEN pais IN ('Australia')                                                 THEN 'Oceania'
    WHEN pais IN ('South Africa')                                              THEN 'Africa'
    ELSE 'Sin especificar'
  END AS region_mundial
FROM (SELECT DISTINCT pais FROM `grupo01-retailsmart-global.retail_silver.ventas_unificadas`
      WHERE pais IS NOT NULL);

-- 3. dim_categoria
CREATE OR REPLACE TABLE `grupo01-retailsmart-global.retail_gold.dim_categoria` AS
SELECT
  FARM_FINGERPRINT(categoria) AS categoria_key,
  categoria,
  INITCAP(REPLACE(categoria, '_', ' ')) AS categoria_nombre
FROM (SELECT DISTINCT categoria FROM `grupo01-retailsmart-global.retail_silver.ventas_unificadas`
      WHERE categoria IS NOT NULL);

-- 4. dim_fuente
CREATE OR REPLACE TABLE `grupo01-retailsmart-global.retail_gold.dim_fuente` AS
SELECT * FROM UNNEST([
  STRUCT(FARM_FINGERPRINT('olist') AS fuente_key, 'olist' AS fuente, 'BRL' AS moneda_origen,
         'Olist (Brasil, Kaggle) - marketplace, CSV en Cloud Storage' AS descripcion),
  (FARM_FINGERPRINT('thelook'), 'thelook', 'USD',
         'TheLook eCommerce (BigQuery public data) - datos sinteticos'),
  (FARM_FINGERPRINT('online_retail_uci'), 'online_retail_uci', 'GBP',
         'Online Retail (UCI, Reino Unido) - Excel convertido a CSV')
]);

-- 5. fact_ventas: grano linea de pedido, solo claves + medidas
CREATE OR REPLACE TABLE `grupo01-retailsmart-global.retail_gold.fact_ventas`
PARTITION BY DATE_TRUNC(fecha_venta, MONTH)
CLUSTER BY fuente_key, pais_key
AS
SELECT
  CAST(FORMAT_DATE('%Y%m%d', v.fecha_venta) AS INT64) AS fecha_key,
  v.fecha_venta,
  FARM_FINGERPRINT(v.pais)       AS pais_key,
  FARM_FINGERPRINT(v.categoria)  AS categoria_key,
  FARM_FINGERPRINT(v.fuente)     AS fuente_key,
  v.pedido_id,
  v.cliente_id,
  v.codigo_postal,
  v.cantidad,
  v.monto_original,
  v.monto_usd
FROM `grupo01-retailsmart-global.retail_silver.ventas_unificadas` v;

-- 6. agg_ventas_mensual: tabla resumen lista para tableros
CREATE OR REPLACE TABLE `grupo01-retailsmart-global.retail_gold.agg_ventas_mensual`
CLUSTER BY fuente, pais
AS
SELECT
  t.anio_mes,
  t.anio,
  t.mes,
  f.fuente,
  g.pais,
  g.region_mundial,
  c.categoria_nombre                         AS categoria,
  COUNT(DISTINCT v.pedido_id)                AS pedidos,
  COUNT(DISTINCT v.cliente_id)               AS clientes,
  SUM(v.cantidad)                            AS unidades,
  ROUND(SUM(v.monto_usd), 2)                 AS ventas_usd,
  ROUND(SAFE_DIVIDE(SUM(v.monto_usd), COUNT(DISTINCT v.pedido_id)), 2) AS ticket_promedio_usd
FROM `grupo01-retailsmart-global.retail_gold.fact_ventas` v
JOIN `grupo01-retailsmart-global.retail_gold.dim_tiempo`    t ON t.fecha_key = v.fecha_key
JOIN `grupo01-retailsmart-global.retail_gold.dim_fuente`    f ON f.fuente_key = v.fuente_key
JOIN `grupo01-retailsmart-global.retail_gold.dim_geografia` g ON g.pais_key = v.pais_key
JOIN `grupo01-retailsmart-global.retail_gold.dim_categoria` c ON c.categoria_key = v.categoria_key
GROUP BY 1, 2, 3, 4, 5, 6, 7;
