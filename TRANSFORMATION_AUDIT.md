# STREETLANE AI transformation audit

## Phase 1 record

- Backup completed before application changes: `%TEMP%\streetlane-ai-pretransformation-20261229\ai-ecommerce-personalisation`.
- The copy includes `.git`, ignored and untracked files, local environments, and the current working tree. Existing Git history is preserved.
- Audit scope: repository files returned by `rg --files`, excluding installed dependency trees, build output, bytecode, and test caches. The file-by-file table records the pre-change inventory and the disposition chosen after usage/dependency review.
- The working tree already contained modified and untracked files before this transformation request. They are included in the backup and must be preserved.

## Existing working modules

- FastAPI backend with JSON/PostgreSQL data-store adapters, SQLAlchemy models, Alembic migration, authentication, health/readiness, recommendation logic, RFM/overview/segment analytics, campaign scheduling and test-mode email, CSV import, and a shop API-key integration.
- React/Vite admin modules for overview, customers/profiles, segments, campaign management, send logs, and CSV import. The mounted root is `frontend/src/main.jsx` → `App.jsx`; the current navigation is path-based.
- Automated backend and frontend tests, Docker/Compose, Render/Netlify preparation, and operational backup/deployment documentation.

## Material findings and dependency checks

- `frontend/src/StreetlaneStore.jsx` is not imported by the mounted `main.jsx`/`App.jsx` route tree. The `frontend/public/images/categories/` files are referenced by that storefront component, so they form one removable storefront-only group after that component is removed.
- `frontend/src/AdminDashboard.jsx` is also not imported by the mounted tree. It contains older admin functionality; reconcile its still-relevant campaign/order/product operations before removing or replacing it.
- The current `App.jsx` defaults to CSV import and has routes for overview, customers, segments, campaigns, and send log. It does not yet provide the requested complete SaaS navigation.
- `backend/app/main.py` still contains storefront endpoints for public product/review browsing, customer-facing registration, cart, checkout, customer orders, and wishlist. Product/catalogue, event, purchase, recommendation, profile/analytics, campaign, and import functionality has SaaS value and should be retained in tenant-scoped form.
- PostgreSQL models currently have no tenant/shop ownership key. `User` combines account/customer roles; order, event, product, recommendation, segment, campaign, and campaign-log rows are not tenant-isolated. The current shop API key is a single configured plaintext value, not a per-shop hashed/rotatable credential. This is a foundational schema/API change, not just a frontend change.
- Existing JSON collection storage and existing one-time migration must be treated as compatibility/dev tooling; production isolation must be enforced in database queries and API authorization.
- Campaign logs currently do not establish reliable campaign-to-purchase attribution. Revenue attributed to campaigns must stay unavailable/unknown until an explicit attribution model and event linkage are implemented.

## Route disposition

| Route area | Disposition | Reason |
| --- | --- | --- |
| Health/runtime | KEEP | Operational readiness and non-secret runtime status remain useful. |
| Auth/admin auth | MODIFY | Replace global admin/customer assumptions with tenant business-owner accounts and scoped authorization. |
| Shop integration customers/events/recommendations | MODIFY | Preserve endpoints where feasible; require per-shop hashed/revocable API keys and tenant scope; add requested event kinds. |
| Products/catalogue | MODIFY | Retain shop-owned catalogue APIs for recommendations and integrations; remove public storefront browsing behavior. |
| Customer profiles, overview, segments, recommendation evaluation | MODIFY | Retain as tenant-scoped SaaS analytics. |
| Campaigns, logs, preview/run, test email | MODIFY | Retain with tenant-scoped data, consent/safety checks, and measured metrics. |
| CSV shop data imports | MODIFY | Retain only as an authorized tenant onboarding/import workflow. |
| Cart, checkout, customer orders UI/API, wishlist, storefront reviews | REMOVE | Shopping-site functionality is out of scope; purchase/order events remain for analytics. |

## File-by-file disposition

