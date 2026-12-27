import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

# /srv/backend/app/web.py -> /srv/frontend/dist (also frontend/dist in a checkout)
DEFAULT_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def frontend_root(root: Path | None = None) -> Path | None:
    path = root or Path(os.getenv("TWIGGY_FRONTEND_DIST", DEFAULT_DIST))
    return path if (path / "index.html").is_file() else None


def mount_frontend(app: FastAPI, root: Path | None = None) -> bool:
    """Serve the built SPA at exact routes only, so /mcp and /api keep their handlers."""
    dist = frontend_root(root)
    if dist is None:
        return False
    index = dist / "index.html"
    icon = dist / "tiffin.svg"

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/connect", methods=["GET", "HEAD"], include_in_schema=False)
    def home():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    if icon.is_file():

        @app.api_route("/tiffin.svg", methods=["GET", "HEAD"], include_in_schema=False)
        def tiffin():
            return FileResponse(icon)

    if (dist / "assets").is_dir():
        # StaticFiles resolves paths and rejects anything outside the directory.
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")
    return True
