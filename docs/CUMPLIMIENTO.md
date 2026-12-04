# Políticas de cumplimiento y auditoría automatizada (Evaluación Parcial 3)

Cubre **IE5** (políticas de cumplimiento con herramientas automatizadas) e **IE6**
(el pipeline se detiene ante una falla crítica de seguridad o calidad).

---

## 1. Capas de cumplimiento

| Capa | Herramienta | Qué garantiza | ¿Bloquea? |
|------|-------------|---------------|-----------|
| Calidad de pruebas | JUnit + **JaCoCo** (`coverage.minimum=0.80`) | Ninguna prueba falla y la cobertura de líneas es ≥ 80 % | Sí |
| Calidad de código | **SonarQube** (quality gate, `sonar.qualitygate.wait=true`) | Sin bugs/vulnerabilidades nuevas sobre el umbral | Sí |
| Secretos | **gitleaks** (todo el historial) | Ninguna credencial versionada | Sí |
| Auditoría de políticas | **`scripts/auditoria_cumplimiento.py`** | Contenedores, Kubernetes, configuración y repositorio cumplen normas (sección 2) | Sí (controles críticos) |
| Vulnerabilidades de imagen | **Trivy** (HIGH/CRITICAL corregibles) | Imágenes sin vulnerabilidades graves con parche | Sí |
| Dependencias | **dependency-review** (PR) + **Dependabot** | Sin dependencias nuevas vulnerables; actualización semanal | Sí (en PR) |
| Manifiestos | **kubeconform** `-strict` | Manifiestos válidos según el esquema de Kubernetes | Sí |
| Proceso de cambio | **Branch protection** en `main` + **CODEOWNERS** + plantilla de PR | Nadie integra sin PR y checks en verde | Sí (GitHub) |
| Liberación | Entorno `production` con revisores | Aprobación humana antes del release | Sí |

---

## 2. Auditoría automatizada (`scripts/auditoria_cumplimiento.py`)

Job **`Auditoria de cumplimiento`**. Se ejecuta en cada push/PR, en paralelo con las pruebas, y es
requisito de `build-image`: **si hay un control CRÍTICO incumplido no se construyen ni despliegan imágenes**.
Publica el reporte en el *Summary* del run y como artefacto `reporte-cumplimiento` (Markdown + JSON).

| ID | Severidad | Norma / guía de referencia | Política |
|----|-----------|----------------------------|----------|
| DOCK-01 | Crítica | CIS Docker Benchmark 4.1 | La imagen final corre con usuario no root |
| DOCK-02 | Advertencia | CIS Docker Benchmark 4.6 | La imagen define `HEALTHCHECK` |
| DOCK-03 | Crítica | CWE-798 / OWASP Top 10 A07 | Sin credenciales en `ENV`/`ARG` |
| DOCK-04 | Advertencia | CIS Docker Benchmark (imágenes confiables) | Imágenes base con versión fija |
| K8S-01 | Crítica | Kubernetes Pod Security Standards *restricted* / CIS Kubernetes 5.2 | `runAsNonRoot` en todos los contenedores |
| K8S-02 | Crítica | Pod Security Standards *restricted* | `allowPrivilegeEscalation: false` |
| K8S-03 | Crítica | Pod Security Standards *baseline* | Sin `privileged`, `hostPath`, `hostNetwork/PID/IPC` |
| K8S-04 | Crítica | CIS Kubernetes 5.x / ISO 27001 A.8.6 | Límites de CPU y memoria |
| K8S-05 | Crítica | ISO 27001 A.8.16 (monitoreo) | `readinessProbe` y `livenessProbe` |
| K8S-06 | Advertencia | Pod Security Standards *restricted* | `capabilities.drop: [ALL]` |
| K8S-07 | Advertencia | NSA/CISA Kubernetes Hardening Guide | Sistema de archivos raíz de solo lectura |
| K8S-08 | Advertencia | ISO 27001 A.8.32 (gestión de cambios) | Imagen sin `:latest` (el pipeline usa el SHA) |
| K8S-09 | Crítica | CWE-798 / ISO 27001 A.8.24 | No se versionan `Secret` con datos |
| K8S-10 | Advertencia | CIS Kubernetes 5.1 | No se monta el token de la ServiceAccount |
| APP-01 | Crítica | OWASP Top 10 A05:2021 | Actuator no expone `env`, `heapdump`, `*`, etc. |
| APP-02 | Crítica | ISO 27001 A.8.29 (pruebas) | Cobertura mínima exigida ≥ 80 % |
| APP-03 | Crítica | CWE-798 | Sin contraseñas escritas en `application.properties` |
| APP-04 | Crítica | ISO 27001 A.8.16 | Actuator expone `health` y `prometheus` |
| REPO-01 | Crítica | ISO 27001 A.8.12 | `.gitignore` excluye `.env`, `*.tfstate`, `*.tfvars`, `*.pem` |
| REPO-02 | Crítica (pipeline principal) / Advertencia (resto) | OpenSSF Scorecard *Pinned-Dependencies* | Acciones fijadas por SHA |
| REPO-03 | Crítica | OpenSSF Scorecard *Token-Permissions* | Cada workflow declara `permissions` mínimos |
| REPO-04 | Crítica | OpenSSF Scorecard *Dependency-Update-Tool* | Dependabot configurado |
| REPO-05 | Advertencia | ISO 27001 A.8.32 | `CODEOWNERS` presente |
| REPO-06 | Crítica | CWE-798 | Compose sin contraseñas escritas |
| REPO-07 | Advertencia | ISO 27001 A.5.37 | Documentación operativa presente |
| OBS-01..03 | Crítica | ISO 27001 A.8.16 | Prometheus recolecta el backend, existen alertas y dashboards válidos |

Ejecutarla localmente:

```bash
pip install pyyaml
python scripts/auditoria_cumplimiento.py --reporte-md reporte-cumplimiento.md
```

### Hallazgos que la auditoría detectó y se corrigieron en la EP3

| Hallazgo | Corrección |
|----------|-----------|
| PostgreSQL en Kubernetes corría como **root**, sin `allowPrivilegeEscalation: false` ni `livenessProbe` | `securityContext` con UID 70, `drop: ALL` y `livenessProbe` en `k8s/postgres.yaml` |
| 4 workflows (EP1) sin `permissions` → el token tenía permisos por defecto | `permissions: contents: read` en cada uno |

### Excepción de riesgo aceptada: nginx del frontend (Trivy)

El 2026-11-29 Trivy **detuvo el pipeline** (IE6) por 6 vulnerabilidades (4 CRITICAL, 2 HIGH) en nginx
1.30.6 de la imagen base `nginxinc/nginx-unprivileged:stable-alpine`. El arreglo (1.30.7) aún no estaba
publicado en esa imagen. Se revisó `frontend/nginx.conf` y ninguna es alcanzable con la configuración usada:

| CVE | Componente afectado | ¿Se usa? | Decisión |
|-----|---------------------|----------|----------|
| CVE-2026-113425 | Proxy de correo (mail) | No | Excepción |
| CVE-2026-121810 | HTTP/3 (QUIC) | No | Excepción |
| CVE-2026-123007 | HTTP/2 (control de flujo) | No | Excepción |
| CVE-2026-123633 | HTTP/2 (use-after-free) | No | Excepción |
| CVE-2026-118899 | TLS | No: el TLS termina en el Ingress/Amplify | Excepción |
| CVE-2026-123634 | Resolver DNS | No: sin directiva `resolver` | Excepción |

Las excepciones están en `.trivyignore` con fecha de vencimiento (`exp:2027-01-31`): al vencer, Trivy vuelve
a bloquear el pipeline y obliga a revisar si ya existe la imagen corregida. Si en el futuro se activa HTTP/2,
TLS o `resolver` en nginx, la excepción correspondiente debe eliminarse.

Advertencias que quedan abiertas (no bloquean, decisión documentada): acciones de los workflows de EP1
fijadas por versión y no por SHA; `:latest` en los manifiestos (el pipeline lo reemplaza por el SHA);
frontend y PostgreSQL sin sistema de archivos de solo lectura (nginx y Postgres escriben en disco).

---

## 3. Protección de rama `main`

Configuración (una vez, con permisos de administrador):

```bash
gh auth login
bash scripts/proteger-rama-main.sh
```

O a mano en *Settings → Branches → Add rule* para `main`:

- [x] Require a pull request before merging (con 0 aprobaciones requeridas: proyecto individual, ver nota)
- [x] Require status checks to pass → `Pruebas unitarias y cobertura`, `Analisis de codigo (SonarQube)`,
  `Escaneo de secretos (gitleaks)`, `Auditoria de cumplimiento`, `Escaneo de seguridad (Trivy)`,
  `Validar manifiestos Kubernetes`, `Probar en Kubernetes (kind)` + *Require branches to be up to date*
- [x] Require conversation resolution
- [x] Do not allow bypassing the above settings (incluye administradores)
- [ ] Allow force pushes / Allow deletions (desactivados)

> **Proyecto individual:** GitHub no permite aprobar el propio PR, por lo que no se exigen
> aprobaciones. Igual **no se puede hacer push directo a `main`**: todo cambio entra por PR y solo
> se puede integrar cuando todos los checks obligatorios están en verde. En un equipo se exigiría
> al menos 1 aprobación y la revisión de `CODEOWNERS`.

---

## 3b. Aprobación obligatoria para producción (EFT)

Además de la protección de `main`, el entorno `production` exige **aprobación humana** antes de
publicar una release (`scripts/configurar-entorno-produccion.sh`): el job *Publicar release
(producción)* queda en pausa hasta que el revisor aprueba, y solo puede ejecutarse desde `main`.
Las imágenes llegan a producción solo si además pasaron las **pruebas de aceptación** en staging
(ver `docs/DESPLIEGUE.md`).

En la red, **Istio** agrega una capa de seguridad: la base de datos solo acepta conexiones
**mTLS** de pods de la malla (`PeerAuthentication` en modo `STRICT`).

---

## 4. Demostración: el pipeline se detiene (IE6)

El workflow tiene una entrada manual `simular_falla` que **inyecta la falla solo dentro del runner**
(nunca se sube código roto). *Actions → CI/CD - Backend → Run workflow → simular_falla*:

| Opción | Qué se inyecta | Puerta que lo detecta | Resultado esperado |
|--------|----------------|----------------------|--------------------|
| `calidad` | Se exige 99 % de cobertura | JaCoCo en `test` | `test` ❌ → Sonar, imágenes, Trivy, Kubernetes y staging **no se ejecutan** |
| `seguridad` | Un commit local con una *access key* de AWS falsa | gitleaks en `secretos` | `secretos` ❌ → no se construyen imágenes ni se despliega |
| `cumplimiento` | `runAsNonRoot: false` en el backend | `auditoria` (K8S-01) | `auditoria` ❌ → no se construyen imágenes ni se despliega |
| `ninguna` | Nada | — | Todo ✅ |

En los tres casos el job **`Metricas del pipeline`** muestra en el *Summary* "❌ PIPELINE DETENIDO" y
las etapas omitidas, y publica `pipeline_success 0` para el dashboard.

Además, cualquier falla real se bloquea de la misma forma: una prueba rota, el quality gate de Sonar,
una vulnerabilidad HIGH/CRITICAL corregible (Trivy), un manifiesto inválido, un pod que no queda listo
o el monitoreo que no recibe métricas.
