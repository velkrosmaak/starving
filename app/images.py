from __future__ import annotations

import html as html_lib
import json
import re
from typing import Any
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
_UNWRANGLE_ENDPOINT = "https://data.unwrangle.com/api/getter/"


def _clean_url(url: str | None) -> str | None:
    if not url or not isinstance(url, str):
        return None
    url = html_lib.unescape(url.strip())
    url = url.replace("\\u002F", "/").replace("\\/", "/")
    if url.startswith("//"):
        url = "https:" + url
    if url.startswith("http://") or url.startswith("https://"):
        return url
    return None


def _decode_html(raw: str) -> str:
    return html_lib.unescape(raw.replace("\\u002F", "/").replace("\\/", "/"))


def extract_tesco_product_url(raw_html: str) -> str | None:
    """Find the first Tesco product URL in a search page."""
    text = _decode_html(raw_html or "")

    patterns = (
        r"https?://www\.tesco\.com/groceries/en-GB/products/\d+",
        r"//www\.tesco\.com/groceries/en-GB/products/\d+",
        r"/groceries/en-GB/products/\d+",
    )
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            url = match.group(0)
            if url.startswith("//"):
                return "https:" + url
            if url.startswith("http://") or url.startswith("https://"):
                return url
            return "https://www.tesco.com" + url

    # Some pages only embed the product ID.
    match = re.search(r'"(?:productId|tpnb|id)"\s*:\s*"?(\d{6,})"?', text)
    if match:
        return f"https://www.tesco.com/groceries/en-GB/products/{match.group(1)}"

    return None


def _extract_image_from_tesco_html(raw_html: str) -> str | None:
    text = _decode_html(raw_html or "")

    match = re.search(r'"defaultImageUrl"\s*:\s*"(https:[^"]+)"', text)
    if match:
        return _clean_url(match.group(1))

    match = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', text, re.S
    )
    if match:
        try:
            data = json.loads(match.group(1))
        except Exception:
            data = None
        if data:
            found = _find_image_in_json(data)
            if found:
                return found

    match = re.search(r'(https://digitalcontent\.tesco\.ie/[^"\'>\s]+)', text)
    if match:
        return _clean_url(match.group(1))

    return None


def _find_image_in_json(obj: object) -> str | None:
    if isinstance(obj, dict):
        for key in ("defaultImageUrl", "image", "imageUrl", "superDepartmentImageUrl"):
            if key in obj:
                value = obj[key]
                if isinstance(value, str):
                    cleaned = _clean_url(value)
                    if cleaned and "tesco" in cleaned:
                        return cleaned
                elif isinstance(value, dict):
                    found = _find_image_in_json(value)
                    if found:
                        return found
        for value in obj.values():
            found = _find_image_in_json(value)
            if found:
                return found
    elif isinstance(obj, list):
        for value in obj:
            found = _find_image_in_json(value)
            if found:
                return found
    elif isinstance(obj, str):
        cleaned = _clean_url(obj)
        if cleaned and "digitalcontent.tesco.ie" in cleaned:
            return cleaned
    return None


def parse_unwrangle_detail(data: dict[str, Any]) -> dict[str, Any]:
    """Map an Unwrangle Tesco detail response to our ListItem fields."""
    if not isinstance(data, dict) or not data.get("success"):
        return {}
    detail = data.get("detail")
    if not isinstance(detail, dict):
        return {}

    images = detail.get("images") or []
    image_url = None
    if isinstance(images, list):
        for candidate in images:
            cleaned = _clean_url(candidate)
            if cleaned:
                image_url = cleaned
                break

    descriptions = detail.get("description") or []
    description = None
    if isinstance(descriptions, list):
        for entry in descriptions:
            if isinstance(entry, str) and entry.strip():
                description = entry.strip()
                break
    elif isinstance(descriptions, str):
        description = descriptions.strip() or None

    pack_sizes = detail.get("pack_size") or []
    pack_size = None
    if isinstance(pack_sizes, list):
        parts = []
        for entry in pack_sizes:
            if isinstance(entry, dict):
                value = entry.get("value")
                units = entry.get("units")
                if value and units:
                    parts.append(f"{value}{units}")
                elif value:
                    parts.append(str(value))
            elif isinstance(entry, str) and entry.strip():
                parts.append(entry.strip())
        pack_size = " ".join(parts) or None

    price = detail.get("price")
    try:
        price = float(price) if price is not None else None
    except (TypeError, ValueError):
        price = None

    return {
        "image_url": image_url,
        "product_url": _clean_url(detail.get("url")),
        "product_name": detail.get("name") if isinstance(detail.get("name"), str) else None,
        "product_brand": detail.get("brand") if isinstance(detail.get("brand"), str) else None,
        "product_price": price,
        "product_currency": detail.get("currency") if isinstance(detail.get("currency"), str) else None,
        "product_tpnb": str(detail.get("tpnb")) if detail.get("tpnb") is not None else None,
        "product_description": description,
        "product_pack_size": pack_size,
    }


