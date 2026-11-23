# Matriz de compatibilidad del esquema ParkFlow

La base PostgreSQL local quedó accesible el 22 de noviembre de 2026. El
esquema real es la referencia para las tablas instaladas; el contexto
conceptual aportado por el usuario guía las ampliaciones. La inspección fue
de metadatos y consultas agregadas, sin modificar el esquema ni exponer filas
de personas o dispositivos.

El inventario exacto de columnas está en
[`SCHEMA_INSPECTION.md`](SCHEMA_INSPECTION.md). El mapeo
`app/models/current.py` coincide con las siete tablas actuales mediante
`python -m app.scripts.check_model_compatibility`.

## Diferencias observadas

| Entidad | Esquema PostgreSQL actual | Requisito o extensión MVP | Tratamiento propuesto |
| --- | --- | --- | --- |
| `cliente` | `cliente_id`, `ruc`, `estado_contrato`, `fecha_inicio_servicio` | `nombre`, auditoría | Agregar `nombre` nullable y `created_at`/`updated_at`. |
| `sede` | FK nullable a cliente, campos descriptivos y capacidad; estado almacenado `ACTIVO` | auditoría; consulta de sedes activas | Agregar auditoría. El filtro de aplicación es insensible a mayúsculas. |
| `zona` | FK nullable a sede, nombre/tipo/VLAN/capacidad | auditoría e índice por sede | Agregar auditoría e índice. |
| `plaza_estacionamiento` | código obligatorio, número entero, estados `LIBRE`/`OCUPADO`, `fecha_actualizacion TIMESTAMP` sin zona | frescura en 90 s, `sin_datos`, auditoría | Conservar `fecha_actualizacion`; agregar `ultima_observacion_at TIMESTAMPTZ` inicialmente nula, auditoría, índice y checks. |
| `sensor` | `plaza_id` nullable, MAC única, `ultima_transmision TIMESTAMP` sin zona; estados incluyen `ONLINE`/`OFFLINE` | identidad MQTT única, auditoría | Agregar `mqtt_client_id` nullable y único; conservar los campos legacy; indexar `plaza_id`. |
| `telemetria_evento` | FKs nullable, estado y `fecha_hora TIMESTAMP` sin zona | idempotencia y hora de recepción/observación | Agregar `event_uid`, `received_at` y `observed_at` UTC-aware; dejar las filas antiguas intactas y permitir nulos históricos. |
| `usuario` | correo único obligatorio, roles/estado; sin contraseña | hash Argon2id y auditoría | Agregar `password_hash` nullable y auditoría. Cuentas antiguas requieren inicializar una contraseña. |

Las FKs actuales son nullable. Las comprobaciones agregadas no encontraron
huérfanos en las relaciones comprobadas, capacidades negativas, eventos cuya
plaza no corresponda al sensor, códigos de plaza duplicados dentro de zona ni
más de un sensor asociado a una plaza en los datos actuales. La migración no
estrecha la nulabilidad de FKs ni convierte la relación sensor/plaza en uno a
uno.

## Decisiones para fechas y frescura

Los campos legacy `fecha_actualizacion`, `ultima_transmision` y `fecha_hora`
son `TIMESTAMP WITHOUT TIME ZONE`. Sus valores coinciden parcialmente con
eventos recientes, pero no hay documentación SQL, comentarios ni triggers que
establezcan inequívocamente su semántica o zona horaria. No se reinterpretan
ni convierten. La nueva API considera `ultima_observacion_at`; las plazas
existentes se mostrarán como `sin_datos` hasta recibir una telemetría válida
posterior a la migración. Esta decisión evita afirmar que una lectura antigua
sigue vigente.

La tabla de eventos sigue siendo un historial IoT, no una bitácora de acciones
administrativas. Los campos de auditoría se agregan solo a entidades
mutables. Las filas históricas conservan `created_at`/`updated_at` nulos porque
la fecha original no se conoce; un trigger asigna ambos al insertar filas
nuevas y mantiene `updated_at` al día desde API, worker u otros clientes SQL.

## Revisiones Alembic

- `0000_legacy_schema`: baseline exacto para una instalación vacía. En una
  instalación existente se debe verificar y adoptar con `alembic stamp`; no se
  debe ejecutar el `upgrade` del baseline sobre tablas pobladas.
- `0001_additive_mvp_fields`: ampliación aditiva y reversible. No cambia ni
  renombra columnas existentes, no backfillea tiempos ambiguos y conserva las
  filas de telemetría. Agrega auditoría, estado/ capacidad checks, índices y
  unicidad de `(sensor_id, event_uid)`.

Se verificó la salida SQL offline con `alembic upgrade head --sql`. El 22 de
noviembre de 2026 se respaldó la base `parkflow`, se adoptó el baseline
verificado y se aplicó `0001_additive_mvp_fields`. `alembic current` devuelve
`0001_additive_mvp_fields (head)` y `check_model_compatibility --target`
informa coincidencia. Las revisiones para otras bases existentes siguen el
procedimiento manual de `migrations/README.md`; no se autoejecutan al arrancar.

## Comandos de verificación

```console
python -m app.scripts.inspect_schema
python -m app.scripts.check_model_compatibility
python -m app.scripts.check_model_compatibility --target
alembic upgrade head --sql
```

El modo normal compara el modelo instalado; `--target` compara la estructura
posterior a las migraciones. Ningún comando de inspección modifica PostgreSQL.
