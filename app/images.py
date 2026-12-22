from __future__ import annotations

import json
import re
from urllib.parse import quote_plus

import httpx

from .config import settings

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
}


def _clean_url(url: str | None) -> str | None:
    if not url or not isinstance(url, str):
        return None
    url = url.strip()
    if url.startswith("//"):
        url = "https:" + url
    if url.startswith("http://") or url.startswith("https://"):
        return url
    return None


async def lookup_tesco_image(query: str, client: httpx.AsyncClient) -> str | None:
    """Best-effort image lookup from Tesco's public grocery search page.

    Tesco has no supported public API for this use case; this parser is intentionally
    defensive and may return None if Tesco changes their markup.
    """
    url = f"https://www.tesco.com/groceries/en-GB/search?query={quote_plus(query)}"
    resp = await client.get(url, headers=_HEADERS, follow_redirects=True)
    if resp.status_code != 200:
        return None
    html = resp.text

    # Common pattern: "defaultImageUrl":"https://..."
    m = re.search(r'"defaultImageUrl"\s*:\s*"(https:[^"]+)"', html)
    if m:
        return _clean_url(m.group(1).replace("\\u002F", "/").replace("\\/", "/"))

    # Next.js pages sometimes embed product data in __NEXT_DATA__
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.S)
    if m:
        try:
            data = json.loads(m.group(1))
        except Exception:
            data = None
        if data:
            found = _find_image_in_json(data)
            if found:
                return found

    # Fallback: first Tesco digital asset image that looks like a product image.
    m = re.search(r'(https://digitalcontent\.tesco\.ie/[^"\'>\s]+)', html)
    if m:
        return _clean_url(m.group(1))

    return None


def _find_image_in_json(obj: object) -> str | None:
    # Walk JSON looking for a plausible product image URL.
    if isinstance(obj, dict):
        # Prefer explicit keys.
        for key in ("defaultImageUrl", "image", "imageUrl", "superDepartmentImageUrl"):
            if key in obj:
                val = obj[key]
                if isinstance(val, str):
                    cleaned = _clean_url(val)
                    if cleaned and "tesco" in cleaned:
                        return cleaned
                elif isinstance(val, dict):
                    found = _find_image_in_json(val)
                    if found:
                        return found
        for v in obj.values():
            found = _find_image_in_json(v)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_image_in_json(v)
            if found:
                return found
    elif isinstance(obj, str):
        cleaned = _clean_url(obj)
        if cleaned and "digitalcontent.tesco.ie" in cleaned:
            return cleaned
    return None


async def lookup_openfoodfacts_image(query: str, client: httpx.AsyncClient) -> str | None:
    url = "https://world.openfoodfacts.org/cgi/search.pl"
    params = {
        "search_terms": query,
        "search_simple": 1,
        "action": "process",
        "json": 1,
        "page_size": 5,
    }
    resp = await client.get(url, params=params, headers=_HEADERS, follow_redirects=True)
    if resp.status_code != 200:
        return None
    try:
        data = resp.json()
    except Exception:
        return None
    for product in data.get("products", []) or []:
        for key in ("image_small_url", "image_front_small_url", "image_url", "image_front_url"):
            cleaned = _clean_url(product.get(key))
            if cleaned:
                return cleaned
    return None


async def lookup_product_image(query: str) -> str | None:
    query = (query or "").strip()
    if not query:
        return None
    timeout = httpx.Timeout(settings.image_lookup_timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        if settings.enable_tesco_image_lookup:
            try:
                img = await lookup_tesco_image(query, client)
                if img:
                    return img
            except Exception:
                pass
        if settings.enable_openfoodfacts_fallback:
            try:
                img = await lookup_openfoodfacts_image(query, client)
                if img:
                    return img
            except Exception:
                pass
    return None
