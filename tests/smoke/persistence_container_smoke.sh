#!/usr/bin/env bash
# Local Compose only: verify persisted rows and a restore without replacing the live DB.
set -euo pipefail

compose=(docker compose -f compose.yaml -f compose.local.yaml --profile local)
scratch_dir=$(mktemp -d /tmp/parkflow-restore-check.XXXXXX)
dump_file="$scratch_dir/parkflow.dump"
restore_db="parkflow_restore_check_${scratch_dir##*.}"
restore_created=0

cleanup() {
  status=$?
  if (( restore_created )); then
    if ! "${compose[@]}" exec -T db sh -c \
      'dropdb --if-exists -U "$POSTGRES_USER" "$1"' sh "$restore_db"; then
      echo "No se pudo eliminar la base temporal $restore_db" >&2
      status=1
    fi
  fi
  rm -f -- "$dump_file"
  rmdir -- "$scratch_dir"
  exit "$status"
}
trap cleanup EXIT

fingerprint() {
  "${compose[@]}" exec -T db sh -c \
    'psql -X -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$1" -c "SELECT count(*)::text || chr(58) || coalesce(max(plaza_id)::text, chr(45)) FROM plaza_estacionamiento"' \
    sh "$1"
}

source_db=$("${compose[@]}" exec -T db sh -c 'printf %s "$POSTGRES_DB"')
before=$(fingerprint "$source_db")
count=${before%%:*}
if ! [[ "$count" =~ ^[1-9][0-9]*$ ]]; then
  echo "Se requiere al menos una plaza para comprobar persistencia; resultado: $before" >&2
  exit 1
fi

"${compose[@]}" restart db
ready=0
for (( attempt=0; attempt<30; attempt++ )); do
  if "${compose[@]}" exec -T db sh -c \
    'pg_isready -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"'; then
    ready=1
    break
  fi
  sleep 1
done
if (( ! ready )); then
  echo "PostgreSQL no volvió a estar listo en 30 segundos" >&2
  exit 1
fi

after=$(fingerprint "$source_db")
if [[ "$before" != "$after" ]]; then
  echo "La huella cambió tras reiniciar: antes=$before después=$after" >&2
  exit 1
fi

"${compose[@]}" exec -T db sh -c \
  'pg_dump --format=custom -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$dump_file"
if [[ ! -s "$dump_file" ]]; then
  echo "El respaldo temporal está vacío" >&2
  exit 1
fi

"${compose[@]}" exec -T db sh -c \
  'createdb -U "$POSTGRES_USER" "$1"' sh "$restore_db"
restore_created=1
"${compose[@]}" exec -T db sh -c \
  'pg_restore --no-owner -U "$POSTGRES_USER" -d "$1"' sh "$restore_db" < "$dump_file"
restored=$(fingerprint "$restore_db")
if [[ "$after" != "$restored" ]]; then
  echo "La restauración no conserva la huella: origen=$after restaurado=$restored" >&2
  exit 1
fi

printf 'Persistencia y restauración verificadas: plazas/max_id=%s\n' "$restored"
