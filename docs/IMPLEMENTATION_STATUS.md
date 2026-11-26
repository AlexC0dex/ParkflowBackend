# Estado de implementación de ParkFlow Backend MVP

## Fase 2.1: autenticación privada

- Las rutas `/api/v1/me` resuelven `client_id` desde el JWT validado. El
  listado privado filtra `sede.cliente_id` en SQL y las rutas de recursos
  comprueban pertenencia antes de devolver datos.
- Las rutas públicas se conservan sin cambios. `requirements-dev.txt` separa
  pytest/httpx de la imagen runtime.

Regla: “Verificado” requiere evidencia para el Definition of Done completo,
incluido Docker según la especificación. Una prueba unitaria no demuestra una
integración con PostgreSQL, SQS, AWS o Caddy.

| Requisito | Estado | Definition of Done resumido | Evidencia y pendiente |
| --- | --- | --- | --- |
| PF-MVP-01 | Verificado | API versionada; health independiente de DB; readiness SQL; OpenAPI y errores; CORS; cliente desde contenedor/frontend | Suite host actual: 79 pasaron, diez integraciones omitidas por no disponer de PostgreSQL desde Codex; las diez pasaron en Docker Compose. Smoke desde contenedor `test` hacia `api`: `/health`, `/ready`, `/openapi.json`, sedes y preflight CORS 200; 404 estándar. La prueba previa sin DB obtuvo `/ready` 503. Prueba específica de `/docs` habilitado/deshabilitado incluida. |
| PF-MVP-02 | Verificado | Sedes activas, campos acordados, paginación estable y lista vacía válida | Integraciones PostgreSQL/FastAPI verifican agregados y paginación; el smoke Docker recorrió una sede activa con 300 plazas. La prueba HTTP de lista vacía pasó en Conda y la integración ampliada confirmó en Docker que una sede inactiva no aparece (`9 passed`). |
| PF-MVP-03 | Verificado | Zonas por sede, 404, conteos y coherencia con sede | Integración PostgreSQL verificó conteos concordantes entre sede y zona; el smoke Docker recorrió dos zonas de la sede con 300 plazas. El contrato HTTP 404 y OpenAPI están cubiertos por pruebas. |
| PF-MVP-04 | Verificado | Plazas paginadas/filtro, `sin_datos` >90 s o sensor inactivo, no exponer identidad sensible | Integración PostgreSQL/FastAPI verificó frescura, filtro `sin_datos`, orden, 422 y ausencia de MAC/serie. El smoke Docker recorrió las 300 plazas de la sede por páginas, validó estados y fechas UTC y rechazó campos sensibles. |
| PF-MVP-05 | Verificado | Agregados desde PostgreSQL y porcentaje sobre lecturas vigentes | Integración PostgreSQL/FastAPI verificó capacidad=libres+ocupadas+sin_datos, coherencia sede/zona, denominador y redondeo. El smoke Docker confirmó capacidad 300 en sede y ocupación, con invariantes de conteo. |
| PF-MVP-06 | En desarrollo | SQS long polling, identidad, validación, transacción, idempotencia, orden, retry y DLQ | Nueve pruebas del worker pasan, incluida una con `botocore.stub.Stubber` que valida la firma Boto3 de long polling y confirmación sin red. También cubren fallas al confirmar mensajes y cambiar visibilidad; los logs omiten datos sensibles. Las diez integraciones PostgreSQL pasaron en Docker Compose (`10 passed`), incluida Boto3 simulado → worker → PostgreSQL → API pública. Falta SQS/DLQ/IoT real en AWS. La carga sostenida queda omitida por instrucción expresa del usuario; no se declarará verificada. |
| PF-MVP-07 | Verificado | Compatible con SQL real; migraciones adecuadas; índices y persistencia reproducible | La base host está en `0001`; compatibilidad objetivo coincide. Las diez integraciones PostgreSQL pasaron en Docker Compose local; verifican esquema vacío, migraciones y lógica de datos. La prueba previa revirtió/reaplicó la revisión aditiva conservando filas legacy. El ensayo real reinició `db` y restauró un dump temporal conservando la huella de plazas `600:600`. |
| PF-MVP-08 | Verificado | Login con hash seguro/JWT, alcance por cliente, 401/403 y límite de intentos | Cuenta ADMIN inicializada con Argon2id; login/JWT, resumen, 401 y alcance por cliente pasan contra PostgreSQL. Siete pruebas enfocadas cubren 403, límite concurrente, JWT y ausencia de secretos en logs. Las rutas públicas funcionaron sin token en el smoke Docker; la API se reconstruyó con la corrección del límite. |
| PF-MVP-09 | En desarrollo | API, worker, DB de desarrollo, proxy, puertos, healthchecks y recuperación en Docker | Tras reiniciar `db` y restaurar un dump temporal (`600:600`), el usuario reconstruyó API: `ps` mostró DB y worker saludables y el smoke posterior obtuvo `/ready`, `/health`, OpenAPI, sedes y CORS 200. El worker ahora actualiza un heartbeat durante long polling y el healthcheck falla si queda obsoleto; diez pruebas enfocadas del worker pasan. Diez integraciones PostgreSQL pasaron; Compose local y cloud validan configuración. En cloud solo Caddy publica 80/443; el override local conserva API en 127.0.0.1:8000. Falta Caddy HTTPS real e IAM de EC2. |
| PF-MVP-10 | En desarrollo | HTTPS, MQTT/TLS, validación, trazabilidad y monitoreo sin secretos | Errores JSON, logs HTTP con request ID/duración y logs JSON de resultado worker sin identificadores/payload, CORS y Caddy configurados. `docs/AWS_SQS.md` define métricas, alarmas iniciales y respuesta manual ante DB/cola/DLQ, contrastadas con documentación oficial. Falta activar y comprobar TLS, IAM/IoT policies y alarmas SQS/DLQ en AWS. |

