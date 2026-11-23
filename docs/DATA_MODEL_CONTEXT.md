# Contexto del modelo de datos de ParkFlow

## Propósito y autoridad

Este documento conserva el modelo conceptual aportado por el usuario para orientar el backend MVP. Debe leerse junto con `references/ParkFlow_Backend_MVP_Requerimientos.md`.

El modelo conceptual describe entidades, relaciones y ampliaciones propuestas. El esquema PostgreSQL real es la fuente de verdad para los nombres y tipos de columnas, restricciones y dependencias que ya existen. `parkflow.public` se inspeccionó el 22 de noviembre de 2026; el detalle vigente está en `docs/SCHEMA_INSPECTION.md` y la matriz de cambios en `docs/SCHEMA_COMPATIBILITY.md`. No se deben ejecutar migraciones destructivas ni asumir que los campos propuestos ya existen.

El contexto conceptual de las siete entidades fue proporcionado por el usuario
directamente en la conversación. El archivo independiente
`references/ParkFlow_Propuesta_Cambios_Arquitectura_Datos.docx` se añadió
después y se revisó íntegro: precisa la ruta de despliegue RDS Single-AZ →
Multi-AZ opcional, las verificaciones cloud y correcciones del informe. No
redefine el DDL instalado ni sustituye la inspección del esquema real.

## Entidades y campos

En esta tabla, “actual” conserva el sentido del documento conceptual; la comparación con PostgreSQL está en los documentos de inspección. Los campos propuestos solo estarán disponibles en runtime después de aplicar la revisión Alembic aprobada.

| Tabla | Campos conceptuales actuales | Campos propuestos |
| --- | --- | --- |
| `cliente` | `cliente_id` PK, `ruc`, `estado_contrato`, `fecha_inicio_servicio` | `nombre`, `created_at`, `updated_at` |
| `sede` | `sede_id` PK, `cliente_id` FK, `nombre_sede`, `direccion`, `ciudad`, `pais`, `capacidad_plazas`, `estado` | `created_at`, `updated_at` |
| `zona` | `zona_id` PK, `sede_id` FK, `nombre_zona`, `tipo_zona`, `vlan`, `capacidad_plazas` | `created_at`, `updated_at` |
| `plaza_estacionamiento` | `plaza_id` PK, `zona_id` FK, `codigo_plaza`, `numero_plaza`, `estado_actual`, `fecha_actualizacion` | `ultima_observacion_at`, `created_at`, `updated_at` |
| `sensor` | `sensor_id` PK, `plaza_id` FK, `mac_address`, `serial`, `modelo`, `estado_operativo`, `ultima_transmision` | `mqtt_client_id`, `created_at`, `updated_at` |
| `telemetria_evento` | `evento_id` PK, `sensor_id` FK, `plaza_id` FK, `estado_reportado`, `fecha_hora` | `event_uid`, `received_at` |
| `usuario` | `usuario_id` PK, `cliente_id` FK, `nombre`, `apellido`, `correo`, `tipo_usuario`, `estado` | `password_hash`, `created_at`, `updated_at` |

## Relaciones y reglas de negocio

- Un cliente tiene varias sedes y usuarios; cada sede pertenece a un cliente.
- Una sede tiene varias zonas; cada zona pertenece a una sede.
- Una zona tiene varias plazas; cada plaza pertenece a una zona.
- En el modelo conceptual una plaza tiene como máximo un sensor activo. Comprobar duplicados antes de proponer unicidad en `sensor.plaza_id`.
- La relación de PostgreSQL entre sensor y plaza es autoritativa. Antes de aceptar telemetría, validar sensor, cliente, sede y tópico; no confiar en un identificador de plaza enviado por el dispositivo.
- El sensor informa `libre` u `ocupado`. `sin_datos` se calcula para la API cuando la última observación válida supera el umbral configurable de frescura (90 segundos por defecto). Un sensor atrasado nunca debe convertirse en una plaza libre.
- Un evento antiguo no reemplaza el estado vigente si ya existe una observación posterior. Puede conservarse en el historial según la política acordada, pero no debe retroceder el estado actual.
- Insertar el evento y actualizar la plaza en una misma transacción SQL. El historial de telemetría debe ser inmutable durante el procesamiento normal.
- `evento_id` es la clave primaria interna. El `event_id` del mensaje del sensor corresponde conceptualmente a `event_uid`; la idempotencia requiere unicidad en `(sensor_id, event_uid)`, después de comprobar filas duplicadas existentes.
- `fecha_hora` podría corresponder a la observación del sensor (`observed_at`), pero su semántica debe confirmarse en SQL. `received_at` representa cuándo recibió el mensaje la plataforma; son instantes distintos.
- Se desconoce el significado actual de `fecha_actualizacion`. No reutilizarlo como hora de observación sin verificarlo. `ultima_observacion_at` es el campo propuesto para calcular frescura.
- `sensor_operativo` en la API pública no debe exponer `mac_address`, `serial` ni credenciales del dispositivo. El adapter compara `estado_operativo` con `ACTIVE_SENSOR_STATUSES`; estado inactivo o desconocido fuerza la plaza a `sin_datos`, aunque el timestamp aún esté dentro de los 90 segundos.
- Cada usuario pertenece a un cliente. La autorización administrativa debe limitar sus sedes a ese cliente. `password_hash` debe almacenar un hash Argon2id, nunca una contraseña en texto plano.

