# AWS deployment checklist

This is a preparation checklist. No AWS resources have been created.

## Access and cost approval

- [ ] Confirm AWS account and target region.
- [ ] Provide an approved IAM role / CLI profile or arrange operator access through AWS Systems Manager.
- [ ] Approve a monthly cost ceiling and EC2/RDS sizing before any billable resource is created.
- [ ] Identify the domain and DNS provider you control.

## Network and infrastructure

- [ ] Create a VPC with public application subnets and private database subnets.
- [ ] Launch EC2 with an instance role, encrypted root volume, automatic security updates, and Docker/Compose installed.
- [ ] EC2 security group: public inbound only TCP 80/443; SSH TCP 22 limited to an administrator IP or omitted in favor of Systems Manager.
- [ ] Create RDS PostgreSQL in private subnets with public access disabled, encryption enabled, and automated backups/PITR configured.
- [ ] RDS security group: inbound TCP 5432 only from the EC2 security group.
- [ ] Confirm no public ingress for backend TCP 8000 or PostgreSQL TCP 5432.
- [ ] Allocate and associate an Elastic IP if stable DNS targeting is needed.

## Secrets and application config

- [ ] Create `.env.production` on EC2 from `PRODUCTION_ENV.example`; do not commit it.
- [ ] Set `APP_ENV=production`, `DATA_BACKEND=postgres`, `DEMO_MODE=false`, `SYNTHETIC_DEMO_DATA=false`, and `LOCAL_ADMIN_MODE=false`.
- [ ] Generate a unique `JWT_SECRET_KEY` (48 random bytes encoded as Base64); verify tenant owner registration and authentication.
- [ ] Set a private RDS `DATABASE_URL` using TLS verification and install the matching AWS RDS CA bundle.
- [ ] Keep `CAMPAIGN_TEST_MODE=true` and `ALLOW_LIVE_CAMPAIGNS=false` until email delivery is intentionally verified.
- [ ] Set `PUBLIC_API_URL`; keep `AUTH_EMAIL_ENABLED=false` and `EMAIL_VERIFICATION_REQUIRED=false`.
- [ ] Leave `CORS_ORIGINS` empty for same-origin Nginx `/api` routing, or list only required HTTPS origins.
- [ ] Restrict `.env.production` permissions to the deployment operator.

## Data, domain, and TLS

- [ ] Make a separate local JSON backup before transferring/importing data.
- [ ] Run Alembic against a staging RDS database, then use the JSON migrator and compare collection counts.
- [ ] Confirm products, inventory, orders, and relationship references before traffic switch.
- [ ] Point the selected domain A record to the EC2 address and confirm DNS propagation.
- [ ] Issue Let's Encrypt certificate through the webroot flow in `DEPLOYMENT.md`.
- [ ] Switch `NGINX_CONFIG_FILE` to `./deploy/nginx/production-https.conf` and verify HTTP redirects to HTTPS.

## Runtime operations

- [ ] Confirm `/api/health` is healthy and `/api/health/live` responds.
- [ ] Confirm tenant owner sign-in is required remotely and `LOCAL_ADMIN_MODE=false`; verify two tenants cannot read each other.
- [ ] Confirm admin/customer authorization, rate limits, CORS, and campaign test-mode restriction.
- [ ] Run two API instances against staging PostgreSQL and verify shared rate limits, scheduler single-claim behavior, lease recovery, retry, and pause handling.
- [ ] Verify signed tracking and unsubscribe handlers with tests; no messages are delivered.
- [ ] Enable and verify daily RDS backups/PITR and the host backup timer.
- [ ] Perform a restore drill into a separate empty recovery database.
- [ ] Configure CloudWatch logs, EC2/RDS metrics, alarms, and disk-space alerts.
- [ ] Keep old immutable application image tags for rollback; review schema migrations as forward-compatible.
# SMTP delivery checks are prohibited; email and SMS remain hard-disabled.
- [ ] Campaign-attributed revenue remains unavailable unless a sent campaign and a linked purchase event are both recorded.
# Delivery and open-rate metrics are unavailable because campaign delivery is disabled.

## Launch gate

- [ ] Verify production tenant registration, shop onboarding, and tenant-scoped API key lifecycle before public launch.
- [ ] Run backend/frontend tests, production build, Compose validation, migration rehearsal, and authenticated API checks against staging.
- [ ] Review the security groups, TLS certificate, backups, admin authentication, and rollback target before public announcement.