| File | Decision | Audit note |
| --- | --- | --- |
| `.env.example` | MODIFY | Update SaaS deployment variables and startup/build configuration; preserve secret values outside version control. |
| `AWS_DEPLOYMENT_CHECKLIST.md` | MODIFY | Update product description, tenant/API onboarding, architecture and deployment gates. |
| `backend\alembic.ini` | MODIFY | Preserve history and add forward-only tenant schema migration; do not rewrite existing migration. |
| `backend\alembic\env.py` | MODIFY | Preserve history and add forward-only tenant schema migration; do not rewrite existing migration. |
| `backend\alembic\script.py.mako` | MODIFY | Preserve history and add forward-only tenant schema migration; do not rewrite existing migration. |
| `backend\alembic\versions\20261228_0001_relational_foundation.py` | MODIFY | Preserve history and add forward-only tenant schema migration; do not rewrite existing migration. |
| `backend\app\__init__.py` | KEEP | Shared backend support module; confirm runtime references after route migration. |
| `backend\app\analytics.py` | MODIFY | Core domain/API module; add tenant ownership and scoped queries or preserve as shared analytics/campaign logic. |
| `backend\app\auth.py` | MODIFY | Core domain/API module; add tenant ownership and scoped queries or preserve as shared analytics/campaign logic. |
| `backend\app\campaigns.py` | MODIFY | Core domain/API module; add tenant ownership and scoped queries or preserve as shared analytics/campaign logic. |
| `backend\app\config.py` | MODIFY | Core domain/API module; add tenant ownership and scoped queries or preserve as shared analytics/campaign logic. |
| `backend\app\csv_imports.py` | MODIFY | Core domain/API module; add tenant ownership and scoped queries or preserve as shared analytics/campaign logic. |
| `backend\app\data_store.py` | MODIFY | Core domain/API module; add tenant ownership and scoped queries or preserve as shared analytics/campaign logic. |
| `backend\app\database.py` | MODIFY | Core domain/API module; add tenant ownership and scoped queries or preserve as shared analytics/campaign logic. |
| `backend\app\main.py` | MODIFY | Core domain/API module; add tenant ownership and scoped queries or preserve as shared analytics/campaign logic. |
| `backend\app\models.py` | MODIFY | Core domain/API module; add tenant ownership and scoped queries or preserve as shared analytics/campaign logic. |
| `backend\app\postgres_store.py` | MODIFY | Core domain/API module; add tenant ownership and scoped queries or preserve as shared analytics/campaign logic. |
| `backend\app\recommendations.py` | MODIFY | Core domain/API module; add tenant ownership and scoped queries or preserve as shared analytics/campaign logic. |
| `backend\app\security.py` | MODIFY | Core domain/API module; add tenant ownership and scoped queries or preserve as shared analytics/campaign logic. |
| `backend\app\smtp_diagnostics.py` | KEEP | Shared backend support module; confirm runtime references after route migration. |
| `backend\data\.gitkeep` | KEEP | Retain supporting scripts/data/config unless direct dependency review identifies storefront-only code. |
| `backend\Dockerfile` | KEEP | Retain supporting scripts/data/config unless direct dependency review identifies storefront-only code. |
| `backend\examples\shop_integration_demo.py` | MODIFY | Keep development fixtures/demo if useful; ensure no seeded fake metrics or cross-tenant production data. |
| `backend\migrate_json_to_postgres.py` | KEEP | Retain supporting scripts/data/config unless direct dependency review identifies storefront-only code. |
| `backend\package-lock.json` | MODIFY | Audit runtime/test dependencies; remove unused backend package lock if confirmed unrelated. |
| `backend\requirements.txt` | MODIFY | Audit runtime/test dependencies; remove unused backend package lock if confirmed unrelated. |
| `backend\requirements-dev.txt` | MODIFY | Audit runtime/test dependencies; remove unused backend package lock if confirmed unrelated. |
| `backend\reset_admin.py` | KEEP | Retain supporting scripts/data/config unless direct dependency review identifies storefront-only code. |
| `backend\sample_data\customers.json` | MODIFY | Keep development fixtures/demo if useful; ensure no seeded fake metrics or cross-tenant production data. |
| `backend\sample_data\products.json` | MODIFY | Keep development fixtures/demo if useful; ensure no seeded fake metrics or cross-tenant production data. |
| `backend\seed_data.py` | MODIFY | Keep development fixtures/demo if useful; ensure no seeded fake metrics or cross-tenant production data. |
| `backend\start.sh` | KEEP | Retain supporting scripts/data/config unless direct dependency review identifies storefront-only code. |
| `backend\tests\test_analytics.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_auth.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_campaign_targeting.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_campaigns.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_config.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_csv_imports.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_customer_profiles.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_database_migrations.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_json_import.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_overview.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_postgres_store.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_recommendations.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_reset_admin.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_security.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_segments.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_shop_integration.py` | MODIFY | Retain and update suite for tenant-scoped behavior and new supported event types. |
| `backend\tests\test_store_features.py` | MODIFY | Tests target shopping-only cart/wishlist routes; replace with SaaS tenant isolation and event coverage after route dependency review. |
| `backend\tests\test_wishlist.py` | REMOVE | Tests exercised deleted customer-facing wishlist endpoints; tenant/key isolation tests replace relevant security coverage. |
| `BACKUP_RESTORE.md` | MODIFY | Update product description, tenant/API onboarding, architecture and deployment gates. |
| `CLOUDFLARE_PAGES_RENDER_DEPLOYMENT.md` | MODIFY | Update product description, tenant/API onboarding, architecture and deployment gates. |
| `deploy\nginx\bootstrap-http.conf` | KEEP | Operations scripts remain relevant; update only if environment or deployment architecture changes. |
| `deploy\nginx\production-https.conf` | KEEP | Operations scripts remain relevant; update only if environment or deployment architecture changes. |
| `deploy\scripts\backup-postgres.sh` | KEEP | Operations scripts remain relevant; update only if environment or deployment architecture changes. |
| `deploy\scripts\deploy.sh` | KEEP | Operations scripts remain relevant; update only if environment or deployment architecture changes. |
| `deploy\scripts\renew-certificate.sh` | KEEP | Operations scripts remain relevant; update only if environment or deployment architecture changes. |
| `deploy\scripts\restore-postgres.sh` | KEEP | Operations scripts remain relevant; update only if environment or deployment architecture changes. |
| `deploy\scripts\rollback.sh` | KEEP | Operations scripts remain relevant; update only if environment or deployment architecture changes. |
| `deploy\systemd\streetlane-backup.service` | KEEP | Operations scripts remain relevant; update only if environment or deployment architecture changes. |
| `deploy\systemd\streetlane-backup.timer` | KEEP | Operations scripts remain relevant; update only if environment or deployment architecture changes. |
| `deploy\systemd\streetlane-certificate-renewal.service` | KEEP | Operations scripts remain relevant; update only if environment or deployment architecture changes. |
| `deploy\systemd\streetlane-certificate-renewal.timer` | KEEP | Operations scripts remain relevant; update only if environment or deployment architecture changes. |
| `DEPLOYMENT.md` | MODIFY | Update product description, tenant/API onboarding, architecture and deployment gates. |
| `DEPLOYMENT_CHECKLIST.md` | MODIFY | Update product description, tenant/API onboarding, architecture and deployment gates. |
| `docker-compose.production.yml` | MODIFY | Update SaaS deployment variables and startup/build configuration; preserve secret values outside version control. |
| `docker-compose.yml` | MODIFY | Update SaaS deployment variables and startup/build configuration; preserve secret values outside version control. |
| `frontend\Dockerfile` | KEEP | Retain as shared application, test, deployment, or project support material; review references during migration. |
| `frontend\index.html` | KEEP | Retain as shared application, test, deployment, or project support material; review references during migration. |
| `frontend\package.json` | KEEP | Retain as shared application, test, deployment, or project support material; review references during migration. |
| `frontend\package-lock.json` | KEEP | Retain as shared application, test, deployment, or project support material; review references during migration. |
| `frontend\public\_headers` | KEEP | Retain as shared application, test, deployment, or project support material; review references during migration. |
| `frontend\public\_redirects` | KEEP | Retain as shared application, test, deployment, or project support material; review references during migration. |
| `frontend\public\csv\customers-template.csv` | MODIFY | Review as shop-import/API onboarding templates; remove sample customer/storefront data where unnecessary. |
| `frontend\public\csv\orders-template.csv` | MODIFY | Review as shop-import/API onboarding templates; remove sample customer/storefront data where unnecessary. |
| `frontend\public\csv\products-template.csv` | MODIFY | Review as shop-import/API onboarding templates; remove sample customer/storefront data where unnecessary. |
| `frontend\public\csv\sample-customers.csv` | MODIFY | Review as shop-import/API onboarding templates; remove sample customer/storefront data where unnecessary. |
| `frontend\public\csv\sample-orders.csv` | MODIFY | Review as shop-import/API onboarding templates; remove sample customer/storefront data where unnecessary. |
| `frontend\public\csv\sample-products.csv` | MODIFY | Review as shop-import/API onboarding templates; remove sample customer/storefront data where unnecessary. |
| `frontend\public\images\categories\bags-1.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\bags-2.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\bags-3.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\bags-4.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\caps-1.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\caps-2.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\caps-3.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\caps-4.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\hoodies-1.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\hoodies-2.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\hoodies-3.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\hoodies-4.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\sneakers-1.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\sneakers-2.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\sneakers-3.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\sneakers-4.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\tshirts-1.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\tshirts-2.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\tshirts-3.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\public\images\categories\tshirts-4.jpg` | REMOVE | Storefront-only category imagery; referenced only by the unmounted StreetlaneStore component. |
| `frontend\src\adminApi.js` | MODIFY | Review API client and shared UI use for tenant-scoped authentication and SaaS navigation. |
| `frontend\src\adminApi.test.js` | MODIFY | Retain relevant coverage; update removed storefront/admin assumptions and add tenant/API-key scenarios. |
| `frontend\src\adminAuth.js` | MODIFY | Review API client and shared UI use for tenant-scoped authentication and SaaS navigation. |
| `frontend\src\adminAuth.test.js` | MODIFY | Retain relevant coverage; update removed storefront/admin assumptions and add tenant/API-key scenarios. |
| `frontend\src\AdminDashboard.jsx` | REMOVE | Verified unmounted and not imported by tests or runtime; replaced by route-based SaaS dashboard screens. |
| `frontend\src\App.jsx` | MODIFY | Replace or adapt navigation/dashboard shell; AdminDashboard.jsx is currently unmounted and must be reconciled with the new shell. |
| `frontend\src\campaignApi.js` | MODIFY | Review API client and shared UI use for tenant-scoped authentication and SaaS navigation. |
| `frontend\src\campaignApi.test.js` | MODIFY | Retain relevant coverage; update removed storefront/admin assumptions and add tenant/API-key scenarios. |
| `frontend\src\CampaignsScreen.jsx` | MODIFY | Reuse existing SaaS dashboard modules and add tenant-aware loading, navigation, filters, and states. |
| `frontend\src\csvUpload.js` | MODIFY | Review API client and shared UI use for tenant-scoped authentication and SaaS navigation. |
| `frontend\src\csvUpload.test.js` | MODIFY | Retain relevant coverage; update removed storefront/admin assumptions and add tenant/API-key scenarios. |
| `frontend\src\CsvUploadScreen.jsx` | MODIFY | Reuse existing SaaS dashboard modules and add tenant-aware loading, navigation, filters, and states. |
| `frontend\src\customerApi.js` | MODIFY | Review API client and shared UI use for tenant-scoped authentication and SaaS navigation. |
| `frontend\src\customerApi.test.js` | MODIFY | Retain relevant coverage; update removed storefront/admin assumptions and add tenant/API-key scenarios. |
| `frontend\src\CustomerProfileScreen.jsx` | MODIFY | Reuse existing SaaS dashboard modules and add tenant-aware loading, navigation, filters, and states. |
| `frontend\src\index.css` | KEEP | Retain as shared application, test, deployment, or project support material; review references during migration. |
| `frontend\src\main.jsx` | MODIFY | Review API client and shared UI use for tenant-scoped authentication and SaaS navigation. |
| `frontend\src\manualTestEmail.js` | MODIFY | Review API client and shared UI use for tenant-scoped authentication and SaaS navigation. |
| `frontend\src\manualTestEmail.test.js` | MODIFY | Retain relevant coverage; update removed storefront/admin assumptions and add tenant/API-key scenarios. |
| `frontend\src\overviewApi.js` | MODIFY | Review API client and shared UI use for tenant-scoped authentication and SaaS navigation. |
| `frontend\src\overviewApi.test.js` | MODIFY | Retain relevant coverage; update removed storefront/admin assumptions and add tenant/API-key scenarios. |
| `frontend\src\OverviewScreen.jsx` | MODIFY | Reuse existing SaaS dashboard modules and add tenant-aware loading, navigation, filters, and states. |
| `frontend\src\segmentsApi.js` | MODIFY | Review API client and shared UI use for tenant-scoped authentication and SaaS navigation. |
| `frontend\src\segmentsApi.test.js` | MODIFY | Retain relevant coverage; update removed storefront/admin assumptions and add tenant/API-key scenarios. |
| `frontend\src\SegmentsScreen.jsx` | MODIFY | Reuse existing SaaS dashboard modules and add tenant-aware loading, navigation, filters, and states. |
| `frontend\src\sendLogApi.js` | MODIFY | Review API client and shared UI use for tenant-scoped authentication and SaaS navigation. |
| `frontend\src\sendLogApi.test.js` | MODIFY | Retain relevant coverage; update removed storefront/admin assumptions and add tenant/API-key scenarios. |
| `frontend\src\SendLogScreen.jsx` | MODIFY | Reuse existing SaaS dashboard modules and add tenant-aware loading, navigation, filters, and states. |
| `frontend\src\StreetlaneStore.jsx` | REMOVE | Verified unmounted; storefront-only component removed with its exclusively referenced category image assets. |
| `frontend\vite.config.js` | KEEP | Retain as shared application, test, deployment, or project support material; review references during migration. |
| `netlify.toml` | MODIFY | Update SaaS deployment variables and startup/build configuration; preserve secret values outside version control. |
| `NETLIFY_DEPLOYMENT.md` | MODIFY | Update product description, tenant/API onboarding, architecture and deployment gates. |
| `PRODUCTION_ENV.example` | MODIFY | Update SaaS deployment variables and startup/build configuration; preserve secret values outside version control. |
| `README.md` | MODIFY | Update product description, tenant/API onboarding, architecture and deployment gates. |
| `render.yaml` | MODIFY | Update SaaS deployment variables and startup/build configuration; preserve secret values outside version control. |
| `RENDER_DEPLOYMENT.md` | MODIFY | Update product description, tenant/API onboarding, architecture and deployment gates. |
| `SHOP_INTEGRATION.md` | MODIFY | Update product description, tenant/API onboarding, architecture and deployment gates. |
| `start.bat` | MODIFY | Update SaaS deployment variables and startup/build configuration; preserve secret values outside version control. |
## Implemented transformation work

- Removed the unmounted storefront component and its category-only images, plus the unused older monolithic AdminDashboard component. Removed public product browsing/review, public customer-picker/recommendation, cart, checkout, customer order, wishlist, and customer self-registration routes. Kept shop product/customer/event/purchase integration, owner-scoped product/order operations, campaign and analytics paths, and internal cart data used for abandonment logic.
- Added tenant/shop request scope to JSON and PostgreSQL collection storage. PostgreSQL has tenant/shop columns and a composite scope uniqueness constraint; owner account rows carry `tenant_id`. Added forward-only Alembic revisions without rewriting the original migration.
- Added tenant owner registration, shop create/list/update/pause/reconnect, per-shop API key create/list/revoke, hashed high-entropy API credentials, per-shop rate limiting, and audit records. Shop API requests resolve their tenant/shop scope before integration routes run.
- Expanded shop integration with product upserts, click/cart-abandonment/price-change/restock events, multi-line purchase order accumulation, campaign open/click tracking, and owner recommendation previews.
- Added overview counts from stored records, signed campaign tracking, campaign rates based on non-test SMTP-accepted sends, and campaign revenue only for explicitly linked purchase events. Tracking open counts are pixel requests and may be inflated by mail privacy proxies.
- Added lifecycle cohorts and a clearly labeled annualized 12-month value estimate only after at least three orders over a 90-day observation span. This is a spend forecast heuristic, not an observed or guaranteed lifetime value.
- Replaced the main app shell with the ten requested SaaS navigation destinations and connected shop, API integration, recommendation, automation, and settings screens. The existing customer, segmentation, campaign, and overview screens remain in use. Campaign management exposes tenant-level enable/pause controls.
- Added pinned `httpx` and `pytest` development dependencies. Initial backend suite: 119 passed, 34 subtests passed. Frontend suite: 27 passed. Frontend production build passed. No cloud resources were created.

