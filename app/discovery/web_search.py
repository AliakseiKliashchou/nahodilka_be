from __future__ import annotations

import logging
import re
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from app.config import settings
from app.http_client import create_client
from app.models.schemas import Store

logger = logging.getLogger(__name__)

SKIP_DOMAINS = {
    "google.com",
    "google.by",
    "youtube.com",
    "facebook.com",
    "instagram.com",
    "wikipedia.org",
    "kufar.by",
    "flagma.by",
    "onliner.by",
    "av.by",
    "deal.by",
    "moyareklama.by",
    "spravker.ru",
    "spravka.by",
    "mestam.info",
    "magazinnoff.ru",
    "duckduckgo.com",
    "yandex.ru",
    "yandex.by",
}

TITLE_NOISE = re.compile(
    r"^(купить|заказать|цена|цены|каталог|интернет[- ]?магазин)\s+",
    re.IGNORECASE,
)
TITLE_SUFFIX = re.compile(
    r"\s*[-—|]\s*(купить|каталог|гомель|минск|беларусь|беларуси|с доставкой|недорого|официальный сайт).*$",
    re.IGNORECASE,
)


def _unwrap_ddg_url(href: str) -> str | None:
    if not href:
        return None

    if href.startswith("//"):
        href = f"https:{href}"

    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        uddg = parse_qs(parsed.query).get("uddg", [None])[0]
        if uddg:
            return unquote(uddg)

    if href.startswith(("http://", "https://")):
        return href

    return None


def _normalize_domain(url: str) -> str | None:
    parsed = urlparse(url if "://" in url else f"https://{url}")
    host = (parsed.netloc or parsed.path).lower()
    if host.startswith("www."):
        host = host[4:]
    if not host or "." not in host:
        return None

    for skip in SKIP_DOMAINS:
        if host == skip or host.endswith(f".{skip}"):
            return None

    return host


def _clean_title(title: str, domain: str) -> str:
    name = TITLE_NOISE.sub("", title.strip())
    name = TITLE_SUFFIX.sub("", name).strip(" -—|")
    if not name or len(name) < 3:
        brand = domain.split(".")[0]
        return brand.upper() if len(brand) <= 4 else brand.capitalize()
    if len(name) > 80:
        name = name[:77] + "..."
    return name


def _homepage(url: str) -> str:
    parsed = urlparse(url)
    scheme = parsed.scheme or "https"
    host = parsed.netloc
    return f"{scheme}://{host}/"


async def search_web_stores(
    query: str,
    city: str | None,
    lat: float,
    lng: float,
    limit: int,
) -> list[Store]:
    search_parts = [query.strip()]
    if city:
        search_parts.append(city)
    search_parts.append("купить")
    search_query = " ".join(part for part in search_parts if part)

    try:
        async with create_client(
            timeout=20.0,
            headers={"User-Agent": "Nahodilka/0.1 (local-dev)"},
        ) as client:
            response = await client.get(
                "https://html.duckduckgo.com/html/",
                params={"q": search_query},
            )
            response.raise_for_status()
            html = response.text
    except httpx.HTTPError as exc:
        logger.warning("Web search failed: %s", exc)
        return []

    soup = BeautifulSoup(html, "html.parser")
    stores: list[Store] = []
    seen_domains: set[str] = set()

    for result in soup.select(".result"):
        link = result.select_one(".result__a")
        if not link:
            continue

        raw_href = link.get("href", "")
        url = _unwrap_ddg_url(raw_href)
        if not url:
            continue

        domain = _normalize_domain(url)
        if not domain or domain in seen_domains:
            continue

        title = link.get_text(strip=True)
        if not title:
            continue

        seen_domains.add(domain)
        name = _clean_title(title, domain)
        homepage = _homepage(url)

        stores.append(
            Store(
                id=f"web-{domain}",
                name=name,
                address=None,
                lat=lat,
                lng=lng,
                website=homepage,
                phone=None,
                shop_type=None,
                craft_type=None,
                source="web",
            )
        )

        if len(stores) >= limit:
            break

    return stores
