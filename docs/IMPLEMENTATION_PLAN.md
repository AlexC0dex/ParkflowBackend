# Plan de implementación de ParkFlow Backend MVP

## Hallazgos y decisiones

- No había backend, DDL independiente, migraciones ni Docker Compose al iniciar
  el trabajo. Se encontró PostgreSQL local activo durante esta continuación.
- La base `parkflow.public` contiene las siete tablas esperadas. Su estructura
  quedó inspeccionada y mapeada en `app/models/current.py`; la matriz de
  columnas y diferencias está en `docs/SCHEMA_INSPECTION.md` y
  `docs/SCHEMA_COMPATIBILITY.md`.
- El PDF documenta la arquitectura relacional, pero no determina la semántica
  UTC de los timestamps sin zona que están instalados. Se conservan y se
  agregan columnas explícitas con zona horaria para la operación nueva.
- `CC54_PC4_1ACC0054_202610.docx` se encontró en Descargas y se leyó íntegro.
  Exige una capa de aplicación cloud y entregables académicos de red,
  presupuesto y referencias; no define contratos HTTP ni estructura SQL.
  `references/ParkFlow_Propuesta_Cambios_Arquitectura_Datos.docx` se añadió
  después y se revisó íntegro. Recomienda RDS PostgreSQL Single-AZ como primera
  validación cloud y Multi-AZ DB Cluster solo si presupuesto y compatibilidad
  lo justifican; exige distinguir diseño de evidencia desplegada. La
  especificación Markdown sigue siendo la fuente principal del contrato API.
- La cuenta local actual tiene 2 clientes, 2 sedes, 2 zonas, 3 plazas,
  3 sensores, 2 eventos y 2 usuarios. No se encontraron capacidades
  negativas, códigos repetidos por zona ni relaciones huérfanas en las
  verificaciones realizadas.
- No se crean recursos AWS. El worker usa Boto3 y el chain de credenciales por
  defecto, diseñado para rol IAM en EC2.

## Arquitectura propuesta

FastAPI/Pydantic v2 expone contratos `/api/v1`; los repositorios SQLAlchemy
separan consultas y escritura transaccional; el worker SQS corre en proceso y
contenedor independiente. `DATABASE_URL_WRITER` sirve para escrituras y
lecturas consistentes; `DATABASE_URL_READER` queda reservado a lecturas que
acepten retraso. Caddy termina HTTPS en despliegues configurados. PostgreSQL
puede ser local o RDS sin alterar contratos HTTP.

## Fases

1. **PF-MVP-01 — API versionada:** implementada y validada con Conda; health,
   readiness, OpenAPI, CORS, errores y contratos tienen pruebas. La API
   conectada responde `/health`, `/ready` y `/openapi.json` con HTTP 200.
   El smoke desde otro contenedor verificó health, readiness, OpenAPI, sedes,
   CORS y error 404 con la API conectada en Docker Compose.
2. **PF-MVP-07 — Persistencia:** el esquema vivo se contrastó; se añadieron
   modelo instalado, baseline para bases nuevas y una revisión aditiva para
   instalaciones existentes. Se creó un backup privado, se adoptó el baseline
   y se aplicó la ampliación. `alembic current` y la comparación del esquema
   objetivo coinciden. También se aplicó la cadena completa desde cero en un
   esquema PostgreSQL aislado y se verificaron las tablas, revisión y triggers
   de auditoría. La prueba revirtió y reaplicó la revisión aditiva, confirmando
   que se conservan las filas legacy; el esquema temporal se eliminó. El usuario
   ensayó reinicio de DB y restore en Docker conservando `plazas/max_id=600:600`.
3. **PF-MVP-02 a PF-MVP-05 — Disponibilidad:** rutas y repositorio PostgreSQL
   implementados. El contrato de frescura depende de `ultima_observacion_at`;
   plazas existentes se consideran `sin_datos` hasta recibir telemetría nueva.
   Tras migrar, las rutas reales de sedes, zonas, plazas, filtros y ocupación
   responden correctamente con los datos actuales. El smoke HTTP desde Docker
   recorrió 300 plazas en dos zonas y validó los contratos de disponibilidad.
   La integración ampliada de sede inactiva y sensor de estado desconocido pasó
   también en Docker Compose.
