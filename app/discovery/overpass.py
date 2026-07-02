from __future__ import annotations

import asyncio
import json
import logging

import httpx
import redis.asyncio as redis

from app.config import settings
from app.discovery.geo import haversine_m
from app.http_client import create_client
from app.models.schemas import Store
from app.scraper.fetcher import cache_key

logger = logging.getLogger(__name__)

OVERPASS_QUERY = """
[out:json][timeout:15];
(
  node["shop"](around:{radius_m},{lat},{lng});
  way["shop"](around:{radius_m},{lat},{lng});
  node["craft"](around:{radius_m},{lat},{lng});
  way["craft"](around:{radius_m},{lat},{lng});
);
out center tags;
"""

DEFAULT_MIRRORS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)


def _build_address(tags: dict[str, str]) -> str | None:
    parts = [
        tags.get("addr:street"),
        tags.get("addr:housenumber"),
        tags.get("addr:city"),
    ]
    address = ", ".join(part for part in parts if part)
    return address or tags.get("addr:full")


def _element_to_store(element: dict) -> Store | None:
    tags = element.get("tags") or {}
    name = tags.get("name") or tags.get("brand")
    if not name:
        return None

    if element.get("type") == "node":
        lat = element.get("lat")
        lng = element.get("lon")
    else:
        center = element.get("center") or {}
        lat = center.get("lat")
        lng = center.get("lon")

    if lat is None or lng is None:
        return None

    osm_type = element.get("type", "node")
    osm_id = element.get("id")
    return Store(
        id=f"osm-{osm_type}-{osm_id}",
        name=name,
        address=_build_address(tags),
        lat=float(lat),
        lng=float(lng),
        website=tags.get("website") or tags.get("contact:website"),
        phone=tags.get("phone") or tags.get("contact:phone"),
        shop_type=tags.get("shop"),
        craft_type=tags.get("craft"),
    )


def _mirrors() -> list[str]:
    if settings.overpass_url not in DEFAULT_MIRRORS:
        return [settings.overpass_url, *DEFAULT_MIRRORS]
    return list(DEFAULT_MIRRORS)


async def _fetch_overpass(query: str, mirror: str) -> dict:
    headers = {
        "User-Agent": "Nahodilka/0.1",
        "Accept": "application/json",
    }
    async with create_client(timeout=20.0, headers=headers) as client:
        response = await client.post(mirror, data={"data": query})
        response.raise_for_status()
        return response.json()


async def _query_overpass(lat: float, lng: float, radius_km: float) -> list[Store]:
    radius_m = int(radius_km * 1000)
    query = OVERPASS_QUERY.format(radius_m=radius_m, lat=lat, lng=lng)
    last_error: Exception | None = None

    for mirror in _mirrors():
        try:
            payload = await _fetch_overpass(query, mirror)
            stores: list[Store] = []
            seen: set[str] = set()
            for element in payload.get("elements", []):
                store = _element_to_store(element)
                if store is None or store.id in seen:
                    continue
                seen.add(store.id)
                stores.append(store)
            stores.sort(key=lambda s: haversine_m(lat, lng, s.lat, s.lng))
            return stores
        except httpx.HTTPError as exc:
            last_error = exc
            logger.warning("Overpass failed on %s: %s", mirror, exc)

    if last_error:
        raise last_error
    return []


async def find_nearby_stores(lat: float, lng: float, radius_km: float, limit: int) -> list[Store]:
    cache_key_str = cache_key("osm", f"{lat:.4f}:{lng:.4f}:{radius_km}:{limit}")
    cache: redis.Redis | None = None

    try:
        cache = redis.from_url(settings.redis_url, decode_responses=True)
        cached = await cache.get(cache_key_str)
        if cached:
            raw = json.loads(cached)
            return [Store.model_validate(item) for item in raw]
    except (redis.RedisError, OSError, json.JSONDecodeError, ValueError):
        pass

    radii = [radius_km]
    if radius_km > 8:
        radii.append(8.0)

    stores: list[Store] = []
    for attempt_radius in radii:
        try:
            stores = await _query_overpass(lat, lng, attempt_radius)
            if stores:
                break
        except httpx.HTTPError:
            if attempt_radius == radii[-1]:
                stores = []
            await asyncio.sleep(0.5)

    stores = stores[:limit]

    if cache and stores:
        try:
            await cache.setex(
                cache_key_str,
                settings.overpass_cache_ttl_sec,
                json.dumps([store.model_dump() for store in stores]),
            )
        except (redis.RedisError, OSError):
            pass

    if cache:
        await cache.aclose()

    return stores
