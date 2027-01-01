
"""Add shared coordination tables and relational tenant boundaries.

Revision ID: 20261229_0004
Revises: 20261229_0003
"""

from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa

from app.models import Base, CampaignSchedule, RateLimitBucket, Shop, Tenant

# PostgreSQL RLS is intentionally not enabled in this migration. Current owner
# analytics and tenant bootstrap use explicit unscoped system reads, and runtime
# sessions have not yet been split from migration/table-owner credentials. Adding
# a GUC-based policy before that separation would create a false security boundary.
# Tenant FKs and composite shop FKs enforce ownership integrity in this revision.

revision = "20261229_0004"
down_revision = "20261229_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    # Create only new tables. Existing tenant and shop data are preserved.
    Base.metadata.create_all(
        bind=bind,
        tables=[
            Tenant.__table__,
            Shop.__table__,
            RateLimitBucket.__table__,
            CampaignSchedule.__table__,
        ],
    )

    inspector = sa.inspect(bind)
    now = datetime.now(timezone.utc)

    tenant_ids = {"legacy"}
    tenant_names = {"legacy": "Legacy workspace"}

    if inspector.has_table("collection_documents"):
        tenant_ids.update(
            str(value)
            for value in bind.execute(
                sa.text(
                    "SELECT DISTINCT tenant_id "
                    "FROM collection_documents "
                    "WHERE tenant_id IS NOT NULL"
                )
            ).scalars()
        )

        tenant_docs = bind.execute(
            sa.text(
                "SELECT payload FROM collection_documents "
                "WHERE collection = 'tenants'"
            )
        ).scalars()

        for payload in tenant_docs:
            body = payload if isinstance(payload, dict) else {}

            if body.get("id"):
                tenant_id = str(body["id"])
                tenant_ids.add(tenant_id)
                tenant_names[tenant_id] = str(body.get("name") or "")

    if inspector.has_table("users"):
        tenant_ids.update(
            str(value)
            for value in bind.execute(
                sa.text(
                    "SELECT DISTINCT tenant_id FROM users "
                    "WHERE tenant_id IS NOT NULL"
                )
            ).scalars()
        )

    tenant_table = Tenant.__table__

    existing_tenants = set(
        bind.execute(sa.select(tenant_table.c.id)).scalars()
    )

    bind.execute(
        tenant_table.insert(),
        [
            {
                "id": tenant_id,
                "name": tenant_names.get(tenant_id, ""),
                "created_at": now,
            }
            for tenant_id in tenant_ids - existing_tenants
        ],
    )

    # Fill Shop parents before attaching the composite document FK.
    shop_table = Shop.__table__

    existing_shops = set(
        bind.execute(
            sa.select(shop_table.c.tenant_id, shop_table.c.id)
        ).all()
    )

    shop_rows = []

    if inspector.has_table("collection_documents"):
        docs = bind.execute(
            sa.text(
                "SELECT tenant_id, shop_id, payload "
                "FROM collection_documents "
                "WHERE shop_id IS NOT NULL AND shop_id <> ''"
            )
        ).all()

        for tenant_id, shop_id, payload in docs:
            key = (str(tenant_id), str(shop_id))

            if key in existing_shops:
                continue

            body = payload if isinstance(payload, dict) else {}

            shop_rows.append(
                {
                    "tenant_id": key[0],
                    "id": key[1],
                    "name": str(body.get("name") or "Legacy shop"),
                    "status": str(body.get("status") or "connected"),
                    "created_at": now,
                }
            )

            existing_shops.add(key)

    if shop_rows:
        bind.execute(shop_table.insert(), shop_rows)

    # Corrected collection_documents migration.
    if inspector.has_table("collection_documents"):

        foreign_keys = {
            item.get("name")
            for item in sa.inspect(bind).get_foreign_keys(
                "collection_documents"
            )
        }

        if bind.dialect.name == "sqlite":

            # Step 1: Make shop_id nullable first.
            with op.batch_alter_table(
                "collection_documents"
            ) as batch:
                batch.alter_column(
                    "shop_id",
                    existing_type=sa.String(length=80),
                    nullable=True,
                    existing_nullable=False,
                )

            # Step 2: Convert empty shop IDs to NULL.
            bind.execute(
                sa.text(
                    "UPDATE collection_documents "
                    "SET shop_id = NULL WHERE shop_id = ''"
                )
            )

            # Step 3: Create foreign keys.
            with op.batch_alter_table(
                "collection_documents"
            ) as batch:

                if "fk_collection_documents_tenant" not in foreign_keys:
                    batch.create_foreign_key(
                        "fk_collection_documents_tenant",
                        "tenants",
                        ["tenant_id"],
                        ["id"],
                        ondelete="CASCADE",
                    )

                if "fk_collection_documents_shop" not in foreign_keys:
                    batch.create_foreign_key(
                        "fk_collection_documents_shop",
                        "shops",
                        ["tenant_id", "shop_id"],
                        ["tenant_id", "id"],
                        ondelete="CASCADE",
                    )

        else:

            # Step 1: Make shop_id nullable first.
            op.alter_column(
                "collection_documents",
                "shop_id",
                existing_type=sa.String(length=80),
                nullable=True,
                existing_nullable=False,
            )

            # Step 2: Convert empty shop IDs to NULL.
            bind.execute(
                sa.text(
                    "UPDATE collection_documents "
                    "SET shop_id = NULL WHERE shop_id = ''"
                )
            )

            # Step 3: Create foreign keys.
            if "fk_collection_documents_tenant" not in foreign_keys:
                op.create_foreign_key(
                    "fk_collection_documents_tenant",
                    "collection_documents",
                    "tenants",
                    ["tenant_id"],
                    ["id"],
                    ondelete="CASCADE",
                )

            if "fk_collection_documents_shop" not in foreign_keys:
                op.create_foreign_key(
                    "fk_collection_documents_shop",
                    "collection_documents",
                    "shops",
                    ["tenant_id", "shop_id"],
                    ["tenant_id", "id"],
                    ondelete="CASCADE",
                )

    # User tenant foreign key.
    if inspector.has_table("users"):

        user_fks = {
            item.get("name")
            for item in sa.inspect(bind).get_foreign_keys("users")
        }

        if "fk_users_tenant_id_tenants" not in user_fks:

            if bind.dialect.name == "sqlite":

                with op.batch_alter_table("users") as batch:
                    batch.create_foreign_key(
                        "fk_users_tenant_id_tenants",
                        "tenants",
                        ["tenant_id"],
                        ["id"],
                        ondelete="SET NULL",
                    )

            else:

                op.create_foreign_key(
                    "fk_users_tenant_id_tenants",
                    "users",
                    "tenants",
                    ["tenant_id"],
                    ["id"],
                    ondelete="SET NULL",
                )


def downgrade() -> None:
    raise RuntimeError(
        "Shared coordination and tenant constraints cannot be downgraded "
        "automatically without risking data loss; restore a verified backup."
    )
