# STREETLANE on Render + Cloudflare Pages + managed PostgreSQL

This prepares the React/Vite multi-tenant SaaS dashboard, FastAPI API, and PostgreSQL schema for deployment. No Render service, PostgreSQL instance, Cloudflare Pages site, domain, or paid resource is created by these files. Actual deployment is a manual step in provider dashboards.

## Architecture

- Backend: Render Web Service (Python) from `backend`; Alembic runs in the pre-deploy command.
- Database: separately provisioned managed PostgreSQL, connected through `DATABASE_URL`.
- Frontend: Cloudflare Pages (React + Vite), building `frontend` and publishing `dist`, calling the Render API through `VITE_API_URL`.

## Render Blueprint (`render.yaml`)

`render.yaml` declares:
- `streetlane-api`: Python web service, plan `starter`, rootDir `backend`, build `pip install -r requirements.txt`, pre-deploy `alembic upgrade head`, health check `/api/health`, automatic deploys off. The paid-capable plan is only a declaration; this repository creates no resources.

The `DATABASE_URL` is set manually in the Render dashboard (`sync: false`). No Render PostgreSQL instance is created by this Blueprint; use an existing Render PostgreSQL instance.

Environment variables set safely in the Blueprint (non-secret defaults):
- `APP_ENV=production`
- `DATA_BACKEND=postgres`
- `LOCAL_ADMIN_MODE=false`
- `DEMO_MODE=false`
- `SYNTHETIC_DEMO_DATA=false`
- `CAMPAIGN_TEST_MODE=true`
- `ALLOW_LIVE_CAMPAIGNS=false`

Variables that must be set in the Render dashboard (`sync: false`, values never committed):
- `DATABASE_URL` â€” Render PostgreSQL internal connection string.
- `JWT_SECRET_KEY` â€” random value of at least 32 characters.
- `PUBLIC_API_URL` — public HTTPS API origin for signed tracking links.
- `AUTH_EMAIL_ENABLED=false` and `EMAIL_VERIFICATION_REQUIRED=false` — outbound account messages are prohibited.
- Tenant owners register their own business workspaces through the dashboard; no global admin credential is required.
- `FRONTEND_SITE_URL` â€” exact HTTPS origin of the Cloudflare Pages production site.
- `CORS_ORIGINS` â€” exactly the same single HTTPS origin as `FRONTEND_SITE_URL`.
- Email and SMS delivery, including test messages, is hard-disabled. Do not configure SMTP credentials. Campaign pages support previews and simulations only. Email-based password recovery and verification are unavailable; account recovery requires an authorized administrator.

PostgreSQL stores shared hashed rate-limit counters and tenant campaign leases. Do not scale multiple API instances until Alembic is at head and staging verifies rate-limit sharing, scheduler claims/retries, and paused campaign behavior.

Generate a JWT secret locally:

```powershell
[Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(48))
```

## Provider plan and database durability

Provider plan limits, availability, and pricing can change. Verify current Render terms before provisioning. The Blueprint defines the API service only and does not create a PostgreSQL instance; use an existing managed PostgreSQL database and configure `DATABASE_URL`. For production, require persistent storage and tested automated backups/point-in-time recovery.

## Manual deployment steps

1. Push the reviewed branch to the Git provider.
2. In Render, create or use an existing PostgreSQL instance (same region as the API). Copy its internal connection string.
3. Create the Render web service from `render.yaml`. During creation, set the `sync: false` values in the Render dashboard; set `DATABASE_URL` to the PostgreSQL internal connection string.
4. Deploy the API only after an isolated staging migration rehearsal. Confirm the pre-deploy Alembic command completed and `/api/health` returns healthy without authentication.
5. After the Cloudflare Pages site URL is known, set `FRONTEND_SITE_URL` and `CORS_ORIGINS` on the Render API to that exact origin, then redeploy the API.
6. Connect the repository in Cloudflare Pages. Set root directory to `frontend`, build command `npm ci && npm run build`, output directory `dist`. Set `VITE_API_URL` to the Render API origin (no trailing slash). Trigger a build.
7. Verify workspace registration/login, tenant and shop isolation, shop API key create/revoke, product/customer/event sync, recommendations, RFM/lifecycle segments, campaign test-mode behavior, and the dashboard after route refresh.

## Migrations

The API start script runs `alembic upgrade head` before Uvicorn. The initial migration is forward-only and refuses a destructive automatic downgrade. Run against a staging database first:

```powershell
Set-Location backend
$env:DATA_BACKEND = 'postgres'
$env:DATABASE_URL = '<staging PostgreSQL connection string>'
python -m alembic upgrade head
```

## Optional JSON import

`backend/migrate_json_to_postgres.py` copies source JSON collections to a timestamped backup, requires an Alembic-managed schema and an empty matching collection target, imports collections, and checks stored counts. It never alters source JSON and stops if a target collection already has rows. Rehearse against a separate, empty staging database before any production import. See `BACKUP_RESTORE.md`.

## Security checklist

- `LOCAL_ADMIN_MODE`, `DEMO_MODE`, `SYNTHETIC_DEMO_DATA` are false in production.
- `JWT_SECRET_KEY` is at least 32 characters and never committed.
- Production admin APIs require JWT; `LOCAL_ADMIN_MODE` bypass is disabled.
- `CORS_ORIGINS` exactly matches `FRONTEND_SITE_URL` (HTTPS only, no `*`, no localhost).
- `CAMPAIGN_TEST_MODE=true` and `ALLOW_LIVE_CAMPAIGNS=false`; email and SMS sends remain disabled.

## Rollback

Use Render deploy history to roll back the API together with the Cloudflare Pages deployment. Database migrations must remain backward-compatible with the previous app version. Take a PostgreSQL backup before importing or changing production data.
