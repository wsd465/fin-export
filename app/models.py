"""ORM models for the finance export service.

Conventions enforced by the project tech agreement:
- every business table carries id(UUID), org_id, site_id, created_at,
  created_by, updated_at, deleted_at (soft delete)
- all money amounts are stored as integer cents ("分")
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class TimestampMixin:
    """Common audit columns shared by every business table."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OrgScopedMixin(TimestampMixin):
    """Multi-tenant scoping columns."""

    org_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), nullable=True, index=True
    )


class AccountingMapping(OrgScopedMixin, Base):
    """Maps a charge type to the accounting subject codes used by the ERP.

    The subject codes are placeholders until the client finance team confirms
    the real chart of accounts, so they live in configuration, not in code.
    """

    __tablename__ = "accounting_mappings"
    __table_args__ = (
        UniqueConstraint(
            "org_id", "charge_type", "effective_from", name="uq_mapping_org_type_from"
        ),
        Index("ix_mapping_org_type_active", "org_id", "charge_type", "is_active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    charge_type: Mapped[str] = mapped_column(String(64), nullable=False)
    revenue_subject_code: Mapped[str] = mapped_column(String(32), nullable=False)
    receivable_subject_code: Mapped[str] = mapped_column(String(32), nullable=False)
    tax_subject_code: Mapped[str] = mapped_column(String(32), nullable=False)
    tax_rate_bp: Mapped[int] = mapped_column(
        Integer, nullable=False, default=600, comment="tax rate in basis points"
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ReceivableConfirmation(OrgScopedMixin, Base):
    """Revenue recognition detail row (应收确认)."""

    __tablename__ = "receivable_confirmations"
    __table_args__ = (
        Index("ix_recv_org_period", "org_id", "period"),
        Index("ix_recv_org_updated", "org_id", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    contract_no: Mapped[str] = mapped_column(String(64), nullable=False)
    enterprise_name: Mapped[str] = mapped_column(String(128), nullable=False)
    charge_type: Mapped[str] = mapped_column(String(64), nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False, comment="YYYY-MM")
    amount_excl_tax_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tax_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    amount_incl_tax_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)


class ReceiptWriteOff(OrgScopedMixin, Base):
    """Actual cash receipt / write-off detail row (实收核销)."""

    __tablename__ = "receipt_write_offs"
    __table_args__ = (
        Index("ix_recv_wo_org_period", "org_id", "period"),
        Index("ix_recv_wo_org_updated", "org_id", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    bank_serial_no: Mapped[str] = mapped_column(String(64), nullable=False)
    received_on: Mapped[date] = mapped_column(Date, nullable=False)
    enterprise_name: Mapped[str] = mapped_column(String(128), nullable=False)
    installment_no: Mapped[int] = mapped_column(Integer, nullable=False)
    write_off_amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False, comment="YYYY-MM")


class ExportBatch(OrgScopedMixin, Base):
    """One export run for a given period; also the period lock record."""

    __tablename__ = "export_batches"
    __table_args__ = (
        UniqueConstraint("org_id", "period", "seq", name="uq_export_batch_org_period_seq"),
        Index("ix_export_org_period", "org_id", "period"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="original", comment="original|adjustment"
    )
    locked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    receivable_row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    receipt_row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_excl_tax_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_tax_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_incl_tax_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_write_off_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    files: Mapped[str | None] = mapped_column(Text, nullable=True, comment="JSON list of files")


class ExportRowSnapshot(OrgScopedMixin, Base):
    """Row-level snapshot captured at export time.

    Re-exporting a locked period compares live rows against this snapshot to
    produce the "changed after export" adjustment detail.
    """

    __tablename__ = "export_row_snapshots"
    __table_args__ = (
        Index("ix_snapshot_batch", "batch_id"),
        Index("ix_snapshot_org_period_kind", "org_id", "period", "row_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    batch_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("export_batches.id", ondelete="CASCADE"), nullable=False
    )
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    row_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, comment="receivable|receipt"
    )
    source_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    row_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False, comment="JSON snapshot of row")


class AuditLog(OrgScopedMixin, Base):
    """Audit trail. Stands in for the S2-AUDIT work order via this local table."""

    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_org_created", "org_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True, comment="JSON detail")
    actor: Mapped[str | None] = mapped_column(String(128), nullable=True)
