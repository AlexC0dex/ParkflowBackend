# Alembic migrations

The revision chain has two stages:

- `0000_legacy_schema` creates the seven inspected legacy tables on a new,
  empty PostgreSQL database. It is a baseline, not a migration to run on a
  populated ParkFlow installation.
- `0001_additive_mvp_fields` adds UTC observation/receipt timestamps, event
  idempotency, audit columns, indexes and validated constraints without
  renaming or deleting existing columns or rows.

Online migrations use the connection's active PostgreSQL schema for audit
functions and triggers. Offline SQL generation targets `public`, matching the
documented ParkFlow deployment unless the generated script is reviewed and
adjusted for another schema.

## Existing ParkFlow database

1. Back up the database and check the live schema with
   `python -m app.scripts.check_model_compatibility`.
2. Review `docs/SCHEMA_COMPATIBILITY.md` and the generated SQL using
   `alembic upgrade head --sql`.
3. Since the existing database has no Alembic version table, adopt the verified
   legacy schema with `alembic stamp 0000_legacy_schema`.
4. After a human-reviewed maintenance window, apply the additive revision with
   `alembic upgrade head`.
5. Verify the target mapping with
   `python -m app.scripts.check_model_compatibility --target`.

The backend never runs migrations automatically at API or worker startup. Do
not stamp without confirming the database matches the baseline. Do not
downgrade an adopted production database through the baseline: that baseline's
downgrade drops the seven tables. The additive revision is reversible, but
downgrading it discards newly collected telemetry IDs and timestamps; back up
first.

The local `parkflow` database was backed up and manually advanced to
`0001_additive_mvp_fields` on 2026-11-22. Its active revision and target schema
were verified afterward. The backup is stored outside the project in a
mode-0600 file under `/tmp`; preserve it until the database is backed up again.
