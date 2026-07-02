from __future__ import annotations

import re

from app.models.schemas import Product
from app.scraper.fetcher import matches_query

MAX_PRODUCTS_PER_STORE = 5

# Доски объявлений — не скрапим и не показываем
BLOCKED_DOMAINS = {
    "flagma.by",
    "kufar.by",
    "onliner.by",
    "av.by",
    "deal.by",
    "moyareklama.by",
    "spravker.ru",
    "spravka.by",
    "mestam.info",
    "magazinnoff.ru",
    "yandex.ru",
    "yandex.by",
    "google.com",
    "google.by",
    "vk.com",
    "facebook.com",
}

# Справочники — можно показать, но не скрапим (нет каталога)
DIRECTORY_DOMAIN_PARTS = (
    "jsprav",
    "spravker",
    "spravka",
    "belarusinfo",
    "cybo.",
    "your.beer",
    "mestam",
    "magazinnoff",
    "2gis",
    "orgpage",
    "otzovik",
    "zoon.ru",
)

FALSE_POSITIVE_IN_NAME = re.compile(
    r"мясорубк|блендер|мультивар|холодильник|микроволнов|"
    r"упаковк\s*под\s*вакуум|делать\s+домашн",
    re.IGNORECASE,
)

PLACEHOLDER_PRICES = {1.0, 0.01, 0.1, 0.99}


def is_blocked_domain(url: str | None) -> bool:
    if not url:
        return False
    from urllib.parse import urlparse

    host = urlparse(url if "://" in url else f"https://{url}").netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return any(host == domain or host.endswith(f".{domain}") for domain in BLOCKED_DOMAINS)


def is_directory_domain(url: str | None) -> bool:
    if not url:
        return False
    from urllib.parse import urlparse

    host = urlparse(url if "://" in url else f"https://{url}").netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return any(part in host for part in DIRECTORY_DOMAIN_PARTS)


def should_scrape_store(website: str | None) -> bool:
    if not website:
        return False
    return not is_blocked_domain(website) and not is_directory_domain(website)


def _normalize_name(name: str) -> str:
    return re.sub(r"\s+", " ", name.lower().strip())


def _query_stem(query: str) -> str:
    q = query.lower().strip()
    if len(q) > 4 and q.endswith("а"):
        return q[:-1]
    return q


def is_relevant_product(name: str, query: str) -> bool:
    if not matches_query(name, query):
        return False

    name_lower = name.lower()
    stem = _query_stem(query)

    if FALSE_POSITIVE_IN_NAME.search(name_lower):
        if not name_lower.lstrip().startswith(stem):
            return False

    # «колбаса» в скобках у нерелевантного товара
    if stem in name_lower and not name_lower.lstrip().startswith(stem):
        if any(word in name_lower for word in ("мясорубк", "модель", "от 220")):
            return False

    return True


def _min_price_for_query(query: str) -> float:
    q = query.lower()
    if any(word in q for word in ("колбас", "мяс", "сыр", "молок", "хлеб", "яйц")):
        return 2.5
    if any(word in q for word in ("пив", "beer", "сидр")):
        return 1.2
    if any(word in q for word in ("блок", "цемент", "кирпич", "пгс")):
        return 0.5
    return 1.5


def filter_products(products: list[Product], query: str) -> list[Product]:
    min_price = _min_price_for_query(query)
    seen_names: set[str] = set()
    filtered: list[Product] = []

    for product in products:
        if product.price in PLACEHOLDER_PRICES or product.price < min_price:
            continue
        if not is_relevant_product(product.name, query):
            continue

        key = _normalize_name(product.name)
        if key in seen_names:
            continue
        seen_names.add(key)
        filtered.append(product)

    filtered.sort(key=lambda p: p.price)
    return filtered[:MAX_PRODUCTS_PER_STORE]
