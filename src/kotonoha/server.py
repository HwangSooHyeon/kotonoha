"""엔진의 로컬 HTTP 서버.

- 127.0.0.1에서만 연다.
- /api/* 는 실행마다 새로 만든 토큰을 `X-Kotonoha-Token` 헤더로 요구한다.
- 배포본에서는 빌드된 화면(ui/dist)을 / 에서 함께 내준다. 개발 중에는 Vite 개발 서버가 /api 를 이쪽으로 넘긴다.
"""

from __future__ import annotations

import platform
import sys
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.staticfiles import StaticFiles

from . import APP_NAME, __version__


def create_app(token: str, ui_dir: Path | None = None) -> FastAPI:
    def require_token(x_kotonoha_token: str = Header(default="")) -> None:
        if x_kotonoha_token != token:
            raise HTTPException(status_code=401, detail="invalid token")

    app = FastAPI(title=APP_NAME, version=__version__, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/api/health", dependencies=[Depends(require_token)])
    def health() -> dict:
        return {
            "name": APP_NAME,
            "version": __version__,
            "python": platform.python_version(),
            "platform": sys.platform,
            "frozen": bool(getattr(sys, "frozen", False)),
        }

    if ui_dir is not None and (ui_dir / "index.html").exists():
        app.mount("/", StaticFiles(directory=ui_dir, html=True), name="ui")

    return app
