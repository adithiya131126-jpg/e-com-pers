# Public marketplace discovery

STREETLANE public discovery combines the local synthetic demo catalogue with provider listings returned by server-side adapters. It does not scrape stores and does not treat search-result counts as sales or popularity data. Marketplace calls happen only when a visitor submits a non-empty query, and only for providers with configured credentials. Provider secrets are read by FastAPI from the backend environment and are never returned by status endpoints.

## Providers and prerequisites

| Provider | Access needed | Backend environment variables | API used |
|---|---|---|---|
| Amazon | Creators API enrollment/access, eligible Associates account and partner tag | `AMAZON_CREATORS_CLIENT_ID`, `AMAZON_CREATORS_CLIENT_SECRET`, `AMAZON_CREATORS_VERSION`, `AMAZON_PARTNER_TAG`, `AMAZON_MARKETPLACE` | Creators API OAuth and `SearchItems` |
| Flipkart | Approved Affiliate account/API access | `FLIPKART_AFFILIATE_ID`, `FLIPKART_AFFILIATE_TOKEN` | Affiliate keyword search |
| eBay | Developer app credentials and production Buy/Browse API access approval where required | `EBAY_CLIENT_ID`, `EBAY_CLIENT_SECRET`, `EBAY_MARKETPLACE_ID`, `EBAY_SANDBOX` | OAuth client credentials and Browse API item summary search |
| Shopify | Store owner authorization, OAuth app credentials, an HTTPS callback, and an encryption key | `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET`, `SHOPIFY_OAUTH_SCOPES`, `SHOPIFY_REDIRECT_URI`, `SHOPIFY_TOKEN_ENCRYPTION_KEY`, `SHOPIFY_API_VERSION` | Authorization code flow, Admin GraphQL verification/token creation, Storefront GraphQL products query |

Do not place provider values in the frontend environment, source code, logs, or support messages. Use the hosting provider's backend secret settings or a local ignored `.env`. Keep unapproved/unavailable providers blank. `configured_not_verified` means values are present, not that the provider accepted them. A successful real search is required before claiming connection.

Official provider references:

- [Amazon Creators API](https://affiliate-program.amazon.com/creatorsapi/docs/), [OAuth with cURL](https://affiliate-program.amazon.com/creatorsapi/docs/en-us/get-started/using-curl), and [SearchItems](https://affiliate-program.amazon.com/creatorsapi/docs/en-us/api-reference/operations/search-items)
- [Flipkart Affiliate API reference](https://affiliate.flipkart.com/api-docs/af_prod_ref.html), [overview](https://affiliate.flipkart.com/api-docs/af_overview.html), and [registration](https://affiliate.flipkart.com/api-docs/af_register.html)
- [eBay Buy APIs](https://developer.ebay.com/develop/api/buy), [Buy API requirements](https://developer.ebay.com/api-docs/buy/static/buy-requirements.html), and [OAuth credentials](https://developer.ebay.com/api-docs/static/oauth-credentials.html)
- [Shopify Storefront products](https://shopify.dev/docs/storefronts/headless/building-with-the-storefront-api/products-collections/getting-started) and [API authentication](https://shopify.dev/docs/api/usage/authentication)

## API

`GET /api/public/providers` returns only provider name, configured boolean, status code, and a generic detail. It never returns an ID, token, secret, domain credential, or provider response.

## Shopify OAuth setup

Register `https://<backend-host>/api/shopify/oauth/callback` as the app's allowed redirect URL, then set the matching `SHOPIFY_REDIRECT_URI`. Configure the Shopify app scopes for Storefront product listing access and set `SHOPIFY_OAUTH_SCOPES` to the exact granted scope list. Generate a Fernet key for `SHOPIFY_TOKEN_ENCRYPTION_KEY` with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`; keep it stable and store it only in backend secret configuration. Losing or rotating this key without re-encrypting stored records makes existing tokens unreadable.

An authenticated workspace owner starts installation with `POST /api/shops/{shop_id}/shopify/install` and a `shop_domain` body. The server returns a Shopify authorization URL with a signed, short-lived state value. Shopify returns to the callback, where query HMAC, state, timestamp, exact shop domain, token scopes, Admin API shop identity, and a read-only Storefront query are verified before the status is saved as connected. Tokens are encrypted at rest and never included in API responses. The verified Storefront token is used server-side by public discovery for products published to that authorized shop; there is no background catalog sync. Owner-only status/test routes are `GET /api/shops/{shop_id}/shopify` and `POST /api/shops/{shop_id}/shopify/test`.

`DELETE /api/shops/{shop_id}/shopify` requires `{"confirm_uninstall": true}` and asks Shopify to uninstall the app before local credentials are removed. This is a remote app removal, so use it only when the shop owner intends to disconnect. Provider status `verified` means an authorized shop passed a live verification; `configured_not_verified` still means only that static environment credentials are present. A connection is not claimed until verification succeeds.

`GET /api/public/discovery?query=trail+shoe&sort=price_asc&marketplace=eBay` returns provider listings alongside the demo catalog. Supported query parameters are `query`, `marketplace`, `category`, `brand`, `min_price`, `max_price`, `min_rating`, and `sort` (`relevance`, `price_asc`, `price_desc`, `popularity`, `rating`). The result product shape includes `id`, `name`, `brand`, `category`, `image_url`, `price`, `currency`, `rating`, `rating_count`, `marketplace`, `availability`, `seller_url`, `source_type`, `duplicate_count`, and `duplicate_group_id`. Optional facts absent from the provider response stay null. Provider seller links are allowlisted HTTPS URLs.

Provider status values include `credentials_missing`, `configured_not_verified`, `ok`, `cached`, `rate_limited`, `invalid_credentials`, and `provider_error`. `configured_not_verified` means only that the credential fields exist; the first successful search changes the status to `ok`. A 401 from Amazon/eBay invalidates the cached OAuth token and permits one token refresh attempt; persistent auth failures surface as `invalid_credentials`. A single retry is permitted for transient provider 5xx responses. Transport failures and 429 rate limits are not retried. Each HTTP request has a six-second timeout; provider adapters run concurrently with a bounded aggregate timeout. Amazon and eBay return at most two pages (20 listings); Shopify returns at most two cursor pages (40 products). Flipkart's keyword-search endpoint accepts at most 10 results and exposes no offset parameter, so that adapter returns its one supported page. Repeated provider IDs are removed; equivalent offers from different providers remain separate, with duplicate-group metadata and their original seller links. The public API rate limit is also applied. Provider failure does not prevent the synthetic catalogue from appearing. Provider error bodies and credentials are withheld. Products include `source_fetched_at`; cached responses retain their original fetch timestamp. Results are cached in-process for three minutes; this cache is an optimization and not shared across backend instances. External rankings are not claimed. Best-selling, trending, most-viewed, and category activity modules remain labeled synthetic demo estimates unless a future provider supplies verified ranking data.

## Local mocked verification

Run `backend\.venv\Scripts\python.exe -m unittest tests.test_marketplaces -v` from `backend`. These tests mock provider transport and make no marketplace network calls. They verify OAuth/header construction, response mapping, safe seller URLs, duplicate listing retention, error sanitization, and missing-credential status. To verify a real provider, configure authorized credentials in the backend environment, check `/api/public/providers`, then submit a query in the public discovery screen. Record the provider's actual status/result; never infer access from the configured flag.

No provider connection is claimed by this implementation report until a real authorized call has returned data.