## Added files after the initial inventory

| File | Decision | Audit note |
| --- | --- | --- |
| `backend\app\tenancy.py` | MODIFY | Request-local tenant/shop scope shared by data-store implementations. |
| `backend\alembic\versions\20261229_0002_tenant_scopes.py` | MODIFY | Forward-only tenant/shop ownership migration. |
| `backend\alembic\versions\20261229_0003_user_tenant.py` | MODIFY | Adds owner account tenant association. |
| `backend\tests\test_tenant_isolation.py` | KEEP | Covers two-tenant/shop isolation, hashed key storage, pause/revoke, and JSON merging. |
| `frontend\src\ShopConnectionsScreen.jsx` | MODIFY | Workspace registration, shop lifecycle, and one-time API key management UI. |
| `frontend\src\RecommendationsScreen.jsx` | MODIFY | Recommendation quality and customer preview UI. |
| `frontend\src\ApiIntegrationScreen.jsx` | MODIFY | Integration request formats and endpoint onboarding. |
| `frontend\src\AutomationScreen.jsx` | MODIFY | Data-backed automation settings and production scheduling status. |
| `frontend\src\SettingsScreen.jsx` | MODIFY | Authenticated workspace identity and key settings links. |
| `frontend\src\CampaignsScreen.jsx` | MODIFY | Adds tenant-level scheduled campaign enable/pause controls. |
| `TRANSFORMATION_AUDIT.md` | KEEP | Phase 1 file-by-file report and transformation record. |

## Removal gate

Before deleting any additional file, check imports, tests, documentation, build, and deployment references. The removed route definitions were confirmed storefront-only; product catalogue, purchase/order, behavioral event, campaign, and customer analytics data paths remain available in scoped form.

## Scope limitation

The supplied transformation brief ends mid-sentence in Phase 5 after “Avoid producing”. This audit reflects the complete text received so far; later requirements may change dispositions.

## Remaining before cloud deployment

## Production-readiness follow-up

Backup completed before migration edits: `%TEMP%\streetlane-production-readiness-20261229\ai-ecommerce-personalisation` (42,651 files, including the Git directory and local dependency/build state).

### Gate status

1. **Shared rate limiting — implemented.** PostgreSQL uses atomic fixed-window upserts with SHA-256 key identifiers, tenant/shop separation, and stale-counter cleanup. JSON development retains its local limiter. Tests cover concurrent instances sharing a counter and tenant/shop isolation.
2. **Shared campaign scheduling — implemented with an SMTP limitation.** PostgreSQL schedule rows use `FOR UPDATE SKIP LOCKED`, compare-and-set claims, leases, stable execution IDs, bounded retries, manual retry, and enable/pause state. Tests cover concurrent claims, retry recovery, and paused jobs. Known failed sends can retry; after a worker dies during SMTP, `delivery_unknown` is an at-most-once barrier and is not retried automatically because Gmail SMTP cannot tell us whether it accepted the prior message.
3. **Database tenant integrity — partially implemented; staging gate remains.** New Tenant/Shop parents backfill existing identifiers, `users.tenant_id` has a tenant FK, and tenant-owned compatibility records have tenant and composite tenant/shop FKs. The active tenant data plane still stores records in `collection_documents`; older normalized Product/Order/Event/etc. tables remain a legacy mirror and do not yet have complete tenant/shop columns and composite relationships. RLS was evaluated and not enabled: current system bootstrap/analytics use unscoped reads, and the runtime/migration roles are not separated, so a GUC policy now would be bypassable and misleading. PostgreSQL migration behavior still needs a staging instance.
4. **Account and privacy workflows — implemented.** Password reset and optional owner email verification use hashed, expiring, one-use tokens; resets increment a token version to revoke existing sessions. Consent changes are append-only and live marketing sends require current consent. Signed unsubscribe links turn email consent off. Owners can export or erase scoped customer records; sensitive actions are audited. Production validation requires explicit account email delivery configuration.
5. **Campaign tracking verification — implemented, with measurement limits.** Signed open/click/unsubscribe links validate purpose/expiry, embed the redirect destination, and deduplicate by signed identifier. Metrics accept only signed open/click requests. Open requests are not proof of a human read; SMTP acceptance is not inbox delivery; provider delivery webhooks are not integrated. Revenue is available only for explicit campaign-linked purchase events.

### Verified in this workspace

- Complete backend suite: 131 tests passed with `python -m unittest discover -s tests -v` after the final scheduler recovery changes. All backend test files were discovered and run.
- Focused shared rate limit and scheduler suite: 6 tests passed, covering shared-counter concurrency, tenant/shop isolation, one-claim concurrency, successful retry, bounded retry exhaustion, and tenant pause.
- Focused tenant isolation suite: 2 tests passed.
- Focused account/privacy/tracking suite: 5 tests passed, covering reset and session revocation, email verification, export/deletion audit, signed tracking/unsubscribe, and interrupted-send `delivery_unknown` recovery.
- Migration suite: 3 tests passed, including upgrade from revision `20261229_0003`, preservation of both existing documents' ownership fields, identities, positions, and payloads, foreign-key enforcement, and destructive downgrade refusal.
- The project venv is missing `pytest` and `httpx`. Python 3.11 has `httpx==0.28.1` but no pytest. No pytest wheel was found in the local pip cache. Installing `requirements-dev.txt` was attempted and blocked by the network sandbox (`WinError 10013`). To run the full unittest suite without changing project dependencies, cached `httpx`, `httpcore`, `certifi`, and `sniffio` packages were copied to a temporary directory and exposed only through `PYTHONPATH`; no packages were installed into the project venv. Therefore, the test suite is verified through unittest discovery, while the pytest runner itself remains unavailable locally.
- Starlette emitted a deprecation warning that its TestClient will prefer `httpx2`; the current dev requirements pin `httpx==0.28.1`. Tests passed with that cached package, but changing or pinning an `httpx2` version is unverified and was not attempted without the package index.
- PostgreSQL-specific migration and multi-process behavior are not verified here; the migration and coordination tests use temporary SQLite databases.
- Campaign test mode remains enabled. Account email sending is mocked in tests; no real email was sent. The pre-existing backup was not modified.
- Account email delivery is disabled in this local environment.
- No cloud resources were created. No deployment or GitHub push was performed.

### Remaining before cloud deployment

- Rehearse Alembic `20261229_0004` against production-like PostgreSQL, including an upgrade from the prior schema, restore rehearsal, and two real backend processes sharing rate limits and schedule claims. Current tests use SQLite because no staging PostgreSQL was provisioned.
- Complete tenant/shop columns and composite constraints for normalized domain tables before those tables become active tenant data paths; split migration and runtime database roles, then reconsider RLS with explicit session context.
- Decide how operators inspect and resolve `delivery_unknown` SMTP attempts. Gmail SMTP has no idempotency key or delivery webhook in this implementation.
- Add an owner-facing, audited resolution workflow for `delivery_unknown`. Until available, operators must not retry uncertain recipients. Preserve the schedule/run ID and logs, pause the affected campaign if necessary, and reconcile only from authoritative provider acceptance evidence; do not manually edit production rows. If acceptance cannot be established, keep the barrier and use provider support/process rather than resend.
- A global live per-customer frequency cap is not implemented. Test mode limits a run to three test messages and campaign/customer idempotency suppresses repeats, but concurrent live campaigns have no shared rolling-window cap. Keep live delivery disabled until a database-atomic cap is designed, tested across instances, and reviewed.
- Configure real HTTPS `PUBLIC_API_URL` and `FRONTEND_SITE_URL`, account SMTP secrets, CORS, TLS, backup/PITR, monitoring, alerts, and provider sizing in a staging environment. No credentials were generated here.
- Verify real shop-provider sync and real inbox delivery separately in staging while campaign test mode remains on. The recommender remains an in-process content/interaction model without external AI-provider integration.

### Staging PostgreSQL migration and multi-process procedure (not run)

The staging rehearsal has **not** run. A local PostgreSQL 16 Windows service exists, but no staging `DATABASE_URL` is configured, the running service/database has no verified staging identity, and the Compose database is named `streetlane`, not staging. No PostgreSQL connection was attempted. Do not repurpose that local service unless its owner confirms it is disposable staging and gives it the marker below.

Static PostgreSQL review: revision `20261229_0004` uses PostgreSQL-supported `CREATE TABLE`, `UPDATE`, `ALTER COLUMN DROP NOT NULL`, and named foreign-key DDL. Tenant and shop parents are populated before constraints are added. The composite shop FK targets the `(tenant_id, id)` primary key. `CampaignSchedule` claims use PostgreSQL `FOR UPDATE SKIP LOCKED` plus a compare-and-set update; rate counters use PostgreSQL `INSERT .. ON CONFLICT .. DO UPDATE .. RETURNING`. Existing payload data is not rewritten apart from converting the legacy empty shop ID to `NULL`. The downgrade intentionally raises instead of deleting state. These were source-reviewed only; a live PostgreSQL migration/rollback transaction has not been observed.

RLS follow-up design: keep tenant ownership in explicit `tenant_id`/`shop_id` columns with composite tenant/shop FKs. Before enabling RLS, move application queries to tenant-scoped repositories and split a non-owner runtime role (no superuser, no `BYPASSRLS`, not table owner) from a migration/table-owner role. At the start of each transaction set tenant and optional shop context with transaction-local `set_config`; use policies that deny missing context and compare row tenant/shop IDs to that context. Consider `FORCE ROW LEVEL SECURITY`, keep migrations/bootstrap on a separate privileged path, and test owner, shop, system, connection-pool reset, and cross-tenant cases on PostgreSQL. A session GUC alone is not a boundary if an untrusted client can set arbitrary tenant context; only trusted backend code may set it after authenticating the tenant. Do not enable partial policies while unscoped system reads remain.

`alembic.ini` contains a local `localhost/streetlane` default, and `alembic/env.py` requires `DATABASE_URL` only when `APP_ENV=production`. Therefore **always set the explicit staging service URL below before running Alembic in staging**; `APP_ENV=staging` by itself is not a connection safety gate.

