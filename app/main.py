"""SELFMAX application entrypoint: middleware, error format, routers, dashboard."""

import logging
import mimetypes
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from app import today
from app.body import routes as body_routes
from app.finance import routes as finance_routes
from app.growth import routes as growth_routes
from app.platform import auth, config, model, recommendations
from app.platform.schemas import ErrorResponse
from app.skin import routes as skin_routes

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("selfmax")

DASHBOARD_DIR = Path(__file__).resolve().parent.parent / "dashboard" / "out"

app = FastAPI(title="SELFMAX", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def request_context(request: Request, call_next):
    """Assign a request ID, add security headers, and log request metadata only:
    never bodies, query strings, headers, or cookies."""
    request.state.request_id = uuid.uuid4().hex
    started = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - started) * 1000
    logger.info(
        "%s %s %s %.0fms request_id=%s",
        request.method, request.url.path, response.status_code, elapsed_ms, request.state.request_id,
    )
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers["Cache-Control"] = "no-cache"
    elif response.status_code == 200 and request.url.path.startswith("/_next/static/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"  # file names carry a content hash
    return response


def _error(request: Request, status_code: int, message: str) -> JSONResponse:
    body = ErrorResponse(code=f"http_{status_code}", message=message, request_id=request.state.request_id)
    return JSONResponse(status_code=status_code, content=body.model_dump())


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    return _error(request, exc.status_code, str(exc.detail))


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Field locations only: the rejected values could be sensitive.
    fields = ", ".join(".".join(str(part) for part in error["loc"]) for error in exc.errors())
    return _error(request, 422, f"Invalid request: {fields}")


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Unhandled %s request_id=%s", type(exc).__name__, request.state.request_id)
    return _error(request, 500, "Internal error.")


# Not /healthz: Cloud Run reserves paths ending in "z" and never routes them to the app.
@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "selfmax"}


@app.get("/v1/model/usage", dependencies=[Depends(auth.require_access)])
def model_usage():
    now = datetime.now(UTC)
    daily, monthly = model.get_ledger().totals(now.strftime("%Y-%m-%d"), now.strftime("%Y-%m"))
    return {"daily": daily, "monthly": monthly, "monthly_limit": model.MONTHLY_USD,
            "model": config.OPENROUTER_MODEL, "configured": bool(config.OPENROUTER_API_KEY)}


app.include_router(auth.router)
app.include_router(finance_routes.router)
app.include_router(body_routes.router)
app.include_router(growth_routes.router)
app.include_router(skin_routes.router)
app.include_router(recommendations.router)
app.include_router(today.router)


def register_static_types() -> None:
    """Python's built-in type table lacks woff2 and the slim container image has no system
    MIME file, so without this the dashboard's fonts are served as application/octet-stream."""
    mimetypes.add_type("font/woff2", ".woff2")


register_static_types()

if DASHBOARD_DIR.is_dir():
    app.mount("/", StaticFiles(directory=DASHBOARD_DIR, html=True), name="dashboard")
