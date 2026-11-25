# ParkFlow Backend MVP

Backend MVP de ParkFlow. Incluye sondas operativas, contratos HTTP versionados,
autenticación Argon2id/JWT, consumidor SQS, procesamiento transaccional de
telemetría, conexiones writer/reader y migraciones Alembic incrementales. El
esquema PostgreSQL local fue inspeccionado y la revisión aditiva se aplicó
después de crear un backup privado.

## Requisitos

- Python 3.12 para la imagen de aplicación.
- Docker Engine y Docker Compose v2 para el modo contenedorizado.

## Entorno Python con Conda

```console
conda env create -f environment.yml
conda activate parkflow
pytest -q
```

## Arranque contra PostgreSQL instalado en el host

1. Usa Conda: `conda env create -f environment.yml` y `conda activate parkflow`.
2. Copia `.env.example` a `.env`; configura la URL de tu PostgreSQL host en
   `DATABASE_URL_WRITER` y una clave aleatoria de al menos 32 caracteres en
   `JWT_SECRET_KEY`. No compartas `.env` ni lo subas al repositorio.
3. Ejecuta `uvicorn app.main:app --reload --host 127.0.0.1 --port 8000`.
4. Comprueba `/health`, `/ready` y `/openapi.json` en
   `http://127.0.0.1:8000`.

## Arranque contenedorizado con PostgreSQL local

1. Configura `POSTGRES_PASSWORD` y `JWT_SECRET_KEY` en `.env`.
2. Ejecuta `docker compose -f compose.yaml -f compose.local.yaml --profile local up --build -d`.
   El override dirige API y worker al PostgreSQL aislado del servicio `db`.
3. En una base nueva y vacía, ejecuta manualmente:
   `docker compose -f compose.yaml -f compose.local.yaml --profile local run --rm api alembic upgrade head`.
4. Comprueba `/health`, `/ready` y `/openapi.json`.

No se ejecutan migraciones automáticamente al iniciar API o worker. Si el
volumen Docker ya tiene datos, revisa su esquema antes de usar el baseline.

El override local publica la API solo en loopback para desarrollo. PostgreSQL
no publica su puerto. En cloud, `compose.cloud.yaml` monta el certificado CA de
RDS y Caddy es el único servicio que publica puertos. Sigue
[la guía mínima de AWS](docs/CLOUD_DEPLOYMENT.md) para desplegar solo la API
con EC2, RDS y HTTPS; la ingesta IoT/SQS queda fuera de ese primer despliegue.
No reutilices la configuración local de `.env` para producción.
Para crear únicamente la base PostgreSQL, consulta la
[guía rápida de RDS](docs/AWS_POSTGRES_QUICKSTART.md).

## Pruebas

Con Python 3.12 y las dependencias instaladas, ejecuta `pytest -q`. Las pruebas de readiness usan SQLite en memoria y no requieren una instancia PostgreSQL.

Las pruebas de integración PostgreSQL cubren telemetría, disponibilidad,
autenticación administrativa, contratos FastAPI y migraciones. Usan esquemas
aleatorios aislados que se eliminan al finalizar. Para ejecutarlas contra la
base local de Compose (sin modificar `public`), usa el servicio de test:

```console
sudo docker compose -f compose.yaml -f compose.local.yaml --profile local --profile test run --build --rm test
```

No configures `PARKFLOW_TEST_DATABASE_URL` contra producción; la fixture necesita
permiso para crear y eliminar su propio esquema de prueba.

Para comprobar la API desde un contenedor distinto después de actualizar API
y worker, ejecuta:

```console
sudo docker compose -f compose.yaml -f compose.local.yaml --profile local up -d --build api worker
sudo docker compose -f compose.yaml -f compose.local.yaml --profile local --profile test run --build --rm --no-deps test python tests/smoke/http_container_smoke.py --base-url http://api:8000 --origin http://localhost:3000
```

El smoke test solo lee: exige `/health` y `/ready` 200, OpenAPI y sedes 200,
preflight CORS 200 con el origen configurado y un 404 con error JSON estándar.
No modifica PostgreSQL ni elimina el volumen local.

Con sedes y plazas cargadas, verifica además los contratos de disponibilidad
desde otro contenedor. Recorre todas las páginas de plazas de una sede activa
con plazas; falla si no hay datos suficientes para hacer la comprobación:

