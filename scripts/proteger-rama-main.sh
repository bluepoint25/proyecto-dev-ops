#!/usr/bin/env bash
# EP3 - IE5: aplica la proteccion de rama en main con la API de GitHub.
# Requiere GitHub CLI autenticado con permisos de administrador del repo:
#   gh auth login
#   bash scripts/proteger-rama-main.sh            (repo por defecto)
#   bash scripts/proteger-rama-main.sh dueno/repo
#
# Reglas:
#  - No se puede hacer push directo a main: solo Pull Request.
#  - Proyecto individual: el PR no exige aprobaciones (GitHub no permite aprobar el
#    propio PR). El control lo hacen los checks obligatorios del pipeline.
#    En un equipo se subiria required_approving_review_count a 1 o mas.
#  - Deben pasar los checks obligatorios del pipeline (nombres de los jobs).
#  - La rama debe estar al dia con main; se prohiben force-push y borrado.
#  - Las reglas tambien aplican a los administradores.
set -euo pipefail
REPO="${1:-bluepoint25/proyecto-dev-ops}"

gh api --method PUT "repos/${REPO}/branches/main/protection" \
  -H "Accept: application/vnd.github+json" \
  --input - <<'JSON'
{
  "required_status_checks": {
    "strict": true,
    "contexts": [
      "Pruebas unitarias y cobertura",
      "Analisis de codigo (SonarQube)",
      "Escaneo de secretos (gitleaks)",
      "Auditoria de cumplimiento",
      "Escaneo de seguridad (Trivy)",
      "Validar manifiestos Kubernetes",
      "Probar en Kubernetes (kind)"
    ]
  },
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "required_approving_review_count": 0,
    "require_code_owner_reviews": false,
    "dismiss_stale_reviews": true
  },
  "restrictions": null,
  "required_linear_history": false,
  "allow_force_pushes": false,
  "allow_deletions": false,
  "required_conversation_resolution": true
}
JSON

echo "Proteccion aplicada. Verificacion:"
gh api "repos/${REPO}/branches/main/protection" \
  --jq '{checks: .required_status_checks.contexts, revisiones: .required_pull_request_reviews.required_approving_review_count, admins: .enforce_admins.enabled}'
