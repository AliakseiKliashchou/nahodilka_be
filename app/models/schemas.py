from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class SortOrder(str, Enum):
    distance = "distance"
    price = "price"


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    radius_km: float | None = Field(default=None, gt=0, le=50)
    sort: SortOrder = SortOrder.distance


class Store(BaseModel):
    id: str
    name: str
    address: str | None = None
    lat: float
    lng: float
    website: str | None = None
    phone: str | None = None
    shop_type: str | None = None
    craft_type: str | None = None
    source: Literal["osm", "web"] = "osm"


class Product(BaseModel):
    name: str
    price: float
    currency: str
    unit: str | None = None
    source_url: str
    confidence: float = Field(ge=0, le=1)


class SearchResult(BaseModel):
    store: Store
    distance_m: int | None = None
    products: list[Product]
    price_found: bool


class SearchMeta(BaseModel):
    stores_checked: int
    stores_with_prices: int
    took_ms: int


class SearchResponse(BaseModel):
    query: str
    results: list[SearchResult]
    meta: SearchMeta


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    ollama: bool
    redis: bool


class GeoResponse(BaseModel):
    lat: float
    lng: float
    city: str | None = None
    country: str | None = None
    source: Literal["ip"] = "ip"