```console
sudo docker compose -f compose.yaml -f compose.local.yaml --profile local --profile test run --build --rm --no-deps test python -m tests.smoke.availability_container_smoke --base-url http://api:8000
```

El comando solo realiza lecturas HTTP; no altera la base de datos.

Para comprobar persistencia y restauración en el PostgreSQL de Compose, con
al menos una plaza cargada, ejecuta desde la raíz del repositorio:

```console
sudo bash tests/smoke/persistence_container_smoke.sh
```

El ensayo reinicia `db`, crea un respaldo y una base temporal, compara las
plazas antes/después y elimina los recursos temporales. Conserva la base y el
volumen originales. Consulta [la guía de operación](docs/OPERATIONS.md) para
respaldos permanentes y recuperación.

Para medir PF-NF-01 contra un entorno de prueba con sedes y plazas precargadas,
ejecuta `python tests/load/http_read_load.py`. Por defecto genera 200 clientes
concurrentes y cinco lecturas por cliente, mide p50/p95 y tasa de errores, y
espera hasta 30 segundos a que `/ready` responda antes de empezar el cronómetro.
Solo informa aceptación si el endpoint devuelve datos y cumple las metas. No lo
ejecutes contra una base vacía si buscas validar rendimiento representativo.

### Datos sintéticos para Compose

El script `app.scripts.seed_demo_data` carga de forma repetible un cliente demo,
dos sedes, cuatro zonas, 600 plazas/sensores y 596 eventos sintéticos (300
plazas por sede). Crea lecturas frescas libres/ocupadas y un sensor inactivo
por zona para que la API muestre `sin_datos`. Este tamaño sirve como fixture
funcional basado en el escenario de dimensionamiento, aunque no equivale a una
prueba sostenida de 1.200 mensajes/minuto. Solo inserta o actualiza las filas
marcadas `PF-DEMO`; no borra filas y no lee ni copia la base PostgreSQL del
host. Ejecútalo únicamente contra la base de desarrollo de Compose:

```console
sudo docker compose -f compose.yaml -f compose.local.yaml --profile local exec -T api python -m app.scripts.seed_demo_data
```

Después de cargarla, establece una contraseña Argon2id para la cuenta sintética
si quieres probar autenticación. Este comando solicita la contraseña sin
mostrarla ni ponerla en el historial:

```console
sudo docker compose -f compose.yaml -f compose.local.yaml --profile local exec api python -m app.scripts.set_user_password --email admin.demo@parkflow.invalid
```

Luego, con Conda activado, ejecuta la carga HTTP desde la máquina host:

```console
python tests/load/http_read_load.py --base-url http://127.0.0.1:8000
```

Los IDs generados se imprimen como JSON para consultar las rutas. El seed es
idempotente: repetirlo refresca las filas sintéticas y no duplica eventos.

## Configuración

