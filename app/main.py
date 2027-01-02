from __future__ import annotations

import secrets
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import quote_plus

from fastapi import BackgroundTasks, Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, select

from .auth import (
    clear_session_cookie,
    get_current_user,
    get_or_create_user,
    hash_password,
    identity_email,
    is_home_bypass,
    normalize_email,
    set_session_cookie,
    verify_password,
)
from .categories import categorize, category_rank, CATEGORY_ORDER, normalize_name
from .config import settings
from .db import get_session, init_db
from .images import lookup_product_image
from .models import ListItem, PushSubscription, User
from .push import get_vapid_public_key, get_vapid_subject, send_push

app = FastAPI(title=settings.app_name)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")
templates.env.globals["app_name"] = settings.app_name
templates.env.globals["static_v"] = "20270101a"


@app.on_event("startup")
def on_startup() -> None:
    init_db()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _redirect(url: str = "/") -> RedirectResponse:
    return RedirectResponse(url=url, status_code=303)


async def _render(request: Request, template: str, context: dict | None = None, status_code: int = 200):
    data = dict(context or {})
    data.setdefault("auth_mode", settings.auth_mode.lower())
    data.setdefault("can_switch_identity", await is_home_bypass(request))
    data.setdefault("home_user_email", settings.home_user_email)
    return templates.TemplateResponse(request, template, data, status_code=status_code)


