"""FastAPI routes for the local sample shop."""

import json
import html
import csv
import ipaddress
import hmac
import hashlib
import logging
import secrets
import urllib.parse
import random
from io import StringIO
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from app.auth import AuthError, AuthService
from app.campaign_safety import SharedCampaignFrequencyCap
from app.campaigns import CAMPAIGNS, EmailCampaignManager
from app.config import PROJECT_ROOT_ENV_FILE, settings
from app.data_store import data_store
from app.recommendations import evaluate_recommendations, frequently_bought_together, recommend_products
from app.analytics import SEGMENT_GUIDANCE, build_rfm, dashboard_summary, overview_summary, segment_summary
from app.security import SlidingWindowRateLimiter
from app.shared_rate_limit import SharedDatabaseRateLimiter
from app.scheduler import SharedCampaignScheduler
from app.secure_links import InvalidSignedLink, sign_link, verify_link
from app.csv_imports import CsvImportError, import_csv
from app.tenancy import current_scope, reset_scope, set_scope
from app.models import CampaignDeliveryResolution
from app.marketplaces import ProviderError, configured_marketplace_service
from app.local_ai import OllamaClient
from app.smtp_delivery import SMTPDeliveryUnknown, send_message as send_smtp_message, send_test_message, smtp_status, test_connection as test_smtp_connection
from app.shopify_oauth import ShopifyOAuthError, ShopifyOAuthService

logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO), format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("streetlane.api")
rate_limiter = (
    SharedDatabaseRateLimiter(data_store.sessions)
    if settings.data_backend.lower() == "postgres" and hasattr(data_store, "sessions")
    else SlidingWindowRateLimiter()
)
campaign_frequency_cap = (
    SharedCampaignFrequencyCap(
        data_store.sessions,
        settings.campaign_frequency_cap_count,
        settings.campaign_frequency_cap_hours * 3600,
    )
    if settings.data_backend.lower() == "postgres" and hasattr(data_store, "sessions")
    else None
)
campaign_manager = EmailCampaignManager(settings, data_store, campaign_frequency_cap)
auth_service = AuthService(data_store, settings.jwt_secret_key, settings.jwt_access_token_minutes)
campaign_scheduler = BackgroundScheduler(timezone=timezone.utc)
shared_campaign_scheduler: SharedCampaignScheduler | None = None
shopify_oauth_service = ShopifyOAuthService(settings, data_store)
marketplace_service = configured_marketplace_service(settings, shopify_oauth_service)
ollama_client = OllamaClient(settings.ollama_base_url, settings.ollama_model)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.validate_production()
    if settings.data_backend.lower() == "postgres" and not data_store.schema_ready():
        raise RuntimeError("The PostgreSQL schema is not at the current Alembic head.")
    auth_service.initialize_admin(settings.admin_email, settings.admin_password)
    if settings.data_backend.lower() == "postgres" and hasattr(data_store, "sessions"):
        get_shared_campaign_scheduler().start()
    else:
        campaign_scheduler.remove_all_jobs()
        tenants = data_store.read_collection("tenants")
        if tenants:
            for tenant in tenants:
                schedule_tenant_campaigns(str(tenant["id"]))
        else:
            schedule_tenant_campaigns(None)
        campaign_scheduler.start()
    try:
        yield
    finally:
        if campaign_scheduler.running:
            campaign_scheduler.shutdown(wait=False)
        if shared_campaign_scheduler:
            shared_campaign_scheduler.shutdown()


app = FastAPI(title="AI E-Commerce Personalisation API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, error: Exception) -> JSONResponse:
    # Log only the error class and route path; never serialize request headers, bodies, or secrets.
    path = request.url.path
    if path.startswith("/api/campaign-tracking/open/"):
        path = "/api/campaign-tracking/open/{signed-token}"
    elif path.startswith("/api/campaign-tracking/click/"):
        path = "/api/campaign-tracking/click/{signed-token}"
    logger.error("Unhandled API error type=%s path=%s", type(error).__name__, path)
    return JSONResponse(status_code=500, content={"detail": "An internal server error occurred."})

SAMPLE_DIR = Path(__file__).resolve().parents[1] / "sample_data"


def sample_rows(name: str) -> list[dict]:
    with (SAMPLE_DIR / f"{name}.json").open(encoding="utf-8") as file:
        return json.load(file)


def get_products() -> list[dict]:
    stored = data_store.read_collection("products")
    return stored if stored or not settings.demo_mode else sample_rows("products")


def get_customers() -> list[dict]:
    if settings.demo_mode:
        return data_store.read_collection("customers") or sample_rows("customers")
    return [
        {key: user.get(key) for key in ("id", "name", "email", "city", "interests", "created_at", "is_inactive", "last_active_at")}
        for user in data_store.read_collection("users") if user.get("role") == "customer"
    ]






class ManualTestEmailRequest(BaseModel):
    recipient: str


class SmtpTestRequest(BaseModel):
    confirm_send: bool


class CampaignTargetRequest(BaseModel):
    target_type: str = Field(pattern="^(segment|rule)$")
    target_id: str = Field(min_length=1, max_length=100)


class CampaignTargetSendRequest(CampaignTargetRequest):
    confirm_send: bool
    confirmation_text: str = Field(min_length=4, max_length=20)


class DemoSearchRequest(BaseModel):
    shopper_id: str = Field(min_length=1, max_length=80)
    query: str = Field(min_length=1, max_length=160)
    product_ids: list[str] = Field(default_factory=list, max_length=10)


class CampaignDraftRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    subject: str = Field(min_length=2, max_length=200)
    content: str = Field(min_length=1, max_length=5000)
    audience_segment: str = Field(default="all", min_length=1, max_length=80)
    audience_source: str = Field(default="workspace", pattern="^(workspace|synthetic_demo)$")
    scheduled_at: str | None = Field(default=None, max_length=80)


class CampaignDraftSendRequest(BaseModel):
    confirm_send: bool
    confirmation_text: str = Field(min_length=4, max_length=20)


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)
    name: str = Field(min_length=1, max_length=160)
    marketing_consent: bool = False


class AccountUpdateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    interests: list[str] = Field(default_factory=list, max_length=30)
    marketing_consent: bool = False


class AccountActivityRequest(BaseModel):
    event_type: str = Field(pattern="^(view|search|wishlist_add|wishlist_remove)$")
    product_id: str | None = Field(default=None, min_length=1, max_length=160)
    query: str | None = Field(default=None, max_length=160)


class AdminUserUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    interests: list[str] | None = Field(default=None, max_length=30)


class AdminUserStatusRequest(BaseModel):
    active: bool


class OllamaModelRequest(BaseModel):
    model: str = Field(min_length=1, max_length=160)


class AiDiscoveryRequest(BaseModel):
    query: str = Field(min_length=2, max_length=200)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class TenantRegisterRequest(RegisterRequest):
    business_name: str = Field(min_length=1, max_length=160)


class ShopRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    platform: str = Field(default="custom", min_length=1, max_length=80)
    base_url: str = Field(default="", max_length=500)


class ShopUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    platform: str | None = Field(default=None, min_length=1, max_length=80)
    base_url: str | None = Field(default=None, max_length=500)
    status: str | None = Field(default=None, pattern="^(pending_verification|paused|disconnected)$")


class ShopifyInstallRequest(BaseModel):
    shop_domain: str = Field(min_length=1, max_length=255)


class ShopifyDisconnectRequest(BaseModel):
    confirm_uninstall: bool = False


class DemoShopRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    platform: str = Field(default="custom", min_length=1, max_length=80)
    base_url: str = Field(default="", max_length=500)


class DemoShopUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    platform: str | None = Field(default=None, min_length=1, max_length=80)
    base_url: str | None = Field(default=None, max_length=500)
    status: str | None = Field(default=None, pattern="^registered$")


class IntegrationProductRequest(BaseModel):
    product_id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=240)
    category: str = Field(default="", max_length=120)
    price: float = Field(ge=0)
    stock: int = Field(default=0, ge=0, le=1_000_000)
    image_url: str = Field(default="", max_length=1000)
    tags: list[str] = Field(default_factory=list, max_length=50)
    active: bool = True








class StockUpdateRequest(BaseModel):
    stock: int = Field(ge=0, le=1_000_000)


class OrderStatusRequest(BaseModel):
    status: str = Field(pattern="^(pending|confirmed|processing|shipped|delivered|cancelled|demo_complete)$")


class CampaignEnabledRequest(BaseModel):
    enabled: bool




class IntegrationCustomerRequest(BaseModel):
    customer_id: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=320)
    name: str = Field(min_length=1, max_length=160)
    city: str = Field(default="", max_length=120)
    interests: list[str] = Field(default_factory=list, max_length=30)
    marketing_consent: bool | None = None


class PasswordResetCompleteRequest(BaseModel):
    token: str = Field(min_length=20, max_length=4096)
    new_password: str = Field(min_length=12, max_length=256)


class EmailVerificationCompleteRequest(BaseModel):
    token: str = Field(min_length=20, max_length=4096)


class AccountTokenRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)


class ConsentRequest(BaseModel):
    customer_id: str = Field(min_length=1, max_length=80)
    consented: bool
    source: str = Field(default="shop_api", min_length=1, max_length=100)


