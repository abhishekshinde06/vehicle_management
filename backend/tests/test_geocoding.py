import requests

import pytest

from app.services import geocoding


class MockResponse:
    def __init__(self, data, status_code=200, headers=None):
        self.data = data
        self.status_code = status_code
        self.ok = status_code < 400
        self.headers = headers or {}

    def json(self):
        return self.data


def reset_geocoding(monkeypatch):
    monkeypatch.setattr(geocoding, "_cache", {})
    monkeypatch.setattr(geocoding, "_last_request_at", 0.0)
    monkeypatch.setattr(geocoding.time, "sleep", lambda _seconds: None)


def test_search_normalizes_and_caches_results(monkeypatch):
    reset_geocoding(monkeypatch)
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return MockResponse(
            [{"display_name": "10 Main Street", "lat": "18.5", "lon": "73.8"}]
        )

    monkeypatch.setattr(geocoding.requests, "get", fake_get)

    first = geocoding.search_address("  10 Main Street ")
    second = geocoding.search_address("10 main street")

    assert first == second == [
        {"address": "10 Main Street", "latitude": 18.5, "longitude": 73.8}
    ]
    assert len(calls) == 1
    assert calls[0][1]["headers"]["User-Agent"] == geocoding.settings.NOMINATIM_USER_AGENT


def test_reverse_geocode_uses_cached_coordinate_precision(monkeypatch):
    reset_geocoding(monkeypatch)
    calls = []

    def fake_get(url, **kwargs):
        calls.append(kwargs["params"])
        return MockResponse({"display_name": "Pune, Maharashtra"})

    monkeypatch.setattr(geocoding.requests, "get", fake_get)

    assert geocoding.reverse_geocode(18.520401, 73.856701) == "Pune, Maharashtra"
    assert geocoding.reverse_geocode(18.520402, 73.856702) == "Pune, Maharashtra"
    assert len(calls) == 1


def test_nominatim_rate_limit_is_explicit(monkeypatch):
    reset_geocoding(monkeypatch)
    monkeypatch.setattr(
        geocoding.requests,
        "get",
        lambda *_args, **_kwargs: MockResponse({}, 429, {"Retry-After": "30"}),
    )

    with pytest.raises(geocoding.GeocodingRateLimited) as error:
        geocoding.search_address("a valid address")
    assert error.value.retry_after == "30"


def test_nominatim_network_failure_is_explicit(monkeypatch):
    reset_geocoding(monkeypatch)

    def fail_request(*_args, **_kwargs):
        raise requests.Timeout("timeout")

    monkeypatch.setattr(geocoding.requests, "get", fail_request)
    with pytest.raises(geocoding.GeocodingUnavailable):
        geocoding.search_address("a valid address")
