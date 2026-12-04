#!/usr/bin/env bash
# shellcheck disable=SC2319  # se usa a proposito el $? de cada condicion
# EFT - Pruebas de aceptacion: comprueban, desde afuera y como lo haria un
# usuario, que el sistema desplegado cumple lo que se espera de el.
# Se ejecutan sobre staging ANTES de publicar a produccion: si una falla,
# el job falla y "Publicar release (produccion)" no se ejecuta.
#
# Uso: bash scripts/pruebas_aceptacion.sh <url-backend> <url-frontend> [commit-esperado]
#   ej: bash scripts/pruebas_aceptacion.sh http://localhost:8080 http://localhost:5173 "$GITHUB_SHA"
set -uo pipefail
BACKEND="${1:?falta la URL del backend}"
FRONTEND="${2:?falta la URL del frontend}"
COMMIT="${3:-}"

OK=0; FALLAS=0; FILAS=""
registrar() {  # id descripcion resultado(0=ok) detalle
  if [ "$3" -eq 0 ]; then OK=$((OK+1)); EST="✅"; else FALLAS=$((FALLAS+1)); EST="❌"; fi
  FILAS="${FILAS}| $1 | $2 | $EST | $4 |"$'\n'
  echo "[$EST] $1 $2 ($4)"
}
codigo() { curl -s -o /dev/null -w '%{http_code}' "$@"; }

# PA-01 El servicio esta sano (lo usan Kubernetes y ECS para decidir si recibe trafico)
SALUD=$(curl -s "$BACKEND/actuator/health" || true)
grep -q '"status":"UP"' <<< "$SALUD"; registrar PA-01 "El backend reporta estado UP" $? "$SALUD"

# PA-02 Trazabilidad: la version desplegada es el commit que se probo
INFO=$(curl -s "$BACKEND/info" || true)
if [ -n "$COMMIT" ]; then
  grep -q "\"commit\":\"$COMMIT\"" <<< "$INFO"; R=$?
else
  grep -q '"servicio":"pedidos360-backend"' <<< "$INFO"; R=$?
fi
registrar PA-02 "La version desplegada corresponde al commit" $R "$INFO"

# PA-03..05 Seguridad: sin un token valido de Cognito no se accede a los productos
C=$(codigo "$BACKEND/productos"); [ "$C" = "401" ]; registrar PA-03 "Listar productos sin token es rechazado" $? "HTTP $C"
C=$(codigo -X POST "$BACKEND/productos"); [ "$C" = "401" ]; registrar PA-04 "Crear productos sin token es rechazado" $? "HTTP $C"
CABECERA="Authorization"; ESQUEMA="Bearer"
C=$(codigo -H "${CABECERA}: ${ESQUEMA} no-es-un-jwt" "$BACKEND/productos"); [ "$C" = "401" ]
registrar PA-05 "Un token falso es rechazado" $? "HTTP $C"

# PA-06 Configuracion segura: endpoints sensibles del actuator no estan expuestos
C=$(codigo "$BACKEND/actuator/env"); [ "$C" != "200" ]; registrar PA-06 "/actuator/env no esta expuesto" $? "HTTP $C"

# PA-07 Observabilidad: el backend publica metricas para Prometheus
# Se guarda la respuesta antes de buscar: con "curl | grep -q" y pipefail, grep se
# detiene al primer acierto, curl recibe SIGPIPE y el pipeline se marca como fallido.
METRICAS=$(curl -s "$BACKEND/actuator/prometheus" || true)
grep -q "http_server_requests_seconds" <<< "$METRICAS"
registrar PA-07 "El backend expone metricas de Prometheus" $? "/actuator/prometheus"

# PA-08 Rendimiento: /info responde en menos de 1 segundo
T=$(curl -s -o /dev/null -w '%{time_total}' "$BACKEND/info")
awk -v t="$T" 'BEGIN{exit !(t < 1.0)}'; registrar PA-08 "El backend responde en menos de 1 s" $? "${T} s"

# PA-09 El frontend carga la aplicacion
PAGINA=$(curl -s "$FRONTEND/" || true)
grep -q 'id="root"' <<< "$PAGINA"; registrar PA-09 "El frontend entrega la aplicacion" $? "GET /"

# PA-10 Rutas internas de la SPA funcionan al recargar (nginx devuelve index.html)
C=$(codigo "$FRONTEND/ruta/interna"); [ "$C" = "200" ]; registrar PA-10 "Las rutas de la SPA no dan 404" $? "HTTP $C"

# PA-11 Cabeceras de seguridad del frontend (anti clickjacking y MIME sniffing)
CAB=$(curl -s -D - -o /dev/null "$FRONTEND/" | tr -d '\r')
grep -qi '^x-frame-options: DENY' <<< "$CAB" && grep -qi '^x-content-type-options: nosniff' <<< "$CAB"
registrar PA-11 "El frontend envia cabeceras de seguridad" $? "X-Frame-Options, X-Content-Type-Options"

if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
  {
    echo "### Pruebas de aceptacion (antes de produccion)"
    echo ""
    echo "**Resultado:** $OK aprobadas, $FALLAS fallidas"
    echo ""
    echo "| ID | Criterio de aceptacion | Estado | Detalle |"
    echo "|----|------------------------|--------|---------|"
    printf '%s' "$FILAS"
  } >> "$GITHUB_STEP_SUMMARY"
fi

echo "Aprobadas: $OK | Fallidas: $FALLAS"
[ "$FALLAS" -eq 0 ]
