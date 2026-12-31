# Shop integration API

The API supports multiple business workspaces. Each workspace owns connected shops; each shop has separate products, customers, events, purchases, and credentials. Production requests use per-shop API keys. Key secrets are returned once and only their SHA-256 digests are stored.

## Register a workspace and connect a shop

`POST /api/tenants/register`

```json
{"email":"owner@example.com","password":"a-long-unique-password","name":"Alex Owner","business_name":"Example Store"}
```

The response contains a bearer access token. Returning owners sign in with `POST /api/tenants/login` and `{"email":"owner@example.com","password":"a-long-unique-password"}`; it returns the same token response shape. Use the bearer token to create a shop:

```http
POST /api/shops
Authorization: Bearer <access_token>
Content-Type: application/json
```

```json
{"name":"Example Storefront","platform":"custom","base_url":"https://shop.example.com"}
```

Create a credential with `POST /api/shops/{shop_id}/api-keys`. Save the returned `api_key` in the shop's server-side secret manager; it cannot be retrieved again. `GET /api/shops/{shop_id}/api-keys` returns metadata only. Revoke a key with `DELETE /api/shops/{shop_id}/api-keys/{key_id}`. Requests are rate limited per shop, and audit entries never contain the secret.

## Authentication

Send `X-API-Key: <shop_api_key>` on every integration request. Missing or invalid keys return `401`; requests are scoped to the key's tenant and shop. The old `SHOP_API_KEY` setting works only as a non-production local compatibility setting.

## Provider synchronization model

The supported synchronization contract in this release is **shop-to-STREETLANE push**. An authorized provider adapter or shop-side job reads the provider's customer, catalogue, and event APIs, maps them to the normalized requests below, and calls this API. `platform` and `base_url` identify the shop in the workspace; selecting Shopify, WooCommerce, or Magento in the UI does not itself authorize or connect to that provider. Native OAuth apps, provider webhook registration, and automatic provider polling are not included or claimed as successful.

Backend adapters can implement `ShopProviderAdapter.fetch_snapshot()` and return a `ProviderSnapshot` containing normalized `customers`, `products`, and `events`. The reusable `ShopSyncClient` pushes customers first, then products, then events. Stable source customer/product IDs make upserts repeatable. Every event must retain the same `event_id` across retry attempts; the integration API returns `duplicate: true` when it has already accepted that event. A lost response after server commit is therefore safe to retry.

The adapter owns its provider authentication and pagination. It must keep provider credentials in its server-side secret manager, map provider `401/403` to `ExternalProviderAuthenticationError`, retryable network/5xx errors to `ExternalProviderUnavailable`, and `429` to `ExternalProviderRateLimited(retry_after)`. Authentication failures stop immediately. Rate limits and transient failures receive at most three attempts by default, with capped backoff; STREETLANE API `429` honors `Retry-After`, `5xx` and transport errors retry within the same bound, `401` is terminal, and other `4xx` validation responses are terminal. Retry delays and response bodies never include or print credentials. The receiving API independently applies a per-shop rate limit and returns HTTP 429 with `Retry-After` when exceeded.

`backend/examples/shop_integration_demo.py` uses a local mock provider and targets `http://127.0.0.1:8001` by default. It never contacts Shopify, WooCommerce, Magento, or another real shop. For an actual provider adapter, configure its permissions, API version, webhook/polling policy, credential vault reference, consent mapping, and cursor/checkpoint storage before enabling it. Do not copy provider secrets into frontend code or logs.

## Upsert a customer

`POST /api/integrations/customers`

```json
{
  "customer_id": "store-customer-42",
  "email": "alex@example.com",
  "name": "Alex Doe",
  "city": "Pune",
  "interests": ["Sneakers", "Streetwear"]
}
```

Response (`200`):

```json
{"id":"store-customer-42","name":"Alex Doe","email":"alex@example.com","created_at":"2026-12-29T10:00:00+00:00"}
```

Use the same stable ID to update a profile. A conflicting email returns `409`.

## Sync a product

