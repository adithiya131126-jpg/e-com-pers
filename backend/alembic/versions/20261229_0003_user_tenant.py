"""Associate business owner accounts with their tenant."""

from alembic import op
import sqlalchemy as sa


revision = "20261229_0003"
down_revision = "20261229_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("users")}
    if "tenant_id" not in columns:
        op.add_column("users", sa.Column("tenant_id", sa.String(length=80), nullable=True))
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("users")}
    if "ix_users_tenant_id" not in indexes:
        op.create_index("ix_users_tenant_id", "users", ["tenant_id"])


def downgrade() -> None:
    raise RuntimeError("Tenant owner association cannot be downgraded automatically; restore a verified database backup to roll back.")
