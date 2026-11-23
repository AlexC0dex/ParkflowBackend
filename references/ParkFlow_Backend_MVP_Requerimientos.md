# ParkFlow — Especificación de requisitos del backend (MVP)

**Versión:** 1.0 · **Estado:** especificación para implementación · **Ámbito:** capa de aplicación y contrato con frontend.

> **Objetivo.** Construir un servicio que reciba telemetría de sensores IoT, mantenga la disponibilidad vigente de plazas de estacionamiento y la exponga mediante una API HTTPS consumible por una futura aplicación web o móvil. **No se incluyen reservas ni pagos.**

## 1. Contexto y supuestos de diseño

### 1.1 Capacidades ya definidas para ParkFlow

- El servicio atiende establecimientos (clientes) con una o varias **sedes**; cada sede se divide en **zonas**, que contienen **plazas** monitorizadas por **sensores**.
- Cada sensor publica si su plaza está **libre** u **ocupada** mediante **MQTT/TCP/IP**, con un envío de dimensionamiento cada **30 segundos**.
- La persistencia existente se organiza conceptualmente en `Cliente`, `Sede`, `Zona`, `Plaza`, `Sensor`, `Telemetria_Evento` y `Usuario`, con **PostgreSQL** como motor relacional.
- La aplicación requiere una consulta de disponibilidad por sede y zona y un **resumen administrativo básico**.
- Se adopta **AWS IoT Core** para la entrada de mensajes MQTT; **HTTP/HTTPS** para la consulta desde frontend.
- Escenario base: **300 sensores y 100 usuarios concurrentes por sede**; simulación de **2 sedes**: 600 sensores, **1 200 mensajes/minuto**, **1 728 000 mensajes/día**. Estas cantidades son **supuestos de dimensionamiento**, no resultados de pruebas.

### 1.2 Decisiones de implementación propuestas (no representan funciones ya construidas)

| Componente | Decisión MVP | Motivo |
|---|---|---|
| Lenguaje | **Python 3.12** | Ecosistema de servicios web e integración IoT. |
| Framework HTTP | **FastAPI** + Pydantic v2 | Validación de entradas y OpenAPI para el frontend. |
| Servidor ASGI | **Uvicorn** | Ejecución HTTP dentro del contenedor. |
| Acceso SQL | SQLAlchemy 2 + `psycopg` 3 | Separación de lógica y consultas transaccionales. |
| Versionado de esquema | Alembic | Migraciones reproducibles, adaptadas al modelo existente. |
| Base de datos | PostgreSQL 16 como referencia para desarrollo/despliegue | Conserva la tecnología ya elegida; las tablas reales deberán verificarse antes de migrar. |
| Entrada IoT | AWS IoT Core → regla IoT → **Amazon SQS Standard** → **worker Python** | Procesamiento desacoplado y reintentos controlados. |
| SDK AWS | Boto3 | Consumo de SQS con rol IAM de la instancia. |
| Autenticación | JWT de corta duración para administradores; contraseñas con Argon2id | Control de acceso sin exponer consultas administrativas. |
| API pública | Endpoints de lectura de disponibilidad, sin cuenta en MVP | Consulta de ocupación no requiere datos personales. |
| Empaquetado | **Docker**, orquestación **Docker Compose** | Misma unidad de despliegue para desarrollo y nube. |
| Servidor nube | AWS EC2 + Ubuntu Server 24.04 LTS + Caddy (HTTPS) | Compatible con la arquitectura propuesta y operación sencilla del MVP. |

**Límite de alcance:** AWS IoT Core y SQS son servicios administrados y **no** se ejecutan dentro de Docker. Deben ejecutarse en contenedores Docker la API, el worker, el proxy HTTPS y, si se adopta el despliegue autocontenido, PostgreSQL. En una evolución posterior, la base puede moverse a RDS sin cambiar el contrato HTTP.

### 1.3 Arquitectura lógica mínima

```text
[Sensores] -- MQTT/TLS 8883 --> [AWS IoT Core]
                                      |
                              [Regla IoT SQL]
                                      v
                                [SQS Standard] ---> [SQS DLQ]
                                      |
                                  AWS SDK / IAM
                                      v
                              [Worker Python Docker]
                                      |
                                [PostgreSQL]
                                      ^
                                      |
[Frontend futuro] -- HTTPS 443 --> [Caddy Docker] --> [FastAPI Docker]
```

