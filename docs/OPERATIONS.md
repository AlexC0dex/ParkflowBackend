# Operación y recuperación

El ensayo local de reinicio, respaldo temporal y restauración en una base
desechable pasó en Docker Compose con la huella de plazas `600:600`. Los
procedimientos para RDS y la recuperación cloud aún no se han ejecutado.

## Limpieza segura de pruebas Docker

Antes de una prueba, registra `docker ps -a`, `docker network ls`,
`docker volume ls` y `docker images` para distinguir los recursos existentes.
Usa un nombre de proyecto Compose exclusivo para esa prueba. Al terminar,
detén y elimina solo sus contenedores, redes y las imágenes locales que esa
misma prueba haya creado. No borres volúmenes: pueden contener la base local u
otros datos críticos. No uses `docker system prune`, `docker volume prune` ni
`docker compose down -v`. Verifica al final que los recursos preexistentes
sigan presentes y que los nuevos contenedores estén detenidos/eliminados.

## Desarrollo local

- Arranque: `docker compose -f compose.yaml -f compose.local.yaml --profile local up --build -d`.
- Estado: `docker compose -f compose.yaml -f compose.local.yaml --profile local ps`.
- Logs: `docker compose -f compose.yaml -f compose.local.yaml --profile local logs --tail=200 api worker db`.
- Parada: `docker compose -f compose.yaml -f compose.local.yaml --profile local down`; el volumen `postgres_data` se
  conserva. No agregar `-v` salvo que se quiera eliminar deliberadamente la
  base local.

## Persistencia tras reinicio

Con al menos una plaza cargada, compara una huella simple antes y después de
reiniciar solo el contenedor PostgreSQL. El volumen y las filas se conservan:

```sh
sudo bash tests/smoke/persistence_container_smoke.sh
```

Este ensayo también crea un dump privado temporal, lo restaura en una base
desechable, compara la huella y elimina ambos recursos al terminar. Ejecuta el
script desde la raíz del repositorio; reinicia únicamente `db` y no borra el
volumen. Para hacer solo la comprobación manual de reinicio:

```sh
verify_persistence() {
  local before after
  before=$(docker compose -f compose.yaml -f compose.local.yaml --profile local exec -T db sh -c \
    'psql -X -At --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -c "SELECT count(*)::text || chr(58) || coalesce(max(plaza_id)::text, chr(45)) FROM plaza_estacionamiento"') || return 1
  [ "${before%%:*}" -gt 0 ] || return 1
  docker compose -f compose.yaml -f compose.local.yaml --profile local restart db || return 1
  docker compose -f compose.yaml -f compose.local.yaml --profile local exec -T db sh -c \
    'i=0; until pg_isready -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"; do i=$((i + 1)); [ "$i" -lt 30 ] || exit 1; sleep 1; done' || return 1
  after=$(docker compose -f compose.yaml -f compose.local.yaml --profile local exec -T db sh -c \
    'psql -X -At --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -c "SELECT count(*)::text || chr(58) || coalesce(max(plaza_id)::text, chr(45)) FROM plaza_estacionamiento"') || return 1
  printf 'antes=%s despues=%s\n' "$before" "$after"
  [ -n "$after" ] && [ "$before" = "$after" ]
}
verify_persistence
```

El comando devuelve error si no hay plazas, falla una consulta o PostgreSQL no
vuelve a estar listo en unos 30 segundos. Carga datos de demostración en un
entorno de desarrollo antes de ejecutarlo. La igualdad de la huella comprueba
la conservación básica de filas, no sustituye un ensayo de restauración.

## Backup local

```sh
backup_dir="$HOME/parkflow-backups"
umask 077
mkdir -p "$backup_dir"
docker compose -f compose.yaml -f compose.local.yaml --profile local exec -T db sh -c \
  'pg_dump --format=custom --username "$POSTGRES_USER" "$POSTGRES_DB"' \
  > "$backup_dir/parkflow_$(date -u +%Y%m%dT%H%M%SZ).dump"
```

Confirma que el archivo no esté vacío. El directorio se encuentra fuera del
repositorio; `.gitignore` y `.dockerignore` excluyen además archivos `.dump`.

## Prueba de restauración local

Restaura primero en una base desechable, no encima de la base activa:

```sh
backup_file="$HOME/parkflow-backups/parkflow_YYYYMMDDTHHMMSSZ.dump"
docker compose -f compose.yaml -f compose.local.yaml --profile local exec -T db sh -c \
  'createdb --username "$POSTGRES_USER" parkflow_restore_check'
docker compose -f compose.yaml -f compose.local.yaml --profile local exec -T db sh -c \
  'pg_restore --no-owner --username "$POSTGRES_USER" --dbname parkflow_restore_check' \
  < "$backup_file"
```

Sustituye `YYYYMMDDTHHMMSSZ` por la marca de tiempo del dump generado.
Después valida tablas y filas con una cuenta de solo lectura. Eliminar la base
`parkflow_restore_check` solo después de validar el backup y confirmar que no
se necesita conservar ese ensayo.

## Uso con RDS

Configura `DATABASE_URL_WRITER` con el endpoint escritor RDS y ejecuta sin el
perfil `local`. `DATABASE_URL_READER` puede apuntar a la réplica, pero las
consultas actuales de disponibilidad y administración usan el writer para
consistencia. Los snapshots/backups de RDS, retención, cifrado, alertas,
permisos IAM y restauración deben configurarse y ensayarse en AWS; este
repositorio no crea ni configura esos recursos.

Antes de una actualización, toma y valida un backup, revisa el estado Alembic y
las migraciones aprobadas, despliega la nueva imagen y comprueba `/health`,
`/ready`, OpenAPI y logs. No se ejecutan migraciones automáticamente en el
arranque de API o worker.