Use an isolated staging database already provisioned by the environment owner. Never use production data. Keep `CAMPAIGN_TEST_MODE=true` and `ALLOW_LIVE_CAMPAIGNS=false`. Supply libpq service/password-file configuration through the approved secret store. Do not put credentials in the commands below, shell history, transcripts, or this repository. Set `DATABASE_URL` to the service-based, non-secret URL `postgresql+psycopg:///streetlane_staging?service=streetlane-staging`; both Alembic and `psql` must use the same named libpq service. Set the database comment only after verifying the database is isolated staging:

```sql
COMMENT ON DATABASE streetlane_staging IS 'STREETLANE_ISOLATED_STAGING';
```

The smoke script refuses to connect unless `APP_ENV=staging`, `DATABASE_URL` names a PostgreSQL database containing `staging`, remote hosts contain `stag` (or a hostless URL uses `service=streetlane-staging`), the explicit confirmation phrase is set, campaign test mode is on, live campaigns are explicitly off, the database comment matches, and Alembic is at `20261229_0004`.

#### Preflight and pre-migration backup

Run in PowerShell after changing to `backend` and activating its virtual environment. Configure the libpq service `streetlane-staging` and `PGPASSFILE` through the staging secret store. The service definition must point only to isolated staging, and `PGPASSFILE` must remain outside the repository with restricted permissions. The commands do not print a password.

```powershell
$ErrorActionPreference = 'Stop'
$env:APP_ENV = 'staging'
$env:CAMPAIGN_TEST_MODE = 'true'
$env:ALLOW_LIVE_CAMPAIGNS = 'false'
$env:DATABASE_URL = 'postgresql+psycopg:///streetlane_staging?service=streetlane-staging'
if (-not $env:PGPASSFILE) { throw 'Staging PGPASSFILE is not configured.' }

$identity = & psql 'service=streetlane-staging' -X -A -t -v ON_ERROR_STOP=1 `
  -c "SELECT current_database() || '|' || COALESCE(obj_description(oid, 'pg_database'), '') FROM pg_database WHERE datname = current_database();"
if ($LASTEXITCODE -ne 0) { throw 'Could not verify staging database identity.' }
if ($identity -notmatch '(?i)staging\|STREETLANE_ISOLATED_STAGING$') {
  throw 'Refusing to continue: database name/comment does not prove isolated staging.'
}

$dump = Join-Path $env:TEMP ('streetlane-staging-before-0004-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.dump')
pg_dump --format=custom --file=$dump 'service=streetlane-staging'
if ($LASTEXITCODE -ne 0) { throw 'Staging backup failed; do not migrate.' }
Get-FileHash -Algorithm SHA256 -LiteralPath $dump
pg_restore --list $dump | Select-Object -First 20
```

Expected: identity check passes; `pg_dump` exits 0; a SHA-256 digest is printed; `pg_restore --list` shows a valid archive. Store the dump and hash in the approved protected staging backup location. Before migration, verify the target is at revision `20261229_0003` and capture a data digest:

```powershell
python -m alembic current
```

```sql
SELECT collection, count(*) AS row_count,
       md5(string_agg(md5(concat_ws(E'\x1f', id::text, collection, tenant_id,
           COALESCE(NULLIF(shop_id, ''), ''), document_id, position::text, payload::text)), '' ORDER BY id)) AS row_digest
FROM collection_documents
GROUP BY collection ORDER BY collection;
```

Expected current revision: `20261229_0003`. Save the count/digest output without saving or printing raw customer payloads. The outer digest query is read-only.

#### Upgrade and data/tenant checks

Only after the identity check and backup succeed, run:

```powershell
python -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw 'Migration failed. Do not run downgrade; follow recovery below.' }
python -m alembic current
```

Expected revision: `20261229_0004`. Re-run the exact count/digest SQL above. Counts and digests must match; the digest deliberately treats old `shop_id=''` as equivalent to its intended migrated value `NULL`. Require zero for both orphan queries:

```sql
SELECT count(*) AS orphan_tenants
FROM collection_documents d LEFT JOIN tenants t ON t.id = d.tenant_id
WHERE t.id IS NULL;

SELECT count(*) AS orphan_shops
FROM collection_documents d
LEFT JOIN shops s ON s.tenant_id = d.tenant_id AND s.id = d.shop_id
WHERE d.shop_id IS NOT NULL AND s.id IS NULL;

SELECT count(*) AS orphan_user_tenants
FROM users u LEFT JOIN tenants t ON t.id = u.tenant_id
WHERE u.tenant_id IS NOT NULL AND t.id IS NULL;
```

Inspect constraints with `psql 'service=streetlane-staging' -X -c '\d collection_documents'`, `-c '\d users'`, and `-c '\d shops'`. Confirm `fk_collection_documents_tenant`, composite `fk_collection_documents_shop`, `fk_users_tenant_id_tenants`, and the `(tenant_id, id)` shop primary key exist. Use only synthetic staging IDs to verify a tenant-A document referencing tenant-B's shop fails its FK; issue `ROLLBACK` immediately after that negative test. Do not delete or rewrite existing rows.

#### Two independent backend processes

After migration, keep `DATABASE_URL`, `CAMPAIGN_TEST_MODE=true`, and `ALLOW_LIVE_CAMPAIGNS=false` in both process environments. Set the smoke guard only after verifying the URL and database comment:

```powershell
$env:STREETLANE_STAGING_CONFIRM = 'STREETLANE_ISOLATED_STAGING_ONLY'
python -m examples.postgres_coordination_smoke
```

This launches two independent spawned Python processes for the shared rate-limit test and two more for schedule claiming. It uses random tenant/campaign/rate keys, calls the scheduler claim operation only (never the campaign callback), then removes only the exact generated probe rows. Expected output:

```text
PASS: two independent processes shared one atomic rate-limit budget (37 accepted total).
PASS: a separate tenant/shop key received an independent budget.
PASS: two independent processes produced exactly one scheduler claim.
PASS: no campaign callback ran and no email was sent.
```

Any guard, database, or assertion failure exits nonzero. Keep process output as staging evidence. This is a process-level coordination test, not an SMTP delivery test.

#### Restore rehearsal and recovery

Provision an **empty, separate disposable staging restore-check database** before the restore command; do not drop or reset any existing database. Restore the pre-migration archive without `--clean`:

```powershell
pg_restore --no-owner --no-privileges `
  --dbname='service=streetlane-restore-check' `
  $dump
if ($LASTEXITCODE -ne 0) { throw 'Restore rehearsal failed; preserve the target for diagnosis.' }
```

Run `python -m alembic current` with `DATABASE_URL` set to the non-secret service URL `postgresql+psycopg:///streetlane_restore_check?service=streetlane-restore-check`, then compare its revision and pre-migration row count/digest to the saved values. Expected: the restored database is at `20261229_0003` and its counts/digests match the pre-migration evidence.

If upgrade or post-upgrade checks fail: stop both backend processes; preserve the failed staging database and logs for diagnosis; do **not** run `alembic downgrade`; restore the archive into a separately provisioned empty staging recovery database and verify revision/counts/digests there. Do not overwrite the existing staging database without a reviewed recovery plan. No step here creates a cloud resource or authorizes deployment.

### Files changed in this production-readiness follow-up

`AWS_DEPLOYMENT_CHECKLIST.md`, `DEPLOYMENT.md`, `DEPLOYMENT_CHECKLIST.md`, `PRODUCTION_ENV.example`, `README.md`, `RENDER_DEPLOYMENT.md`, `SHOP_INTEGRATION.md`, `.env.example`, `render.yaml`, `TRANSFORMATION_AUDIT.md`, `backend/Dockerfile`, `backend/start.sh`, `backend/app/auth.py`, `backend/app/campaigns.py`, `backend/app/config.py`, `backend/app/main.py`, `backend/app/models.py`, `backend/app/postgres_store.py`, `backend/tests/test_config.py`, `backend/tests/test_database_migrations.py`, `backend/tests/test_overview.py`, `backend/tests/test_tenant_isolation.py`, `frontend/src/ApiIntegrationScreen.jsx`, `frontend/src/App.jsx`, `frontend/src/AutomationScreen.jsx`, `frontend/src/CustomerProfileScreen.jsx`, `frontend/src/OverviewScreen.jsx`, `frontend/src/SettingsScreen.jsx`.

### Files added in this production-readiness follow-up

`backend/alembic/versions/20261229_0004_shared_coordination_and_tenant_fks.py`, `backend/app/scheduler.py`, `backend/app/secure_links.py`, `backend/app/shared_rate_limit.py`, `backend/tests/test_account_privacy_tracking.py`, `backend/tests/test_shared_rate_limit.py`, `backend/tests/test_shared_scheduler.py`, `frontend/src/AccountRecoveryScreen.jsx`.

### Files removed in this production-readiness follow-up

None.

## PostgreSQL staging-readiness preparation

- Inspected `backend/alembic.ini`, `backend/alembic/env.py`, all four files under `backend/alembic/versions/`, `backend/app/database.py`, `backend/app/config.py`, `backend/app/models.py`, `backend/app/postgres_store.py`, `backend/app/shared_rate_limit.py`, `backend/app/scheduler.py`, `docker-compose.yml`, and `docker-compose.production.yml`.
- Modified `TRANSFORMATION_AUDIT.md` with the static PostgreSQL review, isolated staging preflight, archive backup/restore commands, ownership/digest queries, expected revisions/results, process-level smoke invocation, and non-destructive recovery steps.
- Added `backend/examples/postgres_coordination_smoke.py`. It requires an explicitly staging-named PostgreSQL service, database marker, test-mode flags, and Alembic revision `20261230_0005`. It uses only random synthetic rows and cleans only those rows. It never calls a campaign callback.
- Verified the smoke script compiles and that it refuses to proceed when `DATABASE_URL` is absent. PostgreSQL preflight, migration, restore, and two-process smoke were not run because no verified isolated staging target is available.
- Reviewed the mounted SaaS screen routes. Fixed `/analytics` so it renders the analytics view instead of falling through to Overview. Deployment checklist and backup/restore docs now point to Cloudflare Pages and non-destructive restore practices; stale Netlify notes are explicitly marked superseded. Removed the duplicate Render pre-deploy migration setting because `start.sh` already runs Alembic before Uvicorn.
- Started local backend and frontend servers and completed live local API/auth/shop checks. Details and restart commands appear above.

## Final local execution follow-up

