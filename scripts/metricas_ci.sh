#!/usr/bin/env bash
# EP3 - IE3: escribe las metricas del pipeline CI/CD en formato de texto de
# Prometheus. El archivo se envia al Pushgateway (Grafana lo muestra en el
# dashboard "Pedidos360 - Servicio y CI/CD") y se publica como artefacto.
#
# Uso: COVERAGE=0.87 TESTS_TOTAL=15 ... bash scripts/metricas_ci.sh salida.prom
# Variables (vacias = no se escribe esa metrica):
#   COVERAGE, TESTS_TOTAL, TESTS_FAILED, VIOLACIONES, ADVERTENCIAS,
#   DEPLOY_COMPOSE_SECONDS, DEPLOY_K8S_SECONDS, LEAD_TIME_SECONDS, SUCCESS
set -euo pipefail
OUT="${1:-ci-metrics.prom}"
: > "$OUT"

metrica() {  # nombre "descripcion" valor
  [ -n "${3:-}" ] || return 0
  printf '# HELP %s %s\n# TYPE %s gauge\n%s %s\n' "$1" "$2" "$1" "$1" "$3" >> "$OUT"
}

metrica pipeline_coverage_ratio "Cobertura de lineas (JaCoCo), 0 a 1" "${COVERAGE:-}"
metrica pipeline_tests_total "Pruebas ejecutadas" "${TESTS_TOTAL:-}"
metrica pipeline_tests_failed "Pruebas fallidas o con error" "${TESTS_FAILED:-}"
metrica pipeline_compliance_violations "Controles criticos de cumplimiento no cumplidos" "${VIOLACIONES:-}"
metrica pipeline_compliance_warnings "Advertencias de cumplimiento" "${ADVERTENCIAS:-}"
metrica pipeline_lead_time_seconds "Segundos desde el commit hasta el fin del despliegue en staging" "${LEAD_TIME_SECONDS:-}"
metrica pipeline_success "1 si todas las puertas del pipeline pasaron" "${SUCCESS:-}"
metrica pipeline_last_run_timestamp_seconds "Momento del ultimo run (epoch)" "$(date +%s)"

if [ -n "${DEPLOY_COMPOSE_SECONDS:-}${DEPLOY_K8S_SECONDS:-}" ]; then
  printf '# HELP pipeline_deploy_duration_seconds Duracion del despliegue hasta quedar saludable\n# TYPE pipeline_deploy_duration_seconds gauge\n' >> "$OUT"
  [ -z "${DEPLOY_COMPOSE_SECONDS:-}" ] || echo "pipeline_deploy_duration_seconds{entorno=\"compose\"} ${DEPLOY_COMPOSE_SECONDS}" >> "$OUT"
  [ -z "${DEPLOY_K8S_SECONDS:-}" ] || echo "pipeline_deploy_duration_seconds{entorno=\"kubernetes\"} ${DEPLOY_K8S_SECONDS}" >> "$OUT"
fi

SHA="${GITHUB_SHA:-local}"
printf '# HELP pipeline_info Trazabilidad del run (valor siempre 1)\n# TYPE pipeline_info gauge\npipeline_info{commit="%s",rama="%s",run="%s"} 1\n' \
  "${SHA:0:7}" "${GITHUB_REF_NAME:-local}" "${GITHUB_RUN_NUMBER:-0}" >> "$OUT"

echo "Metricas escritas en $OUT:"
grep -v '^#' "$OUT"
