# Pipeline CI/CD del microservicio Pedidos360 (Evaluaciones Parciales 2 y 3)

> **EP3:** la observabilidad está en [`OBSERVABILIDAD.md`](OBSERVABILIDAD.md) y las políticas de
> cumplimiento y la demostración de bloqueo en [`CUMPLIMIENTO.md`](CUMPLIMIENTO.md).

Workflow: [`.github/workflows/cicd-backend.yml`](../.github/workflows/cicd-backend.yml)

## Flujo

```
 push / PR
    │
    ▼
 ┌────────┐   ┌─────────┐   ┌─────────────┐   ┌────────────┐   ┌────────────────┐
 │  test  │──►│  sonar  │──►│ build-image │──►│ scan-image │──►│ deploy-staging │
 │ JUnit  │   │ quality │   │   Docker    │   │   Trivy    │   │ Docker Compose │
 │ Jacoco │   │  gate   │   │ tag = SHA   │   │ HIGH/CRIT  │   │ + smoke tests  │
 └────────┘   └─────────┘   └─────────────┘   └────────────┘   │ + push a GHCR  │
      │                                                         └────────────────┘
      ├──► secretos (gitleaks): puerta adicional antes de build-image
      ├──► auditoria (cumplimiento, EP3): puerta adicional antes de build-image
      └──► validar-k8s (kubeconform) ──┐
                                        ├──► deploy-staging ──► release-produccion (main + aprobación)
 build-image ──► scan-image ──► k8s-kind ┘     (Compose + smoke)   (GHCR v<run>/SHA + GitHub Release)
                                (+ Prometheus/Grafana)  (+ Prometheus/Grafana/Loki)

 metricas-ci (siempre, EP3): tablero del run + ci-metrics.prom para Grafana
```

Cada etapa usa `needs`, por lo que **una falla bloquea todo lo posterior**.

| Etapa | Qué hace | Cuándo bloquea | Indicador |
|-------|----------|----------------|-----------|
| `test` | `mvn verify`: 13 pruebas (JUnit 5, MockMvc, Spring Security Test y Testcontainers con PostgreSQL real) y reporte Jacoco | Una prueba falla o la cobertura de líneas es < 80 % (`coverage.minimum` en `pom.xml`) | IE2 |
| `dependency-review` | En PRs revisa las dependencias nuevas/cambiadas (requiere *Dependency graph* activo en el repo) | Una dependencia nueva tiene vulnerabilidad HIGH o superior | IE3 |
| `sonar` | Levanta SonarQube Community como contenedor efímero en el runner (sin cuenta, sin costo, sin secretos) y analiza con `sonar.qualitygate.wait=true` | El quality gate falla | IE3 |
| `secretos` | gitleaks revisa todo el historial buscando credenciales | Encuentra una credencial | IE3 |
| `auditoria` (EP3) | `scripts/auditoria_cumplimiento.py`: políticas CIS, Pod Security Standards, OWASP, OpenSSF e ISO 27001 sobre Dockerfiles, manifiestos, configuración y workflows | Un control **crítico** no se cumple | EP3 IE5/IE6 |
| `build-image` | Construye las imágenes de backend y frontend (multi-stage); las etiqueta con el SHA del commit | El build falla | IE1 |
| `scan-image` | Trivy escanea ambas imágenes | Hay vulnerabilidades HIGH/CRITICAL con corrección disponible | IE3 |
| `deploy-staging` | `docker compose up --wait` (db + backend + frontend **+ Prometheus, Grafana, Loki, Alloy, Pushgateway**) con las imágenes construidas, smoke tests, verificación del commit, medición del tiempo de despliegue y verificación del monitoreo | Compose no queda saludable, un smoke test falla, el commit no coincide o el monitoreo no recibe métricas/logs | IE4 · EP3 IE1/IE2 |
| `release-produccion` | Solo en `main`, con aprobación del entorno `production`: publica imágenes en GHCR (`<SHA>`, `v<run>`, `latest`) y crea un GitHub Release con el commit | Falla el login/push o el revisor rechaza | IE4 |
| `validar-k8s` | kubeconform valida el esquema de `k8s/` | Un manifiesto es inválido (bloquea `deploy-staging`) | IE5 |
| `k8s-kind` | Crea un cluster Kubernetes efímero (kind), instala **metrics-server y kube-prometheus-stack**, carga alertas y dashboard, despliega Postgres + backend + frontend, espera `rollout status`, verifica `/info`, el commit y que Prometheus reciba métricas de las réplicas | Un pod no queda listo, el smoke test falla o el monitoreo no funciona (bloquea `deploy-staging`) | IE5 · EP3 IE2 |
| `metricas-ci` (EP3) | Se ejecuta siempre: tablero del run (cobertura, pruebas, cumplimiento, tiempos de despliegue, estado de cada etapa) y artefacto `metricas-ci` | — | EP3 IE3 |