**Regla de diseño:** el frontend **no** se conecta directamente a MQTT, SQS ni PostgreSQL. Solo utiliza la API HTTPS documentada por OpenAPI.

## 2. Convenciones compartidas y criterios globales

| Elemento | Contrato obligatorio |
|---|---|
| Prefijo API | `/api/v1` (excepto `/health` y `/ready`). |
| Formato | JSON UTF-8; cabecera `Content-Type: application/json`. |
| Fechas | ISO 8601 en **UTC**, por ejemplo `2026-11-22T14:00:00Z`. |
| IDs | Identificadores estables del modelo de datos existente; representarlos como cadenas JSON, aunque la BD use enteros o UUID. |
| Estados publicados por el sensor | `libre` / `ocupado`. |
| Estados calculados que consume frontend | `libre` / `ocupado` / `sin_datos`. |
| Frescura | Si no hay reporte válido en **90 s** (configurable), exhibir `sin_datos` (no contar como libre). |
| Contrato de errores | `{"error":{"code":"...","message":"...","details":{}}}`. |
| Paginación | `limit` (1–100; valor por defecto 50) y `offset` (≥0); incluir `total`, `limit` y `offset`. |
| Ordenación estable | Por identificador o código de plaza; incluirla en pruebas. |
| Versionado | Cambios incompatibles requieren nueva versión de API, no modificar silenciosamente `/api/v1`. |
| CORS | Solo orígenes configurados para el frontend; no usar `*` junto a credenciales. |
| Sede ausente | 404; parámetros inválidos 422; acceso administrativo no autorizado 401/403; errores internos 500 sin filtración de trazas. |

**Definition of Done (DoD) transversal — aplica a todos los requisitos P0:** código revisado; pruebas automatizadas positivas y negativas; respuesta conforme a OpenAPI; variables y secretos fuera del repositorio; logs sin datos confidenciales; ejecución con `docker compose`; y evidencia reproducible de la aceptación. No basta con declarar que un endpoint existe.

## 3. Requisitos funcionales obligatorios (P0)

### PF-MVP-01 — Proyecto FastAPI y API versionada

**Historia:** Como desarrollador de frontend, quiero endpoints HTTP definidos y documentados para integrar interfaces sin conocer la implementación del backend.

**Criterios:** aplicar estructura por capas `api/`, `schemas/`, `services/`, `repositories/`, `models/`, `core/`; generar OpenAPI; configurar CORS mediante variables; endpoints `/health` y `/ready` con propósitos diferentes.

**DoD:**
- [ ] `GET /health` devuelve **200** y `{"status":"ok"}` cuando el proceso API está activo (sin depender de la base).
- [ ] `GET /ready` devuelve **200** únicamente si la dependencia SQL crítica responde; si no, devuelve **503**.
- [ ] `/openapi.json` describe rutas, estructuras, códigos y ejemplos de error; `/docs` accesible solo según configuración del entorno.
- [ ] Un cliente HTTP puede invocar los endpoints desde un contenedor distinto y desde un frontend de prueba con CORS permitido.

### PF-MVP-02 — Lectura de sedes disponibles

**Historia:** Como conductor, quiero listar las sedes habilitadas para seleccionar dónde consultar plazas.

**Endpoint:** `GET /api/v1/sedes?limit=50&offset=0`.

**DoD:**
- [ ] Devuelve únicamente sedes activas, cada una con `id`, `nombre`, `direccion` (si existe), `capacidad_total`, `plazas_libres`, `plazas_ocupadas`, `plazas_sin_datos` y `actualizado_en`.
- [ ] La respuesta incluye metadatos de paginación y está ordenada de manera determinista.
- [ ] Los totales respetan la regla de frescura (no interpretan `sin_datos` como libre).
- [ ] En lista vacía responde 200 con `items: []`, no 500.

### PF-MVP-03 — Lectura de zonas por sede

**Historia:** Como conductor, quiero ver la distribución de disponibilidad por zona o sótano de una sede.

**Endpoint:** `GET /api/v1/sedes/{sede_id}/zonas`.