## Auditoría y fechas

Para las entidades de negocio mutables se proponen `created_at` y `updated_at`, con `TIMESTAMPTZ` de PostgreSQL e instantes UTC. `updated_at` registra una modificación de la fila; no es la hora de observación del sensor. La actualización debe realizarse de forma consistente en la aplicación o mediante un mecanismo de base de datos revisado.

La telemetría es historial de eventos, no auditoría de acciones administrativas. En los eventos se conserva la hora de observación y se propone `received_at`; el procesamiento normal no modifica filas históricas. Se puede evaluar una tabla de auditoría administrativa separada si operaciones sensibles requieren actor, entidad, acción y fecha.

## Restricciones e índices candidatos

Antes de proponer migraciones, revisar las restricciones, índices, duplicados, nulabilidad y reglas de claves foráneas existentes. Candidatos:

- Claves foráneas para las relaciones conceptuales.
- Índices en `sede(cliente_id)`, `zona(sede_id)`, `plaza_estacionamiento(zona_id)`, `sensor(plaza_id)` y `telemetria_evento(sensor_id, fecha_hora)`.
- Unicidad `(sensor_id, event_uid)` para idempotencia.
- Unicidad de `sensor.mqtt_client_id` y, si se confirma un único sensor por plaza, de `sensor.plaza_id`.
- Unicidad `(zona_id, codigo_plaza)` si el código solo debe ser único dentro de su zona.
- CHECK para estados permitidos y capacidades no negativas.
- Definir si `usuario.correo` será único globalmente o dentro de cada cliente.

Son propuestas, no hechos verificados ni migraciones aprobadas. Justificar los índices con las consultas reales de la API. Conciliar `capacidad_plazas` almacenada con el conteo de plazas existentes antes de decidir cuál determina `capacidad_total` en la API.

## Correspondencia con los requisitos

| Requisito | Tablas/componentes principales |
| --- | --- |
| PF-MVP-01 | Configuración y conexión a PostgreSQL |
| PF-MVP-02 | `cliente`, `sede`, `zona`, `plaza_estacionamiento` |
| PF-MVP-03 | `sede`, `zona`, `plaza_estacionamiento` |
| PF-MVP-04 | `zona`, `plaza_estacionamiento`, `sensor` |
| PF-MVP-05 | `sede`, `zona`, `plaza_estacionamiento` |
| PF-MVP-06 | `sensor`, `plaza_estacionamiento`, `telemetria_evento` |
| PF-MVP-07 | Todas las entidades y restricciones verificadas |
| PF-MVP-08 | `usuario`, `cliente`, `sede` |
| PF-MVP-09 | Configuración de conexiones y persistencia |
| PF-MVP-10 | Seguridad, trazabilidad y política de auditoría |

## PostgreSQL local y Amazon RDS

Configurar `DATABASE_URL_WRITER` y `DATABASE_URL_READER` opcional. Sin URL reader, reutilizar el writer para lecturas y escrituras. Todas las escrituras y las lecturas que requieren consistencia inmediata van al writer. El reader queda solo para lecturas tolerantes a retrasos de réplica. Esto prepara la aplicación; no crea recursos AWS ni un clúster RDS.

El runtime expone `DatabaseEngines.writer`, `DatabaseEngines.reader`, `read_engine(tolerate_replication_lag=...)` y `session_factory(...)`. Los repositorios de consulta y autenticación usan writer para consistencia inmediata; el worker escribe en writer. El reader queda disponible para consultas futuras que acepten retraso.

## Inspección y migraciones

El repositorio no contiene un DDL histórico independiente completo; el informe PDF conserva una captura parcial. La inspección en vivo confirmó las siete tablas y su estructura. El modelo instalado está en `app/models/current.py`; el modelo objetivo está aislado en `app/models/proposed.py`.

1. Ejecutar `python -m app.scripts.check_model_compatibility` antes de adoptar
   el baseline para confirmar que el esquema instalado no cambió.
2. Revisar el SQL con `alembic upgrade head --sql` y tomar un backup.
3. En la base existente, adoptar el baseline con `alembic stamp 0000_legacy_schema`
   y aplicar `alembic upgrade head` manualmente, tras aprobación. No ejecutar
   el baseline como upgrade sobre tablas pobladas.
4. Confirmar el esquema objetivo con
   `python -m app.scripts.check_model_compatibility --target`.
5. No convertir los timestamps legacy ni backfillear observaciones históricas:
   plazas sin `ultima_observacion_at` se devuelven como `sin_datos`.