`POST /api/integrations/products` upserts a product in the authenticated shop catalogue.

```json
{"product_id":"p002","name":"Everyday Low-Top","category":"Shoes","price":2499,"stock":12,"image_url":"https://shop.example.com/p002.jpg","tags":["sneaker"],"active":true}
```

Response (`200`):

```json
{"product_id":"p002","accepted":true,"created":true}
```

## Send an event

`POST /api/integrations/events`

Supported `event_type` values are `view`/`product_view`, `click`/`product_click`, `add_to_cart`, `wishlist_add`, `purchase`, `cart_abandonment`, `price_change`, and `restock`. The customer and product must already exist. Use a stable `event_id`; retries are accepted as duplicates without recording activity twice. Purchase events accept `order_id`, `quantity`, optional `amount`, and a three-letter `currency`. When purchase amount is omitted, it is calculated from catalogue price and quantity. `price_change` requires `amount`; `restock` sets stock to `quantity`.

```json
{
  "event_id": "store-event-8901",
  "customer_id": "store-customer-42",
  "event_type": "purchase",
  "product_id": "p002",
  "occurred_at": "2026-12-29T10:05:00Z",
  "order_id": "store-order-1001",
  "quantity": 1,
  "amount": 2499,
  "currency": "INR"
}
```

Response (`200`): `{"event_id":"store-event-8901","accepted":true,"duplicate":false}`. A purchase with an order ID creates an order record once for analytics.

Customer created/updated notifications use the customer upsert endpoint above. Product price and stock changes can also be sent as `price_change` and `restock` events.

## Customer email consent

Consent is optional on customer upsert. Omit `marketing_consent` when the source has no consent update; send a boolean only when the shop has a recorded choice:

```json
{"customer_id":"store-customer-42","email":"alex@example.com","name":"Alex Doe","marketing_consent":true}
```

You can also update it with `POST /api/integrations/consent` and `{"customer_id":"store-customer-42","consented":false,"source":"shop_preferences"}`. The API keeps current email-consent state and append-only consent history. Campaign audience simulation reports consent eligibility, but no email or SMS is sent.

## Get recommendations

`GET /api/integrations/customers/{customer_id}/recommendations?limit=5` (limit 1-10)

```json
{
  "customer_id": "store-customer-42",
  "recommendations": [
    {"product_id":"p008","name":"Product name","price":2499,"reason":"Similar to Everyday Low-Top Sneaker"}
  ]
}
```

The list may be shorter than requested if the catalogue is small or purchased items are excluded. Unknown customers/products return `404`; invalid request fields return `422`.

## Signed campaign tracking and unsubscribe

Campaign tracking tokens are signed and validated in automated tests. As delivery is disabled, tracking activity is not evidence of a message sent or read; no SMTP acceptance or inbox delivery metrics are produced.

## Account recovery and privacy operations

Email-based password reset and verification are disabled because outbound messages are prohibited. Password-reset requests return a generic accepted response without creating tokens or sending a message. Verification requests return 409 while messaging is disabled. Account recovery requires an authorized administrator.

Workspace owners can export a customer's scoped data from `GET /api/admin/customers/{customer_id}/export` or request erasure with `DELETE /api/admin/customers/{customer_id}/privacy`. Both actions are audited. Workspace owner deletion is intentionally excluded from the customer erasure endpoint.

## Run the demo

Start the API first. The script reads `SHOP_API_KEY` from the process environment or project-root `.env` without printing it. For a per-shop key, set it in the current PowerShell process before running the script:

```powershell
$env:SHOP_API_KEY = '<paste the one-time shop key>'
cd backend
.\.venv\Scripts\python.exe examples\shop_integration_demo.py
Remove-Item Env:SHOP_API_KEY
```

The sample mock uses stable IDs, so reruns do not duplicate events or orders. It upserts its products and does not require `seed_data.py`. Set `SHOP_API_URL` to use a different API origin. Set `PUBLIC_API_URL` to the public HTTPS API origin to enable email tracking and signed unsubscribe links.
`