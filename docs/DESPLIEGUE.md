# Despliegue seguro y continuo (Evaluación Final Transversal)

Este documento describe cómo el pipeline lleva la aplicación desde el repositorio hasta
"producción", qué controles debe pasar y cómo se observa en el camino.

---

## 1. Recorrido completo de un cambio

```
feature/* ──PR──► develop ──PR──► main
   │                │               │
   │          push a develop    push a main (tras merge)
   ▼                ▼               ▼
┌──────────────────── CI/CD - Backend (.github/workflows/cicd-backend.yml) ────────────────────┐
│ 1. Pruebas unitarias + cobertura ≥ 80 % (JaCoCo) + prueba de integración con PostgreSQL       │
│ 2. SonarQube (quality gate) · gitleaks (secretos) · auditoría de cumplimiento · Dependabot   │
│ 3. Construcción de imágenes Docker + pruebas unitarias DENTRO del contenedor                 │
│ 4. Trivy: escaneo de vulnerabilidades de las imágenes                                        │
│ 5. Kubernetes (kind) + Istio + Prometheus/Grafana: despliegue y verificación de la malla     │
│ 6. Staging (Docker Compose) + pruebas de aceptación + verificación del monitoreo             │
│ 7. Publicación en Docker Hub (solo push, nunca desde un PR)                                  │
│ 8. Producción: release con APROBACIÓN humana (entorno "production", solo desde main)         │
│ 9. Métricas del pipeline → Grafana (Pushgateway) y AWS CloudWatch                            │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
```

Cada etapa depende de la anterior (`needs`): **si algo falla, nada se publica ni se despliega**.
El pipeline se ejecuta en **cada push a `develop` y `main`** y en **cada Pull Request**.

---

## 2. Contenedores

| Imagen | Dockerfile | Buenas prácticas aplicadas |
|--------|-----------|----------------------------|
| Backend | `backend/Dockerfile` | Multi-stage (Maven compila, solo el JRE llega a la imagen final); usuario no root (UID 10001); `HEALTHCHECK`; límite de memoria de la JVM por porcentaje del contenedor; etiquetas OCI con el commit |
| Frontend | `frontend/Dockerfile` | Multi-stage (Node compila, nginx sirve); nginx sin privilegios en el puerto 8080; cabeceras de seguridad |

**Pruebas dentro del contenedor:** el Dockerfile del backend tiene una etapa `test`. El job
*Construir imágenes Docker* ejecuta `docker build --target test` antes de construir la imagen final,
para comprobar que las pruebas pasan con el mismo JDK y Maven que construyen la imagen.

**Registros de imágenes:**

| Registro | Cuándo | Tags |
|----------|--------|------|
| Docker Hub (`bluepoint27/pedidos360-backend`, `bluepoint27/pedidos360-frontend`) | Cada push a `develop`/`main` que pasa todas las puertas | `<SHA del commit>`, `<rama>`, `latest` (solo `main`) |
| GHCR (`ghcr.io/bluepoint25/...`) | Release a producción | `<SHA>`, `v<run>`, `latest` |

El token de Docker Hub es un **secret** de GitHub (`DOCKERHUB_TOKEN`): nunca aparece en el código ni en los logs.

---

## 3. Orquestación y malla de servicios (Kubernetes + Istio)

**Kubernetes** (`k8s/`):

| Parámetro | Valor | Para qué |
|-----------|-------|----------|
| Réplicas del backend | 2 (mínimo) | Disponibilidad: si un pod cae, el otro atiende |
| HPA | 2 a 5 réplicas, CPU 70 % | Escalabilidad automática según la carga |
| `RollingUpdate` `maxUnavailable: 0` | — | Actualizaciones sin caída del servicio |
| PodDisruptionBudget | `minAvailable: 1` | Siempre queda al menos un pod durante mantenciones |
| Probes | readiness / liveness | Solo recibe tráfico un pod sano; uno colgado se reinicia |
| `requests` / `limits` | CPU y memoria por contenedor | Reparto justo de recursos del nodo |
| `securityContext` | no root, sin escalar privilegios, `drop: ALL` | Seguridad (ver `docs/CUMPLIMIENTO.md`) |

**Istio** (`istio/istio-config.yaml`, `k8s/istio/malla-pedidos360.yaml`): cada pod recibe un proxy
(sidecar) que intercepta su tráfico. Eso permite, sin cambiar el código:

