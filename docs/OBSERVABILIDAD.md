# Observabilidad del microservicio Pedidos360 (Evaluación Parcial 3)

Este documento explica **cómo se monitorea el sistema**, **cómo se integra en el pipeline CI/CD**
y **qué decisiones técnicas permite tomar** cada señal. Cubre los indicadores IE1, IE2, IE3 e IE4.

---

## 1. Las tres señales de observabilidad

| Señal | Pregunta que responde | Herramienta | Dónde se ve |
|-------|----------------------|-------------|-------------|
| **Métricas** | ¿Cuánto? ¿Qué tan rápido? ¿Cuántos errores? | Micrometer → **Prometheus** | Grafana, `http://localhost:9090` |
| **Logs** | ¿Qué pasó exactamente? | Logs JSON (ECS) → **Alloy** → **Loki** | Grafana → dashboard *Pedidos360 - Logs* |
| **Trazas (correlación)** | ¿Qué líneas de log pertenecen a la misma petición? | Micrometer Tracing (`traceId`/`spanId` en cada log) | Filtro `traceId` del dashboard de logs |

Además, el **pipeline** publica sus propias métricas (cobertura, tiempo de despliegue, cumplimiento)
en el **Pushgateway**, para verlas en el mismo dashboard que las métricas del servicio.

---

## 2. Arquitectura

```
                          ┌───────────────────────── Pipeline CI/CD (GitHub Actions) ─────────────────────────┐
                          │ test (JaCoCo) ─ auditoria ─ ... ─ deploy-staging / k8s-kind ─ metricas-ci           │
                          │      cobertura, pruebas, violaciones, tiempo de despliegue, lead time               │
                          └───────────────────────────────┬───────────────────────────────────────────────────┘
                                                          │ curl --data-binary (ci-metrics.prom)
                                                          ▼
 ┌──────────────┐  /actuator/prometheus   ┌────────────┐  scrape  ┌──────────────┐
 │  backend     │◄────────────────────────│ Prometheus │─────────►│ Pushgateway  │
 │ Spring Boot  │      cada 15 s          │  + alertas │          └──────────────┘
 │ (Micrometer) │                         └─────┬──────┘
 └──────┬───────┘                               │ PromQL
        │ stdout (JSON ECS + traceId)           ▼
        ▼                                 ┌────────────┐
 ┌──────────────┐  push    ┌────────┐     │  Grafana   │  dashboards versionados en
 │    Alloy     │─────────►│  Loki  │────►│            │  monitoring/grafana/dashboards
 └──────────────┘          └────────┘LogQL└────────────┘
```

En **Kubernetes** el mismo diseño se instala con el chart **kube-prometheus-stack**
(Prometheus Operator, Prometheus, Grafana, kube-state-metrics, node-exporter) y
**metrics-server**. Ahí, además, se obtienen CPU y memoria **por pod** (cAdvisor) y el
estado de las réplicas y del HPA (kube-state-metrics). En el cluster los logs de los pods
se guardan como artefacto del run (`logs-kubernetes`); Loki se usa en el entorno Compose.

---

## 3. Qué expone el backend (IE1)

Cambios en el microservicio:

| Archivo | Cambio |
|---------|--------|
| `backend/pom.xml` | `micrometer-registry-prometheus` y `micrometer-tracing-bridge-otel` |
| `application.properties` | expone solo `health,prometheus`; etiqueta `application`; histograma de latencia; muestreo de trazas 100 % |
| `SecurityConfig.java` | `/actuator/prometheus` público **solo en la red interna** (ni API Gateway ni Ingress enrutan `/actuator`) |
| `BackendApplicationTests.java` | prueba que `/actuator/prometheus` responde y que `env`/`heapdump` **no** están expuestos |

Métricas principales:

| Métrica | Qué mide |
|---------|----------|
| `up{job="pedidos360-backend"}` | Disponibilidad: 1 si Prometheus puede leer al backend |
| `http_server_requests_seconds_count{status, uri}` | Peticiones por código HTTP y endpoint (uso y errores) |
| `http_server_requests_seconds_bucket` | Latencia (para el percentil 95) |
| `logback_events_total{level="error"}` | Errores registrados en los logs |
| `process_cpu_usage`, `jvm_memory_used_bytes` | CPU y memoria del proceso Java |
| `hikaricp_connections_active` | Conexiones abiertas a PostgreSQL |
| `container_cpu_usage_seconds_total`, `container_memory_working_set_bytes` | CPU/memoria por pod (solo Kubernetes) |

