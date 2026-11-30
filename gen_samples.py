"""Generate sample export files for the demo period.

Runs two exports: the initial (original) export, then a locked-period change
followed by an adjustment export so the samples cover both detail kinds.
"""
from __future__ import annotations

import uuid
from datetime import date

from app.db import SessionLocal
from app.models import ReceiptWriteOff
from app.services.export_service import ExportService

ORG_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
SITE_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
PERIOD = "2026-09"


def main() -> None:
    db = SessionLocal()
    try:
        service = ExportService(db, output_dir="./samples")
        result1 = service.export_period(org_id=ORG_ID, site_id=SITE_ID, period=PERIOD, actor="demo")
        print("original:", result1.as_dict())

        # Lock-period change: bump a write-off after the first export.
        target = (
            db.query(ReceiptWriteOff)
            .filter_by(org_id=ORG_ID, period=PERIOD, bank_serial_no="BK20260903001")
            .one()
        )
        target.write_off_amount_cents = 4_590_000
        db.commit()

        result2 = service.export_period(org_id=ORG_ID, site_id=SITE_ID, period=PERIOD, actor="demo")
        print("adjustment:", result2.as_dict())
    finally:
        db.close()


if __name__ == "__main__":
    main()
