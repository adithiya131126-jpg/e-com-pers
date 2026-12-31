# STREETLANE deployment checklist

Render FastAPI backend + managed PostgreSQL + Cloudflare Pages frontend. This checklist does not create resources or deploy services.

## Before you deploy

- [ ] Backend tests pass (`cd backend; .\.venv\Scripts\python.exe -m unittest discover -s tests -v`).
- [ ] Frontend tests pass (`npm test` in `frontend`).
- [ ] Frontend production build passes (`npm run build` in `frontend`).
- [ ] `render.yaml` parses as valid YAML; Cloudflare Pages build settings match the frontend Vite project.
- [ ] Production configuration validation passes (construct production `Settings` with placeholders and call `validate_production()`).
- [ ] `DATABASE_URL` points to a PostgreSQL instance reachable from Render; `postgres://` and `postgresql://` are normalized to psycopg 3.
- [ ] Alembic migration rehearsed against a staging database (`alembic upgrade head`).
- [ ] `JWT_SECRET_KEY` is at least 32 characters, unique, and not committed.
- [ ] `PUBLIC_API_URL` is the public HTTPS API origin; `AUTH_EMAIL_ENABLED=false` and `EMAIL_VERIFICATION_REQUIRED=false`.
- [ ] Email verification stays disabled because outbound messages are prohibited.
- [ ] Tenant owner registration/login and production authorization checks pass; no global unscoped administrator credential is configured.
- [ ] `FRONTEND_SITE_URL` and `CORS_ORIGINS` match exactly (one HTTPS origin, no trailing slash).
- [ ] `CAMPAIGN_TEST_MODE=true` and `ALLOW_LIVE_CAMPAIGNS=false`.
- [ ] Shared PostgreSQL rate limits and campaign schedule tables exist at Alembic head; multi-instance claim/retry tests passed.
- [ ] `LOCAL_ADMIN_MODE=false`, `DEMO_MODE=false`, `SYNTHETIC_DEMO_DATA=false`.

## Deploy

- [ ] Create/select Render PostgreSQL (same region as API). Copy internal connection string.
- [ ] Create Render web service from `render.yaml`; set `sync: false` values in dashboard.
- [ ] Deploy API only after isolated staging rehearsal; confirm pre-deploy Alembic completed and `/api/health` returns healthy.
- [ ] Connect the repository to Cloudflare Pages; set root `frontend`, build command `npm ci && npm run build`, output `dist`, and `VITE_API_URL` to the Render API origin.
- [ ] Set `FRONTEND_SITE_URL` and `CORS_ORIGINS` on Render API; redeploy API.
- [ ] Trigger Cloudflare Pages build; verify site.

## After deploy

- [ ] `/api/health` returns healthy without authentication.
- [ ] `/api/tenants/register` and `/api/tenants/login` work; invalid credentials return 401; duplicate owner email returns 400.
- [ ] Tenant registration/login and shop isolation pass; per-shop API key create, rotation, revocation, integration event ingestion, recommendations, RFM/lifecycle segments, campaigns, and dashboard metrics work.
- [ ] Dashboard routes work after page refresh (Cloudflare Pages SPA fallback).
- [ ] Customer consent updates and signed unsubscribe are tenant-scoped; no message delivery is enabled.
- [ ] Customer export and erasure operate within the authenticated tenant and append audit records.
- [ ] Signed tracking tokens deduplicate in tests; campaign delivery is disabled, so no delivery/open-rate metric is claimed.
- [ ] Campaign previews/simulations work; email and SMS delivery are disabled.
- [ ] CORS rejects non-matching origins; unauthenticated admin access returns 401/403.

## Rollback

- [ ] Previous Render deploy and Cloudflare Pages deployment are available for coordinated rollback.
- [ ] PostgreSQL backup taken before any data import or schema change.
- [ ] Migration backward-compatible with previous app version; destructive downgrade refused.
