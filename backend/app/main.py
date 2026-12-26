import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import select, text, update

from app.config import get_settings
from app.database import SessionLocal, engine
from app.models import Device
from app.routes import auth, device_agent, devices, recordings
from app.security.dependencies import Db
from app.services import sessions
from app.websocket import endpoint
from app.websocket.hub import hub

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

SWEEP_SECONDS = 2


@asynccontextmanager
async def lifespan(app: FastAPI):
    # No connection survives a restart, so neither does a session.
    async with SessionLocal() as db:
        await db.execute(update(Device).values(status="offline"))
        await db.commit()
        await sessions.end_matching(db, "server_restarted")
    sweeper = asyncio.create_task(sessions.sweep_forever(SWEEP_SECONDS))
    yield
    sweeper.cancel()
    hub.clear()
    await engine.dispose()


_docs = get_settings().enable_docs
app = FastAPI(
    title="Private Remote Desktop Viewer",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if _docs else None,
    redoc_url=None,
    openapi_url="/openapi.json" if _docs else None,
)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; connect-src 'self'; img-src 'self' data: blob:; "
    "media-src 'self' blob: mediastream:; style-src 'self' 'unsafe-inline'; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    if request.url.path != "/docs":  # the docs page loads its scripts from a CDN
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    if get_settings().cookie_secure:  # an HTTPS deployment
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(auth.router, prefix="/api/v1")
app.include_router(devices.router, prefix="/api/v1")
app.include_router(device_agent.router, prefix="/api/v1")
app.include_router(recordings.router, prefix="/api/v1")
app.include_router(endpoint.router)


@app.get("/health", tags=["health"])
async def health(db: Db):
    await db.execute(select(text("1")))
    return {"status": "ok"}


# The dashboard. Registered last so it never shadows the API.
_static = Path(get_settings().static_dir).resolve()
if (_static / "index.html").is_file():

    @app.get("/{path:path}", include_in_schema=False)
    async def dashboard(path: str):
        if path.startswith(("api/", "ws/")):
            raise HTTPException(404)
        file = (_static / path).resolve()
        if path and file.is_relative_to(_static) and file.is_file():
            return FileResponse(file)
        return FileResponse(_static / "index.html", headers={"Cache-Control": "no-cache"})
