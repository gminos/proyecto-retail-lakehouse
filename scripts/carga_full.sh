#!/usr/bin/env bash
# Carga full del Avance 1: Neon + catálogos -> landing -> bronze, y crawlers.
# (En semana 2 este flujo lo orquesta Step Functions.)
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

TF="terraform -chdir=infra"
BUCKET=$($TF output -raw lakehouse_bucket)
P=$($TF output -json glue_jobs)
JOB_EXTRACT=$(jq -r .job_extract_neon <<<"$P")
JOB_BRONZE=$(jq -r .job_to_bronze <<<"$P")
CRAWLERS=$($TF output -json crawlers)
FECHA=${FECHA_INGESTA:-$(TZ=America/Bogota date +%F)}
CATALOGOS="divipola_geografia,festivos_colombia,metas_venta"
NEON="factura,detalle_factura,pago_factura,cliente,tienda,horario_tienda,caja,producto,precio_producto,zona_comercial,categoria,marca,canal_venta,medio_pago"

esperar_job () { # $1 job  $2 run_id
  while :; do
    st=$(aws glue get-job-run --job-name "$1" --run-id "$2" --query JobRun.JobRunState --output text)
    echo "   $1: $st"
    case $st in SUCCEEDED) return 0;; FAILED|ERROR|TIMEOUT|STOPPED) return 1;; esac
    sleep 30
  done
}

correr_job () { # $1 job  $2.. argumentos extra
  local job=$1; shift
  local id; id=$(aws glue start-job-run --job-name "$job" --arguments "$@" --query JobRunId --output text)
  esperar_job "$job" "$id"
}

esperar_crawler () {
  aws glue start-crawler --name "$1"
  sleep 20
  while [[ $(aws glue get-crawler --name "$1" --query Crawler.State --output text) != READY ]]; do
    echo "   $1: corriendo"; sleep 30
  done
  aws glue get-crawler-metrics --crawler-name-list "$1" \
    --query 'CrawlerMetricsList[0].[TablesCreated,TablesUpdated]' --output text
}

echo ">> 1. Catálogos xlsx -> CSV -> landing"
LAKEHOUSE_BUCKET=$BUCKET FECHA_INGESTA=$FECHA \
  uv run -q --no-project --with openpyxl --with boto3 python scripts/upload_catalogos.py

echo ">> 2. Neon -> landing ($JOB_EXTRACT)"
correr_job "$JOB_EXTRACT" "{\"--fecha_ingesta\":\"$FECHA\"}"

echo ">> 3. landing -> bronze ($JOB_BRONZE)"
correr_job "$JOB_BRONZE" "{\"--fecha_ingesta\":\"$FECHA\",\"--fuente\":\"neon\",\"--entidades\":\"$NEON\",\"--lote\":\"full_inicial\"}" &
correr_job "$JOB_BRONZE" "{\"--fecha_ingesta\":\"$FECHA\",\"--fuente\":\"drive\",\"--entidades\":\"$CATALOGOS\",\"--lote\":\"catalogos_inicial\"}" &
wait

echo ">> 4. Crawlers"
esperar_crawler "$(jq -r .landing <<<"$CRAWLERS")"
esperar_crawler "$(jq -r .bronze <<<"$CRAWLERS")"

echo ">> Listo. Valida en Athena con docs/consultas_athena.sql (workgroup $($TF output -raw athena_workgroup))"
