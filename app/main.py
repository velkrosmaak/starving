from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from urllib.parse import quote_plus

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, select

from .auth import (
    clear_session_cookie,
    get_current_user,
    get_or_create_user,
    hash_password,
    normalize_email,
    set_session_cookie,
    verify_password,
)
from .categories import categorize, category_rank, CATEGORY_ORDER, normalize_name
from .config import settings
from .db import get_session, init_db
from .images import lookup_product_info
from .models import ListItem, User

app = FastAPI(title=settings.app_name)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")
templates.env.globals["app_name"] = settings.app_name


@app.on_event("startup")
def on_startup() -> None:
    init_db()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


_PRODUCT_INFO_FIELDS = (
    "image_url",
    "image_source",
    "product_url",
    "product_name",
    "product_brand",
    "product_price",
    "product_currency",
    "product_tpnb",
    "product_description",
    "product_pack_size",
)


def _apply_product_info(item: ListItem, info: dict) -> None:
    for field in _PRODUCT_INFO_FIELDS:
        value = info.get(field)
        if value is not None:
            setattr(item, field, value)


def _redirect(url: str = "/") -> RedirectResponse:
    return RedirectResponse(url=url, status_code=303)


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
    popular = _popular_items(session)
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "user": user,
            "groups": groups,
            "popular": popular,
            "auth_mode": settings.auth_mode.lower(),
            "category_order": CATEGORY_ORDER,
        },
    )


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if user:
        return _redirect("/")
    return templates.TemplateResponse(
        request,
        "login.html",
        {"error": None, "next": request.query_params.get("next", "/"), "auth_mode": settings.auth_mode.lower()},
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
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Invalid email or password.", "next": "/", "auth_mode": settings.auth_mode.lower()},
            status_code=400,
        )
    resp = _redirect("/")
    set_session_cookie(resp, user.email)
    return resp


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    if settings.auth_mode.lower() == "cloudflare":
        return templates.TemplateResponse(
            request,
            "register.html",
            {
                "error": "This app is configured to use Cloudflare Access. Create users via your Access policy instead.",
                "auth_mode": settings.auth_mode.lower(),
            },
            status_code=400,
        )
    return templates.TemplateResponse(request, "register.html", {"error": None, "auth_mode": settings.auth_mode.lower()})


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
        return templates.TemplateResponse(
            request, "register.html", {"error": "Please enter a valid email address.", "auth_mode": settings.auth_mode.lower()}, status_code=400
        )
    if len(password) < 8:
        return templates.TemplateResponse(
            request, "register.html", {"error": "Password must be at least 8 characters.", "auth_mode": settings.auth_mode.lower()}, status_code=400
        )
    if password_confirm and password_confirm != password:
        return templates.TemplateResponse(
            request, "register.html", {"error": "Passwords do not match.", "auth_mode": settings.auth_mode.lower()}, status_code=400
        )
    existing = session.exec(select(User).where(User.email == email_n)).first()
    if existing:
        return templates.TemplateResponse(
            request, "register.html", {"error": "An account with that email already exists.", "auth_mode": settings.auth_mode.lower()}, status_code=400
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


@app.post("/items/add")
async def add_item(
    request: Request,
    name: str = Form(...),
    quantity: int = Form(1),
    session: Session = Depends(get_session),
):
    user = await get_current_user(request, session)
    if not user:
        return _redirect("/login")

    raw = " ".join(name.strip().split())
    if not raw:
        return _redirect("/")
    norm = normalize_name(raw)
    if not norm:
        return _redirect("/")

    existing = session.exec(select(ListItem).where(ListItem.name_norm == norm)).first()
    if existing:
        existing.quantity = max(1, (existing.quantity or 1) + max(1, quantity))
        existing.checked = False  # re-add/uncheck if it was checked off
        existing.updated_at = _utcnow()
        needs_lookup = not existing.image_url or (
            settings.enable_unwrangle_lookup
            and bool(settings.unwrangle_api_key)
            and not existing.product_url
        )
        if needs_lookup:
            _apply_product_info(existing, await lookup_product_info(raw))
        session.add(existing)
        session.commit()
        return _redirect("/")

    info = await lookup_product_info(raw)
    item = ListItem(
        name=raw,
        name_norm=norm,
        category=categorize(raw),
        checked=False,
        quantity=max(1, quantity),
        added_by_email=user.email,
    )
    _apply_product_info(item, info)
    session.add(item)
    session.commit()
    return _redirect("/")


@app.post("/items/{item_id}/toggle")
async def toggle_item(item_id: int, request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        return _redirect("/login")
    item = session.get(ListItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    item.checked = not item.checked
    item.updated_at = _utcnow()
    session.add(item)
    session.commit()
    return _redirect("/")


@app.post("/items/{item_id}/delete")
async def delete_item(item_id: int, request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        return _redirect("/login")
    item = session.get(ListItem, item_id)
    if item:
        session.delete(item)
        session.commit()
    return _redirect("/")


@app.post("/items/clear-checked")
async def clear_checked(request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        return _redirect("/login")
    items = session.exec(select(ListItem).where(ListItem.checked == True)).all()  # noqa: E712
    for item in items:
        session.delete(item)
    session.commit()
    return _redirect("/")


@app.post("/items/{item_id}/image-refresh")
async def refresh_image(item_id: int, request: Request, session: Session = Depends(get_session)):
    user = await get_current_user(request, session)
    if not user:
        return _redirect("/login")
    item = session.get(ListItem, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    _apply_product_info(item, await lookup_product_info(item.name))
    item.updated_at = _utcnow()
    session.add(item)
    session.commit()
    return _redirect("/")


@app.get("/healthz")
async def healthz():
    return {"ok": True}