4. **PF-MVP-06 — Telemetría:** consumidor SQS long polling, validación de
   tópico/sensor, idempotencia, orden y transacción implementados. Nueve pruebas
   unitarias enfocadas y nueve pruebas de integración PostgreSQL pasan; estas
   últimas se ejecutaron en PostgreSQL 16 temporal vía Podman Compose y verifican
   escritura atómica, duplicados secuenciales/concurrentes, eventos fuera de
   orden, rollback, frescura, sensor inactivo, consultas administrativas,
   contratos API y migraciones. La prueba Boto3 con Stubber verifica la firma
   de SQS sin red. Una décima integración encadena Boto3 simulado, worker,
   PostgreSQL y lectura API; el usuario la ejecutó en Docker Compose y la
   suite de integración terminó con **10 passed**. Falta validar la cola/DLQ e
   identidad IoT en AWS. La carga sostenida se omite por indicación del usuario.
5. **PF-MVP-08 — Administración:** JWT/Argon2id, autorización por cliente y
   límite de intentos implementados. Se inicializó la cuenta ADMIN existente
   con una contraseña temporal privada; login, sede propia y rechazo 401/403
   se verificaron contra PostgreSQL. Una prueba concurrente del límite de
   intentos pasa en Conda; el usuario reconstruyó el API con ese cambio.
6. **PF-MVP-09 y PF-MVP-10 — Operación y seguridad:** Docker, Compose,
   healthchecks, logs estructurados, configuración CORS y Caddy están en el
   repositorio. Podman construyó los targets `test`/`runtime`; la imagen runtime
   respondió health/OpenAPI/readiness como se esperaba. El proyecto temporal de
   integración Compose también pasó PostgreSQL, pero se tuvo que omitir su
   healthcheck por una limitación de permisos del runtime Podman rootless. El
   usuario ejecutó después el perfil `test` con Docker Engine: PostgreSQL quedó
   saludable y las nueve integraciones pasaron. Reconstruyó API/worker y el
   smoke HTTP desde `test` pasó contra la API conectada. API, DB y worker
   figuraban saludables en `docker compose ps`. El ensayo de
   persistencia/backup/restore pasó. Después del reinicio de DB, el usuario
   reconstruyó API y el smoke HTTP volvió a pasar; el worker siguió saludable
   como proceso, sin validar SQS. El override `compose.cloud.yaml` monta la CA
   de RDS y deja solo 80/443 de Caddy publicados; `.env.cloud.example` y
   `docs/CLOUD_DEPLOYMENT.md` preparan la primera prueba RDS Single-AZ.
   Falta TLS real y configurar IAM/IoT/RDS en el entorno AWS del usuario.

## Contradicciones y límites pendientes

- El informe académico dimensiona 300 sensores/600 mensajes por minuto en una
  sede; el Markdown de backend especifica 600 sensores/1.200 mensajes por
  minuto en dos sedes. Se conserva la cifra del Markdown.
- El contexto del modelo compartido en la conversación se registró en
  `docs/DATA_MODEL_CONTEXT.md`. El DOCX de arquitectura de datos ya está en
  `references/` y no contradice el contrato HTTP del Markdown. Su criterio de
  aceptación sugiere demostrar una modificación hecha por FastAPI; el contrato
  P0 del MVP define las escrituras de telemetría en el worker y no incluye un
  endpoint público de escritura. La evidencia cloud será el evento del worker
  persistido en RDS y consultable por FastAPI, sin ampliar la superficie HTTP.
  Las correcciones de subredes/Packet Tracer y del informe son tareas del
  despliegue y entrega académica, no cambios en el esquema SQL instalado.
- Para otros entornos, las migraciones siguen siendo manuales y requieren
  backup/revisión. La base local de este desarrollo está en la revisión head.
- El socket del Docker Engine del host sigue inaccesible para Codex, aunque el
  usuario levantó Compose desde su terminal. Como alternativa, Podman construyó
  las imágenes y ejecutó la suite contra PostgreSQL temporal. Se verificó por
  HTTP el API publicado: health,
  readiness, OpenAPI, lista vacía, CORS, 404 y 422. El estado detallado de
  contenedores/volúmenes y las pruebas de reinicio requieren su terminal.
- PF-NF-01, PF-NF-02 y PF-NF-05 requieren mediciones/capacidad/cloud que no se
  pueden inferir de pruebas unitarias ni de una conexión local.
