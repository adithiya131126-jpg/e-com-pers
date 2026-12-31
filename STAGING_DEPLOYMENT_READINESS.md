# STREETLANE AI staging deployment readiness

This checklist prepares a staging release. It does not create cloud resources, connect to a database, deploy, send messages, or change production data.

## Current review

- Production settings validation requires PostgreSQL, a 32-character JWT secret, disabled demo data/local admin, HTTPS API/frontend URLs, matching HTTPS CORS origin, and campaign/email delivery disabled.
- SQLAlchemy normalizes standard PostgreSQL URLs to psycopg 3 and enables `pool_pre_ping`. Pool size, overflow, timeout, and recycle values are configurable.
- Render runs `alembic upgrade head` in `preDeployCommand`; application startup also requires the database schema to match the current Alembic head. Render documents pre-deploy commands for migrations and limits this feature to paid-capable web services. See [Render deploys](https://render.com/docs/deploys).
- `/api/health/live` is a process liveness check. `/api/health` is readiness: on PostgreSQL it queries the database and checks the Alembic revision. Render is configured to use readiness.
- The application uses bearer tokens in API headers, not authentication cookies. CORS does not enable credentials. HTTPS is enforced for the production API/frontend URLs and allowed CORS origins; the Nginx production configuration redirects HTTP and enables TLS 1.2/1.3 and HSTS.
- Application logs go to stdout/stderr. Unhandled API responses are generic and the handler logs exception type and a sanitized path. No external error-monitoring or alerting integration is configured in this repository.
- `.env`, database data files, logs, backups, and private certificates are ignored by Git. The frontend only needs the public API base URL; provider and database credentials belong in backend secret settings.
- The existing backup guide uses `pg_dump` and restores only to an empty, separate database. No managed backup policy or restore rehearsal has been verified.
- `render.yaml` contains placeholders for required `DATABASE_URL`, `JWT_SECRET_KEY`, frontend/API URLs, and `CORS_ORIGINS`. Its current `starter` service plan is paid-capable; no Render database resource is declared in the Blueprint.

## Blockers before a staging deploy

- Provision or select a **dedicated staging PostgreSQL database**, separate from production, and provide its connection URL through the staging secret manager. No database connection was made during this review.
- Confirm the selected database route and TLS policy. The sample URL specifies `sslmode=require`; Render notes TLS behavior differs for internal and external connections. Use the internal URL for same-region Render services where appropriate, and require TLS for external connections. See [Render PostgreSQL connection guidance](https://render.com/docs/postgresql-creating-connecting).
- Set staging values for `JWT_SECRET_KEY` (unique random value, at least 32 characters), `DATABASE_URL`, `FRONTEND_SITE_URL`, `PUBLIC_API_URL`, and exactly matching `CORS_ORIGINS`. Keep `LOCAL_ADMIN_MODE=false`, `DEMO_MODE=false`, `SYNTHETIC_DEMO_DATA=false`, `CAMPAIGN_TEST_MODE=true`, `ALLOW_LIVE_CAMPAIGNS=false`, `AUTH_EMAIL_ENABLED=false`, and `EMAIL_VERIFICATION_REQUIRED=false`.
- Set `APP_ENV=production` for a production-like staging configuration, or explicitly set `LOCAL_ADMIN_MODE=false` for any non-production `APP_ENV`; local admin mode defaults on outside exact production when unset.
- Review the wildcard `--forwarded-allow-ips=*` in Render, `backend/start.sh`, and production Compose. Uvicorn documents `*` as trusting forwarded headers from every peer. Before staging, confirm the hosting edge strips client-supplied forwarded headers and that the API cannot be reached around that edge; otherwise use the platform's trusted proxy ranges. This affects the client address used by rate limits. See [Uvicorn proxy settings](https://uvicorn.dev/settings/?h=reload).
- Configure a staging backup/retention policy and complete a restore drill against a separate empty recovery database. Record the restored Alembic revision and row/count checks before relying on staging data.
- Configure platform log retention and alerts for repeated readiness failures, application crashes, database connectivity, and resource exhaustion. No external error monitor or alert destination is defined here.
- Confirm the staging Cloudflare Pages build uses Node 22, `npm ci && npm run build`, output directory `dist`, and the staging `VITE_API_URL`. Cloudflare documents `dist` as the Vite output directory. See [Cloudflare Pages build configuration](https://developers.cloudflare.com/pages/configuration/build-configuration/).

## Optional integration credentials

Leave these unset unless the staging test explicitly includes that provider. No live credentials are required to stage the core app.

- Shopify OAuth: `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET`, exact `SHOPIFY_OAUTH_SCOPES`, HTTPS `SHOPIFY_REDIRECT_URI` registered in the Shopify app, and a stable Fernet `SHOPIFY_TOKEN_ENCRYPTION_KEY`.
- Amazon Creators: client ID/secret, supported API version, partner tag, and marketplace.
- Flipkart Affiliate: affiliate ID and token.
- eBay: client ID/secret, marketplace ID, and an explicit decision to use sandbox or production.
- Direct Shopify Storefront adapter: shop domain and Storefront token.

Real integration checks require authorized credentials and are not part of this checklist’s default staging gate. Do not put these values in frontend build variables, source control, URLs, or logs.

## Staging runbook

1. Confirm the staging frontend, API, and PostgreSQL resource are isolated from production. Store secrets only in the staging secret manager.
2. Validate configuration without a database connection. The existing suite includes production configuration validation with placeholder values; separately confirm the actual staging variables are present without printing them.
3. Back up the empty/new staging database if provider policy requires it. Apply migrations once before API startup:
   - Render: allow the configured `preDeployCommand: alembic upgrade head` to complete and review its result.
   - Docker Compose: the production Compose file starts Uvicorn directly and does **not** run Alembic. Run `alembic upgrade head` as a one-off command against the verified staging URL before starting the API. Do not add migration execution to every replica’s startup.
4. Start the API and confirm `/api/health/live` returns 200 and `/api/health` returns 200 with `database: ready`. Confirm a deliberately unavailable staging database makes readiness return 503 in an isolated test.
5. Verify the staging frontend origin is the only allowed CORS origin, HTTPS is active end-to-end, and the browser sends bearer credentials only to the staging API.
6. Run backend tests, frontend tests/build, and the Chromium E2E audit against staging-safe data. Keep campaign delivery disabled and use synthetic fixtures or staging-only records.
7. Test backup and restore using an isolated staging recovery database. Verify schema revision and sample counts before application-level checks.
8. Review provider status without credentials. If a provider is intentionally enabled, run only its authorized staging test and record the actual response/status. Do not infer connectivity from configured credentials.
9. Verify logs contain no credentials, access tokens, full database URLs, customer payloads, or provider response bodies. Confirm alerts reach the assigned staging operators.
10. Save test output, migration revision, backup/restore result, health responses, CORS result, and any provider test evidence as the staging release record.

## Test evidence from this workspace

- Backend suite: 197 passed, 32 subtests passed.
- Frontend suite: 42 passed.
- Frontend production build: passed.
- Chromium: all 13 application routes passed at desktop and mobile viewports; no console errors, failed API requests, or horizontal overflow. The browser run used isolated JSON data and deliberately unconfigured provider adapters.
- `git diff --check`: passed.

These checks did not contact PostgreSQL, Render, Cloudflare, or external marketplace APIs. The actual staging connection, migration execution on PostgreSQL, TLS policy, provider backup configuration, restore drill, and platform alert delivery remain unverified.
