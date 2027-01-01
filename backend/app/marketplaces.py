"""Server-side adapters for authorized marketplace product APIs.

All credentials come from backend environment settings. This module never logs
request headers, tokens, provider response bodies, or credentials.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
import time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError, as_completed
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen


TIMEOUT_SECONDS = 6
SEARCH_LIMIT = 20
PAGE_SIZE = 10
MAX_PROVIDER_PAGES = 2
_SAFE_MARKETPLACES = {
    "EBAY_US": "eBay US", "EBAY_GB": "eBay UK", "EBAY_DE": "eBay Germany",
    "EBAY_AU": "eBay Australia", "EBAY_CA": "eBay Canada", "EBAY_IN": "eBay India",
}
_AMAZON_TOKEN_ENDPOINTS = {"3.1": "https://api.amazon.com/auth/o2/token", "3.2": "https://api.amazon.co.uk/auth/o2/token", "3.3": "https://api.amazon.co.jp/auth/o2/token"}
_AMAZON_MARKETPLACES = {"www.amazon.com", "www.amazon.ca", "www.amazon.com.mx", "www.amazon.com.br", "www.amazon.co.uk", "www.amazon.de", "www.amazon.fr", "www.amazon.it", "www.amazon.es", "www.amazon.nl", "www.amazon.be", "www.amazon.in", "www.amazon.co.jp", "www.amazon.sg", "www.amazon.com.au"}
_IMAGE_HOSTS = ("amazon.com", "amazon.in", "amazon.co.uk", "amazon.de", "amazon.fr", "amazon.ca", "amazon.com.au", "ssl-images-amazon.com", "media-amazon.com", "ebayimg.com", "fkcdn.com", "flipkart.com", "flixcart.com", "shopify.com", "shopifycdn.com", "myshopify.com")
_cache: dict[str, tuple[float, list[dict], str]] = {}
_cache_lock = threading.Lock()


class ProviderError(Exception):
    def __init__(self, code: str, status_code: int | None = None):
        super().__init__(code)
        self.code = code
        self.status_code = status_code


class ProviderTransportError(ProviderError):
    pass


def _http_json(url: str, method: str = "GET", headers: dict | None = None, payload: dict | None = None, timeout: int = TIMEOUT_SECONDS) -> dict:
    headers = headers or {}
    if payload is None:
        data = None
    elif headers.get("Content-Type", "").startswith("application/x-www-form-urlencoded"):
        data = urlencode(payload).encode()
    else:
        data = json.dumps(payload, separators=(",", ":")).encode()
    request = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ProviderError("response_too_large", response.status)
            parsed = json.loads(raw.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ProviderError("invalid_response", response.status)
            return parsed
    except HTTPError as error:
        raise ProviderError("provider_http_error", int(error.code)) from None
    except (URLError, TimeoutError, OSError):
        raise ProviderTransportError("provider_unavailable") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ProviderError("invalid_response") from None


def _https_url(value, allowed_hosts: tuple[str, ...] = ()) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.startswith("http://"):
        host = value[7:].split("/", 1)[0].split(":", 1)[0].lower()
        if any(host == suffix or host.endswith("." + suffix) for suffix in allowed_hosts):
            value = "https://" + value[7:]
        else:
            return None
    if not value.startswith("https://") or len(value) > 2000:
        return None
    host = value[8:].split("/", 1)[0].split(":", 1)[0].lower()
    if not host or (allowed_hosts and not any(host == suffix or host.endswith("." + suffix) for suffix in allowed_hosts)):
        return None
    return value


def _money(value) -> tuple[float | None, str | None]:
    if isinstance(value, dict):
        currency = value.get("currency") or value.get("currencyCode")
        amount = value.get("value") or value.get("amount")
        try:
            return (float(amount), currency) if amount is not None else (None, currency)
        except (TypeError, ValueError):
            return None, currency
    try:
        return (float(value), None) if value is not None else (None, None)
    except (TypeError, ValueError):
        return None, None


def _product_key(name: str, brand: str | None) -> str:
    normalized = re.sub(r"[^a-z0-9]+", " ", f"{brand or ''} {name}".casefold()).strip()
    return hashlib.sha256(normalized.encode()).hexdigest()[:20]


def normalize_product(*, provider: str, provider_id, name, brand=None, category=None, description=None, image_url=None, price=None, currency=None, rating=None, rating_count=None, url=None, availability=None) -> dict | None:
    if not isinstance(name, str) or not name.strip() or not provider_id:
        return None
    numeric_price = None
    if price is not None:
        try:
            numeric_price = float(price)
            if numeric_price < 0:
                numeric_price = None
        except (TypeError, ValueError):
            numeric_price = None
    numeric_rating = None
    try:
        if rating is not None:
            numeric_rating = float(rating)
            if not 0 <= numeric_rating <= 5:
                numeric_rating = None
    except (TypeError, ValueError):
        pass
    try:
        numeric_count = max(0, int(rating_count)) if rating_count is not None else None
    except (TypeError, ValueError):
        numeric_count = None
    image = _https_url(image_url, _IMAGE_HOSTS)
    product_url = _https_url(url, (*_AMAZON_MARKETPLACES, "amazon.com", "amazon.ca", "amazon.com.mx", "amazon.com.br", "amazon.co.uk", "amazon.de", "amazon.fr", "amazon.it", "amazon.es", "amazon.nl", "amazon.be", "amazon.in", "amazon.co.jp", "amazon.sg", "amazon.com.au", "ebay.com", "ebay.co.uk", "ebay.de", "ebay.com.au", "ebay.ca", "ebay.in", "flipkart.com", "myshopify.com"))
    return {"id": f"{provider}:{provider_id}", "provider_id": str(provider_id), "name": name.strip()[:300], "brand": brand.strip()[:120] if isinstance(brand, str) and brand.strip() else None, "category": category.strip()[:160] if isinstance(category, str) and category.strip() else None, "description": description.strip()[:4000] if isinstance(description, str) and description.strip() else None, "image_url": image, "price": numeric_price, "currency": currency, "rating": numeric_rating, "rating_count": numeric_count, "seller_url": product_url, "availability": str(availability)[:100] if availability is not None else None, "marketplace": provider, "source_type": "external_marketplace", "duplicate_group_id": _product_key(name, brand), "data_label": "Provider listing; values reflect provider response."}


@dataclass(frozen=True)
class ProviderStatus:
    provider: str
    configured: bool
    status: str
    detail: str

    def public(self) -> dict:
        return {"provider": self.provider, "configured": self.configured, "status": self.status, "detail": self.detail}


class MarketplaceAdapter:
    provider = "Marketplace"

    def __init__(self, requester=_http_json):
        self.requester = requester

    @property
    def configured(self) -> bool:
        raise NotImplementedError

    def status(self) -> ProviderStatus:
        return ProviderStatus(self.provider, self.configured, "configured_not_verified" if self.configured else "credentials_missing", "Credentials detected; provider access is not verified." if self.configured else "Set the documented backend environment variables to enable this provider.")

    def request(self, *args, **kwargs):
        """Retry one transient server failure; never retry provider 429 responses."""
        for attempt in range(2):
            try:
                return self.requester(*args, **kwargs)
            except ProviderError as error:
                if attempt == 0 and error.status_code is not None and error.status_code >= 500:
                    time.sleep(0.1)
                    continue
                raise

    def search(self, query: str) -> list[dict]:
        raise NotImplementedError


class AmazonCreatorsAdapter(MarketplaceAdapter):
    provider = "Amazon"

    def __init__(self, client_id="", client_secret="", version="", partner_tag="", marketplace="", requester=_http_json):
        super().__init__(requester)
        self.client_id, self.client_secret = client_id.strip(), client_secret.strip()
        self.version, self.partner_tag, self.marketplace = version.strip(), partner_tag.strip(), marketplace.strip().lower()
        self._token = None
        self._token_expiry = 0.0
        self._token_lock = threading.Lock()

    @property
    def configured(self):
        return bool(self.client_id and self.client_secret and self.version in _AMAZON_TOKEN_ENDPOINTS and self.partner_tag and self.marketplace in _AMAZON_MARKETPLACES)

    def _access_token(self):
        with self._token_lock:
            if self._token and time.monotonic() < self._token_expiry - 30:
                return self._token
            payload = {"grant_type": "client_credentials", "client_id": self.client_id, "client_secret": self.client_secret, "scope": "creatorsapi::default"}
            body = self.request(_AMAZON_TOKEN_ENDPOINTS[self.version], "POST", {"Content-Type": "application/json"}, payload)
            token, expires = body.get("access_token"), body.get("expires_in", 3600)
            if not isinstance(token, str) or not token or not isinstance(expires, (int, float)):
                raise ProviderError("invalid_token_response")
            self._token, self._token_expiry = token, time.monotonic() + min(float(expires), 3600)
            return token

    def search(self, query):
        if not self.configured:
            return []
        payload = {"keywords": query, "searchIndex": "All", "itemCount": PAGE_SIZE, "partnerTag": self.partner_tag, "marketplace": self.marketplace, "resources": ["images.primary.large", "itemInfo.title", "itemInfo.byLineInfo", "offersV2.listings.price", "offersV2.listings.availability"]}
        url = "https://creatorsapi.amazon/catalog/v1/searchItems"
        headers = {"Content-Type": "application/json", "x-marketplace": self.marketplace}
        items = []
        for page in range(1, MAX_PROVIDER_PAGES + 1):
            page_payload = {**payload, "itemPage": page}
            try:
                body = self.request(url, "POST", {**headers, "Authorization": f"Bearer {self._access_token()}"}, page_payload)
            except ProviderError as error:
                if error.status_code != 401:
                    raise
                with self._token_lock:
                    self._token, self._token_expiry = None, 0
                body = self.request(url, "POST", {**headers, "Authorization": f"Bearer {self._access_token()}"}, page_payload)
            page_items = (body.get("searchResult") or {}).get("items") or []
            items.extend(page_items)
            if len(page_items) < PAGE_SIZE:
                break
        result = []
        for item in items:
            item_info = item.get("itemInfo") or {}
            brand_info = ((item_info.get("byLineInfo") or {}).get("brand") or {}).get("displayValue")
            images = item.get("images") or {}
            primary = images.get("primary") or {}
            listing = ((item.get("offersV2") or {}).get("listings") or [{}])[0]
            price_node = listing.get("price") or {}
            money = price_node.get("money") or {}
            availability = (listing.get("availability") or {}).get("type")
            normalized = normalize_product(provider=self.provider, provider_id=item.get("asin"), name=((item_info.get("title") or {}).get("displayValue")), brand=brand_info, image_url=(primary.get("large") or {}).get("url"), price=money.get("amount"), currency=money.get("currency"), url=item.get("detailPageURL"), availability=availability)
            if normalized:
                result.append(normalized)
        return result


class FlipkartAffiliateAdapter(MarketplaceAdapter):
    provider = "Flipkart"

    def __init__(self, affiliate_id="", affiliate_token="", requester=_http_json):
        super().__init__(requester)
        self.affiliate_id, self.affiliate_token = affiliate_id.strip(), affiliate_token.strip()
        self._feature_cache = {}

    @property
    def configured(self):
        return bool(self.affiliate_id and self.affiliate_token)

    def search(self, query):
        if not self.configured:
            return []
        url = "https://affiliate-api.flipkart.net/affiliate/1.0/search.json?" + urlencode({"query": query, "resultCount": 10})
        return self._normalize_page(self.request(url, headers=self._headers()))

    def product_details(self, product_id: str) -> list[dict]:
        if not self.configured:
            return []
        url = "https://affiliate-api.flipkart.net/affiliate/1.0/product.json?" + urlencode({"id": product_id})
        body = self._cached_json(f"product:{product_id}", url)
        if body.get("productBaseInfoV1") or body.get("productBaseInfo"):
            body = {"productInfoList": [body]}
        return self._normalize_page(body)

    def _normalize_page(self, body, fallback_category=None):
        result = []
        for record in body.get("productInfoList") or []:
            product = record.get("productBaseInfoV1") or record.get("productBaseInfo") or {}
            attributes = product.get("productAttributes") or product
            identifier = product.get("productIdentifier") or {}
            prices = (attributes.get("flipkartSpecialPrice") or attributes.get("sellingPrice")
                      or attributes.get("flipkartSellingPrice") or attributes.get("maximumRetailPrice") or {})
            images = attributes.get("imageUrls") or {}
            paths = (identifier.get("categoryPaths") or attributes.get("categoryPaths") or {}).get("categoryPath") or []
            leaf = paths[-1] if paths else None
            if isinstance(leaf, list):
                leaf = leaf[-1] if leaf else None
            category = leaf.get("title") if isinstance(leaf, dict) else fallback_category
            normalized = normalize_product(
                provider=self.provider,
                provider_id=product.get("productId") or identifier.get("productId"),
                name=attributes.get("title") or product.get("title"),
                brand=attributes.get("productBrand") or product.get("productBrand"),
                category=category,
                description=attributes.get("productDescription") or product.get("productDescription"),
                image_url=images.get("800x800") or images.get("400x400") or images.get("200x200") or attributes.get("imageUrl"),
                price=prices.get("amount") if isinstance(prices, dict) else prices,
                currency=prices.get("currency") if isinstance(prices, dict) else "INR",
                url=attributes.get("productUrl") or product.get("productUrl"),
                availability=attributes.get("inStock") if "inStock" in attributes else product.get("inStock"),
            )
            if normalized:
                # Flipkart product URLs often carry the affiliate ID as an
                # `affid` query parameter. Keep credentials out of API results.
                parts = urlsplit(normalized.get("seller_url") or "")
                if parts.query:
                    safe_query = urlencode([(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
                                            if key.casefold() != "affid"])
                    normalized["seller_url"] = urlunsplit((parts.scheme, parts.netloc, parts.path, safe_query, parts.fragment))
                result.append(normalized)
        return result

    def _headers(self):
        return {"Fk-Affiliate-Id": self.affiliate_id, "Fk-Affiliate-Token": self.affiliate_token, "Accept": "application/json"}

    def _cached_json(self, key, url):
        cached = self._feature_cache.get(key)
        now = time.monotonic()
        if cached and cached[0] > now:
            return cached[1]
        body = self.request(url, headers=self._headers())
        self._feature_cache[key] = (now + 180, body)
        return body

    def feed_categories(self):
        if not self.configured:
            return []
        body = self._cached_json("categories", f"https://affiliate-api.flipkart.net/affiliate/api/{self.affiliate_id}.json")
        listings = body.get("apiListings") or (body.get("apiGroups") or {}).get("affiliate", {}).get("apiListings") or {}
        categories = []
        def walk(node):
            if isinstance(node, dict):
                name = node.get("resourceName") or node.get("name") or node.get("title")
                variants = node.get("availableVariants") or {}
                selected = variants.get("v1.1.0") or variants.get("v0.1.0") or {}
                if isinstance(selected, dict):
                    name = name or selected.get("resourceName")
                url = selected.get("get") if isinstance(selected, dict) else selected
                url = url or node.get("url") or node.get("get")
                if isinstance(url, str) and url.startswith("https://affiliate-api.flipkart.net/"):
                    categories.append({"name": str(name or "Category")[:160], "url": url})
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)
        walk(listings)
        seen, result = set(), []
        for row in categories:
            if row["url"] not in seen:
                seen.add(row["url"]); result.append(row)
        return result[:300]

    def feed_products(self, category: str, limit: int = 100):
        if not self.configured:
            return []
        category = category.strip().casefold()
        feed = next((row for row in self.feed_categories() if row["name"].casefold() == category), None)
        if feed is None:
            raise ProviderError("category_not_found")
        result, next_url = [], feed["url"]
        for _ in range(MAX_PROVIDER_PAGES):
            if not next_url.startswith("https://affiliate-api.flipkart.net/"):
                raise ProviderError("invalid_feed_url")
            page = self._cached_json(f"feed:{category}:{next_url}", next_url)
            result.extend(self._normalize_page(page, feed["name"]))
            if len(result) >= limit:
                return result[:limit]
            next_url = page.get("nextUrl") or ""
            if not next_url:
                break
        return result[:limit]

    def offers(self, deals_today: bool = False):
        if not self.configured:
            return []
        key = "dotd" if deals_today else "offers"
        endpoint = "dotd" if deals_today else "all"
        body = self._cached_json(key, f"https://affiliate-api.flipkart.net/affiliate/offers/v1/{endpoint}/json")
        rows = body.get("dotdList" if deals_today else "allOffersList") or []
        offers = []
        for row in rows[:500]:
            images = row.get("imageUrls") or []
            image = next((item.get("url") for resolution in ("default", "high", "mid", "low") for item in images if item.get("resolutionType") == resolution), None)
            offers.append({"title": str(row.get("title") or "Offer title unavailable")[:300], "description": str(row.get("description") or "")[:2000], "category": row.get("category"), "url": _https_url(row.get("url"), ("flipkart.com", "dl.flipkart.com")), "image_url": _https_url(image, _IMAGE_HOSTS), "availability": row.get("availability"), "start_time": row.get("startTime"), "end_time": row.get("endTime")})
        return offers


class EbayBrowseAdapter(MarketplaceAdapter):
    provider = "eBay"

    def __init__(self, client_id="", client_secret="", marketplace_id="EBAY_US", sandbox=False, requester=_http_json):
        super().__init__(requester)
        self.client_id, self.client_secret = client_id.strip(), client_secret.strip()
        self.marketplace_id = marketplace_id.strip().upper()
        self.sandbox = bool(sandbox)
        self._token, self._token_expiry = None, 0.0
        self._token_lock = threading.Lock()

    @property
    def configured(self):
        return bool(self.client_id and self.client_secret and self.marketplace_id in _SAFE_MARKETPLACES)

    def _access_token(self):
        with self._token_lock:
            if self._token and time.monotonic() < self._token_expiry - 30:
                return self._token
            host = "https://api.sandbox.ebay.com" if self.sandbox else "https://api.ebay.com"
            basic = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode()
            body = self.request(f"{host}/identity/v1/oauth2/token", "POST", {"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"}, {"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"})
            token, expires = body.get("access_token"), body.get("expires_in", 7200)
            if not isinstance(token, str) or not token or not isinstance(expires, (int, float)):
                raise ProviderError("invalid_token_response")
            self._token, self._token_expiry = token, time.monotonic() + float(expires)
            return token

    def search(self, query):
        if not self.configured:
            return []
        host = "https://api.sandbox.ebay.com" if self.sandbox else "https://api.ebay.com"
        headers = {"X-EBAY-C-MARKETPLACE-ID": self.marketplace_id, "Accept": "application/json"}
        items = []
        for page in range(MAX_PROVIDER_PAGES):
            params = {"q": query, "limit": PAGE_SIZE, "offset": page * PAGE_SIZE}
            url = f"{host}/buy/browse/v1/item_summary/search?{urlencode(params)}"
            try:
                body = self.request(url, headers={**headers, "Authorization": f"Bearer {self._access_token()}"})
            except ProviderError as error:
                if error.status_code != 401:
                    raise
                with self._token_lock:
                    self._token, self._token_expiry = None, 0
                body = self.request(url, headers={**headers, "Authorization": f"Bearer {self._access_token()}"})
            page_items = body.get("itemSummaries") or []
            items.extend(page_items)
            if len(page_items) < PAGE_SIZE:
                break
        result = []
        for item in items:
            localized = item.get("localizedAspects") or []
            brand = next((aspect.get("value") for aspect in localized if str(aspect.get("name", "")).casefold() == "brand"), None)
            price = item.get("price") or {}
            category_path = item.get("categories") or []
            category = category_path[-1].get("categoryName") if category_path else None
            normalized = normalize_product(provider=self.provider, provider_id=item.get("itemId"), name=item.get("title"), brand=brand, category=category, image_url=(item.get("image") or {}).get("imageUrl"), price=price.get("value"), currency=price.get("currency"), rating=(item.get("averageRating") or {}).get("averageRating"), rating_count=item.get("ratingCount"), url=item.get("itemWebUrl"), availability=item.get("buyingOptions"))
            if normalized:
                result.append(normalized)
        return result


class ShopifyStorefrontAdapter(MarketplaceAdapter):
    provider = "Shopify"

    def __init__(self, store_domain="", storefront_token="", api_version="2026-04", requester=_http_json):
        super().__init__(requester)
        self.store_domain, self.storefront_token, self.api_version = store_domain.strip().lower(), storefront_token.strip(), api_version.strip()

    @property
    def configured(self):
        return bool(re.fullmatch(r"[a-z0-9][a-z0-9-]*\.myshopify\.com", self.store_domain) and self.storefront_token and re.fullmatch(r"20\d\d-\d\d", self.api_version))

    def search(self, query):
        if not self.configured:
            return []
        url = f"https://{self.store_domain}/api/{self.api_version}/graphql.json"
        gql = "query PublicProducts($query: String!, $first: Int!, $after: String) { products(first: $first, after: $after, query: $query) { edges { cursor node { id title vendor productType onlineStoreUrl availableForSale featuredImage { url } priceRange { minVariantPrice { amount currencyCode } } } } pageInfo { hasNextPage endCursor } } }"
        edges = []
        after = None
        for _ in range(MAX_PROVIDER_PAGES):
            body = self.request(url, "POST", {"Content-Type": "application/json", "X-Shopify-Storefront-Access-Token": self.storefront_token}, {"query": gql, "variables": {"query": query, "first": SEARCH_LIMIT, "after": after}})
            if body.get("errors"):
                raise ProviderError("provider_query_rejected")
            products_page = ((body.get("data") or {}).get("products") or {})
            page_edges = products_page.get("edges") or []
            edges.extend(page_edges)
            page_info = products_page.get("pageInfo") or {}
            next_cursor = page_info.get("endCursor")
            if not page_info.get("hasNextPage") or not next_cursor or not page_edges:
                break
            after = next_cursor
        result = []
        for edge in edges:
            product = edge.get("node") or {}
            image = product.get("featuredImage") or {}
            price = (((product.get("priceRange") or {}).get("minVariantPrice")) or {})
            normalized = normalize_product(provider=self.provider, provider_id=product.get("id"), name=product.get("title"), brand=product.get("vendor"), category=product.get("productType"), image_url=image.get("url"), price=price.get("amount"), currency=price.get("currencyCode"), url=product.get("onlineStoreUrl"), availability=product.get("availableForSale"))
            if normalized:
                normalized["marketplace"] = f"Shopify · {self.store_domain}"
                normalized["seller_url"] = _https_url(product.get("onlineStoreUrl"), (self.store_domain,))
                result.append(normalized)
        return result


class ConnectedShopifyAdapter(MarketplaceAdapter):
    """Configured Storefront provider plus verified, tenant-stored OAuth shops."""

    provider = "Shopify"

    def __init__(self, static_adapter: ShopifyStorefrontAdapter, oauth_service, requester=_http_json):
        super().__init__(requester)
        self.static_adapter = static_adapter
        self.oauth_service = oauth_service

    @property
    def configured(self):
        return self.static_adapter.configured or self.oauth_service.has_connected_stores()

    def status(self):
        if self.oauth_service.has_connected_stores():
            return ProviderStatus(self.provider, True, "verified", "At least one authorized Shopify shop passed connection verification.")
        return self.static_adapter.status()

    def search(self, query):
        results = []
        if self.static_adapter.configured:
            results.extend(self.static_adapter.search(query))
        try:
            credentials = self.oauth_service.storefront_credentials()
        except Exception as error:
            # OAuth service errors intentionally carry safe codes, never token values.
            raise ProviderError("shopify_credentials_unavailable") from error
        for domain, token in credentials:
            results.extend(ShopifyStorefrontAdapter(
                domain, token, self.static_adapter.api_version, requester=self.requester,
            ).search(query))
        return results


class MarketplaceSearchService:
    """Configured providers, bounded parallel calls, in-process TTL cache, dedup metadata."""

    def __init__(self, adapters: list[MarketplaceAdapter], ttl_seconds: int = 180, timeout_seconds: int = TIMEOUT_SECONDS * (MAX_PROVIDER_PAGES + 1) * 2 + 1):
        self.adapters, self.ttl_seconds, self.timeout_seconds = adapters, ttl_seconds, timeout_seconds
        self._last_status: dict[str, dict] = {}
        self._status_lock = threading.Lock()

    def statuses(self) -> list[dict]:
        with self._status_lock:
            return [dict(self._last_status.get(adapter.provider) or adapter.status().public()) for adapter in self.adapters]

    def _cached_search(self, adapter, query):
        cache_key = f"{adapter.provider}:{query.casefold().strip()}"
        now = time.monotonic()
        with _cache_lock:
            cached = _cache.get(cache_key)
            if cached and cached[0] > now:
                return cached[1], "cached"
        products = adapter.search(query)
        fetched_at = datetime.now(timezone.utc).isoformat()
        for product in products:
            product["source_fetched_at"] = fetched_at
        with _cache_lock:
            _cache[cache_key] = (time.monotonic() + self.ttl_seconds, products, fetched_at)
        return products, "ok"

    def search(self, query: str, provider_filter: str | None = None) -> tuple[list[dict], list[dict]]:
        configured = [adapter for adapter in self.adapters if adapter.configured and (not provider_filter or adapter.provider.casefold() == provider_filter.casefold())]
        if not query.strip() or not configured:
            return [], self.statuses()
        results, runtime = [], []
        with ThreadPoolExecutor(max_workers=min(4, len(configured))) as pool:
            futures = {pool.submit(self._cached_search, adapter, query): adapter for adapter in configured}
            try:
                completed = as_completed(futures, timeout=self.timeout_seconds)
                for future in completed:
                    adapter = futures[future]
                    try:
                        products, state = future.result(timeout=0)
                        results.extend(dict(product) for product in products)
                        runtime.append({"provider": adapter.provider, "configured": True, "status": state, "detail": f"{len(products)} provider listings returned."})
                    except ProviderError as error:
                        if error.status_code == 429:
                            status, detail = "rate_limited", "Provider rate limit reached; retry later."
                        elif error.status_code in {401, 403}:
                            status, detail = "invalid_credentials", "Provider rejected credentials or required access."
                        else:
                            status, detail = "provider_error", "Provider search failed; response details were withheld."
                        runtime.append({"provider": adapter.provider, "configured": True, "status": status, "detail": detail})
                    except Exception:
                        runtime.append({"provider": adapter.provider, "configured": True, "status": "provider_error", "detail": "Provider search failed; response details were withheld."})
            except FutureTimeoutError:
                completed_providers = {row["provider"] for row in runtime}
                for future, adapter in futures.items():
                    if adapter.provider not in completed_providers:
                        future.cancel()
                        runtime.append({"provider": adapter.provider, "configured": True, "status": "provider_error", "detail": "Provider search timed out; response details were withheld."})
        runtime_by_name = {row["provider"]: row for row in runtime}
        statuses = [runtime_by_name.get(row["provider"], row) for row in self.statuses()]
        with self._status_lock:
            for status in statuses:
                if status["configured"]:
                    self._last_status[status["provider"]] = dict(status)
        # Detect duplicates without deleting any provider's offer or seller link.
        unique_results = []
        seen_provider_ids = set()
        for product in results:
            identity = (product.get("marketplace"), product.get("provider_id"))
            if identity in seen_provider_ids:
                continue
            seen_provider_ids.add(identity)
            unique_results.append(product)
        results = unique_results
        groups = {}
        for product in results:
            groups.setdefault(product["duplicate_group_id"], []).append(product["id"])
        for product in results:
            ids = groups[product["duplicate_group_id"]]
            product["duplicate_count"] = len(ids)
            product["duplicate_group_id"] = f"cross-marketplace-{product['duplicate_group_id']}"
        return results, statuses


def configured_marketplace_service(settings, shopify_oauth_service=None) -> MarketplaceSearchService:
    """Build providers only from explicit server environment configuration."""
    return MarketplaceSearchService([
        AmazonCreatorsAdapter(
            settings.amazon_creators_client_id, settings.amazon_creators_client_secret,
            settings.amazon_creators_version, settings.amazon_partner_tag, settings.amazon_marketplace,
        ),
        FlipkartAffiliateAdapter(settings.flipkart_affiliate_id, settings.flipkart_affiliate_token),
        EbayBrowseAdapter(settings.ebay_client_id, settings.ebay_client_secret, settings.ebay_marketplace_id, settings.ebay_sandbox),
        ConnectedShopifyAdapter(
            ShopifyStorefrontAdapter(settings.shopify_store_domain, settings.shopify_storefront_token, settings.shopify_api_version),
            shopify_oauth_service,
        ) if shopify_oauth_service else ShopifyStorefrontAdapter(settings.shopify_store_domain, settings.shopify_storefront_token, settings.shopify_api_version),
    ])

