#!/usr/bin/env bash
# Cancela los jobs de streaming activos. IMPORTANTE: un job de streaming
# cobra mientras esta encendido, asi que detenlo al terminar la demo.
set -euo pipefail
REGION="us-central1"
IDS=$(gcloud dataflow jobs list --region="$REGION" --status=active \
      --filter="name~clickstream-retailsmart" --format="value(id)")
if [ -z "$IDS" ]; then
  echo "No hay jobs de streaming activos."
  exit 0
fi
for ID in $IDS; do
  echo ">>> Cancelando job $ID"
  gcloud dataflow jobs cancel "$ID" --region="$REGION"
done
