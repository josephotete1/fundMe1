"""Serve the exported app without giving the API a frontend fallback route."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


# Reject hidden path segments before allowing the static file handler to read an asset.
class PublicAssets(StaticFiles):
    async def get_response(self, path: str, scope):
        if any(part.startswith(".") for part in Path(path).parts):
            raise HTTPException(404)
        return await super().get_response(path, scope)


# Serve the exported entry page and its public assets alongside the API routes.
def mount_web(app: FastAPI, directory: Path) -> None:
    if not (directory / "index.html").is_file():
        raise ValueError("The web export is missing. Build the web assets before starting.")
    for name in ("assets", "_expo"):
        app.mount(f"/{name}", PublicAssets(directory=directory / name), name=f"web_{name}")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(directory / "index.html", headers={"Content-Security-Policy": CSP})