## Requisitos no funcionales

| Requisito | Estado | Definition of Done y evidencia |
| --- | --- | --- |
| PF-NF-01 | Pendiente | Aplazado por indicación del usuario. Las mediciones previas con 200 concurrentes y 1.000 lecturas no alcanzaron p95 <500 ms. |
| PF-NF-02 | Pendiente | Carga sostenida de 1.200 mensajes/min y p95 de ingesta omitidos por instrucción expresa del usuario. No hay evidencia para declararlo verificado. |
| PF-NF-03 | Verificado | Duplicados secuenciales y concurrentes, orden y rollback pasaron en pruebas transaccionales PostgreSQL con Docker Compose. La carga sostenida de PF-NF-02 queda omitida por indicación del usuario. |
| PF-NF-04 | Verificado | Pruebas con reloj simulado cubren el límite 90/91 s; la integración PostgreSQL en Docker Compose comprobó reporte reciente, observación >90 s, instante futuro y sensor inactivo o desconocido como `sin_datos`. |
| PF-NF-05 | Pendiente | SLA 99,9 % no se infiere; requiere arquitectura y medidas cloud. |
| PF-NF-06 | Verificado | Volumen Docker persistente, respaldo manual documentado y restauración probada: el usuario ejecutó el script de reinicio/backup/restore, que conservó la huella de plazas `600:600` y eliminó su base temporal. |
| PF-NF-07 | En desarrollo | 401/403, límites y secretos en variables probados/documentados; falta TLS y IAM reales. |
| PF-NF-08 | Verificado | Conda/Python 3.12: **79 passed, 10 skipped** por falta de conexión PostgreSQL desde Codex; Docker Compose aprobó las diez integraciones PostgreSQL, incluida migración en esquema vacío y flujo Boto3 simulado → worker → API. `compileall` y Compose config pasan. API reconstruida con el último código de aplicación y smoke HTTP posterior al reinicio de DB aprobado; worker saludable. El despliegue cloud se evalúa en PF-MVP-09/10. |

## Evidencias ejecutadas