- Backend unittest discovery passed: **131 tests**. Frontend tests passed: **27 tests**. Vite production build passed. PostgreSQL staging was not used.
- Started the backend with the existing virtual environment, JSON development storage, campaign test mode enabled, live campaigns disabled, account email disabled, and a fresh temporary data directory under `%TEMP%\streetlane-local-run-20261230`.
- Port 8000 was held by a Python process whose command line could not be inspected (Windows returned access denied). No request was sent to it and it was not stopped. The project backend is running on port **8001**. The frontend is running on port **5173**, with `VITE_API_URL=http://127.0.0.1:8001`.
- Live local verification: API health and `/docs` returned HTTP 200; frontend root returned HTTP 200; served `OverviewScreen.jsx` contained the 8001 API setting; CORS preflight from the frontend origin succeeded. Temporary local owner registration, authenticated overview, shop creation, API-key creation, invalid-key rejection, valid customer ingestion, and updated tenant-scoped overview metrics all succeeded.
- No real email was sent. No PostgreSQL endpoint was contacted, no production data was used, and no cloud resource/deployment/Git operation occurred.

### Local restart commands

Backend PowerShell window:

```powershell
Set-Location 'C:\Users\Msi\OneDrive\Desktop\e com\ai-ecommerce-personalisation\backend'
$env:APP_ENV = 'development'
$env:DATA_BACKEND = 'json'
$env:DATA_DIR = Join-Path $env:TEMP 'streetlane-local-run-20261230'
$env:DEMO_MODE = 'true'
$env:SYNTHETIC_DEMO_DATA = 'true'
$env:CAMPAIGN_TEST_MODE = 'true'
$env:ALLOW_LIVE_CAMPAIGNS = 'false'
$env:AUTH_EMAIL_ENABLED = 'false'
$env:CORS_ORIGINS = 'http://localhost:5173,http://127.0.0.1:5173'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --no-access-log
```

Frontend PowerShell window:

```powershell
Set-Location 'C:\Users\Msi\OneDrive\Desktop\e com\ai-ecommerce-personalisation\frontend'
$env:VITE_API_URL = 'http://127.0.0.1:8001'
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Current local addresses: frontend `http://localhost:5173`, backend `http://localhost:8001`, API docs `http://localhost:8001/docs`. Port 8000 remains unresolved until its owner/process can be identified; do not stop it blindly.

## Final prompt execution status

| Area | Status | Evidence / limitation |
| --- | --- | --- |
| Existing auth, recovery, shop keys, tenant scope, analytics, recommendations, campaign, consent, privacy, and tracking implementation | IMPLEMENTED | Existing route/service code inspected; complete backend unittest suite passed. |
| Rate limit/scheduler/tenant/privacy/migration tests | LOCALLY TESTED | Focused and complete backend unittest discovery passed (131 total). Database-backed concurrency tests use SQLite. |
| Frontend tests/build and `/analytics` route | LOCALLY TESTED | 27 frontend tests passed; Vite production build passed; `/analytics` now mounts its analytics view. |
| PostgreSQL Alembic 0004 and data preservation | LOCALLY TESTED | Temporary SQLite migration verified old ownership/document fields and payloads; PostgreSQL behavior is static-reviewed only. |
| PostgreSQL staging migration, restore, and two-process PostgreSQL probe | BLOCKED | No verified staging URL/database marker; local PostgreSQL service is unidentified and was not contacted. |
| Shop integration | LOCALLY TESTED | Local JSON smoke verified owner/shop setup, key creation, invalid-key rejection, and valid customer ingestion. No external provider sync was attempted. |
| Recommendation behavior | IMPLEMENTED | In-process content/interaction recommendations and local behavior; not an external AI-provider integration. |
| SMTP delivery status and global live frequency cap | PARTIALLY IMPLEMENTED | Shared database-backed frequency reservations and owner delivery-unknown review are implemented; SQLite concurrency and API/UI tests pass. Test mode remains enabled and live email is disabled. PostgreSQL concurrency and actual provider delivery remain unverified; there is no retry action in the resolution UI/API. |
| Cloudflare Pages + Render configuration | IMPLEMENTED | Static config/docs reviewed and stale active Netlify references corrected. No provider config, cloud resource, deployment, or staging verification was performed. |
| Local app runtime | LOCALLY TESTED | Both project servers currently respond on ports 8001 and 5173; port 8000 is occupied by an unidentified/inaccessible Python process. |

Files changed during the final prompt continuation: `BACKUP_RESTORE.md`, `CLOUDFLARE_PAGES_RENDER_DEPLOYMENT.md`, `DEPLOYMENT_CHECKLIST.md`, `NETLIFY_DEPLOYMENT.md`, `README.md`, `RENDER_DEPLOYMENT.md`, `TRANSFORMATION_AUDIT.md`, `backend/examples/postgres_coordination_smoke.py` (added), `frontend/src/App.jsx`, `frontend/src/OverviewScreen.jsx`, and `render.yaml`. No files were deleted in this continuation.

## Campaign safety final implementation (2026-12-30)

### Shared frequency cap

- Added PostgreSQL-shared `campaign_frequency_counters` and idempotent `campaign_send_reservations` in Alembic revision `20261230_0005`. Reservation uses database `INSERT ... ON CONFLICT` compare-and-increment so independent workers serialize against the same tenant/customer counter. A reservation key includes tenant, campaign, customer, and fixed window; the cap itself is tenant/customer/window-wide across campaigns. Defaults are one eligible live campaign attempt per 24-hour fixed UTC window, configurable with `CAMPAIGN_FREQUENCY_CAP_COUNT` and `CAMPAIGN_FREQUENCY_CAP_HOURS`.
- Live PostgreSQL campaign execution fails closed if tenant scope or the shared cap service is unavailable. Consent is checked before reserving. Test mode and JSON demo execution do not instantiate or use this production cap, preserving the local JSON demo behavior.
- SQLite tests exercised concurrent reservations from separate guard instances and verified exactly the configured number were admitted, along with multiple campaigns, duplicate reservation suppression, tenant separation, and window rollover. This is local algorithm coverage, **not PostgreSQL concurrency verification**.
- Cap reservations happen before the SMTP call. An uncertain or failed SMTP attempt conservatively consumes that window’s cap; this prevents another campaign from bypassing the cap while delivery is uncertain.

### Owner delivery-unknown review

- Added authenticated owner endpoints `GET /api/admin/campaigns/delivery-unknown` and `POST /api/admin/campaigns/delivery-unknown/{attempt_id}/resolve`. Owner scope is enforced; ordinary customer accounts receive 403 and another tenant receives an empty list/404 for a foreign attempt. Responses omit recipient addresses.
- Added the Delivery Review screen under the existing Send Log navigation. The owner can record `confirmed_delivered`, `confirmed_not_delivered`, or `unresolved` with an operator note. `confirmed_not_delivered` requires `confirm_no_delivery: true` in the request and a browser confirmation in the UI.
- Every decision is appended to tenant-scoped `campaign_delivery_resolutions` with actor ID and timestamp and also writes the application audit event. Resolving a decision deliberately leaves the original attempt status as `delivery_unknown`; no automatic resend or retry endpoint is exposed. Therefore a future retry is not currently supported, and an operator decision cannot clear the at-most-once resend barrier.

### Verification

- Backend: `backend/.venv/Scripts/python.exe -m unittest discover -s tests -v` — **138 tests passed**. Coverage includes SQLite concurrent shared cap attempts, multi-campaign and multi-tenant isolation, consent-before-cap behavior, owner authorization, tenant isolation, explicit non-delivery confirmation, append-only actor/timestamp history, and retained `delivery_unknown` status.
- Frontend: `npm.cmd test` — **30 tests passed**, including authenticated tenant-scoped listing and explicit confirmation request handling.
- Frontend production build: `npm.cmd run build` — **passed**.
- Alembic 0005 upgrade and intentionally refused downgrade were tested on temporary SQLite, including tenant FK presence and existing document/payload preservation in migration coverage. No PostgreSQL URL was used. PostgreSQL staging migration, PostgreSQL concurrency, real delivery, and provider delivery reconciliation remain unverified.
- Live email remains disabled and campaign test mode remains enabled. No email was sent, no production database was accessed, and no cloud resource, deployment, or Git push occurred.
- Restarted the project backend on its existing port 8001 using JSON storage, test mode enabled, and live campaigns disabled so the new API routes are loaded. `/api/health`, `/docs`, and frontend `/` returned HTTP 200; loopback local-admin GET of `/api/admin/campaigns/delivery-unknown` returned HTTP 200 with an empty attempts list. Port 8000 was not contacted or changed.

### Staging-only next verification

After an explicitly isolated PostgreSQL staging database is provisioned and positively identified (never use the unidentified local `streetlane` database), first take and verify a custom-format backup per `BACKUP_RESTORE.md`, confirm the staging marker/database name and `campaign_test_mode=true`, then run `alembic upgrade head` against that staging URL. Run the existing PostgreSQL coordination smoke and extend/run two independent backend processes against synthetic tenant/customer rows to race more campaign reservations than the configured cap; assert admitted count equals the cap, duplicate attempts are rejected, and a second tenant gets an independent cap. Keep live SMTP disabled during this test; exercise the reservation service only. Verify `alembic current` reports `20261230_0005`, check synthetic row ownership, restore the backup into a separate isolated restore database, and compare table counts and ownership/payload digests. If any check fails, stop both test processes, retain logs, leave the source staging DB intact, and discard/recreate only the separately named disposable restore DB. Do not downgrade 0005: its downgrade intentionally raises because automatic deletion could discard resolution/audit data.

### Files added or changed for this implementation

- Added: `backend/alembic/versions/20261230_0005_campaign_safety.py`, `backend/app/campaign_safety.py`, `backend/tests/test_campaign_safety.py`, `frontend/src/deliveryUnknownApi.js`, `frontend/src/deliveryUnknownApi.test.js`.
- Changed: `.env.example`, `PRODUCTION_ENV.example`, `render.yaml`, `backend/app/config.py`, `backend/app/campaigns.py`, `backend/app/main.py`, `backend/app/models.py`, `backend/app/postgres_store.py`, `backend/examples/postgres_coordination_smoke.py`, `backend/tests/test_account_privacy_tracking.py`, `backend/tests/test_database_migrations.py`, `frontend/src/App.jsx`, `frontend/src/SendLogScreen.jsx`, `frontend/src/index.css`, `TRANSFORMATION_AUDIT.md`.
- Removed: none for this implementation.

