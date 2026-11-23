# Despliegue y verificación cloud de ParkFlow

Esta guía prepara la primera validación sobre EC2 y RDS PostgreSQL Single-AZ.
El clúster Multi-AZ de tres instancias es una evolución opcional, no un
requisito para iniciar el MVP. La creación de VPC, EC2, RDS, IoT Core, SQS,
DLQ, IAM, DNS y alarmas corresponde al operador de AWS. No se crea ninguno de
esos recursos al ejecutar el código del repositorio.

## Orden de trabajo en AWS

Usa una sola región para EC2, RDS, IoT Core y SQS (el ejemplo de
`.env.cloud.example` usa `sa-east-1`). Anota los nombres, región y endpoints
reales; no copies contraseñas ni tokens en las evidencias.

1. **Red y EC2.** En la consola VPC elige una VPC y subredes apropiadas. Crea
   un security group para EC2 que permita SSH/22 desde tu IP administrativa y
   HTTP/80 y HTTPS/443 desde Internet. Lanza Ubuntu Server 24.04 LTS en EC2
   con IP pública estable o Elastic IP. Asegura salida HTTPS/443 desde EC2
   hacia SQS y otros servicios requeridos. Asocia a la instancia un IAM
   instance profile para el worker; sus permisos mínimos están en la sección
   3. Comprueba primero que puedes entrar por SSH.
2. **RDS.** En la consola RDS crea PostgreSQL 16 en la misma VPC, inicialmente
   Single-AZ, con acceso público desactivado. Selecciona subredes privadas y
   un security group de RDS que acepte TCP/5432 **desde el security group de
   EC2**, no desde `0.0.0.0/0`. Guarda el endpoint writer, puerto, nombre de
   base y usuario. Revisa clase, almacenamiento, respaldo y costo en la
   consola antes de confirmar la creación. La [guía de RDS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/CHAP_GettingStarted.CreatingConnecting.PostgreSQL.html)
   describe las pantallas actuales.