**DoD:**
- [ ] La sede se valida; la inexistente devuelve 404.
- [ ] Cada zona muestra `id`, `nombre`, `capacidad_total`, `plazas_libres`, `plazas_ocupadas` y `plazas_sin_datos`.
- [ ] La suma de zonas concuerda con la vista agregada de la sede cuando se consulta el mismo estado de datos.
- [ ] Respuesta y estados siguen exactamente los esquemas publicados en OpenAPI.

### PF-MVP-04 — Lectura de plazas por zona

**Historia:** Como conductor, quiero identificar plazas libres o sin señal en una zona.

**Endpoint:** `GET /api/v1/zonas/{zona_id}/plazas?estado=libre&limit=50&offset=0` (el filtro `estado` es opcional).

**DoD:**
- [ ] Cada plaza muestra `id`, `codigo`, `estado`, `actualizado_en` y `sensor_operativo` cuando el dato exista.
- [ ] Se admiten filtros `libre`, `ocupado`, `sin_datos`, más paginación; se rechaza un filtro inválido con 422.
- [ ] Las plazas sin reporte reciente aparecen como `sin_datos`, y no como `libre`.
- [ ] No se entregan MAC, series de sensores ni datos sensibles al frontend público.

### PF-MVP-05 — Resumen de ocupación por sede

**Historia:** Como usuario, quiero visualizar cuántas plazas están libres, ocupadas o sin datos, sin calcularlo en el frontend.

**Endpoint:** `GET /api/v1/sedes/{sede_id}/ocupacion`.

**DoD:**
- [ ] Devuelve `capacidad_total`, `libres`, `ocupadas`, `sin_datos`, `porcentaje_ocupacion`, `actualizado_en`.
- [ ] `capacidad_total = libres + ocupadas + sin_datos`; `porcentaje_ocupacion` se calcula sobre plazas con **dato válido** y retorna `null` si el denominador es cero.
- [ ] El contrato especifica el denominador, redondeo (2 decimales) y zona horaria UTC.
- [ ] Datos obtenidos desde PostgreSQL, no de una lista fija en memoria.

### PF-MVP-06 — Ingesta de telemetría y actualización del estado

**Historia:** Como plataforma, quiero transformar los mensajes IoT en el estado actual e historial de la plaza correspondiente.

**Canal:** regla AWS IoT Core → cola SQS Standard → proceso `worker` separado; **no es un endpoint HTTP público**.

**Tópico de referencia:** `parkflow/{cliente_id}/{sede_id}/{sensor_id}/state`.

**Mensaje original mínimo:**

```json
{
  "event_id": "evt-8e1df89b",
  "sensor_id": "sensor-001",
  "estado": "ocupado",
  "observed_at": "2026-11-22T14:00:00Z"
}
```

La regla IoT debe agregar atributos obtenidos del tópico (`topic_cliente_id`, `topic_sede_id`, `topic_sensor_id`) al JSON enviado a SQS. El servidor usa las relaciones **Sensor → Plaza → Zona → Sede → Cliente** de PostgreSQL; no confía en `plaza_id` definido por un sensor como fuente autoritativa.

**DoD:**
- [ ] El worker consume mensajes mediante **SQS long polling** y valida campos, estado, fecha, sensor registrado y correspondencia con el tópico autorizado.
- [ ] Una actualización válida escribe el evento histórico y actualiza la plaza dentro de una **transacción SQL**.
- [ ] La inserción es **idempotente** por `event_id`/sensor: mensajes duplicados no duplican historial ni alteran el conteo.
- [ ] Eventos antiguos pueden conservarse para auditoría según política, pero **no sobrescriben** una lectura más reciente (comparación de `observed_at`).
- [ ] El mensaje se elimina de SQS **solo después** de confirmar la transacción; errores transitorios se reintentan; un mensaje no procesable termina en **DLQ** según política.
- [ ] Un cambio `libre → ocupado` se refleja en los endpoints públicos y en PostgreSQL; un sensor inactivo pasa a `sin_datos` al superar el umbral.
- [ ] Se prueba con mensajes válidos, duplicados, fuera de orden, sensor inexistente y carga sostenida.

### PF-MVP-07 — Persistencia relacional y migraciones

**Historia:** Como administrador técnico, quiero guardar la información de manera consistente y reproducible.

