from __future__ import annotations

import logging

import httpx

from app.http_client import create_client

logger = logging.getLogger(__name__)

NOMINATIM_REVERSE = "https://nominatim.openstreetmap.org/reverse"


async def reverse_geocode_city(lat: float, lng: float) -> str | None:
    params = {
        "lat": lat,
        "lon": lng,
        "format": "json",
        "accept-language": "ru",
        "zoom": 10,
    }
    headers = {"User-Agent": "Nahodilka/0.1 (local-dev)"}

    try:
        async with create_client(timeout=10.0, headers=headers) as client:
            response = await client.get(NOMINATIM_REVERSE, params=params)
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPError as exc:
        logger.warning("Reverse geocode failed: %s", exc)
        return None

    address = payload.get("address") or {}
    for key in ("city", "town", "village", "municipality", "county"):
        value = address.get(key)
        if value:
            return str(value)

    return None
