# AI-Driven Cloud-Based E-Commerce Personalisation and Marketing Automation System

A local STREETLANE AI application with public product discovery, separate customer accounts and recommendations, and an authenticated administrator workspace for products, customer records, campaigns, and integrations. Provider products and prices are shown only when returned by configured providers; sample catalogue data is labeled synthetic.

## Current step

Public pages are `/`, `/login`, and `/register`. Customer pages are `/user/dashboard`, `/user/profile`, `/user/recommendations`, `/user/wishlist`, `/user/activity`, and `/user/settings`. Admin sign-in is `/admin/login`; the authenticated workspace is under `/admin/`.

## Database and accounts

Local development still uses the existing JSON collections by default. The backend now includes SQLAlchemy models and an Alembic migration for users, products, orders/items, carts/items, wishlists, reviews, events, segments, recommendations, campaigns/logs, marketing consent, and payments. PostgreSQL is optional for local development. Before importing JSON, the migration script makes a timestamped copy under `backend/data/backups` and never removes or rewrites source JSON files.

Set `DATA_BACKEND=postgres`, `DATABASE_URL`, and `POSTGRES_PASSWORD` in the project-root `.env` to use the PostgreSQL Compose profile. `DATABASE_URL` should point at the `postgres` Compose service and use the same password as `POSTGRES_PASSWORD`. Keep both database and backend ports private; Compose does not publish the database port.

Business owners register a tenant workspace at `POST /api/tenants/register`, sign in at `POST /api/tenants/login`, and inspect the current account at `GET /api/auth/me`. Workspace APIs require a signed bearer token; tenant scope is established from the verified account. Production must use a random `JWT_SECRET_KEY` of at least 32 characters. Passwords are stored as Argon2 hashes. Access tokens stay in frontend memory and are not persisted in browser storage.

The local `start.bat` flow uses the configured administrator account and bearer-token authorization. It keeps `LOCAL_ADMIN_MODE=false`; admin APIs require an authenticated administrator token. The admin account bootstrap never replaces an existing account or password.

If `JWT_SECRET_KEY` is unset in development, the backend generates a random process-local signing secret so workspace registration works without printing or saving a key. Set a persistent secret in `.env` if you need tokens to remain valid across backend restarts. Production requires an explicitly configured secret.

To create or reset an admin in the currently configured JSON or PostgreSQL data store, run `python reset_admin.py` from the `backend` folder. The script displays the target database without showing credentials and prompts for the password without echoing it.

The existing app continues to use its JSON-compatible collection interface. PostgreSQL stores canonical compatibility records with explicit `tenant_id` and `shop_id` columns and scoped queries. Older normalized tables remain for migration compatibility while tenant-owned traffic uses the scoped records.

### PostgreSQL setup and safe JSON import

Configure `DATA_BACKEND=postgres`, `POSTGRES_PASSWORD`, and a `DATABASE_URL` for the Compose database in `.env`. Then run:

```powershell
docker compose --profile postgres up -d postgres
docker compose --profile postgres run --rm backend alembic upgrade head
docker compose --profile postgres run --rm backend python migrate_json_to_postgres.py
docker compose --profile postgres up --build -d
```

The migration command preserves an untouched JSON backup before import. Keep the JSON files as a rollback source. To continue the existing local JSON mode, leave `DATA_BACKEND=json` and use `start.bat`.

Generate a JWT signing secret locally in PowerShell with:

```powershell
[Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(48))
```

Paste the generated output into the local `JWT_SECRET_KEY` entry in `.env`; do not put it in source code or share it.

## Requirements

- Node.js 20 or newer and npm
- Python 3.11 or newer
- Optional: Docker Desktop for the container run

## Local setup

From this project folder, create a local environment file:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

