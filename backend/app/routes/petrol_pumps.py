from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.geofence import calculate_distance_m
from app.models import PetrolPump
from app.schemas.petrol_pump import PetrolPumpResponse, PetrolPumpCreate
from app.routes.deps import get_current_user, get_current_owner
from app.services.geocoding import (
    GeocodingRateLimited,
    GeocodingUnavailable,
    reverse_geocode,
    search_address,
)

router = APIRouter()


def _lock_petrol_pump_writes(db: Session) -> None:
    """Serialize location checks so concurrent writes cannot pass the same check."""
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(732614029511)"))
    elif dialect == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    else:
        raise RuntimeError(f"Unsupported database for pump write serialization: {dialect}")


def _ensure_location_is_unique(
    db: Session,
    latitude: float,
    longitude: float,
    exclude_id: str | None = None,
) -> None:
    candidates = db.query(PetrolPump).filter(PetrolPump.id != (exclude_id or "")).all()
    for existing in candidates:
        distance = calculate_distance_m(
            latitude, longitude, existing.latitude, existing.longitude
        )
        if distance <= settings.PETROL_PUMP_DUPLICATE_DISTANCE_METERS:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"A petrol pump already exists within "
                    f"{settings.PETROL_PUMP_DUPLICATE_DISTANCE_METERS:g} metres "
                    f"({existing.name}, {distance:.1f} metres away)."
                ),
            )


def _geocoding_http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, GeocodingRateLimited):
        return HTTPException(
            status_code=429,
            detail="Address search is temporarily rate-limited. Please try again shortly.",
            headers={"Retry-After": exc.retry_after},
        )
    return HTTPException(
        status_code=503,
        detail="Address search is temporarily unavailable. Please try again.",
    )


@router.get("/", response_model=List[PetrolPumpResponse])
def list_petrol_pumps(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user)
):
    return db.query(PetrolPump).filter(
        PetrolPump.is_active.is_(True)
    ).all()


@router.get("/geocode/search", summary="Search Address with OpenStreetMap")
def geocode_address(
    q: str = Query(..., min_length=3, max_length=200),
    current_user=Depends(get_current_owner),
):
    try:
        return search_address(q)
    except (GeocodingRateLimited, GeocodingUnavailable) as exc:
        raise _geocoding_http_error(exc) from exc


@router.get("/geocode/reverse", summary="Resolve Coordinates to an Address")
def reverse_geocode_address(
    latitude: float = Query(..., ge=-90, le=90),
    longitude: float = Query(..., ge=-180, le=180),
    current_user=Depends(get_current_owner),
):
    try:
        address = reverse_geocode(latitude, longitude)
    except (GeocodingRateLimited, GeocodingUnavailable) as exc:
        raise _geocoding_http_error(exc) from exc
    if address is None:
        raise HTTPException(status_code=404, detail="No address found at these coordinates.")
    return {"address": address}


@router.post(
    "/",
    response_model=PetrolPumpResponse,
    status_code=status.HTTP_201_CREATED
)
def create_petrol_pump(
    pump_in: PetrolPumpCreate,
    db: Session = Depends(get_db),
    owner=Depends(get_current_owner)
):
    _lock_petrol_pump_writes(db)
    cleaned_name = pump_in.name.strip()

    # Check duplicate name
    existing_name = db.query(PetrolPump).filter(
        func.lower(func.trim(PetrolPump.name))
        == func.lower(cleaned_name)
    ).first()

    if existing_name:
        raise HTTPException(
            status_code=400,
            detail="Petrol pump name is already registered."
        )

    _ensure_location_is_unique(db, pump_in.latitude, pump_in.longitude)

    pump_data = pump_in.model_dump()
    pump_data["name"] = cleaned_name

    pump = PetrolPump(**pump_data)
    db.add(pump)

    try:
        db.commit()

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Petrol pump registration conflicts with an existing record."
        )

    db.refresh(pump)

    return pump


@router.put(
    "/{pump_id}",
    response_model=PetrolPumpResponse,
    summary="Update Authorized Petrol Pump",
)
def update_petrol_pump(
    pump_id: str,
    pump_in: PetrolPumpCreate,
    db: Session = Depends(get_db),
    owner=Depends(get_current_owner),
):
    _lock_petrol_pump_writes(db)
    pump = db.query(PetrolPump).filter(PetrolPump.id == pump_id).first()
    if pump is None:
        raise HTTPException(status_code=404, detail="Petrol pump not found.")

    cleaned_name = pump_in.name.strip()
    existing_name = (
        db.query(PetrolPump)
        .filter(
            PetrolPump.id != pump.id,
            func.lower(func.trim(PetrolPump.name)) == func.lower(cleaned_name),
        )
        .first()
    )
    if existing_name:
        raise HTTPException(status_code=400, detail="Petrol pump name is already registered.")

    _ensure_location_is_unique(
        db,
        pump_in.latitude,
        pump_in.longitude,
        exclude_id=pump.id,
    )

    for field, value in pump_in.model_dump().items():
        setattr(pump, field, cleaned_name if field == "name" else value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Petrol pump update conflicts with an existing location.",
        ) from exc
    db.refresh(pump)
    return pump