- `pytest -q` con `/tmp/parkflow-conda` (Python 3.12.16): **80 passed**, con nueve pruebas PostgreSQL ejecutadas en esquemas aislados independientes y eliminados al terminar.
- Los agregados SQL nuevos compilan con dialecto PostgreSQL y una prueba unitaria
  verifica una lectura agrupada por página y los conteos de respuesta.
- `seed_demo_data.py` y `http_read_load.py` compilan con Python 3.12. El usuario
  ejecutó cargas con 200 concurrentes y 1.000 solicitudes, todas con datos
  presentes y 0 errores; p95 permaneció sobre 500 ms. El usuario pidió aplazar
  el trabajo de rendimiento.
- El usuario reconstruyó las imágenes `codex-api` y `codex-worker` con éxito.
  El intento de carga inmediato falló con `RemoteProtocolError` durante el
  arranque; el runner espera `/ready` hasta 30 segundos.
- Compose mantiene un worker API por defecto para que el limitador de login en
  memoria opere de forma coherente.
- `/ready` ahora verifica PostgreSQL mediante el writer async para no bloquear
  el event loop de FastAPI. Las instancias de API ya no crean un pool síncrono
  sin uso; el motor sync queda para consumidores/test que lo inyecten.
- Se añadió un target Docker `test` con pruebas de telemetría PostgreSQL que
  crean y eliminan un esquema aleatorio aislado; no escriben en `public`. El
  target se ejecutó después con Podman Compose y PostgreSQL temporal; las nueve
  integraciones pasaron. La ejecución con Docker Engine en el host aún está
  pendiente.
- La integración PostgreSQL detectó que un fixture intentaba limpiar tras una
  conexión fallida; se corrigió para borrar el esquema únicamente si llegó a
  crearse. Se añadieron comprobaciones reales del repositorio administrativo y
  de las consultas de disponibilidad (sedes, zonas, plazas y ocupación). Cada
  integración usa su propio esquema. Otra prueba creó un esquema vacío y aplicó
  Alembic hasta `head`; una integración FastAPI adicional validó los contratos
  HTTP y autenticación contra PostgreSQL. Otra prueba concurrente confirmó que
  dos entregas del mismo evento producen un solo registro. La suite pasó:
  **9 passed**.
- En esta continuación, desde el entorno de Codex no se pudo conectar a
  `127.0.0.1:8000` (`curl` connection refused), por lo que no fue posible
  repetir la carga aquí. Esto no demuestra que el Compose del host esté caído;
  requiere una ejecución del runner desde el host con Docker.
- `python -m compileall -q app migrations`: correcto.
- `alembic upgrade head --sql`: generó sin conexión ni escritura SQL para el
  baseline y la revisión aditiva.
- `docker compose ... config --quiet`: pasa para perfil local con el override
  del PostgreSQL contenedorizado y para el perfil cloud.
- Desde el puerto publicado del Compose del usuario (verificado previamente en la sesión): `/health`, `/ready`,
  `/openapi.json` y `/api/v1/sedes` devuelven HTTP 200. Antes de cargar datos,
  la lista estaba vacía; una medición posterior confirmó datos presentes.
  Zonas/plazas/ocupación inexistentes responden 404; filtro inválido 422;
  preflight CORS de `http://localhost:3000` responde 200.
- En la continuación del 2026-11-22: `/health`, `/ready`, `/openapi.json` y
  `/api/v1/sedes?limit=5&offset=0` devolvieron HTTP 200; sedes respondió
  `items: []`. IDs de sede/zona inexistentes respondieron 404.
- En la comprobación actual, `curl` a `/health`, `/ready` y `/openapi.json`
  desde el entorno de Codex no pudo conectar con `127.0.0.1:8000`. La salida de
  `docker ps` que aportó el usuario muestra API, worker y DB saludables en el
  host; el socket Docker y el puerto loopback del host no son accesibles desde
  el entorno aislado del agente.
- `alembic current` y la comparación `--target` no pudieron conectar desde el
  entorno de Codex en esta continuación (OperationalError). La API en el
  contenedor sí responde readiness; la revisión del esquema deberá ejecutarse
  desde un contenedor con acceso a su PostgreSQL.