class IntegrationEventRequest(BaseModel):
    event_id: str = Field(min_length=1, max_length=100)
    customer_id: str = Field(min_length=1, max_length=80)
    event_type: str = Field(pattern="^(view|product_view|click|product_click|add_to_cart|wishlist_add|purchase|cart_abandonment|price_change|restock)$")
    product_id: str = Field(min_length=1, max_length=80)
    occurred_at: datetime | None = None
    order_id: str | None = Field(default=None, max_length=100)
    quantity: int = Field(default=1, ge=1, le=10000)
    amount: float | None = Field(default=None, ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    campaign_id: str | None = Field(default=None, max_length=100)


class CampaignTrackingRequest(BaseModel):
    event_id: str = Field(min_length=1, max_length=100)
    customer_id: str = Field(min_length=1, max_length=80)
    campaign_id: str = Field(min_length=1, max_length=100)
    event_type: str = Field(pattern="^(open|click)$")
    occurred_at: datetime | None = None


class DeliveryResolutionRequest(BaseModel):
    state: str = Field(pattern="^(confirmed_delivered|confirmed_not_delivered|unresolved)$")
    note: str = Field(min_length=3, max_length=500)
    confirm_no_delivery: bool = False


def record_recommendation_generation(customer_id: str, product_ids: list[str]) -> None:
    rows = data_store.read_collection("recommendation_requests")
    scope = current_scope()
    rows.append({
        "id": f"recommendation-{uuid4().hex}", "customer_id": customer_id,
        "product_ids": product_ids, "tenant_id": scope.tenant_id if scope else None,
        "shop_id": scope.shop_id if scope else None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    data_store.write_collection("recommendation_requests", rows)


def require_shop_api_key(request: Request, x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    if x_api_key:
        digest = hashlib.sha256(x_api_key.encode()).hexdigest()
        record = next((row for row in data_store.read_collection("shop_api_keys") if hmac.compare_digest(str(row.get("key_hash", "")), digest) and not row.get("revoked_at")), None)
        if record:
            shop = next((row for row in data_store.read_collection("shops") if row.get("id") == record.get("shop_id")), None)
            if (
                not shop
                or shop.get("status") not in {"connected", "pending_verification"}
                or str(shop.get("tenant_id") or "") != str(record.get("tenant_id") or "")
            ):
                raise HTTPException(status_code=401, detail="A valid shop API key is required.")
            if shop.get("status") != "connected" or not shop.get("verified_at"):
                shop["status"] = "connected"
                shop["verified_at"] = datetime.now(timezone.utc).isoformat()
                shops = data_store.read_collection("shops")
                for index, row in enumerate(shops):
                    if row.get("id") == shop.get("id"):
                        shops[index] = shop
                        break
                data_store.write_collection("shops", shops)
            shop_id = str(record.get("shop_id") or "")
            tenant_id = str(record.get("tenant_id") or "unknown")
            allowed, retry_after = rate_limiter.check(f"integration:{tenant_id}:{shop_id}", 240, 60)
            if not allowed:
                raise HTTPException(status_code=429, detail="Shop integration rate limit exceeded.", headers={"Retry-After": str(retry_after)})
            return
        # Keep the former single key only for non-production local compatibility.
        if settings.app_env.lower() != "production" and settings.shop_api_key and hmac.compare_digest(x_api_key, settings.shop_api_key):
            return
    if not x_api_key:
        raise HTTPException(status_code=401, detail="A valid shop API key is required.")
    if not settings.shop_api_key and not data_store.read_collection("shop_api_keys"):
        raise HTTPException(status_code=503, detail="Shop integration API is not configured.")
    else:
        raise HTTPException(status_code=401, detail="A valid shop API key is required.")


@app.middleware("http")
async def establish_tenant_scope(request: Request, call_next):
    tenant_id = shop_id = None
    api_key = request.headers.get("X-API-Key", "")
    if api_key:
        digest = hashlib.sha256(api_key.encode()).hexdigest()
        record = next((row for row in data_store.read_collection("shop_api_keys") if hmac.compare_digest(str(row.get("key_hash", "")), digest) and not row.get("revoked_at")), None)
        if record:
            tenant_id, shop_id = record.get("tenant_id"), record.get("shop_id")
    else:
        authorization = request.headers.get("Authorization", "")
        if authorization.lower().startswith("bearer "):
            try:
                user = AuthService(data_store, settings.jwt_secret_key, settings.jwt_access_token_minutes).authenticate_token(authorization[7:].strip())
                if user.get("role") == "owner":
                    tenant_id = user.get("tenant_id")
            except (AuthError, RuntimeError):
                pass
        # Unauthenticated loopback demo requests get a dedicated tenant namespace.
        # Never let the public local shortcut read legacy/unscoped or owner data.
        if (
            tenant_id is None
            and request.url.path.startswith("/api/admin/")
            and not request.url.path.startswith("/api/admin/demo/")
            and local_admin_access_enabled(request)
        ):
            tenant_id = "local-demo"
            seed_local_demo_workspace()
    scope_token = set_scope(str(tenant_id) if tenant_id else None, str(shop_id) if shop_id else None)
    try:
        return await call_next(request)
    finally:
        reset_scope(scope_token)


def seed_local_demo_workspace() -> None:
    """Materialize synthetic rows in the isolated local-demo tenant namespace."""
    token = set_scope("local-demo")
    try:
        if data_store.read_collection("products") and data_store.read_collection("customers"):
            return
    finally:
        reset_scope(token)

    token = set_scope(None)
    try:
        customers = data_store.read_collection("demo_customers") or sample_rows("customers")
        products = data_store.read_collection("demo_products") or sample_rows("products")
        orders = data_store.read_collection("demo_orders")
        events = data_store.read_collection("demo_events")
    finally:
        reset_scope(token)

    token = set_scope("local-demo")
    try:
        if not data_store.read_collection("customers"):
            data_store.write_collection("customers", customers)
        if not data_store.read_collection("products"):
            data_store.write_collection("products", products)
        if not data_store.read_collection("orders"):
            data_store.write_collection("orders", orders)
        if not data_store.read_collection("events"):
            data_store.write_collection("events", events)
    finally:
        reset_scope(token)


def integration_customer_ids() -> set[str]:
    rows = data_store.read_collection("customers") if settings.demo_mode else data_store.read_collection("users")
    return {str(row.get("id")) for row in rows if row.get("id") and (settings.demo_mode or row.get("role") == "customer")}


def integration_customer_upsert(body: IntegrationCustomerRequest) -> dict:
    collection = "customers" if settings.demo_mode else "users"
    rows = data_store.read_collection(collection)
    row = next((item for item in rows if str(item.get("id")) == body.customer_id), None)
    email = body.email.strip().casefold()
    now = datetime.now(timezone.utc).isoformat()
    if row is None:
        row = {"id": body.customer_id, "created_at": now}
    row.update({"name": body.name.strip(), "email": email, "city": body.city.strip(), "interests": body.interests})
    if not settings.demo_mode:
        row["role"] = "customer"
        row.setdefault("password_hash", None)
    upsert_document = getattr(data_store, "upsert_shop_document", None)
    try:
        if callable(upsert_document):
            upsert_document(collection, row)
        else:
            email_owner = next((item for item in rows if str(item.get("email", "")).casefold() == email and str(item.get("id")) != body.customer_id), None)
            if email_owner:
                raise ValueError("Email is already assigned to another customer.")
            if not any(str(item.get("id")) == body.customer_id for item in rows):
                rows.append(row)
            else:
                rows = [row if str(item.get("id")) == body.customer_id else item for item in rows]
            data_store.write_collection(collection, rows)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail="Atomic shop customer upsert is unavailable.") from error
    return {"id": row["id"], "name": row["name"], "email": row["email"], "created_at": row["created_at"]}


@app.post("/api/integrations/customers", status_code=200, dependencies=[Depends(require_shop_api_key)])
def integration_upsert_customer(body: IntegrationCustomerRequest) -> dict:
    result = integration_customer_upsert(body)
    scope = current_scope()
    if scope:
        if body.marketing_consent is not None:
            set_customer_consent(body.customer_id, body.marketing_consent, "shop_api")
        write_audit("customer.upserted", scope.tenant_id, scope.shop_id, {"customer_id": body.customer_id})
    return result


@app.post("/api/integrations/consent", dependencies=[Depends(require_shop_api_key)])
def integration_set_consent(body: ConsentRequest) -> dict:
    if body.customer_id not in integration_customer_ids():
        raise HTTPException(status_code=404, detail="Customer not found.")
    set_customer_consent(body.customer_id, body.consented, body.source)
    return {"customer_id": body.customer_id, "channel": "email", "consented": body.consented}


@app.post("/api/integrations/products", status_code=200, dependencies=[Depends(require_shop_api_key)])
def integration_upsert_product(body: IntegrationProductRequest) -> dict:
    rows = data_store.read_collection("products")
    product = next((row for row in rows if str(row.get("id")) == body.product_id), None)
    created = product is None
    if product is None:
        product = {"id": body.product_id, "created_at": datetime.now(timezone.utc).isoformat()}
    product.update({"name": body.name.strip(), "category": body.category.strip(), "price": body.price, "stock": body.stock, "image_url": body.image_url.strip(), "tags": body.tags, "active": body.active})
    upsert_document = getattr(data_store, "upsert_shop_document", None)
    if callable(upsert_document):
        try:
            created = upsert_document("products", product)
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail="Atomic shop product upsert is unavailable.") from error
    else:
        if not any(str(row.get("id")) == body.product_id for row in rows):
            rows.append(product)
        else:
            rows = [product if str(row.get("id")) == body.product_id else row for row in rows]
        data_store.write_collection("products", rows)
    scope = __import__("app.tenancy", fromlist=["current_scope"]).current_scope()
    if scope:
        write_audit("product.upserted", scope.tenant_id, scope.shop_id, {"product_id": body.product_id})
    return {"product_id": body.product_id, "accepted": True, "created": created}


@app.post("/api/integrations/events", dependencies=[Depends(require_shop_api_key)])
def integration_receive_event(body: IntegrationEventRequest) -> dict:
    if body.customer_id not in integration_customer_ids():
        raise HTTPException(status_code=404, detail="Customer not found; upsert the customer first.")
    product = next((item for item in get_products() if str(item.get("id")) == body.product_id), None)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")

    event_id = f"shop:{body.event_id}"
    occurred_at = body.occurred_at or datetime.now(timezone.utc)
    if occurred_at.tzinfo is None:
        occurred_at = occurred_at.replace(tzinfo=timezone.utc)
    amount = body.amount
    normalized_type = {"product_view": "view", "product_click": "click"}.get(body.event_type, body.event_type)
    if body.campaign_id and body.campaign_id not in CAMPAIGNS:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    if normalized_type == "price_change":
        if body.amount is None:
            raise HTTPException(status_code=422, detail="Price-change events require amount.")
    if normalized_type == "purchase" and amount is None:
        amount = float(product.get("price", 0)) * body.quantity
    event = {
        "id": event_id,
        "customer_id": body.customer_id,
        "product_id": body.product_id,
        "event_type": normalized_type,
        "timestamp": occurred_at.isoformat(),
        "quantity": body.quantity,
        "amount": amount,
        "order_id": body.order_id,
        "campaign_id": body.campaign_id,
        "source": "shop_api",
    }
    purchase_line = None
    if normalized_type == "purchase" and body.order_id:
        purchase_line = {
            "order_id": body.order_id, "customer_id": body.customer_id,
            "currency": body.currency.upper(), "created_at": occurred_at.isoformat(),
            "purchase_event_id": body.event_id, "product_id": body.product_id,
            "product_name": product.get("name", ""),
            "unit_price": amount / body.quantity, "quantity": body.quantity,
        }
    product_update = None
    if normalized_type == "price_change":
        product_update = {**product, "price": body.amount}
    elif normalized_type == "restock":
        product_update = {**product, "stock": body.quantity}

    insert_event = getattr(data_store, "insert_shop_integration_event", None)
    if callable(insert_event):
        try:
            inserted = insert_event(event, purchase_line, product_update)
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail="Atomic shop event ingestion is unavailable.") from error
    else:
        events = data_store.read_collection("events")
        if any(item.get("id") == event_id for item in events):
            return {"event_id": body.event_id, "accepted": True, "duplicate": True}
        events.append(event)
        data_store.write_collection("events", events)
        inserted = True
        if product_update:
            product_rows = data_store.read_collection("products")
            product_rows = [product_update if str(row.get("id")) == body.product_id else row for row in product_rows]
            if not any(str(row.get("id")) == body.product_id for row in product_rows):
                product_rows.append(product_update)
            data_store.write_collection("products", product_rows)
        if purchase_line:
            orders = data_store.read_collection("orders")
            order = next((item for item in orders if item.get("id") == body.order_id), None)
            if order is None:
                order = {"id": body.order_id, "customer_id": body.customer_id, "status": "demo_complete", "currency": body.currency.upper(), "created_at": occurred_at.isoformat(), "total": 0, "items": []}
                orders.append(order)
            if str(order.get("customer_id")) != body.customer_id:
                raise HTTPException(status_code=409, detail="The order ID is already assigned to another customer.")
            order.setdefault("items", []).append({key: value for key, value in purchase_line.items() if key not in {"order_id", "customer_id", "currency", "created_at"}})
            order["total"] = round(sum(float(item.get("unit_price") or 0) * int(item.get("quantity") or 1) for item in order["items"]), 2)
            data_store.write_collection("orders", orders)
    if not inserted:
        return {"event_id": body.event_id, "accepted": True, "duplicate": True}
    scope = current_scope()
    if scope:
        write_audit(f"event.{normalized_type}", scope.tenant_id, scope.shop_id, {"event_id": body.event_id, "customer_id": body.customer_id, "product_id": body.product_id})
    return {"event_id": body.event_id, "accepted": True, "duplicate": False}


@app.get("/api/integrations/customers/{customer_id}/recommendations", dependencies=[Depends(require_shop_api_key)])
def integration_recommendations(customer_id: str, limit: int = 5) -> dict:
    if limit < 1 or limit > 10:
        raise HTTPException(status_code=422, detail="Limit must be between 1 and 10.")
    if customer_id not in integration_customer_ids():
        raise HTTPException(status_code=404, detail="Customer not found.")
    products = recommend_products(customer_id, get_products(), data_store.read_collection("events"), limit=limit)
    record_recommendation_generation(customer_id, [str(item["id"]) for item in products])
    return {"customer_id": customer_id, "recommendations": [
        {"product_id": item["id"], "name": item.get("name", ""), "price": item.get("price", 0), "reason": item.get("reason", "Popular with shoppers")}
        for item in products
    ]}


@app.post("/api/integrations/campaign-events", dependencies=[Depends(require_shop_api_key)])
def integration_campaign_tracking(body: CampaignTrackingRequest) -> dict:
    if body.campaign_id not in CAMPAIGNS:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    if body.customer_id not in integration_customer_ids():
        raise HTTPException(status_code=404, detail="Customer not found.")
    event_id = f"shop:{body.event_id}"
    rows = data_store.read_collection("events")
    if any(row.get("id") == event_id for row in rows):
        return {"event_id": body.event_id, "accepted": True, "duplicate": True}
    occurred = body.occurred_at or datetime.now(timezone.utc)
    if occurred.tzinfo is None:
        occurred = occurred.replace(tzinfo=timezone.utc)
    rows.append({"id": event_id, "customer_id": body.customer_id, "campaign_id": body.campaign_id, "event_type": f"campaign_{body.event_type}", "timestamp": occurred.isoformat(), "source": "shop_api"})
    data_store.write_collection("events", rows)
    scope = current_scope()
    if scope:
        write_audit(f"campaign.{body.event_type}", scope.tenant_id, scope.shop_id, {"campaign_id": body.campaign_id, "customer_id": body.customer_id})
    return {"event_id": body.event_id, "accepted": True, "duplicate": False}


def record_signed_campaign_event(claims: dict, event_type: str) -> bool:
    tenant_id = str(claims.get("tenant_id") or "")
    shop_id = claims.get("shop_id")
    customer_id = str(claims.get("customer_id") or "")
    campaign_id = str(claims.get("campaign_id") or "")
    event_id = f"signed:{claims.get('jti', '')}"
    valid_campaign = campaign_id in CAMPAIGNS or (campaign_id.startswith("segment:") and campaign_id.partition(":")[2] in SEGMENT_GUIDANCE)
    if not tenant_id or not customer_id or not valid_campaign or event_id == "signed:":
        raise HTTPException(status_code=400, detail="Tracking link is invalid.")
    token = set_scope(tenant_id, str(shop_id) if shop_id else None)
    try:
        customer_found = customer_id in integration_customer_ids() or any(
            str(row.get("id")) == customer_id for row in data_store.read_collection("customers")
        )
        if not customer_found:
            raise HTTPException(status_code=404, detail="Customer not found.")
        events = data_store.read_collection("events")
        if any(row.get("id") == event_id for row in events):
            return False
        events.append({
            "id": event_id, "customer_id": customer_id, "campaign_id": campaign_id,
            "event_type": event_type, "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": "signed_campaign_tracking", "tracking_verified": True,
            "tracking_method": "signed_pixel" if event_type == "campaign_open" else "signed_redirect",
        })
        data_store.write_collection("events", events)
        return True
    finally:
        reset_scope(token)


@app.get("/api/campaign-tracking/open/{token}")
def record_campaign_open(token: str) -> Response:
    try:
        claims = verify_link(settings.jwt_secret_key, token, "campaign-open")
        record_signed_campaign_event(claims, "campaign_open")
    except InvalidSignedLink as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    # Transparent 1x1 GIF; no customer fields are returned to the caller.
    return Response(
        content=bytes.fromhex("47494638396101000100800000000000ffffff21f90401000000002c00000000010001000002024401003b"),
        media_type="image/gif",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"},
    )


@app.get("/api/campaign-tracking/click/{token}")
def record_campaign_click(token: str) -> RedirectResponse:
    try:
        claims = verify_link(settings.jwt_secret_key, token, "campaign-click")
    except InvalidSignedLink as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    destination = str(claims.get("destination") or "")
    parsed = urllib.parse.urlsplit(destination)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password or len(destination) > 2048:
        raise HTTPException(status_code=400, detail="Tracking destination is invalid.")
    record_signed_campaign_event(claims, "campaign_click")
    return RedirectResponse(destination, status_code=302, headers={"Cache-Control": "no-store"})


@app.get("/api/unsubscribe/{token}", response_class=HTMLResponse)
def unsubscribe(token: str) -> str:
    try:
        claims = verify_link(settings.jwt_secret_key, token, "unsubscribe")
    except InvalidSignedLink as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    event_created = record_signed_campaign_event(claims, "campaign_unsubscribe")
    if event_created:
        token_scope = set_scope(str(claims["tenant_id"]), str(claims["shop_id"]) if claims.get("shop_id") else None)
        try:
            set_customer_consent(str(claims["customer_id"]), False, "email_unsubscribe")
        finally:
            reset_scope(token_scope)
    return "<!doctype html><title>Unsubscribed</title><p>You have been unsubscribed from email marketing for this shop.</p>"


@app.get("/api/health")
def health() -> dict[str, str]:
    """Readiness check, including a live database query for PostgreSQL deployments."""
    if settings.data_backend.lower() == "postgres":
        try:
            data_store.ping()
            if not data_store.schema_ready():
                raise RuntimeError("Alembic schema is not initialized.")
        except Exception as error:
            logger.error("Database readiness check failed type=%s", type(error).__name__)
            raise HTTPException(status_code=503, detail="Database is not ready.") from None
    return {"status": "ok", "database": "ready", "data_backend": settings.data_backend.lower()}


@app.get("/api/health/live")
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/runtime")
def runtime_mode() -> dict[str, bool]:
    """Expose only whether the frontend should use the local demo or real accounts."""
    return {"demo_mode": settings.demo_mode}


def enforce_rate_limit(request: Request, scope: str, limit: int, window_seconds: int) -> None:
    remote = request.client.host if request.client else "unknown"
    tenant = current_scope()
    tenant_id = tenant.tenant_id if tenant else "global"
    allowed, retry_after = rate_limiter.check(f"{scope}:{tenant_id}:{remote}", limit, window_seconds)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please wait before trying again.",
            headers={"Retry-After": str(retry_after)},
        )


def limit_auth_login(request: Request) -> None:
    enforce_rate_limit(request, "auth-login", 10, 60)


def limit_auth_register(request: Request) -> None:
    enforce_rate_limit(request, "auth-register", 5, 3600)


def limit_account_token(request: Request) -> None:
    enforce_rate_limit(request, "account-token", 5, 3600)


def limit_campaign_send(request: Request) -> None:
    enforce_rate_limit(request, "campaign-send", 3, 60)


def limit_campaign_run(request: Request) -> None:
    enforce_rate_limit(request, "campaign-run", 5, 60)


bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)) -> dict:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    try:
        return auth_service.authenticate_token(credentials.credentials)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except AuthError as error:
        raise HTTPException(status_code=401, detail=str(error), headers={"WWW-Authenticate": "Bearer"}) from error




def is_local_admin_request(request: Request) -> bool:
    """Only accept the auth-free development mode from a loopback client and host."""
    client_host = request.client.host if request.client else ""
    try:
        if not ipaddress.ip_address(client_host).is_loopback:
            return False
    except ValueError:
        return False

    host = (request.url.hostname or "").lower()
    return host == "localhost" or host == "127.0.0.1" or host == "::1"


def local_admin_access_enabled(request: Request) -> bool:
    """Keep the local shortcut loopback-only and impossible in production."""
    return settings.local_admin_enabled and is_local_admin_request(request)