## Final PostgreSQL staging verification attempt (2026-12-30)

### Availability and safety decision

- Inspected `backend/alembic.ini`, migration `20261230_0005_campaign_safety.py`, `backend/app/campaign_safety.py`, `backend/app/scheduler.py`, `backend/examples/postgres_coordination_smoke.py`, `backend/alembic/env.py`, `backend/app/database.py`, `.env` (reported only safe presence/target classification, never values), and this audit.
- No `DATABASE_URL` was present in the current process environment or `.env`. Neither `APP_ENV=staging` nor the staging confirmation marker was configured. The only URL in Alembic configuration defaults to `postgresql+psycopg://localhost/streetlane`, which is the unidentified database explicitly prohibited by the request. It was not contacted. No positively identified isolated staging database is available in this workspace.
- Therefore no PostgreSQL identity query, backup, migration, data query, two-process test, rollback, or restore was attempted. This is an availability blocker, not a failed PostgreSQL test.
- The migration was statically reviewed: it adds three tenant-FK tables using `checkfirst=True`; downgrade deliberately raises before dropping anything. No PostgreSQL SQL was executed. Existing SQLite migration tests are not PostgreSQL evidence.
- Extended `backend/examples/postgres_coordination_smoke.py` to race shared campaign frequency reservations from two independent OS processes, verify the shared count is exactly 11 across campaigns, and check a second tenant gets its own cap. It retains the two-process shared rate-limit and scheduler-claim probes and uses random synthetic tenants, shops, customer IDs, and campaign IDs. Cleanup targets only those generated IDs. It never invokes the campaign callback or SMTP.
- `py_compile` passed for the updated smoke script. Executing the script with the staging flags set and no `DATABASE_URL` returned the expected refusal (`Set DATABASE_URL from the approved staging secret store first.`) before opening a connection.

### Exact staging rehearsal commands (not run)

Prerequisites: an operator must provide a dedicated PostgreSQL staging service and a separate empty staging-restore service. Both database names must include `staging`; the source database must have database comment `STREETLANE_ISOLATED_STAGING`, and the restore target must have a distinct approved restore marker. Install PostgreSQL client tools. Supply `DATABASE_URL` from the approved staging secret store without displaying it. Configure the protected libpq service entries `streetlane-staging` and `streetlane-staging-restore` to point at those same verified databases, with credentials supplied through protected service/password files. Never use the default `streetlane` DSN.

In a fresh PowerShell session, with no values printed:

```powershell
Set-Location 'C:\Users\Msi\OneDrive\Desktop\e com\ai-ecommerce-personalisation\backend'
if (-not $env:DATABASE_URL) { throw 'Load DATABASE_URL from the approved staging secret store first.' }
$env:APP_ENV = 'staging'
$env:DATA_BACKEND = 'postgres'
$env:CAMPAIGN_TEST_MODE = 'true'
$env:ALLOW_LIVE_CAMPAIGNS = 'false'
$env:STREETLANE_STAGING_CONFIRM = 'STREETLANE_ISOLATED_STAGING_ONLY'
$env:PGSERVICE = 'streetlane-staging'
$env:PGSSLMODE = 'verify-full'
```

Before any backup or migration, verify the libpq service target locally (do not print the service file or URL), then query only the database identity and current revision:

```powershell
psql --no-password --set ON_ERROR_STOP=1 --tuples-only --no-align --dbname 'service=streetlane-staging' `
  --command "SELECT current_database(), COALESCE(obj_description(oid, 'pg_database'), '') FROM pg_database WHERE datname=current_database(); SELECT version_num FROM alembic_version;"
```

Proceed only if the returned database name contains `staging`, the comment is exactly `STREETLANE_ISOLATED_STAGING`, and the sole Alembic revision is exactly `20261229_0004` (or `20261230_0005` if already migrated). Stop if the database name, marker, service target, or revision differs. An authorized database administrator must set/verify the marker; do not create or alter cloud resources to satisfy this prerequisite.

Back up the identified staging source before migration and verify that the archive is readable:

```powershell
$backupDir = Join-Path $env:TEMP 'streetlane-staging-rehearsal'
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
$backupFile = Join-Path $backupDir ('streetlane-staging-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.dump')
pg_dump --format=custom --no-owner --no-privileges --file $backupFile --dbname 'service=streetlane-staging'
if ($LASTEXITCODE -ne 0) { throw 'Staging backup failed; do not migrate.' }
pg_restore --list $backupFile | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Backup archive verification failed; do not migrate.' }
```

After the identity and backup gates pass, apply only the forward migration and verify the revision:

```powershell
.\.venv\Scripts\python.exe -m alembic current
.\.venv\Scripts\python.exe -m alembic upgrade 20261230_0005
if ($LASTEXITCODE -ne 0) { throw 'Migration failed; preserve the source database and backup for review.' }
.\.venv\Scripts\python.exe -m alembic current
```

Require `20261230_0005`. Inspect tenant FKs and check no old tenant-owned data changed using read-only catalog/data queries from the approved staging service. Record pre-migration counts and stable ownership/payload digests before upgrade for comparison; the migration must add only the three new campaign-safety tables and leave existing rows, tenant/shop ownership, and payloads unchanged. Keep SMTP disabled.

Run the synthetic two-process probe against the verified staging DSN:

```powershell
.\.venv\Scripts\python.exe -m examples.postgres_coordination_smoke
if ($LASTEXITCODE -ne 0) { throw 'Coordination probe failed; preserve its output and staging database for review.' }
```

Expected output: shared rate-limit budget accepted exactly 37 requests; independent tenant/shop limit passed; exactly one concurrent scheduler claim; exactly 11 campaign/customer reservations across both processes and many campaigns; a second tenant received an independent cap; no campaign callback and no email. Synthetic rows are cleaned by the probe. This does not test SMTP/provider delivery.

Restore rehearsal must target only the separately verified empty `streetlane-staging-restore` database. Change `PGSERVICE` to that service and query its database name/comment first; require a staging-named database, a distinct database name, and the approved restore marker. Then restore without `--clean`, `--create`, or any overwrite option:

```powershell
$env:PGSERVICE = 'streetlane-staging-restore'
psql --no-password --set ON_ERROR_STOP=1 --tuples-only --no-align --dbname 'service=streetlane-staging-restore' `
  --command "SELECT current_database(), COALESCE(obj_description(oid, 'pg_database'), '') FROM pg_database WHERE datname=current_database();"
pg_restore --exit-on-error --no-owner --no-privileges --dbname 'service=streetlane-staging-restore' $backupFile
if ($LASTEXITCODE -ne 0) { throw 'Restore rehearsal failed; do not point an application at this target.' }
```

Verify the restored Alembic revision, expected table set, tenant-FK definitions, row counts, and recorded ownership/payload digests. Recovery is to stop the probe/processes, retain the backup and logs, leave the source staging database unchanged, and have the database operator provision a new empty restore target if restore failed. Do not downgrade revision 0005: it intentionally refuses because dropping these tables would discard cap and resolution history. Any schema rollback rehearsal must be an application rollback against the forward-compatible schema; database recovery is restore into a separate target followed by operator-reviewed cutover. None of these PostgreSQL commands were run in this workspace.

### Exact missing prerequisites

1. A positively identified isolated staging PostgreSQL endpoint and approved secret-store entry for `DATABASE_URL` (currently absent from process environment and `.env`).
2. A verified source database name/comment marker at revision `20261229_0004` or `20261230_0005`; the configured `localhost/streetlane` default is explicitly excluded.
3. A separate empty staging restore database with its own verified marker, plus PostgreSQL client tools and protected libpq service configuration matching the application DSN.

Until these exist, migration, PostgreSQL concurrency, backup/restore, and rollback remain **unverified**. SQLite results must not be represented as PostgreSQL verification.

## External shop integration implementation (2026-12-30)

### Implemented and locally verified

- Audited shop credentials: owner-scoped key creation returns a high-entropy credential once, stores only its SHA-256 digest, lists metadata only, and supports revocation. Runtime validation uses constant-time digest comparison, rejects revoked/paused shops, checks that the key's tenant matches the shop's tenant, and applies the per-shop rate limiter with HTTP 429 plus `Retry-After`. Legacy `SHOP_API_KEY` remains development-only compatibility. Credentials are never added to audit details or sync result output.
- Kept and hardened normalized customer, product catalogue, purchase, and behavior ingestion. Customer/product stable IDs use atomic scoped upserts; customer email conflicts return 409. Purchase/view/click/cart/cart-abandonment/price-change/restock events use stable event IDs. Event insertion, purchase order aggregation, and price/stock event updates are handled together by the store-specific idempotent operation. PostgreSQL uses the existing unique `(collection, document_id, tenant_id, shop_id)` key and a transaction lock for concurrent purchase lines; JSON uses an in-process lock for local demo concurrency. JSON remains local-only and is not a multi-process coordination backend.
- Production `get_products()` no longer falls back to sample catalogue records when the configured data store is empty. Synthetic sample fallback remains in demo mode only.
- Added `backend/app/shop_sync.py`: a provider-adapter contract (`ShopProviderAdapter` / `ProviderSnapshot`) and a normalized push client. It sends customer upserts, product upserts, then events; retries only transient transport/5xx and 429 failures with bounded attempts/backoff; honors numeric or HTTP-date `Retry-After`; stops immediately on invalid credentials and non-retryable validation responses. Event IDs must remain stable so retries after an unknown response return a duplicate rather than apply a purchase twice. The client rejects remote HTTP and userinfo-bearing URLs.
- Updated the sample demo to use a local mock provider, upsert its sample products itself, and default to the existing local API URL on port 8001. It does not contact an external provider.
- Updated owner-facing shop screens and `SHOP_INTEGRATION.md` to distinguish a registered data source/API key from an authenticated native provider connection. It documents setup expectations, push payloads, retry/error behavior, and what a provider adapter must normalize.
- Backend tests: `python -m unittest discover -s tests -q` — **149 passed**. Added mocked-provider synchronization/retry tests, concurrent duplicate purchase retries, repeatable customer/product upserts, behavior/price/restock coverage, key/tenant mismatch and rate-limit tests, SQLAlchemy store atomic/idempotent scoped writes, and an owner dashboard check after synchronized customer/product/purchase data.
- Frontend tests: `npm.cmd test` — **30 passed**. Production build: `npm.cmd run build` — passed.