**DoD:**
- [ ] El backend consulta y respeta las entidades existentes: cliente, sede, zona, plaza, sensor, telemetría y usuario. **No reemplazar ni renombrar tablas sin revisar el modelo real.**
- [ ] Se documentan expresamente diferencias entre el modelo lógico y el esquema SQL real antes de crear migraciones.
- [ ] Migraciones Alembic aplican en entorno vacío y permiten reinstalar la misma versión de la aplicación.
- [ ] Hay índices justificados para consultas por sede/zona y para `(sensor_id, observed_at)`; existe restricción de unicidad para la idempotencia de eventos.
- [ ] Se valida persistencia tras reiniciar contenedores: la información permanece en el volumen PostgreSQL.

### PF-MVP-08 — Inicio de sesión y autorización administrativa básica

**Historia:** Como administrador de un establecimiento, quiero consultar sus métricas sin acceder a datos internos de otros clientes.

**Endpoints:** `POST /api/v1/auth/login`; `GET /api/v1/admin/sedes/{sede_id}/resumen`.

**DoD:**
- [ ] El login valida credenciales del `Usuario` almacenado con hash seguro y entrega token JWT con expiración configurable; las contraseñas nunca se retornan.
- [ ] El resumen incluye ocupación actual y conteo básico de eventos de las últimas 24 h, sin gráficos complejos.
- [ ] Una cuenta solo accede a sedes del cliente al que pertenece; pruebas demuestran respuestas 401 (sin token) y 403 (sede de otro cliente).
- [ ] Hay límites de intentos de autenticación y no se registran contraseñas ni tokens en logs.
- [ ] Las rutas públicas de disponibilidad no exigen credenciales de administración.

### PF-MVP-09 — Despliegue reproducible en contenedores Docker

**Historia:** Como operador, quiero ejecutar la solución en una VM cloud sin instalar Python ni PostgreSQL manualmente en el host.

**DoD:**
- [ ] Existen `Dockerfile`, `.dockerignore`, `compose.yaml`, `Caddyfile`, `.env.example`, `requirements.txt` (con versiones verificadas) y un `README` de arranque.
- [ ] `docker compose up -d --build` inicia API, worker, proxy HTTPS y PostgreSQL (modalidad autocontenida).
- [ ] La API y PostgreSQL **no** publican 8000/5432 al exterior; solo Caddy publica 80/443.
- [ ] `restart: unless-stopped` y healthcheck / readiness permiten detectar fallos; secretos solo en configuración no versionada o servicio de secretos.
- [ ] Se dispone de prueba de reinicio, `docker compose logs`, copia de seguridad y procedimiento de actualización / recuperación.
- [ ] El worker usa **rol IAM asignado a EC2**, no claves AWS estáticas en `.env`.

### PF-MVP-10 — Seguridad y trazabilidad mínima

**Historia:** Como responsable del servicio, quiero identificar fallos y evitar exposición de información sensible.

**DoD:**
- [ ] API externa usa HTTPS con certificado válido y redirección HTTP→HTTPS; el servidor tiene puertos 22 (IP administrativa), 80 y 443 según necesidad.
- [ ] Los sensores se autentican ante AWS IoT Core con identidad y política MQTT restringidas por tópico; transporte TLS.
- [ ] Se implementan validaciones de JSON, límites de consulta, SQL parametrizado y CORS explícito.
- [ ] Los logs estructurados incluyen `request_id`, endpoint, código de respuesta, duración y resultado de procesamiento; no incluyen JWT, contraseñas ni cuerpos sensibles.
- [ ] Se monitorea el retraso en SQS y la DLQ; fallos de DB/cola tienen alerta manual o automática definida.

## 4. Contrato HTTP para frontend (propuesta inicial)

### 4.1 Rutas expuestas

| Método | Ruta | Acceso | Uso futuro frontend |
|---|---|---|---|
| GET | `/health` | Operación | Comprobar proceso; no para mostrar al usuario. |
| GET | `/ready` | Operación / interno | Comprobar dependencia SQL. |
| GET | `/api/v1/sedes` | Público | Selector de establecimientos. |
| GET | `/api/v1/sedes/{sede_id}/zonas` | Público | Tarjetas de zonas/sótanos. |
| GET | `/api/v1/zonas/{zona_id}/plazas` | Público | Grilla de espacios, filtros. |
| GET | `/api/v1/sedes/{sede_id}/ocupacion` | Público | Indicadores de disponibilidad. |
| POST | `/api/v1/auth/login` | Público (credenciales) | Acceso administrativo. |
| GET | `/api/v1/admin/sedes/{sede_id}/resumen` | Administrador JWT | Panel básico. |
| GET | `/openapi.json` | Técnico; restringible en producción | Generación de cliente tipado. |

