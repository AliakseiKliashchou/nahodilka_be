from __future__ import annotations

import asyncio
import time

import httpx
import redis.asyncio as redis

from app.http_client import create_client

from app.config import settings
from app.discovery.geo import haversine_m
from app.discovery.geocode import reverse_geocode_city
from app.discovery.overpass import find_nearby_stores
from app.discovery.web_search import search_web_stores
from app.extractor.ollama import extract_products_with_ollama
from app.extractor.relevance import rank_stores_by_relevance
from app.models.schemas import Product, SearchMeta, SearchRequest, SearchResponse, SearchResult, SortOrder
from app.scraper.fetcher import cache_key, extract_structured_products
from app.scraper.price_extract import build_search_urls, extract_embedded_json_products, extract_prices_from_text
from app.scraper.product_filter import (
    filter_products,
    is_blocked_domain,
    is_directory_domain,
    should_scrape_store,
)

USER_AGENT = "NahodilkaBot/0.1 (+local-dev)"

_scrape_semaphore: asyncio.Semaphore | None = None


def _get_scrape_semaphore() -> asyncio.Semaphore:
    global _scrape_semaphore
    if _scrape_semaphore is None:
        _scrape_semaphore = asyncio.Semaphore(settings.scrape_concurrency)
    return _scrape_semaphore


def _store_domain(website: str | None) -> str | None:
    if not website:
        return None
    from urllib.parse import urlparse

    host = urlparse(website if "://" in website else f"https://{website}").netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host or None


def _merge_stores(osm_stores: list, web_stores: list) -> list:
    osm_domains = {_store_domain(s.website) for s in osm_stores if s.website}
    osm_domains.discard(None)

    merged = list(osm_stores)
    seen_ids = {s.id for s in osm_stores}
    seen_domains = set(osm_domains)

    for store in web_stores:
        domain = _store_domain(store.website)
        if is_blocked_domain(store.website) or is_directory_domain(store.website):
            continue
        if store.id in seen_ids or (domain and domain in seen_domains):
            continue
        merged.append(store)
        seen_ids.add(store.id)
        if domain:
            seen_domains.add(domain)

    return merged


async def _get_redis() -> redis.Redis:
    return redis.from_url(settings.redis_url, decode_responses=True)


async def _discover_web_stores(query: str, lat: float, lng: float) -> list:
    if not settings.web_search_enabled:
        return []

    city = await reverse_geocode_city(lat, lng)
    return await search_web_stores(
        query=query,
        city=city,
        lat=lat,
        lng=lng,
        limit=settings.web_search_limit,
    )


