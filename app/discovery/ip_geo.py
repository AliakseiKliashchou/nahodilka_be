from __future__ import annotations

from app.http_client import create_client

IP_API_URL = "http://ip-api.com/json/?fields=status,message,lat,lon,city,country"


async def lookup_by_ip() -> dict[str, float | str] | None:
    async with create_client(timeout=10.0) as client:
        response = await client.get(IP_API_URL)
        response.raise_for_status()
        payload = response.json()

    if payload.get("status") != "success":
        return None

    lat = payload.get("lat")
    lon = payload.get("lon")
    if lat is None or lon is None:
        return None

    return {
        "lat": float(lat),
        "lng": float(lon),
        "city": payload.get("city") or "",
        "country": payload.get("country") or "",
    }