def _extract_voice_token(request: Request, payload: dict | None = None) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth.split(" ", 1)[1].strip() or None
    header_token = request.headers.get("x-voice-token")
    if header_token:
        return header_token.strip()
    qp = request.query_params.get("token")
    if qp:
        return qp.strip()
    if payload:
        for key in ("token", "secret", "api_key", "voice_token"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


async def _get_add_actor(request: Request, session: Session, payload: dict | None = None) -> User | None:
    # Voice/webhook auth takes precedence so voice adds keep their stable attribution
    # even when the request also arrives from a trusted home IP.
    configured = (settings.voice_add_token or "").strip()
    if configured:
        provided = _extract_voice_token(request, payload)
        if provided and secrets.compare_digest(provided, configured):
            actor_email = None
            if payload:
                for key in ("added_by", "email", "user_email", "actor"):
                    value = payload.get(key)
                    if isinstance(value, str) and "@" in value:
                        actor_email = normalize_email(value)
                        break
            return get_or_create_user(session, actor_email or "voice-assistant@local")

    # Normal browser/session / Cloudflare Access / home-network auth.
    return await get_current_user(request, session)


def _group_items(items: list[ListItem]) -> list[dict]:
    unchecked = [i for i in items if not i.checked]
    checked = [i for i in items if i.checked]

    def sort_key(i: ListItem):
        return (category_rank(i.category), i.name.lower())

    unchecked.sort(key=sort_key)
    checked.sort(key=sort_key)

    groups: list[dict] = []
    for bucket, label in ((unchecked, None), (checked, "Checked off")):
        if not bucket:
            continue
        by_cat: dict[str, list[ListItem]] = {}
        for item in bucket:
            by_cat.setdefault(item.category, []).append(item)
        # preserve category order
        ordered_cats = sorted(by_cat.keys(), key=lambda c: (0 if label is None else 1, category_rank(c), c))
        # but for unchecked, follow CATEGORY_ORDER naturally; for checked keep same order
        if label is None:
            ordered_cats = [c for c in CATEGORY_ORDER if c in by_cat] + [c for c in by_cat.keys() if c not in CATEGORY_ORDER]
        for cat in ordered_cats:
            groups.append({"name": cat, "checked": label is not None, "items": by_cat[cat]})
    return groups


def _popular_items(session: Session, limit: int = 12) -> list[dict]:
    # "Regulars" based on what users actually add/check on this list.
    items = session.exec(select(ListItem)).all()
    counts: Counter[str] = Counter()
    display: dict[str, str] = {}
    images: dict[str, str | None] = {}
    categories: dict[str, str] = {}
    for it in items:
        key = it.name_norm
        counts[key] += 1
        # prefer most recent-ish display name / image
        display[key] = it.name
        if it.image_url and not images.get(key):
            images[key] = it.image_url
        categories[key] = it.category
    popular = []
    for key, count in counts.most_common(limit):
        popular.append(
            {
                "name": display[key],
                "name_norm": key,
                "count": count,
                "image_url": images.get(key),
                "category": categories.get(key, "Other"),
            }
        )
    return popular


@app.get("/", response_class=HTMLResponse)
async def index(request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        return _redirect("/login")

    items = session.exec(select(ListItem)).all()
    groups = _group_items(items)
    popular = _popular_items(session, limit=200)
    return await _render(
        request,
        "index.html",
        {
            "user": user,
            "groups": groups,
            "popular": popular,
            "category_order": CATEGORY_ORDER,
        },
    )


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if user:
        return _redirect("/")
    return await _render(
        request,
        "login.html",
        {"error": None, "next": request.query_params.get("next", "/")},
    )


@app.post("/login")
async def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    session: Session = Depends(get_session),
):
    if settings.auth_mode.lower() == "cloudflare":
        raise HTTPException(status_code=400, detail="Login is handled by Cloudflare Access")

    email_n = normalize_email(email)
    user = session.exec(select(User).where(User.email == email_n)).first()
    if not user or not verify_password(password, user.password_hash):
        return await _render(
            request,
            "login.html",
            {"error": "Invalid email or password.", "next": "/"},
            status_code=400,
        )
    resp = _redirect("/")
    set_session_cookie(resp, user.email)
    return resp


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    if settings.auth_mode.lower() == "cloudflare":
        return await _render(
            request,
            "register.html",
            {
                "error": "This app is configured to use Cloudflare Access. Create users via your Access policy instead."
            },
            status_code=400,
        )
    return await _render(request, "register.html", {"error": None})


@app.post("/register")
async def register(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    password_confirm: str = Form(""),
    session: Session = Depends(get_session),
):
    if settings.auth_mode.lower() == "cloudflare":
        raise HTTPException(status_code=400, detail="Registration is disabled in Cloudflare Access mode")

    email_n = normalize_email(email)
    if "@" not in email_n or "." not in email_n.split("@")[-1]:
        return await _render(
            request, "register.html", {"error": "Please enter a valid email address."}, status_code=400
        )
    if len(password) < 8:
        return await _render(
            request, "register.html", {"error": "Password must be at least 8 characters."}, status_code=400
        )
    if password_confirm and password_confirm != password:
        return await _render(
            request, "register.html", {"error": "Passwords do not match."}, status_code=400
        )
    existing = session.exec(select(User).where(User.email == email_n)).first()
    if existing:
        return await _render(
            request, "register.html", {"error": "An account with that email already exists."}, status_code=400
        )

    user = get_or_create_user(session, email_n, password_hash=hash_password(password))
    resp = _redirect("/")
    set_session_cookie(resp, user.email)
    return resp


@app.post("/logout")
async def logout():
    resp = _redirect("/login")
    clear_session_cookie(resp)
    return resp


@app.post("/identity")
async def choose_identity(
    request: Request,
    identity: str = Form(...),
    session: Session = Depends(get_session),
):
    """Pick a per-person identity on a trusted home network when Access is bypassed."""
    if not await is_home_bypass(request):
        raise HTTPException(status_code=403, detail="Identity selection is only available on a trusted home network")
    resp = _redirect("/")
    value = normalize_email(identity)
    if value == "home":
        clear_session_cookie(resp)
        return resp
    email = identity_email(value)
    if not email:
        raise HTTPException(status_code=400, detail="Invalid identity (use a name or email address)")
    get_or_create_user(session, email)
    set_session_cookie(resp, email)
    return resp


def _item_to_dict(item: ListItem) -> dict:
    return {
        "id": item.id,
        "name": item.name,
        "name_norm": item.name_norm,
        "category": item.category,
        "category_override": bool(getattr(item, "category_override", False)),
        "image_url": item.image_url,
        "checked": item.checked,
        "quantity": item.quantity,
        "added_by_email": item.added_by_email,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "updated_at": item.updated_at.isoformat() if item.updated_at else None,
    }


def _list_state(session: Session) -> dict:
    items = session.exec(select(ListItem)).all()
    latest = max((i.updated_at for i in items if i.updated_at), default=None)
    # simple version token for polling clients
    version = latest.isoformat() if latest else "empty"
    version = f"{version}:{len(items)}:{sum(1 for i in items if i.checked)}"
    recent = sorted(items, key=lambda i: (i.updated_at or i.created_at), reverse=True)[:5]
    return {
        "version": version,
        "count": len(items),
        "unchecked_count": sum(1 for i in items if not i.checked),
        "latest_updated_at": latest.isoformat() if latest else None,
        "recent": [_item_to_dict(i) for i in recent],
    }


async def _add_or_reactivate_item(
    session: Session,
    *,
    raw_name: str,
    quantity: int,
    actor_email: str | None,
) -> tuple[ListItem | None, str]:
    raw = " ".join((raw_name or "").strip().split())
    if not raw:
        return None, "empty"
    norm = normalize_name(raw)
    if not norm:
        return None, "empty"

    existing = session.exec(select(ListItem).where(ListItem.name_norm == norm)).first()
    if existing:
        was_checked = bool(existing.checked)
        existing.quantity = max(1, (existing.quantity or 1) + max(1, int(quantity or 1)))
        existing.checked = False  # re-add/uncheck if it was checked off
        existing.updated_at = _utcnow()
        if actor_email:
            existing.added_by_email = actor_email
        # If rules improved and the user never manually chose a category, refresh it.
        if not getattr(existing, "category_override", False):
            existing.category = categorize(raw)
        # If it somehow lost an image, try to fill it.
        if not existing.image_url:
            existing.image_url = await lookup_product_image(raw)
        session.add(existing)
        session.commit()
        session.refresh(existing)
        return existing, "reactivated" if was_checked else "incremented"

    image_url = await lookup_product_image(raw)
    item = ListItem(
        name=raw,
        name_norm=norm,
        category=categorize(raw),
        image_url=image_url,
        checked=False,
        quantity=max(1, int(quantity or 1)),
        added_by_email=actor_email,
        category_override=False,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    return item, "created"


@app.post("/items/add")
async def add_item(
    request: Request,
    background_tasks: BackgroundTasks,
    name: str = Form(""),
    quantity: int = Form(1),
    session: Session = Depends(get_session),
):
    user = await get_current_user(request, session)
    if not user:
        if _wants_json(request):
            raise HTTPException(status_code=401, detail="Not authenticated")
        return _redirect("/login")

    raw_name = name
    qty = quantity
    # Support JSON bodies (used by offline sync / fetch clients).
    content_type = (request.headers.get("content-type") or "").lower()
    if (not raw_name) and "application/json" in content_type:
        try:
            body = await request.json()
            if isinstance(body, dict):
                raw_name = str(body.get("name") or body.get("item") or body.get("text") or "")
                if body.get("quantity") is not None:
                    qty = int(body.get("quantity") or 1)
        except Exception:
            pass

    item, status = await _add_or_reactivate_item(
        session,
        raw_name=raw_name,
        quantity=qty,
        actor_email=user.email,
    )
    if item and status in ("created", "reactivated"):
        background_tasks.add_task(_notify_other_subscribers_bg, actor_email=user.email, payload=_push_payload("added", item.name, user.email))
    if _wants_json(request):
        if not item:
            return JSONResponse({"ok": False, "status": status, "detail": "Missing item name"}, status_code=400)
        return JSONResponse(
            {
                "ok": True,
                "status": status,
                "item": _item_to_dict(item),
                "list": _list_state(session),
            }
        )
    return _redirect("/")


@app.get("/api/list/state")
async def list_state(request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return _list_state(session)


@app.api_route("/api/items/add", methods=["POST", "GET"])
async def api_add_item(request: Request, background_tasks: BackgroundTasks, session: Session = Depends(get_session)):
    payload: dict = {}
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        try:
            body = await request.json()
            if isinstance(body, dict):
                payload = body
        except Exception:
            payload = {}
    else:
        # Accept form-encoded or query-style params for webhook tools like IFTTT.
        try:
            form = await request.form()
            payload = {k: str(v) for k, v in form.items()}
        except Exception:
            payload = {}

    # Also allow query params (convenient for simple webhook setup).
    for key in ("name", "item", "text", "q", "quantity", "qty", "token", "secret", "added_by", "email"):
        if key not in payload and request.query_params.get(key) is not None:
            payload[key] = request.query_params.get(key)

    actor = await _get_add_actor(request, session, payload)
    if not actor:
        raise HTTPException(status_code=401, detail="Not authenticated")

    raw_name = (
        payload.get("name")
        or payload.get("item")
        or payload.get("text")
        or payload.get("q")
        or ""
    )
    quantity_raw = payload.get("quantity") or payload.get("qty") or 1
    try:
        quantity = int(quantity_raw)
    except Exception:
        quantity = 1

    item, status = await _add_or_reactivate_item(
        session,
        raw_name=str(raw_name),
        quantity=quantity,
        actor_email=actor.email,
    )
    if not item:
        raise HTTPException(status_code=400, detail="Missing item name")

    if status in ("created", "reactivated"):
        background_tasks.add_task(_notify_other_subscribers_bg, actor_email=actor.email, payload=_push_payload("added", item.name, actor.email))

    return JSONResponse(
        {
            "ok": True,
            "status": status,
            "item": _item_to_dict(item),
            "list": _list_state(session),
        }
    )


def _wants_json(request: Request) -> bool:
    accept = (request.headers.get("accept") or "").lower()
    xrw = (request.headers.get("x-requested-with") or "").lower()
    return "application/json" in accept or xrw == "fetch"


@app.post("/items/{item_id}/toggle")
async def toggle_item(item_id: int, request: Request, background_tasks: BackgroundTasks, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        if _wants_json(request):
            raise HTTPException(status_code=401, detail="Not authenticated")
        return _redirect("/login")
    item = session.get(ListItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    item.checked = not item.checked
    item.updated_at = _utcnow()
    session.add(item)
    session.commit()
    session.refresh(item)
    if item.checked:
        background_tasks.add_task(_notify_other_subscribers_bg, actor_email=user.email, payload=_push_payload("checked", item.name, user.email))
    if _wants_json(request):
        return JSONResponse({"ok": True, "item": _item_to_dict(item), "list": _list_state(session)})
    return _redirect("/")


@app.post("/items/{item_id}/delete")
async def delete_item(item_id: int, request: Request, background_tasks: BackgroundTasks, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        if _wants_json(request):
            raise HTTPException(status_code=401, detail="Not authenticated")
        return _redirect("/login")
    item = session.get(ListItem, item_id)
    deleted_id = item_id
    deleted_name = item.name if item else None
    if item:
        session.delete(item)
        session.commit()
        if deleted_name:
            background_tasks.add_task(_notify_other_subscribers_bg, actor_email=user.email, payload=_push_payload("deleted", deleted_name, user.email))
    if _wants_json(request):
        return JSONResponse({"ok": True, "deleted_id": deleted_id, "list": _list_state(session)})
    return _redirect("/")


@app.post("/items/clear-checked")
async def clear_checked(request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        if _wants_json(request):
            raise HTTPException(status_code=401, detail="Not authenticated")
        return _redirect("/login")
    items = session.exec(select(ListItem).where(ListItem.checked == True)).all()  # noqa: E712
    deleted_ids = [i.id for i in items]
    for item in items:
        session.delete(item)
    session.commit()
    if _wants_json(request):
        return JSONResponse({"ok": True, "deleted_ids": deleted_ids, "list": _list_state(session)})
    return _redirect("/")


@app.post("/items/{item_id}/category")
async def set_item_category(
    item_id: int,
    request: Request,
    category: str = Form(""),
    session: Session = Depends(get_session),
):
    user = await get_current_user(request, session)
    if not user:
        if _wants_json(request):
            raise HTTPException(status_code=401, detail="Not authenticated")
        return _redirect("/login")
    item = session.get(ListItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")

    raw_category = (category or "").strip()
    if raw_category.lower() == "auto":
        item.category = categorize(item.name)
        item.category_override = False
    else:
        chosen = None
        for c in CATEGORY_ORDER:
            if c.lower() == raw_category.lower():
                chosen = c
                break
        if not chosen:
            raise HTTPException(status_code=400, detail="Invalid category")
        item.category = chosen
        item.category_override = True

    item.updated_at = _utcnow()
    session.add(item)
    session.commit()
    session.refresh(item)
    if _wants_json(request):
        return JSONResponse({"ok": True, "item": _item_to_dict(item), "list": _list_state(session)})
    return _redirect("/")


@app.post("/items/{item_id}/image-refresh")
async def refresh_image(item_id: int, request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        return _redirect("/login")
    item = session.get(ListItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    item.image_url = await lookup_product_image(item.name)
    # Also re-run category rules (helps when categorization rules improve), but
    # never override a user's manual category choice.
    if not getattr(item, "category_override", False):
        item.category = categorize(item.name)
    item.updated_at = _utcnow()
    session.add(item)
    session.commit()
    return _redirect("/")


@app.get("/sw.js")
async def service_worker():
    # Served from root scope so it can control the whole app for offline use.
    return FileResponse(
        "app/static/sw.js",
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
    )


def _push_payload(kind: str, item_name: str, actor_email: str | None) -> dict:
    actor = (actor_email or "Someone").strip() or "Someone"
    if actor == "voice-assistant@local":
        actor = "Voice assistant"
    if kind == "added":
        title = "Item added"
        body = f"{actor} added {item_name}"
    elif kind == "checked":
        title = "Item checked off"
        body = f"{actor} checked off {item_name}"
    elif kind == "deleted":
        title = "Item removed"
        body = f"{actor} removed {item_name}"
    else:
        title = "Shopping list updated"
        body = f"{actor} updated {item_name}"
    return {
        "title": title,
        "body": body,
        "url": "/",
        "tag": f"starving-{kind}",
    }


def _notify_other_subscribers_bg(*, actor_email: str | None, payload: dict) -> None:
    from .db import engine
    try:
        with Session(engine) as session:
            subs = session.exec(select(PushSubscription)).all()
            stale: list[PushSubscription] = []
            for sub in subs:
                if actor_email and sub.user_email and sub.user_email.lower() == actor_email.lower():
                    continue
                sub_info = {
                    "endpoint": sub.endpoint,
                    "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
                }
                ok, status = send_push(sub_info, payload)
                if not ok and status in (404, 410):
                    stale.append(sub)
            for sub in stale:
                session.delete(sub)
            if stale:
                session.commit()
    except Exception:
        return


@app.get("/api/push/public-key")
async def push_public_key(request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {"publicKey": get_vapid_public_key()}


@app.post("/api/push/subscribe")
async def push_subscribe(request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Invalid subscription")
    endpoint = str(body.get("endpoint") or "").strip()
    keys = body.get("keys") or {}
    p256dh = str((keys or {}).get("p256dh") or "").strip()
    auth = str((keys or {}).get("auth") or "").strip()
    if not endpoint or not p256dh or not auth:
        raise HTTPException(status_code=400, detail="Invalid subscription payload")

    existing = session.exec(select(PushSubscription).where(PushSubscription.endpoint == endpoint)).first()
    if existing:
        existing.p256dh = p256dh
        existing.auth = auth
        existing.user_email = user.email
        existing.updated_at = _utcnow()
        session.add(existing)
    else:
        session.add(PushSubscription(endpoint=endpoint, p256dh=p256dh, auth=auth, user_email=user.email))
    session.commit()
    return {"ok": True}


@app.post("/api/push/unsubscribe")
async def push_unsubscribe(request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        body = await request.json()
    except Exception:
        body = {}
    endpoint = str((body or {}).get("endpoint") or "").strip() if isinstance(body, dict) else ""
    if endpoint:
        sub = session.exec(select(PushSubscription).where(PushSubscription.endpoint == endpoint)).first()
        if sub and (not sub.user_email or sub.user_email.lower() == user.email.lower()):
            session.delete(sub)
            session.commit()
    return {"ok": True}


@app.get("/healthz")
async def healthz():
    return {"ok": True}
