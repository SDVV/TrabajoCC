#!/usr/bin/env bash
# =====================================================================
# Gobierno de datos aplicado en BigQuery (RetailSmart, Parte 2)
#   1. Dominios y capas: etiquetas y descripciones en cada dataset
#   2. Clasificacion de datos sensibles (PII) en las columnas
#   3. Capa de consumo retail_analitica con vistas ENMASCARADAS
#   4. Vistas autorizadas: el analista lee la vista sin tener acceso
#      directo a retail_gold (minimo privilegio)
#   5. Seguridad por filas (RLS) en fact_ventas: cada usuario ve solo
#      las fuentes que tiene asignadas en retail_gold.acceso_por_fuente
#   6. Prueba de que el enmascaramiento y el RLS funcionan
# Se puede volver a correr sin problema (es idempotente).
# =====================================================================
set -euo pipefail
P="grupo01-retailsmart-global"
YO=$(gcloud config get-value account 2>/dev/null)
echo ">>> Cuenta que ejecuta: $YO"

echo ">>> 1. Etiquetas de dominio, capa y sensibilidad en los datasets"
bq update --set_label dominio:ventas --set_label capa:bronce --set_label sensibilidad:confidencial \
  --description "Bronce: datos crudos de Olist, TheLook y UCI, sin transformar" "$P:retail_bronze" > /dev/null
bq update --set_label dominio:ventas --set_label capa:plata --set_label sensibilidad:confidencial \
  --description "Plata: datos limpios, enriquecidos e integrados (lotes y streaming)" "$P:retail_silver" > /dev/null
bq update --set_label dominio:ventas --set_label capa:oro --set_label sensibilidad:interna \
  --description "Oro: esquema estrella y metricas para analisis" "$P:retail_gold" > /dev/null
bq update --set_label dominio:plataforma --set_label capa:temporal \
  --description "Tablas temporales del conector Spark-BigQuery (expiran en 1 hora)" "$P:retail_tmp_query" > /dev/null
echo "    ok"

echo ">>> 2. Clasificacion de columnas con datos personales (PII)"
bq query --use_legacy_sql=false <<'SQL' > /dev/null
ALTER TABLE `grupo01-retailsmart-global.retail_silver.ventas_unificadas`
  ALTER COLUMN cliente_id SET OPTIONS (description = 'PII: identificador de cliente. Fuera de esta capa solo se expone enmascarado (hash SHA-256)');
ALTER TABLE `grupo01-retailsmart-global.retail_silver.ventas_unificadas`
  ALTER COLUMN codigo_postal SET OPTIONS (description = 'PII indirecta: codigo postal. Fuera de esta capa se expone truncado a 3 digitos');
ALTER TABLE `grupo01-retailsmart-global.retail_silver.ventas_unificadas`
  SET OPTIONS (labels = [('contiene_pii', 'si')]);
ALTER TABLE `grupo01-retailsmart-global.retail_gold.fact_ventas`
  ALTER COLUMN cliente_id SET OPTIONS (description = 'PII: identificador de cliente. Para analistas se expone enmascarado en retail_analitica');
ALTER TABLE `grupo01-retailsmart-global.retail_gold.fact_ventas`
  ALTER COLUMN codigo_postal SET OPTIONS (description = 'PII indirecta: codigo postal. Para analistas se expone truncado a 3 digitos');
ALTER TABLE `grupo01-retailsmart-global.retail_gold.fact_ventas`
  SET OPTIONS (labels = [('contiene_pii', 'si')]);
ALTER TABLE `grupo01-retailsmart-global.retail_silver.eventos_stream`
  ALTER COLUMN user_id SET OPTIONS (description = 'PII: identificador de usuario del sitio');
ALTER TABLE `grupo01-retailsmart-global.retail_silver.eventos_stream`
  SET OPTIONS (labels = [('contiene_pii', 'si')]);
SQL
echo "    ok"

echo ">>> 3. Capa de consumo retail_analitica con vistas enmascaradas"
bq mk --dataset --location=US --label dominio:ventas --label capa:consumo --label sensibilidad:interna \
  --description "Consumo: vistas para analistas, sin datos personales en claro" "$P:retail_analitica" > /dev/null 2>&1 || true
bq query --use_legacy_sql=false <<'SQL' > /dev/null
CREATE OR REPLACE VIEW `grupo01-retailsmart-global.retail_analitica.v_ventas_detalle`
OPTIONS (description = 'Ventas a nivel de item con cliente_id enmascarado (SHA-256) y codigo postal truncado') AS
SELECT
  t.fecha, t.anio_mes, f.fuente, g.pais, g.region_mundial,
  c.categoria_nombre AS categoria,
  v.pedido_id,
  IF(v.cliente_id IS NULL, NULL,
     TO_HEX(SHA256(CONCAT('retailsmart|', v.cliente_id))))        AS cliente_id_enmascarado,
  IF(v.codigo_postal IS NULL, NULL,
     CONCAT(LEFT(v.codigo_postal, 3), 'XX'))                       AS codigo_postal_enmascarado,
  v.cantidad, v.monto_usd