| Función | Recurso | Detalle |
|---------|---------|---------|
| Cifrado y autenticación entre servicios | `PeerAuthentication` | mTLS automático entre pods; la **base de datos solo acepta mTLS** (`STRICT`) |
| Balanceo de carga | `DestinationRule` | `LEAST_REQUEST`: cada petición va a la réplica menos ocupada |
| Resiliencia | `DestinationRule` | Límite de conexiones y *outlier detection*: una réplica con 5 errores 5xx seguidos sale de rotación 30 s |
| Tiempos y reintentos | `VirtualService` | Timeout de 5 s y hasta 3 reintentos ante 5xx o fallas de conexión |
| Métricas de red | Prometheus de Istio | `istio_requests_total`: peticiones, códigos, latencia y si viajaron con mTLS |
| Logging de tráfico | `accessLogFile` | Cada petición queda en el log del sidecar (artefacto `logs-kubernetes`) |
| Visualización | Kiali | Grafo de servicios con tráfico, errores y candados de mTLS |

El job *Probar en Kubernetes (kind)* instala Istio y Kiali, despliega la app, genera tráfico **dentro
de la malla** y verifica: sidecar en cada pod, `istioctl analyze` sin errores, peticiones registradas
por Istio, peticiones cifradas con mTLS y Kiali disponible.

Para verlo localmente (con el cluster levantado):

```bash
istioctl dashboard kiali          # o: kubectl -n istio-system port-forward svc/kiali 20001:20001
```

---

## 4. Pruebas de aceptación (antes de producción)

`scripts/pruebas_aceptacion.sh` se ejecuta en *Desplegar en staging* contra el sistema desplegado.
Si un criterio falla, el job falla y **la release a producción no se ejecuta**.

| ID | Criterio |
|----|----------|
| PA-01 | El backend reporta estado `UP` |
| PA-02 | La versión desplegada corresponde al commit probado |
| PA-03 / PA-04 | Listar y crear productos sin token es rechazado (401) |
| PA-05 | Un token falso es rechazado |
| PA-06 | `/actuator/env` no está expuesto |
| PA-07 | El backend expone métricas de Prometheus |
| PA-08 | `/info` responde en menos de 1 s |
| PA-09 / PA-10 | El frontend carga y sus rutas internas no dan 404 |
| PA-11 | El frontend envía cabeceras de seguridad |

---

## 5. Aprobación para producción

El job *Publicar release (producción)* usa el entorno `production` de GitHub, configurado con
`scripts/configurar-entorno-produccion.sh`:

- **Revisor requerido:** el job queda en pausa (*Waiting for review*) hasta que un revisor lo aprueba en GitHub.
- **Solo ramas protegidas:** únicamente `main` puede desplegar a producción.
- Proyecto individual: el autor puede aprobar (`prevent_self_review: false`); en un equipo se activaría para que apruebe otra persona.

Junto con la protección de `main` (PR obligatorio + 7 checks), ningún cambio llega a producción sin
pasar las pruebas y sin una aprobación explícita.

---

## 6. Métricas en AWS CloudWatch

| Origen | Métricas | Cómo llegan |
|--------|----------|-------------|
| Pipeline CI/CD | `Cobertura`, `PruebasFallidas`, `ViolacionesCumplimiento`, `DuracionDespliegueCompose`, `DuracionDespliegueKubernetes`, `LeadTime`, `PipelineExitoso` (namespace `Pedidos360/CICD`, dimensión `Rama`) | Job *Métricas del pipeline* → `aws cloudwatch put-metric-data` |
| Servicio en ECS | `CPUUtilization`, `MemoryUtilization` (`AWS/ECS`) | Automático |
| Logs del backend | `ErroresBackend` (`Pedidos360/Logs`) | Filtro de métricas sobre el log group `/ecs/pedidos360-backend` |

`terraform/cloudwatch.tf` crea el dashboard **`pedidos360-devops`** y 4 alarmas (CPU alta, errores en
logs, cobertura bajo 80 %, pipeline detenido):

```bash
cd terraform
terraform apply      # output: cloudwatch_dashboard_url
```

Credenciales: se usan las de AWS Academy como secrets `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`,
`AWS_SESSION_TOKEN`. **Vencen cada ~4 horas**: hay que actualizarlas antes de una demostración
(`gh secret set AWS_SESSION_TOKEN`, etc.). Si no están o vencieron, el pipeline avisa y continúa.
