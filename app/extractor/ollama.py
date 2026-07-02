from __future__ import annotations

import json
import re

import httpx

from app.config import settings
from app.http_client import create_client
from app.models.schemas import Product
from app.scraper.fetcher import _normalize_price, html_to_text, matches_query

EXTRACT_PROMPT = """Extract product listings from the page text that match the user query.
Return ONLY a JSON array. No markdown fences, no explanation.

Rules:
- Use ONLY information explicitly present in the text.
- If nothing matches, return [].
- Match semantically: e.g. query "цемент" matches "Цемент М500 50кг".
- Each item fields: name (string), price (number), currency (string), unit (string or null), confidence (0-1).
- currency usually BYN for Belarus. price must be a number without currency text.
- Do not invent prices or products.

User query: {query}

Page text:
{text}
"""


async def check_ollama_available() -> bool:
    try:
        async with create_client(timeout=3.0) as client:
            response = await client.get(f"{settings.ollama_host}/api/tags")
            return response.status_code == 200
    except httpx.HTTPError:
        return False


def _extract_json_payload(raw: str) -> list | dict | None:
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", raw)
    if fenced:
        try:
            return json.loads(fenced.group(1))
        except json.JSONDecodeError:
            pass

    array_match = re.search(r"(\[[\s\S]*\])", raw)
    if array_match:
        try:
            return json.loads(array_match.group(1))
        except json.JSONDecodeError:
            pass

    try:
        return json.loads(raw.strip())
    except json.JSONDecodeError:
        return None


def _item_name(item: dict) -> str:
    for key in ("name", "product", "title", "label"):
        value = item.get(key)
        if value:
            return str(value).strip()
    parts = [str(item.get(key)).strip() for key in ("type", "brand", "model") if item.get(key)]
    return " ".join(parts)


def _item_price(item: dict) -> float | None:
    price_raw = item.get("price")
    if price_raw is None:
        return None
    if isinstance(price_raw, (int, float)):
        return float(price_raw)
    return _normalize_price(str(price_raw))


def _parse_products(raw: str, source_url: str, query: str, threshold: float) -> list[Product]:
    data = _extract_json_payload(raw)
    if not isinstance(data, list):
        return []

    products: list[Product] = []

    for item in data:
        if not isinstance(item, dict):
            continue
        name = _item_name(item)
        if not name or not matches_query(name, query):
            continue
        price = _item_price(item)
        if price is None or price <= 0:
            continue
        try:
            confidence = float(item.get("confidence", 0.85))
        except (TypeError, ValueError):
            confidence = 0.85
        if confidence < threshold:
            continue
        products.append(
            Product(
                name=name,
                price=price,
                currency=str(item.get("currency") or "BYN"),
                unit=item.get("unit"),
                source_url=source_url,
                confidence=min(confidence, 1.0),
            )
        )

    return products


async def extract_products_with_ollama(
    html: str,
    source_url: str,
    query: str,
    threshold: float | None = None,
) -> list[Product]:
    threshold = threshold if threshold is not None else settings.confidence_threshold
    text = html_to_text(html, max_chars=20_000)
    if not text.strip():
        return []

    prompt = EXTRACT_PROMPT.format(query=query, text=text)
    payload = {
        "model": settings.ollama_model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0},
    }

    async with create_client(timeout=settings.ollama_extract_timeout_sec) as client:
        response = await client.post(f"{settings.ollama_host}/api/generate", json=payload)
        response.raise_for_status()
        body = response.json()

    return _parse_products(body.get("response", ""), source_url, query, threshold)
