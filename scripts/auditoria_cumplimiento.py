#!/usr/bin/env python3
"""
Auditoria automatizada de cumplimiento (EP3 - IE5 / IE6).

Revisa el repositorio contra un conjunto de politicas de seguridad y calidad
tomadas de normas y guias del sector (CIS Benchmarks, Kubernetes Pod Security
Standards, OWASP, OpenSSF Scorecard, ISO/IEC 27001:2022 Anexo A).

Cada politica tiene una severidad:
  - CRITICA     -> si no se cumple, el script termina con codigo 1 y el
                   pipeline se DETIENE (no se construyen ni despliegan imagenes).
  - ADVERTENCIA -> se informa en el reporte, pero no detiene el pipeline.

Uso:
  python3 scripts/auditoria_cumplimiento.py [--raiz .] [--reporte-md f.md] [--reporte-json f.json]

Requiere PyYAML (pip install pyyaml).
"""
import argparse
import glob
import json
import os
import re
import sys

try:
    import yaml
except ImportError:  # pragma: no cover
    print("Falta PyYAML: pip install pyyaml", file=sys.stderr)
    sys.exit(2)

CRITICA = "CRITICA"
ADVERTENCIA = "ADVERTENCIA"

WORKLOADS = {"Deployment", "StatefulSet", "DaemonSet", "Job", "CronJob", "Pod"}
ACTUATOR_PROHIBIDOS = {"*", "env", "heapdump", "beans", "configprops", "threaddump",
                       "shutdown", "loggers", "mappings"}