- `python -m app.scripts.check_model_compatibility --target`:
  compatibilidad “coincide” después de migrar.
- Verificación HTTP con configuración de `.env`: `/health` 200, `/ready` 200
  y `/openapi.json` 200.
- La base `parkflow` quedó en `0001_additive_mvp_fields` después de un backup;
  las rutas de sedes, zonas, plazas, ocupación y administración se consultaron
  contra PostgreSQL real.
- La contraseña de la cuenta ADMIN existente se guardó con Argon2id; el
  secreto temporal está fuera del repositorio en un archivo 0600 bajo `/tmp`.
  También se rotaron la contraseña PostgreSQL y `JWT_SECRET_KEY` sin mostrarlas.
- Una prueba completa en una base PostgreSQL temporal no pudo iniciar porque
  el rol `alex` no tiene `CREATEDB`; no se creó ninguna base temporal.
- Durante esta continuación, Codex no pudo consultar `/var/run/docker.sock`
  sin `sudo` ni mediante el intento elevado (el socket deniega el acceso;
  `sudo` está bloqueado por `no new privileges`). El usuario aportó después la
  salida de `docker compose ps`: API, PostgreSQL y worker están saludables;
  `alembic current` muestra `0001_additive_mvp_fields (head)` y la comparación
  objetivo da “coincide”. La verificación del usuario sirve como evidencia,
  aunque Codex no puede inspeccionar o reiniciar directamente el daemon.
- En la comprobación actual, `conda run -p /tmp/parkflow-conda pytest -q`
  produjo **75 passed, 9 skipped**. Al habilitar la URL local de `.env`, las
  nueve integraciones fallaron al preparar su esquema aislado porque
  PostgreSQL no es accesible desde esta sesión; no se creó ni modificó esquema
  alguno. Las ocho pruebas enfocadas del worker pasan, incluidos errores al
  confirmar mensajes y al cambiar visibilidad, y verifican que no se registran
  mensajes de excepción ni identificadores de evento.
- El repositorio de disponibilidad ahora crea un único lock al construirse;
  una prueba concurrente verifica que dos primeras lecturas reflejan el
  esquema PostgreSQL solo una vez.
- Se detectó y corrigió que `.dockerignore` excluía `tests/` mientras el target
  `test` del Dockerfile lo copia. `tests/test_docker_context.py` pasa en el
  checkout. Podman construyó el target `test` y ejecutó **73 passed, 10
  skipped**. Construyó `runtime` en formato Docker y confirmó el healthcheck en
  la metadata; un smoke test en contenedor verificó `/health`=200,
  `/openapi.json`=200 y `/ready`=503 ante base no disponible. Estos resultados
  validan el Dockerfile, no el daemon Docker ni el Compose del usuario.
- El proyecto temporal `parkflow-podman-verify` pasó sus nueve integraciones
  PostgreSQL tras esperar solo el inicio del servicio: Podman rootless no pudo
  ejecutar su healthcheck debido a permiso de `oom_score_adj`, aunque los logs
  de PostgreSQL confirman que aceptaba conexiones. Se eliminó el proyecto, el
  volumen, las imágenes temporales y el socket API de Podman; no se tocó el
  stack Docker del usuario.
- El usuario ejecutó `sudo docker compose -f compose.yaml -f compose.local.yaml
  --profile local --profile test run --build --rm test`: Docker construyó
  `codex-test`, `codex-db-1` estuvo saludable y la suite de integración produjo
  **9 passed in 1.99s**.
- El usuario reconstruyó e inició `codex-api` y `codex-worker` con Docker Engine.
  El smoke HTTP desde el contenedor `test` hacia `http://api:8000` devolvió
  `{"cors":200,"health":200,"not_found":404,"openapi":200,"ready":200,"sedes":200}`.
  El resultado verifica la ruta Docker entre contenedores y la conectividad SQL
  del API. No comprueba todavía el healthcheck del worker ni la persistencia al
  reiniciar.
- Se añadió la prueba de `/docs` según configuración y se ejecutó
  `tests/test_health.py` con Conda: **10 passed**. El procedimiento de
  persistencia se verificó sintácticamente con `bash -n`; su ejecución con
  Docker Engine sigue pendiente.
