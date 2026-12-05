#!/usr/bin/env bash
# Corre un job de Glue en local con la imagen Docker oficial de AWS Glue 5.0
# (plan B mientras AWS habilita Glue en la cuenta). Lee y escribe directo en S3
# con las credenciales de ~/.aws, igual que el job en la nube.
#
# Uso:
#   scripts/glue_local.sh job_extract_neon [--entidades a,b] [--fecha_ingesta AAAA-MM-DD]
#   scripts/glue_local.sh job_to_bronze    [--fuente drive --entidades x,y --lote catalogos_inicial]
#   scripts/glue_local.sh job_to_bronze --fuente lote_01 --entidades factura,detalle_factura,pago_factura,cliente --lote lote_01
#   scripts/glue_local.sh job_to_bronze --fuente lote_02 --entidades factura,cliente --lote lote_02
#
# Los argumentos extra pisan los valores por defecto (los mismos de infra/modules/etl).
set -euo pipefail
cd "$(dirname "$0")/.."

IMAGE=public.ecr.aws/glue/aws-glue-libs:5
JOB=${1:?"uso: $0 job_extract_neon|job_to_bronze [--arg valor ...]"}; shift
MEM=${GLUE_LOCAL_MEM:-1500m}   # el equipo tiene ~2 GB libres; Spark corre en modo local
BUCKET=${LAKEHOUSE_BUCKET:-$(terraform -chdir=infra output -raw lakehouse_bucket)}
FECHA=${FECHA_INGESTA:-$(TZ=America/Bogota date +%F)}
NEON="factura,detalle_factura,pago_factura,cliente,tienda,horario_tienda,caja,producto,precio_producto,zona_comercial,categoria,marca,canal_venta,medio_pago"

declare -A A=([--bucket]=$BUCKET [--fecha_ingesta]=$FECHA [--entidades]=$NEON)
case $JOB in
  job_extract_neon) A[--secret_name]=$(terraform -chdir=infra output -raw neon_secret_name); A[--esquema_origen]=retail ;;
  job_to_bronze)    A[--fuente]=neon; A[--lote]=full_inicial ;;
  *) echo "job desconocido: $JOB" >&2; exit 1 ;;
esac
while (($#)); do A[$1]=$2; shift 2; done

ARGS=(--JOB_NAME "${JOB}_local")
for k in "${!A[@]}"; do ARGS+=("$k" "${A[$k]}"); done

# Credenciales como variables de entorno (el usuario hadoop del contenedor no puede leer ~/.aws).
# Se pasan por nombre, así no quedan en la línea de comandos ni en el historial.
eval "$(aws configure export-credentials --format env)"

# El paquete comun/ está en la misma carpeta que los jobs, así que Python lo encuentra sin --py-files
# (en AWS llega como comun.zip con --extra-py-files).
docker run --rm --name "ceiba-glue-${JOB//_/-}" \
  -v "$PWD/etl/glue_jobs:/home/hadoop/workspace/jobs:ro" \
  -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN \
  -e AWS_REGION=us-east-2 -e AWS_DEFAULT_REGION=us-east-2 \
  "$IMAGE" \
  spark-submit --master "local[4]" --driver-memory "$MEM" \
    --conf spark.sql.shuffle.partitions=8 \
    --jars /usr/share/aws/glue-pds/jars/postgresql-42.7.3.jar \
    "/home/hadoop/workspace/jobs/${JOB}.py" "${ARGS[@]}"