Además **Dependabot** (`.github/dependabot.yml`) revisa semanalmente Maven, npm, Docker y GitHub Actions y abre PRs hacia `develop`.

## Contenedores (IE1)

`backend/Dockerfile` y `frontend/Dockerfile` (nginx sin privilegios) son multi-stage. El del backend: compila con `maven:3.9-eclipse-temurin-21` y ejecuta con `eclipse-temurin:21-jre`. Incluye:

- Usuario no root (`USER app`).
- `HEALTHCHECK` sobre `/actuator/health`.
- `JAVA_TOOL_OPTIONS=-XX:MaxRAMPercentage=75` para que la JVM respete el límite de memoria del contenedor.
- Etiquetas OCI `revision` y `version` inyectadas por el pipeline.

## Seguridad y escalabilidad (IE3)

- Quality gate de Sonar y Trivy bloquean el avance (no solo alertan).
- Permisos mínimos del `GITHUB_TOKEN` (`contents: read`; `packages: write` solo donde se publica).
- Sonar no necesita secretos, por lo que también corre en PRs de Dependabot y de forks.
- Todas las `uses:` de terceros están fijadas por SHA de commit.
- gitleaks bloquea credenciales en el historial; el Secret de Kubernetes se crea fuera del repositorio.
- Contenedor sin privilegios (UID 10001); en Kubernetes `runAsNonRoot`, `allowPrivilegeEscalation: false` y `capabilities.drop: ALL`.
- Escalabilidad: límites de CPU/memoria en Compose y Kubernetes, `HorizontalPodAutoscaler` (2–5 réplicas al 70 % de CPU; requiere metrics-server en el cluster), `RollingUpdate` sin caída y `PodDisruptionBudget`.

## Orquestación (IE5)

- **Docker Compose** (`docker-compose.yml`): backend + PostgreSQL con healthchecks, `depends_on: service_healthy`, red dedicada, volumen y límites de recursos. Es el entorno que despliega el pipeline.
- **Kubernetes** (`k8s/`): Deployments de backend y frontend, Services, Ingress, HPA, PDB y StatefulSet de PostgreSQL. El Secret `db-credentials` no se versiona. El job `k8s-kind` lo prueba en cada run. Para probar localmente (minikube/kind/Docker Desktop):

```bash
kubectl create namespace pedidos360
kubectl -n pedidos360 create secret generic db-credentials --from-literal=username=pedidos --from-literal=password=<clave>
kubectl apply -f k8s/postgres.yaml -f k8s/backend.yaml -f k8s/frontend.yaml
kubectl -n pedidos360 get pods,hpa
```

## Trazabilidad (IE4)

Se puede seguir un cambio de punta a punta:

