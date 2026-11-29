## Conclusiones

El objetivo de esta evaluación fue extender el pipeline CI/CD de Pedidos360 para que, además de construir y desplegar, permitiera observar el sistema, medir la calidad y hacer cumplir políticas de forma automática.

En monitoreo y logging, configuré Prometheus para recolectar las métricas del microservicio: peticiones, errores, latencia, CPU, memoria y conexiones a la base de datos. Agregué Loki con Alloy para centralizar los logs en formato JSON, con un traceId que permite seguir cada petición de punta a punta. También definí ocho alertas, entre ellas backend caído, tasa de errores 5xx alta y cobertura bajo el mínimo, para detectar anomalías sin revisar manualmente.

En orquestación, el microservicio se despliega en Kubernetes con réplicas, autoescalado y límites de recursos. El pipeline instala de forma automatizada Prometheus y Grafana en el clúster, junto con el ServiceMonitor y las reglas de alerta, y verifica que lleguen métricas de las réplicas antes de dar el despliegue por válido. Como AWS Academy no permite crear EKS, el clúster es kind dentro de GitHub Actions, y los mismos manifiestos sirven para un clúster gestionado en la nube.

En dashboards, creé en Grafana un dashboard versionado como código. Muestra las métricas que pide la evaluación: tiempo de despliegue, cobertura de pruebas, uso de CPU y memoria, y errores registrados. Las métricas del pipeline se publican en cada ejecución, de modo que el estado del proceso de entrega y el del servicio se analizan en un mismo lugar.

En cumplimiento, combiné SonarQube, gitleaks, Trivy, protección de la rama main y un script de auditoría propio con 73 controles basados en CIS, Kubernetes Pod Security Standards, OWASP, OpenSSF e ISO 27001. La auditoría detectó que PostgreSQL se ejecutaba como root, una falla que existía desde la evaluación anterior, y la corregí.

En validación automática, cada control crítico detiene el pipeline antes de construir y desplegar imágenes. Lo comprobé con las simulaciones de falla de calidad, seguridad y cumplimiento, y también en un caso real: gitleaks bloqueó el Pull Request por una línea con forma de token. Eso confirmó que el entorno productivo queda protegido.

Finalmente, en documentación, registré cómo se integra cada herramienta en el pipeline y qué decisión técnica permite tomar cada señal. En conclusión, el pipeline pasó de entregar software a entregar software medible, trazable y verificado. Como mejoras futuras propongo agregar Alertmanager para notificar las alertas, un sistema de trazas distribuidas y el despliegue en un clúster gestionado en la nube.

## Reflexión personal — Benjamín

Al comenzar el ramo pensaba que DevOps era principalmente automatizar el despliegue de una aplicación. Con este proyecto entendí que es más amplio: también es saber qué está pasando con el sistema mientras funciona y asegurar que cada cambio cumpla reglas de calidad y seguridad antes de llegar a producción.

Lo que más me costó fue entender cómo se conectan todas las piezas. Por separado, Prometheus, Grafana, Kubernetes y GitHub Actions parecen simples, pero hacer que trabajen juntas dentro del pipeline me obligó a entender qué hace cada una y en qué orden ocurre todo. El momento que más me enseñó fue cuando el pipeline se detuvo de verdad por un supuesto secreto en el código. Ahí entendí que la seguridad automática no es teoría: funciona sin que nadie la active a mano, y obliga a corregir el historial y no solo el archivo.

Trabajé el proyecto de forma individual, así que asumí todas las etapas: el monitoreo, el despliegue en Kubernetes, las políticas de cumplimiento y la documentación. Usé IA como apoyo para generar configuraciones y borradores, y mi trabajo fue revisarlos, ejecutarlos en GitHub, corregir los errores que aparecieron y entender por qué cada control estaba ahí. Me llevo la idea de que medir es lo que permite decidir: sin métricas no se puede saber si un sistema está bien, y sin políticas automáticas la calidad depende de la memoria de cada persona.
