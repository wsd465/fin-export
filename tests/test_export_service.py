"""Acceptance tests for the finance export service.

Each test maps to one of the four acceptance criteria of work order
S4-FIN-019:

  AC1  construct one month of data, export both detail sets, and prove the
      totals agree with the payment report
  AC2  modify a write-off after the period was exported, re-export, and prove
      an adjustment detail marked "已导出期间变更" is produced
  AC3  when a charge type has no accounting mapping the export fails and lists
      the missing charge types
  AC4  every export writes exactly one audit record
"""
from __future__ import annotations

import csv
import uuid
from datetime import date
from pathlib import Path

import pytest

from app.models import (
    AccountingMapping,
    AuditLog,
    ExportBatch,
    ReceiptWriteOff,
    ReceivableConfirmation,
)
from app.services.export_service import (
    ADJUSTMENT_FLAG,
    CHANGE_DELETE,
    CHANGE_INSERT,
    CHANGE_UPDATE,
    ExportService,
    MissingMappingError,
    yuan,
)

PERIOD = "2026-09"


# --------------------------------------------------------------------------
# fixtures
# --------------------------------------------------------------------------

@pytest.fixture()
def mappings(db, org_id, site_id):
    rows = [
        ("会员费", "6001", "1122", "2221", 600),
        ("工位租金", "6002", "1122", "2221", 900),
        ("增值服务费", "6004", "1122", "2221", 600),
    ]
    objs = []
    for charge_type, revenue, recv, tax, rate in rows:
        m = AccountingMapping(
            org_id=org_id,
            site_id=site_id,
            charge_type=charge_type,
            revenue_subject_code=revenue,
            receivable_subject_code=recv,
            tax_subject_code=tax,
            tax_rate_bp=rate,
            effective_from=date(2026, 1, 1),
            is_active=True,
        )
        db.add(m)
        objs.append(m)
    db.commit()
    return objs


@pytest.fixture()
def receivables(db, org_id, site_id):
    data = [
        ("HT-A", "启明合成材料有限公司", "会员费", 1_500_000, 90_000),
        ("HT-B", "恒岳智能装备有限公司", "会员费", 1_200_000, 72_000),
        ("HT-C", "南岭生物科技有限公司", "工位租金", 3_600_000, 324_000),
    ]
    objs = []
    for contract, ent, charge, excl, tax in data:
        row = ReceivableConfirmation(
            org_id=org_id,
            site_id=site_id,
            contract_no=contract,
            enterprise_name=ent,
            charge_type=charge,
            period=PERIOD,
            amount_excl_tax_cents=excl,
            tax_cents=tax,
            amount_incl_tax_cents=excl + tax,
        )
        db.add(row)
        objs.append(row)
    db.commit()
    return objs


@pytest.fixture()
def receipts(db, org_id, site_id):
    data = [
        ("BK-001", date(2026, 9, 3), "启明合成材料有限公司", 1, 1_590_000),
        ("BK-002", date(2026, 9, 8), "恒岳智能装备有限公司", 1, 1_272_000),
    ]
    objs = []
    for serial, day, ent, inst, amount in data:
        row = ReceiptWriteOff(
            org_id=org_id,
            site_id=site_id,
            bank_serial_no=serial,
            received_on=day,
            enterprise_name=ent,
            installment_no=inst,
            write_off_amount_cents=amount,
            period=PERIOD,
        )
        db.add(row)
        objs.append(row)
    db.commit()
    return objs


@pytest.fixture()
def out_dir(tmp_path: Path) -> Path:
    d = tmp_path / "exports"
    d.mkdir()
    return d


def read_csv(path: Path) -> list[list[str]]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.reader(fh))


# --------------------------------------------------------------------------
# AC1: one month of data, totals agree with the payment report
# --------------------------------------------------------------------------

