# Inspección de PostgreSQL local

Fecha: 2026-11-22. Conexión comprobada a PostgreSQL 18.7, base `parkflow`,
esquema `public`. El informe no contiene credenciales ni datos de filas.

## Tablas y columnas actuales

| Tabla | Columnas reales (tipo; `?` = nullable) |
| --- | --- |
| `cliente` | `cliente_id INTEGER` PK serial; `ruc VARCHAR(20)` NOT NULL; `estado_contrato VARCHAR(50)?`; `fecha_inicio_servicio DATE?` |
| `sede` | `sede_id INTEGER` PK serial; `cliente_id INTEGER?` FK→`cliente`; `nombre_sede VARCHAR(100)` NOT NULL; `direccion VARCHAR(200)?`; `ciudad VARCHAR(100)?`; `pais VARCHAR(100)?`; `capacidad_plazas INTEGER?`; `estado VARCHAR(20)?` |
| `zona` | `zona_id INTEGER` PK serial; `sede_id INTEGER?` FK→`sede`; `nombre_zona VARCHAR(100)` NOT NULL; `tipo_zona VARCHAR(50)?`; `vlan VARCHAR(50)?`; `capacidad_plazas INTEGER?` |
| `plaza_estacionamiento` | `plaza_id INTEGER` PK serial; `zona_id INTEGER?` FK→`zona`; `codigo_plaza VARCHAR(50)` NOT NULL; `numero_plaza INTEGER?`; `estado_actual VARCHAR(50)?`; `fecha_actualizacion TIMESTAMP WITHOUT TIME ZONE?` |
| `sensor` | `sensor_id INTEGER` PK serial; `plaza_id INTEGER?` FK→`plaza_estacionamiento`; `mac_address VARCHAR(50)?` UNIQUE; `serial VARCHAR(100)?`; `modelo VARCHAR(100)?`; `estado_operativo VARCHAR(50)?`; `ultima_transmision TIMESTAMP WITHOUT TIME ZONE?` |
| `telemetria_evento` | `evento_id INTEGER` PK serial; `sensor_id INTEGER?` FK→`sensor`; `plaza_id INTEGER?` FK→`plaza_estacionamiento`; `estado_reportado VARCHAR(50)?`; `fecha_hora TIMESTAMP WITHOUT TIME ZONE?` |
| `usuario` | `usuario_id INTEGER` PK serial; `cliente_id INTEGER?` FK→`cliente`; `nombre VARCHAR(100)` NOT NULL; `apellido VARCHAR(100)` NOT NULL; `correo VARCHAR(150)` NOT NULL UNIQUE; `tipo_usuario VARCHAR(50)?`; `estado VARCHAR(20)?` |

Las siete tablas conceptuales están presentes. Las secuencias observadas son
las generadas para los IDs seriales. No se encontraron columnas de auditoría,
`password_hash`, `mqtt_client_id`, `event_uid`, `received_at` ni
`ultima_observacion_at`. Tampoco había checks ni índices secundarios; las
únicas restricciones únicas eran MAC y correo. No había triggers en las
entidades mutables inspeccionadas.

## Comprobaciones agregadas de datos

- Conteos por tabla: 2 clientes, 2 sedes, 2 zonas, 3 plazas, 3 sensores,
  2 eventos y 2 usuarios.
- Estados existentes: sedes `ACTIVO`; plazas `LIBRE` y `OCUPADO`; sensores
  `ONLINE` y `OFFLINE`; usuarios `ACTIVO` con perfiles `ADMIN` y `OPERADOR`.
- No se encontraron capacidades negativas, referencias huérfanas en las
  relaciones comprobadas, plaza de evento incongruente con su sensor,
  duplicados de `(zona_id, codigo_plaza)` ni plazas con múltiples sensores.
- Las fechas legacy consultadas no eran nulas en las filas actuales. Esto no
  confirma si representan observación o recepción ni su zona horaria.

Las comprobaciones se limitaron a metadatos, conteos y dominios; no se copiaron
valores personales, MAC, seriales ni cuerpos de telemetría a este documento.
