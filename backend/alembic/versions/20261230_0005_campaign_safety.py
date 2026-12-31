"""Add tenant-scoped live campaign caps and delivery resolution history.

Revision ID: 20261230_0005
Revises: 20261229_0004
"""

from alembic import op

from app.models import CampaignDeliveryResolution, CampaignFrequencyCounter, CampaignSendReservation


revision = "20261230_0005"
down_revision = "20261229_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    CampaignFrequencyCounter.__table__.create(bind, checkfirst=True)
    CampaignSendReservation.__table__.create(bind, checkfirst=True)
    CampaignDeliveryResolution.__table__.create(bind, checkfirst=True)


def downgrade() -> None:
    raise RuntimeError(
        "Campaign safety state cannot be downgraded automatically without losing frequency and resolution history; "
        "restore a verified backup or use a reviewed forward-only migration."
    )
