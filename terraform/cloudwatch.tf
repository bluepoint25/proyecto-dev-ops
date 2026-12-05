# ─── EFT: AWS CloudWatch para analizar metricas de Pedidos360 ────────────────
# Reune en un solo dashboard de AWS:
#   - metricas del pipeline CI/CD (las publica el job "Metricas del pipeline")
#   - uso de CPU y memoria del servicio ECS
#   - errores del backend contados desde sus logs en CloudWatch Logs
# y define alarmas sobre ellas.

locals {
  cw_ns_cicd = "Pedidos360/CICD"
  cw_ns_logs = "Pedidos360/Logs"
  cw_region  = "us-east-1"
  cw_rama    = "main"
  # Nombres por convencion (no referencias): asi el dashboard y las alarmas se pueden
  # crear solos con -target, aunque el servicio ECS no este desplegado en ese momento.
  ecs_cluster  = "${var.grupo}-cluster"
  ecs_servicio = "${var.grupo}-backend"
}

# Convierte cada linea de log con "ERROR" del backend (ECS) en una metrica
resource "aws_cloudwatch_log_metric_filter" "errores_backend" {
  name           = "${var.grupo}-errores-backend"
  log_group_name = aws_cloudwatch_log_group.backend.name
  pattern        = "ERROR"

  metric_transformation {
    name          = "ErroresBackend"
    namespace     = local.cw_ns_logs
    value         = "1"
    default_value = "0"
  }
}

# ─── Alarmas ──────────────────────────────────────────────────────────────────
resource "aws_cloudwatch_metric_alarm" "cpu_backend" {
  alarm_name          = "${var.grupo}-cpu-backend-alta"
  alarm_description   = "CPU del servicio ECS sobre 80 % durante 10 minutos"
  namespace           = "AWS/ECS"
  metric_name         = "CPUUtilization"
  dimensions          = { ClusterName = local.ecs_cluster, ServiceName = local.ecs_servicio }
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 2
  threshold           = 80
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_metric_alarm" "errores_backend" {
  alarm_name          = "${var.grupo}-errores-backend"
  alarm_description   = "Mas de 10 lineas ERROR en los logs del backend en 5 minutos"
  namespace           = local.cw_ns_logs
  metric_name         = "ErroresBackend"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 10
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_metric_alarm" "cobertura_baja" {
  alarm_name          = "${var.grupo}-cobertura-bajo-minimo"
  alarm_description   = "La cobertura de pruebas del pipeline en main bajo del 80 %"
  namespace           = local.cw_ns_cicd
  metric_name         = "Cobertura"
  dimensions          = { Rama = local.cw_rama }
  statistic           = "Minimum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = 80
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_metric_alarm" "pipeline_detenido" {
  alarm_name          = "${var.grupo}-pipeline-detenido"
  alarm_description   = "El ultimo pipeline de main no paso todas las puertas de calidad y seguridad"
  namespace           = local.cw_ns_cicd
  metric_name         = "PipelineExitoso"
  dimensions          = { Rama = local.cw_rama }
  statistic           = "Minimum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "notBreaching"
}

# ─── Dashboard ────────────────────────────────────────────────────────────────
resource "aws_cloudwatch_dashboard" "pedidos360" {
  dashboard_name = "${var.grupo}-devops"

  dashboard_body = jsonencode({
    widgets = [
      {
        type = "text", x = 0, y = 0, width = 24, height = 2
        properties = {
          markdown = "# Pedidos360 - DevOps\nMetricas del pipeline CI/CD (rama main), del servicio en ECS y de sus logs."
        }
      },
      {
        type = "metric", x = 0, y = 2, width = 8, height = 6
        properties = {
          title  = "Cobertura de pruebas (%)"
          region = local.cw_region
          stat   = "Maximum"
          period = 3600
          view   = "timeSeries"
          metrics = [[local.cw_ns_cicd, "Cobertura", "Rama", local.cw_rama]]
          annotations = { horizontal = [{ label = "Minimo 80 %", value = 80 }] }
        }
      },
      {
        type = "metric", x = 8, y = 2, width = 8, height = 6
        properties = {
          title  = "Tiempo de despliegue (s)"
          region = local.cw_region
          stat   = "Maximum"
          period = 3600
          view   = "timeSeries"
          metrics = [
            [local.cw_ns_cicd, "DuracionDespliegueCompose", "Rama", local.cw_rama],
            [local.cw_ns_cicd, "DuracionDespliegueKubernetes", "Rama", local.cw_rama],
            [local.cw_ns_cicd, "LeadTime", "Rama", local.cw_rama]
          ]
        }
      },
      {
        type = "metric", x = 16, y = 2, width = 8, height = 6
        properties = {
          title  = "Resultado del pipeline y cumplimiento"
          region = local.cw_region
          stat   = "Maximum"
          period = 3600
          view   = "timeSeries"
          metrics = [
            [local.cw_ns_cicd, "PipelineExitoso", "Rama", local.cw_rama],
            [local.cw_ns_cicd, "ViolacionesCumplimiento", "Rama", local.cw_rama],
            [local.cw_ns_cicd, "PruebasFallidas", "Rama", local.cw_rama]
          ]
        }
      },
      {
        type = "metric", x = 0, y = 8, width = 12, height = 6
        properties = {
          title  = "CPU y memoria del servicio ECS (%)"
          region = local.cw_region
          stat   = "Average"
          period = 300
          view   = "timeSeries"
          metrics = [
            ["AWS/ECS", "CPUUtilization", "ClusterName", local.ecs_cluster, "ServiceName", local.ecs_servicio],
            ["AWS/ECS", "MemoryUtilization", "ClusterName", local.ecs_cluster, "ServiceName", local.ecs_servicio]
          ]
        }
      },
      {
        type = "metric", x = 12, y = 8, width = 12, height = 6
        properties = {
          title  = "Errores registrados en los logs del backend"
          region = local.cw_region
          stat   = "Sum"
          period = 300
          view   = "timeSeries"
          metrics = [[local.cw_ns_logs, "ErroresBackend"]]
        }
      },
      {
        type = "log", x = 0, y = 14, width = 16, height = 7
        properties = {
          title  = "Ultimos errores del backend (CloudWatch Logs)"
          region = local.cw_region
          view   = "table"
          query  = "SOURCE '${aws_cloudwatch_log_group.backend.name}' | fields @timestamp, @message | filter @message like /ERROR/ | sort @timestamp desc | limit 20"
        }
      },
      {
        type = "alarm", x = 16, y = 14, width = 8, height = 7
        properties = {
          title = "Estado de las alarmas"
          alarms = [
            aws_cloudwatch_metric_alarm.cpu_backend.arn,
            aws_cloudwatch_metric_alarm.errores_backend.arn,
            aws_cloudwatch_metric_alarm.cobertura_baja.arn,
            aws_cloudwatch_metric_alarm.pipeline_detenido.arn
          ]
        }
      }
    ]
  })
}

output "cloudwatch_dashboard_url" {
  description = "URL del dashboard de CloudWatch de Pedidos360"
  value       = "https://${local.cw_region}.console.aws.amazon.com/cloudwatch/home?region=${local.cw_region}#dashboards/dashboard/${aws_cloudwatch_dashboard.pedidos360.dashboard_name}"
}