### External prerequisites still outstanding

- No native Shopify, WooCommerce, or Magento OAuth/webhook/polling adapter is included. Their labels in shop setup are metadata only. No real provider credentials were requested or configured, and no real shop was contacted. A provider-specific adapter must implement the documented contract, secure provider credentials in an approved server-side secret manager, configure permissions/API version, consent mapping, pagination/cursors, and webhook verification or polling policy, then pass provider-specific mocked and staging tests before it is represented as connected.
- PostgreSQL execution of the new atomic event/upsert statements remains unverified because isolated staging is not available. SQLite tests cover the same store methods but do not prove PostgreSQL concurrency. No production or unidentified database was touched.
- The generic sync client operates on one `ProviderSnapshot`; a native adapter must implement provider pagination and durable checkpoint/replay behavior. There is no background sync queue or owner-triggered provider sync endpoint in this release. The supported path now is an authorized adapter/shop-side job pushing normalized records to the Integration API.
- No real shop synchronization success is claimed. No emails were sent; campaign test mode remains enabled; no deployment, cloud resource, or Git push occurred.

### Files added or changed for this integration work

- Added: `backend/app/shop_sync.py`, `backend/tests/test_shop_sync.py`.
- Changed: `backend/app/main.py`, `backend/app/data_store.py`, `backend/app/postgres_store.py`, `backend/examples/shop_integration_demo.py`, `backend/tests/test_shop_integration.py`, `backend/tests/test_postgres_store.py`, `backend/tests/test_tenant_isolation.py`, `frontend/src/ShopConnectionsScreen.jsx`, `frontend/src/ApiIntegrationScreen.jsx`, `SHOP_INTEGRATION.md`, `TRANSFORMATION_AUDIT.md`.
- Removed: none.

## Complete local project verification follow-up (2026-12-30)

- Audited the mounted React navigation, Vite proxy, Windows `start.bat`, backend local settings, README run instructions, existing integration/auth/tenant/analytics/recommendation/campaign test coverage, and the latest shop synchronization implementation.
- Fixed local port drift: `start.bat`, the Vite API proxy, and README now consistently use backend port 8001 and frontend port 5173. The Windows launcher explicitly selects JSON development storage, loopback-only local admin, campaign test mode, live campaign delivery disabled, account email disabled, and localhost CORS origins. It does not run migrations or select PostgreSQL.
- Fixed the Vite proxy matching `/api-integration` as if it were an API route. The proxy now matches `/api/` only. Verified `/api-integration` and all mounted pages resolve from Vite, while `/api/health` and `/api/admin/access-mode` proxy to the project backend successfully.
- Backend complete unittest discovery after the final backend implementation: **149 passed**. Frontend complete test suite: **30 passed**. Vite production build: **passed**.
- Local runtime verification: `http://localhost:5173`, `http://localhost:8001`, and `http://localhost:8001/docs` are available. API health through both backend and Vite proxy returned HTTP 200 with `data_backend=json`; access-mode through the proxy returned HTTP 200; CORS preflight from `http://localhost:5173` passed. All mounted dashboard paths (`/`, `/shops`, `/customers`, `/segments`, `/recommendations`, `/automation`, `/campaigns`, `/send-log`, `/analytics`, `/api-integration`, `/settings`, `/import`) returned HTTP 200.
- Login/registration, tenant isolation, shop API-key auth and revocation, ingestion, retries, analytics/dashboard, segments, recommendations, campaigns, scheduler, delivery review, and privacy behavior are covered by the backend and frontend tests. No live email, real provider, production database, or unidentified PostgreSQL endpoint was contacted. No deploy or Git push occurred.
- Genuine blockers remain the provider-specific integrations and isolated PostgreSQL staging rehearsal described above. Test results against SQLite/JSON do not verify PostgreSQL concurrency or any real provider sync.

### Files changed for local completion follow-up

- Changed: `README.md`, `TRANSFORMATION_AUDIT.md`, `start.bat`, `frontend/vite.config.js`.
- Removed: none.

## 2026-12-30 premium dashboard and synthetic customer demo update

- Reworked the shared dashboard shell and screen surfaces into a charcoal/black UI with crimson highlights, responsive horizontal mobile navigation, metric accents, and hover states. Existing routes and business actions remain mounted.
- Added a loopback-only JSON demo API and separate `demo_*` collections for 120 synthetic customers, 100 catalogue products, 364 orders, and 824 behavior/purchase events. Emails use `example.com`; no real customer data is used.
- The Customers page has Workspace/Synthetic Demo switching, email/name/city/ID lookup, customer selection, load/reset actions, individual backend recommendations, purchase history, product image/price/reason, and a synthetic personalized offer. Reset clears only `demo_*`, not workspace customer/order/event/product records.
- Overview exposes workspace-backed product/order/revenue counts and a separate demo pulse with six monthly customer/order trend points, segment counts, and synthetic totals. Campaign performance is not simulated for demo data.
- Local runtime smoke: all 11 frontend navigation paths returned HTTP 200; backend `/docs` returned HTTP 200. Email lookup for `streetlane.demo.005@example.com` returned its `high_value` profile with five recommendations. Demo overview returned 120 customers, 100 products, 364 orders, and six trend points.
- Tests after this change: backend unittest **153 passed**; frontend Node tests **33 passed**; Vite production build **passed**. These are local JSON/unit checks; no PostgreSQL, provider, live-email, or cloud deployment verification is implied.
- The attached design screenshot was not available in the workspace attachment files during this run; styling follows the requested original STREETLANE black/crimson direction without copying Nexora assets or branding.
- Demo records remain loaded in local `backend/data/demo_*.json` so the local selector is immediately usable. To clear only synthetic demo records, use `POST /api/admin/demo/reset` from localhost or the Reset Demo Data button.

## 2026-12-30 public discovery and campaign simulation update

- `/` now opens public Product Discovery without sign-in. `/overview` remains the private workspace overview route. Public product endpoints read only the explicitly synthetic local demo catalogue; they never read tenant-owned product rows.
- Added product search, category/brand/price/rating filters, relevance/price/popularity/rating sorting, comparison, and backend-derived best-selling, trending, most-viewed, most-purchased, highest-rated, and top-category sections. All demo rankings/ratings are visibly labeled synthetic estimates.
- Added public persona recommendations with recommended-for-you, similar products, frequently-bought-together, trending-for-you, and search-history results. The public payload contains only demo persona ID/segment/display name and synthetic product data, never demo customer email/profile fields. Personalization differences were observed across two personas during local API checks.
- Public catalogue results exclude workspace product rows. External marketplace catalogues and seller links are unavailable because no authorized provider connection/configuration exists. No web scraping or fabricated external listings were added.
- Email/SMS delivery paths are disabled: account-email dispatch returns without sending; campaign run/scheduled-run paths hold; campaign retry, test-email, and manual-email endpoints reject. Campaign preview/targeting and audience simulation remain available with zero sends and no simulated open/click values.
- Local API check: 120 personas, 100 products, filtered sneaker search returned 20 matches, two personas returned different recommendation sets, purchase baskets produced frequently-bought-together results, campaign simulation returned delivery disabled/zero sent, and manual test email returned HTTP 409. Frontend smoke routes returned HTTP 200.
- Verification after implementation: backend unittest **157 passed**; frontend Node tests **35 passed**; production build **passed**. No production database, authorized external shop, cloud resource, or live messaging provider was used.
- Deployment blockers for the requested cross-marketplace product search: choose and authorize provider APIs, configure credentials and usage rules, and define which connected shops opt into public catalogue visibility. Until then, discovery is local synthetic-only by design.

## Final verification for public discovery, campaign drafts, and customer value metrics

- Final local verification: backend **159/159 tests passed**; frontend **35/35 tests passed**; frontend production build passed.
- HTTP checks: public `/` plus `/discover` and 11 business module routes returned HTTP 200; `/docs` returned HTTP 200. API checks confirmed 120 demo personas, 100 synthetic products, filtered product search, personalized picks, six frequently-bought-together results, and no email/name/city in public persona payloads.
- A locally created campaign draft with a synthetic-demo audience matched 120 demo customers, returned `delivery_enabled=false`, and sent zero messages. The test-email endpoint rejected the request with HTTP 409. Scheduled campaign callbacks are held and do not call the campaign delivery manager.
- Added 12-month annualized customer lifetime value estimates only when there are at least two purchases spanning 60 days; the profile states the estimate basis and shows unavailable when history is insufficient. Added average order value and demo repeat-purchase/at-risk metrics.
- Public cross-marketplace results remain blocked pending authorized provider API selections, credentials, and opt-in public-catalogue rules. Current public discovery shows only the synthetic STREETLANE catalogue.
- Local app uses JSON storage and remains running with live delivery disabled. No PostgreSQL or production data was accessed; no cloud resource was created or deployment performed.
# 2026-12-30 authorized marketplace discovery implementation

- Added server-side adapters for Amazon Creators API, Flipkart Affiliate keyword search, eBay Browse API, and one configured Shopify Storefront API shop. Provider calls use backend environment credentials, bounded HTTP timeouts, response-size limits, allowlisted HTTPS seller/image URLs, normalized fields, and sanitized provider errors. The eBay client-credentials body is URL-encoded as required.
- Added `/api/public/providers`, which exposes only provider name, configured boolean, and generic readiness state. `configured_not_verified` is not a connection claim. Added `/api/public/discovery?query=...&marketplace=...`; external providers are called only for explicit non-empty queries and configured provider filters. Public discovery retains the synthetic JSON demo catalogue and does not read tenant workspace product rows.
- Unified result objects preserve marketplace, current provider price/currency, optional rating/image/category/availability, seller URL, source type, and cross-provider duplicate metadata. Duplicate offers are retained for comparison. Unavailable provider fields remain null. No scraped or fabricated external listing is introduced.
- Discovery UI adds marketplace filtering and distinct source badges, current price/currency display, and safe external seller links. Synthetic event rankings and ratings remain labeled demo estimates; external sales/trending/popularity rankings are not inferred from search results.
- Added blank optional provider variables to `.env.example` and `PRODUCTION_ENV.example`; secrets must be supplied only through backend secret configuration. Added `MARKETPLACE_INTEGRATION.md` and README setup/API notes.
- Focused backend mocked adapter and existing synthetic discovery tests passed. Final full backend unittest discovery: **170 passed** when the virtual environment reused the already-installed user-local `httpx2` package through `PYTHONPATH`. The virtual environment itself still lacks `httpx2`; pip installation was blocked by network policy. No real marketplace request was made. No provider credentials were inspected or emitted. Actual provider connections remain unverified and require authorized credentials/access.