Los logs se emiten en **JSON formato ECS** cuando existe la variable
`LOGGING_STRUCTURED_FORMAT_CONSOLE=ecs` (activada en Compose y en Kubernetes). Cada línea trae
nivel, logger, mensaje, `traceId` y `spanId`.

---

## 4. Alertas

Archivo único: [`monitoring/prometheus/alertas.yml`](../monitoring/prometheus/alertas.yml).
Compose lo carga directo; en Kubernetes el pipeline lo convierte en un `PrometheusRule`.

| Alerta | Condición | Severidad |
|--------|-----------|-----------|
| `BackendCaido` | `up == 0` por 1 min | critical |
| `TasaDeErrores5xxAlta` | más de 5 % de respuestas 5xx por 5 min | critical |
| `LatenciaP95Alta` | p95 > 1 s por 5 min | warning |
| `CpuAlta` | CPU del proceso > 85 % por 10 min | warning |
| `MemoriaHeapAlta` | heap > 90 % por 10 min | warning |
| `ErroresEnLogs` | más de 10 logs ERROR en 5 min | warning |
| `CoberturaBajoElMinimo` | cobertura del último pipeline < 80 % | warning |
| `ViolacionesDeCumplimiento` | el último pipeline tiene controles críticos fallidos | critical |

---

## 5. Dashboards (IE3)

Versionados como código en `monitoring/grafana/dashboards/` y cargados automáticamente
(*provisioning* en Compose; ConfigMap con etiqueta `grafana_dashboard=1` en Kubernetes).

**Pedidos360 - Servicio y CI/CD** (dashboard de inicio):

| Fila | Paneles |
|------|---------|
| Pipeline CI/CD | Cobertura de pruebas · pruebas ok/fallidas · **tiempo de despliegue** (Compose y Kubernetes) · lead time · violaciones de cumplimiento · resultado del pipeline · commit desplegado |
| Disponibilidad y errores | Estado · disponibilidad 24 h · errores 5xx · rechazos 401/403 · **errores registrados en logs** · alertas activas · peticiones/s por código · tasa de errores · latencia p95 |
| Uso de recursos | **CPU** y **memoria** JVM · conexiones BD · CPU/memoria por pod · réplicas vs HPA |

**Pedidos360 - Logs**: líneas por nivel, logs del backend filtrables por **nivel** y **traceId**,
y logs de frontend/BD.

---

## 6. Integración con el pipeline CI/CD (IE2, IE3, IE4)

El monitoreo **no se instala a mano**: el pipeline lo despliega y lo verifica en cada run.

| Job | Qué hace con la observabilidad | Si falla |
|-----|-------------------------------|----------|
| `test` | Calcula cobertura (JaCoCo) y nº de pruebas → salidas del job | — |
| `auditoria` | Verifica que la configuración de monitoreo exista (Prometheus, alertas, dashboards) | **Detiene** el pipeline |
| `validar-k8s` | Valida esquema de manifiestos, incluido el `ServiceMonitor` | **Detiene** el pipeline |
| `k8s-kind` | Instala metrics-server + kube-prometheus-stack, carga alertas y dashboard, despliega la app, mide el **tiempo de despliegue** y comprueba en Prometheus: las 2 réplicas, métricas HTTP, CPU/memoria por pod, réplicas y reglas | **Detiene** el pipeline |
| `deploy-staging` | Levanta app + Prometheus/Grafana/Loki/Alloy/Pushgateway, genera tráfico, publica métricas del pipeline y comprueba métricas, reglas, **logs en Loki** y **dashboards en Grafana** | **Detiene** el pipeline |
| `metricas-ci` | Corre **siempre** (aunque algo falle): arma el tablero del run en el *Summary* y publica `ci-metrics.prom` | — |

Métricas del pipeline publicadas (`scripts/metricas_ci.sh`):
`pipeline_coverage_ratio`, `pipeline_tests_total`, `pipeline_tests_failed`,
`pipeline_compliance_violations`, `pipeline_compliance_warnings`,
`pipeline_deploy_duration_seconds{entorno}`, `pipeline_lead_time_seconds`,
`pipeline_success`, `pipeline_info{commit,rama,run}`.

---

## 7. Cómo cada señal apoya una decisión técnica (IE4)

