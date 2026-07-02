from __future__ import annotations

import re
from urllib.parse import quote, urljoin, urlparse

from app.models.schemas import Product
from app.scraper.fetcher import _normalize_price, html_to_text, matches_query

PRICE_RE = re.compile(
    r"(\d[\d\s]*[.,]\d{2})\s*(?:BYN|б\.?\s*р\.?|руб\.?|р\.?|₽)?",
    re.IGNORECASE,
)


def build_search_urls(website: str, query: str) -> list[str]:
    parsed = urlparse(website if "://" in website else f"https://{website}")
    base = f"{parsed.scheme}://{parsed.netloc}"
    encoded = quote(query)
    return [urljoin(base, f"/search?q={encoded}")]


def _unescape_html_json(html: str) -> str:
    return (
        html.replace("&quot;", '"')
        .replace("&amp;", "&")
        .replace("&#39;", "'")
        .replace("\\/", "/")
    )


def extract_embedded_json_products(html: str, source_url: str, query: str) -> list[Product]:
    """Extract products from JSON embedded in SPA HTML (Nuxt, etc.)."""
    text = _unescape_html_json(html)
    products: list[Product] = []
    seen: set[tuple[str, float]] = set()

    for chunk in re.split(r'"title"\s*:\s*"', text):
        if len(chunk) < 10:
            continue

        title_match = re.match(r'([^"\\]+(?:\\.[^"\\]*)*)"', chunk)
        if not title_match:
            continue

        title = title_match.group(1).replace('\\"', '"').strip()
        if not title or not matches_query(title, query):
            continue

        price_match = re.search(
            r'"price"\s*:\s*"([\d.,]+)"|"price"\s*:\s*([\d.,]+)',
            chunk[:1200],
        )
        if not price_match:
            continue

        price_raw = price_match.group(1) or price_match.group(2)
        price = _normalize_price(price_raw)
        if price is None or price <= 0:
            continue

        key = (title.lower(), price)
        if key in seen:
            continue
        seen.add(key)

        products.append(
            Product(
                name=title,
                price=price,
                currency="BYN",
                unit=None,
                source_url=source_url,
                confidence=0.9,
            )
        )

    return products[:10]


def extract_prices_from_text(html: str, source_url: str, query: str) -> list[Product]:
    lines = html_to_text(html, max_chars=50_000).splitlines()
    query_lower = query.lower()
    products: list[Product] = []
    seen: set[tuple[str, float]] = set()

    for index, line in enumerate(lines):
        if query_lower not in line.lower() and not any(
            word in line.lower() for word in query_lower.split() if len(word) >= 3
        ):
            continue

        context = " ".join(lines[index : index + 4])
        for match in PRICE_RE.finditer(context):
            price = _normalize_price(match.group(1))
            if price is None or price <= 0:
                continue

            name = line.strip()[:120] or query
            key = (name.lower(), price)
            if key in seen:
                continue
            seen.add(key)

            products.append(
                Product(
                    name=name,
                    price=price,
                    currency="BYN",
                    unit=None,
                    source_url=source_url,
                    confidence=0.75,
                )
            )
            break

    return products[:5]