- Se preparó `tests/smoke/availability_container_smoke.py` para comprobar
  sedes, zonas, ocupación, paginación de plazas, estados y ausencia de datos
  sensibles desde otro contenedor. Su entrada de línea de comandos se validó
  con Conda. El usuario lo ejecutó después con Docker Engine: sede `1`, dos
  zonas, 300 plazas inspeccionadas, capacidad 300 en sede y ocupación. `ps`
  mostró API, PostgreSQL y worker saludables.
- Se amplió la integración de disponibilidad para desactivar la sede y comprobar
  que la lista pública queda vacía y para verificar que un sensor con estado
  operativo nulo cuenta como `sin_datos` en plazas y agregados. También se
  añadió una prueba HTTP para `200` con `items: []`;
  `tests/test_availability_api.py` pasó en Conda: **5 passed**. El usuario
  ejecutó después la integración ampliada en Docker: **9 passed in 2.35s**.
- Se preparó `tests/smoke/persistence_container_smoke.sh`: reinicia solo `db`,
  compara filas antes/después y ensaya backup/restore en una base desechable
  con limpieza al salir. `bash -n` pasó. Un Docker simulado confirmó el flujo
  correcto y que, si falla `pg_restore`, el script elimina la base y el dump
  temporales. El usuario lo ejecutó con Docker Engine: reinició `db`, restauró
  el dump en una base temporal y conservó `plazas/max_id=600:600`.
- El límite de intentos de login protegió el ciclo comprobación/verificación/
  registro frente a solicitudes simultáneas del mismo proceso. La prueba
  concurrente obtuvo dos respuestas 401 y una 429; `tests/test_admin_auth.py`
  pasó con **7 passed** en Conda. El usuario reconstruyó la imagen API después
  de ese cambio; Docker confirmó el inicio de `codex-api-1` con DB saludable.
- La suite completa actual con Conda terminó en **78 passed, 9 skipped**;
  las nueve omitidas necesitan PostgreSQL accesible desde la sesión de Codex.
- `PUBLIC_DOMAIN=parkflow.example.invalid docker compose --profile cloud config -q`
  pasó como validación estática del perfil Caddy. No arrancó Caddy ni probó
  certificados HTTPS.
- El runbook SQS/DLQ incorpora métricas oficiales de CloudWatch, umbrales
  iniciales y pasos de respuesta manual; no se crearon alarmas ni recursos AWS.
- Una prueba con `botocore.stub.Stubber` validó los parámetros reales de
  `ReceiveMessage`/`DeleteMessage` sin credenciales ni red. La suite enfocada
  del worker pasó con Conda: **9 passed**; no sustituye una cola AWS real. La
  suite host completa posterior pasó: **79 passed, 9 skipped**.
- Una inspección posterior del workspace no encontró `__pycache__`, cachés
  de Pytest/mypy/ruff, bytecode, dumps, logs ni archivos temporales o de
  respaldo dentro del repositorio. El volumen PostgreSQL de Docker no se tocó.
- Compose ya no fuerza `ENABLE_API_DOCS=true`: una variable vacía deja que
  `APP_ENV=production` desactive la interfaz interactiva. La prueba enfocada
  de salud/OpenAPI/documentación pasó con Conda (**10 passed**) y el perfil
  cloud de Compose confirmó el valor vacío. La suite host completa volvió a
  pasar (**78 passed, 9 skipped**); el usuario reconstruyó la imagen Docker
  después de este ajuste.
- El usuario reconstruyó API tras el ajuste y comprobó `ps`: `codex-db-1` y
  `codex-worker-1` saludables; `codex-api-1` aún en `health: starting` al tomar
  la instantánea. El smoke posterior desde `test` obtuvo
  `{"cors":200,"health":200,"not_found":404,"openapi":200,"ready":200,"sedes":200}`,
  confirmando recuperación funcional de API y conectividad SQL después del
  reinicio de DB. No demuestra conexión del worker a SQS.
