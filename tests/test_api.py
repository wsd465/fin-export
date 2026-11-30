"""Smoke tests for the HTTP layer."""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import (
    AccountingMapping,
    AuditLog,
    ExportBatch,
    ExportRowSnapshot,
    ReceiptWriteOff,
    ReceivableConfirmation,
)

PERIOD = "2026-09"


@pytest.fixture()
def client():
    return TestClient(app)


@pytest.fixture()
def seeded(org_id, site_id):
    """Create a minimal org dataset directly and clean up afterwards."""
    session = SessionLocal()
    try:
        session.add(
            AccountingMapping(
                org_id=org_id,
                site_id=site_id,
                charge_type="会员费",
                revenue_subject_code="6001",
                receivable_subject_code="1122",
                tax_subject_code="2221",
                tax_rate_bp=600,
                effective_from=date(2026, 1, 1),
                is_active=True,
            )
        )
        session.add(
            ReceivableConfirmation(
                org_id=org_id,
                site_id=site_id,
                contract_no="HT-API-1",
                enterprise_name="启明合成材料有限公司",
                charge_type="会员费",
                period=PERIOD,
                amount_excl_tax_cents=1_000_000,
                tax_cents=60_000,
                amount_incl_tax_cents=1_060_000,
            )
        )
        session.add(
            ReceiptWriteOff(
                org_id=org_id,
                site_id=site_id,
                bank_serial_no="BK-API-1",
                received_on=date(2026, 9, 5),
                enterprise_name="启明合成材料有限公司",
                installment_no=1,
                write_off_amount_cents=1_060_000,
                period=PERIOD,
            )
        )
        session.commit()
        yield
    finally:
        session.rollback()
        for model in (
            AuditLog,
            ExportRowSnapshot,
            ExportBatch,
            ReceiptWriteOff,
            ReceivableConfirmation,
            AccountingMapping,
        ):
            session.query(model).filter(model.org_id == org_id).delete()
        session.commit()
        session.close()


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_export_endpoint_roundtrip(client, org_id, seeded):
    resp = client.post(
        "/api/exports",
        json={"org_id": str(org_id), "period": PERIOD, "actor": "api-test"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["kind"] == "original"
    assert body["receivable_rows"] == 1
    assert body["receipt_rows"] == 1
    assert body["total_incl_tax_cents"] == 1_060_000
    assert len(body["files"]) == 4


def test_export_missing_mapping_returns_422(client, org_id, site_id, seeded):
    from app.db import SessionLocal as SL
    from app.models import ReceivableConfirmation as RC

    session = SL()
    try:
        session.add(
            RC(
                org_id=org_id,
                site_id=site_id,
                contract_no="HT-API-2",
                enterprise_name="恒岳智能装备有限公司",
                charge_type="停车费",
                period=PERIOD,
                amount_excl_tax_cents=100_000,
                tax_cents=6_000,
                amount_incl_tax_cents=106_000,
            )
        )
        session.commit()
    finally:
        session.close()

    resp = client.post(
        "/api/exports", json={"org_id": str(org_id), "period": PERIOD}
    )
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["missing_charge_types"] == ["停车费"]


def test_export_bad_period_returns_422(client, org_id):
    resp = client.post(
        "/api/exports", json={"org_id": str(org_id), "period": "2026-9"}
    )
    assert resp.status_code == 422


def test_list_exports_and_audit_logs(client, org_id, seeded):
    client.post("/api/exports", json={"org_id": str(org_id), "period": PERIOD})

    listing = client.get("/api/exports", params={"org_id": str(org_id)})
    assert listing.status_code == 200
    assert len(listing.json()["items"]) == 1

    logs = client.get("/api/audit-logs", params={"org_id": str(org_id)})
    assert logs.status_code == 200
    actions = [i["action"] for i in logs.json()["items"]]
    assert "export_period" in actions


def test_download_export_file(client, org_id, seeded):
    created = client.post(
        "/api/exports", json={"org_id": str(org_id), "period": PERIOD}
    ).json()
    batch_id = created["batch_id"]

    resp = client.get(
        f"/api/exports/{batch_id}/files/receipt-writeoff.csv"
    )
    assert resp.status_code == 200
    assert resp.content.startswith(b"\xef\xbb\xbf")


def test_download_unknown_file_404(client, org_id, seeded):
    created = client.post(
        "/api/exports", json={"org_id": str(org_id), "period": PERIOD}
    ).json()
    resp = client.get(f"/api/exports/{created['batch_id']}/files/nope.csv")
    assert resp.status_code == 404
