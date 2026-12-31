# STREETLANE backup and restore

Managed PostgreSQL + Cloudflare Pages frontend. Backups are taken at the database provider; this repository never automates a production restore and never overwrites production data automatically.

## Backups

### Render PostgreSQL (recommended)
Enable provider-managed automated backups and point-in-time recovery in the Render dashboard before accepting real data. Keep a retention window appropriate for the workload.

### Manual backup (workstation with PostgreSQL client tools)
Do not include the password in command text. Set connection values from an approved password manager/provider console:

```powershell
New-Item -ItemType Directory -Path .\backups -Force | Out-Null
$backupFile = '.\backups\streetlane-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.dump'
pg_dump --format=custom --no-owner --file $backupFile --host $env:PGHOST --port $env:PGPORT --username $env:PGUSER --dbname $env:PGDATABASE
if ($LASTEXITCODE -ne 0) { throw 'pg_dump failed; do not use this backup.' }
```

Store the backup file outside Git (`.env`, secrets, database backups, and logs are ignored by Git).

## Restore

Restore only into a separately provisioned empty staging or recovery database. Do not reset, clean, or overwrite an existing database:

```powershell
pg_restore --format=custom --no-owner --no-privileges --host $env:PGHOST --port $env:PGPORT --username $env:PGUSER --dbname $env:PGDATABASE $backupFile
```

After restore, verify the Alembic revision and schema/table counts before pointing any API at it. If the archive is from before a migration, rehearse `alembic upgrade head` only on that isolated recovery target.

## Do not overwrite production data

- `backend/migrate_json_to_postgres.py` stops if a target collection already has rows; it does not remove or alter source JSON.
- Run JSON imports only against a separate, empty staging database and reconcile counts first.
- Render runs `alembic upgrade head` once in the pre-deploy command. There is no destructive automatic downgrade.

## Rollback

Use Render deploy history and the Cloudflare Pages deployment history to roll back the API and frontend together. Database schema changes must remain backward-compatible with the previous app version.