- Se añadió una décima integración PostgreSQL que recibe un mensaje con el
  cliente Boto3 simulado mediante `Stubber`, ejecuta el worker real y comprueba
  el evento persistido y la ocupación expuesta por FastAPI. `compileall` pasó;
  la suite Conda produjo **79 passed, 10 skipped** porque esta sesión no llega a
  PostgreSQL. El usuario la ejecutó después en Docker Engine: `10 passed in
  2.92s`, con `codex-db-1` saludable y una imagen `codex-test` reconstruida.
  El socket Docker continúa denegado para Codex; la salida aportada es la
  evidencia de esta ejecución, no una prueba SQS real.
- La sesión de Codex solo tiene los grupos efectivos `alexc0dex nobody`, aunque
  la cuenta aparece como miembro de `docker` en la base de grupos. El socket
  `/var/run/docker.sock` no es accesible desde esta sesión; `sg docker` falla
  antes de abrirlo con `Cannot open audit interface`. Por ello la ejecución
  Docker depende de la terminal del usuario.
- También se reintentó el runtime temporal Podman: su estado rootless actual
  apunta a `/run/user/1000/libpod` y ese directorio es de solo lectura para
  esta sesión. Cambiar solo `XDG_RUNTIME_DIR` no lo corrige y un `runroot`
  temporal contradice la base de estado existente. No se inició ningún
  contenedor ni se tocó el stack Docker; los directorios temporales creados
  para el intento se eliminaron.
- La guía de backup ahora crea `~/parkflow-backups` con `umask 077` y restaura
  desde una ruta explícita; `.gitignore` y `.dockerignore` excluyen dumps para
  evitar que una copia local entre al repositorio o al build.
- El documento académico `CC54_PC4_1ACC0054_202610.docx` se encontró en
  Descargas y se leyó íntegro: pide capa de aplicación cloud, diagrama de red,
  presupuesto y referencias, sin contratos HTTP/SQL adicionales. El PDF/informe,
  el Markdown de requisitos y la guía de despliegue también se revisaron.
  `ParkFlow_Propuesta_Cambios_Arquitectura_Datos.docx` se incorporó luego a
  `references/` y se revisó íntegro. Recomienda RDS Single-AZ primero y
  Multi-AZ DB Cluster como evolución opcional; no altera el DDL verificado.
- El perfil local y el override cloud pasan `docker compose config -q`. La
  inspección estática de puertos muestra API solo en `127.0.0.1:8000` en local
  y, en cloud, únicamente Caddy en 80/443. `compose.cloud.yaml` monta un
  archivo CA de RDS de solo lectura para API y worker. El procedimiento y las
  pruebas reales pendientes están en `docs/CLOUD_DEPLOYMENT.md`; no se ha
  validado aún TLS ni la conexión RDS en AWS.
- `.env.cloud.example` pasa `docker compose config -q` con el perfil cloud sin
  exigir credenciales de un PostgreSQL local. La suite Conda después de los
  cambios de Compose/documentación conserva **79 passed, 10 skipped**; el
  usuario había ejecutado antes las diez integraciones con Docker Engine.
- El healthcheck del worker dejó de validar solo PID y ahora requiere un
  heartbeat actualizado en menos de 90 segundos. Se actualiza antes/después
  de cada long poll SQS y cada 30 s cuando la cola está deshabilitada.
  `tests/test_sqs_worker.py`: **10 passed**; las configuraciones Compose local
  y cloud pasan `config -q`. No se ha simulado una falla real del daemon AWS.
- No se escribieron eventos IoT de prueba en la base real. No se crearon
  recursos AWS.

## Siguiente validación requerida

El target Docker de integración, los smoke HTTP y el ensayo de
reinicio/backup/restore ya pasaron; la API respondió con DB tras el reinicio y
el proceso worker permaneció saludable. Esto no comprueba SQS. La carga de
ingesta queda omitida por indicación expresa del usuario; la carga HTTP
anterior sigue aplazada. Las comprobaciones de AWS/TLS se harán durante el
despliegue cloud que realizará el usuario.
