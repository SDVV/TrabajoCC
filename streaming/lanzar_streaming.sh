#!/usr/bin/env bash
# Envia el pipeline de streaming a Dataflow. Queda corriendo en la nube
# hasta que lo detengas con: bash detener_streaming.sh
set -euo pipefail
PROJECT="grupo01-retailsmart-global"
BUCKET="datalake-olistbr-ecommerce"
REGION="us-central1"

cd "$(dirname "$0")"
~/beam-env/bin/python pipeline_streaming.py \
  --runner=DataflowRunner \
  --project="$PROJECT" \
  --region="$REGION" \
  --temp_location="gs://${BUCKET}/dataflow/temp" \
  --staging_location="gs://${BUCKET}/dataflow/staging" \
  --job_name="clickstream-retailsmart-$(date +%Y%m%d-%H%M)" \
  --streaming \
  --num_workers=1 --max_num_workers=1 \
  --machine_type=e2-standard-2 \
  --subscription="projects/${PROJECT}/subscriptions/clickstream-sub" \
  --bq_project="$PROJECT"

echo ">>> Job enviado. Revisa su estado (tarda 3 a 5 minutos en quedar Running):"
echo "    gcloud dataflow jobs list --region=${REGION} --status=active"
