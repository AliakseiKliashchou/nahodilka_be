import math

from app.models.schemas import Store


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> int:
    radius = 6_371_000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return int(radius * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a)))


def sort_stores_by_distance(stores: list[Store], lat: float, lng: float) -> list[tuple[Store, int]]:
    with_distance = [(store, haversine_m(lat, lng, store.lat, store.lng)) for store in stores]
    return sorted(with_distance, key=lambda item: item[1])
