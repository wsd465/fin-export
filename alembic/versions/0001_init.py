"""Create finance export tables.

Revision ID: 0001_init
Revises:
Create Date: 2026-11-30
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_init"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "accounting_mappings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("charge_type", sa.String(64), nullable=False),
        sa.Column("revenue_subject_code", sa.String(32), nullable=False),
        sa.Column("receivable_subject_code", sa.String(32), nullable=False),
        sa.Column("tax_subject_code", sa.String(32), nullable=False),
        sa.Column("tax_rate_bp", sa.Integer(), nullable=False, server_default="600"),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("org_id", "charge_type", "effective_from", name="uq_mapping_org_type_from"),
    )
    op.create_index("ix_accounting_mappings_org_id", "accounting_mappings", ["org_id"])
    op.create_index("ix_accounting_mappings_site_id", "accounting_mappings", ["site_id"])
    op.create_index(
        "ix_mapping_org_type_active", "accounting_mappings", ["org_id", "charge_type", "is_active"]
    )

    op.create_table(
        "receivable_confirmations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("contract_no", sa.String(64), nullable=False),
        sa.Column("enterprise_name", sa.String(128), nullable=False),
        sa.Column("charge_type", sa.String(64), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("amount_excl_tax_cents", sa.BigInteger(), nullable=False),
        sa.Column("tax_cents", sa.BigInteger(), nullable=False),
        sa.Column("amount_incl_tax_cents", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_receivable_confirmations_org_id", "receivable_confirmations", ["org_id"])
    op.create_index("ix_receivable_confirmations_site_id", "receivable_confirmations", ["site_id"])
    op.create_index("ix_recv_org_period", "receivable_confirmations", ["org_id", "period"])
    op.create_index("ix_recv_org_updated", "receivable_confirmations", ["org_id", "updated_at"])

    op.create_table(
        "receipt_write_offs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("bank_serial_no", sa.String(64), nullable=False),
        sa.Column("received_on", sa.Date(), nullable=False),
        sa.Column("enterprise_name", sa.String(128), nullable=False),
        sa.Column("installment_no", sa.Integer(), nullable=False),
        sa.Column("write_off_amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_receipt_write_offs_org_id", "receipt_write_offs", ["org_id"])
    op.create_index("ix_receipt_write_offs_site_id", "receipt_write_offs", ["site_id"])
    op.create_index("ix_recv_wo_org_period", "receipt_write_offs", ["org_id", "period"])
    op.create_index("ix_recv_wo_org_updated", "receipt_write_offs", ["org_id", "updated_at"])

    op.create_table(
        "export_batches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="original"),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("receivable_row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("receipt_row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_excl_tax_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_tax_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_incl_tax_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_write_off_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("files", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("org_id", "period", "seq", name="uq_export_batch_org_period_seq"),
    )
    op.create_index("ix_export_batches_org_id", "export_batches", ["org_id"])
    op.create_index("ix_export_batches_site_id", "export_batches", ["site_id"])
    op.create_index("ix_export_org_period", "export_batches", ["org_id", "period"])

    op.create_table(
        "export_row_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("batch_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("period", sa.String(7), nullable=False),
        sa.Column("row_kind", sa.String(16), nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("row_hash", sa.String(64), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["batch_id"], ["export_batches.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_export_row_snapshots_org_id", "export_row_snapshots", ["org_id"])
    op.create_index("ix_export_row_snapshots_site_id", "export_row_snapshots", ["site_id"])
    op.create_index("ix_snapshot_batch", "export_row_snapshots", ["batch_id"])
    op.create_index(
        "ix_snapshot_org_period_kind", "export_row_snapshots", ["org_id", "period", "row_kind"]
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("target_type", sa.String(64), nullable=False),
        sa.Column("target_id", sa.String(64), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("actor", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_audit_logs_org_id", "audit_logs", ["org_id"])
    op.create_index("ix_audit_logs_site_id", "audit_logs", ["site_id"])
    op.create_index("ix_audit_org_created", "audit_logs", ["org_id", "created_at"])


def downgrade() -> None:
    op.drop_table("audit_logs")
    op.drop_table("export_row_snapshots")
    op.drop_table("export_batches")
    op.drop_table("receipt_write_offs")
    op.drop_table("receivable_confirmations")
    op.drop_table("accounting_mappings")
