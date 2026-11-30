"""FastAPI application entry point."""
from __future__ import annotations

from fastapi import FastAPI

from app.api.routes import router
from app.config import get_settings

settings = get_settings()

app = FastAPI(
    title="财务软件对接导出服务",
    description=(
        "按期间导出应收确认与实收核销两类明细（xlsx + CSV UTF-8 BOM），"
        "支持已导出期间的调整明细、科目映射校验与审计记录。"
    ),
    version="1.0.0",
)

app.include_router(router, prefix=settings.api_prefix)


@app.get("/health", tags=["ops"])
def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok", "app": settings.app_name}