### Remaining provider prerequisites

- Amazon requires Creators API enrollment/access, an eligible Associates account, partner tag and credentials. Flipkart requires approved Affiliate API access. eBay requires developer app credentials and Browse API access appropriate to the target environment. Shopify requires an owner-authorized shop and Storefront token. Provider usage terms, regional configuration and any required review must be completed by the account owner.
- No configured live provider result is verified in this environment. The app reports missing credentials or `configured_not_verified` and keeps the local synthetic fallback. External rankings are not provided. Multi-shop Shopify is not configured by one token; this implementation accepts one explicitly configured Storefront shop.
- Provider response caching is process-local for three minutes; it is only an optimization and does not coordinate multiple backend instances. Current API status is explicitly non-secret and not a health check against each provider unless a visitor makes a query. Provider search rate limits are honored as sanitized status but no background retry is performed.
- Local runtime check after restarting only the JSON demo backend: `/api/health`, `/api/public/providers`, `/api/public/discovery`, and the Vite frontend returned HTTP 200. All four providers reported `credentials_missing`; a non-empty search returned the synthetic fallback and no external catalogue, so no marketplace network call occurred.
- Verification detail: the project virtual environment cannot install `httpx2` because outbound package-index access is denied. The complete backend suite then ran with **173 passed** by adding the existing user-local Python 3.12 site-packages directory to `PYTHONPATH` for that test command. The project venv still needs `pip install -r requirements-dev.txt` when a permitted package source is available. This does not change production dependencies.

## 2026-12-30 workflow gap fixes and final local suite

- Follow-up review found campaign drafts had create/simulate actions but no edit/delete actions, shops had pause/reconnect but no remove action, and `start.bat` checked a backend-local venv even though the documented environment is at project-root `.venv`.
- Added tenant-scoped campaign draft update/delete routes and edit/delete controls. Draft deletion requires browser confirmation. Added a shop removal route and confirmation; removal revokes all active shop keys, writes an audit event, and tenant-isolates the operation. The PostgreSQL mirror now removes stale normalized `Shop` rows when a scoped shop collection is updated.
- Corrected the Windows launcher to verify and use the project-root `.venv` Python while keeping the configured backend port consistently at **8001**. Vite proxy and documented local URLs also use 8001.
- Added backend coverage for campaign draft edit/delete tenant boundaries and shop removal/key revocation. Final backend suite: **180 passed, 32 subtests passed**. Frontend suite: **33 passed**. Vite production build: **passed**.
- Marketplace status was inspected without exposing credentials: Amazon, Flipkart, eBay, and Shopify all report `credentials_missing`. Real provider calls and external shop sync therefore remain unverified. No browser automation, PostgreSQL server, or authorized external provider credentials were available for this run.
- No production database, outbound email/SMS, cloud deployment, or Git push was used.

- Frontend complete Node test suite after final audit fixes: **38 passed**. Vite production build: **passed**.

### Files added or changed for marketplace discovery

- Added: `backend/app/marketplaces.py`, `backend/tests/test_marketplaces.py`, `frontend/src/discoveryUtils.js`, `frontend/src/discoveryUtils.test.js`, `MARKETPLACE_INTEGRATION.md`.
- Changed: `backend/app/config.py`, `backend/app/main.py`, `backend/requirements-dev.txt`, `frontend/src/ProductDiscoveryScreen.jsx`, `frontend/src/discoveryApi.js`, `frontend/src/discoveryApi.test.js`, `.env.example`, `PRODUCTION_ENV.example`, `README.md`, `TRANSFORMATION_AUDIT.md`.
- Removed: none.

## 2026-12-30 final end-to-end audit

- Provider adapter tests cover Amazon OAuth/search normalization, Flipkart affiliate headers/result mapping, eBay OAuth/Browse mapping, Shopify shop-scoped Storefront requests, credential validation, malformed configuration rejection, safe URLs, multi-provider duplicate preservation, sanitized errors/timeouts, and explicit configured-but-unverified status.
- Public discovery tests verify provider filtering, provider failure fallback to synthetic products, and no external call without a non-empty query. Local `/api/public/providers` showed all four providers as `credentials_missing`; a non-empty query returned demo results and did not contact external providers.
- Product compare selection has focused frontend tests for cross-marketplace offers, add/remove, and the three-item limit. Marketplace query forwarding is tested. Existing backend suites cover demo-specific recommendations/analytics, owner authentication, tenant isolation and privacy. Email test/manual/retry routes remain blocked or simulated; scheduled runs are no-ops; account email dispatch is suppressed. No SMS transport exists. No email/SMS was sent.
- Final full backend suite: **173 passed**. Frontend suite: **38 passed**. Production build: **passed**. Backend suite used the pre-existing user-local `httpx2` package through `PYTHONPATH` because venv installation remains blocked by package-index network policy.
- Local services: frontend `http://localhost:5173`, backend `http://localhost:8001`, API docs `http://localhost:8001/docs`; provider status and discovery endpoints returned HTTP 200. No live marketplace, production database, deployment or cloud resource was used.

Final blockers: authorized marketplace credentials/access are missing for all four providers, and the project venv still needs a permitted install of `requirements-dev.txt` (`httpx2`) for self-contained backend test execution. No live marketplace product, price, ranking, or connection is claimed.

## 2026-12-30 final production-readiness verification addendum

This addendum supersedes earlier test totals and outbound-email wording above.

- Rechecked Amazon Creators, Flipkart Affiliate, eBay Browse, and Shopify Storefront adapter request/auth mappings against each provider's published API documentation. Mocked tests cover token/search request shapes, normalization, bounded transient retry behavior, 401/403 handling, duplicate offers, filtering, fallback, freshness and secret-safe provider status. No provider credential values were printed or sent. Local settings and `/api/public/providers` both report `credentials_missing` for Amazon, Flipkart, eBay and Shopify; no real provider request or product was verified.
- Product discovery remains useful with the synthetic demo catalogue. Search, provider filtering, comparison and fallback behavior pass tests. Real marketplace listings/prices/availability and external rankings remain unavailable until the owner supplies authorized provider credentials and access. Connected-shop product data remains tenant-owned and is not exposed in the public catalogue.
- Enforced the no-messaging policy in production validation and the campaign transport boundary. The SMTP transport now raises before opening a connection; the admin manual-test-email route returns HTTP 409; frontend helper rejects without making a network request. Password-reset requests create no reset token, verification mail is disabled, and campaign pages report simulations with zero deliveries. `AUTH_EMAIL_ENABLED=false`, `EMAIL_VERIFICATION_REQUIRED=false`, `CAMPAIGN_TEST_MODE=true`, and `ALLOW_LIVE_CAMPAIGNS=false` were verified from local configuration. No email or SMS was sent.
- Updated Render configuration to pin Python `3.12.16`, run Alembic once with `preDeployCommand`, and start Uvicorn directly. The Blueprint YAML parses successfully. Its `starter` plan declaration does not create or charge for a service. Render's Python version documentation requires a fully qualified version; Render also documents that free services are not intended for production. No cloud resources were created and no deployment occurred.
- Alembic static history reports `20261230_0005` as head with the expected `0001 -> 0002 -> 0003 -> 0004 -> 0005` chain. Full backend tests include the SQLite migration and preservation checks. This is not PostgreSQL compatibility or restore-rehearsal evidence.
- Local environment has no Docker executable and no positively identified isolated PostgreSQL staging database. No database connection/migration/backup/restore was attempted. PostgreSQL migration behavior, existing data preservation against PostgreSQL, two-process shared limits/campaign claims against PostgreSQL, and backup restoration remain unverified. No production or unidentified `streetlane` database was accessed.
- Final backend unittest discovery: **178 passed**. `httpx2` remains absent from the project virtual environment; the run reused the existing user-local Python 3.12 site-packages via `PYTHONPATH`. Frontend tests: **33 passed**. Vite production build: **passed**. `render.yaml` parsed, Python compilation passed, and Alembic history inspection passed.
- Local HTTP smoke checks returned HTTP 200 for `http://localhost:8001/api/health` and `http://localhost:5173/`. Provider status returned HTTP 200 and identified all four providers as missing credentials. API docs remain at `http://localhost:8001/docs`.

### Remaining owner actions

1. Obtain provider-specific authorization and provide marketplace credentials through an approved private environment/secret store. Never paste secrets into chat, source control, or logs. Then run real provider searches and verify seller links, price/currency, availability and provider limits.
2. Provide a positively identified, isolated PostgreSQL staging service and PostgreSQL client tools. First take a custom-format backup, record schema/data ownership baselines, apply Alembic through `20261230_0005`, run the two-process rate-limit/scheduler/frequency-cap probe, restore into a separately named disposable recovery database, and compare counts/ownership. Never point this rehearsal at production or the unidentified `streetlane` database.
3. Provide approved cloud accounts, domain/origin decisions, monitoring/alert destinations, backup retention requirements and owner authorization before any resource creation or deployment. This execution created no resources and did not deploy or push.
4. When an approved package source is available, install `backend/requirements-dev.txt` in the project virtual environment so backend tests no longer depend on the local `PYTHONPATH` workaround.

### Files changed in this final verification pass

- Changed: `backend/app/campaigns.py`, `backend/tests/test_campaigns.py`, `frontend/src/manualTestEmail.js`, `frontend/src/manualTestEmail.test.js`, `.env.example`, `PRODUCTION_ENV.example`, `docker-compose.yml`, `README.md`, `SHOP_INTEGRATION.md`, `RENDER_DEPLOYMENT.md`, `CLOUDFLARE_PAGES_RENDER_DEPLOYMENT.md`, `DEPLOYMENT.md`, `DEPLOYMENT_CHECKLIST.md`, `AWS_DEPLOYMENT_CHECKLIST.md`, `BACKUP_RESTORE.md`, `TRANSFORMATION_AUDIT.md`, `render.yaml`.
- Added/removed: none in this final verification pass.
