#!/usr/bin/env bash
# =====================================================================
# Despliega la API de RetailSmart en Cloud Run (us-central1).
# Se corre desde Cloud Shell, en cualquier carpeta:
#     bash ~/retailsmart-gcp/api/desplegar_api.sh
# Se puede volver a correr para publicar una version nueva.
# =====================================================================
set -euo pipefail
cd "$(dirname "$0")"   # "--source ." debe apuntar siempre a api/
P="grupo01-retailsmart-global"
NUM="443039913564"
REGION="us-central1"
SA_NOMBRE="api-retailsmart"
SA="${SA_NOMBRE}@${P}.iam.gserviceaccount.com"
SA_BUILD="${NUM}-compute@developer.gserviceaccount.com"

gcloud config set project "$P" > /dev/null

echo ">>> 1. Activando servicios (Cloud Run, Cloud Build, Artifact Registry)"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com

echo ">>> 2. Cuenta de servicio propia para la API (minimo privilegio)"
gcloud iam service-accounts describe "$SA" > /dev/null 2>&1 || \
  gcloud iam service-accounts create "$SA_NOMBRE" --display-name="API RetailSmart (Cloud Run)"
sleep 10   # la cuenta nueva tarda unos segundos en propagarse

echo ">>> 3. Permisos de la API: ejecutar consultas + leer solo lo que expone"
gcloud projects add-iam-policy-binding "$P" --member="serviceAccount:${SA}" \
  --role="roles/bigquery.jobUser" --condition=None > /dev/null
# Capa de consumo (vistas autorizadas, sin datos personales)
bq add-iam-policy-binding --member="serviceAccount:${SA}" \
  --role="roles/bigquery.dataViewer" "${P}:retail_analitica.v_ventas_mensual" > /dev/null
# Metricas de streaming (solo esa tabla, no todo retail_gold)
bq add-iam-policy-binding --member="serviceAccount:${SA}" \
  --role="roles/bigquery.dataViewer" "${P}:retail_gold.metricas_tiempo_real" > /dev/null
echo "    ok"

echo ">>> 4. Permiso para que Cloud Build construya la imagen"
gcloud projects add-iam-policy-binding "$P" --member="serviceAccount:${SA_BUILD}" \
  --role="roles/run.builder" --condition=None > /dev/null
echo "    ok"

echo ">>> 5. Construyendo y desplegando en Cloud Run (tarda 3 a 5 minutos)"
gcloud run deploy api-retailsmart \
  --source . \
  --region="$REGION" \
  --service-account="$SA" \
  --set-env-vars="PROYECTO=${P}" \
  --allow-unauthenticated \
  --min-instances=0 --max-instances=3 \
  --memory=512Mi --cpu=1 \
  --quiet

URL=$(gcloud run services describe api-retailsmart --region="$REGION" --format='value(status.url)')
echo ""
echo "================================================================"
echo " API publicada en: $URL"
echo "   Documentacion:   $URL/docs"
echo "   Panel en vivo:   $URL/panel"
echo "   Prueba rapida:   curl $URL/ventas/resumen-fuentes"
echo "================================================================"
