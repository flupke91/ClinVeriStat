"""FastAPI application factory with static SPA hosting and safe error handling."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from ..branding import get_branding
from ..engine import InvalidAnalysisInputError, REngineError
from ..io import DataLoadError
from ..protocols.registry import ProtocolNotFoundError
from .routes import router
from .store import SessionStore


STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(work_root: str | Path | None = None) -> FastAPI:
    branding = get_branding()
    app = FastAPI(
        title=branding.app_name,
        version=branding.app_version,
        description=branding.app_subtitle,
    )
    app.state.store = SessionStore(work_root=work_root)

    @app.exception_handler(DataLoadError)
    async def _handle_data_load_error(_req: Request, exc: DataLoadError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(InvalidAnalysisInputError)
    async def _handle_analysis_error(_req: Request, exc: InvalidAnalysisInputError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(REngineError)
    async def _handle_r_engine_error(_req: Request, exc: REngineError):
        return JSONResponse(status_code=400, content={"detail": f"R 双引擎执行失败：{exc}"})

    @app.exception_handler(ProtocolNotFoundError)
    async def _handle_protocol_error(_req: Request, exc: ProtocolNotFoundError):
        return JSONResponse(status_code=400, content={"detail": f"未注册的统计协议：{exc}"})

    @app.exception_handler(ValueError)
    async def _handle_value_error(_req: Request, exc: ValueError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    app.include_router(router)

    if (STATIC_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=str(STATIC_DIR / "assets")), name="assets")

    @app.get("/{full_path:path}")
    async def _spa_fallback(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "API endpoint not found"})
        candidate = (STATIC_DIR / full_path).resolve()
        if (
            full_path
            and candidate.is_file()
            and candidate.is_relative_to(STATIC_DIR.resolve())
        ):
            return FileResponse(str(candidate))
        index_html = STATIC_DIR / "index.html"
        if index_html.is_file():
            return FileResponse(str(index_html))
        return JSONResponse(
            status_code=200,
            content={
                "app": branding.app_name,
                "status": "backend_ready",
                "hint": "前端尚未构建，请在 frontend/ 目录运行 npm run build。",
            },
        )

    return app