1. **Commit / PR** (GitFlow + Conventional Commits, ver `CONTRIBUTING.md`) →
2. **Run de Actions** (ligado al SHA) →
3. **Imagen** `ghcr.io/<owner>/pedidos360-backend:<SHA>` con la etiqueta OCI `org.opencontainers.image.revision=<SHA>` →
4. **Despliegue**: el job verifica que el commit de la imagen sea el que se ejecuta y deja un resumen (commit, rama, imagen, autor, run) en la pestaña *Summary* →
5. **Servicio en ejecución**: `GET /info` informa nombre, versión y **commit** (`GIT_SHA`), y el smoke test verifica que coincida con el commit del run.

## Calidad

- Pruebas: 401 sin token, 403 sin scope, 200/201 con scope correcto, `/info` público y carga del contexto con H2.
- Cobertura mínima exigida y reporte Jacoco publicado como artefacto de cada run.
- Protección de ramas recomendada para `main`: exigir que pasen `test`, `sonar`, `build-image` y `scan-image` antes de mergear.

## Configuración necesaria (una sola vez)

1. No se requiere cuenta ni token de Sonar: el pipeline levanta su propio SonarQube. (Alternativa: si prefieren SonarCloud, que es gratis para repos públicos, reemplazar el job `sonar`.)
2. (Opcional) secret `STAGING_DB_PASSWORD`; sin él se usa un valor de ejemplo solo válido en el runner efímero.
3. *Settings → Actions → General → Workflow permissions*: permitir lectura y escritura para publicar en GHCR.
4. *Settings → Branches*: regla de protección en `main` que exija los checks `Pruebas unitarias y cobertura`, `Analisis de codigo (SonarQube)`, `Escaneo de secretos (gitleaks)`, `Auditoria de cumplimiento`, `Escaneo de seguridad (Trivy)`, `Validar manifiestos Kubernetes` y `Probar en Kubernetes (kind)`. Se puede aplicar con `bash scripts/proteger-rama-main.sh` (ver `docs/CUMPLIMIENTO.md`).
5. *Settings → Environments*: crear `staging` y `production`; en `production` agregar *Required reviewers* (aprobación manual antes del release).


## Declaración de uso de Inteligencia Artificial

**Herramienta utilizada:** Claude Code (Anthropic, modelo Claude Sonnet 5.5), agente de programación
con plugins de revisión (Octopus).

**Para qué se usó:**
- Generar el borrador inicial del workflow de GitHub Actions (`cicd-backend.yml`), el Dockerfile
  del backend y del frontend, `docker-compose.yml` y los manifiestos de Kubernetes (`k8s/`).
- Redactar las pruebas unitarias y de integración del backend (JUnit, MockMvc, Testcontainers).
- Revisión de seguridad y de código del pipeline con agentes de revisión, que detectaron
  problemas como probes sin acceso público y una versión comprometida de `trivy-action`.
- Redactar la documentación técnica (`docs/PIPELINE.md` y la sección de CI/CD del README).

**Cómo se validó:**
- Ejecuté las pruebas y la verificación de cobertura (`mvn verify`) en mi equipo.
- Levanté el stack con Docker Compose y desplegué los manifiestos en un cluster kind local.
- Probé SonarQube en mi Docker y revisé el resultado del quality gate.
- Revisé cada archivo generado y los cambios fueron aceptados o corregidos por mí.

**Lo que NO se hizo con IA:**
- Las decisiones de arquitectura del microservicio original (EP1) son propias del equipo.

### Evaluación Final Transversal

**Herramienta utilizada:** Claude (Anthropic, modelo Claude Opus 5.5), asistente con acceso a la carpeta del proyecto.

**Para qué se usó:**
- Generar el borrador de la etapa `test` del Dockerfile, el job de publicación en Docker Hub,
  la instalación y verificación de Istio y Kiali, las reglas de la malla (`k8s/istio/`), las pruebas de
  aceptación (`scripts/pruebas_aceptacion.sh`), la configuración del entorno `production`
  (`scripts/configurar-entorno-produccion.sh`), la publicación de métricas en CloudWatch y
  `terraform/cloudwatch.tf`.
- Redactar el borrador técnico de `docs/DESPLIEGUE.md`.

