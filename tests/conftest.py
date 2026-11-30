"""Shared pytest fixtures."""
from __future__ import annotations

import os
import uuid
from collections.abc import Generator

import pytest

os.environ.setdefault(
    "DATABASE_URL", "postgresql+psycopg2://postgres@127.0.0.1:5433/msp"
)
os.environ.setdefault("EXPORT_OUTPUT_DIR", "./exports-test")

from sqlalchemy import delete  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import (  # noqa: E402
    AccountingMapping,
    AuditLog,
    ExportBatch,
    ExportRowSnapshot,
    ReceiptWriteOff,
    ReceivableConfirmation,
)


@pytest.fixture(scope="session", autouse=True)
def _schema() -> Generator[None, None, None]:
    """Ensure the schema exists (alembic normally creates it)."""
    Base.metadata.create_all(engine)
    yield


@pytest.fixture()
def org_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture()
def site_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture()
def db(org_id: uuid.UUID) -> Generator[Session, None, None]:
    """Provide a session whose teardown removes this test's rows."""
    session = SessionLocal()
    try:
        yield session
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
            session.execute(delete(model).where(model.org_id == org_id))
        session.commit()
        session.close()
