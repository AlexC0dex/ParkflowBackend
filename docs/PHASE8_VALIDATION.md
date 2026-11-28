# Validación local de Fase 8

## Alcance

Esta validación se realizó únicamente contra los contenedores locales de PostgreSQL 16 y FastAPI. No se usaron servicios de AWS, credenciales de producción ni el worker.

## Corrección de monitoreo

El API administrativo de sensores devolvía `503 DEPENDENCY_UNAVAILABLE` con la base local inicializada mediante los scripts originales. La causa fue una diferencia de nombres entre contratos históricos: el adaptador de lectura exigía `telemetria_evento.observed_at`, mientras que el esquema local define la misma marca temporal como `telemetria_evento.fecha_hora`.

`SqlAlchemyMonitoringRepository` ahora detecta de forma explícita una de ambas columnas durante la reflexión del esquema y la expone internamente con el alias de contrato `observed_at`. Es una corrección de solo lectura: no modifica tablas, datos, reglas de negocio ni aislamiento por cliente. Los despliegues que ya tengan `observed_at` conservan el comportamiento anterior.

## Resultados ejecutados

- API local: `GET /health` respondió `200`.
- Autenticación local: administrador y operador iniciaron sesión correctamente con los usuarios sintéticos ya existentes.
- Administración de sensores: lista, resumen y cobertura respondieron `200` contra datos PostgreSQL locales.
- Telemetría: lista y resumen respondieron `200`; la instancia contenía 300 sensores y 143856 eventos al momento de la validación.
- Autorización: un operador recibió `403` en `/api/v1/admin/sensores` y mantuvo acceso `200` a sus sedes privadas.
- Integración PostgreSQL aislada: `10 passed` mediante el servicio Compose `test` y base `parkflow_test`.
- Suite completa aislada: `96 passed, 1 skipped`.

La única prueba omitida es `tests/test_docker_context.py`, que está condicionada a ejecutarse dentro de una copia de trabajo Git; no cubre autenticación, autorización, aislamiento ni integración de PostgreSQL.

## Comandos reproducibles

Desde la raíz del backend, con el entorno local ya iniciado:

```powershell
docker compose --env-file .env -f compose.yaml -f compose.local.yaml --profile local --profile test run --rm test

docker build --target test -t parkflow-test .
# Ejecute la suite completa inyectando PARKFLOW_TEST_DATABASE_URL desde el gestor local de secretos o desde .env.
docker run --rm --network parkflowbackend_default -e PARKFLOW_TEST_DATABASE_URL="<url-local-de-parkflow_test>" parkflow-test
```

No copie contraseñas en comandos, capturas ni documentación versionada.
