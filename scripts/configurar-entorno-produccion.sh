#!/usr/bin/env bash
# EFT - Politica de seguridad en GitHub: el despliegue a produccion requiere
# una APROBACION humana. Configura el entorno "production" para que:
#   - el job "Publicar release (produccion)" quede en pausa hasta que un revisor apruebe
#   - solo se pueda desplegar desde ramas protegidas (main)
# Requiere GitHub CLI autenticado con permisos de administrador:
#   bash scripts/configurar-entorno-produccion.sh [dueno/repo] [usuario-revisor]
set -euo pipefail
REPO="${1:-bluepoint25/proyecto-dev-ops}"
REVISOR="${2:-bluepoint25}"
ID=$(gh api "users/${REVISOR}" --jq .id)

# prevent_self_review=false: proyecto individual, el autor debe poder aprobar.
# En un equipo se usaria true para que apruebe otra persona.
gh api --method PUT "repos/${REPO}/environments/production" \
  -H "Accept: application/vnd.github+json" --input - <<JSON
{
  "wait_timer": 0,
  "prevent_self_review": false,
  "reviewers": [ { "type": "User", "id": ${ID} } ],
  "deployment_branch_policy": { "protected_branches": true, "custom_branch_policies": false }
}
JSON

echo "Entorno production configurado. Verificacion:"
gh api "repos/${REPO}/environments/production" \
  --jq '{revisores: [.protection_rules[]? | select(.type=="required_reviewers") | .reviewers[].reviewer.login], ramas: .deployment_branch_policy}'