| Señal / umbral | Qué indica | Acción del equipo |
|----------------|-----------|-------------------|
| Cobertura < 80 % | Código nuevo sin pruebas | El pipeline bloquea el merge; se agregan pruebas antes de integrar |
| Violaciones de cumplimiento > 0 | Un manifiesto o configuración rompe una política (ej. contenedor como root) | Se corrige el archivo indicado en el reporte; no se despliega hasta que cumpla |
| Tiempo de despliegue en aumento | El arranque o el rollout se está volviendo lento | Revisar tamaño de imagen, probes y tiempos de arranque de Spring |
| `BackendCaido` | El servicio no responde | Revisar logs del pod/contenedor (Loki o artefacto `logs-kubernetes`) y eventos de Kubernetes |
| 5xx > 5 % | Errores del servidor | Buscar los logs ERROR en Loki, tomar el `traceId` y seguir la petición completa |
| Muchos 401/403 | Tokens vencidos en el frontend o intentos sin credenciales | Revisar expiración de tokens de Cognito o reglas del API Gateway |
| Latencia p95 > 1 s | Endpoint lento | Ver el panel por `uri`; revisar consultas a BD y conexiones Hikari |
| CPU alta sostenida / réplicas = máximo del HPA | El servicio está al límite | Ajustar `requests/limits` o el máximo del HPA |
| Heap > 90 % | Riesgo de OutOfMemory | Revisar fugas de memoria o subir el límite del contenedor |

---

## 8. Uso local (Docker Compose)

```bash
cp .env.example .env          # cambiar DB_PASSWORD y GRAFANA_ADMIN_PASSWORD
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d --build
# opcional: tráfico de prueba + métricas del último pipeline (ver monitoring/ci-metrics/README.md)
docker compose -f docker-compose.yml -f docker-compose.monitoring.yml --profile demo up -d
```

| URL | Servicio |
|-----|----------|
| http://localhost:3000 | Grafana (abre el dashboard *Pedidos360 - Servicio y CI/CD*; lectura sin login) |
| http://localhost:9090/targets | Prometheus: estado de lo que se recolecta |
| http://localhost:9090/alerts | Prometheus: alertas |
| http://localhost:8080/actuator/prometheus | Métricas en crudo del backend |

Para bajar todo: `docker compose -f docker-compose.yml -f docker-compose.monitoring.yml --profile demo down -v`.

## 9. Uso en Kubernetes (minikube, kind o Docker Desktop)

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm upgrade --install monitoreo prometheus-community/kube-prometheus-stack \
  -n monitoring --create-namespace -f monitoring/k8s/kube-prometheus-stack-values.yaml \
  --set grafana.adminPassword=<clave>
kubectl apply -f k8s/monitoring/pushgateway.yaml
kubectl -n monitoring create configmap dashboard-pedidos360 \
  --from-file=monitoring/grafana/dashboards/pedidos360-servicio-cicd.json
kubectl -n monitoring label configmap dashboard-pedidos360 grafana_dashboard=1
# app (ver docs/PIPELINE.md para el Secret) y luego:
kubectl apply -f k8s/monitoring/servicemonitor.yaml
kubectl -n monitoring port-forward svc/grafana 3000:80
```

## 9b. Métricas de red con Istio y métricas en AWS CloudWatch (EFT)

- **Istio** agrega métricas de red de cada servicio (`istio_requests_total`: peticiones, códigos,
  latencia y si viajaron cifradas con mTLS) y un **access log** por petición en cada sidecar.
  **Kiali** las muestra como un grafo de servicios. Ver `docs/DESPLIEGUE.md` §3.
- **AWS CloudWatch** recibe las métricas del pipeline en cada push y las combina con la CPU y memoria
  del servicio ECS y con los errores contados en sus logs, en el dashboard `pedidos360-devops`
  con 4 alarmas. Ver `docs/DESPLIEGUE.md` §6.

## 10. Limitaciones conocidas

- El cluster del pipeline (**kind**) es efímero: vive solo durante el run. AWS Academy no
  permite crear EKS; los mismos manifiestos y valores sirven para un cluster gestionado.
- Sin Alertmanager: las alertas se ven en Prometheus/Grafana pero no envían correo.
- El panel de logs usa Loki solo en Compose; en Kubernetes los logs quedan como artefacto.
- Las trazas se usan para **correlacionar logs** (`traceId`); no se envían a un backend de trazas (Tempo/Jaeger).
