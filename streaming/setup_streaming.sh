#!/usr/bin/env bash
# Prepara todo lo necesario para el streaming (se corre UNA vez).
set -euo pipefail
PROJECT="grupo01-retailsmart-global"
SA="443039913564-compute@developer.gserviceaccount.com"

echo ">>> 1. Activando las APIs de Dataflow y Pub/Sub"
gcloud services enable dataflow.googleapis.com pubsub.googleapis.com --project="$PROJECT"

echo ">>> 2. Creando el topico y la suscripcion de Pub/Sub (si ya existen, se sigue)"
gcloud pubsub topics create clickstream --project="$PROJECT" || true
gcloud pubsub subscriptions create clickstream-sub --topic=clickstream \
  --ack-deadline=60 --project="$PROJECT" || true

echo ">>> 3. Dando a la cuenta de servicio los roles que usa Dataflow"
for ROL in roles/dataflow.worker roles/pubsub.subscriber roles/pubsub.viewer; do
  gcloud projects add-iam-policy-binding "$PROJECT" \
    --member="serviceAccount:${SA}" --role="$ROL" --condition=None --quiet > /dev/null
  echo "    ok: $ROL"
done

echo ">>> 4. Instalando Apache Beam en un entorno aparte (~beam-env). Tarda unos 3 a 5 minutos"
python3 -m venv ~/beam-env
~/beam-env/bin/pip install --quiet --upgrade pip
~/beam-env/bin/pip install --quiet "apache-beam[gcp]"
~/beam-env/bin/python -c "import apache_beam; print('    Apache Beam', apache_beam.__version__, 'instalado')"

echo ">>> Listo. Siguiente paso: bash lanzar_streaming.sh"
