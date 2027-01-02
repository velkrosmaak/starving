from __future__ import annotations

import base64
import json
import logging
import os
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from .config import settings

logger = logging.getLogger(__name__)


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _default_vapid_path() -> Path:
    db = settings.database_url or ""
    if db.startswith("sqlite:////"):
        # /data/starving.db -> /data/vapid.json
        db_path = Path(db[len("sqlite:////") - 1 :])
        return db_path.parent / "vapid.json"
    if db.startswith("sqlite:///"):
        db_path = Path(db[len("sqlite:///") :])
        return db_path.parent / ".vapid.json"
    return Path(".vapid.json")


def _load_or_create_vapid() -> dict[str, str]:
    # Env/config override takes precedence.
    pub = (settings.vapid_public_key or "").strip()
    priv = (settings.vapid_private_key or "").strip()
    if pub and priv:
        return {"public_key": pub, "private_key": priv}

    path = _default_vapid_path()
    if path.exists():
        try:
            data = json.loads(path.read_text())
            if isinstance(data, dict) and data.get("public_key") and data.get("private_key"):
                return {"public_key": str(data["public_key"]), "private_key": str(data["private_key"])}
        except Exception:
            logger.warning("Failed to read VAPID key file at %s", path)

    # Generate new keypair.
    private_key = ec.generate_private_key(ec.SECP256R1())
    private_bytes = private_key.private_numbers().private_value.to_bytes(32, "big")
    public_bytes = private_key.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    data = {
        "public_key": _b64u_encode(public_bytes),
        "private_key": _b64u_encode(private_bytes),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass
    except Exception:
        logger.warning("Could not persist VAPID keys to %s; using ephemeral keys", path)
    return data


_VAPID: dict[str, str] | None = None


def get_vapid() -> dict[str, str]:
    global _VAPID
    if _VAPID is None:
        _VAPID = _load_or_create_vapid()
    return _VAPID


def get_vapid_public_key() -> str:
    return get_vapid()["public_key"]


def get_vapid_private_key() -> str:
    return get_vapid()["private_key"]


def get_vapid_claims() -> dict[str, str]:
    subject = (settings.vapid_subject or "").strip() or "mailto:starving@localhost"
    return {"sub": subject}


def _private_key_for_webpush(private_key_b64u: str):
    """Return a private key representation accepted by pywebpush."""
    # pywebpush accepts a base64url-encoded raw 32-byte private key string.
    # Also accept PEM if someone configured it that way.
    s = (private_key_b64u or "").strip()
    if s.startswith("-----BEGIN"):
        return s
    # Validate it's base64url-encoded 32 bytes.
    try:
        raw = _b64u_decode(s)
        if len(raw) == 32:
            return s
    except Exception:
        pass
    return s


def send_push(subscription_info: dict[str, Any], payload: dict[str, Any]) -> tuple[bool, int | None]:
    """Send a Web Push notification. Returns (ok, status_code)."""
    try:
        from pywebpush import WebPushException, webpush
    except Exception as e:
        logger.info("pywebpush not available: %s", e)
        return False, None

    try:
        webpush(
            subscription_info=subscription_info,
            data=json.dumps(payload),
            vapid_private_key=_private_key_for_webpush(get_vapid_private_key()),
            vapid_claims=get_vapid_claims(),
        )
        return True, 201
    except WebPushException as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        logger.info("Web push failed (%s): %s", status, e)
        return False, status
    except Exception as e:
        logger.info("Web push error: %s", e)
        return False, None