def test_ac1_export_both_detail_sets_with_matching_totals(
    db, org_id, site_id, mappings, receivables, receipts, out_dir
):
    service = ExportService(db, output_dir=str(out_dir))
    result = service.export_period(org_id=org_id, period=PERIOD, actor="tester")

    # Both detail sets are produced.
    assert result.receivable_rows == len(receivables)
    assert result.receipt_rows == len(receipts)
    assert result.kind == "original"
    assert result.seq == 1

    # Totals agree with the underlying payment report figures.
    expected_excl = sum(r.amount_excl_tax_cents for r in receivables)
    expected_tax = sum(r.tax_cents for r in receivables)
    expected_incl = sum(r.amount_incl_tax_cents for r in receivables)
    expected_wo = sum(r.write_off_amount_cents for r in receipts)

    assert result.total_excl_tax_cents == expected_excl
    assert result.total_tax_cents == expected_tax
    assert result.total_incl_tax_cents == expected_incl
    assert result.total_write_off_cents == expected_wo

    # Four files exist: xlsx + csv for each detail set.
    names = {f.name for f in result.files}
    assert names == {
        "receivable-confirmation.csv",
        "receivable-confirmation.xlsx",
        "receipt-writeoff.csv",
        "receipt-writeoff.xlsx",
    }
    for f in result.files:
        assert Path(f.path).exists()

    # CSV carries the UTF-8 BOM required by the finance tooling.
    raw = (out_dir / "receivable-confirmation-2026-09-01.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")

    # Cents and yuan columns are both present and consistent.
    rows = read_csv(out_dir / "receivable-confirmation-2026-09-01.csv")
    header, body = rows[0], rows[1:]
    assert "不含税金额(分)" in header
    assert "不含税金额(元)" in header
    excl_idx = header.index("不含税金额(分)")
    yuan_idx = header.index("不含税金额(元)")
    csv_excl_total = sum(int(r[excl_idx]) for r in body)
    assert csv_excl_total == expected_excl
    assert body[0][yuan_idx] == yuan(int(body[0][excl_idx]))
    # Subject codes come from the mapping table.
    assert "收入科目" in header


def test_ac1_receipt_csv_lists_write_off_columns(
    db, org_id, site_id, mappings, receivables, receipts, out_dir
):
    service = ExportService(db, output_dir=str(out_dir))
    service.export_period(org_id=org_id, period=PERIOD)

    rows = read_csv(out_dir / "receipt-writeoff-2026-09-01.csv")
    header = rows[0]
    for col in ("银行流水号", "到账日期", "企业名称", "核销分期", "核销金额(分)"):
        assert col in header
    assert len(rows) - 1 == len(receipts)
    for row in rows[1:]:
        assert len(row) == len(header)


def test_ac1_xlsx_is_readable(
    db, org_id, site_id, mappings, receivables, receipts, out_dir
):
    from openpyxl import load_workbook

    service = ExportService(db, output_dir=str(out_dir))
    service.export_period(org_id=org_id, period=PERIOD)

    wb = load_workbook(out_dir / "receivable-confirmation-2026-09-01.xlsx")
    ws = wb.active
    assert ws.title == "应收确认"
    assert ws.max_row == len(receivables) + 1


# --------------------------------------------------------------------------
# AC2: re-export after modification produces a flagged adjustment detail
# --------------------------------------------------------------------------

def test_ac2_adjustment_detail_after_locked_period_change(
    db, org_id, site_id, mappings, receivables, receipts, out_dir
):
    service = ExportService(db, output_dir=str(out_dir))
    service.export_period(org_id=org_id, period=PERIOD)

    # Change a write-off after the period was exported.
    target = receipts[0]
    target.write_off_amount_cents = 1_700_000
    db.commit()

    result2 = service.export_period(org_id=org_id, period=PERIOD)

    assert result2.kind == "adjustment"
    assert result2.seq == 2
    assert result2.adjustment_rows == 1
    assert result2.receivable_rows == 0
    assert result2.receipt_rows == 1

    rows = read_csv(out_dir / "receipt-writeoff-2026-09-02.csv")
    header = rows[0]
    flag_idx = header.index("变更标记")
    change_idx = header.index("变更类型")
    assert len(rows) - 1 == 1
    assert rows[1][flag_idx] == ADJUSTMENT_FLAG
    assert rows[1][change_idx] == CHANGE_UPDATE
    assert int(rows[1][header.index("核销金额(分)")]) == 1_700_000


def test_ac2_adjustment_marks_insert_and_delete(
    db, org_id, site_id, mappings, receivables, receipts, out_dir
):
    service = ExportService(db, output_dir=str(out_dir))
    service.export_period(org_id=org_id, period=PERIOD)

    # Delete one receipt and insert a new one after the export.
    db.delete(receipts[1])
    db.commit()
    db.add(
        ReceiptWriteOff(
            org_id=org_id,
            site_id=site_id,
            bank_serial_no="BK-999",
            received_on=date(2026, 9, 30),
            enterprise_name="青柏数据服务有限公司",
            installment_no=1,
            write_off_amount_cents=880_000,
            period=PERIOD,
        )
    )
    db.commit()

    result = service.export_period(org_id=org_id, period=PERIOD)
    assert result.kind == "adjustment"
    assert result.adjustment_rows == 2

    rows = read_csv(out_dir / "receipt-writeoff-2026-09-02.csv")
    header, body = rows[0], rows[1:]
    change_idx = header.index("变更类型")
    flag_idx = header.index("变更标记")
    changes = {r[change_idx] for r in body}
    assert changes == {CHANGE_INSERT, CHANGE_DELETE}
    assert all(r[flag_idx] == ADJUSTMENT_FLAG for r in body)


