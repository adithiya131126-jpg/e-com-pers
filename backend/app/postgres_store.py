"""PostgreSQL implementation of the existing collection data-store contract."""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import delete, func, inspect, select, text
from sqlalchemy.orm import sessionmaker

from app.models import (
    CampaignLog,
    Cart,
    CartItem,
    CollectionDocument,
    CustomerEvent,
    MarketingConsent,
    Order,
    OrderItem,
    Product,
    ProductReview,
    Shop,
    Tenant,
    User,
    Wishlist,
)
from app.tenancy import current_scope


def as_datetime(value):
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


class SQLAlchemyDataStore:
    """Keep current app services compatible while persisting a relational mirror."""

    def __init__(self, sessions: sessionmaker):
        self.sessions = sessions
        self.engine = sessions.kw.get("bind")

    def ping(self) -> None:
        if self.engine is None:
            raise RuntimeError("PostgreSQL engine is not configured.")
        with self.engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    def schema_ready(self) -> bool:
        if self.engine is None:
            return False
        if not inspect(self.engine).has_table("alembic_version"):
            return False
        with self.engine.connect() as connection:
            revision = connection.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar_one_or_none()
        return revision == "20261230_0005"

    def read_collection(self, name: str) -> list[dict]:
        with self.sessions() as session:
            scope = current_scope()
            query = select(CollectionDocument).where(CollectionDocument.collection == name)
            if scope:
                query = query.where(CollectionDocument.tenant_id == scope.tenant_id)
                if scope.shop_id:
                    query = query.where(CollectionDocument.shop_id == scope.shop_id)
            rows = session.scalars(
                query.order_by(CollectionDocument.position, CollectionDocument.id)
            ).all()
            return [row.payload for row in rows]

    def write_collection(self, name: str, rows: list[dict]) -> None:
        scope = current_scope()
        with self.sessions.begin() as session:
            if name == "tenants":
                for row in rows:
                    tenant_id = str(row.get("id") or "")
                    if tenant_id:
                        session.merge(Tenant(
                            id=tenant_id, name=str(row.get("name") or ""),
                            created_at=as_datetime(row.get("created_at")) or datetime.now().astimezone(),
                        ))
            elif name == "shops":
                for row in rows:
                    tenant_id = str(row.get("tenant_id") or (scope.tenant_id if scope else ""))
                    shop_id = str(row.get("id") or "")
                    if tenant_id and shop_id:
                        session.merge(Shop(
                            tenant_id=tenant_id, id=shop_id,
                            name=str(row.get("name") or ""),
                            status=str(row.get("status") or "pending_verification"),
                            created_at=as_datetime(row.get("created_at")) or datetime.now().astimezone(),
                        ))
                if scope:
                    retained_ids = [str(row.get("id")) for row in rows if row.get("id")]
                    stale_shops = delete(Shop).where(Shop.tenant_id == scope.tenant_id)
                    if retained_ids:
                        stale_shops = stale_shops.where(Shop.id.not_in(retained_ids))
                    session.execute(stale_shops)
            previous_query = select(CollectionDocument.payload).where(CollectionDocument.collection == name)
            delete_query = delete(CollectionDocument).where(CollectionDocument.collection == name)
            if scope:
                previous_query = previous_query.where(CollectionDocument.tenant_id == scope.tenant_id)
                delete_query = delete_query.where(CollectionDocument.tenant_id == scope.tenant_id)
                if scope.shop_id:
                    previous_query = previous_query.where(CollectionDocument.shop_id == scope.shop_id)
                    delete_query = delete_query.where(CollectionDocument.shop_id == scope.shop_id)
            previous_rows = list(session.scalars(previous_query).all())
            session.execute(delete_query)
            session.add_all([
                CollectionDocument(
                    collection=name,
                    document_id=self._document_id(name, row),
                    tenant_id=scope.tenant_id if scope else str(row.get("tenant_id") or "legacy"),
                    shop_id=(scope.shop_id or row.get("shop_id")) if scope else row.get("shop_id"),
                    position=index,
                    payload={**row, **({"tenant_id": scope.tenant_id} if scope else {}), **({"shop_id": scope.shop_id} if scope and scope.shop_id else {})},
                )
                for index, row in enumerate(rows)
            ])
            # Tenant-owned records stay in the scope-aware compatibility table until
            # every normalized domain table has tenant and shop foreign keys.
            if scope is None:
                self._mirror_domain_rows(session, name, rows, previous_rows)

    def insert_shop_integration_event(
        self, event: dict, purchase_line: dict | None = None,
        product_update: dict | None = None,
    ) -> bool:
        """Atomically deduplicate a shop event and persist related domain documents."""
        scope = current_scope()
        if not scope or not scope.tenant_id or not scope.shop_id:
            raise RuntimeError("Shop integration events require an authenticated tenant and shop scope.")
        dialect = self.engine.dialect.name
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        elif dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
        else:
            raise RuntimeError("Atomic shop event ingestion requires PostgreSQL or SQLite.")

        with self.sessions.begin() as session:
            position = session.scalar(select(func.coalesce(func.max(CollectionDocument.position), -1) + 1).where(
                CollectionDocument.collection == "events",
                CollectionDocument.tenant_id == scope.tenant_id,
                CollectionDocument.shop_id == scope.shop_id,
            )) or 0
            statement = insert(CollectionDocument).values(
                collection="events", tenant_id=scope.tenant_id, shop_id=scope.shop_id,
                document_id=str(event["id"]), position=position,
                payload={**event, "tenant_id": scope.tenant_id, "shop_id": scope.shop_id},
            ).on_conflict_do_nothing(index_elements=[
                CollectionDocument.collection, CollectionDocument.document_id,
                CollectionDocument.tenant_id, CollectionDocument.shop_id,
            ]).returning(CollectionDocument.id)
            if session.scalar(statement) is None:
                return False

            if purchase_line:
                order_id = str(purchase_line["order_id"])
                if dialect == "postgresql":
                    lock_key = f"shop-order:{scope.tenant_id}:{scope.shop_id}:{order_id}"
                    session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": lock_key})
                order = session.scalar(select(CollectionDocument).where(
                    CollectionDocument.collection == "orders",
                    CollectionDocument.document_id == order_id,
                    CollectionDocument.tenant_id == scope.tenant_id,
                    CollectionDocument.shop_id == scope.shop_id,
                ).with_for_update())
                if order is None:
                    payload = {
                        "id": order_id, "customer_id": purchase_line["customer_id"],
                        "status": "demo_complete", "currency": purchase_line["currency"],
                        "created_at": purchase_line["created_at"], "total": 0, "items": [],
                        "tenant_id": scope.tenant_id, "shop_id": scope.shop_id,
                    }
                    order_position = session.scalar(select(func.coalesce(func.max(CollectionDocument.position), -1) + 1).where(
                        CollectionDocument.collection == "orders",
                        CollectionDocument.tenant_id == scope.tenant_id,
                        CollectionDocument.shop_id == scope.shop_id,
                    )) or 0
                    order = CollectionDocument(
                        collection="orders", tenant_id=scope.tenant_id, shop_id=scope.shop_id,
                        document_id=order_id, position=order_position, payload=payload,
                    )
                    session.add(order)
                elif str(order.payload.get("customer_id")) != str(purchase_line["customer_id"]):
                    raise ValueError("The order ID is already assigned to another customer.")
                payload = dict(order.payload)
                items = list(payload.get("items") or [])
                purchase_event_id = str(purchase_line["purchase_event_id"])
                if not any(str(item.get("purchase_event_id")) == purchase_event_id for item in items):
                    items.append({key: value for key, value in purchase_line.items() if key not in {"order_id", "customer_id", "currency", "created_at"}})
                    payload["items"] = items
                    payload["total"] = round(sum(float(item.get("unit_price") or 0) * int(item.get("quantity") or 1) for item in items), 2)
                    payload["currency"] = purchase_line["currency"]
                    order.payload = payload
            if product_update:
                product_id = str(product_update["id"])
                product_document = session.scalar(select(CollectionDocument).where(
                    CollectionDocument.collection == "products",
                    CollectionDocument.document_id == product_id,
                    CollectionDocument.tenant_id == scope.tenant_id,
                    CollectionDocument.shop_id == scope.shop_id,
                ).with_for_update())
                if product_document is None:
                    product_position = session.scalar(select(func.coalesce(func.max(CollectionDocument.position), -1) + 1).where(
                        CollectionDocument.collection == "products",
                        CollectionDocument.tenant_id == scope.tenant_id,
                        CollectionDocument.shop_id == scope.shop_id,
                    )) or 0
                    session.add(CollectionDocument(
                        collection="products", tenant_id=scope.tenant_id, shop_id=scope.shop_id,
                        document_id=product_id, position=product_position,
                        payload={**product_update, "tenant_id": scope.tenant_id, "shop_id": scope.shop_id},
                    ))
                else:
                    product_document.payload = {
                        **product_update, "tenant_id": scope.tenant_id, "shop_id": scope.shop_id,
                    }
        return True

    def upsert_shop_document(self, collection: str, row: dict) -> bool:
        """Atomically upsert one tenant/shop-scoped integration document."""
        scope = current_scope()
        if collection not in {"customers", "users", "products"}:
            raise ValueError("Unsupported shop document collection.")
        if not scope or not scope.tenant_id or not scope.shop_id:
            raise RuntimeError("Shop document upserts require an authenticated tenant and shop scope.")
        document_id = str(row.get("id") or "")
        if not document_id:
            raise ValueError("A stable shop document ID is required.")
        dialect = self.engine.dialect.name
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        elif dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
        else:
            raise RuntimeError("Atomic shop upserts require PostgreSQL or SQLite.")

        with self.sessions.begin() as session:
            email = str(row.get("email") or "").strip().casefold()
            if email:
                if dialect == "postgresql":
                    lock_key = f"shop-email:{scope.tenant_id}:{scope.shop_id}:{email}"
                    session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": lock_key})
                email_owner = session.scalar(select(CollectionDocument.id).where(
                    CollectionDocument.collection == collection,
                    CollectionDocument.tenant_id == scope.tenant_id,
                    CollectionDocument.shop_id == scope.shop_id,
                    CollectionDocument.document_id != document_id,
                    CollectionDocument.payload["email"].as_string() == email,
                ).limit(1))
                if email_owner is not None:
                    raise ValueError("Email is already assigned to another customer.")
            existing = session.scalar(select(CollectionDocument.id).where(
                CollectionDocument.collection == collection,
                CollectionDocument.tenant_id == scope.tenant_id,
                CollectionDocument.shop_id == scope.shop_id,
                CollectionDocument.document_id == document_id,
            ))
            created = existing is None
            position = session.scalar(select(func.coalesce(func.max(CollectionDocument.position), -1) + 1).where(
                CollectionDocument.collection == collection,
                CollectionDocument.tenant_id == scope.tenant_id,
                CollectionDocument.shop_id == scope.shop_id,
            )) or 0 if created else None
            statement = insert(CollectionDocument).values(
                collection=collection, tenant_id=scope.tenant_id, shop_id=scope.shop_id,
                document_id=document_id, position=position or 0,
                payload={**row, "tenant_id": scope.tenant_id, "shop_id": scope.shop_id},
            ).on_conflict_do_update(
                index_elements=[CollectionDocument.collection, CollectionDocument.document_id,
                                CollectionDocument.tenant_id, CollectionDocument.shop_id],
                set_={"payload": {**row, "tenant_id": scope.tenant_id, "shop_id": scope.shop_id}},
            )
            session.execute(statement)
            return created

    @staticmethod
    def _document_id(name: str, row: dict) -> str:
        if name == "carts":
            return f"{row.get('customer_id', '')}:{row.get('product_id', '')}"
        return str(row.get("id") or row.get("customer_id") or uuid4().hex)

    def _mirror_domain_rows(self, session, name: str, rows: list[dict], previous_rows: list[dict]) -> None:
        """Maintain queryable domain tables used by future application services."""
        if name in {"customers", "users"}:
            role = "customer" if name == "customers" else None
            for row in rows:
                user_id = str(row.get("id") or row.get("user_id") or "")
                email = str(row.get("email") or "").strip().casefold()
                if not user_id or not email:
                    continue
                user = session.get(User, user_id)
                if user is None:
                    user = User(id=user_id, email=email, name=str(row.get("name") or ""))
                    session.add(user)
                user.email = email
                user.name = str(row.get("name") or user.name)
                user.city = str(row.get("city") or "")
                user.interests = row.get("interests") or []
                user.is_inactive = bool(row.get("is_inactive", False))
                user.tenant_id = row.get("tenant_id")
                user.created_at = as_datetime(row.get("created_at")) or user.created_at
                user.last_active_at = as_datetime(row.get("last_active_at"))
                user.profile_data = row
                if role:
                    user.role = role
                elif row.get("role") in {"admin", "customer", "owner"}:
                    user.role = row["role"]
                    user.password_hash = row.get("password_hash")
        elif name == "products":
            for row in rows:
                product_id = str(row.get("id") or "")
                if not product_id:
                    continue
                product = session.get(Product, product_id)
                if product is None:
                    product = Product(id=product_id, name=str(row.get("name") or ""), category=str(row.get("category") or ""), price=row.get("price") or 0)
                    session.add(product)
                for field in ("name", "category", "subcategory", "price", "description", "tags", "image_url", "tone", "stock"):
                    if field in row:
                        setattr(product, field, row[field])
                product.product_data = row
        elif name == "events":
            for row in rows:
                event_id = str(row.get("id") or "")
                customer_id = str(row.get("customer_id") or "")
                if not event_id or not customer_id or session.get(CustomerEvent, event_id):
                    continue
                session.add(CustomerEvent(
                    id=event_id,
                    customer_id=customer_id,
                    product_id=row.get("product_id"),
                    event_type=str(row.get("event_type") or "unknown"),
                    timestamp=as_datetime(row.get("timestamp")) or datetime.now().astimezone(),
                    amount=row.get("amount"),
                    event_data=row,
                ))
        elif name == "carts":
            current_customers = {
                str(row.get("customer_id") or "") for row in [*previous_rows, *rows]
            }
            carts = session.scalars(select(Cart).where(Cart.user_id.in_(current_customers))).all() if current_customers else []
            cart_ids = [cart.id for cart in carts]
            if cart_ids:
                session.execute(delete(CartItem).where(CartItem.cart_id.in_(cart_ids)))
            carts_by_user = {cart.user_id: cart for cart in carts}
            for row in rows:
                customer_id = str(row.get("customer_id") or "")
                product_id = str(row.get("product_id") or "")
                if not customer_id or not product_id:
                    continue
                cart = carts_by_user.get(customer_id)
                if cart is None:
                    cart = Cart(user_id=customer_id)
                    session.add(cart)
                    session.flush()
                    carts_by_user[customer_id] = cart
                session.add(CartItem(
                    cart_id=cart.id,
                    product_id=product_id,
                    quantity=int(row.get("quantity") or 1),
                    added_at=as_datetime(row.get("added_at")) or datetime.now().astimezone(),
                    item_data=row,
                ))
        elif name == "campaign_logs":
            for row in rows:
                log_id = str(row.get("id") or "")
                if not log_id:
                    continue
                log = session.get(CampaignLog, log_id)
                if log is None:
                    log = CampaignLog(id=log_id, campaign_id="unknown", status="unknown")
                    session.add(log)
                log.campaign_id = str(row.get("campaign_id") or "unknown")
                log.customer_id = row.get("customer_id")
                log.recipient = str(row.get("recipient") or "")
                log.status = str(row.get("status") or "unknown")
                log.subject = str(row.get("subject") or "")
                log.detail = str(row.get("detail") or "")
                log.timestamp = as_datetime(row.get("timestamp")) or datetime.now().astimezone()
                log.test_mode = bool(row.get("test_mode", True))
                log.log_data = row
        elif name == "orders":
            for row in rows:
                order_id = str(row.get("id") or "")
                user_id = str(row.get("customer_id") or row.get("user_id") or "")
                if not order_id or not user_id:
                    continue
                order = session.get(Order, order_id)
                if order is None:
                    order = Order(id=order_id, user_id=user_id)
                    session.add(order)
                    session.flush()
                order.user_id = user_id
                order.status = str(row.get("status") or "demo_complete")
                order.currency = str(row.get("currency") or "INR")
                order.total = row.get("total") or 0
                order.subtotal = row.get("total") or 0
                order.created_at = as_datetime(row.get("created_at")) or datetime.now().astimezone()
                session.execute(delete(OrderItem).where(OrderItem.order_id == order_id))
                for item in row.get("items", []):
                    if not item.get("product_id"):
                        continue
                    session.add(OrderItem(
                        order_id=order_id,
                        product_id=item["product_id"],
                        product_name=str(item.get("product_name") or ""),
                        unit_price=item.get("unit_price") or 0,
                        quantity=int(item.get("quantity") or 1),
                    ))
        elif name == "wishlists":
            customer_ids = {
                str(row.get("customer_id") or row.get("user_id") or "")
                for row in [*previous_rows, *rows]
            }
            customer_ids.discard("")
            if customer_ids:
                session.execute(delete(Wishlist).where(Wishlist.user_id.in_(customer_ids)))
            for row in rows:
                user_id = str(row.get("customer_id") or row.get("user_id") or "")
                product_id = str(row.get("product_id") or "")
                if user_id and product_id:
                    session.add(Wishlist(user_id=user_id, product_id=product_id, created_at=as_datetime(row.get("created_at")) or datetime.now().astimezone()))
        elif name == "product_reviews":
            for row in rows:
                user_id = str(row.get("customer_id") or row.get("user_id") or "")
                product_id = str(row.get("product_id") or "")
                if not user_id or not product_id:
                    continue
                review = session.scalar(select(ProductReview).where(
                    ProductReview.user_id == user_id,
                    ProductReview.product_id == product_id,
                ))
                if review is None:
                    review = ProductReview(user_id=user_id, product_id=product_id, rating=int(row.get("rating") or 1))
                    session.add(review)
                review.rating = int(row.get("rating") or 1)
                review.title = str(row.get("title") or "")
                review.body = str(row.get("body") or "")
                review.approved = bool(row.get("approved", False))
        elif name == "marketing_consents":
            for row in rows:
                user_id = str(row.get("user_id") or "")
                channel = str(row.get("channel") or "email")
                if not user_id:
                    continue
                consent = session.scalar(select(MarketingConsent).where(
                    MarketingConsent.user_id == user_id,
                    MarketingConsent.channel == channel,
                ))
                if consent is None:
                    consent = MarketingConsent(
                        user_id=user_id,
                        channel=channel,
                        consented=bool(row.get("consented", False)),
                    )
                    session.add(consent)
                consent.user_id = user_id
                consent.channel = channel
                consent.consented = bool(row.get("consented", False))
                consent.consented_at = as_datetime(row.get("consented_at"))
                consent.source = str(row.get("source") or "registration")
