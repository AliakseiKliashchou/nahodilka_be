from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+asyncpg://nahodilka:nahodilka@localhost:5432/nahodilka"
    redis_url: str = "redis://localhost:6379/0"
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"

    search_radius_km: float = 20.0
    search_discovery_limit: int = 50
    search_max_stores: int = 10
    relevance_threshold: float = 0.35
    web_search_enabled: bool = True
    web_search_limit: int = 8
    scrape_concurrency: int = 5
    scrape_timeout_sec: float = 10.0
    ollama_extract_timeout_sec: float = 45.0
    search_early_exit_prices: int = 2
    search_early_exit_min_checked: int = 2
    confidence_threshold: float = 0.7

    overpass_url: str = "https://overpass-api.de/api/interpreter"
    overpass_cache_ttl_sec: int = 3600
    cors_origins: str = "http://localhost:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
