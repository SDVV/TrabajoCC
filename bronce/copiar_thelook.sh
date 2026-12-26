#!/usr/bin/env bash
# Copia 4 tablas de TheLook (BigQuery publico, US) a retail_bronze como tablas nativas.
set -euo pipefail
for t in orders order_items products users; do
  echo ">>> Copiando thelook_${t}"
  bq query --use_legacy_sql=false --location=US \
    "CREATE OR REPLACE TABLE \`grupo01-retailsmart-global.retail_bronze.thelook_${t}\` AS
     SELECT * FROM \`bigquery-public-data.thelook_ecommerce.${t}\`"
done
bq ls grupo01-retailsmart-global:retail_bronze