| Variable | Uso |
| --- | --- |
| `APP_ENV` | Entorno; desactiva `/docs` por defecto en `production` cuando `ENABLE_API_DOCS` no está fijada. |
| `DATABASE_URL_WRITER` | PostgreSQL principal usado por readiness y futuras escrituras/lecturas consistentes. |
| `DATABASE_URL_READER` | Conexión opcional para lecturas tolerantes a retrasos. Si se omite, usa el writer. |
| `API_WORKERS` | Procesos Uvicorn de API en Compose (1 por defecto para mantener el limitador de login local consistente). |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT_SECONDS` | Tamaño y espera del pool async por proceso API (20 + 10 conexiones por defecto). Multiplica el máximo por procesos API/réplicas y mantén el total por debajo de `max_connections` PostgreSQL/RDS. |
| `ALLOWED_ORIGINS` | Orígenes CORS separados por comas. |
| `ENABLE_API_DOCS` | Override opcional de `/docs` y `/redoc`; vacío usa la regla de `APP_ENV`. Si tu `.env` anterior contiene `true`, cambia a `false` o elimínala al pasar a producción. `/openapi.json` se mantiene disponible. |
| `JWT_SECRET_KEY` | Clave aleatoria de al menos 32 caracteres para firmar JWT; establece un valor y no lo publiques. Puede generarse con `python -c "import secrets; print(secrets.token_urlsafe(48))"`. |
| `JWT_EXPIRE_MINUTES` | Duración del token administrativo (por defecto 60). |
| `AUTH_MAX_ATTEMPTS` | Intentos inválidos antes del límite temporal (por defecto 5). |
| `AUTH_ATTEMPT_WINDOW_SECONDS` | Ventana de limitación por origen (por defecto 60 s). |
| `AWS_REGION`, `SQS_QUEUE_URL` | Región y URL de la cola SQS; cola vacía deja el worker idle. |
| `SQS_WAIT_TIME_SECONDS`, `SQS_VISIBILITY_TIMEOUT`, `SQS_MAX_MESSAGES` | Parámetros de long polling y recepción del worker. |
| `STALE_AFTER_SECONDS` | Umbral para devolver `sin_datos` (por defecto 90 s). |
| `ACTIVE_SITE_STATUSES`, `ACTIVE_SENSOR_STATUSES`, `ACTIVE_USER_STATUSES` | Valores separados por comas que identifican estados activos en el esquema. |

`/health` comprueba solo que el proceso responde. `/ready` ejecuta `SELECT 1`
en el writer y devuelve 503 si PostgreSQL no responde. `app/models/current.py`
representa el esquema inspeccionado antes de migrar; `app/models/proposed.py`
representa el esquema posterior a las revisiones Alembic.

El healthcheck del worker confirma que el proceso sigue vivo. Cuando
`SQS_QUEUE_URL` está vacío, el worker permanece inactivo; un estado Docker
`healthy` no demuestra conectividad con SQS ni procesamiento IoT.

El selector `app.state.async_database_engines` expone motores `writer` y
`reader` y `session_factory(...)` para la API. Las consultas públicas y
administrativas usan writer por consistencia inmediata; `DATABASE_URL_READER`
está disponible para consultas futuras que toleren retraso. El worker usa un
motor síncrono independiente.

Con PostgreSQL disponible, `python -m app.scripts.inspect_schema` genera un
informe de metadatos. `python -m app.scripts.check_model_compatibility`
compara el esquema instalado y `python -m app.scripts.check_model_compatibility
--target` comprueba el esquema posterior a migraciones.

## Migraciones y cuentas administrativas

En la base existente, revisa `docs/SCHEMA_COMPATIBILITY.md`, toma un backup,
adopta el baseline con `alembic stamp 0000_legacy_schema` solo después de
verificarlo y luego ejecuta `alembic upgrade head` manualmente. Nunca se
ejecuta DDL de forma automática al arrancar.

El esquema actual no almacena contraseñas. Después de migrar, inicializa cada
cuenta de forma interactiva, sin incluir el secreto en el historial del shell:
`python -m app.scripts.set_user_password --email admin@ejemplo.com`.

## Rutas actuales

| Método | Ruta | Respuesta |
| --- | --- | --- |
| GET | `/health` | `{"status":"ok"}` si el proceso está activo. |
| GET | `/ready` | `{"status":"ok"}` si PostgreSQL responde; error JSON estandarizado con 503 si no. |
| GET | `/openapi.json` | Esquema OpenAPI. |
| GET | `/docs` | Swagger UI según configuración. |
| GET | `/api/v1/sedes` | Sedes paginadas con resumen de disponibilidad. |
| GET | `/api/v1/sedes/{sede_id}/zonas` | Zonas y disponibilidad de la sede. |
| GET | `/api/v1/zonas/{zona_id}/plazas` | Plazas paginadas; filtro `estado=libre|ocupado|sin_datos`. |
| GET | `/api/v1/sedes/{sede_id}/ocupacion` | Totales y porcentaje sobre lecturas vigentes. |
| POST | `/api/v1/auth/login` | Valida credenciales Argon2id y devuelve JWT de corta duración. |
| GET | `/api/v1/admin/sedes/{sede_id}/resumen` | Ocupación y eventos recientes, limitado al cliente del administrador. |

### Ejemplos de solicitudes y respuestas

Listar sedes activas con paginación:

```console
curl "http://127.0.0.1:8000/api/v1/sedes?limit=50&offset=0"
```

```json
{
  "items": [
    {
      "id": "12",
      "nombre": "Sede Centro",
      "direccion": "Av. Principal 100",
      "capacidad_total": 300,
      "plazas_libres": 168,
      "plazas_ocupadas": 126,
      "plazas_sin_datos": 6,
      "actualizado_en": "2026-11-22T19:00:00Z"
    }
  ],
  "total": 1,
  "limit": 50,
  "offset": 0
}
```

Consultar plazas sin datos en una zona:

```console
curl "http://127.0.0.1:8000/api/v1/zonas/4/plazas?estado=sin_datos&limit=50&offset=0"
```

```json
{
  "items": [
    {
      "id": "501",
      "codigo": "S1-017",
      "estado": "sin_datos",
      "actualizado_en": "2026-11-22T18:57:00Z",
      "sensor_operativo": false
    }
  ],
  "total": 1,
  "limit": 50,
  "offset": 0
}
```

Iniciar sesión administrativa (reemplaza los valores de ejemplo por una cuenta
inicializada; no escribas contraseñas reales en scripts o logs):

```console
curl -X POST "http://127.0.0.1:8000/api/v1/auth/login" \
  -H "Content-Type: application/json" \
  -d '{"email":"admin@ejemplo.com","password":"<contraseña>"}'
