#!/usr/bin/env bash
# Arranca pipeline_retail (Step Functions) para un lote y espera a que termine.
#
# Uso:
#   scripts/correr_pipeline.sh lote_03              # sube el lote a landing y lo procesa hasta Neon dw
#   scripts/correr_pipeline.sh lote_03 --sin-subir  # el lote ya está en landing (FECHA_INGESTA de esa subida)
#   scripts/correr_pipeline.sh --full               # carga inicial: catálogos + Neon -> landing -> ... -> Neon dw
#
# La fecha de ingesta se decide una sola vez aquí (hoy en Colombia, o FECHA_INGESTA) y viaja en la
# entrada de la ejecución a todos los jobs. Si el lote ya está en etl_control como EXITOSO, la
# ejecución termina sin hacer nada.
#
# Silver procesa cada lote junto con catalogos_inicial: así las metas se vuelven a revisar contra las
# tiendas, y una tienda nueva del lote (BOG025 en lote_03) recupera las metas que antes se descartaron
# como meta_de_tienda_inexistente. Lo demás del catálogo queda igual (ya_estaba_en_silver_sin_cambios).
set -euo pipefail
cd "$(dirname "$0")/.."
# DRIVE_DIR dada al llamar el script gana sobre la del .env (por ejemplo, un lote en otra carpeta)
DRIVE_DIR_DADA=${DRIVE_DIR:-}
set -a; source .env; set +a
if [[ -n $DRIVE_DIR_DADA ]]; then export DRIVE_DIR=$DRIVE_DIR_DADA; fi

TF="terraform -chdir=infra"
BUCKET=$($TF output -raw lakehouse_bucket)
MAQUINA=$($TF output -raw pipeline_state_machine_arn)
FECHA=${FECHA_INGESTA:-$(TZ=America/Bogota date +%F)}
NEON="factura,detalle_factura,pago_factura,cliente,tienda,horario_tienda,caja,producto,precio_producto,zona_comercial,categoria,marca,canal_venta,medio_pago"
CATALOGOS="divipola_geografia,festivos_colombia,metas_venta"

LOTE=${1:?"uso: $0 lote_xx [--sin-subir] | --full"}
SUBIR=true
if [[ ${2:-} == --sin-subir ]]; then SUBIR=false; fi

if [[ $LOTE == --full ]]; then
  if $SUBIR; then
    echo ">> Catálogos xlsx -> CSV -> landing (fecha_ingesta=$FECHA)"
    LAKEHOUSE_BUCKET=$BUCKET FECHA_INGESTA=$FECHA \
      uv run -q --no-project --with openpyxl --with boto3 python scripts/upload_catalogos.py
  fi
  ENTRADA=$(jq -n --arg fecha "$FECHA" --arg neon "$NEON" --arg catalogos "$CATALOGOS" '{
    lote: "full_inicial", fecha_ingesta: $fecha, full: true,
    cargas_bronze: [
      {fuente: "neon",  lote: "full_inicial",      entidades: $neon},
      {fuente: "drive", lote: "catalogos_inicial", entidades: $catalogos}
    ],
    lotes_silver: "full_inicial,catalogos_inicial"
  }')
else
  if $SUBIR; then
    echo ">> $LOTE -> landing (fecha_ingesta=$FECHA)"
    LAKEHOUSE_BUCKET=$BUCKET FECHA_INGESTA=$FECHA \
      uv run -q --no-project --with boto3 python scripts/upload_lotes.py --lotes "$LOTE"
  fi
  # Entidades que el lote trae: las carpetas landing/<entidad>/fuente=<lote>/fecha_ingesta=<fecha>/
  ENTIDADES=$(aws s3 ls "s3://$BUCKET/landing/" | awk '{print $2}' | tr -d / | while read -r entidad; do
    if aws s3 ls "s3://$BUCKET/landing/$entidad/fuente=$LOTE/fecha_ingesta=$FECHA/" >/dev/null 2>&1; then
      echo "$entidad"
    fi
  done | paste -sd,)
  [[ -n $ENTIDADES ]] || { echo "No hay nada de $LOTE en landing con fecha_ingesta=$FECHA" >&2; exit 1; }
  ENTRADA=$(jq -n --arg lote "$LOTE" --arg fecha "$FECHA" --arg entidades "$ENTIDADES" '{
    lote: $lote, fecha_ingesta: $fecha, full: false,
    cargas_bronze: [{fuente: $lote, lote: $lote, entidades: $entidades}],
    lotes_silver: ("catalogos_inicial," + $lote)
  }')
fi

echo ">> pipeline_retail con la entrada:"
jq . <<<"$ENTRADA"
EJECUCION=$(aws stepfunctions start-execution --state-machine-arn "$MAQUINA" \
  --name "${LOTE#--}-$(date +%Y%m%d-%H%M%S)" --input "$ENTRADA" --query executionArn --output text)
echo "   $EJECUCION"

while :; do
  ESTADO=$(aws stepfunctions describe-execution --execution-arn "$EJECUCION" --query status --output text)
  [[ $ESTADO != RUNNING ]] && break
  PASO=$(aws stepfunctions get-execution-history --execution-arn "$EJECUCION" --reverse-order --max-results 20 \
    --query 'events[?stateEnteredEventDetails]|[0].stateEnteredEventDetails.name' --output text)
  echo "   $(date +%T) en $PASO"
  sleep 60
done
echo ">> $ESTADO"
aws dynamodb get-item --table-name "$($TF output -raw etl_control_table)" \
  --key "{\"lote\":{\"S\":\"$(jq -r .lote <<<"$ENTRADA")\"}}" --output json | jq '.Item'
[[ $ESTADO == SUCCEEDED ]]