**Cómo se validó:**
- Todo se integró con el flujo GitFlow mediante Pull Requests y se ejecutó en el pipeline real de GitHub Actions:
  `feature/eft-despliegue-seguro` (#1) y `fix/pruebas-aceptacion-sigpipe` (#2) hacia `develop`, release
  `develop` → `main` (#3), `hotfix/verificacion-mtls-istio` (#4) hacia `main` y back-merge `main` → `develop` (#5).
- Se corrigieron los problemas que aparecieron al ejecutarlo:
  - Trivy bloqueó la imagen del frontend por paquetes de Alpine sin parchar: la caché de Docker del pipeline
    reutilizaba una capa antigua de `apk upgrade`; se hizo que esa capa dependa del commit.
  - La prueba de aceptación PA-07 daba un falso negativo por SIGPIPE (`curl | grep -q` con `pipefail`).
  - En `main`, la verificación de Istio leía las métricas antes de que llegara el tráfico cifrado (condición de
    carrera); se corrigió con un hotfix.
  - La publicación en GHCR fue rechazada porque los paquetes pertenecían al repositorio anterior; se dio acceso
    de escritura al repositorio actual.
  - Terraform falló al crear RDS porque AWS ya no ofrece PostgreSQL 16.9; se dejó la versión mayor `16`.
- Se comprobó el flujo completo en `main`: pruebas, SonarQube, gitleaks, auditoría, pruebas dentro del contenedor,
  Trivy, Kubernetes con Istio (mTLS verificado) y Kiali, staging con 11 pruebas de aceptación, publicación en
  Docker Hub, aprobación manual del entorno `production` y creación del release.
- Se creó en AWS el dashboard `pedidos360-devops` de CloudWatch con sus alarmas mediante Terraform.

**Referencia:** Anthropic. (2026). *Claude* [Modelo de lenguaje]. https://claude.ai

### Evaluación Parcial 3

**Herramienta utilizada:** Claude (Anthropic, modelo Claude Opus 5.5), asistente con acceso a la carpeta del proyecto.

**Para qué se usó:**
- Generar el borrador de la configuración de monitoreo: dependencias Micrometer, `docker-compose.monitoring.yml`,
  configuración de Prometheus, alertas, Alloy, Grafana y los dashboards en `monitoring/`.
- Generar los manifiestos de monitoreo de Kubernetes (`k8s/monitoring/`) y los valores de kube-prometheus-stack.
- Generar el script de auditoría `scripts/auditoria_cumplimiento.py`, `scripts/metricas_ci.sh`,
  `scripts/proteger-rama-main.sh` y los cambios del workflow `cicd-backend.yml` (jobs `auditoria`, `metricas-ci`,
  monitoreo en `deploy-staging` y `k8s-kind`, y la simulación de fallas).
- Redactar el borrador técnico de `docs/OBSERVABILIDAD.md` y `docs/CUMPLIMIENTO.md`.

**Cómo se validó:**
- Todo lo generado se ejecutó en el pipeline real de GitHub Actions y se revisaron los resultados de cada job.
- Se corrigieron los problemas que aparecieron al ejecutarlo:
  - gitleaks y GitGuardian detectaron una línea de prueba con forma de token en `docker-compose.monitoring.yml`;
    se eliminó y se reescribió el commit para quitarla también del historial.
  - Trivy bloqueó la imagen del frontend por 6 vulnerabilidades de nginx 1.30.6; se revisó cada CVE contra
    `frontend/nginx.conf` y solo se aceptaron, con justificación y fecha de vencimiento, las que no aplican
    a la configuración (ver `docs/CUMPLIMIENTO.md`).
  - Se adaptó la protección de rama al trabajo individual, ya que GitHub no permite aprobar el propio PR.
- Se comprobó que el pipeline completo termina en verde (run #2) y que se detiene ante fallas con las tres
  simulaciones de la entrada `simular_falla`: calidad (JaCoCo), seguridad (gitleaks) y cumplimiento (auditoría K8S-01).
