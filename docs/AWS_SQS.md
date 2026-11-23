# Contrato operativo de SQS para ParkFlow

El worker consume una cola SQS Standard mediante long polling (hasta 20 s) con
el SDK Boto3. En EC2 debe obtener credenciales del instance profile/rol IAM;
no se configuran access keys en `.env`.

La cola debe tener una redrive policy hacia una Dead Letter Queue. Esta
configuración se realiza en AWS fuera del repositorio (no se crean recursos
cloud desde esta implementación). Con errores de validación o PostgreSQL, el
worker deja el mensaje sin borrar para que SQS lo vuelva a entregar y aplique
la redrive policy. El mensaje solo se borra después de que la transacción SQL
confirma el evento y el estado; una falla al borrar puede causar una entrega
duplicada, protegida por la clave idempotente del evento.

Permisos mínimos para el rol del worker: `sqs:ReceiveMessage`, `sqs:DeleteMessage`,
`sqs:ChangeMessageVisibility` sobre la cola requerida. El rol no necesita
permisos para administrar la cola o leer su DLQ.

La URL SQS vacía deja el contenedor worker en estado idle para desarrollo local.
Al configurar `SQS_QUEUE_URL`, el proceso inspecciona el esquema PostgreSQL y
falla de forma explícita si faltan las columnas UTC o la unicidad
`(sensor_id, event_uid)`. La política de redrive, la existencia de la cola y la
identidad MQTT frente a certificados/policies IoT deben validarse en AWS antes
de considerar PF-MVP-06 verificado.

## Monitoreo y respuesta operativa propuesta

Al desplegar en AWS, crear alarmas CloudWatch con notificación al operador
(por ejemplo, mediante SNS) y revisar su entrega. Para la cola principal,
usar `AWS/SQS` → `ApproximateAgeOfOldestMessage` con umbral inicial de 60 s
durante dos períodos consecutivos de un minuto; revisar también la tendencia
de `ApproximateNumberOfMessagesVisible`. Para la DLQ, alertar cuando
`ApproximateNumberOfMessagesVisible >= 1` en un período. Estos umbrales son
propuestas operativas que deben ajustarse con la carga real; no demuestran la
meta de p95 de ingesta de 5 s. El indicador de edad puede excluir mensajes
que fallan repetidamente en colas Standard, por lo que la alarma de DLQ es
necesaria. SQS publica valores aproximados y recomienda
el conteo visible para observar DLQ, ya que `NumberOfMessagesSent` no incluye
los mensajes movidos automáticamente por redrive. Véanse las
[métricas oficiales de SQS](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-available-cloudwatch-metrics.html)
y la [guía oficial de alarmas DLQ](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/dead-letter-queues-alarms-cloudwatch.html).

Configurar una comprobación HTTP de `/ready` que avise después de dos fallos
consecutivos separados por un minuto. Enviar los logs JSON del worker a un
destino central y avisar inicialmente por tres eventos `sqs_receive_failed`
en cinco minutos o por cualquier `telemetry_persistence_failed` en cinco
minutos. Ajustar los umbrales tras observar tráfico real y comprobar que las
notificaciones llegan al operador. Estas alarmas aún no están desplegadas.

Ante atraso o DLQ no vacía, comprobar primero `/ready`, el estado del worker,
los logs `sqs_receive_failed` y `telemetry_persistence_failed`, la conexión al
writer y las métricas de la cola. Una indisponibilidad de DB o cola debe quedar
como incidente visible al operador; no borrar mensajes ni redirigir la DLQ
hasta identificar la causa. Inspeccionar mensajes fallidos solo mediante un
acceso autorizado que evite publicar cuerpos, credenciales o identificadores
de sensores en logs o tickets. Tras corregir la causa, ensayar la recuperación
y observar que el atraso desciende; la idempotencia protege redeliveries.

Este runbook define el criterio manual y las alarmas recomendadas. No crea
alarmas, SNS, IAM ni colas. La [notificación de cambios de estado de alarmas](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/Notify_Users_Alarm_Changes.html)
debe configurarse y comprobarse en la cuenta AWS autorizada.
