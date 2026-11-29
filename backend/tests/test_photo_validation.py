import pytest
from pydantic import ValidationError

from app.schemas.fuel_entry import FuelEntryCreate


def photo_items():
    return [
        {"photo_type": "PLATE", "photo_url": "plate.jpg"},
        {"photo_type": "ODOMETER", "photo_url": "odometer.jpg"},
        {"photo_type": "PUMP_DISPLAY", "photo_url": "pump_display.jpg"},
        {"photo_type": "RECEIPT", "photo_url": "receipt.jpg"},
    ]


def make_payload(photos):
    return {
        "vehicle_id": "vehicle-1",
        "petrol_pump_id": "pump-1",
        "gps_verification_token": "test-gps-token",
        "current_odometer": 1100,
        "fuel_litres": 20,
        "latitude": 23.2599,
        "longitude": 77.4126,
        "accuracy_m": 10,
        "photos": photos,
    }


def test_valid_photo_types_requires_four_distinct_categories():
    entry = FuelEntryCreate(**make_payload(photo_items()))
    assert {photo.photo_type for photo in entry.photos} == {
        "PLATE",
        "ODOMETER",
        "PUMP_DISPLAY",
        "RECEIPT",
    }


@pytest.mark.parametrize(
    "photos",
    [
        [],
        photo_items()[:-1],
        [
            {"photo_type": "PLATE", "photo_url": "plate-1.jpg"},
            {"photo_type": "PLATE", "photo_url": "plate-2.jpg"},
            {"photo_type": "PUMP_DISPLAY", "photo_url": "display.jpg"},
            {"photo_type": "RECEIPT", "photo_url": "receipt.jpg"},
        ],
    ],
)
def test_missing_or_duplicate_photo_types_rejected(photos):
    with pytest.raises(ValidationError):
        FuelEntryCreate(**make_payload(photos))


def test_empty_photo_url():
    photos = photo_items()
    photos[0]["photo_url"] = ""
    with pytest.raises(ValidationError):
        FuelEntryCreate(**make_payload(photos))


def test_duplicate_photo_urls():
    photos = photo_items()
    photos[1]["photo_url"] = photos[0]["photo_url"]
    with pytest.raises(ValidationError, match="Duplicate photo URLs are not allowed"):
        FuelEntryCreate(**make_payload(photos))


def test_whitespace_photo_url():
    photos = photo_items()
    photos[0]["photo_url"] = "   "
    with pytest.raises(ValidationError):
        FuelEntryCreate(**make_payload(photos))


def test_unexpected_request_fields():
    payload = make_payload(photo_items())
    payload["unexpected_field"] = "malicious_data"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        FuelEntryCreate(**payload)


def test_legacy_direct_fields_rejected():
    payload = make_payload(photo_items())
    payload["photo_plate_url"] = "legacy_plate.jpg"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        FuelEntryCreate(**payload)


@pytest.mark.parametrize("field_name", ["current_odometer", "fuel_litres", "accuracy_m", "latitude", "longitude"])
@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_non_finite_numbers_rejected(field_name, value):
    payload = make_payload(photo_items())
    payload[field_name] = value
    with pytest.raises(ValidationError):
        FuelEntryCreate(**payload)


@pytest.mark.parametrize("token", [None, ""])
def test_invalid_gps_token_field(token):
    payload = make_payload(photo_items())
    if token is None:
        payload.pop("gps_verification_token")
    else:
        payload["gps_verification_token"] = token
    with pytest.raises(ValidationError) as exc_info:
        FuelEntryCreate(**payload)
    assert any(
        error["loc"] == ("gps_verification_token",)
        for error in exc_info.value.errors()
    )
