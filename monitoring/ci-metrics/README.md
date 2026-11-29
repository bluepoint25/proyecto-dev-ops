# Metricas del pipeline para el Grafana local

Cada run del pipeline `CI/CD - Backend` publica el artefacto **`metricas-ci`**
con el archivo `ci-metrics.prom` (cobertura, pruebas, tiempo de despliegue,
lead time y resultado de la auditoria de cumplimiento).

Para verlas en el Grafana local:

1. En GitHub: *Actions* → el run → *Artifacts* → descargar `metricas-ci`.
2. Descomprimir y copiar `ci-metrics.prom` en **esta carpeta**.
3. Ejecutar `docker compose -f docker-compose.yml -f docker-compose.monitoring.yml --profile demo up -d`
   (el servicio `cargar-metricas-ci` lo envia al Pushgateway).

Los archivos `*.prom` no se versionan (ver `.gitignore`).