### 4.2 Ejemplos de respuesta pactados

`GET /api/v1/sedes/1/ocupacion`:

```json
{
  "sede_id": "1",
  "capacidad_total": 300,
  "libres": 168,
  "ocupadas": 126,
  "sin_datos": 6,
  "porcentaje_ocupacion": 42.86,
  "actualizado_en": "2026-11-22T14:00:00Z"
}
```

**Nota:** números del ejemplo son ilustrativos, no mediciones de ParkFlow. `126 / (168 + 126) × 100 = 42.86 %`.

`GET /api/v1/zonas/10/plazas?estado=libre&limit=2&offset=0`:

```json
{
  "items": [
    {"id":"p-01","codigo":"S1-001","estado":"libre","actualizado_en":"2026-11-22T14:00:00Z","sensor_operativo":true},
    {"id":"p-03","codigo":"S1-003","estado":"libre","actualizado_en":"2026-11-22T13:59:45Z","sensor_operativo":true}
  ],
  "total": 68,
  "limit": 2,
  "offset": 0
}
```

`POST /api/v1/auth/login` (entrada / salida, esquemas diferenciados):

```json
{"email":"admin@ejemplo.com","password":"<secreto>"}
```

```json
{"access_token":"<JWT>","token_type":"bearer","expires_in":3600}
```

**Errores comunes:** `401 AUTH_INVALID`, `403 FORBIDDEN_SEDE`, `404 SEDE_NOT_FOUND`, `422 VALIDATION_ERROR`, `503 DEPENDENCY_UNAVAILABLE`.

### 4.3 Reglas para integrar el frontend

1. Generar o validar modelos TypeScript a partir de `/openapi.json`; **no** redefinir nombres arbitrariamente en la interfaz.
2. Mostrar `sin_datos` como estado separado y evitar prometer disponibilidad en tiempo real absoluto (sensores cada 30 s).
3. Mostrar `actualizado_en` y contemplar carga, error, lista vacía y conexión lenta.
4. El frontend no realiza cálculos autoritativos de ocupación; consume el agregado servido por API.
5. El JWT administrativo solo habilita áreas administrativas; no debe dar acceso a métricas de otro cliente.
6. Para el MVP, actualizar mediante **polling HTTPS cada 15–30 s**; WebSocket o SSE quedan fuera del alcance inicial.
7. El contrato se congela en `/api/v1`; cualquier cambio incompatible se comunica antes de construir pantallas.

## 5. Modelo de datos: mapeo mínimo y puntos por verificar

| Entidad del informe | Campos indispensables para esta capa | Verificación previa a programar |
|---|---|---|
| Cliente | `id`, `nombre`, `activo` | Identificadores exactos en PostgreSQL. |
| Sede | `id`, `cliente_id`, `nombre`, `estado` | Capacidad calculada vs almacenada. |
| Zona | `id`, `sede_id`, `nombre` | Relación con sótano/VLAN existente. |
| Plaza | `id`, `zona_id`, `codigo`, `estado_actual`, `ultima_actualizacion` | Semántica real de estado y timestamp. |
| Sensor | `id`, `plaza_id`, `identificador`, `activo`, `ultima_transmision` | Identidad MQTT y unicidad por plaza. |
| Telemetria_Evento | `id`, `event_id`, `sensor_id`, `estado`, `observed_at` | Si faltan `event_id` o restricciones de unicidad, crear migración **solo tras revisar esquema existente**. |
| Usuario | `id`, `cliente_id`, `email`, `password_hash`, `rol`, `activo` | Verificar atributos y políticas de acceso del diseño actual. |

**No son cambios SQL aprobados.** Son requisitos de integración que deben contrastarse con el modelo concreto y la posterior revisión de persistencia.

## 6. Criterios no funcionales verificables

