"""Private access: one access token, exchanged for an httpOnly session cookie.

Accepted on requests as `Authorization: Bearer <token>`, `X-Selfmax-Token`, or
the session cookie. Query-string tokens are not accepted (they end up in logs).
"""

import hmac

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from app.platform import config

SESSION_COOKIE = "selfmax_session"
SESSION_MAX_AGE = 30 * 24 * 3600

router = APIRouter()


def _token_matches(supplied: str) -> bool:
    if not config.ACCESS_TOKEN:
        raise HTTPException(status_code=503, detail="Private access is not configured.")
    return bool(supplied) and hmac.compare_digest(supplied, config.ACCESS_TOKEN)


def require_access(request: Request) -> None:
    auth_header = request.headers.get("authorization", "")
    supplied = (
        auth_header[7:].strip()
        if auth_header.lower().startswith("bearer ")
        else request.headers.get("x-selfmax-token") or request.cookies.get(SESSION_COOKIE) or ""
    )
    if not _token_matches(supplied.strip()):
        raise HTTPException(status_code=401, detail="Private access required.")


class SessionRequest(BaseModel):
    token: str


@router.post("/auth/session", status_code=204)
def create_session(body: SessionRequest, response: Response) -> None:
    token = body.token.strip()
    if not _token_matches(token):
        raise HTTPException(status_code=401, detail="Invalid access token.")
    response.set_cookie(
        SESSION_COOKIE, token, max_age=SESSION_MAX_AGE, httponly=True, secure=True, samesite="strict"
    )


@router.get("/auth/session", status_code=204)
def check_session(request: Request) -> None:
    require_access(request)


@router.delete("/auth/session", status_code=204)
def end_session(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True, samesite="strict")
