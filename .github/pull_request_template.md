## Descripcion

<!-- Que cambia y por que. Referenciar la issue si existe. -->

## Tipo de cambio

- [ ] feat (funcionalidad)
- [ ] fix (correccion)
- [ ] docs / chore / ci

## Lista de cumplimiento (EP3)

- [ ] El pipeline `CI/CD - Backend` paso completo (pruebas, Sonar, gitleaks, auditoria, Trivy, Kubernetes)
- [ ] No se agregan credenciales ni archivos `.env`, `*.tfstate`, `*.tfvars`
- [ ] Si cambia un manifiesto de Kubernetes: mantiene `runAsNonRoot`, limites y probes
- [ ] Si agrega un endpoint: tiene pruebas y aparece en las metricas (`/actuator/prometheus`)
- [ ] Documentacion actualizada (README / docs)
