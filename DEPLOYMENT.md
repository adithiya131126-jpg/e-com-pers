# STREETLANE production deployment preparation

This guide covers the prepared Docker Compose, FastAPI, PostgreSQL, and Nginx setup. It does not create AWS resources. The production stack expects an EC2 host, private RDS PostgreSQL, and a DNS name that you control. Replace every example value on the server; no real domain or credentials are included here.

## Safety and local preparation

The project-root `.env` and local JSON data are not part of the production environment file. Make a separate production file on the deployment host. The repository ignores `.env.production`, database backups, generated certificates, and the RDS CA file.

From Windows PowerShell in the project folder, inspect the placeholder file and copy it to a new, ignored file only when preparing a deployment host:

```powershell
Copy-Item .\PRODUCTION_ENV.example .\.env.production
notepad .\.env.production
```

Do not copy production credentials into the project-root `.env`, source code, command history, or chat. Use quoted values for secrets in `.env.production`. Keep the file readable only by the deployment operator on EC2.

Generate a JWT key locally. This prints the generated value in your PowerShell window; paste it only into the protected `.env.production` file on the server:

```powershell
[Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(48))
```

Set `APP_ENV=production`, `DATA_BACKEND=postgres`, `DEMO_MODE=false`, `SYNTHETIC_DEMO_DATA=false`, and `LOCAL_ADMIN_MODE=false`. Configure `JWT_SECRET_KEY`, `PUBLIC_API_URL`, and tenant-safe database settings. Keep `AUTH_EMAIL_ENABLED=false`, `EMAIL_VERIFICATION_REQUIRED=false`, `CAMPAIGN_TEST_MODE=true`, and `ALLOW_LIVE_CAMPAIGNS=false`. Email and SMS delivery, including test messages, is hard-disabled.

## Production architecture and network rules

`docker-compose.production.yml` runs the FastAPI API and the static frontend/Nginx gateway. PostgreSQL is external RDS; this file does not publish or run a PostgreSQL service. Only Nginx publishes ports 80 and 443. The backend is exposed only on the private Compose network. Nginx serves the React app, proxies `/api` to FastAPI, and overwrites forwarded client-IP headers before Uvicorn uses them for rate limits.

Rate limits use atomic PostgreSQL fixed-window counters keyed by operation, tenant, shop, and remote IP, so all API instances share the same limits. JSON development keeps an in-process limiter. The PostgreSQL migration creates the hashed-key counter table; old counters are pruned after 24 hours.

Production campaign simulations use PostgreSQL-backed shared job claims. Jobs honor per-tenant pause controls, but delivery and delivery retries are disabled. The application never opens an SMTP connection; campaigns remain previews/simulations.

Suggested AWS security-group rules when you later create infrastructure:

- EC2 inbound TCP 80 and 443 from the internet for HTTP challenge/redirect and HTTPS.
- EC2 inbound SSH TCP 22 only from your current administrator IP, or use AWS Systems Manager instead.
- RDS inbound TCP 5432 only from the EC2 security group. Keep RDS private and disable public access.
- No inbound rule for backend TCP 8000 or PostgreSQL TCP 5432 from the public internet.

