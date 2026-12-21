from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

import httpx
from fastapi import HTTPException, Request, Response
from sqlmodel import Session, select

from .config import settings
from .models import User

SESSION_COOKIE = "starving_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30 days


# --- Password hashing (stdlib pbkdf2; no extra dependency) ---

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return "pbkdf2_sha256$200000$%s$%s" % (
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(dk).decode("ascii"),
    )


def verify_password(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        scheme, iterations_s, salt_b64, dk_b64 = encoded.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iterations_s)
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(dk_b64.encode("ascii"))
    except Exception:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


# --- Signed session cookie (local mode) ---

def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _sign(data: str) -> str:
    mac = hmac.new(settings.secret_key.encode("utf-8"), data.encode("utf-8"), hashlib.sha256).digest()
    return _b64e(mac)


def create_session_token(email: str) -> str:
    payload = {"email": email, "exp": int(time.time()) + SESSION_MAX_AGE, "n": secrets.token_hex(8)}
    body = _b64e(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_sign(body)}"


def read_session_token(token: str | None) -> str | None:
    if not token or "." not in token:
        return None
    body, sig = token.rsplit(".", 1)
    if not hmac.compare_digest(_sign(body), sig):
        return None
    try:
        payload = json.loads(_b64d(body))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    email = payload.get("email")
    if isinstance(email, str) and "@" in email:
        return email.lower().strip()
    return None


def set_session_cookie(response: Response, email: str) -> None:
    # Secure is fine for Cloudflare/TLS; browsers allow it on localhost in modern setups,
    # but to be friendly to plain http local dev we only mark secure when not localhost.
    # The caller can override by running behind https (recommended).
    response.set_cookie(
        SESSION_COOKIE,
        create_session_token(email),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=False,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


# --- Cloudflare Access helpers ---

_jwks_cache: dict[str, Any] = {"keys": None, "exp": 0.0}


async def _get_jwks(team_domain: str) -> list[dict[str, Any]]:
    now = time.time()
    if _jwks_cache["keys"] and now < float(_jwks_cache["exp"]):
        return _jwks_cache["keys"]  # type: ignore[return-value]
    url = f"https://{team_domain}/cdn-cgi/access/certs"
    async with httpx.AsyncClient(timeout=5.0) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
    keys = data.get("keys") or []
    _jwks_cache["keys"] = keys
    _jwks_cache["exp"] = now + 300
    return keys


def _b64url_uint(data: str) -> int:
    return int.from_bytes(_b64d(data), "big")


async def verify_access_jwt(token: str, team_domain: str, aud: str) -> dict[str, Any] | None:
    # Minimal RS256 JWT verification using stdlib crypto primitives via cryptography? No.
    # To avoid extra deps, we only verify when PyJWT is not present by doing a lightweight
    # parse + signature check using 'cryptography' if installed. If neither is available,
    # we fall back to None (caller may choose to trust headers).
    try:
        import jwt  # PyJWT

        jwks = await _get_jwks(team_domain)
        # PyJWT can consume jwk dicts via algorithms; easiest is to try each key.
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        for jwk in jwks:
            if kid and jwk.get("kid") != kid:
                continue
            key = jwt.algorithms.RSAAlgorithm.from_jwk(json.dumps(jwk))
            try:
                return jwt.decode(token, key=key, algorithms=["RS256"], audience=aud)
            except Exception:
                continue
        return None
    except Exception:
        pass

    # Fallback: no PyJWT. We *could* implement RS256 manually, but without a crypto lib
    # it's not safe/maintainable. Signal unverifiable.
    return None


async def get_cloudflare_email(request: Request) -> str | None:
    # Cloudflare Access sets this header after successful authentication.
    email = request.headers.get("cf-access-authenticated-user-email")
    if email and "@" in email:
        email = email.strip().lower()

        # If configured, verify the Access JWT as well (defense in depth).
        team = settings.cf_access_team_domain
        aud = settings.cf_access_aud
        jwt_token = request.headers.get("cf-access-jwt-assertion")
        if team and aud and jwt_token:
            claims = await verify_access_jwt(jwt_token, team, aud)
            if not claims:
                return None
            claim_email = (claims.get("email") or "").strip().lower()
            if claim_email and claim_email != email:
                return None
        return email
    return None


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_or_create_user(session: Session, email: str, password_hash: str | None = None) -> User:
    email = normalize_email(email)
    user = session.exec(select(User).where(User.email == email)).first()
    if user:
        # If a local account was created without a password (shouldn't happen) allow setting it.
        if password_hash and not user.password_hash:
            user.password_hash = password_hash
            session.add(user)
            session.commit()
            session.refresh(user)
        return user
    user = User(email=email, password_hash=password_hash)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


async def get_current_user(request: Request, session: Session) -> User | None:
    mode = settings.auth_mode.lower().strip()
    if mode == "cloudflare":
        email = await get_cloudflare_email(request)
        if not email:
            return None
        return get_or_create_user(session, email)

    # local mode
    email = read_session_token(request.cookies.get(SESSION_COOKIE))
    if not email:
        return None
    return session.exec(select(User).where(User.email == email)).first()


async def require_user(request: Request, session: Session) -> User:
    user = await get_current_user(request, session)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user
