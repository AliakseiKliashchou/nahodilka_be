# Находилка — Backend

FastAPI-сервис агрегатора цен с геолокацией: Overpass (магазины) → скрейпинг → Ollama (извлечение цен).

## Быстрый старт

### 1. Инфраструктура

```bash
docker compose up -d
cp .env.example .env
```

### 2. Зависимости и запуск

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Ollama должна быть запущена локально (`OLLAMA_HOST=http://localhost:11434`).

## API

| Метод | Путь | Описание |
|-------|------|----------|
| `GET` | `/health` | Статус API, БД, Redis, Ollama |
| `GET` | `/geo` | Геолокация по IP |
| `POST` | `/search` | Поиск товаров рядом с координатами |

### `POST /search`

```json
{
  "query": "арбуз",
  "lat": 53.9045,
  "lng": 27.5615,
  "radius_km": 5,
  "sort": "distance"
}
```

## Стек

- Python + FastAPI
- PostgreSQL + PostGIS, Redis
- httpx + Playwright (скрейпинг)
- Ollama (LLM-экстракция)
- OpenStreetMap Overpass

## Структура

```
app/
├── main.py          # FastAPI, роуты
├── search.py        # оркестрация поиска
├── discovery/       # OSM / Overpass / geocode
├── scraper/         # httpx + Playwright
├── extractor/       # Ollama client
└── models/          # Pydantic-схемы
```

## Frontend

UI живёт в отдельном репозитории. Для локальной разработки поднимите фронт на http://localhost:5173 — CORS уже настроен в `.env`.