| ID | Categoría | Objetivo MVP / DoD medible |
|---|---|---|
| PF-NF-01 | Rendimiento HTTP | Prueba de carga con hasta **200 usuarios concurrentes simulados** en 2 sedes; registrar latencia p95 y errores. **Meta inicial por validar:** p95 < 500 ms para lecturas con datos precargados, error < 1 %. No reportar cumplimiento sin medición. |
| PF-NF-02 | Flujo de eventos | Procesar **1 200 mensajes/min** sostenidos con 600 sensores simulados; registrar atraso de SQS y tiempo de escritura. **Meta inicial:** p95 de ingesta < 5 s después de llegar a SQS, sujeto a pruebas. |
| PF-NF-03 | Consistencia | Un evento duplicado no modifica recuentos; uno fuera de orden no reemplaza estado más reciente. Pruebas transaccionales. |
| PF-NF-04 | Actualidad | Marcar `sin_datos` transcurridos 90 s desde última lectura válida; respuesta reproducible con reloj simulado. |
| PF-NF-05 | Disponibilidad | Objetivo de diseño 99,9 % para el servicio central; **una sola EC2 no demuestra ni garantiza ese SLA**. Definir monitoreo y recuperación; alta disponibilidad fuera del MVP. |
| PF-NF-06 | Persistencia | Volumen Docker persistente, respaldo SQL manual documentado, prueba de restauración. |
| PF-NF-07 | Seguridad | HTTPS externo; 5432 y 8000 no públicos; permisos IAM mínimos; secretos fuera de Git; test 401/403. |
| PF-NF-08 | Reproducibilidad | Instalación nueva ejecuta migraciones y pruebas usando instrucciones del repositorio sin pasos ocultos. |

## 7. Estructura recomendada del repositorio

```text
parkflow-backend/
├── app/
│   ├── main.py                  # factory/entrada FastAPI
│   ├── api/v1/                  # routers: sedes, zonas, plazas, auth, admin
│   ├── schemas/                 # modelos Pydantic y contratos
│   ├── services/                # reglas negocio/ocupación/frescura
│   ├── repositories/            # SQL, consultas, persistencia
│   ├── models/                  # mapeo SQLAlchemy al esquema real
│   ├── core/                    # configuración, auth, observabilidad
│   ├── worker/main.py           # proceso separado SQS
│   └── scripts/seed_mvp.py      # datos de demostración opcionales
├── migrations/                  # Alembic
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── contract/
│   └── load/
├── Dockerfile
├── .dockerignore
├── .gitignore
├── compose.yaml
├── Caddyfile
├── .env.example
├── requirements.txt
├── alembic.ini
└── README.md
```

**Separación de responsabilidades:** la API **solo lee/administra** mediante HTTPS, mientras el `worker` administra el consumo de SQS; ambos reutilizan capas de servicios y acceso a datos sin ejecutar el consumidor dentro del mismo proceso Uvicorn.

## 8. Pruebas de aceptación extremo a extremo (checklist de entrega)

- [ ] Se instancian las dos sedes de prueba, con 3 zonas y 100 plazas por zona (datos controlados; no producción).
- [ ] Un sensor autorizado publica `ocupado` por MQTT/TLS en AWS IoT Core; la regla enruta a SQS; el worker registra un evento y modifica su plaza.
- [ ] `GET /api/v1/sedes/{id}/ocupacion` refleja el nuevo conteo y permite verificar `capacidad_total = libres + ocupadas + sin_datos`.
- [ ] Reenvío de `event_id` idéntico produce una sola entrada de telemetría.
- [ ] Mensaje más antiguo no revierte la ocupación; sensor sin heartbeat durante 90 s cambia a `sin_datos` para consulta.
- [ ] Error transitorio SQL provoca reintento SQS; mensaje permanentemente inválido se revisa en DLQ.
- [ ] Frontend de prueba consume las rutas HTTPS y no accede a PostgreSQL/SQS.
- [ ] Una cuenta administrativa solo consulta sedes de su cliente.
- [ ] API, worker, proxy y base reinician sin pérdida de datos; backups verificables.
- [ ] Se registran métricas de carga, errores y latencia, distinguiendo resultados medidos de objetivos propuestos.

## 9. Funcionalidades deliberadamente excluidas del MVP

