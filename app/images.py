from __future__ import annotations

from urllib.parse import quote, quote_plus

import httpx

from .config import settings

_HEADERS = {
    "User-Agent": "starving-shopping-list/1.0 (+https://github.com/velkrosmaak/starving)",
    "Accept": "application/json,*/*;q=0.8",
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


def _themealdb_candidates(query: str) -> list[str]:
    q = " ".join((query or "").strip().lower().split())
    if not q:
        return []
    candidates = [q]
    # TheMealDB ingredient images are usually singular names.
    if q.endswith("ies") and len(q) > 4:
        candidates.append(q[:-3] + "y")
    if q.endswith("oes") and len(q) > 4:
        candidates.append(q[:-2])
    if q.endswith("es") and len(q) > 4:
        candidates.append(q[:-2])
    if q.endswith("s") and not q.endswith("ss") and len(q) > 3:
        candidates.append(q[:-1])
    # Also try without common qualifiers.
    for prefix in ("fresh ", "organic ", "free range ", "chopped "):
        if q.startswith(prefix):
            candidates.extend(_themealdb_candidates(q[len(prefix):]))
    # Deduplicate while preserving order.
    seen: set[str] = set()
    out: list[str] = []
    for c in candidates:
        c = c.strip()
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    return out


async def lookup_themealdb_image(query: str, client: httpx.AsyncClient) -> str | None:
    """Free, no-key, food-accurate ingredient image from TheMealDB.

    Example: https://www.themealdb.com/images/ingredients/cucumber.png
    """
    for name in _themealdb_candidates(query):
        # TheMealDB accepts space or underscore in ingredient names.
        url = f"https://www.themealdb.com/images/ingredients/{quote(name)}.png"
        try:
            resp = await client.get(url, headers=_HEADERS, follow_redirects=True)
        except Exception:
            continue
        content_type = (resp.headers.get("content-type") or "").lower()
        if resp.status_code == 200 and content_type.startswith("image/"):
            return str(resp.url)
    return None


async def lookup_openverse_image(query: str, client: httpx.AsyncClient) -> str | None:
    """Free, no-key image lookup via Openverse (aggregates openly-licensed images).

    Docs: https://api.openverse.org/v1/
    """
    resp = await client.get(
        "https://api.openverse.org/v1/images/",
        params={"q": f"{query} food", "page_size": 1},
        headers=_HEADERS,
        follow_redirects=True,
    )
    if resp.status_code != 200:
        return None
    try:
        data = resp.json()
    except Exception:
        return None
    results = data.get("results") or []
    if not results:
        return None
    r = results[0] or {}
    # thumbnail is smaller/faster for list thumbnails; fall back to full url.
    for key in ("thumbnail", "url"):
        cleaned = _clean_url(r.get(key))
        if cleaned:
            return cleaned
    return None


async def lookup_pexels_image(query: str, client: httpx.AsyncClient) -> str | None:
    """Image lookup via Pexels API (free key, generous limits).

    Docs: https://www.pexels.com/api/documentation/#photos-search
    """
    api_key = (settings.pexels_api_key or "").strip()
    if not api_key:
        return None
    resp = await client.get(
        "https://api.pexels.com/v1/search",
        params={"query": query, "per_page": 1, "orientation": "square", "size": "small"},
        headers={**_HEADERS, "Authorization": api_key},
        follow_redirects=True,
    )
    if resp.status_code != 200:
        return None
    try:
        data = resp.json()
    except Exception:
        return None
    photos = data.get("photos") or []
    if not photos:
        return None
    src = (photos[0] or {}).get("src") or {}
    # medium is a good size for thumbnails; fall back through other sizes.
    for key in ("medium", "small", "square", "tiny", "large", "original"):
        cleaned = _clean_url(src.get(key))
        if cleaned:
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


def _commons_filename_url(filename: str) -> str | None:
    # Convert a MediaWiki file title to a Special:FilePath URL (stable thumbnail endpoint).
    name = (filename or "").strip()
    if not name:
        return None
    # API may return "File:Foo.jpg" or just "Foo.jpg"
    if not name.lower().startswith("file:"):
        name = "File:" + name
    return f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote_plus(name.replace(' ', '_'))}?width=256"


async def lookup_wikimedia_image(query: str, client: httpx.AsyncClient) -> str | None:
    """Free, no-key fallback via Wikimedia Commons (good for generic foods/produce)."""
    resp = await client.get(
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query",
            "generator": "search",
            "gsrsearch": f"{query} food",
            "gsrlimit": 1,
            "gsrnamespace": 6,  # File namespace
            "prop": "imageinfo",
            "iiprop": "url",
            "iiurlwidth": 256,
            "format": "json",
        },
        headers=_HEADERS,
        follow_redirects=True,
    )
    if resp.status_code != 200:
        return None
    try:
        data = resp.json()
    except Exception:
        return None
    pages = ((data.get("query") or {}).get("pages") or {})
    for page in pages.values():
        imageinfo = (page.get("imageinfo") or [])
        if imageinfo:
            cleaned = _clean_url(imageinfo[0].get("thumburl") or imageinfo[0].get("url"))
            if cleaned:
                return cleaned
        title = page.get("title")
        if isinstance(title, str):
            cleaned = _commons_filename_url(title)
            if cleaned:
                return cleaned
    return None


async def lookup_product_image(query: str) -> str | None:
    query = (query or "").strip()
    if not query:
        return None
    timeout = httpx.Timeout(settings.image_lookup_timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        # 1) TheMealDB ingredient images: free, no key, food-accurate for common ingredients.
        if settings.enable_themealdb_image_lookup:
            try:
                img = await lookup_themealdb_image(query, client)
                if img:
                    return img
            except Exception:
                pass
        # 2) Open Food Facts: packaged grocery products, no key.
        if settings.enable_openfoodfacts_fallback:
            try:
                img = await lookup_openfoodfacts_image(query, client)
                if img:
                    return img
            except Exception:
                pass
        # 3) Wikimedia Commons: generic food/produce photos, no key.
        if settings.enable_wikimedia_fallback:
            try:
                img = await lookup_wikimedia_image(query, client)
                if img:
                    return img
            except Exception:
                pass
        # 4) Openverse (opt-in): broad but can be noisy/incorrect for grocery names.
        if settings.enable_openverse_image_lookup:
            try:
                img = await lookup_openverse_image(query, client)
                if img:
                    return img
            except Exception:
                pass
        # 5) Pexels (optional): only if a key is configured.
        if settings.enable_pexels_image_lookup:
            try:
                img = await lookup_pexels_image(query, client)
                if img:
                    return img
            except Exception:
                pass
    return None
