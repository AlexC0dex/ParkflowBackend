# Monitoreo administrativo (Fase 6)

Estas rutas son exclusivamente de lectura y requieren un JWT de administrador.
El `cliente_id` se obtiene del token: no existe un filtro de cliente aceptado
desde el navegador. Un recurso de otra organización devuelve `403`.

## Contratos

| Ruta | Propósito |
| --- | --- |
| `GET /api/v1/admin/sensores` | Lista paginada con `sede_id`, `zona_id`, `estado_operativo`, `vigencia` y `buscar`. |
| `GET /api/v1/admin/sensores/resumen` | Agregados completos del alcance autorizado. |
| `GET /api/v1/admin/sensores/{sensor_id}` | Detalle de un sensor propio. |
| `GET /api/v1/admin/sensores/por-zona` | Cobertura por zona, con filtro opcional `sede_id`. |
| `GET /api/v1/admin/telemetria` | Historial paginado con filtros temporales y de topología. |
| `GET /api/v1/admin/telemetria/resumen` | Agregaciones históricas para gráficos. |

`limit` está entre 1 y 100 y `offset` no puede ser negativo. Las rutas de
telemetría requieren fechas UTC con zona horaria y limitan el intervalo a siete
días. Las rutas estáticas se registran antes de `/sensores/{sensor_id}`.

## Definiciones

- **Estado operativo registrado**: valor administrativo de `sensor.estado_operativo`.
- **Telemetría vigente**: `plaza_estacionamiento.ultima_observacion_at` está entre
  el instante actual de la consulta y `STALE_AFTER_SECONDS` antes de este.
- **Sin transmisión reciente**: existe observación, pero está vencida o es futura.
- **Sin observaciones**: no existe `ultima_observacion_at`.
- **Cobertura de telemetría**: sensores con telemetría vigente / sensores
  registrados × 100. Es `null` cuando no hay sensores en el alcance.

La vigencia no representa conexión MQTT, uptime de red ni diagnóstico físico.
El resumen histórico usa explícitamente `telemetria_evento.observed_at`, no
`received_at`; ambos instantes se devuelven en cada evento.

## Consultas y rendimiento

La implementación refleja el esquema PostgreSQL y ejecuta solamente `SELECT`.
Usa los índices existentes de topología y `telemetria_evento(sensor_id,
observed_at)`. No se añadieron migraciones, índices ni cambios al worker. Los
rangos y la paginación evitan leer un historial completo.

## Prueba local aislada

```powershell
docker compose -f compose.yaml -f compose.local.yaml --profile local up -d db
docker build --target test -t parkflow-phase6-test .
docker run --rm --network parkflowbackend_default --env-file .env parkflow-phase6-test sh -c 'export PARKFLOW_TEST_DATABASE_URL="postgresql+psycopg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@db:5432/parkflow_test"; python -m pytest -q -p no:cacheprovider'
```

Esto no inicia el worker ni consume SQS. La fixture de integración crea y borra
un esquema temporal propio dentro de `parkflow_test`.