To start the existing local JSON application, run this from the project root:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\start.bat
```

`start.bat` reuses or starts the API on `127.0.0.1:8001`, starts Vite on `127.0.0.1:5173`, and opens the browser. Existing backend JSON files are used; startup does not reset or seed them. The frontend proxies `/api/` to port 8001, so local account requests are same-origin in the browser.

Open <http://localhost:5173/>. The API health endpoint is <http://localhost:8001/api/health>, and API docs are <http://localhost:8001/docs>. Customer registration and login are at `/register` and `/login`; the admin uses `/admin/login`.

When starting Uvicorn manually for local development, explicitly enable the same local-only mode in that terminal:

```powershell
$env:APP_ENV = 'development'
$env:DATA_BACKEND = 'json'
$env:DEMO_MODE = 'true'
$env:SYNTHETIC_DEMO_DATA = 'true'
$env:LOCAL_ADMIN_MODE = 'true'
$env:CAMPAIGN_TEST_MODE = 'true'
$env:ALLOW_LIVE_CAMPAIGNS = 'false'
$env:AUTH_EMAIL_ENABLED = 'false'
$env:CORS_ORIGINS = 'http://localhost:5173,http://127.0.0.1:5173'
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
```

For production, leave `LOCAL_ADMIN_MODE=false`, configure the JWT secret and PostgreSQL connection, set production demo flags to false, and serve the app over HTTPS. Business owners sign in with their tenant account; shop API keys are created and rotated in **Connected Shops**.

## Step 6: automated email campaigns

Email campaign settings are read from the project root `.env` file. Create and edit it locally:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

Use these settings for preview-only testing (the default):

```dotenv
CAMPAIGN_TEST_MODE=true
CAMPAIGN_SCHEDULE_HOURS=24
CAMPAIGN_ABANDONED_HOURS=24
CAMPAIGN_INACTIVE_DAYS=30
```

Campaign drafts, audience previews, and simulations are managed from **Campaign Management**. Simulation is the default. Admins can test secure SMTP connectivity without sending a message, and can separately request one explicitly confirmed test email to `TEST_EMAIL`. Live campaign delivery is available only after configuring SMTP and setting `CAMPAIGN_TEST_MODE=false` and `ALLOW_LIVE_CAMPAIGNS=true`; the UI then requires typing `SEND`, only permits registered STREETLANE workspace audiences with recorded email consent, and blocks synthetic audiences. Scheduled jobs remain simulations. Delivery logs distinguish accepted, failed, and unknown SMTP outcomes; unknown outcomes require provider-log review before any retry.

Restart the backend after changing `.env` (close and reopen `start.bat`, or restart `uvicorn`). The scheduled campaigns and both **Run now** buttons use the same Gmail settings.

With the JSON development store, the backend schedules simulation jobs in one local process. With PostgreSQL, shared workers claim due jobs through durable leases and honor per-tenant pause controls. Abandoned-cart events use `CAMPAIGN_ABANDONED_HOURS`; inactive customers use `CAMPAIGN_INACTIVE_DAYS`. Any tracking routes are exercised in tests only; without delivery, campaign metrics are not evidence of sent mail. Workspace owners can preview and inspect campaign state from **Campaign Management**.

Email-based account recovery and email verification are disabled because no outbound messages may be sent. Owners must contact an authorized administrator for account recovery. Customer consent can be updated through the shop API; signed unsubscribe links turn it off. Workspace owners can export or erase scoped customer records from **Customers**.

Run backend checks with:

```powershell
cd backend
python -m unittest discover -s tests -v
```

## Shop integration API

Business owners can register a workspace, connect shops, and issue per-shop API keys from the API. Keys are returned once and only their SHA-256 digests are stored. Connected shops can sync products and customers, send idempotent behavior and purchase events, and request personalized recommendations. See [SHOP_INTEGRATION.md](SHOP_INTEGRATION.md) for authentication, endpoint formats, and the demo script. The old `SHOP_API_KEY` setting is supported only as local-development compatibility; production uses per-shop keys.

## Data storage

The backend selects its provider through `DATA_BACKEND`. The local default is `json`; tenant, shop, customer, product, event, campaign, and recommendation data are stored under `backend/data` (ignored by Git). The `DataStore` protocol in `backend/app/data_store.py` supports the JSON and PostgreSQL stores. The browser never connects directly to a database.

## Recommendations

The recommender combines product text similarity and customer interaction history. Product views, clicks, cart additions, and purchases inform personalized results. Connected shops request recommendations with their API key; workspace owners can preview a customer's results in **AI Recommendations**.

## RFM and customer segments

RFM means **Recency**, **Frequency**, and **Monetary value**. Recency is days since the last purchase, frequency is the number of orders, and monetary value is total spend. Customers with no purchase show `No purchase`; 365 days is used for their recency value while clustering.

The dashboard reports RFM clusters and lifecycle cohorts including new, returning, loyal, VIP, at-risk, and inactive customers. A 12-month spend estimate appears only when enough purchase history exists; it is an annualized heuristic, not observed lifetime value.

## Docker

With Docker Desktop running, from the project folder:

```powershell
docker compose up --build
```

Open <http://localhost:5173>. Stop with `Ctrl+C`, then run `docker compose down`.

## Production deployment preparation

AWS deployment is being prepared in phases. See [DEPLOYMENT.md](DEPLOYMENT.md) for production Compose, Nginx, PostgreSQL migration, backup, restore, TLS, update, and rollback procedures. See [AWS_DEPLOYMENT_CHECKLIST.md](AWS_DEPLOYMENT_CHECKLIST.md) for launch gates. This repository does not create AWS resources. Never put credentials in source control. `.env`, `.env.production`, service account key files, local JSON data, generated certificates, database backups, and build output are ignored by Git.

For the Docker-free Render + Cloudflare Pages deployment preparation, see [RENDER_DEPLOYMENT.md](RENDER_DEPLOYMENT.md) and [CLOUDFLARE_PAGES_RENDER_DEPLOYMENT.md](CLOUDFLARE_PAGES_RENDER_DEPLOYMENT.md). `render.yaml` defines the Render FastAPI web service only; connect an already provisioned PostgreSQL service through `DATABASE_URL`. Cloudflare Pages builds the Vite frontend from `frontend` into `dist`. These files do not create resources or deploy services. Keep provider credentials in provider-managed secret storage.

See [DEPLOYMENT_CHECKLIST.md](DEPLOYMENT_CHECKLIST.md) for pre-deploy, deploy, post-deploy, rollback, and security gates. See [BACKUP_RESTORE.md](BACKUP_RESTORE.md) for database backup and restore procedures.

Cloudflare Pages is the documented static frontend target. Cloudflare Workers are not the application runtime; the Python backend and its pandas/scikit-learn/SQLAlchemy stack run on the FastAPI service.

### Synthetic demo customer workspace

Open **Customers**, choose **Synthetic demo**, and click **Load demo data** to create 120 fictional `example.com` profiles with separate orders and behavior history. Search by email and select a profile to see its individually generated recommendations, previous purchases, and demo offer. The **Reset demo data** button clears only the `demo_*` local JSON collections. The Overview page shows synthetic demo metrics and customer/order trends in a labeled sandbox panel, separate from workspace metrics.


### Public product discovery and delivery-disabled campaign simulation

The public visitor entry point is `/` and opens Product Discovery without signing in. Search, category/brand/price/rating/marketplace filters, sorting, comparison, product ranking strips, and demo-persona recommendations are available. Configured authorized provider listings are labeled and linked separately; the synthetic catalogue remains clearly labeled. Private business pages remain under `/overview`, `/customers`, `/segments`, `/campaigns`, and the other workspace routes with their existing owner/admin protections.

All campaign, scheduled-run, retry, test-email, and manual-email delivery paths are held or rejected. Campaign Management can preview audiences/content and record simulations; simulated sends are zero and open/click metrics stay unavailable. Email and SMS are not delivered.

Public Product Discovery at `/` needs no account. The local app currently has no provider credentials configured, so its live results are the synthetic catalogue. Once an approved backend provider is configured, explicit search queries can return its real listing data. Demo rankings remain synthetic and the app does not scrape or invent listings.

Authorized marketplace discovery is now available through server-side adapters for Amazon Creators API, Flipkart Affiliate API, eBay Browse API, and an explicitly configured Shopify Storefront API shop. Provider credentials remain backend-only. See [MARKETPLACE_INTEGRATION.md](MARKETPLACE_INTEGRATION.md) for setup, provider status semantics, API response fields, and mocked verification. Providers with blank credentials remain unavailable, and no successful live provider connection is claimed until an authorized search returns results.

Campaign Management supports owner-only draft creation, audience selection, optional simulation scheduling metadata, content preview, and audience simulation. Email and SMS delivery, scheduled sends, test sends, and retries are disabled. Campaign simulations show zero sends and leave engagement metrics unavailable.
# E-COM
# e-com-pers
# Local STREETLANE setup

Copy the example variables into the project root `.env` only after checking
the values already in your local file. Keep `.env` private.

- **Flipkart Affiliate:** Set `FLIPKART_AFFILIATE_ID` and
  `FLIPKART_AFFILIATE_TOKEN` from your approved Affiliate account. The app uses
  the documented Affiliate API search endpoint and headers; empty credentials
  report `credentials_missing` and do not block browsing.
- **Local AI:** Install and start Ollama, pull a model you have room to run,
  then set `OLLAMA_BASE_URL=http://localhost:11434` and `OLLAMA_MODEL` to that
  model's exact local tag. The public status endpoint reports unavailable until
  both the service and model are present. Admin drafting is available at the
  protected `/api/admin/ai/generate` endpoint.
- **Customer accounts:** Use `/register` and `/login`. Passwords require at
  least 12 characters. Existing admin credentials remain in the private root
  `.env`; use the Admin link from product discovery to open the existing
  administrator sign-in.
- **Email:** Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM_EMAIL` and TLS mode in
  `.env`; add username/password when the server requires authentication and
  set `TEST_EMAIL`. Admin **Settings** shows non-secret status, tests the secure
  connection without sending, and requires typing `SEND TEST` before a single
  diagnostic email can be sent to the configured test address. SMTP acceptance
  is not delivery confirmation. Live campaigns stay disabled by default through
  `CAMPAIGN_TEST_MODE=true` and `ALLOW_LIVE_CAMPAIGNS=false`.

Start locally with `start.bat`. Open `http://localhost:5173/`; API docs are at
`http://localhost:8001/docs`.