def require_admin(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict:
    if local_admin_access_enabled(request):
        return {"id": "local-admin", "role": "admin", "email": "Local development"}
    user = get_current_user(credentials)
    allowed_roles = {"owner"} if settings.app_env.lower() == "production" else {"admin", "owner"}
    if user["role"] not in allowed_roles:
        raise HTTPException(status_code=403, detail="Workspace owner permissions are required.")
    return user


@app.get("/api/admin/access-mode")
def admin_access_mode(request: Request) -> dict[str, bool]:
    """Tell the frontend whether this request qualifies for localhost demo access."""
    return {"local_admin": local_admin_access_enabled(request)}


def require_tenant_owner(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "owner" or not user.get("tenant_id"):
        raise HTTPException(status_code=403, detail="A tenant owner account is required.")
    if settings.email_verification_required and not user.get("email_verified", True):
        raise HTTPException(status_code=403, detail="Verify the workspace owner email before continuing.")
    return user


def write_audit(action: str, tenant_id: str, shop_id: str | None = None, details: dict | None = None) -> None:
    scope = current_scope()
    scope_token = None
    if scope is None or scope.tenant_id != tenant_id or (shop_id and scope.shop_id != shop_id):
        scope_token = set_scope(tenant_id, shop_id)
    entries = data_store.read_collection("audit_log")
    entries.append({
        "id": f"audit-{uuid4().hex}", "tenant_id": tenant_id, "shop_id": shop_id,
        "action": action, "details": details or {}, "timestamp": datetime.now(timezone.utc).isoformat(),
    })
    data_store.write_collection("audit_log", entries)
    if scope_token is not None:
        reset_scope(scope_token)


def set_customer_consent(customer_id: str, consented: bool, source: str) -> None:
    scope = current_scope()
    if scope is None:
        raise HTTPException(status_code=403, detail="Consent updates require a tenant or shop scope.")
    now = datetime.now(timezone.utc).isoformat()
    rows = data_store.read_collection("marketing_consents")
    current = next((row for row in rows if str(row.get("user_id") or row.get("customer_id")) == customer_id and row.get("channel") == "email"), None)
    if current is None:
        current = {"id": f"consent-{uuid4().hex}", "user_id": customer_id, "channel": "email"}
        rows.append(current)
    current.update({"consented": consented, "consented_at": now if consented else None, "source": source, "updated_at": now})
    data_store.write_collection("marketing_consents", rows)
    history = data_store.read_collection("consent_events")
    history.append({
        "id": f"consent-event-{uuid4().hex}", "customer_id": customer_id,
        "channel": "email", "consented": consented, "source": source,
        "timestamp": now,
    })
    data_store.write_collection("consent_events", history)
    write_audit("customer.consent.updated", scope.tenant_id, scope.shop_id, {
        "customer_id": customer_id, "channel": "email", "consented": consented, "source": source,
    })


def issue_account_token(user: dict, purpose: str) -> str:
    raw = secrets.token_urlsafe(36)
    token_scope = set_scope(str(user["tenant_id"])) if user.get("tenant_id") else None
    try:
        rows = data_store.read_collection("account_tokens")
        rows.append({
            "id": f"account-token-{uuid4().hex}",
            "token_hash": hashlib.sha256(raw.encode()).hexdigest(),
            "user_id": user["id"], "purpose": purpose,
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(),
            "used_at": None, "created_at": datetime.now(timezone.utc).isoformat(),
        })
        data_store.write_collection("account_tokens", rows)
    finally:
        if token_scope is not None:
            reset_scope(token_scope)
    return raw


def send_account_email(recipient: str, subject: str, text_body: str) -> bool:
    if not settings.auth_email_enabled:
        logger.info("Account email suppressed because AUTH_EMAIL_ENABLED is false.")
        return False
    try:
        result = send_smtp_message(settings, recipient, subject, text_body)
        # SMTP acceptance is not proof that the recipient received the message.
        return result.get("status") == "accepted"
    except (ValueError, RuntimeError) as error:
        logger.warning("Account email request was not accepted type=%s", type(error).__name__)
        return False


def account_link_base() -> str:
    return str(settings.frontend_site_url or settings.netlify_site_url).strip().rstrip("/")


def ensure_tenant_campaigns() -> list[dict]:
    rows = data_store.read_collection("campaigns")
    scope = current_scope()
    if scope and not rows:
        now = datetime.now(timezone.utc).isoformat()
        rows = [{
            "id": campaign_id, "name": details["name"], "description": details["description"],
            "enabled": True, "created_at": now, "tenant_id": scope.tenant_id,
        } for campaign_id, details in CAMPAIGNS.items()]
        data_store.write_collection("campaigns", rows)
    return rows


def tenant_campaign_enabled(campaign_id: str) -> bool:
    rows = ensure_tenant_campaigns()
    campaign = next((row for row in rows if row.get("id") == campaign_id), None)
    if campaign is None:
        return current_scope() is None and campaign_id in CAMPAIGNS
    return bool(campaign.get("enabled"))


def run_scheduled_campaign(tenant_id: str | None, campaign_id: str) -> None:
    logger.info("Scheduled campaign held in simulation mode campaign_id=%s", campaign_id)
    return None


def schedule_tenant_campaigns(tenant_id: str | None) -> None:
    if settings.app_env.lower() == "production":
        return
    scope_token = set_scope(tenant_id)
    try:
        if tenant_id is not None:
            ensure_tenant_campaigns()
        for campaign_id in CAMPAIGNS:
            job_id = f"email-campaign-{campaign_id}" if tenant_id is None else f"tenant-{tenant_id}-{campaign_id}"
            campaign_scheduler.add_job(
                run_scheduled_campaign,
                trigger="interval",
                hours=settings.campaign_schedule_hours,
                start_date=datetime.now(timezone.utc) + timedelta(hours=settings.campaign_schedule_hours),
                args=[tenant_id, campaign_id],
                id=job_id,
                replace_existing=True,
                coalesce=True,
                max_instances=1,
            )
    finally:
        reset_scope(scope_token)


def scheduled_campaign_runner(tenant_id: str, campaign_id: str, execution_id: str) -> None:
    logger.info("Scheduled campaign held in simulation mode tenant_id=%s campaign_id=%s", tenant_id, campaign_id)
    token = set_scope(tenant_id)
    try:
        logs = data_store.read_collection("campaign_logs")
        changed = False
        for entry in logs:
            if entry.get("scheduled_run_id") == execution_id and entry.get("status") == "sending":
                entry["status"] = "delivery_unknown"
                entry["detail"] = "Campaign delivery is disabled. An interrupted attempt was retained as delivery unknown and not resent."
                changed = True
        if changed:
            data_store.write_collection("campaign_logs", logs)
    finally:
        reset_scope(token)
    return None


def sync_shared_campaign_tenant(tenant_id: str) -> None:
    scheduler = get_shared_campaign_scheduler(required=False)
    if not scheduler:
        return
    token = set_scope(tenant_id)
    try:
        rows = ensure_tenant_campaigns()
        scheduler.sync_tenant(tenant_id, {str(row.get("id")): bool(row.get("enabled")) for row in rows})
    finally:
        reset_scope(token)


def get_shared_campaign_scheduler(required: bool = True) -> SharedCampaignScheduler | None:
    global shared_campaign_scheduler
    if shared_campaign_scheduler is None and settings.data_backend.lower() == "postgres" and hasattr(data_store, "sessions"):
        shared_campaign_scheduler = SharedCampaignScheduler(
            data_store.sessions, data_store, CAMPAIGNS, scheduled_campaign_runner,
            interval_hours=settings.campaign_schedule_hours,
        )
    if required and shared_campaign_scheduler is None:
        raise RuntimeError("Shared campaign scheduling requires DATA_BACKEND=postgres and its database migration.")
    return shared_campaign_scheduler


@app.post("/api/tenants/register", status_code=201, dependencies=[Depends(limit_auth_register)])
def register_tenant(body: TenantRegisterRequest, request: Request, response: Response) -> dict:
    try:
        result = auth_service.register_tenant(body.email, body.password, body.name, body.business_name)
        tenant_id = result["user"].get("tenant_id")
        if settings.email_verification_required and settings.auth_email_enabled:
            users = data_store.read_collection("users")
            user = next(row for row in users if row.get("id") == result["user"]["id"])
            user["email_verified"] = False
            data_store.write_collection("users", users)
            raw = issue_account_token(user, "email-verification")
            link = f"{account_link_base()}/#verify-email={raw}"
            try:
                send_account_email(user["email"], "Verify your STREETLANE workspace", f"Verify your email with this link: {link}")
            except Exception:
                logger.warning("Verification email delivery failed type=%s", "SMTPError")
            result["user"]["email_verified"] = False
        if tenant_id:
            scope_token = set_scope(str(tenant_id))
            try:
                ensure_tenant_campaigns()
            finally:
                reset_scope(scope_token)
            schedule_tenant_campaigns(str(tenant_id))
            sync_shared_campaign_tenant(str(tenant_id))
        set_refresh_cookie(response, request, result["user"])
        return result
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except AuthError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/api/shops")
def list_shops(_owner: dict = Depends(require_tenant_owner)) -> list[dict]:
    return data_store.read_collection("shops")


def require_owned_shop(shop_id: str, owner: dict) -> dict:
    shop = next((row for row in data_store.read_collection("shops") if str(row.get("id")) == shop_id), None)
    if not shop:
        raise HTTPException(status_code=404, detail="Shop not found.")
    if str(shop.get("tenant_id") or "") != str(owner.get("tenant_id") or ""):
        raise HTTPException(status_code=404, detail="Shop not found.")
    return shop


@app.get("/api/shops/{shop_id}/shopify")
def get_shopify_connection(shop_id: str, owner: dict = Depends(require_tenant_owner)) -> dict:
    require_owned_shop(shop_id, owner)
    record = shopify_oauth_service.get_connection(str(owner["tenant_id"]), shop_id)
    return shopify_oauth_service.public_connection(record, shop_id)


@app.post("/api/shops/{shop_id}/shopify/install")
def begin_shopify_install(
    shop_id: str, body: ShopifyInstallRequest, request: Request,
    owner: dict = Depends(require_tenant_owner),
) -> dict:
    enforce_rate_limit(request, "shopify-install", 10, 3600)
    shop = require_owned_shop(shop_id, owner)
    if str(shop.get("platform") or "").lower() != "shopify":
        raise HTTPException(status_code=422, detail="Shopify authorization can only be added to a Shopify shop record.")
    try:
        url = shopify_oauth_service.begin_install(str(owner["tenant_id"]), shop_id, body.shop_domain)
    except ShopifyOAuthError as error:
        status = 503 if "not_configured" in error.code or "encryption_key" in error.code else 422
        raise HTTPException(status_code=status, detail={
            "shopify_oauth_not_configured": "Shopify OAuth credentials, callback URL, and token encryption key must be configured on the backend.",
            "shopify_encryption_key_invalid": "The server-side Shopify token encryption key is invalid.",
            "shopify_shop_domain_invalid": "Enter the permanent myshopify.com domain for this shop.",
        }.get(error.code, "Shopify installation could not be started.")) from None
    return {"status": "pending_authorization", "authorization_url": url}


@app.get("/api/shopify/oauth/callback")
def complete_shopify_install(request: Request) -> dict:
    try:
        return shopify_oauth_service.complete_install(request.query_params)
    except ShopifyOAuthError as error:
        messages = {
            "shopify_oauth_not_configured": "Shopify OAuth is not configured on the backend.",
            "shopify_encryption_key_invalid": "The server-side Shopify token encryption key is invalid.",
            "shopify_callback_signature_invalid": "Shopify callback signature validation failed.",
            "shopify_callback_invalid": "The Shopify callback is incomplete or ambiguous.",
            "shopify_callback_invalid_or_expired": "The Shopify callback expired. Start the installation again.",
            "shopify_state_invalid_or_expired": "Shopify authorization state is invalid or expired. Start the installation again.",
            "shopify_callback_shop_mismatch": "The Shopify callback shop does not match the requested installation.",
            "shopify_authorization_denied": "Shopify authorization was not granted.",
            "shopify_required_scope_missing": "The installed Shopify app is missing its required Storefront product scope.",
            "shopify_storefront_token_creation_failed": "Shopify did not create the Storefront API credential for this shop.",
            "shopify_workspace_shop_not_found": "The STREETLANE shop record no longer exists.",
            "shopify_workspace_shop_not_shopify": "The STREETLANE shop record is not a Shopify shop.",
        }
        status = 503 if "not_configured" in error.code or "encryption_key" in error.code else 403 if "signature" in error.code or "state" in error.code else 502 if "provider" in error.code or "token" in error.code else 400
        raise HTTPException(status_code=status, detail=messages.get(error.code, "Shopify installation failed verification; no connected status was saved.")) from None


@app.post("/api/shops/{shop_id}/shopify/test")
def test_shopify_connection(
    shop_id: str, request: Request, owner: dict = Depends(require_tenant_owner),
) -> dict:
    enforce_rate_limit(request, "shopify-connection-test", 12, 3600)
    require_owned_shop(shop_id, owner)
    try:
        result = shopify_oauth_service.test_connection(str(owner["tenant_id"]), shop_id)
        write_audit("shopify.connection.verified", str(owner["tenant_id"]), shop_id)
        return result
    except ShopifyOAuthError as error:
        status = 404 if error.code == "shopify_not_connected" else 502
        raise HTTPException(status_code=status, detail="Shopify connection test failed; credentials and provider details were withheld.") from None


@app.delete("/api/shops/{shop_id}/shopify")
def disconnect_shopify(
    shop_id: str, body: ShopifyDisconnectRequest, request: Request,
    owner: dict = Depends(require_tenant_owner),
) -> dict:
    enforce_rate_limit(request, "shopify-disconnect", 8, 3600)
    require_owned_shop(shop_id, owner)
    if not body.confirm_uninstall:
        raise HTTPException(status_code=422, detail="Confirm Shopify app removal before disconnecting.")
    try:
        result = shopify_oauth_service.disconnect(str(owner["tenant_id"]), shop_id)
        write_audit("shopify.connection.disconnected", str(owner["tenant_id"]), shop_id)
        return result
    except ShopifyOAuthError as error:
        status = 404 if error.code == "shopify_not_connected" else 502
        raise HTTPException(status_code=status, detail="Shopify could not confirm app removal. The saved connection was retained.") from None


@app.post("/api/shops", status_code=201)
def create_shop(body: ShopRequest, request: Request, owner: dict = Depends(require_tenant_owner)) -> dict:
    enforce_rate_limit(request, "shop-create", 20, 3600)
    rows = data_store.read_collection("shops")
    shop_id = f"shop-{uuid4().hex}"
    shop = {
        "id": shop_id, "shop_id": shop_id, "tenant_id": owner["tenant_id"],
        "name": body.name.strip(), "platform": body.platform.strip().lower(),
        "base_url": body.base_url.strip(), "status": "pending_verification", "verified_at": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    rows.append(shop)
    data_store.write_collection("shops", rows)
    write_audit("shop.created", owner["tenant_id"], shop["id"], {"platform": shop["platform"]})
    return shop


@app.patch("/api/shops/{shop_id}")
def update_shop(shop_id: str, body: ShopUpdateRequest, owner: dict = Depends(require_tenant_owner)) -> dict:
    rows = data_store.read_collection("shops")
    shop = next((row for row in rows if row.get("id") == shop_id), None)
    if not shop:
        raise HTTPException(status_code=404, detail="Shop not found.")
    updates = body.model_dump(exclude_none=True)
    for field, value in updates.items():
        shop[field] = value.strip() if isinstance(value, str) else value
    if updates.get("status") == "pending_verification":
        shop["verified_at"] = None
    data_store.write_collection("shops", rows)
    write_audit("shop.updated", owner["tenant_id"], shop_id, {"fields": sorted(updates)})
    return shop


@app.delete("/api/shops/{shop_id}")
def delete_shop(shop_id: str, request: Request, owner: dict = Depends(require_tenant_owner)) -> dict:
    enforce_rate_limit(request, "shop-delete", 20, 3600)
    rows = data_store.read_collection("shops")
    shop = next((row for row in rows if row.get("id") == shop_id), None)
    if not shop:
        raise HTTPException(status_code=404, detail="Shop not found.")
    data_store.write_collection("shops", [row for row in rows if row.get("id") != shop_id])
    keys = data_store.read_collection("shop_api_keys")
    revoked_at = datetime.now(timezone.utc).isoformat()
    for key in keys:
        if key.get("shop_id") == shop_id and not key.get("revoked_at"):
            key["revoked_at"] = revoked_at
    data_store.write_collection("shop_api_keys", keys)
    write_audit("shop.deleted", owner["tenant_id"], shop_id, {"platform": shop.get("platform", "")})
    return {"id": shop_id, "deleted": True, "keys_revoked": True}


@app.get("/api/shops/{shop_id}/api-keys")
def list_shop_api_keys(shop_id: str, _owner: dict = Depends(require_tenant_owner)) -> list[dict]:
    if not any(row.get("id") == shop_id for row in data_store.read_collection("shops")):
        raise HTTPException(status_code=404, detail="Shop not found.")
    return [{key: row.get(key) for key in ("id", "label", "prefix", "created_at", "revoked_at", "last_used_at")} for row in data_store.read_collection("shop_api_keys") if row.get("shop_id") == shop_id]


@app.post("/api/shops/{shop_id}/api-keys", status_code=201)
def create_shop_api_key(shop_id: str, request: Request, owner: dict = Depends(require_tenant_owner)) -> dict:
    enforce_rate_limit(request, "shop-key-create", 10, 3600)
    if not any(row.get("id") == shop_id for row in data_store.read_collection("shops")):
        raise HTTPException(status_code=404, detail="Shop not found.")
    key = "sl_live_" + secrets.token_urlsafe(36)
    records = data_store.read_collection("shop_api_keys")
    record = {
        "id": f"key-{uuid4().hex}", "tenant_id": owner["tenant_id"], "shop_id": shop_id,
        "label": "Shop integration", "prefix": key[:15],
        "key_hash": hashlib.sha256(key.encode()).hexdigest(),
        "created_at": datetime.now(timezone.utc).isoformat(), "revoked_at": None,
    }
    records.append(record)
    data_store.write_collection("shop_api_keys", records)
    write_audit("shop.api_key.created", owner["tenant_id"], shop_id, {"key_id": record["id"], "prefix": record["prefix"]})
    return {"id": record["id"], "shop_id": shop_id, "api_key": key, "prefix": record["prefix"], "created_at": record["created_at"], "warning": "Copy this key now. It cannot be shown again."}


@app.delete("/api/shops/{shop_id}/api-keys/{key_id}")
def revoke_shop_api_key(shop_id: str, key_id: str, request: Request, owner: dict = Depends(require_tenant_owner)) -> dict:
    enforce_rate_limit(request, "shop-key-revoke", 30, 3600)
    records = data_store.read_collection("shop_api_keys")
    record = next((row for row in records if row.get("id") == key_id and row.get("shop_id") == shop_id), None)
    if not record:
        raise HTTPException(status_code=404, detail="API key not found.")
    if not record.get("revoked_at"):
        record["revoked_at"] = datetime.now(timezone.utc).isoformat()
        data_store.write_collection("shop_api_keys", records)
        write_audit("shop.api_key.revoked", owner["tenant_id"], shop_id, {"key_id": key_id})
    return {"id": key_id, "revoked": True}








_REFRESH_COOKIE_NAMES = {
    "customer": "streetlane_customer_refresh",
    "admin": "streetlane_admin_refresh",
    "owner": "streetlane_owner_refresh",
}
_REFRESH_COOKIE_PATH = "/api/auth"


def set_refresh_cookie(response: Response, request: Request, user: dict) -> None:
    raw_token, expires_at = auth_service.create_refresh_session(user)
    max_age = max(0, int((expires_at - datetime.now(timezone.utc)).total_seconds()))
    response.set_cookie(
        key=_REFRESH_COOKIE_NAMES[user["role"]], value=raw_token,
        max_age=max_age, httponly=True, secure=request.url.scheme == "https",
        samesite="strict", path=_REFRESH_COOKIE_PATH,
    )


@app.post("/api/tenants/login", dependencies=[Depends(limit_auth_login)])
def tenant_login(request: LoginRequest, http_request: Request, response: Response) -> dict:
    try:
        result = auth_service.login_admin(request.email, request.password)
        if result["user"].get("role") != "owner":
            raise HTTPException(status_code=401, detail="Workspace owner account not found.")
        user = next((row for row in data_store.read_collection("users") if row.get("id") == result["user"].get("id")), {})
        if settings.email_verification_required and not user.get("email_verified", True):
            raise HTTPException(status_code=403, detail="Verify the workspace owner email before signing in.")
        set_refresh_cookie(response, http_request, result["user"])
        return result
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except AuthError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


@app.post("/api/admin/login", dependencies=[Depends(limit_auth_login)])
def admin_login(request: LoginRequest, http_request: Request, response: Response) -> dict:
    if not settings.admin_email or not hmac.compare_digest(request.email.strip().casefold(), settings.admin_email.strip().casefold()):
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    try:
        result = auth_service.login_admin(request.email, request.password)
        if result["user"].get("role") != "admin":
            raise HTTPException(status_code=401, detail="Email or password is incorrect.")
        set_refresh_cookie(response, http_request, result["user"])
        return result
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except AuthError as error:
        raise HTTPException(status_code=401, detail="Email or password is incorrect.") from error


@app.post("/api/auth/register", status_code=201, dependencies=[Depends(limit_auth_register)])
def register_account(body: RegisterRequest, request: Request, response: Response) -> dict:
    try:
        result = auth_service.register(body.email, body.password, body.name, body.marketing_consent)
        set_refresh_cookie(response, request, result["user"])
        return result
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except AuthError as error:
        raise HTTPException(status_code=409 if "already exists" in str(error) else 422, detail=str(error)) from error


@app.post("/api/auth/login", dependencies=[Depends(limit_auth_login)])
def login_account(body: LoginRequest, request: Request, response: Response) -> dict:
    try:
        result = auth_service.login(body.email, body.password)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except AuthError as error:
        raise HTTPException(status_code=401, detail="Email or password is incorrect.") from error
    if result["user"].get("role") != "customer":
        raise HTTPException(status_code=401, detail="Use the administrator sign-in for this account.")
    set_refresh_cookie(response, request, result["user"])
    return result


@app.post("/api/auth/refresh/{role}", dependencies=[Depends(limit_auth_login)])
def refresh_auth_session(role: str, request: Request, response: Response) -> dict:
    cookie_name = _REFRESH_COOKIE_NAMES.get(role)
    if cookie_name is None:
        raise HTTPException(status_code=404, detail="Refresh route not found.")
    raw_token = request.cookies.get(cookie_name)
    if not raw_token:
        raise HTTPException(status_code=401, detail="Refresh session is invalid or expired.")
    try:
        result, next_token, expires_at = auth_service.rotate_refresh_session(raw_token, role)
    except AuthError as error:
        response.delete_cookie(cookie_name, path=_REFRESH_COOKIE_PATH, httponly=True, samesite="strict", secure=request.url.scheme == "https")
        return JSONResponse(status_code=401, content={"detail": "Refresh session is invalid or expired."}, headers={
            "Set-Cookie": response.headers.get("set-cookie", "")
        })
    max_age = max(0, int((expires_at - datetime.now(timezone.utc)).total_seconds()))
    response.set_cookie(
        key=cookie_name, value=next_token, max_age=max_age, httponly=True,
        secure=request.url.scheme == "https", samesite="strict", path=_REFRESH_COOKIE_PATH,
    )
    return result


@app.get("/api/auth/me")
def current_account(user: dict = Depends(get_current_user)) -> dict:
    return user


def account_catalog_products() -> list[dict]:
    """Products a signed-in shopper can discover, including the public demo catalogue."""
    demo_products, _events, _customers = public_demo_catalog()
    unique = {}
    for product in [*demo_products, *get_products(), *data_store.read_collection("marketplace_products")]:
        product_id = str(product.get("id") or "")
        if product_id:
            unique[product_id] = product
    return list(unique.values())


@app.get("/api/account")
def account_overview(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "customer":
        raise HTTPException(status_code=403, detail="A customer account is required.")
    stored = next((row for row in data_store.read_collection("users") if row.get("id") == user["id"]), None)
    if not stored:
        raise HTTPException(status_code=404, detail="Account not found.")
    events = [row for row in data_store.read_collection("events") if str(row.get("customer_id")) == str(user["id"])]
    products = {str(row.get("id")): row for row in account_catalog_products()}
    saved = [row for row in data_store.read_collection("wishlists") if str(row.get("user_id")) == str(user["id"])]
    activity = sorted(events, key=lambda row: str(row.get("timestamp") or ""), reverse=True)[:100]
    return {"user": {key: stored.get(key) for key in ("id", "email", "name", "created_at", "marketing_consent", "interests")},
            "wishlist": [products[str(row.get("product_id"))] for row in saved if str(row.get("product_id")) in products],
            "recently_viewed": [products[str(row.get("product_id"))] for row in activity if row.get("event_type") in {"view", "product_view"} and str(row.get("product_id")) in products],
            "activity": [{"event_type": row.get("event_type"), "timestamp": row.get("timestamp"), "product_id": row.get("product_id"), "query": row.get("query")} for row in activity]}


@app.patch("/api/account")
def update_account(body: AccountUpdateRequest, user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "customer":
        raise HTTPException(status_code=403, detail="A customer account is required.")
    users = data_store.read_collection("users")
    stored = next((row for row in users if row.get("id") == user["id"]), None)
    if not stored:
        raise HTTPException(status_code=404, detail="Account not found.")
    stored["name"] = body.name.strip()
    stored["interests"] = list(dict.fromkeys(value.strip()[:80] for value in body.interests if value.strip()))[:30]
    stored["marketing_consent"] = body.marketing_consent
    stored["updated_at"] = datetime.now(timezone.utc).isoformat()
    data_store.write_collection("users", users)
    consents = data_store.read_collection("marketing_consents")
    consent = next((row for row in reversed(consents) if row.get("user_id") == user["id"] and row.get("channel") == "email"), None)
    event = {"id": f"consent-{uuid4().hex}", "user_id": user["id"], "channel": "email", "consented": body.marketing_consent, "consented_at": datetime.now(timezone.utc).isoformat() if body.marketing_consent else None, "source": "account_settings"}
    consents.append(event)
    data_store.write_collection("marketing_consents", consents)
    return {key: stored.get(key) for key in ("id", "email", "name", "created_at", "marketing_consent", "interests")}


@app.post("/api/account/activity", status_code=201)
def record_account_activity(body: AccountActivityRequest, user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "customer":
        raise HTTPException(status_code=403, detail="A customer account is required.")
    now = datetime.now(timezone.utc).isoformat()
    if body.event_type == "search":
        query = (body.query or "").strip()
        if not query:
            raise HTTPException(status_code=422, detail="A search query is required.")
        rows = data_store.read_collection("account_searches")
        rows.append({"id": f"search-{uuid4().hex}", "user_id": user["id"], "query": query, "timestamp": now})
        data_store.write_collection("account_searches", rows)
        event = {"event_type": "search", "query": query, "timestamp": now}
        events = data_store.read_collection("events")
        events.append({"id": f"event-{uuid4().hex}", "customer_id": user["id"], **event})
        data_store.write_collection("events", events)
    else:
        products = {str(row.get("id")) for row in account_catalog_products()}
        if not body.product_id or body.product_id not in products:
            raise HTTPException(status_code=404, detail="Product is unavailable in the STREETLANE catalogue.")
        if body.event_type.startswith("wishlist_"):
            rows = data_store.read_collection("wishlists")
            current = next((row for row in rows if str(row.get("user_id")) == str(user["id"]) and str(row.get("product_id")) == body.product_id), None)
            desired = body.event_type == "wishlist_add"
            if desired and not current:
                rows.append({"id": f"wishlist-{uuid4().hex}", "user_id": user["id"], "product_id": body.product_id, "created_at": now})
            if not desired and current:
                rows.remove(current)
            data_store.write_collection("wishlists", rows)
        event = {"id": f"event-{uuid4().hex}", "customer_id": user["id"], "event_type": body.event_type, "product_id": body.product_id, "timestamp": now}
        rows = data_store.read_collection("events")
        rows.append(event)
        data_store.write_collection("events", rows)
    return {"recorded": True, "event_type": body.event_type, "timestamp": now}


def _rank_for_account(user: dict, limit: int = 8) -> tuple[list[dict], str, dict]:
    products = account_catalog_products()
    user_events = [row for row in data_store.read_collection("events") if str(row.get("customer_id")) == str(user["id"])]
    searches = [row.get("query", "") for row in data_store.read_collection("account_searches")
                if isinstance(row, dict) and str(row.get("user_id")) == str(user["id"])]
    products_by_id = {str(row.get("id")): row for row in products}
    saved_ids = {str(row.get("product_id")) for row in data_store.read_collection("wishlists") if str(row.get("user_id")) == str(user["id"])}
    interacted_ids = {str(row.get("product_id")) for row in user_events if row.get("product_id")}
    category_weights: dict[str, int] = {}
    brand_weights: dict[str, int] = {}
    for product_id in interacted_ids | saved_ids:
        product = products_by_id.get(product_id) or {}
        if product.get("category"):
            category_weights[str(product["category"]).casefold()] = category_weights.get(str(product["category"]).casefold(), 0) + (3 if product_id in saved_ids else 1)
        if product.get("brand"):
            brand_weights[str(product["brand"]).casefold()] = brand_weights.get(str(product["brand"]).casefold(), 0) + (2 if product_id in saved_ids else 1)
    interest_terms = [str(value).casefold().strip() for value in user.get("interests", []) if str(value).strip()]
    recent_searches = [str(query).casefold().strip() for query in searches[-12:] if str(query).strip()]
    popular = recommend_products(str(user["id"]), products, user_events, limit=len(products))
    popularity_order = {str(row.get("id")): index for index, row in enumerate(popular)}
    has_profile = bool(interest_terms or recent_searches or interacted_ids or saved_ids)
    scored = []
    for product in products:
        product_id = str(product.get("id"))
        text = " ".join(str(product.get(key) or "") for key in ("name", "brand", "category", "description", "tags")).casefold()
        score, reasons = 0, []
        for term in interest_terms:
            words = [word for word in term.split() if len(word) > 2]
            hits = sum(1 for word in words if word in text)
            if hits:
                score += 4 * hits
                reasons.append(f"matches your interest in {term}")
        for query in recent_searches:
            words = [word for word in query.split() if len(word) > 2]
            hits = sum(1 for word in words if word in text)
            if hits:
                score += 3 * hits
                reasons.append(f"matches your search for {query}")
        category = str(product.get("category") or "").casefold()
        brand = str(product.get("brand") or "").casefold()
        score += category_weights.get(category, 0) * 3 + brand_weights.get(brand, 0) * 2
        if category_weights.get(category): reasons.append(f"similar to products you viewed in {product.get('category')}")
        if brand_weights.get(brand): reasons.append("from a brand in your activity")
        if product_id in saved_ids or product_id in interacted_ids:
            score -= 12
        scored.append((score, popularity_order.get(product_id, len(popularity_order)), product, reasons))
    scored.sort(key=lambda item: (-item[0], item[1], str(item[2].get("id"))))
    fallback = [{**product, "reason": "; ".join(dict.fromkeys(reasons)) if score > 0 and reasons else ("Popular catalogue picks while your profile is learning." if not has_profile else "Recommended from your recorded activity and catalogue similarity.")} for score, _rank, product, reasons in scored[:limit]]
    preferred_categories = [name for name, _count in sorted(category_weights.items(), key=lambda pair: (-pair[1], pair[0]))]
    profile = {"learning": not has_profile, "activity_count": len(user_events), "search_count": len(searches), "preferred_categories": [next((str(row.get("category")) for row in products if str(row.get("category", "")).casefold() == name), name) for name in preferred_categories[:8]], "interests": user.get("interests", [])}
    status = ollama_client.status()
    if not status.get("available") or not fallback:
        return fallback, "local_recommendation_engine", profile
    interest_context = {"interests": user.get("interests", []), "recent_searches": searches[-8:], "preferred_categories": profile["preferred_categories"], "viewed_categories": profile["preferred_categories"]}
    candidates = [{"id": str(row.get("id")), "name": row.get("name"), "category": row.get("category"), "brand": row.get("brand"), "description": (row.get("description") or "")[:300]} for row in fallback]
    prompt = "Rank only the provided product IDs for this shopper. Return strict JSON: {\"product_ids\":[...]} with no other text. Use the provided interests and recent searches only. Do not invent product facts.\n" + json.dumps({"shopper_context": interest_context, "products": candidates}, ensure_ascii=False)
    try:
        raw = ollama_client.generate(prompt)
        parsed = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
        ids = parsed.get("product_ids", [])
        by_id = {str(row.get("id")): row for row in fallback}
        ranked = [by_id[str(product_id)] for product_id in ids if str(product_id) in by_id]
        seen = {str(row.get("id")) for row in ranked}
        ranked.extend(row for row in fallback if str(row.get("id")) not in seen)
        return [{**row, "reason": row.get("reason") or "Ranked by local Ollama using your saved interests and STREETLANE activity."} for row in ranked[:limit]], "local_ollama", profile
    except (RuntimeError, ValueError, TypeError, KeyError):
        return fallback, "local_recommendation_engine", profile


@app.get("/api/account/recommendations")
def account_recommendations(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "customer":
        raise HTTPException(status_code=403, detail="A customer account is required.")
    products, provider, profile = _rank_for_account(user)
    record_recommendation_generation(str(user["id"]), [str(row.get("id")) for row in products])
    return {"recommendations": products, "provider": provider, "ai_available": provider == "local_ollama", "profile": profile}


@app.post("/api/account/wishlist/{product_id}")
def toggle_wishlist(product_id: str, user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "customer":
        raise HTTPException(status_code=403, detail="A customer account is required.")
    products = {str(row.get("id")) for row in account_catalog_products()}
    if product_id not in products:
        raise HTTPException(status_code=404, detail="Product not found.")
    rows = data_store.read_collection("wishlists")
    existing = next((row for row in rows if str(row.get("user_id")) == str(user["id"]) and str(row.get("product_id")) == product_id), None)
    if existing:
        rows.remove(existing)
        saved = False
    else:
        rows.append({"id": f"wishlist-{uuid4().hex}", "user_id": user["id"], "product_id": product_id, "created_at": datetime.now(timezone.utc).isoformat()})
        saved = True
    data_store.write_collection("wishlists", rows)
    return {"saved": saved}


@app.get("/api/public/ai/status")
def local_ai_status() -> dict:
    return ollama_client.status()


@app.get("/api/admin/integrations/ollama/status")
def admin_ollama_status(_user: dict = Depends(require_admin)) -> dict:
    return ollama_client.status(include_models=True)


@app.post("/api/admin/integrations/ollama/connect-test")
def admin_ollama_connect_test(_user: dict = Depends(require_admin)) -> dict:
    status = ollama_client.status(include_models=True)
    detail = (f"Ollama is responding; {status['installed_model_count']} model(s) are installed."
              if status["service_available"] else "Ollama did not respond at the configured local service URL.")
    return {**status, "detail": detail}


@app.put("/api/admin/integrations/ollama/model")
def admin_ollama_select_model(body: OllamaModelRequest, user: dict = Depends(require_admin)) -> dict:
    status = ollama_client.status(include_models=True)
    if not status["service_available"]:
        raise HTTPException(status_code=503, detail="Ollama is unavailable. Start the local service before selecting a model.")
    if body.model not in status.get("installed_models", []):
        raise HTTPException(status_code=422, detail="Choose a model reported as installed by Ollama.")
    try:
        path = PROJECT_ROOT_ENV_FILE
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        lines = existing.splitlines()
        updated, seen = [], False
        for line in lines:
            if line.strip().startswith("OLLAMA_MODEL="):
                if not seen:
                    updated.append(f"OLLAMA_MODEL={body.model}")
                    seen = True
            else:
                updated.append(line)
        if not seen:
            updated.append(f"OLLAMA_MODEL={body.model}")
        path.write_text("\n".join(updated) + "\n", encoding="utf-8", newline="")
    except OSError as error:
        logger.error("Could not persist Ollama model selection: %s", type(error).__name__)
        raise HTTPException(status_code=500, detail="Could not save OLLAMA_MODEL in the project root .env.") from error
    ollama_client.model = body.model
    settings.ollama_model = body.model
    write_audit("admin.ollama.model_selected", user.get("tenant_id") or "local-admin", details={"actor_id": user["id"], "model": body.model})
    return ollama_client.status(include_models=True)


@app.post("/api/public/ai/discover")
def local_ai_discover(body: AiDiscoveryRequest, request: Request) -> dict:
    enforce_rate_limit(request, "public-ai-discovery", 20, 60)
    catalog = public_product_discovery(request=request, query=body.query, limit=40)
    candidates = catalog.get("products", [])
    if not ollama_client.status().get("available"):
        return {"query": body.query, "products": candidates[:12], "provider": "catalog_search", "ai_available": False, "detail": "Local Ollama is unavailable; showing catalogue search matches."}
    prompt = "Match this shopping request to only the provided products. Return strict JSON {\"product_ids\":[...]} in best-first order. Do not invent details.\n" + json.dumps({"request": body.query, "products": [{key: row.get(key) for key in ("id", "name", "category", "brand", "description")} for row in candidates]}, ensure_ascii=False)
    try:
        raw = ollama_client.generate(prompt)
        payload = json.loads(raw[raw.find("{"):raw.rfind("}") + 1])
        by_id = {str(row.get("id")): row for row in candidates}
        ordered = [by_id[str(product_id)] for product_id in payload.get("product_ids", []) if str(product_id) in by_id]
        if ordered:
            return {"query": body.query, "products": ordered[:12], "provider": "local_ollama", "ai_available": True}
    except (RuntimeError, ValueError, TypeError):
        pass
    return {"query": body.query, "products": candidates[:12], "provider": "catalog_search", "ai_available": False, "detail": "AI ranking was unavailable; showing catalogue search matches."}


@app.get("/api/admin/integrations/smtp/status")
def admin_smtp_status(_user: dict = Depends(require_admin)) -> dict:
    return smtp_status(settings)


@app.post("/api/admin/integrations/smtp/connect-test")
def admin_smtp_connect_test(_user: dict = Depends(require_admin)) -> dict:
    try:
        return test_smtp_connection(settings)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.post("/api/admin/integrations/smtp/test")
def admin_smtp_test(body: SmtpTestRequest, _user: dict = Depends(require_admin)) -> dict:
    if not body.confirm_send:
        raise HTTPException(status_code=400, detail="Explicitly confirm the single SMTP test message.")
    if not settings.test_email.strip():
        raise HTTPException(status_code=409, detail="Configure TEST_EMAIL before requesting an SMTP test.")
    try:
        return send_test_message(settings, settings.test_email.strip())
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error


@app.post("/api/admin/ai/generate")
def admin_ai_generate(body: dict, _user: dict = Depends(require_admin)) -> dict:
    task = str(body.get("task", "")).strip()
    text = str(body.get("text", "")).strip()[:4000]
    if task not in {"campaign", "subject", "description", "segment"} or not text:
        raise HTTPException(status_code=422, detail="Provide a supported task and source text.")
    prompts = {"campaign": "Write a concise, honest marketing email draft from this brief. Do not invent offers or claims.",
               "subject": "Suggest five concise email subject lines for this campaign brief. Do not invent offers.",
               "description": "Improve this product description without adding unsupported product facts.",
               "segment": "Suggest privacy-conscious customer segment criteria using only the supplied aggregate activity context."}
    try:
        generated = ollama_client.generate(f"{prompts[task]}\n\nInput:\n{text}")
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"text": generated, "provider": "local_ollama", "model": settings.ollama_model}


@app.post("/api/auth/logout")
def logout_account(response: Response, request: Request, user: dict = Depends(get_current_user)) -> dict:
    _invalidate_account_sessions(user)
    cookie_name = _REFRESH_COOKIE_NAMES.get(user.get("role"))
    if cookie_name:
        response.delete_cookie(cookie_name, path=_REFRESH_COOKIE_PATH, httponly=True, samesite="strict", secure=request.url.scheme == "https")
    return {"logged_out": True}


def _invalidate_account_sessions(user: dict) -> dict:
    users = data_store.read_collection("users")
    for row in users:
        if row.get("id") == user.get("id"):
            row["token_version"] = int(row.get("token_version", 0)) + 1
            break
    else:
        raise HTTPException(status_code=401, detail="Session is no longer valid.")
    data_store.write_collection("users", users)
    auth_service.revoke_refresh_sessions_for_user(user["id"])
    return {"logged_out": True}


# Kept for compatibility with existing admin integrations and unit tests.
def logout_admin(user: dict) -> dict:
    return _invalidate_account_sessions(user)


@app.post("/api/auth/password-reset/request", status_code=202, dependencies=[Depends(limit_account_token)])
def request_password_reset(body: AccountTokenRequest) -> dict:
    if not settings.auth_email_enabled:
        return {"detail": "Email-based password recovery is disabled. Contact an authorized workspace administrator."}
    email = body.email.strip().casefold()
    stored = next((row for row in data_store.read_collection("users") if row.get("email", "").casefold() == email and row.get("role") == "customer"), None)
    # Keep the response uniform to avoid disclosing whether an account exists.
    if stored:
        if not account_link_base():
            raise HTTPException(status_code=503, detail="Set FRONTEND_SITE_URL before enabling account email delivery.")
        raw = issue_account_token(stored, "password-reset")
        link = f"{account_link_base()}/#reset-password={raw}"
        if not send_account_email(stored["email"], "Reset your STREETLANE password", f"Use this link to reset your password: {link}\n\nThis link expires in 30 minutes."):
            digest = hashlib.sha256(raw.encode()).hexdigest()
            data_store.write_collection("account_tokens", [row for row in data_store.read_collection("account_tokens") if not hmac.compare_digest(str(row.get("token_hash", "")), digest)])
            raise HTTPException(status_code=503, detail="Password reset email could not be accepted by SMTP. Check the local email settings and retry.")
    return {"detail": "If the account exists and SMTP accepts the message, password reset instructions will be sent."}


@app.post("/api/auth/password-reset/complete")
def complete_password_reset(body: PasswordResetCompleteRequest) -> dict:
    digest = hashlib.sha256(body.token.encode()).hexdigest()
    tokens = data_store.read_collection("account_tokens")
    now = datetime.now(timezone.utc)
    match = next((row for row in tokens if row.get("purpose") == "password-reset" and not row.get("used_at") and hmac.compare_digest(str(row.get("token_hash", "")), digest)), None)
    expires = datetime.fromisoformat(match["expires_at"]) if match else None
    if not match or not expires or expires <= now:
        raise HTTPException(status_code=400, detail="Password reset link is invalid or expired.")
    users = data_store.read_collection("users")
    user = next((row for row in users if row.get("id") == match.get("user_id")), None)
    if not user:
        raise HTTPException(status_code=400, detail="Password reset link is invalid or expired.")
    from app.auth import password_hasher
    user["password_hash"] = password_hasher.hash(body.new_password)
    user["token_version"] = int(user.get("token_version", 0)) + 1
    data_store.write_collection("users", users)
    auth_service.revoke_refresh_sessions_for_user(user["id"])
    match["used_at"] = now.isoformat()
    tokens = [row for row in tokens if row.get("user_id") != user["id"] or row.get("purpose") != "password-reset"]
    data_store.write_collection("account_tokens", tokens)
    if user.get("tenant_id"):
        write_audit("account.password_reset_completed", str(user["tenant_id"]), details={"user_id": user["id"]})
    return {"detail": "Password updated. Sign in with the new password."}


@app.post("/api/auth/verify-email/request", status_code=202, dependencies=[Depends(limit_account_token)])
def request_email_verification(user: dict = Depends(get_current_user)) -> dict:
    if not settings.auth_email_enabled or not settings.email_verification_required:
        raise HTTPException(status_code=409, detail="Email verification delivery is disabled.")
    users = data_store.read_collection("users")
    stored = next((row for row in users if row.get("id") == user["id"]), None)
    if not stored:
        raise HTTPException(status_code=401, detail="Account not found.")
    if stored.get("email_verified", True):
        return {"detail": "Email is already verified."}
    raw = issue_account_token(stored, "email-verification")
    link = f"{account_link_base()}/#verify-email={raw}"
    try:
        send_account_email(stored["email"], "Verify your STREETLANE workspace", f"Verify your email with this link: {link}")
    except Exception:
        logger.warning("Verification email delivery failed type=%s", "SMTPError")
    if stored.get("tenant_id"):
        write_audit("account.verification_requested", str(stored["tenant_id"]), details={"user_id": stored["id"]})
    return {"detail": "If email delivery is configured, verification instructions will be sent."}


@app.post("/api/auth/verify-email/complete")
def verify_account_email(body: EmailVerificationCompleteRequest) -> dict:
    digest = hashlib.sha256(body.token.encode()).hexdigest()
    tokens = data_store.read_collection("account_tokens")
    now = datetime.now(timezone.utc)
    match = next((row for row in tokens if row.get("purpose") == "email-verification" and not row.get("used_at") and hmac.compare_digest(str(row.get("token_hash", "")), digest)), None)
    expires = datetime.fromisoformat(match["expires_at"]) if match else None
    if not match or not expires or expires <= now:
        raise HTTPException(status_code=400, detail="This verification link is invalid or expired. Request a new link from STREETLANE.")
    users = data_store.read_collection("users")
    user = next((row for row in users if row.get("id") == match.get("user_id")), None)
    if not user:
        raise HTTPException(status_code=400, detail="This verification link is invalid or expired.")
    user["email_verified"] = True
    data_store.write_collection("users", users)
    tokens = [row for row in tokens if row.get("user_id") != user["id"] or row.get("purpose") != "email-verification"]
    data_store.write_collection("account_tokens", tokens)
    if user.get("tenant_id"):
        write_audit("account.email_verified", str(user["tenant_id"]), details={"user_id": user["id"]})
    return {"detail": "Your email is verified. You can sign in."}


















@app.get("/api/admin/summary")
def admin_summary(_user: dict = Depends(require_admin)) -> dict:
    return dashboard_summary(
        get_customers(), get_products(),
        data_store.read_collection("events"), data_store.read_collection("carts"),
    )


@app.get("/api/admin/overview")
def admin_overview(_user: dict = Depends(require_admin)) -> dict:
    """Overview counts from stored records only; do not substitute sample data."""
    customers = (
        data_store.read_collection("customers")
        if settings.demo_mode
        else [row for row in data_store.read_collection("users") if row.get("role") == "customer"]
    )
    result = overview_summary(
        customers,
        data_store.read_collection("products"),
        data_store.read_collection("orders"),
        data_store.read_collection("events"),
    )
    events = data_store.read_collection("events")
    logs = [row for row in data_store.read_collection("campaign_logs") if not row.get("test_mode") and row.get("status") == "sent"]
    sent_pairs = {(str(row.get("campaign_id")), str(row.get("customer_id"))) for row in logs if row.get("campaign_id") and row.get("customer_id")}
    sends = len(sent_pairs)
    open_pairs = {(str(row.get("campaign_id")), str(row.get("customer_id"))) for row in events if row.get("event_type") == "campaign_open" and row.get("tracking_verified") is True and row.get("campaign_id") and row.get("customer_id")}
    click_pairs = {(str(row.get("campaign_id")), str(row.get("customer_id"))) for row in events if row.get("event_type") == "campaign_click" and row.get("tracking_verified") is True and row.get("campaign_id") and row.get("customer_id")}
    opens = len(open_pairs & sent_pairs)
    clicks = len(click_pairs & sent_pairs)
    attributed_purchases = [row for row in events if row.get("event_type") == "purchase" and row.get("campaign_id") and row.get("customer_id") and (str(row.get("campaign_id")), str(row.get("customer_id"))) in sent_pairs and row.get("amount") is not None]
    converted_pairs = {(str(row.get("campaign_id")), str(row.get("customer_id"))) for row in attributed_purchases}
    campaign_rows = ensure_tenant_campaigns()
    active_campaigns = sum(1 for row in campaign_rows if row.get("enabled"))
    segment_data = segment_summary(customers, events, data_store.read_collection("products"))
    shops = data_store.read_collection("shops")
    result.update({
        "connected_shops": sum(1 for row in shops if row.get("status") == "connected" and row.get("verified_at")),
        "shop_records": len(shops),
        "tracked_events": len(events),
        "active_segments": segment_data["cluster_count"],
        "generated_recommendations": len(data_store.read_collection("recommendation_requests")),
        "active_campaigns": active_campaigns,
        "campaign_open_rate": round(opens / sends, 4) if sends else None,
        "campaign_click_rate": round(clicks / sends, 4) if sends else None,
        "campaign_conversion_rate": round(len(converted_pairs) / sends, 4) if sends else None,
        "campaign_attributed_revenue": round(sum(float(row["amount"]) for row in attributed_purchases), 2) if attributed_purchases else None,
        "campaign_accepted_sends": sends,
        "campaign_delivery_confirmed_rate": None,
        "campaign_open_metric": "unique valid signed pixel requests; mail privacy proxies can inflate counts",
        "campaign_click_metric": "unique valid signed redirect requests",
    })
    if _user.get("id") == "local-admin":
        result.update({"synthetic": True, "data_label": "Synthetic local demo records; not real customer or sales data."})
    result["is_empty"] = not bool(customers or result["products"] or result["orders"] or events or shops)
    return result


def admin_customer_rows() -> list[dict]:
    if settings.demo_mode:
        return data_store.read_collection("customers")
    return [row for row in data_store.read_collection("users") if row.get("role") == "customer"]


def customer_value_summary(orders: list[dict]) -> dict:
    totals = [float(order.get("total") or 0) for order in orders]
    spend = round(sum(totals), 2)
    aov = round(spend / len(orders), 2) if orders else None
    dates = []
    for order in orders:
        if not order.get("created_at"):
            continue
        try:
            parsed = datetime.fromisoformat(str(order["created_at"]).replace("Z", "+00:00"))
            dates.append(parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed)
        except ValueError:
            continue
    clv = None
    if len(orders) >= 2 and len(dates) >= 2:
        span_days = max((max(dates) - min(dates)).days, 0)
        if span_days >= 60:
            clv = round((spend / (span_days / 30.4375)) * 12, 2)
    return {"purchase_frequency": len(orders), "average_order_value": aov, "observed_purchase_value": spend, "estimated_customer_lifetime_value": clv, "clv_basis": "12-month annualized observed spend; shown only after 2+ purchases across at least 60 days" if clv is not None else "Insufficient purchase history for a lifetime value estimate"}


@app.get("/api/admin/customers")
def admin_customers(_user: dict = Depends(require_admin)) -> list[dict]:
    return [
        {key: customer.get(key) for key in ("id", "name", "email", "city")}
        for customer in admin_customer_rows()
    ]


@app.get("/api/admin/users")
def admin_registered_users(q: str = "", limit: int = 100, offset: int = 0, _user: dict = Depends(require_admin)) -> dict:
    """Return safe account directory fields; password hashes and tokens are excluded."""
    query = q.strip().casefold()
    rows = [{**{key: row.get(key) for key in ("id", "email", "name", "role", "created_at", "marketing_consent", "email_verified")},
             "active": row.get("is_active", True) is not False}
            for row in data_store.read_collection("users") if row.get("role") == "customer"]
    if query:
        rows = [row for row in rows if query in str(row.get("email") or "").casefold() or query in str(row.get("name") or "").casefold()]
    rows.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    start = max(0, offset)
    return {"users": rows[start:start + max(1, min(limit, 200))], "total": len(rows)}


def _admin_customer(user_id: str) -> dict:
    user = next((row for row in data_store.read_collection("users") if str(row.get("id")) == user_id and row.get("role") == "customer"), None)
    if not user:
        raise HTTPException(status_code=404, detail="Registered customer account not found.")
    return user


@app.get("/api/admin/users/{user_id}")
def admin_user_profile(user_id: str, _actor: dict = Depends(require_admin)) -> dict:
    user = _admin_customer(user_id)
    products = {str(row.get("id")): row for row in account_catalog_products()}
    activity = [row for row in data_store.read_collection("events") if str(row.get("customer_id")) == user_id]
    activity.sort(key=lambda row: str(row.get("timestamp") or ""), reverse=True)
    wishlist = [row for row in data_store.read_collection("wishlists") if str(row.get("user_id")) == user_id]
    searches = [row for row in data_store.read_collection("account_searches") if str(row.get("user_id")) == user_id]
    recs = [row for row in data_store.read_collection("recommendation_requests") if str(row.get("customer_id")) == user_id]
    recs.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    return {
        "user": {key: user.get(key) for key in ("id", "email", "name", "created_at", "marketing_consent", "email_verified", "interests")}
                | {"active": user.get("is_active", True) is not False},
        "activity": [{**row, "product": products.get(str(row.get("product_id")))} for row in activity[:100]],
        "search_history": sorted(searches, key=lambda row: str(row.get("timestamp") or ""), reverse=True)[:100],
        "wishlist": [products[str(row.get("product_id"))] for row in wishlist if str(row.get("product_id")) in products],
        "recommendation_history": recs[:50],
    }


@app.patch("/api/admin/users/{user_id}")
def admin_update_user(user_id: str, body: AdminUserUpdateRequest, actor: dict = Depends(require_admin)) -> dict:
    users = data_store.read_collection("users")
    user = next((row for row in users if str(row.get("id")) == user_id and row.get("role") == "customer"), None)
    if not user:
        raise HTTPException(status_code=404, detail="Registered customer account not found.")
    changed = []
    if body.name is not None:
        if not body.name.strip():
            raise HTTPException(status_code=422, detail="A user name cannot be blank.")
        user["name"] = body.name.strip()
        changed.append("name")
    if body.interests is not None:
        user["interests"] = list(dict.fromkeys(value.strip()[:80] for value in body.interests if value.strip()))[:30]
        changed.append("interests")
    user["updated_at"] = datetime.now(timezone.utc).isoformat()
    data_store.write_collection("users", users)
    write_audit("admin.user.updated", actor.get("tenant_id") or "local-admin", details={"actor_id": actor["id"], "user_id": user_id, "changed_fields": changed})
    return {key: user.get(key) for key in ("id", "email", "name", "created_at", "marketing_consent", "email_verified", "interests")} | {"active": user.get("is_active", True) is not False}


@app.patch("/api/admin/users/{user_id}/status")
def admin_update_user_status(user_id: str, body: AdminUserStatusRequest, actor: dict = Depends(require_admin)) -> dict:
    users = data_store.read_collection("users")
    user = next((row for row in users if str(row.get("id")) == user_id and row.get("role") == "customer"), None)
    if not user:
        raise HTTPException(status_code=404, detail="Registered customer account not found.")
    previous = user.get("is_active", True) is not False
    user["is_active"] = body.active
    user["token_version"] = int(user.get("token_version", 0)) + 1
    data_store.write_collection("users", users)
    auth_service.revoke_refresh_sessions_for_user(user_id)
    write_audit("admin.user.activated" if body.active else "admin.user.deactivated", actor.get("tenant_id") or "local-admin", details={"actor_id": actor["id"], "user_id": user_id, "previous_active": previous, "active": body.active})
    return {"id": user_id, "active": body.active, "sessions_revoked": True}


@app.get("/api/admin/segments")
def admin_segments(_user: dict = Depends(require_admin)) -> dict:
    result = segment_summary(
        admin_customer_rows(),
        data_store.read_collection("events"),
        data_store.read_collection("products"),
    )
    if _user.get("id") == "local-admin":
        result.update({"synthetic": True, "data_label": "Synthetic local demo records."})
    return result


@app.get("/api/admin/customers/{customer_id}/profile")
def admin_customer_profile(customer_id: str, _user: dict = Depends(require_admin)) -> dict:
    customer = next((row for row in admin_customer_rows() if row.get("id") == customer_id), None)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found.")

    products = data_store.read_collection("products")
    products_by_id = {str(row.get("id")): row for row in products}
    events = [row for row in data_store.read_collection("events") if row.get("customer_id") == customer_id]
    activity = sorted(
        events,
        key=lambda row: str(row.get("timestamp") or ""),
        reverse=True,
    )
    activity = [
        {**event, "product_name": products_by_id.get(str(event.get("product_id")), {}).get("name", "Unknown product")}
        for event in activity
    ]
    orders = [row for row in data_store.read_collection("orders") if row.get("customer_id") == customer_id]
    orders.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    rfm_rows = build_rfm([customer], events, products)
    rfm = rfm_rows[0] if rfm_rows else None
    recommendations = recommend_products(customer_id, products, data_store.read_collection("events"), limit=5)
    return {
        "customer": {key: customer.get(key) for key in ("id", "name", "email", "city", "interests", "created_at", "last_active_at")},
        "rfm": rfm,
        "orders": orders,
        "activity": activity[:100],
        "activity_total": len(activity),
        "recommendations": recommendations,
        "recommendations_available": len(recommendations),
        "value_analytics": customer_value_summary(orders),
    }


def require_local_demo(request: Request) -> None:
    if (settings.data_backend.lower() != "json" or not settings.demo_mode
            or not settings.synthetic_demo_data):
        raise HTTPException(status_code=404, detail="The synthetic demo workspace is available only in local JSON demo mode.")


def demo_rows(name: str) -> list[dict]:
    rows = data_store.read_collection(f"demo_{name}")
    if name == "products":
        # Older demo files included generated ratings. Do not present them as
        # observed product feedback in any public demo API.
        return [{**row, "rating": None, "rating_count": None} for row in rows]
    return rows


SYNTHETIC_PRODUCT_IMAGES = {
    "sneakers": ["photo-1542291026-7eec264c27ff", "photo-1514989940723-e8e51635b782", "photo-1600185365483-26d7a4cc7519", "photo-1549298916-b41d501d3772"],
    "hoodies": ["photo-1556821840-3a63f95609a7", "photo-1614975059251-992f11792b9f"],
    "tshirts": ["photo-1521572163474-6864f9cf17ab", "photo-1583744946564-b52ac1c389c8", "photo-1576566588028-4147f3842f27", "photo-1583743814966-8936f5b7be1a"],
    "caps": ["photo-1588850561407-ed78c282e89b", "photo-1556306535-0f09a537f0a3"],
    "bags": ["photo-1553062407-98eeb64c6a62", "photo-1590874103328-eac38a683ce7", "photo-1622560480605-d83c853bc5c3"],
}


def synthetic_product_image(product: dict, index: int) -> str:
    category = str(product.get("category") or "").casefold()
    name = str(product.get("name") or "").casefold()
    if any(term in f"{category} {name}" for term in ("sneaker", "shoe", "trainer", "runner")):
        key = "sneakers"
    elif any(term in f"{category} {name}" for term in ("hood", "sweatshirt", "fleece", "sweater")):
        key = "hoodies"
    elif any(term in f"{category} {name}" for term in ("t-shirt", "t shirt", "tee", "shirt")):
        key = "tshirts"
    elif any(term in f"{category} {name}" for term in ("cap", "hat", "headwear")):
        key = "caps"
    else:
        key = "bags"
    image_id = SYNTHETIC_PRODUCT_IMAGES[key][index % len(SYNTHETIC_PRODUCT_IMAGES[key])]
    return f"https://images.unsplash.com/{image_id}?auto=format&fit=crop&w=900&q=85"


@app.get("/api/admin/demo/shops")
def demo_shops(request: Request, _user: dict = Depends(require_admin)) -> list[dict]:
    require_local_demo(request)
    return [{key: row.get(key) for key in ("id", "name", "platform", "base_url", "status", "created_at")} for row in demo_rows("shops")]


@app.post("/api/admin/demo/shops", status_code=201)
def create_demo_shop(body: DemoShopRequest, request: Request, _user: dict = Depends(require_admin)) -> dict:
    require_local_demo(request)
    rows = demo_rows("shops")
    row = {"id": f"demo-shop-{uuid4().hex}", "name": body.name.strip(), "platform": body.platform.strip().lower(), "base_url": body.base_url.strip(), "status": "registered", "created_at": datetime.now(timezone.utc).isoformat(), "synthetic": True}
    rows.append(row)
    data_store.write_collection("demo_shops", rows)
    return {key: row.get(key) for key in ("id", "name", "platform", "base_url", "status", "created_at")}


@app.patch("/api/admin/demo/shops/{shop_id}")
def update_demo_shop(shop_id: str, body: DemoShopUpdateRequest, request: Request, _user: dict = Depends(require_admin)) -> dict:
    require_local_demo(request)
    rows = demo_rows("shops")
    row = next((item for item in rows if item.get("id") == shop_id), None)
    if row is None:
        raise HTTPException(status_code=404, detail="Demo shop not found.")
    for key, value in body.model_dump(exclude_none=True).items():
        row[key] = value.strip() if isinstance(value, str) else value
    data_store.write_collection("demo_shops", rows)
    return {key: row.get(key) for key in ("id", "name", "platform", "base_url", "status", "created_at")}


@app.delete("/api/admin/demo/shops/{shop_id}")
def delete_demo_shop(shop_id: str, request: Request, _user: dict = Depends(require_admin)) -> dict:
    require_local_demo(request)
    rows = demo_rows("shops")
    if not any(item.get("id") == shop_id for item in rows):
        raise HTTPException(status_code=404, detail="Demo shop not found.")
    data_store.write_collection("demo_shops", [item for item in rows if item.get("id") != shop_id])
    return {"id": shop_id, "deleted": True, "synthetic_only": True}


@app.get("/api/admin/demo/status")
def demo_status(request: Request, _user: dict = Depends(require_admin)) -> dict:
    require_local_demo(request)
    customers = demo_rows("customers")
    return {"loaded": bool(customers), "customers": len(customers), "synthetic": True}


@app.post("/api/admin/demo/load")
def demo_load(request: Request, _user: dict = Depends(require_admin)) -> dict:
    require_local_demo(request)
    rng = random.Random(314159)
    demo_brands = ["Northline Studio", "Crimson Field", "Urban Signal", "Lane Form", "Nightshift Goods"]
    products = [{**row, "id": str(row.get("id")), "image_url": (row.get("image_url") or row.get("image", "")) if str(row.get("image_url") or row.get("image") or "").startswith("https://") else synthetic_product_image(row, index), "brand": row.get("brand") or demo_brands[index % len(demo_brands)], "seller_name": "STREETLANE Synthetic Catalogue", "seller_url": None} for index, row in enumerate(sample_rows("products"))]
    categories = sorted({str(row.get("category") or "Everyday") for row in products}) or ["Everyday"]
    now = datetime.now(timezone.utc)
    customers, events, orders = [], [], []
    segment_counts = {"high_value": 0, "regular": 0, "new": 0, "inactive": 0, "at_risk": 0}
    for index in range(1, 121):
        customer_id = f"demo-customer-{index:03d}"
        profile_type = ("new" if index % 10 == 0 else "inactive" if index % 9 == 0 else "at_risk" if index % 7 == 0 else "high_value" if index % 5 == 0 else "regular")
        segment_counts[profile_type] += 1
        interests = rng.sample(categories, min(2, len(categories)))
        age_days = {"new": rng.randint(0, 20), "inactive": rng.randint(200, 500), "at_risk": rng.randint(80, 180), "high_value": rng.randint(15, 120), "regular": rng.randint(20, 240)}[profile_type]
        created = now - timedelta(days=age_days + rng.randint(5, 400))
        customer = {"id": customer_id, "name": f"Demo Customer {index:03d}", "email": f"streetlane.demo.{index:03d}@example.com", "city": rng.choice(["Chennai", "Bengaluru", "Mumbai", "Hyderabad", "Pune", "Kochi"]), "interests": interests, "created_at": created.isoformat(), "last_active_at": (now - timedelta(days=age_days)).isoformat(), "demo_segment": profile_type, "marketing_consent": True, "unsubscribed": False}
        customers.append(customer)
        purchase_count = {"new": 0, "inactive": rng.randint(1, 2), "at_risk": rng.randint(1, 3), "high_value": rng.randint(5, 9), "regular": rng.randint(2, 5)}[profile_type]
        for purchase_index in range(purchase_count):
            product = rng.choice(products)
            stamp = now - timedelta(days=min(age_days + purchase_index * rng.randint(20, 60), 700))
            order_id = f"demo-order-{index:03d}-{purchase_index + 1:02d}"
            quantity = 1 if profile_type != "high_value" else rng.randint(1, 3)
            price = float(product.get("price") or 0)
            companion = rng.choice([item for item in products if item["id"] != product["id"]])
            companion_price = float(companion.get("price") or 0)
            items = [{"product_id": product["id"], "product_name": product.get("name"), "quantity": quantity, "unit_price": price}, {"product_id": companion["id"], "product_name": companion.get("name"), "quantity": 1, "unit_price": companion_price}]
            order = {"id": order_id, "customer_id": customer_id, "created_at": stamp.isoformat(), "status": "demo_complete", "currency": "INR", "total": round(price * quantity + companion_price, 2), "items": items}
            orders.append(order)
            for item_index, item in enumerate(items):
                events.append({"id": f"demo-event-purchase-{index:03d}-{purchase_index + 1:02d}-{item_index}", "customer_id": customer_id, "event_type": "purchase", "product_id": item["product_id"], "order_id": order_id, "timestamp": stamp.isoformat(), "amount": item["unit_price"] * item["quantity"], "quantity": item["quantity"]})
        for view_index in range(rng.randint(1, 7)):
            product = rng.choice(products)
            stamp = now - timedelta(days=rng.randint(0, max(1, age_days)))
            events.append({"id": f"demo-event-view-{index:03d}-{view_index + 1:02d}", "customer_id": customer_id, "event_type": rng.choice(["product_view", "product_click", "add_to_cart"]), "product_id": product["id"], "timestamp": stamp.isoformat()})
        if interests:
            searched = next((product for product in products if product.get("category") == interests[0]), None)
            if searched:
                events.append({"id": f"demo-event-search-{index:03d}", "customer_id": customer_id, "event_type": "product_search", "product_id": searched["id"], "query": interests[0], "timestamp": (now - timedelta(days=rng.randint(0, max(1, age_days)))).isoformat()})
    data_store.write_collection("demo_customers", customers)
    data_store.write_collection("demo_products", products)
    data_store.write_collection("demo_orders", orders)
    data_store.write_collection("demo_events", events)
    if hasattr(data_store, "data_dir") or hasattr(data_store, "sessions"):
        workspace_token = set_scope("local-demo")
        try:
            data_store.write_collection("customers", customers)
            data_store.write_collection("products", products)
            data_store.write_collection("orders", orders)
            data_store.write_collection("events", events)
        finally:
            reset_scope(workspace_token)
    return {"loaded": True, "customers": len(customers), "products": len(products), "orders": len(orders), "events": len(events), "segments": segment_counts, "synthetic": True}


@app.post("/api/admin/demo/reset")
def demo_reset(request: Request, _user: dict = Depends(require_admin)) -> dict:
    require_local_demo(request)
    for name in ("customers", "products", "orders", "events", "recommendation_requests", "shops"):
        data_store.write_collection(f"demo_{name}", [])
    if hasattr(data_store, "data_dir") or hasattr(data_store, "sessions"):
        workspace_token = set_scope("local-demo")
        try:
            for name in ("customers", "products", "orders", "events", "recommendation_requests", "shops"):
                data_store.write_collection(name, [])
        finally:
            reset_scope(workspace_token)
    return {"loaded": False, "reset": True, "synthetic_only": True}


@app.get("/api/admin/demo/customers")
def demo_customers(request: Request, search: str = "", limit: int = 500, _user: dict = Depends(require_admin)) -> list[dict]:
    require_local_demo(request)
    query = search.strip().casefold()
    rows = demo_rows("customers")
    if query:
        rows = [row for row in rows if query in " ".join(str(row.get(k) or "") for k in ("id", "name", "email", "city", "demo_segment")).casefold()]
    return [{key: row.get(key) for key in ("id", "name", "email", "city", "interests", "demo_segment")} for row in rows[:max(1, min(limit, 500))]]


@app.get("/api/admin/demo/customers/{customer_id}/profile")
def demo_customer_profile(customer_id: str, request: Request, _user: dict = Depends(require_admin)) -> dict:
    require_local_demo(request)
    customer = next((row for row in demo_rows("customers") if row.get("id") == customer_id), None)
    if customer is None:
        raise HTTPException(status_code=404, detail="Demo customer not found.")
    products, events = demo_rows("products"), demo_rows("events")
    customer_events = [row for row in events if row.get("customer_id") == customer_id]
    purchased_ids = {str(row.get("product_id")) for row in customer_events if row.get("event_type") == "purchase"}
    recommendations = recommend_products(customer_id, products, events, limit=5)
    rfm_rows = build_rfm([customer], customer_events, products)
    rfm = rfm_rows[0] if rfm_rows else None
    if rfm:
        rfm["segment"] = customer.get("demo_segment", rfm.get("segment"))
    products_by_id = {str(row.get("id")): row for row in products}
    activity = sorted(customer_events, key=lambda row: str(row.get("timestamp") or ""), reverse=True)
    activity = [{**row, "product_name": products_by_id.get(str(row.get("product_id")), {}).get("name")} for row in activity]
    orders = sorted([row for row in demo_rows("orders") if row.get("customer_id") == customer_id], key=lambda row: str(row.get("created_at") or ""), reverse=True)
    return {"customer": {key: customer.get(key) for key in ("id", "name", "email", "city", "interests", "created_at", "last_active_at", "demo_segment")}, "rfm": rfm, "orders": orders, "activity": activity[:100], "activity_total": len(activity), "value_analytics": customer_value_summary(orders), "purchased_products": [products_by_id[pid] for pid in purchased_ids if pid in products_by_id], "recommendations": recommendations, "recommendations_available": len(recommendations), "personalized_offer": {"label": "Demo offer", "description": f"A synthetic offer selected for {customer.get('demo_segment', 'this customer')} shoppers.", "discount_percent": 10 if customer.get("demo_segment") == "high_value" else 5}, "synthetic": True}


@app.get("/api/admin/demo/overview")
def demo_overview(request: Request, _user: dict = Depends(require_admin)) -> dict:
    require_local_demo(request)
    customers, products, orders, events = demo_rows("customers"), demo_rows("products"), demo_rows("orders"), demo_rows("events")
    now = datetime.now(timezone.utc)
    revenue = round(sum(float(row.get("total") or 0) for row in orders), 2)
    products_by_id = {str(row.get("id")): row for row in products}
    product_activity = {}
    for event in events:
        product_id = str(event.get("product_id") or "")
        product = products_by_id.get(product_id)
        if not product:
            continue
        metric = product_activity.setdefault(product_id, {"views": 0, "units_sold": 0, "revenue": 0.0})
        event_type = str(event.get("event_type") or "").casefold()
        if event_type in {"view", "product_view"}:
            metric["views"] += 1
        if event_type == "purchase":
            quantity = int(event.get("quantity") or 1)
            metric["units_sold"] += quantity
            metric["revenue"] += float(event.get("amount") if event.get("amount") is not None else float(product.get("price") or 0) * quantity)
    top_products = [{"id": product_id, "name": products_by_id[product_id].get("name"), "category": products_by_id[product_id].get("category"), **metric, "revenue": round(metric["revenue"], 2)} for product_id, metric in product_activity.items() if metric["views"] or metric["units_sold"]]
    top_products.sort(key=lambda row: (-row["units_sold"], -row["views"], str(row["id"])))
    segments = {}
    for customer in customers:
        key = str(customer.get("demo_segment") or "regular")
        segments[key] = segments.get(key, 0) + 1
    months = []
    for offset in range(5, -1, -1):
        absolute_month = now.year * 12 + now.month - 1 - offset
        point = now.replace(year=absolute_month // 12, month=absolute_month % 12 + 1, day=1)
        label = point.strftime("%b")
        month_start = point.replace(day=1)
        next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
        month_orders = [row for row in orders if month_start.isoformat() <= str(row.get("created_at", "")) < next_month.isoformat()]
        months.append({"month": label, "customers": sum(1 for row in customers if month_start.isoformat() <= str(row.get("created_at", "")) < next_month.isoformat()), "orders": len(month_orders), "revenue": round(sum(float(row.get("total") or 0) for row in month_orders), 2)})
    orders_per_customer = {}
    for order in orders:
        customer_id = str(order.get("customer_id") or "")
        orders_per_customer[customer_id] = orders_per_customer.get(customer_id, 0) + 1
    drafts = data_store.read_collection("campaign_drafts")
    simulated_drafts = [row.get("last_simulation") for row in drafts if row.get("last_simulation")]
    return {"synthetic": True, "customers": len(customers), "products": len(products), "orders": len(orders), "revenue": revenue, "events": len(events), "active_campaigns": 0, "campaign_drafts": len(drafts), "campaign_simulations": len(simulated_drafts), "simulated_audience_matches": sum(int(row.get("matched_customers") or 0) for row in simulated_drafts), "recommendations": len(demo_rows("recommendation_requests")), "engagement_rate": round(sum(row.get("event_type") != "purchase" for row in events) / len(customers), 2) if customers else 0, "repeat_customer_rate": round(sum(count > 1 for count in orders_per_customer.values()) / len(customers), 3) if customers else None, "at_risk_customers": sum(row.get("demo_segment") == "at_risk" for row in customers), "segments": segments, "monthly_trends": months, "top_products": top_products[:8], "campaign_performance": None}


def public_demo_catalog() -> tuple[list[dict], list[dict], list[dict]]:
    """Public product discovery can see only the explicitly synthetic local catalogue."""
    if settings.data_backend.lower() != "json" or not settings.demo_mode or not settings.synthetic_demo_data:
        return [], [], []
    products = demo_rows("products") or sample_rows("products")
    events = demo_rows("events")
    customers = demo_rows("customers")
    if not products:
        return [], [], []
    brands = ["Northline Studio", "Crimson Field", "Urban Signal", "Lane Form", "Nightshift Goods"]
    products = [{**product, "image_url": product.get("image_url") if str(product.get("image_url") or "").startswith("https://") else synthetic_product_image(product, index), "brand": product.get("brand") or brands[index % len(brands)], "rating": None, "rating_count": None, "seller_name": "STREETLANE Synthetic Catalogue", "seller_url": None} for index, product in enumerate(products)]
    return products, events, customers


def rank_public_products(products: list[dict], events: list[dict]) -> list[dict]:
    views, purchases = {}, {}
    for event in events:
        product_id = str(event.get("product_id") or "")
        kind = event.get("event_type")
        if kind in {"product_view", "view", "product_click", "click", "product_search"}:
            views[product_id] = views.get(product_id, 0) + 1
        if kind == "purchase":
            purchases[product_id] = purchases.get(product_id, 0) + int(event.get("quantity") or 1)
    enriched = []
    for product in products:
        enriched.append({**product, "view_count": views.get(str(product.get("id")), 0), "purchase_count": purchases.get(str(product.get("id")), 0), "ranking_label": "Synthetic demo activity estimate", "source_type": "synthetic_demo", "marketplace": "STREETLANE Synthetic Catalogue"})
    return enriched


@app.get("/api/public/discovery")
def public_product_discovery(
    request: Request = None,
    query: str = "", category: str = "", brand: str = "", min_price: float | None = None,
    max_price: float | None = None, min_rating: float | None = None, sort: str = "relevance",
    limit: int = 100, offset: int = 0, marketplace: str = "",
) -> dict:
    if request is not None:
        enforce_rate_limit(request, "public-marketplace-discovery", 40, 60)
    if len(query) > 200 or len(marketplace) > 100:
        raise HTTPException(status_code=422, detail="Search query or marketplace filter is too long.")
    products, events, customers = public_demo_catalog()
    ranked = rank_public_products(products, events)
    provider_statuses = marketplace_service.statuses()
    external_products = []
    # External provider costs and terms are respected: only explicit searches fan out.
    if query.strip():
        external_products, provider_statuses = marketplace_service.search(query.strip(), marketplace or None)
        if external_products:
            cached = data_store.read_collection("marketplace_products")
            by_id = {str(row.get("id")): row for row in cached if row.get("id")}
            by_id.update({str(row.get("id")): row for row in external_products if row.get("id")})
            data_store.write_collection("marketplace_products", list(by_id.values())[-2000:])
    external_ranked = [
        {**row, "seller_name": row.get("marketplace"), "view_count": 0, "purchase_count": 0,
         "ranking_label": "Provider listing; no external sales ranking supplied.", "source_type": "external_marketplace"}
        for row in external_products
    ]
    if external_ranked:
        # Once a real provider has returned products for this search, the primary
        # results contain provider listings only. Synthetic data remains clearly
        # separated and is not mixed into real product results.
        ranked = external_ranked
    else:
        ranked = ranked + external_ranked
    q = query.strip().casefold()
    selected = []
    for product in ranked:
        searchable = " ".join(str(product.get(key) or "") for key in ("name", "category", "subcategory", "brand", "description", "tags", "marketplace")).casefold()
        if q and q not in searchable:
            continue
        if marketplace and str(product.get("marketplace", "")).casefold().split(" · ")[0] != marketplace.casefold():
            continue
        if category and str(product.get("category", "")).casefold() != category.casefold():
            continue
        if brand and str(product.get("brand", "")).casefold() != brand.casefold():
            continue
        price, rating = product.get("price"), product.get("rating")
        if min_price is not None and (price is None or float(price) < min_price) or max_price is not None and (price is None or float(price) > max_price):
            continue
        if min_rating is not None and (rating is None or float(rating) < min_rating):
            continue
        text_score = sum(1 for token in q.split() if token and token in searchable)
        selected.append({**product, "relevance_score": text_score})
    if sort == "price_asc": selected.sort(key=lambda row: (float(row.get("price") or 0), str(row.get("id"))))
    elif sort == "price_desc": selected.sort(key=lambda row: (-float(row.get("price") or 0), str(row.get("id"))))
    elif sort == "popularity": selected.sort(key=lambda row: (-row["view_count"] - row["purchase_count"] * 3, str(row.get("id"))))
    elif sort == "rating": selected.sort(key=lambda row: (-float(row.get("rating") or 0), -int(row.get("rating_count") or 0)))
    else: selected.sort(key=lambda row: (-row["relevance_score"], -row["purchase_count"], -row["view_count"], str(row.get("id"))))
    categories = sorted({str(row.get("category")) for row in ranked if row.get("category")})
    brands = sorted({str(row.get("brand")) for row in ranked if row.get("brand")})
    by_sales = sorted(products and rank_public_products(products, events) or [], key=lambda row: (-row["purchase_count"], -row["view_count"], str(row.get("id"))))
    by_views = sorted(products and rank_public_products(products, events) or [], key=lambda row: (-row["view_count"], -row["purchase_count"], str(row.get("id"))))
    trending = sorted(products and rank_public_products(products, events) or [], key=lambda row: (-row["view_count"] - row["purchase_count"] * 2, str(row.get("id"))))
    clean = lambda rows: [{key: item.get(key) for key in ("id", "name", "description", "category", "subcategory", "brand", "price", "currency", "image_url", "rating", "rating_count", "seller_name", "seller_url", "availability", "marketplace", "view_count", "purchase_count", "ranking_label", "source_type", "source_fetched_at", "duplicate_count", "duplicate_group_id")} for item in rows]
    successful_sources = [row["provider"] for row in provider_statuses if row.get("status") in {"ok", "cached"}]
    rated_products = [row for row in products if row.get("rating") is not None]
    return {"products": clean(selected[max(0, offset):max(0, offset) + max(1, min(limit, 200))]), "total": len(selected), "categories": categories, "brands": brands, "best_selling": clean(by_sales[:8]), "most_purchased": clean(by_sales[:8]), "most_viewed": clean(by_views[:8]), "trending": clean(trending[:8]), "most_popular": clean(trending[:8]), "highest_rated": clean(sorted(rated_products, key=lambda row: (-float(row.get("rating")), -int(row.get("rating_count") or 0)))[:8]), "top_categories": [{"name": category_name, "products": sum(1 for row in products if row.get("category") == category_name), "purchases": sum(row["purchase_count"] for row in rank_public_products(products, events) if row.get("category") == category_name)} for category_name in sorted({str(row.get("category")) for row in products if row.get("category")})], "personas_available": bool(customers), "external_catalogues_available": bool(successful_sources), "external_sources": successful_sources, "provider_statuses": provider_statuses, "data_label": "External products are provider listings; demo products and activity rankings are synthetic estimates." if external_products else "Synthetic STREETLANE demo catalogue; marketplace providers require credentials and an explicit search."}


@app.get("/api/public/providers")
def public_marketplace_provider_status() -> dict:
    # Only non-secret readiness state is returned. Configured does not mean verified.
    return {"providers": marketplace_service.statuses()}


def flipkart_adapter():
    return next((adapter for adapter in marketplace_service.adapters if adapter.provider == "Flipkart"), None)


_flipkart_verification = {"status": "not_checked", "last_success": None, "last_attempt": None,
                         "products_available": 0, "detail": "Run a read-only product search to verify access."}


@app.get("/api/admin/integrations/flipkart/status")
def admin_flipkart_status(_user: dict = Depends(require_admin)) -> dict:
    adapter = flipkart_adapter()
    return {"configured": bool(adapter and adapter.configured), **_flipkart_verification}


@app.post("/api/admin/integrations/flipkart/verify")
def admin_flipkart_verify(_user: dict = Depends(require_admin)) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    adapter = flipkart_adapter()
    _flipkart_verification["last_attempt"] = now
    if not adapter or not adapter.configured:
        _flipkart_verification.update(status="credentials_missing", products_available=0,
                                      detail="Set FLIPKART_AFFILIATE_ID and FLIPKART_AFFILIATE_TOKEN in the project root .env, then restart the backend.")
        return {"configured": False, **_flipkart_verification}
    try:
        rows = adapter.search("streetwear")
        _flipkart_verification.update(status="verified" if rows else "verified_no_products",
                                      last_success=now, products_available=len(rows),
                                      detail=f"Flipkart accepted a read-only search and returned {len(rows)} product listings.")
    except ProviderError as error:
        if error.status_code == 429:
            status, detail = "rate_limited", "Flipkart rate limit reached. Wait before verifying again."
        elif error.status_code in {401, 403}:
            status, detail = "invalid_credentials", "Flipkart rejected the configured affiliate credentials or access."
        elif error.status_code is None:
            status, detail = "network_error", "The local backend could not reach the Flipkart API. Check network access and retry."
        else:
            status, detail = "provider_error", f"Flipkart API returned HTTP {error.status_code}. Provider response details were withheld."
        _flipkart_verification.update(status=status, products_available=0, detail=detail)
    except Exception:
        _flipkart_verification.update(status="provider_error", products_available=0,
                                      detail="Flipkart verification failed. Provider response details were withheld.")
    return {"configured": True, **_flipkart_verification}


@app.get("/api/public/flipkart/feeds")
def public_flipkart_feeds(request: Request) -> dict:
    enforce_rate_limit(request, "flipkart-feed", 20, 60)
    adapter = flipkart_adapter()
    if adapter is None or not adapter.configured:
        return {"configured": False, "categories": [], "status": "credentials_missing"}
    try:
        # Feed URLs embed the affiliate tracking identifier and expire. Keep
        # provider URLs on the backend and expose only category names.
        categories = [{"name": row["name"]} for row in adapter.feed_categories() if row.get("name")]
        return {"configured": True, "categories": categories, "status": "ok"}
    except Exception as error:
        raise HTTPException(status_code=502, detail="Flipkart feed listing is unavailable.") from error


@app.get("/api/public/flipkart/feeds/{category}")
def public_flipkart_feed_products(category: str, request: Request, limit: int = 100) -> dict:
    enforce_rate_limit(request, "flipkart-feed", 20, 60)
    adapter = flipkart_adapter()
    if adapter is None or not adapter.configured:
        return {"configured": False, "products": [], "status": "credentials_missing"}
    try:
        products = adapter.feed_products(category, max(1, min(limit, 500)))
        return {"configured": True, "products": products, "total": len(products), "status": "ok"}
    except ProviderError as error:
        if error.code == "category_not_found":
            raise HTTPException(status_code=404, detail="Flipkart feed category not found.") from error
        raise HTTPException(status_code=502, detail="Flipkart product feed is unavailable.") from error
    except Exception as error:
        raise HTTPException(status_code=502, detail="Flipkart product feed is unavailable.") from error


@app.get("/api/public/marketplaces/flipkart/products/{product_id}")
def public_flipkart_product_details(product_id: str, request: Request) -> dict:
    enforce_rate_limit(request, "public-flipkart-product", 30, 60)
    if not product_id.strip() or len(product_id) > 100:
        raise HTTPException(status_code=422, detail="Enter a valid Flipkart product ID.")
    adapter = flipkart_adapter()
    if not adapter or not adapter.configured:
        raise HTTPException(status_code=503, detail="Flipkart Affiliate credentials are not configured.")
    try:
        products = adapter.product_details(product_id)
    except ProviderError as error:
        raise HTTPException(status_code=502, detail="Flipkart product lookup failed; provider response details were withheld.") from error
    if not products:
        raise HTTPException(status_code=404, detail="Flipkart did not return that product ID.")
    product = products[0]
    product["source_fetched_at"] = datetime.now(timezone.utc).isoformat()
    return {"product": product}


@app.get("/api/public/flipkart/offers")
def public_flipkart_offers(request: Request, deals_today: bool = False) -> dict:
    enforce_rate_limit(request, "flipkart-offers", 10, 60)
    adapter = flipkart_adapter()
    if adapter is None or not adapter.configured:
        return {"configured": False, "offers": [], "status": "credentials_missing"}
    try:
        return {"configured": True, "offers": adapter.offers(deals_today), "status": "ok"}
    except Exception as error:
        raise HTTPException(status_code=502, detail="Flipkart offers are unavailable.") from error


@app.post("/api/public/providers/{provider}/test")
def test_public_marketplace_provider(provider: str, request: Request) -> dict:
    enforce_rate_limit(request, "marketplace-provider-test", 12, 3600)
    known = next((row for row in marketplace_service.statuses() if row["provider"].casefold() == provider.casefold()), None)
    if known is None:
        raise HTTPException(status_code=404, detail="Marketplace provider not found.")
    if not known["configured"]:
        return {"provider": known["provider"], "status": "credentials_missing", "detail": "Required server-side provider credentials are not configured.", "result_count": 0}
    products, statuses = marketplace_service.search("STREETLANE integration check", provider_filter=known["provider"])
    checked = next((row for row in statuses if row["provider"] == known["provider"]), known)
    return {"provider": checked["provider"], "status": checked["status"], "detail": checked["detail"], "result_count": len(products)}


@app.get("/api/public/demo-shoppers")
def public_demo_shoppers() -> list[dict]:
    _, _, customers = public_demo_catalog()
    return [{"id": row.get("id"), "name": f"Demo Shopper {str(row.get('id', '')).split('-')[-1]}", "segment": row.get("demo_segment", "demo")} for row in customers]


@app.get("/api/public/recommendations/{customer_id}")
def public_demo_recommendations(customer_id: str) -> dict:
    products, events, customers = public_demo_catalog()
    customer = next((row for row in customers if str(row.get("id")) == customer_id), None)
    if not customer:
        raise HTTPException(status_code=404, detail="Synthetic demo shopper not found.")
    recommendations = recommend_products(customer_id, products, events, limit=8)
    # Public demo payload contains only synthetic, product-level data; never return customer email/profile fields.
    purchases = [row for row in events if row.get("customer_id") == customer_id and row.get("event_type") == "purchase"]
    purchased_ids = {str(row.get("product_id")) for row in purchases}
    purchased = [row for row in products if str(row.get("id")) in purchased_ids]
    preferred_categories = {str(row.get("category")) for row in products if str(row.get("id")) in {str(event.get("product_id")) for event in events if event.get("customer_id") == customer_id}}
    similar = [row for row in products if row.get("category") in preferred_categories and str(row.get("id")) not in purchased_ids][:8]
    orders = demo_rows("orders")
    order_by_customer_product = {}
    for order in orders:
        for item in order.get("items", []):
            order_by_customer_product[(str(order.get("customer_id")), str(item.get("product_id")))] = str(order.get("id"))
    basket_events = [{**event, "order_id": event.get("order_id") or order_by_customer_product.get((str(event.get("customer_id")), str(event.get("product_id"))))} for event in events]
    together = []
    if purchased:
        together = frequently_bought_together(str(purchased[0].get("id")), products, basket_events, limit=6)
    products_by_id = {str(row.get("id")): row for row in products}
    search_history = [row.get("query") or products_by_id.get(str(row.get("product_id")), {}).get("category") for row in events if row.get("customer_id") == customer_id and row.get("event_type") == "product_search"]
    return {"shopper": {"id": customer_id, "display_name": f"Demo Shopper {customer_id.split('-')[-1]}", "segment": customer.get("demo_segment", "demo")}, "search_history": [query for query in search_history if query], "purchased_products": [{key: row.get(key) for key in ("id", "name", "category", "brand", "price", "image_url")} for row in purchased], "recommended_for_you": recommendations, "similar_products": similar, "frequently_bought_together": together, "trending_for_you": recommendations[:5], "data_label": "Synthetic demo personalization; not a real customer profile."}


@app.post("/api/public/demo-search")
def record_public_demo_search(body: DemoSearchRequest) -> dict:
    products, events, customers = public_demo_catalog()
    if not any(str(row.get("id")) == body.shopper_id for row in customers):
        raise HTTPException(status_code=404, detail="Synthetic demo shopper not found.")
    product_ids = {str(row.get("id")) for row in products}
    now = datetime.now(timezone.utc).isoformat()
    rows = demo_rows("events")
    for index, product_id in enumerate(dict.fromkeys(body.product_ids)):
        if product_id not in product_ids:
            continue
        rows.append({"id": f"demo-search-{uuid4().hex}-{index}", "customer_id": body.shopper_id, "event_type": "product_search", "product_id": product_id, "query": body.query, "timestamp": now})
    data_store.write_collection("demo_events", rows)
    return {"recorded": True, "synthetic": True}


@app.get("/api/public/products/{product_id}/similar")
def public_similar_products(product_id: str, limit: int = 6) -> dict:
    products, events, _ = public_demo_catalog()
    product = next((row for row in products if str(row.get("id")) == product_id), None)
    if not product:
        raise HTTPException(status_code=404, detail="Synthetic demo product not found.")
    related = [row for row in products if row.get("id") != product_id and (row.get("category") == product.get("category") or row.get("brand") == product.get("brand"))]
    related.sort(key=lambda row: (row.get("category") != product.get("category"), abs(float(row.get("price") or 0) - float(product.get("price") or 0))))
    return {"products": related[:max(1, min(limit, 20))], "data_label": "Synthetic demo catalogue"}


@app.post("/api/admin/import/{entity}")
async def import_admin_csv(entity: str, request: Request, _user: dict = Depends(require_admin)) -> dict:
    """Import one UTF-8 CSV file. Orders become purchase events for existing analytics."""
    if entity not in {"customers", "products", "orders"}:
        raise HTTPException(status_code=404, detail="Choose customers, products, or orders.")
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > 2_000_000:
        raise HTTPException(status_code=413, detail="CSV files must be 2 MB or smaller.")
    body = await request.body()
    if len(body) > 2_000_000:
        raise HTTPException(status_code=413, detail="CSV files must be 2 MB or smaller.")
    try:
        content = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="Save the CSV file as UTF-8 and try again.") from None
    try:
        result = import_csv(entity, content, data_store)
        if entity == "customers" and not settings.demo_mode:
            imported_customers = data_store.read_collection("customers")
            users = data_store.read_collection("users")
            users_by_id = {str(row.get("id")): index for index, row in enumerate(users) if row.get("id")}
            for customer in imported_customers:
                row = {**customer, "role": "customer"}
                customer_id = str(customer["id"])
                if customer_id in users_by_id:
                    users[users_by_id[customer_id]] = {**users[users_by_id[customer_id]], **row}
                else:
                    users_by_id[customer_id] = len(users)
                    users.append(row)
            data_store.write_collection("users", users)
        return result
    except CsvImportError as error:
        raise HTTPException(status_code=422, detail={"message": str(error), "errors": error.errors}) from error


@app.get("/api/admin/inventory/low-stock")
def admin_low_stock(threshold: int = 5, _user: dict = Depends(require_admin)) -> list[dict]:
    if threshold < 0 or threshold > 10000:
        raise HTTPException(status_code=422, detail="Stock threshold must be between 0 and 10000.")
    return [product for product in get_products() if int(product.get("stock", 0)) <= threshold]


@app.get("/api/admin/products")
def admin_products(_user: dict = Depends(require_admin)) -> list[dict]:
    return get_products()


@app.patch("/api/admin/products/{product_id}/stock")
def update_product_stock(product_id: str, request: StockUpdateRequest, _user: dict = Depends(require_admin)) -> dict:
    rows = data_store.read_collection("products")
    product = next((row for row in rows if row.get("id") == product_id), None)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")
    product["stock"] = request.stock
    data_store.write_collection("products", rows)
    return {"id": product_id, "stock": request.stock}


@app.get("/api/admin/orders")
def admin_orders(_user: dict = Depends(require_admin)) -> list[dict]:
    return data_store.read_collection("orders")[::-1]


@app.patch("/api/admin/orders/{order_id}/status")
def update_order_status(order_id: str, request: OrderStatusRequest, _user: dict = Depends(require_admin)) -> dict:
    rows = data_store.read_collection("orders")
    order = next((row for row in rows if row.get("id") == order_id), None)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    order["status"] = request.status
    data_store.write_collection("orders", rows)
    return {"id": order_id, "status": request.status}


@app.get("/api/admin/reports/sales.csv")
def export_sales_csv(_user: dict = Depends(require_admin)) -> StreamingResponse:
    summary = dashboard_summary(get_customers(), get_products(), data_store.read_collection("events"), data_store.read_collection("carts"))
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(("date", "sales_inr"))
    for row in summary["weekly_sales"]:
        writer.writerow((row["date"], row["sales"]))
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=streetlane-weekly-sales.csv"},
    )


@app.get("/api/admin/recommendations/evaluation")
def admin_recommendation_evaluation(_user: dict = Depends(require_admin)) -> dict:
    return {
        **evaluate_recommendations(get_products(), data_store.read_collection("events"), cutoff=5),
        "data_label": "Synthetic demo data" if settings.synthetic_demo_data else "Configured customer data",
    }


@app.get("/api/admin/customers/{customer_id}/export")
def export_customer_data(customer_id: str, owner: dict = Depends(require_tenant_owner)) -> dict:
    customer = next((row for row in admin_customer_rows() if str(row.get("id")) == customer_id), None)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    exported = {key: value for key, value in customer.items() if key not in {"password_hash", "password", "token_version"}}
    collections = {
        "events": "customer_id", "orders": "customer_id", "carts": "customer_id",
        "marketing_consents": "user_id", "consent_events": "customer_id",
        "campaign_logs": "customer_id", "recommendation_requests": "customer_id",
    }
    result = {"customer": exported}
    for collection, field in collections.items():
        result[collection] = [row for row in data_store.read_collection(collection) if str(row.get(field) or row.get("customer_id")) == customer_id]
    write_audit("customer.data_exported", owner["tenant_id"], details={"customer_id": customer_id})
    return {"tenant_id": owner["tenant_id"], "exported_at": datetime.now(timezone.utc).isoformat(), "data": result}


@app.delete("/api/admin/customers/{customer_id}/privacy")
def delete_customer_data(customer_id: str, owner: dict = Depends(require_tenant_owner)) -> dict:
    customer = next((row for row in admin_customer_rows() if str(row.get("id")) == customer_id), None)
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found.")
    if customer.get("role") == "owner":
        raise HTTPException(status_code=409, detail="Workspace owners must use account support to close their workspace.")
    collections = {
        "customers": ("id",), "users": ("id",), "events": ("customer_id",),
        "orders": ("customer_id", "user_id"), "carts": ("customer_id",),
        "marketing_consents": ("user_id", "customer_id"), "consent_events": ("customer_id",),
        "campaign_logs": ("customer_id",), "recommendation_requests": ("customer_id",),
        "account_tokens": ("user_id",),
    }
    for collection, fields in collections.items():
        rows = data_store.read_collection(collection)
        kept = [row for row in rows if not any(str(row.get(field) or "") == customer_id for field in fields)]
        if len(kept) != len(rows):
            data_store.write_collection(collection, kept)
    write_audit("customer.data_deleted", owner["tenant_id"], details={"customer_id": customer_id})
    return {"customer_id": customer_id, "deleted": True}


@app.get("/api/admin/recommendations/customer/{customer_id}")
def admin_customer_recommendations(customer_id: str, limit: int = 5, _user: dict = Depends(require_admin)) -> dict:
    if limit < 1 or limit > 10:
        raise HTTPException(status_code=422, detail="Limit must be between 1 and 10.")
    if customer_id not in {str(row.get("id")) for row in admin_customer_rows()}:
        raise HTTPException(status_code=404, detail="Customer not found.")
    products = recommend_products(customer_id, get_products(), data_store.read_collection("events"), limit=limit)
    record_recommendation_generation(customer_id, [str(item["id"]) for item in products])
    return {"customer_id": customer_id, "recommendations": products}


@app.get("/api/admin/campaigns")
def admin_campaigns(_user: dict = Depends(require_admin)) -> dict:
    result = campaign_manager.overview()
    states = {str(row.get("id")): row for row in ensure_tenant_campaigns()}
    result["campaigns"] = [{**campaign, "enabled": bool(states.get(campaign["id"], {}).get("enabled", False))} for campaign in result["campaigns"]]
    return result


def require_campaign_operator(request: Request, user: dict = Depends(require_admin)) -> dict:
    # The configured local system administrator is permitted to manage local
    # campaigns. Production require_admin already excludes the global admin role.
    if user.get("role") == "admin":
        return user
    if user.get("role") == "owner" and user.get("tenant_id"):
        if settings.email_verification_required and not user.get("email_verified", True):
            raise HTTPException(status_code=403, detail="Verify the workspace owner email before continuing.")
        return user
    if (
        user.get("id") == "local-admin"
        and settings.data_backend.lower() == "json"
        and local_admin_access_enabled(request)
    ):
        return user
    raise HTTPException(status_code=403, detail="Workspace owner permissions are required.")


def campaign_draft_scope(operator: dict):
    tenant_id = str(operator.get("tenant_id") or "local-demo")
    return tenant_id, set_scope(tenant_id)


@app.get("/api/admin/campaign-drafts")
def list_campaign_drafts(operator: dict = Depends(require_campaign_operator)) -> dict:
    tenant_id, token = campaign_draft_scope(operator)
    try:
        rows = data_store.read_collection("campaign_drafts")
        return {"campaigns": rows, "tenant_id": tenant_id, "delivery_enabled": False}
    finally:
        reset_scope(token)


@app.post("/api/admin/campaign-drafts", status_code=201)
def create_campaign_draft(body: CampaignDraftRequest, operator: dict = Depends(require_campaign_operator)) -> dict:
    if body.scheduled_at:
        try:
            datetime.fromisoformat(body.scheduled_at.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(status_code=422, detail="scheduled_at must be an ISO-8601 date/time.") from None
    tenant_id, token = campaign_draft_scope(operator)
    try:
        rows = data_store.read_collection("campaign_drafts")
        row = {"id": f"draft-{uuid4().hex}", "tenant_id": tenant_id, "name": body.name.strip(), "subject": body.subject.strip(), "content": body.content.strip(), "audience_segment": body.audience_segment.strip(), "audience_source": body.audience_source, "scheduled_at": body.scheduled_at, "status": "draft", "delivery_enabled": False, "created_at": datetime.now(timezone.utc).isoformat()}
        rows.append(row)
        data_store.write_collection("campaign_drafts", rows)
        write_audit("campaign.draft_created", tenant_id, details={"campaign_id": row["id"], "audience_segment": row["audience_segment"]})
        return row
    finally:
        reset_scope(token)


@app.patch("/api/admin/campaign-drafts/{campaign_id}")
def update_campaign_draft(campaign_id: str, body: CampaignDraftRequest, operator: dict = Depends(require_campaign_operator)) -> dict:
    if body.scheduled_at:
        try:
            datetime.fromisoformat(body.scheduled_at.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(status_code=422, detail="scheduled_at must be an ISO-8601 date/time.") from None
    tenant_id, token = campaign_draft_scope(operator)
    try:
        rows = data_store.read_collection("campaign_drafts")
        row = next((item for item in rows if item.get("id") == campaign_id), None)
        if not row:
            raise HTTPException(status_code=404, detail="Campaign draft not found in this workspace.")
        row.update({"name": body.name.strip(), "subject": body.subject.strip(), "content": body.content.strip(), "audience_segment": body.audience_segment.strip(), "audience_source": body.audience_source, "scheduled_at": body.scheduled_at, "updated_at": datetime.now(timezone.utc).isoformat()})
        row.pop("last_simulation", None)
        data_store.write_collection("campaign_drafts", rows)
        write_audit("campaign.draft_updated", tenant_id, details={"campaign_id": campaign_id})
        return row
    finally:
        reset_scope(token)


@app.delete("/api/admin/campaign-drafts/{campaign_id}")
def delete_campaign_draft(campaign_id: str, operator: dict = Depends(require_campaign_operator)) -> dict:
    tenant_id, token = campaign_draft_scope(operator)
    try:
        rows = data_store.read_collection("campaign_drafts")
        if not any(row.get("id") == campaign_id for row in rows):
            raise HTTPException(status_code=404, detail="Campaign draft not found in this workspace.")
        data_store.write_collection("campaign_drafts", [row for row in rows if row.get("id") != campaign_id])
        write_audit("campaign.draft_deleted", tenant_id, details={"campaign_id": campaign_id})
        return {"id": campaign_id, "deleted": True}
    finally:
        reset_scope(token)


@app.post("/api/admin/campaign-drafts/{campaign_id}/simulate")
def simulate_campaign_draft(campaign_id: str, operator: dict = Depends(require_campaign_operator)) -> dict:
    tenant_id, token = campaign_draft_scope(operator)
    try:
        rows = data_store.read_collection("campaign_drafts")
        campaign = next((row for row in rows if row.get("id") == campaign_id), None)
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign draft not found in this workspace.")
        if campaign.get("audience_source") == "synthetic_demo":
            reset_scope(token)
            token = set_scope(None)
            customers, events, products = demo_rows("customers"), demo_rows("events"), demo_rows("products")
            reset_scope(token)
            token = set_scope(tenant_id)
        else:
            customers, events, products = admin_customer_rows(), data_store.read_collection("events"), data_store.read_collection("products")
        if campaign.get("audience_segment") == "all":
            matched = len(customers)
        else:
            rfm = build_rfm(customers, events, products)
            matched = sum(1 for row in rfm if str(row.get("segment", "")).casefold() == str(campaign.get("audience_segment", "")).casefold())
        simulated_at = datetime.now(timezone.utc).isoformat()
        campaign["last_simulation"] = {"matched_customers": matched, "sent": 0, "simulated_at": simulated_at}
        campaign["updated_at"] = simulated_at
        data_store.write_collection("campaign_drafts", rows)
        write_audit("campaign.draft_simulated", tenant_id, details={"campaign_id": campaign_id, "matched_customers": matched})
        return {"campaign_id": campaign_id, "simulation": True, "delivery_enabled": False, "matched_customers": matched, "sent": 0, "open_rate": None, "click_rate": None, "content_preview": campaign.get("content"), "subject_preview": campaign.get("subject"), "scheduled_at": campaign.get("scheduled_at"), "simulated_at": simulated_at, "status": "draft", "detail": "Draft audience and content simulated. No email or SMS was sent."}
    finally:
        reset_scope(token)


@app.post("/api/admin/campaign-drafts/{campaign_id}/send", dependencies=[Depends(limit_campaign_run)])
def send_campaign_draft(campaign_id: str, body: CampaignDraftSendRequest, operator: dict = Depends(require_campaign_operator)) -> dict:
    if not body.confirm_send or body.confirmation_text != "SEND":
        raise HTTPException(status_code=400, detail="Explicitly confirm live sending by entering SEND.")
    if settings.campaign_test_mode or not settings.allow_live_campaigns:
        raise HTTPException(status_code=409, detail="Enable live campaign sending in local .env with CAMPAIGN_TEST_MODE=false and ALLOW_LIVE_CAMPAIGNS=true.")
    if not smtp_status(settings)["configured"]:
        raise HTTPException(status_code=409, detail="Configure SMTP before sending a campaign.")
    if not campaign_manager._run_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Another campaign send is already running.")
    tenant_id, token = campaign_draft_scope(operator)
    try:
        drafts = data_store.read_collection("campaign_drafts")
        campaign = next((row for row in drafts if row.get("id") == campaign_id), None)
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign draft not found in this workspace.")
        if campaign.get("audience_source") != "workspace":
            raise HTTPException(status_code=409, detail="Live sends are limited to registered STREETLANE accounts; synthetic audiences are blocked.")
        users = [row for row in data_store.read_collection("users") if row.get("role") == "customer" and not row.get("disabled_at")]
        if campaign.get("audience_segment") != "all":
            events = data_store.read_collection("events")
            segment_by_customer = {str(row["customer_id"]): row["segment"] for row in build_rfm(users, events, data_store.read_collection("products"))}
            users = [row for row in users if segment_by_customer.get(str(row.get("id")), "").casefold() == str(campaign.get("audience_segment", "")).casefold()]
        consents = data_store.read_collection("marketing_consents")
        consent_by_user = {}
        for consent in consents:
            if consent.get("channel") == "email":
                consent_by_user[str(consent.get("user_id") or consent.get("customer_id"))] = consent.get("consented") is True
        users = [row for row in users if row.get("marketing_consent") is True and consent_by_user.get(str(row.get("id")), False)]
        logs = data_store.read_collection("campaign_logs")
        already = {str(row.get("customer_id")) for row in logs if row.get("campaign_id") == campaign_id and row.get("status") in {"sent", "sending", "delivery_unknown"}}
        selected = [row for row in users if str(row.get("id")) not in already]
        if len(selected) > 1000:
            selected = selected[:1000]
        base_url = settings.public_api_url.strip().rstrip("/") or "http://localhost:8001"
        accepted = failed = uncertain = 0
        for customer in selected:
            customer_id = str(customer["id"])
            unsubscribe_token = sign_link(settings.jwt_secret_key, "unsubscribe", {"tenant_id": tenant_id, "shop_id": None, "campaign_id": campaign_id, "customer_id": customer_id, "jti": uuid4().hex}, timedelta(days=3650))
            unsubscribe_url = f"{base_url}/api/unsubscribe/{unsubscribe_token}"
            first_name = str(customer.get("name") or "there").strip().split(" ")[0]
            content = str(campaign.get("content") or "").replace("{{first_name}}", first_name).replace("{{unsubscribe_url}}", unsubscribe_url)
            subject = str(campaign.get("subject") or "STREETLANE update").replace("{{first_name}}", first_name)
            html_content = "<html><body><main>" + html.escape(content).replace("\n", "<br>") + f'<p><a href="{html.escape(unsubscribe_url, quote=True)}">Unsubscribe from marketing email</a></p></main></body></html>'
            entry = {"id": f"campaign-{uuid4().hex[:12]}", "campaign_id": campaign_id, "campaign_name": campaign.get("name"), "customer_id": customer_id, "customer_name": customer.get("name", "Customer"), "recipient": customer.get("email", ""), "subject": subject, "test_mode": False, "status": "sending", "timestamp": datetime.now(timezone.utc).isoformat()}
            logs.append(entry)
            data_store.write_collection("campaign_logs", logs)
            try:
                send_smtp_message(settings, str(customer.get("email") or ""), subject, content + "\n\nUnsubscribe: " + unsubscribe_url, html_content)
                entry.update({"status": "sent", "detail": "SMTP accepted the message; recipient delivery is not confirmed."})
                accepted += 1
            except SMTPDeliveryUnknown as error:
                entry.update({"status": "delivery_unknown", "detail": str(error)})
                uncertain += 1
            except (OSError, TimeoutError, ConnectionError) as error:
                entry.update({"status": "delivery_unknown", "detail": f"SMTP outcome needs review ({type(error).__name__}); do not retry without checking provider logs."})
                uncertain += 1
            except Exception as error:
                entry.update({"status": "failed", "detail": f"SMTP send failed ({type(error).__name__})."})
                failed += 1
            data_store.write_collection("campaign_logs", logs)
        now = datetime.now(timezone.utc).isoformat()
        campaign.update({"status": "sent" if accepted else "completed_without_acceptance", "last_send": {"eligible": len(selected), "accepted": accepted, "failed": failed, "delivery_unknown": uncertain, "at": now}})
        data_store.write_collection("campaign_drafts", drafts)
        write_audit("campaign.draft_live_send", tenant_id, details={"campaign_id": campaign_id, "eligible": len(selected), "accepted": accepted, "failed": failed, "delivery_unknown": uncertain})
        return {"campaign_id": campaign_id, "eligible": len(selected), "accepted": accepted, "failed": failed, "delivery_unknown": uncertain, "delivery_confirmed": 0, "status": campaign["status"]}
    finally:
        reset_scope(token)
        campaign_manager._run_lock.release()


def delivery_resolution_history(tenant_id: str | None) -> list[dict]:
    if hasattr(data_store, "sessions"):
        if not tenant_id:
            return []
        with data_store.sessions() as session:
            rows = session.query(CampaignDeliveryResolution).filter(
                CampaignDeliveryResolution.tenant_id == tenant_id,
            ).order_by(CampaignDeliveryResolution.created_at).all()
            return [{
                "id": row.id, "tenant_id": row.tenant_id,
                "campaign_log_id": row.campaign_log_id, "campaign_id": row.campaign_id,
                "customer_id": row.customer_id, "state": row.state, "note": row.note,
                "actor_id": row.actor_id, "confirmed_no_delivery": row.confirmed_no_delivery,
                "created_at": row.created_at.isoformat(),
            } for row in rows]
    rows = data_store.read_collection("campaign_delivery_resolutions")
    return [row for row in rows if not tenant_id or row.get("tenant_id") == tenant_id]


def append_delivery_resolution(event: dict) -> None:
    if hasattr(data_store, "sessions"):
        with data_store.sessions.begin() as session:
            session.add(CampaignDeliveryResolution(
                id=event["id"], tenant_id=event["tenant_id"],
                campaign_log_id=event["campaign_log_id"], campaign_id=event["campaign_id"],
                customer_id=event["customer_id"], state=event["state"], note=event["note"],
                actor_id=event["actor_id"], confirmed_no_delivery=event["confirmed_no_delivery"],
                created_at=datetime.fromisoformat(event["created_at"]),
            ))
        return
    rows = data_store.read_collection("campaign_delivery_resolutions")
    rows.append(event)
    data_store.write_collection("campaign_delivery_resolutions", rows)


@app.get("/api/admin/campaigns/delivery-unknown")
def list_unknown_campaign_deliveries(_operator: dict = Depends(require_campaign_operator)) -> dict:
    scope = current_scope()
    tenant_id = scope.tenant_id if scope else None
    history = delivery_resolution_history(tenant_id)
    history_by_attempt: dict[str, list[dict]] = {}
    for event in history:
        history_by_attempt.setdefault(str(event.get("campaign_log_id")), []).append(event)
    attempts = []
    for row in data_store.read_collection("campaign_logs"):
        if row.get("status") != "delivery_unknown":
            continue
        attempts.append({
            "id": str(row.get("id") or ""), "campaign_id": str(row.get("campaign_id") or ""),
            "campaign_name": str(row.get("campaign_name") or row.get("campaign_id") or "Campaign"),
            "customer_id": str(row.get("customer_id") or ""),
            "customer_name": str(row.get("customer_name") or "Customer"),
            "timestamp": row.get("timestamp"), "scheduled_run_id": row.get("scheduled_run_id"),
            "test_mode": bool(row.get("test_mode", True)),
            "resolution_history": history_by_attempt.get(str(row.get("id") or ""), []),
        })
    return {"attempts": attempts}


@app.post("/api/admin/campaigns/delivery-unknown/{attempt_id}/resolve")
def resolve_unknown_campaign_delivery(
    attempt_id: str,
    body: DeliveryResolutionRequest,
    operator: dict = Depends(require_campaign_operator),
) -> dict:
    scope = current_scope()
    tenant_id = str(operator.get("tenant_id") or (scope.tenant_id if scope else "local-demo"))
    rows = data_store.read_collection("campaign_logs")
    attempt = next((row for row in rows if str(row.get("id") or "") == attempt_id and row.get("status") == "delivery_unknown"), None)
    if attempt is None:
        raise HTTPException(status_code=404, detail="Unknown delivery attempt not found in this workspace.")
    if body.state == "confirmed_not_delivered" and not body.confirm_no_delivery:
        raise HTTPException(status_code=400, detail="Explicitly confirm the provider evidence shows this message was not delivered.")
    event = {
        "id": f"delivery-resolution-{uuid4().hex}", "tenant_id": tenant_id,
        "campaign_log_id": attempt_id, "campaign_id": str(attempt.get("campaign_id") or ""),
        "customer_id": str(attempt.get("customer_id") or ""), "state": body.state,
        "note": body.note.strip(), "actor_id": str(operator.get("id") or "local-admin"),
        "confirmed_no_delivery": body.state == "confirmed_not_delivered" and body.confirm_no_delivery,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    append_delivery_resolution(event)
    attempt["delivery_resolution"] = {
        "state": event["state"], "actor_id": event["actor_id"],
        "created_at": event["created_at"], "note": event["note"],
    }
    data_store.write_collection("campaign_logs", rows)
    write_audit("campaign.delivery_unknown_resolved", tenant_id, details={
        "attempt_id": attempt_id, "campaign_id": event["campaign_id"],
        "resolution": event["state"], "actor_id": event["actor_id"],
        "confirmed_no_delivery": event["confirmed_no_delivery"],
    })
    return {"attempt_id": attempt_id, "status": "delivery_unknown", "resolution": event}


@app.patch("/api/admin/campaigns/{campaign_id}/enabled")
def update_campaign_enabled(campaign_id: str, body: CampaignEnabledRequest, _user: dict = Depends(require_admin)) -> dict:
    if body.enabled:
        raise HTTPException(status_code=409, detail="Campaign delivery is disabled. Campaigns remain drafts or simulations.")
    if campaign_id not in CAMPAIGNS:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    rows = ensure_tenant_campaigns()
    campaign = next((row for row in rows if row.get("id") == campaign_id), None)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    campaign["enabled"] = body.enabled
    campaign["updated_at"] = datetime.now(timezone.utc).isoformat()
    data_store.write_collection("campaigns", rows)
    scope = current_scope()
    if scope:
        sync_shared_campaign_tenant(scope.tenant_id)
        write_audit("campaign.updated", scope.tenant_id, details={"campaign_id": campaign_id, "enabled": body.enabled})
    return {"campaign_id": campaign_id, "enabled": body.enabled}


@app.post("/api/admin/campaigns/{campaign_id}/retry")
def retry_scheduled_campaign(campaign_id: str, owner: dict = Depends(require_tenant_owner)) -> dict:
    raise HTTPException(status_code=409, detail="Campaign retries are disabled because email and SMS delivery are unavailable in simulation mode.")


@app.get("/api/admin/campaigns/send-log")
def admin_campaign_send_log(_user: dict = Depends(require_admin)) -> dict:
    return {"entries": campaign_manager.send_log()}


@app.post("/api/admin/campaigns/target-preview")
def preview_admin_campaign_target(body: CampaignTargetRequest, _user: dict = Depends(require_admin)) -> dict:
    try:
        return campaign_manager.preview_target(body.target_type, body.target_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@app.post("/api/admin/campaigns/target-run", dependencies=[Depends(limit_campaign_run)])
def run_admin_campaign_target(body: CampaignTargetRequest, _user: dict = Depends(require_admin)) -> dict:
    try:
        preview = campaign_manager.preview_target(body.target_type, body.target_id)
        audience = preview.get("customers", preview.get("recipients", []))
        count = len(audience) if isinstance(audience, list) else int(preview.get("candidate_count", preview.get("recipient_count", 0)))
        return {"simulation": True, "delivery_enabled": False, "channel_delivery": "disabled", "target_type": body.target_type, "target_id": body.target_id, "matched_customers": count, "sent": 0, "open_rate": None, "click_rate": None, "detail": "Audience simulation completed. No email or SMS was sent."}
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.post("/api/admin/campaigns/target-send", dependencies=[Depends(limit_campaign_run)])
def send_admin_campaign_target(body: CampaignTargetSendRequest, operator: dict = Depends(require_campaign_operator)) -> dict:
    if not body.confirm_send or body.confirmation_text != "SEND":
        raise HTTPException(status_code=400, detail="Explicitly confirm live sending by entering SEND.")
    try:
        result = campaign_manager.run_live_target(body.target_type, body.target_id)
        scope = current_scope()
        write_audit("campaign.live_send_requested", str(operator.get("tenant_id") or (scope.tenant_id if scope else "local-demo")), details={"target_type": body.target_type, "target_id": body.target_id, "sent": result.get("summary", {}).get("sent", 0)})
        return result
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.get("/api/admin/campaigns/{campaign_id}/preview")
def preview_admin_campaign(campaign_id: str, _user: dict = Depends(require_admin)) -> dict:
    try:
        return campaign_manager.preview_campaign(campaign_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@app.post("/api/admin/campaigns/reset-test-log")
def reset_admin_campaign_test_log(_user: dict = Depends(require_admin)) -> dict:
    try:
        return campaign_manager.reset_test_log()
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.post("/api/admin/campaigns/test-email", dependencies=[Depends(limit_campaign_send)])
def send_admin_test_email(_user: dict = Depends(require_admin)) -> dict:
    raise HTTPException(status_code=409, detail="Email delivery is disabled. Use campaign simulation instead.")


LOCAL_ADMIN_ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173"}


def require_local_admin_origin(origin: str | None, request: Request | None = None) -> None:
    if settings.app_env.lower() == "production" and request is not None:
        expected_origin = f"https://{request.url.netloc}"
        if request.url.scheme == "https" and origin == expected_origin:
            return
    elif origin in LOCAL_ADMIN_ORIGINS:
        return
    raise HTTPException(status_code=403, detail="Manual test email is available only from the admin dashboard origin.")


@app.post("/api/admin/campaigns/manual-test-email")
def send_manual_admin_test_email(
    body: ManualTestEmailRequest,
    http_request: Request,
    origin: str | None = Header(default=None),
    _user: dict = Depends(require_admin),
    _rate_limit: None = Depends(limit_campaign_send),
) -> dict:
    raise HTTPException(status_code=409, detail="Email delivery is disabled. No email was sent.")


@app.post("/api/admin/campaigns/{campaign_id}/run", dependencies=[Depends(limit_campaign_run)])
def run_admin_campaign(campaign_id: str, _user: dict = Depends(require_admin)) -> dict:
    try:
        preview = campaign_manager.preview_campaign(campaign_id)
        recipient_count = preview.get("candidate_count", preview.get("recipient_count"))
        if recipient_count is None:
            recipient_count = len(preview.get("recipients", []))
        return {"campaign_id": campaign_id, "simulation": True, "delivery_enabled": False, "channel_delivery": "disabled", "matched_customers": int(recipient_count), "sent": 0, "open_rate": None, "click_rate": None, "detail": "Campaign preview simulated. No email or SMS was sent."}
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