| Funcionalidad | ¿Considerar después? | Motivo |
|---|---|---|
| Reservas, pagos, tarifas, control de barrera | **No, fuera del alcance funcional actual** | El proyecto comunica **disponibilidad**, no asignación de plazas. |
| Rutas y navegación dentro de estacionamientos | Tal vez | Requiere mapas y posicionamiento; no necesario para disponibilidad. |
| WebSocket / SSE, notificaciones push | Sí, fase posterior | Polling HTTPS cubre primera versión. |
| Panel estadístico avanzado, exportación CSV/PDF | Sí | Basta un resumen administrativo básico. |
| Registro público, recuperación de contraseña, perfiles completos | Sí, si se define uso autenticado | Para consulta pública no se necesita login. |
| CRUD web completo de clientes, sedes, zonas y sensores | Sí | El piloto puede configurarse mediante datos semilla/migraciones autorizadas. |
| Analítica predictiva, IA, ocupación futura | No para el MVP | No resuelve la función crítica de telemetría y consulta. |
| Kubernetes, autoescalado, multirregión | Sí, al crecer | Aumenta complejidad y costo; no requerido para el primer servicio. |
| App móvil nativa | Opcional | Un frontend web responsivo puede consumir la API inicial. |

## 10. Orden de construcción recomendado

1. **Contrato y salud:** `PF-MVP-01`, OpenAPI, estructuras Pydantic, pruebas contractuales.
2. **Persistencia:** `PF-MVP-07`, mapeo al PostgreSQL real, migraciones verificadas y datos semilla.
3. **Consultas críticas:** `PF-MVP-02` a `PF-MVP-05` con recuentos y frescura correctos.
4. **Telemetría:** `PF-MVP-06`, SQS worker y pruebas de duplicados/orden.
5. **Administración:** `PF-MVP-08`, login y aislamiento por cliente.
6. **Operación:** `PF-MVP-09` y `PF-MVP-10`, despliegue Docker en nube, TLS, backups, pruebas de carga.
7. **Frontend:** consumir `openapi.json`, construir selector de sede, zonas, plazas e indicadores; luego panel admin.

## 11. Variables de entorno mínimas

| Variable | Uso | Secreto |
|---|---|---|
| `APP_ENV` | `development`/`production` | No |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Conexión PostgreSQL | `DB_PASSWORD`: **sí** |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Inicialización contenedor DB | `POSTGRES_PASSWORD`: **sí** |
| `AWS_REGION` | Región AWS de la cola | No |
| `SQS_QUEUE_URL` | Cola a consumir | No, pero restringir cambios |
| `JWT_SECRET_KEY` | Firma de token JWT | **Sí** |
| `JWT_EXPIRE_MINUTES` | Caducidad admin | No |
| `STALE_AFTER_SECONDS` | Umbral sin datos (`90`) | No |
| `ALLOWED_ORIGINS` | Orígenes frontend separados por coma | No |
| `PUBLIC_BASE_URL` | URL HTTPS de la API | No |

**Seguridad de credenciales:** Boto3 obtiene permisos SQS desde el **rol IAM del servidor EC2**; no crear variables `AWS_ACCESS_KEY_ID` ni `AWS_SECRET_ACCESS_KEY` en `.env`.

## 12. Fuentes técnicas y trazabilidad

**Documentación del proyecto:** *Informe de diseño de ParkFlow*, apartados de caso de estudio, arquitectura de aplicación, comparación tecnológica y entidades relacionales; y el documento de alcance técnico sobre diseño de servidores e implementación de la capa de aplicación.

**Fuentes oficiales consultadas:**
- FastAPI — Contenedores y Docker: https://fastapi.tiangolo.com/deployment/docker/
- Docker — Instalar Engine en Ubuntu: https://docs.docker.com/engine/install/ubuntu/
- Docker — Variables de Compose: https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/
- AWS IoT Core — Reglas: https://docs.aws.amazon.com/iot/latest/developerguide/iot-create-rule.html
- AWS IoT Core — Acción SQS: https://docs.aws.amazon.com/iot/latest/developerguide/sqs-rule-action.html
- Amazon SQS — Visibilidad y reintentos: https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-visibility-timeout.html
- Amazon EC2 — IMDSv2 con contenedores: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/configuring-IMDS-new-instances.html
- Caddy — HTTPS automático: https://caddyserver.com/docs/automatic-https

**Nota de trazabilidad:** los valores operativos, entidades y decisiones PostgreSQL/MQTT/AWS IoT Core proceden del diseño de ParkFlow. La elección de **SQS, API `/api/v1`, JWT, políticas de frescura, repositorio, umbrales de aceptación y scripts Docker** es una propuesta de implementación para el MVP; debe validarse contra el esquema SQL real y medirse en pruebas antes de informarse como implementada.