def test_ac2_no_change_produces_empty_adjustment(
    db, org_id, site_id, mappings, receivables, receipts, out_dir
):
    service = ExportService(db, output_dir=str(out_dir))
    service.export_period(org_id=org_id, period=PERIOD)
    result = service.export_period(org_id=org_id, period=PERIOD)

    assert result.kind == "adjustment"
    assert result.adjustment_rows == 0
    assert result.receivable_rows == 0
    assert result.receipt_rows == 0


# --------------------------------------------------------------------------
# AC3: missing mapping fails the export and lists the missing charge types
# --------------------------------------------------------------------------

def test_ac3_missing_mapping_fails_and_lists_types(
    db, org_id, site_id, mappings, receivables, receipts, out_dir
):
    # A receivable whose charge type has no mapping row.
    db.add(
        ReceivableConfirmation(
            org_id=org_id,
            site_id=site_id,
            contract_no="HT-X",
            enterprise_name="卓远精密制造有限公司",
            charge_type="会议室使用费",  # deliberately unmapped
            period=PERIOD,
            amount_excl_tax_cents=500_000,
            tax_cents=30_000,
            amount_incl_tax_cents=530_000,
        )
    )
    db.commit()

    service = ExportService(db, output_dir=str(out_dir))
    with pytest.raises(MissingMappingError) as excinfo:
        service.export_period(org_id=org_id, period=PERIOD)

    assert excinfo.value.missing == ["会议室使用费"]
    assert "会议室使用费" in str(excinfo.value)

    # No files and no batch are produced on failure.
    assert not list(out_dir.glob("*.csv"))
    assert db.query(ExportBatch).filter_by(org_id=org_id).count() == 0

    # The failure itself is audited.
    failures = (
        db.query(AuditLog)
        .filter_by(org_id=org_id, action="export_failed")
        .all()
    )
    assert len(failures) == 1


def test_ac3_lists_all_missing_types(
    db, org_id, site_id, mappings, receivables, receipts, out_dir
):
    for charge in ("会议室使用费", "停车费"):
        db.add(
            ReceivableConfirmation(
                org_id=org_id,
                site_id=site_id,
                contract_no=f"HT-{charge}",
                enterprise_name="青柏数据服务有限公司",
                charge_type=charge,
                period=PERIOD,
                amount_excl_tax_cents=100_000,
                tax_cents=6_000,
                amount_incl_tax_cents=106_000,
            )
        )
    db.commit()

    service = ExportService(db, output_dir=str(out_dir))
    with pytest.raises(MissingMappingError) as excinfo:
        service.export_period(org_id=org_id, period=PERIOD)

    assert excinfo.value.missing == ["会议室使用费", "停车费"]


# --------------------------------------------------------------------------
# AC4: every export writes exactly one audit record
# --------------------------------------------------------------------------

def test_ac4_one_audit_record_per_export(
    db, org_id, site_id, mappings, receivables, receipts, out_dir
):
    service = ExportService(db, output_dir=str(out_dir))

    service.export_period(org_id=org_id, period=PERIOD, actor="alice")
    service.export_period(org_id=org_id, period=PERIOD, actor="bob")

    logs = (
        db.query(AuditLog)
        .filter_by(org_id=org_id, action="export_period")
        .order_by(AuditLog.created_at)
        .all()
    )
    assert len(logs) == 2

    first, second = logs
    assert first.actor == "alice"
    assert second.actor == "bob"
    # The audit detail records the batch identity and row counts.
    import json

    detail = json.loads(first.detail)
    assert detail["seq"] == 1
    assert detail["kind"] == "original"
    assert detail["receivable_rows"] == len(receivables)
    assert detail["receipt_rows"] == len(receipts)


def test_ac4_audit_records_totals(db, org_id, site_id, mappings, receivables, receipts, out_dir):
    import json

    service = ExportService(db, output_dir=str(out_dir))
    result = service.export_period(org_id=org_id, period=PERIOD)

    log = db.query(AuditLog).filter_by(org_id=org_id, action="export_period").one()
    detail = json.loads(log.detail)
    assert detail["total_incl_tax_cents"] == result.total_incl_tax_cents
    assert detail["batch_id"] == str(result.batch_id)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def test_yuan_formatting():
    assert yuan(0) == "0.00"
    assert yuan(1) == "0.01"
    assert yuan(100) == "1.00"
    assert yuan(1_500_000) == "15000.00"
    assert yuan(-250) == "-2.50"