FROM `grupo01-retailsmart-global.retail_gold.fact_ventas` v
JOIN `grupo01-retailsmart-global.retail_gold.dim_tiempo`    t ON t.fecha_key = v.fecha_key
JOIN `grupo01-retailsmart-global.retail_gold.dim_fuente`    f ON f.fuente_key = v.fuente_key
JOIN `grupo01-retailsmart-global.retail_gold.dim_geografia` g ON g.pais_key = v.pais_key
JOIN `grupo01-retailsmart-global.retail_gold.dim_categoria` c ON c.categoria_key = v.categoria_key;

CREATE OR REPLACE VIEW `grupo01-retailsmart-global.retail_analitica.v_ventas_mensual`
OPTIONS (description = 'Resumen mensual por fuente, pais y categoria (sin datos personales)') AS
SELECT * FROM `grupo01-retailsmart-global.retail_gold.agg_ventas_mensual`;
SQL
echo "    ok"

echo ">>> 4. Autorizando las vistas para leer retail_gold (sin dar acceso directo a los analistas)"
bq show --format=prettyjson "$P:retail_gold" > /tmp/retail_gold_acl.json
python3 - "$P" /tmp/retail_gold_acl.json <<'PYEOF'
import json, sys
proyecto, ruta = sys.argv[1], sys.argv[2]
ds = json.load(open(ruta))
acceso = ds.setdefault("access", [])
for vista in ("v_ventas_detalle", "v_ventas_mensual"):
    entrada = {"view": {"projectId": proyecto, "datasetId": "retail_analitica", "tableId": vista}}
    if entrada not in acceso:
        acceso.append(entrada)
json.dump({"access": acceso}, open(ruta, "w"), indent=2)
PYEOF
bq update --source /tmp/retail_gold_acl.json "$P:retail_gold" > /dev/null
echo "    ok"

echo ">>> 5. Seguridad por filas en retail_gold.fact_ventas"
bq query --use_legacy_sql=false <<'SQL' > /dev/null
CREATE TABLE IF NOT EXISTS `grupo01-retailsmart-global.retail_gold.acceso_por_fuente` (
  usuario STRING OPTIONS (description = 'Correo de la cuenta, tal como lo devuelve SESSION_USER()'),
  fuente STRING,
  fuente_key INT64
)
OPTIONS (description = 'Que fuentes puede ver cada usuario en fact_ventas (usada por la politica filtro_por_fuente)');

CREATE OR REPLACE ROW ACCESS POLICY filtro_por_fuente
ON `grupo01-retailsmart-global.retail_gold.fact_ventas`
GRANT TO ('allAuthenticatedUsers')
FILTER USING (
  fuente_key IN (
    SELECT fuente_key
    FROM `grupo01-retailsmart-global.retail_gold.acceso_por_fuente`
    WHERE usuario = SESSION_USER()
  )
);
SQL
# Tu cuenta recibe acceso a las 3 fuentes (si no, despues de crear la politica no verias ninguna fila)
bq query --use_legacy_sql=false \
  "DELETE FROM retail_gold.acceso_por_fuente WHERE usuario = '$YO'" > /dev/null
bq query --use_legacy_sql=false \
  "INSERT INTO retail_gold.acceso_por_fuente SELECT '$YO', fuente, fuente_key FROM retail_gold.dim_fuente" > /dev/null
echo "    ok: $YO puede ver las 3 fuentes"

echo ""
echo "================= PRUEBAS ================="
echo ">>> A. Con acceso a las 3 fuentes, filas visibles en fact_ventas (esperado 778,071):"
bq query --use_legacy_sql=false "SELECT COUNT(*) AS filas_visibles FROM retail_gold.fact_ventas"

echo ">>> B. Quitando temporalmente TheLook y UCI a tu cuenta (esperado 112,101, solo Olist):"
bq query --use_legacy_sql=false \
  "DELETE FROM retail_gold.acceso_por_fuente WHERE usuario = '$YO' AND fuente != 'olist'" > /dev/null
bq query --use_legacy_sql=false \
  "SELECT COUNT(*) AS filas_visibles FROM retail_gold.fact_ventas"

echo ">>> C. Devolviendo el acceso completo (esperado 778,071 otra vez):"
bq query --use_legacy_sql=false \
  "DELETE FROM retail_gold.acceso_por_fuente WHERE usuario = '$YO'" > /dev/null
bq query --use_legacy_sql=false \
  "INSERT INTO retail_gold.acceso_por_fuente SELECT '$YO', fuente, fuente_key FROM retail_gold.dim_fuente" > /dev/null
bq query --use_legacy_sql=false "SELECT COUNT(*) AS filas_visibles FROM retail_gold.fact_ventas"

echo ">>> D. Asi ve un analista los datos personales (enmascarados):"
bq query --use_legacy_sql=false \
  "SELECT fuente, pais, cliente_id_enmascarado, codigo_postal_enmascarado, monto_usd FROM retail_analitica.v_ventas_detalle WHERE fuente = 'olist' LIMIT 3"

echo ">>> Listo."
