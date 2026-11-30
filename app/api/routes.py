"""HTTP endpoints for the finance export service."""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditLog, ExportBatch
from app.services.export_service import ExportService, MissingMappingError

router = APIRouter()


class ExportRequest(BaseModel):
    org_id: uuid.UUID
    period: str = Field(pattern=r"^\d{4}-\d{2}$", description="Billing period, YYYY-MM")
    site_id: uuid.UUID | None = None
    actor: str = "api"


class ExportFileOut(BaseModel):
    name: str
    rows: int


class ExportResponse(BaseModel):
    batch_id: str
    period: str
    kind: str
    seq: int
    receivable_rows: int
    receipt_rows: int
    adjustment_rows: int
    total_excl_tax_cents: int
    total_tax_cents: int
    total_incl_tax_cents: int
    total_write_off_cents: int
    files: list[ExportFileOut]


class MissingMappingResponse(BaseModel):
    detail: str
    missing_charge_types: list[str]


@router.post(
    "/exports",
    response_model=ExportResponse,
    summary="Export one period of receivable confirmations and receipt write-offs",
)
def create_export(payload: ExportRequest, db: Session = Depends(get_db)) -> Any:
    """Run an export for the given period.

    The first export of a period writes the full detail set. Any later export
    of the same period only writes rows that changed since the previous export,
    each flagged as a locked-period change.
    """
    service = ExportService(db)
    try:
        result = service.export_period(
            org_id=payload.org_id,
            period=payload.period,
            actor=payload.actor,
            site_id=payload.site_id,
        )
    except MissingMappingError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": str(exc),
                "missing_charge_types": exc.missing,
            },
        ) from exc
    return result.as_dict()


@router.get(
    "/exports",
    summary="List export batches for an organisation",
)
def list_exports(
    org_id: uuid.UUID = Query(...),
    period: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ExportBatch).where(
        ExportBatch.org_id == org_id, ExportBatch.deleted_at.is_(None)
    )
    if period:
        stmt = stmt.where(ExportBatch.period == period)
    stmt = stmt.order_by(ExportBatch.period, ExportBatch.seq)
    batches = list(db.scalars(stmt))
    return {
        "items": [
            {
                "batch_id": str(b.id),
                "period": b.period,
                "seq": b.seq,
                "kind": b.kind,
                "locked_at": b.locked_at.isoformat() if b.locked_at else None,
                "receivable_rows": b.receivable_row_count,
                "receipt_rows": b.receipt_row_count,
                "total_incl_tax_cents": b.total_incl_tax_cents,
                "total_write_off_cents": b.total_write_off_cents,
            }
            for b in batches
        ]
    }


@router.get(
    "/exports/{batch_id}/files/{filename}",
    summary="Download a generated export file",
)
def download_file(
    batch_id: uuid.UUID, filename: str, db: Session = Depends(get_db)
) -> FileResponse:
    batch = db.get(ExportBatch, batch_id)
    if batch is None or batch.deleted_at is not None:
        raise HTTPException(status_code=404, detail="batch not found")
    import json
    import os

    entries = json.loads(batch.files or "[]")
    match = next((e for e in entries if e["name"] == filename), None)
    if match is None or not os.path.exists(match["path"]):
        raise HTTPException(status_code=404, detail="file not found")
    return FileResponse(match["path"], filename=filename)


@router.get("/audit-logs", summary="Inspect export audit records")
def list_audit_logs(
    org_id: uuid.UUID = Query(...),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = (
        select(AuditLog)
        .where(AuditLog.org_id == org_id, AuditLog.deleted_at.is_(None))
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    logs = list(db.scalars(stmt))
    return {
        "items": [
            {
                "id": str(a.id),
                "action": a.action,
                "target_type": a.target_type,
                "target_id": a.target_id,
                "actor": a.actor,
                "detail": a.detail,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in logs
        ]
    }