3. **Docker en EC2.** Instala Docker Engine y el plugin Compose siguiendo la
   [guía oficial para Ubuntu](https://docs.docker.com/engine/install/ubuntu/).
   Comprueba `docker --version` y `docker compose version`. Los comandos de
   esta guía usan `docker`; si tu usuario no tiene permiso sobre el socket,
   ejecútalos con `sudo` de manera uniforme.
4. **Código y DNS.** Copia el proyecto a `~/parkflow` en EC2 mediante tu
   mecanismo de transferencia. Excluye `.env`, `.env.cloud`, dumps, claves y
   cachés. Desde la raíz del proyecto en tu máquina puedes usar:

   ```sh
   ssh ubuntu@EC2_PUBLIC_IP 'mkdir -p ~/parkflow'
   rsync -av --exclude='.env' --exclude='.env.cloud' --exclude='*.dump' --exclude='*.pem' --exclude='*.key' --exclude='__pycache__' ./ ubuntu@EC2_PUBLIC_IP:~/parkflow/
   ```

   Crea un registro DNS A para `PUBLIC_DOMAIN` apuntando a la IP pública de
   EC2. Evita un registro AAAA si EC2 no atiende IPv6. Caddy necesita que el
   dominio resuelva a EC2 y que 80/443 sean accesibles para obtener y renovar
   el certificado; véase [HTTPS automático de Caddy](https://caddyserver.com/docs/automatic-https).
5. **Datos y aplicación.** Sigue las secciones 1 y 2 de esta guía para
   restaurar datos o migrar una base vacía, montar la CA de RDS, configurar
   `.env.cloud`, arrancar Compose y verificar HTTPS. El perfil cloud no inicia
   el servicio PostgreSQL local.
6. **Telemetría.** Crea la cola SQS Standard y su DLQ Standard en la misma
   región. Configura la redrive policy de la cola principal y una alarma para
   la DLQ. En IoT Core registra el sensor/certificado, restringe la política
   MQTT al tópico autorizado y crea una regla de enrutamiento con la SQL de
   la sección 3 y una acción SQS. La acción usa un rol propio que permita
   `sqs:SendMessage` a la cola principal. Después realiza las cinco
   verificaciones de la sección 3. Consulta la [creación de reglas
   IoT](https://docs.aws.amazon.com/iot/latest/developerguide/iot-create-rule.html).

Antes de copiar datos decide si la fuente será PostgreSQL instalado en tu PC
o el volumen de Compose local. No combines dumps de ambos. Para una base RDS
vacía puedes ejecutar Alembic desde el contenedor API. Para conservar datos
existentes, exporta una copia consistente con `pg_dump -Fc`, transfiere ese
archivo fuera del repositorio y restáuralo en una base RDS vacía con
`pg_restore --no-owner --no-acl`; el cliente PostgreSQL debe tener una versión
compatible con la del origen. Comprueba recuentos y revisión Alembic antes de
arrancar la API. La restauración y las migraciones son operaciones sobre datos
reales: conserva el respaldo original y verifica el destino antes de ejecutarlas.

## 1. Base de datos y red

1. Decide qué base local es la fuente de datos que vas a migrar. Respáldala y
   prueba la restauración en una base desechable antes de usar RDS. Conserva el
   respaldo fuera del repositorio.
2. Usa RDS PostgreSQL en subred privada. Permite 5432 únicamente desde el
   security group de EC2; no habilites acceso público a RDS. En EC2, limita 22
   a tu IP administrativa y habilita 80/443 para Caddy.
3. Restaura en una base RDS vacía y compara versión de PostgreSQL, siete tablas,
   claves, restricciones, revisión Alembic y recuentos de filas con el origen.
   Si restauraste un dump que ya tenía `0001_additive_mvp_fields`, no vuelvas a
   ejecutar el baseline ni la migración sobre esas tablas. Para un esquema
   legacy, sigue `migrations/README.md` después de revisar y respaldar.
4. Descarga el paquete CA vigente de RDS desde la [guía oficial de
   certificados](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.SSL.html)
   a un archivo en EC2 accesible para Docker. No es una clave privada. Usa el
   hostname RDS real; `sslmode=verify-full` comprueba la cadena y el nombre del
   servidor. El valor por defecto `prefer` no ofrece esa verificación.

## 2. Configuración de EC2 y Compose

Crea en EC2 un `.env.cloud` privado a partir de `.env.cloud.example` (`chmod
600 .env.cloud`). Ajusta `APP_ENV=production`, `PUBLIC_DOMAIN`, `ALLOWED_ORIGINS`,
`JWT_SECRET_KEY`, `AWS_REGION`, `SQS_QUEUE_URL` y los URL de PostgreSQL. No
pegues el archivo ni sus secretos en tickets o conversaciones. El URL writer
debe usar el endpoint de escritura de RDS e incluir, al final, esta opción:

```text
?sslmode=verify-full&sslrootcert=/etc/parkflow/rds-ca.pem
```

Si el URL ya tiene parámetros, agrega estas opciones con `&`. Codifica en el
URL los caracteres reservados de la contraseña. El certificado que ve el
contenedor se monta en `/etc/parkflow/rds-ca.pem` mediante
`compose.cloud.yaml`; define `RDS_CA_CERT_FILE` en `.env.cloud` como ruta
**absoluta de un archivo existente y legible por el usuario del contenedor en
EC2**. Para RDS Single-AZ deja
`DATABASE_URL_READER` vacío. Si luego existe un reader endpoint, úsalo solo
para consultas que toleren retraso; las rutas actuales siguen leyendo del
writer por consistencia inmediata.

Antes de arrancar, valida la configuración sin imprimir sus valores:

```sh
docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud config -q
```

Si la base RDS se creó vacía, aplica Alembic **manualmente antes del primer
arranque** siguiendo `migrations/README.md`:

```sh
docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud run --rm --no-deps api alembic upgrade head
```

Para una base restaurada, **no ejecutes** ese `upgrade` a ciegas: comprueba
primero la revisión y el esquema con estos comandos de lectura. Si restauraste
un esquema legacy sin Alembic, sigue el procedimiento específico de
`migrations/README.md` después de respaldarlo.

```sh
docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud run --rm --no-deps api alembic current
docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud run --rm --no-deps api python -m app.scripts.check_model_compatibility --target
```

Una vez preparada:

```sh
docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud up -d --build
docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud ps
docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud exec -T api alembic current
docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud exec -T api python -m app.scripts.check_model_compatibility --target
```

El perfil cloud no inicia PostgreSQL local. Solo Caddy publica puertos de host;
API y worker son internos. El certificado HTTPS de Caddy requiere DNS del
dominio apuntando a EC2 y acceso a 80/443. Comprueba desde fuera de EC2:

```sh
curl -fsS https://TU_DOMINIO/health
curl -fsS https://TU_DOMINIO/ready
curl -fsS https://TU_DOMINIO/openapi.json -o /dev/null
```

`/ready` verifica conectividad SQL con el writer. Después, consulta
`/api/v1/sedes` y una zona/plaza con datos de prueba. Un `200` de `/ready` no
demuestra todavía que se haya procesado un mensaje IoT.

## 3. IoT Core, SQS y worker

Usa una cola SQS **Standard** y una DLQ Standard con redrive policy; configura
la retención de la DLQ más larga que la cola principal. El rol IAM de EC2 para
el worker requiere `sqs:ReceiveMessage`, `sqs:DeleteMessage` y
`sqs:ChangeMessageVisibility` sobre la cola principal. La regla IoT requiere
su propio rol con `sqs:SendMessage`. Evita claves AWS estáticas en `.env.cloud`.
El action SQS de AWS IoT Core no admite FIFO ni garantiza orden; la base
protege idempotencia y eventos fuera de orden.

Con el tópico `parkflow/{cliente_id}/{sede_id}/{sensor_id}/state`, la regla SQL
de referencia es:

```sql
SELECT *, topic(2) AS topic_cliente_id,
          topic(3) AS topic_sede_id,
          topic(4) AS topic_sensor_id
FROM 'parkflow/+/+/+/state'
```

Configura la acción SQS con `useBase64=false`; el worker espera un cuerpo JSON
directo. El mensaje original debe incluir `event_id`, `sensor_id`, `estado`
(`libre` u `ocupado`) y `observed_at` ISO 8601 con zona horaria. La regla añade
los tres campos `topic_*`. Restringe cada certificado/política IoT al cliente
MQTT y tópico permitidos; prueba con la identidad del sensor, además de una
publicación de operador. El worker contrasta el tópico y el sensor con las
relaciones en PostgreSQL.

Para la aceptación cloud, usa una plaza y sensor registrados de prueba:

1. Publica un evento nuevo `ocupado` con hora UTC actual. Confirma en logs del
   worker `telemetry_message_processed` y comprueba que el historial tiene un
   evento y el GET público muestra `ocupado` antes de 90 segundos.
2. Reenvía exactamente el mismo `event_id`; confirma `duplicate` y que el
   historial continúa con una sola fila para ese sensor/evento.
3. Publica otro `event_id` con una observación anterior; comprueba que no
   retrocede el estado vigente. Pasados más de 90 segundos sin lectura válida,
   comprueba `sin_datos`.
4. Envía un mensaje inválido de prueba y comprueba su llegada a DLQ según el
   `maxReceiveCount` configurado. No publiques cuerpos ni identificadores
   sensibles en logs o capturas.
5. Verifica las alarmas de retraso de SQS, DLQ y `/ready` según
   `docs/AWS_SQS.md`, así como la entrega de las notificaciones.

Registra fecha, región, versión, revisión Alembic, resultados HTTP, estado de
colas y evidencia SQL sin secretos. Esto distingue la prueba local con Boto3
simulado de la ruta IoT/SQS real. La carga sostenida de ingesta fue omitida por
indicación del usuario y no se considera verificada.

Fuentes: [TLS de RDS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/PostgreSQL.Concepts.General.SSL.html),
[acción SQS de IoT](https://docs.aws.amazon.com/iot/latest/developerguide/sqs-rule-action.html),
[función `topic()`](https://docs.aws.amazon.com/iot/latest/developerguide/iot-sql-functions.html),
[SELECT de IoT](https://docs.aws.amazon.com/iot/latest/developerguide/iot-sql-select.html),
[políticas de Things](https://docs.aws.amazon.com/iot/latest/developerguide/thing-policy-variables.html),
[DLQ de SQS](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html).
