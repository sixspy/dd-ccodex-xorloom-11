"""Xorloom 数控主轴黑匣 — FastAPI 入口，端口 14911。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from xorloom import db, seed
from xorloom.routes.api import router as api_router

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"


def create_app() -> FastAPI:
    app = FastAPI(title="Xorloom 主轴黑匣", version="0.1.0")
    db.init_schema()
    seed.bootstrap_database()

    app.include_router(api_router)

    cuts_pkg = Path(__file__).parent / "comb" / "cuts"
    for path in sorted(cuts_pkg.glob("cut_*.py")):
        mod_name = f"xorloom.comb.cuts.{path.stem}"
        module = __import__(mod_name, fromlist=["router"])
        if hasattr(module, "router"):
            app.include_router(module.router)

    if STATIC_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")

    @app.get("/")
    def index():
        index_path = STATIC_DIR / "index.html"
        return FileResponse(index_path)

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "xorloom", "port": 14911}

    return app


app = create_app()