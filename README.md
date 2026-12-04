# Pedidos360

Sistema FullStack seguro desplegado en AWS, con pipeline CI/CD, observabilidad
(Prometheus, Grafana, Loki) y auditoría de cumplimiento automatizada. Un frontend en **React** se autentica
contra **AWS Cognito** mediante **OAuth2 Authorization Code + PKCE** y consume un
backend **Spring Boot** protegido por un **API Gateway con JWT Authorizer** y
autorización por scopes. El backend corre en **ECS Fargate** y persiste los datos
en **RDS PostgreSQL**.

---

## Arquitectura

```
  Usuario (navegador)
    │
    ▼
  Frontend React ── AWS Amplify (hosting HTTPS)
    │
    │  1) login OAuth2 + PKCE
    ▼
  AWS Cognito ──── Lambda Pre-Token Generation
    │  emite JWT        (grupo del usuario → scope)
    │
    │  2) Authorization: Bearer <access_token>
    ▼
  AWS API Gateway (HTTP API)
    │  valida firma, issuer, audiencia, expiración y scope
    │  401 sin token · 403 sin el scope requerido
    ▼
  Backend Spring Boot (ECS Fargate)  ──►  RDS PostgreSQL
```

La seguridad se aplica en el borde (API Gateway). El backend revalida el token
como segunda capa (defensa en profundidad).

---

## Componentes

| Componente      | Tecnología                | Servicio AWS       | Rol                                          |
|-----------------|---------------------------|--------------------|----------------------------------------------|
| Frontend        | React 18 + Vite 5         | Amplify Hosting    | Interfaz, login OAuth2/PKCE, consumo de API   |
| IDaaS           | —                         | Cognito User Pool  | Autenticación, emisión de tokens JWT          |
| Puente permisos | Node.js 20                | Lambda             | Inyecta scopes en el token según el grupo     |
| API Manager     | —                         | API Gateway (HTTP) | Valida JWT, autoriza por scope, CORS          |
| Backend         | Java 21 + Spring Boot 3.3 | ECS Fargate        | Resource Server, CRUD de productos            |
| Base de datos   | PostgreSQL 16             | RDS                | Persistencia                                  |
| Registro imagen | Docker                    | ECR                | Almacena la imagen del backend                |
| IaC             | Terraform ~5.0            | —                  | Define toda la infraestructura                |

---

## Seguridad: roles y scopes

| Usuario | Grupo    | Scopes                          |
|---------|----------|---------------------------------|
| Admin   | editores | productos/read, productos/write |
| Normal  | lectores | productos/read                  |

Una **Lambda Pre-Token Generation** lee el grupo del usuario e inyecta los scopes
en el access token. El API Gateway autoriza cada ruta según el scope:

| Petición                          | Respuesta                              |
|-----------------------------------|----------------------------------------|
| `GET /productos` sin token        | **401** (no hay credencial)            |
| `GET /productos` con token        | **200** (tiene `productos/read`)       |
| `POST /productos` usuario normal  | **403** (falta `productos/write`)      |
| `POST /productos` admin           | **200/201** (tiene `productos/write`)  |

---

## Estructura del proyecto

```
proyecto/
├── frontend/                     React + Vite
│   └── src/
│       ├── auth.js               OAuth2 + PKCE + manejo de tokens
│       ├── api.js                llamadas al API Gateway
│       └── App.jsx               UI, tabla de productos, lógica de rol
├── backend/                      Spring Boot (Java 21)
│   ├── src/main/java/cl/pedidos360/backend/
│   │   ├── Producto.java             entidad JPA
│   │   ├── ProductoRepository.java   repositorio JPA
│   │   ├── ProductoController.java   endpoints GET/POST /productos
│   │   ├── InfoController.java       endpoint público de metadatos /info
│   │   ├── SecurityConfig.java       Resource Server + validación JWT
│   │   └── DataSeeder.java           productos iniciales
│   ├── Dockerfile                compila con Maven y corre el jar (linux/amd64)
│   └── publicar-ecs.sh           build + push a ECR + redeploy ECS
├── monitoring/                   Observabilidad (EP3)
│   ├── prometheus/               scrape y alertas
│   ├── grafana/                  datasources y dashboards versionados
│   ├── alloy/                    recolector de logs → Loki
│   └── k8s/                      valores de kube-prometheus-stack
├── k8s/                          manifiestos (k8s/monitoring: ServiceMonitor, Pushgateway)
├── scripts/                      auditoría de cumplimiento, métricas CI, protección de rama
├── docs/                         PIPELINE, OBSERVABILIDAD, CUMPLIMIENTO, CONCLUSIONES
├── terraform/                    Infraestructura como código
│   ├── cognito.tf                User Pool, cliente SPA, grupos, resource server
│   ├── lambda.tf                 Lambda Pre-Token Generation
│   ├── apigateway.tf             HTTP API, JWT Authorizer, rutas con scopes
│   ├── ecs.tf                    ECR, cluster, task definition, servicio Fargate
│   ├── rds.tf                    PostgreSQL
│   └── amplify.tf                hosting del frontend
└── .github/workflows/            pipelines de CI/CD
```

