"""Seed fictional demo data for the finance export service.

All data is fabricated for testing purposes only. No real personal or
enterprise information is used, and the enterprise names are clearly
synthetic.

Usage:
    python -m app.seed            # seed the demo organisation
    python -m app.seed --reset    # drop demo rows first, then seed
"""
from __future__ import annotations

import argparse
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, select

from app.db import SessionLocal
from app.models import (
    AccountingMapping,
    AuditLog,
    ExportBatch,
    ExportRowSnapshot,
    ReceiptWriteOff,
    ReceivableConfirmation,
)

# Stable identifiers so repeated seeding is idempotent.
DEMO_ORG_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
DEMO_SITE_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
PERIOD = "2026-09"

# Charge type -> placeholder subject codes.
# The codes are deliberately obvious placeholders until client finance confirms
# the real chart of accounts.
MAPPINGS = [
    ("会员费", "6001", "1122", "2221", 600),
    ("工位租金", "6002", "1122", "2221", 900),
    ("会议室使用费", "6003", "1122", "2221", 600),
    ("增值服务费", "6004", "1122", "2221", 600),
]

# (contract_no, enterprise, charge_type, excl_tax_cents, tax_cents)
RECEIVABLES = [
    ("HT-2026-0901", "启明合成材料有限公司", "会员费", 1_500_000, 90_000),
    ("HT-2026-0901", "启明合成材料有限公司", "工位租金", 2_800_000, 252_000),
    ("HT-2026-0902", "恒岳智能装备有限公司", "会员费", 1_200_000, 72_000),
    ("HT-2026-0903", "南岭生物科技有限公司", "工位租金", 3_600_000, 324_000),
    ("HT-2026-0903", "南岭生物科技有限公司", "会议室使用费", 480_000, 28_800),
    ("HT-2026-0904", "青柏数据服务有限公司", "会员费", 900_000, 54_000),
    ("HT-2026-0904", "青柏数据服务有限公司", "增值服务费", 660_000, 39_600),
    ("HT-2026-0905", "卓远精密制造有限公司", "工位租金", 4_200_000, 378_000),
]

# (bank_serial_no, received_on, enterprise, installment_no, amount_cents)
RECEIPTS = [
    ("BK20260903001", date(2026, 9, 3), "启明合成材料有限公司", 1, 4_390_000),
    ("BK20260908002", date(2026, 9, 8), "恒岳智能装备有限公司", 1, 1_272_000),
    ("BK20260912003", date(2026, 9, 12), "南岭生物科技有限公司", 1, 2_000_000),
    ("BK20260918004", date(2026, 9, 18), "南岭生物科技有限公司", 2, 2_108_800),
    ("BK20260922005", date(2026, 9, 22), "青柏数据服务有限公司", 1, 1_653_600),
    ("BK20260926006", date(2026, 9, 26), "卓远精密制造有限公司", 1, 2_100_000),
]


def seed(reset: bool = False) -> dict[str, int]:
    """Insert the demo dataset and return the row counts written."""
    session = SessionLocal()
    try:
        if reset:
            for model in (
                AuditLog,
                ExportRowSnapshot,
                ExportBatch,
                ReceiptWriteOff,
                ReceivableConfirmation,
                AccountingMapping,
            ):
                session.execute(delete(model).where(model.org_id == DEMO_ORG_ID))
            session.commit()

        existing = session.scalar(
            select(AccountingMapping).where(AccountingMapping.org_id == DEMO_ORG_ID).limit(1)
        )
        if existing is not None:
            return {"mappings": 0, "receivables": 0, "receipts": 0, "skipped": 1}

        for charge_type, revenue, receivable, tax, rate_bp in MAPPINGS:
            session.add(
                AccountingMapping(
                    org_id=DEMO_ORG_ID,
                    site_id=DEMO_SITE_ID,
                    charge_type=charge_type,
                    revenue_subject_code=revenue,
                    receivable_subject_code=receivable,
                    tax_subject_code=tax,
                    tax_rate_bp=rate_bp,
                    effective_from=date(2026, 1, 1),
                    is_active=True,
                )
            )

        for contract_no, enterprise, charge_type, excl, tax in RECEIVABLES:
            session.add(
                ReceivableConfirmation(
                    org_id=DEMO_ORG_ID,
                    site_id=DEMO_SITE_ID,
                    contract_no=contract_no,
                    enterprise_name=enterprise,
                    charge_type=charge_type,
                    period=PERIOD,
                    amount_excl_tax_cents=excl,
                    tax_cents=tax,
                    amount_incl_tax_cents=excl + tax,
                )
            )

        for serial, received_on, enterprise, installment, amount in RECEIPTS:
            session.add(
                ReceiptWriteOff(
                    org_id=DEMO_ORG_ID,
                    site_id=DEMO_SITE_ID,
                    bank_serial_no=serial,
                    received_on=received_on,
                    enterprise_name=enterprise,
                    installment_no=installment,
                    write_off_amount_cents=amount,
                    period=PERIOD,
                )
            )

        session.commit()
        return {
            "mappings": len(MAPPINGS),
            "receivables": len(RECEIVABLES),
            "receipts": len(RECEIPTS),
            "skipped": 0,
        }
    finally:
        session.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed demo finance export data")
    parser.add_argument("--reset", action="store_true", help="delete demo rows first")
    args = parser.parse_args()
    counts = seed(reset=args.reset)
    print(
        f"seeded org={DEMO_ORG_ID} period={PERIOD} "
        f"mappings={counts['mappings']} receivables={counts['receivables']} "
        f"receipts={counts['receipts']} skipped={counts['skipped']}"
    )


if __name__ == "__main__":
    main()
