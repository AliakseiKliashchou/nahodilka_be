from __future__ import annotations

import json
import re

import httpx

from app.config import settings
from app.discovery.geo import haversine_m
from app.extractor.ollama import _extract_json_payload
from app.http_client import create_client
from app.models.schemas import Store

QUERY_UNDERSTANDING_PROMPT = """Пользователь в Беларуси ищет товар в ближайших магазинах: "{query}"

Определи, что это за товар и где его обычно продают офлайн (магазин, стройбаза, рынок, склад).
Контекст — розничная торговля: продукты, стройматериалы, авто, одежда, бытовая химия и т.д.
Расшифровывай сокращения по смыслу для покупки в магазине (например «блок ПГС» = строительный блок из пеногазобетона, не электроника).

Верни ТОЛЬКО JSON объект без markdown:
{{
  "product": "краткое название товара",
  "category": "категория товара",
  "likely_shop_types": ["теги OSM shop/craft, где вероятно продают"],
  "likely_name_words": ["слова в названии магазина, где вероятно продают"],
  "unlikely_shop_types": ["теги OSM, где точно не продают"],
  "unlikely_name_words": ["слова в названии, где точно не продают"]
}}

Примеры shop_type: doityourself, hardware, trade, convenience, supermarket, car_repair, hairdresser, chemist.
doityourself и hardware — часто продают стройматериалы и инструменты.
Не помещай doityourself/hardware в unlikely для строительных товаров.
Ответ на русском в строковых полях. Списки — короткие, 3-8 элементов.
"""


def _normalize_list(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    return [str(value).lower().strip() for value in values if str(value).strip()]


def _parse_query_hints(raw: str) -> dict[str, list[str] | str]:
    data = _extract_json_payload(raw)
    if not isinstance(data, dict):
        return {
            "product": "",
            "category": "",
            "likely_shop_types": [],
            "likely_name_words": [],
            "unlikely_shop_types": [],
            "unlikely_name_words": [],
        }
    return {
        "product": str(data.get("product") or ""),
        "category": str(data.get("category") or ""),
        "likely_shop_types": _normalize_list(data.get("likely_shop_types")),
        "likely_name_words": _normalize_list(data.get("likely_name_words")),
        "unlikely_shop_types": _normalize_list(data.get("unlikely_shop_types")),
        "unlikely_name_words": _normalize_list(data.get("unlikely_name_words")),
    }


async def understand_query(query: str) -> dict[str, list[str] | str]:
    prompt = QUERY_UNDERSTANDING_PROMPT.format(query=query)
    payload = {
        "model": settings.ollama_model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0},
    }

    try:
        async with create_client(timeout=60.0) as client:
            response = await client.post(f"{settings.ollama_host}/api/generate", json=payload)
            response.raise_for_status()
            body = response.json()
        return _parse_query_hints(body.get("response", ""))
    except httpx.HTTPError:
        words = [word.lower() for word in re.split(r"\s+", query) if len(word) >= 3]
        return {
            "product": query,
            "category": "",
            "likely_shop_types": [],
            "likely_name_words": words,
            "unlikely_shop_types": ["hairdresser", "funeral_directors", "car_repair"],
            "unlikely_name_words": ["продукты", "кафе", "аптека"],
        }


KNOWN_RETAIL_DOMAINS = {"sosedi.by", "evroopt.by", "korona.by", "green.by", "hit.by", "prostore.by", "tiga.by"}


def _score_store(store: Store, hints: dict[str, list[str] | str]) -> float:
    if store.source == "web":
        domain = ""
        if store.website:
            from urllib.parse import urlparse

            domain = urlparse(store.website).netloc.lower().removeprefix("www.")
        if domain in KNOWN_RETAIL_DOMAINS:
            return 0.9
        return 0.85

    score = 0.15
    name_lower = store.name.lower()
    shop_type = (store.shop_type or "").lower()
    craft_type = (store.craft_type or "").lower()

    for tag in hints["likely_shop_types"]:
        if tag and (tag == shop_type or tag == craft_type):
            score += 0.45

    for word in hints["likely_name_words"]:
        if word and word in name_lower:
            score += 0.2

    for tag in hints["unlikely_shop_types"]:
        if tag and (tag == shop_type or tag == craft_type):
            score -= 0.5

    for word in hints["unlikely_name_words"]:
        if word and word in name_lower:
            score -= 0.35

    if store.website:
        score += 0.05
        from urllib.parse import urlparse

        domain = urlparse(store.website).netloc.lower().removeprefix("www.")
        if domain in KNOWN_RETAIL_DOMAINS:
            score += 0.35

    return max(0.0, min(score, 1.0))


async def rank_stores_by_relevance(
    stores: list[Store],
    query: str,
    user_lat: float,
    user_lng: float,
    limit: int,
    threshold: float | None = None,
) -> list[Store]:
    if not stores:
        return []

    threshold = threshold if threshold is not None else settings.relevance_threshold
    hints = await understand_query(query)

    scored = [(store, _score_store(store, hints)) for store in stores]
    scored.sort(
        key=lambda item: (
            -item[1],
            haversine_m(user_lat, user_lng, item[0].lat, item[0].lng),
        ),
    )

    above = [store for store, score in scored if score >= threshold]
    if len(above) >= limit:
        return above[:limit]

    seen = {store.id for store in above}
    for store, _score in scored:
        if store.id in seen:
            continue
        above.append(store)
        seen.add(store.id)
        if len(above) >= limit:
            break

    return above
