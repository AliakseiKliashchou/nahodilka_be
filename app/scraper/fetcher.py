from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from bs4 import BeautifulSoup

from app.models.schemas import Product

PRICE_PATTERN = re.compile(r"(\d+[.,]\d{2})")


def matches_query(name: str, query: str) -> bool:
    name_lower = name.lower()
    query_lower = query.lower().strip()
    if not query_lower:
        return False
    if query_lower in name_lower:
        return True
    words = [word for word in re.split(r"\s+", query_lower) if len(word) >= 3]
    return any(word in name_lower for word in words)


def _normalize_price(raw: str) -> float | None:
    cleaned = raw.replace("\xa0", " ").replace(" ", "").replace(",", ".")
    match = re.search(r"\d+\.?\d*", cleaned)
    if not match:
        return None
    try:
        return float(match.group())
    except ValueError:
        return None


def extract_structured_products(html: str, source_url: str, query: str) -> list[Product]:
    soup = BeautifulSoup(html, "lxml")
    products: list[Product] = []

    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        products.extend(_products_from_ld_json(data, source_url, query))

    return products


def _products_from_ld_json(data: Any, source_url: str, query: str) -> list[Product]:
    if isinstance(data, list):
        items: list[Product] = []
        for entry in data:
            items.extend(_products_from_ld_json(entry, source_url, query))
        return items

    if not isinstance(data, dict):
        return []

    product_type = data.get("@type")
    if product_type == "Product":
        return _product_from_node(data, source_url, query)

    if product_type in {"ItemList", "OfferCatalog"}:
        items: list[Product] = []
        for entry in data.get("itemListElement", []):
            if isinstance(entry, dict):
                node = entry.get("item") or entry
                items.extend(_products_from_ld_json(node, source_url, query))
        return items

    graph = data.get("@graph")
    if graph:
        return _products_from_ld_json(graph, source_url, query)

    return []


def _product_from_node(node: dict[str, Any], source_url: str, query: str) -> list[Product]:
    name = node.get("name")
    if not name or not matches_query(str(name), query):
        return []

    offers = node.get("offers")
    if isinstance(offers, list):
        offer = offers[0] if offers else None
    elif isinstance(offers, dict):
        offer = offers
    else:
        offer = None

    if not offer:
        return []

    price_raw = offer.get("price") or offer.get("lowPrice")
    if price_raw is None:
        return []

    price = _normalize_price(str(price_raw))
    if price is None:
        return []

    currency = offer.get("priceCurrency") or "BYN"
    return [
        Product(
            name=name,
            price=price,
            currency=currency,
            unit=None,
            source_url=source_url,
            confidence=0.95,
        )
    ]


def html_to_text(html: str, max_chars: int = 12_000) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    compact = "\n".join(lines)
    return compact[:max_chars]


def cache_key(prefix: str, value: str) -> str:
    digest = hashlib.sha256(value.encode()).hexdigest()[:16]
    return f"{prefix}:{digest}"
