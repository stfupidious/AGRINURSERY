"""Backward-compatible Pechay aliases over the shared plant service."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..config import settings
from ..db import connection, get_settings
from ..services.plant_germination import assess_and_store_plant, decode_plant_prediction
from .plants import _public_assessment, _public_plant_prediction

router = APIRouter(prefix="/api/pechay/germination", tags=["legacy Pechay assessment aliases"])

PREDICTION_COLUMNS = """plant_prediction_id,plant_id,reading_id,device_id,observed_at,temperature,humidity,
soil_state,prediction_status,suitability_category,temperature_assessment,humidity_assessment,
soil_moisture_assessment,recommendations,requirements_snapshot,historical_sample_count,prediction_created_at"""


def _pechay(db):
    plant = db.execute("SELECT crop_id,crop_name FROM crops WHERE lower(crop_name)='pechay'").fetchone()
    if not plant:
        raise HTTPException(404, "Pechay is not registered in the plant catalogue.")
    return dict(plant)


@router.get("/latest")
def latest_germination_prediction():
    with connection() as db:
        plant = _pechay(db)
        device_id = get_settings(db).get("device_id", settings.device_id)
        row = db.execute(
            "SELECT * FROM sensor_readings WHERE device_id=? ORDER BY received_at DESC,reading_id DESC LIMIT 1",
            (device_id,),
        ).fetchone()
        prediction = assess_and_store_plant(db, plant, dict(row) if row else None)
    return {"available": prediction["reading_id"] is not None, "prediction": _public_assessment(prediction)}


@router.get("/history")
def germination_prediction_history(limit: int = Query(default=500, ge=1, le=5000)):
    with connection() as db:
        plant = _pechay(db)
        rows = db.execute(
            f"SELECT {PREDICTION_COLUMNS} FROM plant_germination_predictions WHERE plant_id=? "
            "ORDER BY observed_at DESC,plant_prediction_id DESC LIMIT ?",
            (plant["crop_id"], limit),
        ).fetchall()
    items = [_public_plant_prediction(decode_plant_prediction(dict(row))) for row in rows]
    return {"count": len(items), "items": items}