async def _fetch_page(url: str, cache: redis.Redis) -> str | None:
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"

    key = cache_key("html", url)
    cached = await cache.get(key)
    if cached:
        return cached

    try:
        async with create_client(
            timeout=settings.scrape_timeout_sec,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            response = await client.get(url)
            response.raise_for_status()
            html = response.text
    except httpx.HTTPError:
        return None

    await cache.setex(key, 3600, html)
    return html


async def _extract_products(html: str, source_url: str, query: str, cache: redis.Redis) -> list[Product]:
    structured = extract_structured_products(html, source_url, query)
    if structured:
        return structured

    embedded = extract_embedded_json_products(html, source_url, query)
    if embedded:
        return embedded

    text_prices = extract_prices_from_text(html, source_url, query)
    if text_prices:
        return text_prices

    text_key = cache_key("extract", f"{source_url}:{query}")
    cached = await cache.get(text_key)
    if cached:
        import json

        try:
            raw = json.loads(cached)
            if raw:
                return [Product.model_validate(item) for item in raw]
        except (json.JSONDecodeError, ValueError):
            pass

    try:
        products = await extract_products_with_ollama(html, source_url, query)
    except httpx.HTTPError:
        return []

    if products:
        import json

        await cache.setex(text_key, 3600, json.dumps([p.model_dump() for p in products]))

    return products


async def _pages_for_store(website: str, query: str) -> list[str]:
    urls = build_search_urls(website, query)
    if website.rstrip("/") not in {url.rstrip("/") for url in urls}:
        urls.append(website.rstrip("/") + "/")
    return urls[:2]


async def _process_stores(
    stores: list,
    query: str,
    user_lat: float,
    user_lng: float,
    cache: redis.Redis,
) -> list[SearchResult]:
    store_order = {store.id: index for index, store in enumerate(stores)}
    results: list[SearchResult] = []

    async def scrape_one(store) -> SearchResult:
        async with _get_scrape_semaphore():
            return await _process_store(store, query, user_lat, user_lng, cache)

    instant: list[SearchResult] = []
    scannable: list = []

    for store in stores:
        if should_scrape_store(store.website):
            scannable.append(store)
        else:
            instant.append(
                SearchResult(
                    store=store,
                    distance_m=None if store.source == "web" else haversine_m(user_lat, user_lng, store.lat, store.lng),
                    products=[],
                    price_found=False,
                )
            )

    results.extend(instant)
    tasks = [asyncio.create_task(scrape_one(store)) for store in scannable]

    try:
        for finished in asyncio.as_completed(tasks):
            results.append(await finished)
            priced = sum(1 for r in results if r.price_found)
            if priced >= settings.search_early_exit_prices:
                break
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    results.sort(key=lambda r: store_order.get(r.store.id, 999))
    return results


async def _process_store(store, query: str, user_lat: float, user_lng: float, cache: redis.Redis) -> SearchResult:
    distance_m = None if store.source == "web" else haversine_m(user_lat, user_lng, store.lat, store.lng)
    products: list[Product] = []

    for page_url in await _pages_for_store(store.website, query):
        html = await _fetch_page(page_url, cache)
        if not html:
            continue
        raw = await _extract_products(html, page_url, query, cache)
        products = filter_products(raw, query)
        if products:
            break

    return SearchResult(
        store=store,
        distance_m=distance_m,
        products=products,
        price_found=len(products) > 0,
    )


def _best_confidence(result: SearchResult) -> float:
    if not result.products:
        return 0.0
    return max(product.confidence for product in result.products)


def _sort_results(results: list[SearchResult], sort: SortOrder) -> list[SearchResult]:
    if sort == SortOrder.price:
        return sorted(
            results,
            key=lambda r: (
                not r.price_found,
                min((p.price for p in r.products), default=float("inf")),
            ),
        )
    return sorted(
        results,
        key=lambda r: (
            not r.price_found,
            -_best_confidence(r),
            r.store.source != "web",
            r.distance_m if r.distance_m is not None else float("inf"),
        ),
    )


def _finalize_results(results: list[SearchResult]) -> list[SearchResult]:
    final: list[SearchResult] = []
    seen: set[str] = set()

    for result in results:
        if result.store.id in seen:
            continue
        if result.price_found or result.store.source == "osm":
            final.append(result)
            seen.add(result.store.id)

    for result in results:
        if result.store.id in seen:
            continue
        if result.store.source == "web" and should_scrape_store(result.store.website):
            final.append(result)
            seen.add(result.store.id)

    return final


async def run_search(request: SearchRequest) -> SearchResponse:
    started = time.perf_counter()
    radius_km = request.radius_km or settings.search_radius_km

    osm_stores, web_stores = await asyncio.gather(
        find_nearby_stores(
            lat=request.lat,
            lng=request.lng,
            radius_km=radius_km,
            limit=settings.search_discovery_limit,
        ),
        _discover_web_stores(request.query, request.lat, request.lng),
    )
    stores = _merge_stores(osm_stores, web_stores)

    if not stores:
        took_ms = int((time.perf_counter() - started) * 1000)
        return SearchResponse(
            query=request.query,
            results=[],
            meta=SearchMeta(stores_checked=0, stores_with_prices=0, took_ms=took_ms),
        )

    stores = await rank_stores_by_relevance(
        stores=stores,
        query=request.query,
        user_lat=request.lat,
        user_lng=request.lng,
        limit=settings.search_max_stores,
    )

    if not stores:
        took_ms = int((time.perf_counter() - started) * 1000)
        return SearchResponse(
            query=request.query,
            results=[],
            meta=SearchMeta(stores_checked=0, stores_with_prices=0, took_ms=took_ms),
        )

    cache = await _get_redis()
    try:
        results = await _process_stores(stores, request.query, request.lat, request.lng, cache)
    finally:
        await cache.aclose()

    results = _finalize_results(results)
    sorted_results = _sort_results(list(results), request.sort)

    took_ms = int((time.perf_counter() - started) * 1000)
    stores_with_prices = sum(1 for r in sorted_results if r.price_found)

    return SearchResponse(
        query=request.query,
        results=sorted_results,
        meta=SearchMeta(
            stores_checked=len(sorted_results),
            stores_with_prices=stores_with_prices,
            took_ms=took_ms,
        ),
    )