```

```json
{"access_token":"<JWT>","token_type":"bearer","expires_in":3600}
```

Consultar un resumen administrativo con ese token:

```console
curl "http://127.0.0.1:8000/api/v1/admin/sedes/12/resumen" \
  -H "Authorization: Bearer <JWT>"
```

```json
{
  "sede_id": "12",
  "capacidad_total": 300,
  "libres": 168,
  "ocupadas": 126,
  "sin_datos": 6,
  "porcentaje_ocupacion": 42.86,
  "actualizado_en": "2026-11-22T19:00:00Z",
  "eventos_ultimas_24h": 85
}
```

Las fechas de ejemplo están en UTC y terminan en `Z`. Los IDs son de muestra;
el backend entrega los identificadores reales de PostgreSQL como cadenas.

Los endpoints públicos documentan sus contratos en OpenAPI. La base PostgreSQL
host inspeccionada y la base vacía del perfil local fueron migradas manualmente
a `head`. En la sesión se comprobó que la API Compose respondió a las rutas de
salud y a la lista de sedes. Antes de conectar otro entorno, inspecciona el
esquema, toma un backup y aplica las migraciones manualmente.

El límite de intentos de login es por proceso y combinación de origen/cuenta;
despliegues con varias réplicas necesitan un contador compartido. Los detalles
de redrive/IAM SQS están en [`docs/AWS_SQS.md`](docs/AWS_SQS.md).

Los procedimientos de backup, restauración local y despliegue con RDS están en
[`docs/OPERATIONS.md`](docs/OPERATIONS.md). El ensayo en Docker reinició `db`,
restauró un dump en una base desechable y conservó la huella de plazas
`600:600`. El smoke HTTP posterior confirmó que la API volvió a responder y
el worker permaneció saludable como proceso; eso no comprueba SQS. El ensayo
no equivale a una restauración en RDS.

Para detener el stack de desarrollo sin eliminar su base de datos local, ejecuta
en una terminal del host:

```console
sudo docker compose -f compose.yaml -f compose.local.yaml --profile local down --remove-orphans
```

No añadas `-v`: el volumen `postgres_data` contiene la base persistente.
Codex no tiene acceso al socket Docker de este entorno para detener el stack
por ti. Las credenciales temporales del administrador están en
`/tmp/parkflow-admin-bootstrap.txt`; cópialas a tu gestor seguro y elimina ese
archivo cuando confirmes que puedes iniciar sesión.

Consulta [`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md) para
el estado y evidencia de cada requisito, [`docs/SCHEMA_COMPATIBILITY.md`](docs/SCHEMA_COMPATIBILITY.md)
para diferencias/migraciones y [`docs/SCHEMA_INSPECTION.md`](docs/SCHEMA_INSPECTION.md)
para el esquema PostgreSQL inspeccionado.

Ejemplo de error 503:

```json
{"error":{"code":"DEPENDENCY_UNAVAILABLE","message":"Una dependencia crítica no está disponible.","details":{}}}
```

Ejemplo de comprobación HTTP:

```console
$ curl -i http://127.0.0.1:8000/health
HTTP/1.1 200 OK
{"status":"ok"}

$ curl -i http://127.0.0.1:8000/ready
HTTP/1.1 200 OK
{"status":"ok"}
```
