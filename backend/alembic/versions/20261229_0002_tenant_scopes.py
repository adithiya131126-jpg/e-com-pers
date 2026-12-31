"""Add tenant/shop ownership to compatibility records."""

from alembic import op
import sqlalchemy as sa


revision = "20261229_0002"
down_revision = "20261228_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("collection_documents")}
    if "tenant_id" not in columns:
        op.add_column("collection_documents", sa.Column("tenant_id", sa.String(length=80), nullable=False, server_default="legacy"))
    if "shop_id" not in columns:
        op.add_column("collection_documents", sa.Column("shop_id", sa.String(length=80), nullable=False, server_default=""))
    indexes = {index["name"] for index in inspector.get_indexes("collection_documents")}
    if "ix_collection_documents_tenant_id" not in indexes:
        op.create_index("ix_collection_documents_tenant_id", "collection_documents", ["tenant_id"])
    if "ix_collection_documents_shop_id" not in indexes:
        op.create_index("ix_collection_documents_shop_id", "collection_documents", ["shop_id"])
    constraints = {constraint["name"] for constraint in sa.inspect(op.get_bind()).get_unique_constraints("collection_documents")}
    if "uq_collection_document_scope" not in constraints:
        if "uq_collection_document" in constraints:
            if op.get_bind().dialect.name == "sqlite":
                with op.batch_alter_table("collection_documents") as batch:
                    batch.drop_constraint("uq_collection_document", type_="unique")
                    batch.create_unique_constraint("uq_collection_document_scope", ["collection", "document_id", "tenant_id", "shop_id"])
            else:
                op.drop_constraint("uq_collection_document", "collection_documents", type_="unique")
                op.create_unique_constraint("uq_collection_document_scope", "collection_documents", ["collection", "document_id", "tenant_id", "shop_id"])
        else:
            op.create_unique_constraint("uq_collection_document_scope", "collection_documents", ["collection", "document_id", "tenant_id", "shop_id"])


def downgrade() -> None:
    raise RuntimeError("Tenant ownership migration cannot be downgraded automatically; restore a verified database backup to roll back.")
