# Entorno local PostgreSQL

Copiar `.env.example` a `.env` y usar valores locales; no reutilizar credenciales AWS/RDS. El perfil local crea PostgreSQL 16 con volumen `postgres_data` y no publica 5432 al host.

```sh
docker compose -f compose.yaml -f compose.local.yaml --profile local up -d db api
docker compose -f compose.yaml -f compose.local.yaml --profile local ps
docker compose -f compose.yaml -f compose.local.yaml --profile local down
```

En la primera creación del volumen, `db/init/10-schema.sql` y `20-synthetic-data.sql` inicializan `parkflow`; `00` no se ejecuta porque `POSTGRES_DB` crea la base. `00-create-test-db.sh` crea `parkflow_test`, usada solo para integración.

```sh
docker compose -f compose.yaml -f compose.local.yaml --profile local --profile test run --rm test python -m pytest -q -p no:cacheprovider
```

Para el frontend, crear `ParkflowFrontend/.env.local` con `VITE_API_BASE_URL=/api/v1` y `VITE_API_PROXY_TARGET=http://127.0.0.1:8000`; ejecutar `npm run dev` desde ese proyecto. Las credenciales demo locales se deben establecer explícitamente; nunca se versionan.
