"""
Vehicle Management Routes
-------------------------
Routes for querying fleet vehicles and their current odometer status:
- GET  /api/vehicles
- POST /api/vehicles (Owner only)
"""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.mileage import get_previous_valid_odometer
from app.models import Vehicle
from app.schemas.vehicle import PreviousOdometerResponse, VehicleResponse, VehicleCreate
from app.routes.deps import get_current_user, get_current_owner

router = APIRouter()


@router.get("/", response_model=List[VehicleResponse], summary="List Fleet Vehicles")
def list_vehicles(db: Session = Depends(get_db), current_user = Depends(get_current_user)):
    """
    Returns all active vehicles in the fleet.
    Calculates the latest non-rejected odometer for each vehicle.
    """
    vehicles = db.query(Vehicle).filter(Vehicle.is_active == True).all()  # noqa: E712
    results = []
    for v in vehicles:
        latest_odo = get_previous_valid_odometer(db, v)
        results.append({
            "id": v.id,
            "vehicle_number": v.vehicle_number,
            "model": v.model,
            "initial_odometer": v.initial_odometer,
            "latest_odometer": latest_odo,
            "is_active": v.is_active,
            "created_at": v.created_at,
        })
    return results


@router.get(
    "/{vehicle_id}/previous-odometer",
    response_model=PreviousOdometerResponse,
    summary="Get Vehicle's Previous Valid Odometer",
)
def get_vehicle_previous_odometer(
    vehicle_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    vehicle = (
        db.query(Vehicle)
        .filter(Vehicle.id == vehicle_id, Vehicle.is_active.is_(True))
        .first()
    )
    if vehicle is None:
        raise HTTPException(status_code=404, detail="Vehicle not found or inactive")
    return {
        "vehicle_id": vehicle.id,
        "previous_odometer": get_previous_valid_odometer(db, vehicle),
    }


@router.post("/", response_model=VehicleResponse, status_code=status.HTTP_201_CREATED, summary="Add Fleet Vehicle")
def create_vehicle(
    vehicle_in: VehicleCreate,
    db: Session = Depends(get_db),
    owner = Depends(get_current_owner)
):
    """
    Adds a new vehicle to the fleet with an initial odometer reading.
    Restricted to Owners.
    """
    existing = (
        db.query(Vehicle)
        .filter(func.lower(func.trim(Vehicle.vehicle_number)) == func.lower(vehicle_in.vehicle_number))
        .first()
    )
    if existing:
        raise HTTPException(status_code=400, detail="Vehicle number already registered")

    vehicle = Vehicle(**vehicle_in.model_dump())
    db.add(vehicle)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Vehicle number already registered")
    db.refresh(vehicle)
    return {
        "id": vehicle.id,
        "vehicle_number": vehicle.vehicle_number,
        "model": vehicle.model,
        "initial_odometer": vehicle.initial_odometer,
        "latest_odometer": vehicle.initial_odometer,
        "is_active": vehicle.is_active,
        "created_at": vehicle.created_at,
    }
