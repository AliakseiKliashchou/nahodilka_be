import httpx

DEFAULT_TIMEOUT = 30.0


def create_client(**kwargs) -> httpx.AsyncClient:
    """HTTP client without system proxy (avoids 403 in dev environments)."""
    return httpx.AsyncClient(trust_env=False, **kwargs)
