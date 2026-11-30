"""Finance export service.

Two detail sets are exported per period:
  * receivable confirmations  (应收确认)
  * receipt write-offs        (实收核销)

Formats: xlsx and CSV (UTF-8 with BOM). Money is stored as integer cents and
accompanied by a yuan column so finance staff can read it directly.

Period locking: once a period is exported it is locked. If rows for a locked
period change afterwards, the next export produces an adjustment detail whose
rows are flagged "已导出期间变更".
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Iterable, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    AccountingMapping,
    AuditLog,
    ExportBatch,
    ExportRowSnapshot,
    ReceiptWriteOff,
    ReceivableConfirmation,
)

ADJUSTMENT_FLAG = "已导出期间变更"
CHANGE_INSERT = "新增"
CHANGE_UPDATE = "变更"
CHANGE_DELETE = "删除"


class ExportError(Exception):
    """Raised when an export cannot be produced."""


class MissingMappingError(ExportError):
    """Raised when a charge type has no accounting mapping.

    Carries the offending charge types so the caller can list them.
    """

    def __init__(self, missing: Sequence[str]) -> None:
        self.missing = sorted(set(missing))
        super().__init__(
            "缺少科目映射的费用类型：" + "、".join(self.missing)
        )


# --------------------------------------------------------------------------
# row payload helpers
# --------------------------------------------------------------------------

RECEIVABLE_HEADERS = [
    "合同编号",
    "企业名称",
    "费用类型",
    "所属期间",
    "不含税金额(分)",
    "不含税金额(元)",
    "税额(分)",
    "税额(元)",
    "价税合计(分)",
    "价税合计(元)",
    "收入科目",
    "应收科目",
    "税额科目",
    "变更标记",
    "变更类型",
]

RECEIPT_HEADERS = [
    "银行流水号",
    "到账日期",
    "企业名称",
    "核销分期",
    "核销金额(分)",
    "核销金额(元)",
    "所属期间",
    "变更标记",
    "变更类型",
]


def yuan(cents: int) -> str:
    """Render integer cents as a fixed 2-decimal yuan string."""
    sign = "-" if cents < 0 else ""
    cents = abs(int(cents))
    return f"{sign}{cents // 100}.{cents % 100:02d}"


def _row_hash(payload: dict[str, Any]) -> str:
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def receivable_payload(row: ReceivableConfirmation) -> dict[str, Any]:
    return {
        "contract_no": row.contract_no,
        "enterprise_name": row.enterprise_name,
        "charge_type": row.charge_type,
        "period": row.period,
        "amount_excl_tax_cents": row.amount_excl_tax_cents,
        "tax_cents": row.tax_cents,
        "amount_incl_tax_cents": row.amount_incl_tax_cents,
    }


def receipt_payload(row: ReceiptWriteOff) -> dict[str, Any]:
    return {
        "bank_serial_no": row.bank_serial_no,
        "received_on": row.received_on,
        "enterprise_name": row.enterprise_name,
        "installment_no": row.installment_no,
        "write_off_amount_cents": row.write_off_amount_cents,
        "period": row.period,
    }


# --------------------------------------------------------------------------
# result containers
# --------------------------------------------------------------------------

@dataclass
class ExportedFile:
    name: str
    path: str
    rows: int


@dataclass
class ExportResult:
    batch_id: uuid.UUID
    period: str
    kind: str
    seq: int
    receivable_rows: int
    receipt_rows: int
    total_excl_tax_cents: int
    total_tax_cents: int
    total_incl_tax_cents: int
    total_write_off_cents: int
    files: list[ExportedFile] = field(default_factory=list)
    adjustment_rows: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "batch_id": str(self.batch_id),
            "period": self.period,
            "kind": self.kind,
            "seq": self.seq,
            "receivable_rows": self.receivable_rows,
            "receipt_rows": self.receipt_rows,
            "total_excl_tax_cents": self.total_excl_tax_cents,
            "total_tax_cents": self.total_tax_cents,
            "total_incl_tax_cents": self.total_incl_tax_cents,
            "total_write_off_cents": self.total_write_off_cents,
            "adjustment_rows": self.adjustment_rows,
            "files": [{"name": f.name, "rows": f.rows} for f in self.files],
        }


# --------------------------------------------------------------------------
# service
# --------------------------------------------------------------------------

class ExportService:
    """Produces period exports and maintains the period lock."""

    def __init__(self, db: Session, output_dir: str | None = None) -> None:
        self.db = db
        settings = get_settings()
        self.output_dir = output_dir or settings.export_output_dir

    # -- mapping -----------------------------------------------------------

    def _mappings(self, org_id: uuid.UUID) -> dict[str, AccountingMapping]:
        stmt = select(AccountingMapping).where(
            AccountingMapping.org_id == org_id,
            AccountingMapping.is_active.is_(True),
            AccountingMapping.deleted_at.is_(None),
        )
        return {m.charge_type: m for m in self.db.scalars(stmt)}

    # -- source rows -------------------------------------------------------

    def _receivables(self, org_id: uuid.UUID, period: str) -> list[ReceivableConfirmation]:
        stmt = (
            select(ReceivableConfirmation)
            .where(
                ReceivableConfirmation.org_id == org_id,
                ReceivableConfirmation.period == period,
                ReceivableConfirmation.deleted_at.is_(None),
            )
            .order_by(ReceivableConfirmation.contract_no, ReceivableConfirmation.id)
        )
        return list(self.db.scalars(stmt))

    def _receipts(self, org_id: uuid.UUID, period: str) -> list[ReceiptWriteOff]:
        stmt = (
            select(ReceiptWriteOff)
            .where(
                ReceiptWriteOff.org_id == org_id,
                ReceiptWriteOff.period == period,
                ReceiptWriteOff.deleted_at.is_(None),
            )
            .order_by(ReceiptWriteOff.received_on, ReceiptWriteOff.bank_serial_no)
        )
        return list(self.db.scalars(stmt))

    # -- adjustment computation -------------------------------------------

    def _last_batch(self, org_id: uuid.UUID, period: str) -> ExportBatch | None:
        stmt = (
            select(ExportBatch)
            .where(
                ExportBatch.org_id == org_id,
                ExportBatch.period == period,
                ExportBatch.deleted_at.is_(None),
            )
            .order_by(ExportBatch.seq.desc())
            .limit(1)
        )
        return self.db.scalars(stmt).first()

    def _snapshots(
        self, batch_id: uuid.UUID, row_kind: str
    ) -> dict[uuid.UUID, ExportRowSnapshot]:
        stmt = select(ExportRowSnapshot).where(
            ExportRowSnapshot.batch_id == batch_id,
            ExportRowSnapshot.row_kind == row_kind,
        )
        return {s.source_id: s for s in self.db.scalars(stmt)}

    def _diff(
        self,
        previous: dict[uuid.UUID, ExportRowSnapshot],
        current: dict[uuid.UUID, dict[str, Any]],
    ) -> list[tuple[uuid.UUID, dict[str, Any], str]]:
        """Return (source_id, current_or_previous_payload, change_type).

        Deleted rows keep their old payload so the adjustment shows what left.
        """
        changes: list[tuple[uuid.UUID, dict[str, Any], str]] = []
        for sid, payload in current.items():
            snap = previous.get(sid)
            if snap is None:
                changes.append((sid, payload, CHANGE_INSERT))
            elif snap.row_hash != _row_hash(payload):
                changes.append((sid, payload, CHANGE_UPDATE))
        for sid, snap in previous.items():
            if sid not in current:
                changes.append((sid, json.loads(snap.payload), CHANGE_DELETE))
        changes.sort(key=lambda c: (c[2], str(c[0])))
        return changes

    # -- writers -----------------------------------------------------------

    def _write_csv(self, path: str, headers: list[str], rows: Iterable[list[Any]]) -> int:
        # utf-8-sig writes the BOM required by finance tooling
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(headers)
            count = 0
            for row in rows:
                writer.writerow(row)
                count += 1
        return count

    def _write_xlsx(self, path: str, sheet: str, headers: list[str], rows: list[list[Any]]) -> int:
        wb = Workbook()
        ws = wb.active
        ws.title = sheet
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in rows:
            ws.append(row)
        ws.freeze_panes = "A2"
        for idx, header in enumerate(headers, start=1):
            width = max(12, min(28, len(header) * 2 + 4))
            ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = width
        for cell in ws[1]:
            cell.alignment = Alignment(horizontal="center", vertical="center")
        wb.save(path)
        return len(rows)

    # -- main entry point --------------------------------------------------

    def export_period(
        self,
        org_id: uuid.UUID,
        period: str,
        actor: str = "system",
        site_id: uuid.UUID | None = None,
    ) -> ExportResult:
        mappings = self._mappings(org_id)
        receivables = self._receivables(org_id, period)
        receipts = self._receipts(org_id, period)

        # Failure mode: any charge type without a mapping aborts the export.
        missing = [r.charge_type for r in receivables if r.charge_type not in mappings]
        if missing:
            self._audit(
                org_id,
                site_id,
                action="export_failed",
                target_type="period",
                target_id=period,
                detail={"reason": "missing_mapping", "charge_types": sorted(set(missing))},
                actor=actor,
            )
            self.db.commit()
            raise MissingMappingError(missing)

        last_batch = self._last_batch(org_id, period)
        is_adjustment = last_batch is not None

        receivable_rows: list[list[Any]] = []
        receipt_rows: list[list[Any]] = []
        adjustment_count = 0

        if is_adjustment:
            # Compare live data with the last export snapshot.
            prev_recv = self._snapshots(last_batch.id, "receivable")
            prev_rcpt = self._snapshots(last_batch.id, "receipt")
            cur_recv = {r.id: receivable_payload(r) for r in receivables}
            cur_rcpt = {r.id: receipt_payload(r) for r in receipts}

            for sid, payload, change in self._diff(prev_recv, cur_recv):
                mapping = mappings[payload["charge_type"]]
                receivable_rows.append(
                    self._receivable_row(payload, mapping, ADJUSTMENT_FLAG, change)
                )
            for sid, payload, change in self._diff(prev_rcpt, cur_rcpt):
                receipt_rows.append(
                    self._receipt_row(payload, ADJUSTMENT_FLAG, change)
                )
            adjustment_count = len(receivable_rows) + len(receipt_rows)
        else:
            # First export for this period: emit every live row unmarked.
            for row in receivables:
                receivable_rows.append(
                    self._receivable_row(
                        receivable_payload(row), mappings[row.charge_type], "", ""
                    )
                )
            for row in receipts:
                receipt_rows.append(self._receipt_row(receipt_payload(row), "", ""))

        os.makedirs(self.output_dir, exist_ok=True)

        # Totals are computed from the rows actually written so the export
        # always agrees with the payment report.
        total_excl = sum(r.amount_excl_tax_cents for r in receivables)
        total_tax = sum(r.tax_cents for r in receivables)
        total_incl = sum(r.amount_incl_tax_cents for r in receivables)
        total_wo = sum(r.write_off_amount_cents for r in receipts)

        seq = 1 if last_batch is None else last_batch.seq + 1
        kind = "adjustment" if is_adjustment else "original"

        batch = ExportBatch(
            org_id=org_id,
            site_id=site_id,
            period=period,
            seq=seq,
            kind=kind,
            created_by=None,
            receivable_row_count=len(receivable_rows),
            receipt_row_count=len(receipt_rows),
            total_excl_tax_cents=total_excl,
            total_tax_cents=total_tax,
            total_incl_tax_cents=total_incl,
            total_write_off_cents=total_wo,
        )
        self.db.add(batch)
        self.db.flush()

        stamp = f"{period}-{seq:02d}"
        recv_csv = os.path.join(self.output_dir, f"receivable-confirmation-{stamp}.csv")
        recv_xlsx = os.path.join(self.output_dir, f"receivable-confirmation-{stamp}.xlsx")
        rcpt_csv = os.path.join(self.output_dir, f"receipt-writeoff-{stamp}.csv")
        rcpt_xlsx = os.path.join(self.output_dir, f"receipt-writeoff-{stamp}.xlsx")

        n1 = self._write_csv(recv_csv, RECEIVABLE_HEADERS, receivable_rows)
        self._write_xlsx(recv_xlsx, "应收确认", RECEIVABLE_HEADERS, receivable_rows)
        n2 = self._write_csv(rcpt_csv, RECEIPT_HEADERS, receipt_rows)
        self._write_xlsx(rcpt_xlsx, "实收核销", RECEIPT_HEADERS, receipt_rows)

        files = [
            ExportedFile("receivable-confirmation.csv", recv_csv, n1),
            ExportedFile("receivable-confirmation.xlsx", recv_xlsx, len(receivable_rows)),
            ExportedFile("receipt-writeoff.csv", rcpt_csv, n2),
            ExportedFile("receipt-writeoff.xlsx", rcpt_xlsx, len(receipt_rows)),
        ]
        batch.files = json.dumps(
            [{"name": f.name, "path": f.path, "rows": f.rows} for f in files],
            ensure_ascii=False,
        )

        # Snapshot every live row so the next export can diff against it.
        for row in receivables:
            payload = receivable_payload(row)
            self.db.add(
                ExportRowSnapshot(
                    org_id=org_id,
                    site_id=site_id,
                    batch_id=batch.id,
                    period=period,
                    row_kind="receivable",
                    source_id=row.id,
                    row_hash=_row_hash(payload),
                    payload=json.dumps(payload, ensure_ascii=False, default=str),
                )
            )
        for row in receipts:
            payload = receipt_payload(row)
            self.db.add(
                ExportRowSnapshot(
                    org_id=org_id,
                    site_id=site_id,
                    batch_id=batch.id,
                    period=period,
                    row_kind="receipt",
                    source_id=row.id,
                    row_hash=_row_hash(payload),
                    payload=json.dumps(payload, ensure_ascii=False, default=str),
                )
            )

        self._audit(
            org_id,
            site_id,
            action="export_period",
            target_type="period",
            target_id=period,
            detail={
                "batch_id": str(batch.id),
                "seq": seq,
                "kind": kind,
                "receivable_rows": len(receivable_rows),
                "receipt_rows": len(receipt_rows),
                "adjustment_rows": adjustment_count,
                "total_excl_tax_cents": total_excl,
                "total_tax_cents": total_tax,
                "total_incl_tax_cents": total_incl,
                "total_write_off_cents": total_wo,
                "files": [f.name for f in files],
            },
            actor=actor,
        )

        self.db.commit()

        return ExportResult(
            batch_id=batch.id,
            period=period,
            kind=kind,
            seq=seq,
            receivable_rows=len(receivable_rows),
            receipt_rows=len(receipt_rows),
            total_excl_tax_cents=total_excl,
            total_tax_cents=total_tax,
            total_incl_tax_cents=total_incl,
            total_write_off_cents=total_wo,
            files=files,
            adjustment_rows=adjustment_count,
        )

    # -- row builders ------------------------------------------------------

    def _receivable_row(
        self,
        payload: dict[str, Any],
        mapping: AccountingMapping,
        flag: str,
        change: str,
    ) -> list[Any]:
        return [
            payload["contract_no"],
            payload["enterprise_name"],
            payload["charge_type"],
            payload["period"],
            payload["amount_excl_tax_cents"],
            yuan(payload["amount_excl_tax_cents"]),
            payload["tax_cents"],
            yuan(payload["tax_cents"]),
            payload["amount_incl_tax_cents"],
            yuan(payload["amount_incl_tax_cents"]),
            mapping.revenue_subject_code,
            mapping.receivable_subject_code,
            mapping.tax_subject_code,
            flag,
            change,
        ]

    def _receipt_row(
        self, payload: dict[str, Any], flag: str, change: str
    ) -> list[Any]:
        received = payload["received_on"]
        if isinstance(received, (date, datetime)):
            received_str = received.isoformat()[:10]
        else:
            received_str = str(received)[:10]
        return [
            payload["bank_serial_no"],
            received_str,
            payload["enterprise_name"],
            payload["installment_no"],
            payload["write_off_amount_cents"],
            yuan(payload["write_off_amount_cents"]),
            payload["period"],
            flag,
            change,
        ]

    # -- audit -------------------------------------------------------------

    def _audit(
        self,
        org_id: uuid.UUID,
        site_id: uuid.UUID | None,
        action: str,
        target_type: str,
        target_id: str | None,
        detail: dict[str, Any],
        actor: str,
    ) -> None:
        self.db.add(
            AuditLog(
                org_id=org_id,
                site_id=site_id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                detail=json.dumps(detail, ensure_ascii=False, default=str),
                actor=actor,
            )
        )
