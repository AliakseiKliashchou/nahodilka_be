from contextlib import asynccontextmanager

import redis.asyncio as redis
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.extractor.ollama import check_ollama_available
from app.models.schemas import GeoResponse, HealthResponse, SearchRequest, SearchResponse
from app.search import run_search
from app.discovery.ip_geo import lookup_by_ip


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield


app = FastAPI(title="Nahodilka", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    redis_ok = False
    try:
        client = redis.from_url(settings.redis_url, decode_responses=True)
        redis_ok = await client.ping()
        await client.aclose()
    except (redis.RedisError, OSError):
        redis_ok = False

    ollama_ok = await check_ollama_available()
    status = "ok" if redis_ok else "degraded"

    return HealthResponse(status=status, ollama=ollama_ok, redis=redis_ok)


@app.get("/geo", response_model=GeoResponse)
async def geo() -> GeoResponse:
    location = await lookup_by_ip()
    if location is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=503, detail="Не удалось определить местоположение по IP")

    return GeoResponse(
        lat=location["lat"],
        lng=location["lng"],
        city=str(location["city"]) or None,
        country=str(location["country"]) or None,
    )


@app.post("/search", response_model=SearchResponse)
async def search(request: SearchRequest) -> SearchResponse:
    return await run_search(request)
