#!/usr/bin/env bash
# Recrea el dataset retail_bronze en la multirregion US (quedo mal creado
# en us-central1), reconstruyendo las 10 tablas externas exactamente como
# las dejo tu compañero (mismo esquema, mismas rutas en el bucket), y de
# paso corrige Online_Retail_raw, que estaba mal declarada como CSV
# apuntando directo al .xlsx (un .xlsx no es CSV; hay que convertirlo).
#
# Uso: subelo a Cloud Shell y corre:  bash recreate_bronze_us.sh
set -euo pipefail

PROJECT="grupo01-retailsmart-global"
BUCKET="datalake-olistbr-ecommerce"
DATASET="retail_bronze"

echo ">>> 1. Borrando el dataset retail_bronze actual (esta en us-central1, sin datos propios, solo definiciones)"
bq rm -r -f -d "${PROJECT}:${DATASET}"

echo ">>> 2. Recreando retail_bronze en multirregion US"
bq mk --dataset --location=US "${PROJECT}:${DATASET}"

echo ">>> 3. Convirtiendo Online_Retail.xlsx a CSV real (estaba mal declarado como CSV sin convertir)"
gcloud storage cp "gs://${BUCKET}/Online_Retail.xlsx" .
python3 -m pip install --user --quiet pandas openpyxl
python3 - <<'PYEOF'
import pandas as pd
df = pd.read_excel("Online_Retail.xlsx")
df.to_csv("Online_Retail.csv", index=False)
print("Filas:", len(df), "- Columnas:", list(df.columns))
PYEOF
gcloud storage cp Online_Retail.csv "gs://${BUCKET}/Online_Retail.csv"

mkdir -p /tmp/bq_defs

crear_tabla_csv () {
  local tabla="$1"; local archivo="$2"; shift 2
  local columnas=("$@")
  local campos=""
  for c in "${columnas[@]}"; do
    if [ -n "$campos" ]; then campos="${campos},"; fi
    campos="${campos}{\"name\":\"${c}\",\"type\":\"STRING\"}"
  done
  cat > "/tmp/bq_defs/${tabla}.json" <<EOF
{
  "sourceFormat": "CSV",
  "sourceUris": ["gs://${BUCKET}/${archivo}"],
  "csvOptions": {
    "skipLeadingRows": 1,
    "fieldDelimiter": ",",
    "allowJaggedRows": true,
    "allowQuotedNewlines": true
  },
  "schema": { "fields": [${campos}] }
}
EOF
  echo ">>> Creando ${DATASET}.${tabla}"
  bq mk --external_table_definition="/tmp/bq_defs/${tabla}.json" "${PROJECT}:${DATASET}.${tabla}"
}

echo ">>> 4. Recreando las 9 tablas de Olist (identicas a como estaban)"
crear_tabla_csv orders_raw olist_orders_dataset.csv \
  order_id customer_id order_status order_purchase_timestamp order_approved_at \
  order_delivered_carrier_date order_delivered_customer_date order_estimated_delivery_date

crear_tabla_csv customers_raw olist_customers_dataset.csv \
  customer_id customer_unique_id customer_zip_code_prefix customer_city customer_state

crear_tabla_csv geolocation_raw olist_geolocation_dataset.csv \
  geolocation_zip_code_prefix geolocation_lat geolocation_lng geolocation_city geolocation_state

crear_tabla_csv order_items_raw olist_order_items_dataset.csv \
  order_id order_item_id product_id seller_id shipping_limit_date price freight_value

crear_tabla_csv order_payments_raw olist_order_payments_dataset.csv \
  order_id payment_sequential payment_type payment_installments payment_value

crear_tabla_csv order_reviews_raw olist_order_reviews_dataset.csv \
  review_id order_id review_score review_comment_title review_comment_message \
  review_creation_date review_answer_timestamp

crear_tabla_csv product_category_translation_raw product_category_name_translation.csv \
  product_category_name product_category_name_english

crear_tabla_csv products_raw olist_products_dataset.csv \
  product_id product_category_name product_name_lenght product_description_lenght \
  product_photos_qty product_weight_g product_length_cm product_height_cm product_width_cm

crear_tabla_csv sellers_raw olist_sellers_dataset.csv \
  seller_id seller_zip_code_prefix seller_city seller_state

echo ">>> 5. Recreando Online_Retail_raw, ahora apuntando al CSV real (ya convertido)"
crear_tabla_csv Online_Retail_raw Online_Retail.csv \
  InvoiceNo StockCode Description Quantity InvoiceDate UnitPrice CustomerID Country

echo ">>> Listo. Verificando:"
bq ls "${PROJECT}:${DATASET}"