---

## Endpoints de la API

| Método | Ruta          | Scope requerido   | Descripción           |
|--------|---------------|-------------------|-----------------------|
| GET    | `/productos`  | `productos/read`  | Lista los productos   |
| POST   | `/productos`  | `productos/write` | Crea un producto      |
| GET    | `/info`       | público           | Metadatos del servicio |
| GET    | `/actuator/health` | público      | Health check de ECS   |
| GET    | `/actuator/prometheus` | red interna | Métricas para Prometheus (no se publica en API Gateway/Ingress) |

---

## Requisitos previos

- Node.js ≥ 22
- Java 21 + Maven
- Docker Desktop (para construir la imagen del backend)
- Terraform ≥ 1.5
- AWS CLI configurado (región `us-east-1`)

---

## Despliegue

### 1. Infraestructura (Terraform)

```bash
cd terraform
terraform init
terraform apply
```

### 2. Backend (imagen a ECR + ECS)

```bash
cd ../backend
./publicar-ecs.sh
```

Luego se apunta el API Gateway a la IP pública de la task ECS.

### 3. Frontend (build + publicar en Amplify)

```bash
cd ../frontend
npm install
npm run build
```

---

## CI/CD

Workflows de GitHub Actions en `.github/workflows/`:

| Pipeline              | Disparador                          | Qué hace                                  |
|-----------------------|-------------------------------------|-------------------------------------------|
| `ci.yml`              | push a `develop`, PR a `main`       | Compila el frontend                       |
| `frontend-build.yml`  | push a `frontend/**`, PR a `main`   | `npm install` + `npm run build`           |
| `frontend-deploy.yml` | manual                              | build + publicar en Amplify               |
| `backend-deploy.yml`  | manual                              | build imagen + push ECR + redeploy ECS    |
| `cicd-backend.yml`    | push a `main`/`develop`, PR, manual | **Pipeline completo (EP2 + EP3)**: test + Jacoco → SonarQube → gitleaks → auditoría de cumplimiento → imagen Docker → Trivy → Kubernetes (kind) + monitoreo → staging con Compose + monitoreo → métricas del pipeline |

### Pipeline CI/CD del backend (Evaluación Parcial 2)

```
test (JUnit + Jacoco) → sonar (quality gate) → build-image → scan-image (Trivy) → deploy-staging (Compose)
```

Cada etapa bloquea a la siguiente si falla. Detalle completo, trazabilidad, configuración
de secrets y orquestación en [`docs/PIPELINE.md`](docs/PIPELINE.md).

Ejecutar el entorno simulado en local:

```bash
cp .env.example .env      # y cambiar DB_PASSWORD
docker compose up --build
curl http://localhost:8080/info
```

**Calidad:** el build falla si una prueba falla o la cobertura de líneas (Jacoco) baja de
80 %; SonarQube aplica su quality gate y la validación de entrada se prueba con casos inválidos.

**Seguridad:** gitleaks (secretos), Trivy (imágenes, bloquea HIGH/CRITICAL), `dependency-review`
y Dependabot (dependencias), contenedores sin root y acciones fijadas por SHA.

**Trazabilidad:** commit → run de Actions → imagen `pedidos360-*:<SHA>` con la etiqueta OCI
`revision` → `GET /info` (muestra el `commit` en ejecución) → GitHub Release `v<run>` creado en
`main`. El job de despliegue verifica que el commit de las imágenes y del servicio coincidan.

**Orquestación:** Docker Compose (staging simulado) y Kubernetes (`k8s/`: Deployments, Ingress, HPA,
PDB, PostgreSQL), probado en cada run con un cluster kind efímero.
Dependabot revisa dependencias semanalmente (`.github/dependabot.yml`).

Los pipelines de despliegue requieren los secrets `AWS_ACCESS_KEY_ID`,
`AWS_SECRET_ACCESS_KEY` y `AWS_SESSION_TOKEN` en el repositorio.

---

## Evaluación Final Transversal: despliegue seguro y continuo

