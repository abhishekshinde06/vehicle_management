"""Rate-limited, cached access to the public Nominatim geocoding service."""

import threading
import time
from typing import Any

import requests

from app.core.config import settings

NOMINATIM_URL = "https://nominatim.openstreetmap.org"
CACHE_TTL_SECONDS = 3600
MIN_REQUEST_INTERVAL_SECONDS = 1.05
CACHE_MAX_ITEMS = 512
_cache: dict[str, tuple[float, Any]] = {}
_request_lock = threading.Lock()
_last_request_at = 0.0


class GeocodingUnavailable(Exception):
    """Nominatim could not provide a usable response."""


class GeocodingRateLimited(Exception):
    """Nominatim has temporarily rate-limited this application."""

    def __init__(self, retry_after: str = "1"):
        self.retry_after = retry_after


def _cached(cache_key: str):
    cached = _cache.get(cache_key)
    if cached is None:
        return None, False
    expires_at, value = cached
    if expires_at <= time.monotonic():
        _cache.pop(cache_key, None)
        return None, False
    return value, True


def _request(cache_key: str, params: dict[str, str]):
    global _last_request_at
    cached, found = _cached(cache_key)
    if found:
        return cached

    with _request_lock:
        cached, found = _cached(cache_key)
        if found:
            return cached

        delay = MIN_REQUEST_INTERVAL_SECONDS - (time.monotonic() - _last_request_at)
        if delay > 0:
            time.sleep(delay)
        _last_request_at = time.monotonic()

        try:
            response = requests.get(
                f"{NOMINATIM_URL}/{params.pop('_endpoint')}",
                params=params,
                headers={"User-Agent": settings.NOMINATIM_USER_AGENT},
                timeout=8,
            )
        except requests.RequestException as exc:
            raise GeocodingUnavailable("Nominatim request failed.") from exc

        if response.status_code == 429:
            raise GeocodingRateLimited(response.headers.get("Retry-After", "1"))
        if response.status_code >= 500:
            raise GeocodingUnavailable("Nominatim is temporarily unavailable.")
        if not response.ok:
            raise GeocodingUnavailable(
                f"Nominatim returned an unexpected HTTP {response.status_code} response."
            )
        try:
            result = response.json()
        except ValueError as exc:
            raise GeocodingUnavailable("Nominatim returned invalid JSON.") from exc

        if len(_cache) >= CACHE_MAX_ITEMS:
            oldest_key = min(_cache, key=lambda key: _cache[key][0])
            _cache.pop(oldest_key, None)
        _cache[cache_key] = (time.monotonic() + CACHE_TTL_SECONDS, result)
        return result


def search_address(query: str) -> list[dict[str, Any]]:
    normalized_query = " ".join(query.split())
    cache_key = f"search:{normalized_query.casefold()}"
    results = _request(
        cache_key,
        {
            "_endpoint": "search",
            "q": normalized_query,
            "format": "jsonv2",
            "limit": "5",
        },
    )
    if not isinstance(results, list):
        raise GeocodingUnavailable("Nominatim returned an invalid search result.")

    parsed = []
    for result in results:
        try:
            parsed.append(
                {
                    "address": str(result["display_name"]),
                    "latitude": float(result["lat"]),
                    "longitude": float(result["lon"]),
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    return parsed


def reverse_geocode(latitude: float, longitude: float) -> str | None:
    rounded_latitude = round(latitude, 5)
    rounded_longitude = round(longitude, 5)
    cache_key = f"reverse:{rounded_latitude}:{rounded_longitude}"
    result = _request(
        cache_key,
        {
            "_endpoint": "reverse",
            "lat": str(rounded_latitude),
            "lon": str(rounded_longitude),
            "format": "jsonv2",
        },
    )
    if not isinstance(result, dict):
        raise GeocodingUnavailable("Nominatim returned an invalid reverse result.")
    address = result.get("display_name")
    return str(address) if address else None