class Auditoria:
    def __init__(self, raiz):
        self.raiz = raiz
        self.resultados = []  # dicts: id, severidad, norma, politica, archivo, ok, detalle

    # ── utilidades ──────────────────────────────────────────────────────────
    def ruta(self, *partes):
        return os.path.join(self.raiz, *partes)

    def leer(self, rel):
        with open(self.ruta(rel), encoding="utf-8") as f:
            return f.read()

    def existe(self, rel):
        return os.path.exists(self.ruta(rel))

    def registrar(self, pid, severidad, norma, politica, archivo, ok, detalle=""):
        self.resultados.append({
            "id": pid, "severidad": severidad, "norma": norma, "politica": politica,
            "archivo": archivo, "ok": bool(ok), "detalle": detalle,
        })

    # ── 1. Contenedores (Dockerfiles) ───────────────────────────────────────
    def auditar_dockerfiles(self):
        for rel in ("backend/Dockerfile", "frontend/Dockerfile"):
            if not self.existe(rel):
                self.registrar("DOCK-00", CRITICA, "ISO 27001 A.8.9", "El Dockerfile existe",
                               rel, False, "no encontrado")
                continue
            lineas = [l.strip() for l in self.leer(rel).splitlines()]
            # Solo importa la ultima etapa (la imagen que se ejecuta)
            idx_from = [i for i, l in enumerate(lineas) if l.upper().startswith("FROM ")]
            final = lineas[idx_from[-1]:] if idx_from else lineas
            users = [l.split(None, 1)[1].strip() for l in final
                     if l.upper().startswith("USER ") and len(l.split()) > 1]
            ultimo_user = users[-1] if users else None
            self.registrar("DOCK-01", CRITICA, "CIS Docker Benchmark 4.1",
                           "La imagen final se ejecuta con un usuario no root", rel,
                           ultimo_user not in (None, "root", "0", "0:0"),
                           f"USER final = {ultimo_user}")
            self.registrar("DOCK-02", ADVERTENCIA, "CIS Docker Benchmark 4.6",
                           "La imagen define HEALTHCHECK", rel,
                           any(l.upper().startswith("HEALTHCHECK") for l in final))
            secretos = [l for l in lineas if re.match(
                r"(?i)^(ENV|ARG)\s+\S*(PASSWORD|SECRET|TOKEN|PRIVATE_KEY)\S*\s*=\s*\S+", l)]
            self.registrar("DOCK-03", CRITICA, "CWE-798 / OWASP A07",
                           "Sin credenciales escritas en ENV/ARG", rel, not secretos,
                           "; ".join(secretos))
            bases = [l.split()[1] for l in lineas if l.upper().startswith("FROM ")]
            # "FROM build AS test" reutiliza una etapa anterior: no es una imagen externa
            etapas = {l.split()[3].lower() for l in lineas
                      if l.upper().startswith("FROM ") and len(l.split()) >= 4 and l.split()[2].upper() == "AS"}
            sin_tag = [b for b in bases if b.lower() not in etapas and (":" not in b or b.endswith(":latest"))]
            self.registrar("DOCK-04", ADVERTENCIA, "CIS Docker Benchmark 4.x (imagenes confiables)",
                           "Imagenes base con version fija (sin :latest)", rel, not sin_tag,
                           ", ".join(sin_tag))

    # ── 2. Kubernetes ───────────────────────────────────────────────────────
    def documentos_k8s(self):
        archivos = sorted(glob.glob(self.ruta("k8s", "**", "*.yaml"), recursive=True))
        for archivo in archivos:
            rel = os.path.relpath(archivo, self.raiz)
            with open(archivo, encoding="utf-8") as f:
                for doc in yaml.safe_load_all(f):
                    if isinstance(doc, dict):
                        yield rel, doc

    @staticmethod
    def pod_spec(doc):
        kind = doc.get("kind")
        spec = doc.get("spec") or {}
        if kind == "Pod":
            return spec
        if kind == "CronJob":
            return (((spec.get("jobTemplate") or {}).get("spec") or {}).get("template") or {}).get("spec") or {}
        return ((spec.get("template") or {}).get("spec")) or {}

    def auditar_kubernetes(self):
        hubo_workloads = False
        for rel, doc in self.documentos_k8s():
            kind = doc.get("kind")
            nombre = f"{kind}/{(doc.get('metadata') or {}).get('name')}"
            if kind == "Secret":
                tiene_datos = bool(doc.get("data") or doc.get("stringData"))
                self.registrar("K8S-09", CRITICA, "CWE-798 / ISO 27001 A.8.24",
                               "No se versionan Secrets con datos", f"{rel} ({nombre})",
                               not tiene_datos)
                continue
            if kind not in WORKLOADS:
                continue
            hubo_workloads = True
            ps = self.pod_spec(doc)
            pod_sc = ps.get("securityContext") or {}
            donde = f"{rel} ({nombre})"
            principales = ps.get("containers") or []
            iniciales = ps.get("initContainers") or []

            peligrosos = [k for k in ("hostNetwork", "hostPID", "hostIPC") if ps.get(k)]
            host_path = [v.get("name") for v in ps.get("volumes") or [] if "hostPath" in v]
            privilegiados = [c["name"] for c in principales + iniciales
                             if (c.get("securityContext") or {}).get("privileged")]
            self.registrar("K8S-03", CRITICA, "Kubernetes Pod Security Standards (baseline) / CIS K8s 5.2",
                           "Sin contenedores privilegiados, hostPath ni namespaces del host", donde,
                           not (peligrosos or host_path or privilegiados),
                           ", ".join(peligrosos + host_path + privilegiados))
            self.registrar("K8S-10", ADVERTENCIA, "CIS Kubernetes Benchmark 5.1",
                           "No monta el token de la ServiceAccount", donde,
                           ps.get("automountServiceAccountToken") is False)

            for c in principales + iniciales:
                sc = c.get("securityContext") or {}
                cdonde = f"{donde} contenedor '{c.get('name')}'"
                non_root = sc.get("runAsNonRoot", pod_sc.get("runAsNonRoot")) is True
                self.registrar("K8S-01", CRITICA, "Kubernetes Pod Security Standards (restricted) / CIS K8s 5.2",
                               "El contenedor se ejecuta como no root (runAsNonRoot)", cdonde, non_root)
                self.registrar("K8S-02", CRITICA, "Kubernetes Pod Security Standards (restricted) / CIS K8s 5.2",
                               "allowPrivilegeEscalation: false", cdonde,
                               sc.get("allowPrivilegeEscalation") is False)
                limites = (c.get("resources") or {}).get("limits") or {}
                self.registrar("K8S-04", CRITICA, "CIS Kubernetes Benchmark 5.x / ISO 27001 A.8.6 (capacidad)",
                               "Define limites de CPU y memoria", cdonde,
                               "cpu" in limites and "memory" in limites)
                drops = [str(x).upper() for x in ((sc.get("capabilities") or {}).get("drop") or [])]
                self.registrar("K8S-06", ADVERTENCIA, "Kubernetes Pod Security Standards (restricted)",
                               "Elimina todas las capabilities (drop: ALL)", cdonde, "ALL" in drops)
                self.registrar("K8S-07", ADVERTENCIA, "NSA/CISA Kubernetes Hardening Guide",
                               "Sistema de archivos raiz de solo lectura", cdonde,
                               sc.get("readOnlyRootFilesystem") is True)
                imagen = c.get("image", "")
                self.registrar("K8S-08", ADVERTENCIA, "ISO 27001 A.8.32 (gestion de cambios)",
                               "Imagen con version fija (el pipeline reemplaza :latest por el SHA)", cdonde,
                               ":" in imagen and not imagen.endswith(":latest"), imagen)

            for c in principales:
                cdonde = f"{donde} contenedor '{c.get('name')}'"
                self.registrar("K8S-05", CRITICA, "ISO 27001 A.8.16 (monitoreo) / disponibilidad",
                               "Define readinessProbe y livenessProbe", cdonde,
                               bool(c.get("readinessProbe")) and bool(c.get("livenessProbe")))
        if not hubo_workloads:
            self.registrar("K8S-00", CRITICA, "ISO 27001 A.8.9", "Existen manifiestos de Kubernetes",
                           "k8s/", False, "no se encontraron workloads")

    # ── 3. Aplicacion ───────────────────────────────────────────────────────
    def auditar_aplicacion(self):
        rel = "backend/src/main/resources/application.properties"
        props = {}
        if self.existe(rel):
            for linea in self.leer(rel).splitlines():
                linea = linea.strip()
                if linea and not linea.startswith("#") and "=" in linea:
                    k, v = linea.split("=", 1)
                    props[k.strip()] = v.strip()
        expuestos = {x.strip() for x in props.get("management.endpoints.web.exposure.include", "").split(",") if x.strip()}
        prohibidos = expuestos & ACTUATOR_PROHIBIDOS
        self.registrar("APP-01", CRITICA, "OWASP Top 10 A05:2021 (configuracion insegura)",
                       "Actuator no expone endpoints sensibles (env, heapdump, *)", rel,
                       not prohibidos, f"expuestos: {', '.join(sorted(expuestos))}")
        self.registrar("APP-04", CRITICA, "ISO 27001 A.8.16 (monitoreo)",
                       "Actuator expone health y prometheus (observabilidad)", rel,
                       {"health", "prometheus"} <= expuestos)
        literales = [k for k, v in props.items()
                     if re.search(r"(?i)(password|secret|token)$", k) and v and not v.startswith("${")]
        self.registrar("APP-03", CRITICA, "CWE-798 / OWASP A07",
                       "Sin contrasenas escritas en application.properties", rel, not literales,
                       ", ".join(literales))

        rel = "backend/pom.xml"
        cobertura = None
        if self.existe(rel):
            m = re.search(r"<coverage\.minimum>([\d.]+)</coverage\.minimum>", self.leer(rel))
            cobertura = float(m.group(1)) if m else None
        self.registrar("APP-02", CRITICA, "Politica de calidad del equipo (ISO 27001 A.8.29, pruebas)",
                       "Cobertura minima de pruebas exigida >= 80 %", rel,
                       cobertura is not None and cobertura >= 0.80, f"coverage.minimum = {cobertura}")

    # ── 4. Repositorio y cadena de suministro ───────────────────────────────
    def auditar_repositorio(self):
        gi = self.leer(".gitignore") if self.existe(".gitignore") else ""
        requeridos = [".env", "*.tfstate", "*.tfvars", "*.pem"]
        faltan = [r for r in requeridos if not re.search(rf"(?m)^{re.escape(r)}\s*$", gi)]
        self.registrar("REPO-01", CRITICA, "ISO 27001 A.8.12 (prevencion de fuga de datos)",
                       ".gitignore excluye secretos y estado de Terraform", ".gitignore",
                       not faltan, "faltan: " + ", ".join(faltan) if faltan else "")

        for archivo in sorted(glob.glob(self.ruta(".github", "workflows", "*.yml"))):
            rel = os.path.relpath(archivo, self.raiz)
            with open(archivo, encoding="utf-8") as f:
                wf = yaml.safe_load(f) or {}
            principal = os.path.basename(archivo) == "cicd-backend.yml"
            usos = re.findall(r"uses:\s*([^\s#]+)", open(archivo, encoding="utf-8").read())
            terceros = [u for u in usos if not u.startswith("./")]
            sin_sha = [u for u in terceros if not re.search(r"@[0-9a-f]{40}$", u)]
            self.registrar("REPO-02", CRITICA if principal else ADVERTENCIA,
                           "OpenSSF Scorecard: Pinned-Dependencies",
                           "Acciones de terceros fijadas por SHA de commit", rel, not sin_sha,
                           ", ".join(sin_sha))
            self.registrar("REPO-03", CRITICA, "OpenSSF Scorecard: Token-Permissions (minimo privilegio)",
                           "El workflow declara 'permissions' a nivel superior", rel, "permissions" in wf)

        self.registrar("REPO-04", CRITICA, "OpenSSF Scorecard: Dependency-Update-Tool",
                       "Dependabot configurado", ".github/dependabot.yml",
                       self.existe(".github/dependabot.yml"))
        self.registrar("REPO-05", ADVERTENCIA, "ISO 27001 A.8.32 (gestion de cambios)",
                       "CODEOWNERS define responsables de revision", ".github/CODEOWNERS",
                       self.existe(".github/CODEOWNERS"))

        for rel in ("docker-compose.yml", "docker-compose.monitoring.yml"):
            if not self.existe(rel):
                continue
            literales = re.findall(r"(?im)^\s*([A-Z_]*(?:PASSWORD|SECRET|TOKEN)[A-Z_]*)\s*:\s*(?![\"']?\$\{)(\S+)", self.leer(rel))
            self.registrar("REPO-06", CRITICA, "CWE-798 / OWASP A07",
                           "Compose no contiene contrasenas escritas (usa variables)", rel,
                           not literales, ", ".join(k for k, _ in literales))

        docs = ["README.md", "CONTRIBUTING.md", "docs/PIPELINE.md",
                "docs/OBSERVABILIDAD.md", "docs/CUMPLIMIENTO.md"]
        faltan = [d for d in docs if not self.existe(d)]
        self.registrar("REPO-07", ADVERTENCIA, "ISO 27001 A.5.37 (procedimientos documentados)",
                       "Documentacion operativa presente", "docs/", not faltan, ", ".join(faltan))

    # ── 5. Observabilidad ───────────────────────────────────────────────────
    def auditar_observabilidad(self):
        rel = "monitoring/prometheus/prometheus.yml"
        ok = False
        if self.existe(rel):
            cfg = yaml.safe_load(self.leer(rel)) or {}
            ok = any(sc.get("metrics_path") == "/actuator/prometheus" for sc in cfg.get("scrape_configs") or [])
        self.registrar("OBS-01", CRITICA, "ISO 27001 A.8.16 (monitoreo)",
                       "Prometheus recolecta las metricas del backend", rel, ok)

        rel = "monitoring/prometheus/alertas.yml"
        alertas = set()
        if self.existe(rel):
            cfg = yaml.safe_load(self.leer(rel)) or {}
            alertas = {r.get("alert") for g in cfg.get("groups") or [] for r in g.get("rules") or []}
        self.registrar("OBS-02", CRITICA, "ISO 27001 A.8.16 (monitoreo)",
                       "Existen alertas de disponibilidad y errores", rel,
                       {"BackendCaido", "TasaDeErrores5xxAlta"} <= alertas,
                       f"alertas: {', '.join(sorted(a for a in alertas if a))}")

        dashboards = sorted(glob.glob(self.ruta("monitoring", "grafana", "dashboards", "*.json")))
        validos = 0
        for d in dashboards:
            try:
                with open(d, encoding="utf-8") as f:
                    validos += bool(json.load(f).get("panels"))
            except (ValueError, OSError):
                pass
        self.registrar("OBS-03", CRITICA, "ISO 27001 A.8.16 (monitoreo)",
                       "Dashboards de Grafana validos", "monitoring/grafana/dashboards/",
                       dashboards and validos == len(dashboards), f"{validos}/{len(dashboards)} validos")

    # ── ejecucion y reportes ────────────────────────────────────────────────
    def ejecutar(self):
        self.auditar_dockerfiles()
        self.auditar_kubernetes()
        self.auditar_aplicacion()
        self.auditar_repositorio()
        self.auditar_observabilidad()
        return self.resultados

    def resumen(self):
        criticas = [r for r in self.resultados if not r["ok"] and r["severidad"] == CRITICA]
        advertencias = [r for r in self.resultados if not r["ok"] and r["severidad"] == ADVERTENCIA]
        return criticas, advertencias

    def markdown(self):
        criticas, advertencias = self.resumen()
        total = len(self.resultados)
        cumplen = sum(r["ok"] for r in self.resultados)
        estado = "❌ NO CUMPLE: el pipeline se detiene" if criticas else "✅ CUMPLE"
        out = [
            "## Auditoria de cumplimiento",
            "",
            f"**Resultado:** {estado}",
            "",
            f"- Controles evaluados: **{total}** (cumplen {cumplen})",
            f"- Violaciones CRITICAS (bloquean): **{len(criticas)}**",
            f"- Advertencias (no bloquean): **{len(advertencias)}**",
            "",
        ]
        for titulo, filas in (("Violaciones criticas", criticas), ("Advertencias", advertencias)):
            if not filas:
                continue
            out += [f"### {titulo}", "", "| ID | Norma | Politica | Archivo | Detalle |",
                    "|----|-------|----------|---------|---------|"]
            for r in filas:
                out.append(f"| {r['id']} | {r['norma']} | {r['politica']} | `{r['archivo']}` | {r['detalle']} |")
            out.append("")
        ids = {}
        for r in self.resultados:
            ids.setdefault((r["id"], r["severidad"], r["norma"], r["politica"]), []).append(r["ok"])
        out += ["### Detalle por control", "", "| ID | Severidad | Norma | Politica | Cumple |",
                "|----|-----------|-------|----------|--------|"]
        for (pid, sev, norma, pol), oks in sorted(ids.items()):
            out.append(f"| {pid} | {sev} | {norma} | {pol} | {sum(oks)}/{len(oks)} |")
        return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description="Auditoria de cumplimiento del repositorio")
    ap.add_argument("--raiz", default=".")
    ap.add_argument("--reporte-md")
    ap.add_argument("--reporte-json")
    args = ap.parse_args()

    aud = Auditoria(args.raiz)
    aud.ejecutar()
    criticas, advertencias = aud.resumen()
    md = aud.markdown()

    if args.reporte_md:
        with open(args.reporte_md, "w", encoding="utf-8") as f:
            f.write(md)
    if args.reporte_json:
        with open(args.reporte_json, "w", encoding="utf-8") as f:
            json.dump({"violaciones_criticas": len(criticas), "advertencias": len(advertencias),
                       "resultados": aud.resultados}, f, ensure_ascii=False, indent=2)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"violaciones={len(criticas)}\nadvertencias={len(advertencias)}\n")

    for r in criticas:
        print(f"::error file={r['archivo'].split(' ')[0]}::[{r['id']}] {r['politica']} ({r['norma']}) {r['detalle']}")
    for r in advertencias:
        print(f"::warning file={r['archivo'].split(' ')[0]}::[{r['id']}] {r['politica']} {r['detalle']}")
    print(f"Controles: {len(aud.resultados)} | criticas: {len(criticas)} | advertencias: {len(advertencias)}")
    return 1 if criticas else 0


if __name__ == "__main__":
    sys.exit(main())