| Requisito de la EFT | Implementación | Documentación |
|---------------------|----------------|---------------|
| Ramas `main`, `develop`, `feature/*`, `hotfix/*` con PR | GitFlow + protección de `main` | [`CONTRIBUTING.md`](CONTRIBUTING.md) |
| Dockerfile y construcción de imágenes | Multi-stage, no root, healthcheck | [`docs/DESPLIEGUE.md`](docs/DESPLIEGUE.md) §2 |
| Pruebas unitarias dentro del contenedor | Etapa `test` del Dockerfile en el pipeline | [`docs/DESPLIEGUE.md`](docs/DESPLIEGUE.md) §2 |
| Publicación en Docker Hub si las pruebas pasan | Job *Publicar imágenes en Docker Hub* | [`docs/DESPLIEGUE.md`](docs/DESPLIEGUE.md) §2 |
| Disparo en cada push a `develop` y PR a `main` | `on: push` / `pull_request` sin filtros | [`docs/PIPELINE.md`](docs/PIPELINE.md) |
| SonarQube, dependencias y secretos | Sonar, Dependabot, dependency-review, gitleaks, Trivy | [`docs/CUMPLIMIENTO.md`](docs/CUMPLIMIENTO.md) |
| El pipeline se interrumpe ante problemas críticos | Todas las puertas bloquean (`needs`) | [`docs/CUMPLIMIENTO.md`](docs/CUMPLIMIENTO.md) §4 |
| Despliegue continuo en Kubernetes | kind en el pipeline, HPA, PDB, rolling update | [`docs/DESPLIEGUE.md`](docs/DESPLIEGUE.md) §3 |
| Istio para redes y métricas | mTLS, balanceo, reintentos, Kiali | [`docs/DESPLIEGUE.md`](docs/DESPLIEGUE.md) §3 |
| AWS CloudWatch | Métricas del pipeline, ECS y logs + dashboard y alarmas | [`docs/DESPLIEGUE.md`](docs/DESPLIEGUE.md) §6 |
| Pruebas de aceptación antes de producción | `scripts/pruebas_aceptacion.sh` (11 criterios) | [`docs/DESPLIEGUE.md`](docs/DESPLIEGUE.md) §4 |
| Aprobaciones para desplegar | Entorno `production` con revisor requerido | [`docs/DESPLIEGUE.md`](docs/DESPLIEGUE.md) §5 |

---

## Observabilidad y cumplimiento (Evaluación Parcial 3)

| Indicador | Qué se implementó | Documentación |
|-----------|-------------------|---------------|
| IE1 Monitoreo | Métricas (Micrometer + Prometheus), logs JSON (Alloy + Loki), correlación por `traceId`, 8 alertas | [`docs/OBSERVABILIDAD.md`](docs/OBSERVABILIDAD.md) |
| IE2 Orquestación + monitoreo | Kubernetes (kind) con kube-prometheus-stack, metrics-server, ServiceMonitor y PrometheusRule instalados y verificados por el pipeline | [`docs/OBSERVABILIDAD.md`](docs/OBSERVABILIDAD.md) §6 |
| IE3 Dashboards | Grafana *Servicio y CI/CD* (cobertura, tiempo de despliegue, CPU/memoria, errores) y *Logs*; tablero en el *Summary* de cada run | [`monitoring/grafana/dashboards/`](monitoring/grafana/dashboards) |
| IE4 Documentación | Integración en el pipeline y decisiones que permite cada señal | [`docs/OBSERVABILIDAD.md`](docs/OBSERVABILIDAD.md) §6-7 |
| IE5 Cumplimiento | SonarQube, auditoría propia (CIS, Pod Security Standards, OWASP, OpenSSF, ISO 27001), branch protection, CODEOWNERS | [`docs/CUMPLIMIENTO.md`](docs/CUMPLIMIENTO.md) |
| IE6 Bloqueo ante fallas | Toda puerta crítica detiene el pipeline; demostración con `simular_falla` | [`docs/CUMPLIMIENTO.md`](docs/CUMPLIMIENTO.md) §4 |

Levantar la app con monitoreo en local:

```bash
cp .env.example .env      # cambiar DB_PASSWORD y GRAFANA_ADMIN_PASSWORD
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml --profile demo up -d --build
# Grafana: http://localhost:3000   Prometheus: http://localhost:9090
```

Conclusiones y reflexiones del equipo: [`docs/CONCLUSIONES.md`](docs/CONCLUSIONES.md).

---

## Persistencia local

Si no se definen las variables de conexión a RDS, el backend usa H2 en memoria
como fallback, lo que permite levantarlo en local sin base de datos externa.

---

## Contribución

El repositorio sigue **GitFlow** y una convención de commits, ramas y revisión.
Ver la guía completa en [`CONTRIBUTING.md`](CONTRIBUTING.md).