async def _fetch_tesco_search(query: str, client: httpx.AsyncClient) -> str | None:
    url = f"https://www.tesco.com/groceries/en-GB/search?query={quote_plus(query)}"
    try:
        resp = await client.get(url, headers=_HEADERS, follow_redirects=True)
    except Exception:
        return None
    if resp.status_code != 200:
        return None
    return resp.text


async def _fetch_unwrangle_detail(product_url: str, client: httpx.AsyncClient) -> dict[str, Any] | None:
    api_key = (settings.unwrangle_api_key or "").strip()
    if not api_key:
        return None
    params = {
        "platform": "tesco_detail",
        "url": product_url,
        "api_key": api_key,
    }
    try:
        resp = await client.get(_UNWRANGLE_ENDPOINT, params=params, follow_redirects=True)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:
        return None
    if not isinstance(data, dict) or not data.get("success"):
        return None
    return data


async def lookup_openfoodfacts_image(query: str, client: httpx.AsyncClient) -> str | None:
    params = {
        "search_terms": query,
        "search_simple": 1,
        "action": "process",
        "json": 1,
        "page_size": 5,
    }
    try:
        resp = await client.get(
            "https://world.openfoodfacts.org/cgi/search.pl",
            params=params,
            headers=_HEADERS,
            follow_redirects=True,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
    except Exception:
        return None
    for product in (data.get("products") or []) if isinstance(data, dict) else []:
        if not isinstance(product, dict):
            continue
        for key in ("image_small_url", "image_front_small_url", "image_url", "image_front_url"):
            cleaned = _clean_url(product.get(key))
            if cleaned:
                return cleaned
    return None


async def lookup_product_info(query: str) -> dict[str, Any]:
    """Look up product image and info for a shopping-list item.

    Flow:
    1. Find the product URL from Tesco's public search page.
    2. If UNWRANGLE_API_KEY is configured, use Unwrangle's tesco_detail API for
       product data/images (this is the reliable image/info source).
    3. Otherwise fall back to images embedded in Tesco search results.
    4. Finally fall back to Open Food Facts.
    """
    query = (query or "").strip()
    empty: dict[str, Any] = {
        "image_url": None,
        "product_url": None,
        "product_name": None,
        "product_brand": None,
        "product_price": None,
        "product_currency": None,
        "product_tpnb": None,
        "product_description": None,
        "product_pack_size": None,
        "image_source": None,
    }
    if not query:
        return empty

    result = dict(empty)
    timeout = httpx.Timeout(settings.image_lookup_timeout_seconds)

    async with httpx.AsyncClient(timeout=timeout) as client:
        tesco_html = None
        if settings.enable_tesco_image_lookup:
            tesco_html = await _fetch_tesco_search(query, client)

        if tesco_html:
            product_url = extract_tesco_product_url(tesco_html)
            result["product_url"] = product_url
            result["image_url"] = _extract_image_from_tesco_html(tesco_html)
            result["image_source"] = "tesco" if result["image_url"] else None

            if (
                settings.enable_unwrangle_lookup
                and settings.unwrangle_api_key
                and product_url
            ):
                data = await _fetch_unwrangle_detail(product_url, client)
                if data:
                    info = parse_unwrangle_detail(data)
                    result.update(info)
                    if result.get("image_url"):
                        result["image_source"] = "unwrangle"

        if not result.get("image_url") and settings.enable_openfoodfacts_fallback:
            fallback_image = await lookup_openfoodfacts_image(query, client)
            if fallback_image:
                result["image_url"] = fallback_image
                result["image_source"] = "openfoodfacts"

    return result


async def lookup_product_image(query: str) -> str | None:
    """Backwards-compatible image-only helper."""
    return (await lookup_product_info(query)).get("image_url")