Use an RDS PostgreSQL CA bundle and `sslmode=verify-full` in `DATABASE_URL`. The example expects the CA file at `deploy/certs/rds-global-bundle.pem`, mounted read-only in the API and database tools. Obtain the current bundle from the [AWS RDS certificate authority bundle page](https://truststore.pki.rds.amazonaws.com/).

## Build and validate before upload

The local `docker-compose.yml` remains for development. Production commands use the separate file:

```powershell
docker compose --env-file .env.production -f docker-compose.production.yml config --quiet
docker compose --env-file .env.production -f docker-compose.production.yml build
```

`config --quiet` checks Compose without printing the resolved environment. Build requires Docker Desktop. This project environment did not have Docker available, so Docker validation and a containerized PostgreSQL test were not run here.

The existing frontend tests/build and backend tests can be run without AWS:

```powershell
Push-Location .\backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
Pop-Location
Push-Location .\frontend
npm.cmd test
npm.cmd run build
Pop-Location
```

## PostgreSQL migration checks

For a local PostgreSQL migration smoke test when Docker Desktop is installed, use only a disposable local password. These commands use the existing development Compose profile, not the AWS production file:

```powershell
$env:POSTGRES_PASSWORD = 'streetlane-local-test-only'
$env:DATABASE_URL = 'postgresql+psycopg://streetlane:streetlane-local-test-only@postgres:5432/streetlane'
$env:DATA_BACKEND = 'postgres'
docker compose --profile postgres up -d postgres
docker compose --profile postgres run --rm backend alembic upgrade head
docker compose --profile postgres run --rm backend python -c "from app.data_store import data_store; data_store.ping(); print('PostgreSQL connection ready')"
docker compose --profile postgres down
Remove-Item Env:POSTGRES_PASSWORD, Env:DATABASE_URL, Env:DATA_BACKEND
```

Do not use `docker compose down -v`; that removes the local PostgreSQL volume. These commands were not run because Docker is unavailable here. The automated Alembic smoke test uses a temporary SQLite database and does not prove RDS connectivity.

For a production data import, first make and verify a separate backup. Copy the existing `backend/data` JSON collection files to the EC2 project directory without modifying the Windows originals. From EC2, after the production database and image are ready, the prepared migrator backs up the mounted source collections and then imports them:

```bash
docker compose --env-file .env.production -f docker-compose.production.yml build backend
docker compose --env-file .env.production -f docker-compose.production.yml --profile migration run --rm json-migrator
```

The JSON source directory is mounted read-only by this service; the import backup is written separately to `backups/json-migration`. Review the printed collection counts and verify the product catalogue, admin summary, and customer-owned records before switching traffic. No AWS database or real data migration has been tested in this phase.

## EC2 deployment outline

After Phase 2 is reviewed and AWS resource creation is explicitly approved:

1. Launch a supported Ubuntu EC2 host, install Docker Engine and the Compose plugin, and attach an instance role for any later AWS integrations. Keep the host and RDS in the same VPC; do not assign a public address to RDS.
2. Configure the security groups as listed above. Allocate an Elastic IP if you want a stable address.
3. Point your chosen DNS A record at the EC2 public address. No name is assumed by this project.
4. Copy the project to `/opt/streetlane`, create `.env.production` there, install the RDS CA bundle at `deploy/certs/rds-global-bundle.pem`, and restrict file permissions:

   ```bash
   sudo chown -R streetlane:streetlane /opt/streetlane
   sudo chmod 600 /opt/streetlane/.env.production
   chmod +x /opt/streetlane/deploy/scripts/*.sh
   ```

5. Start the HTTP bootstrap gateway so the ACME HTTP challenge can be served. Set `NGINX_CONFIG_FILE=./deploy/nginx/bootstrap-http.conf` in `.env.production`, then run:

   ```bash
   cd /opt/streetlane
   ./deploy/scripts/deploy.sh <immutable-image-tag>
   ```

6. Issue a certificate after DNS resolves to this host and inbound port 80 is reachable. Replace the placeholders with your own email and domain; no values are assumed:

   ```bash
   docker compose --env-file .env.production -f docker-compose.production.yml --profile tools run --rm certbot certonly --webroot -w /var/www/certbot --email <your-operations-email> --agree-tos --no-eff-email --cert-name streetlane -d <your-domain>
   ```

7. Set `NGINX_CONFIG_FILE=./deploy/nginx/production-https.conf` in `.env.production`, then restart the frontend gateway:

   ```bash
   docker compose --env-file .env.production -f docker-compose.production.yml up -d frontend
   ```

The HTTPS Nginx file redirects HTTP to HTTPS, permits TLS 1.2/1.3, adds security headers, serves SPA routes, and proxies `/api`. HSTS is enabled on HTTPS. Verify certificate renewal and the `/api/health` readiness endpoint before announcing the site.

## Database backups and restore

RDS automated backups and point-in-time recovery should be enabled when the RDS instance is created. The included host backup script additionally writes a compressed `pg_dump` file and SHA-256 checksum under the ignored `backups` directory:

```bash
cd /opt/streetlane
./deploy/scripts/backup-postgres.sh
sha256sum -c backups/<backup-file>.dump.sha256
```

The included systemd timer can run the backup once daily. Install it on EC2 after checking the service `User` and paths match your deployment:

```bash
sudo cp deploy/systemd/streetlane-backup.service /etc/systemd/system/
sudo cp deploy/systemd/streetlane-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now streetlane-backup.timer
systemctl list-timers streetlane-backup.timer
```

Copy backups to a separate encrypted storage location and test restores. Restore is intentionally limited to an empty recovery database and requires an explicit confirmation variable:

```bash
cd /opt/streetlane
RESTORE_CONFIRMATION=RESTORE_TO_EMPTY_DATABASE ./deploy/scripts/restore-postgres.sh backups/<verified-backup>.dump
```

Do not run restore against the live database as a routine rollback. The script does not drop tables; restoring into a non-empty database can fail partway. Use RDS point-in-time recovery or a new recovery database for incident recovery.

Certificate renewal is prepared with a daily systemd timer and reloads Nginx after Certbot renews:

```bash
sudo cp deploy/systemd/streetlane-certificate-renewal.service /etc/systemd/system/
sudo cp deploy/systemd/streetlane-certificate-renewal.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now streetlane-certificate-renewal.timer
systemctl list-timers streetlane-certificate-renewal.timer
```

## Updates and rollback

Use a unique immutable image tag such as a Git commit SHA. The deployment script builds tagged images, applies forward Alembic migrations, then starts the services:

```bash
./deploy/scripts/deploy.sh <new-image-tag>
```

Rollback changes the application image only:

```bash
./deploy/scripts/rollback.sh <previous-image-tag>
```

Schema changes are forward-only; the initial migration refuses a destructive downgrade. Confirm each new migration is compatible with the previous application image before deployment. Database restore is a separate, explicitly confirmed recovery action.

## Production limitations to resolve before public launch

- The storefront keeps the local demo-customer picker only in demo mode. Production mode shows customer sign-in/registration, keeps JWTs in memory, and sends tokens to owner-scoped customer APIs. The production `/api/customers` response does not expose the account directory.
- PostgreSQL runtime uses a collection compatibility store with normalized mirrors. Run the import against a staging RDS instance and reconcile counts/relationships before production traffic.
- AWS resource creation, monitoring, RDS backup/restore rehearsal, DNS, and all cloud deployment remain unverified and are not performed by these files.
- Checkout remains a demo flow; no payment gateway is integrated.
