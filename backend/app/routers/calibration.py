from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..config import settings
from ..db import connection, get_settings, rows_as_dicts
from ..schemas import CalibrationCaptureIn
from ..services.sensors import (
    DRY_MAX_MOISTURE_PERCENT,
    DRY_REFERENCE_ADC,
    NORMAL_MAX_MOISTURE_PERCENT,
    NORMAL_REFERENCE_ADC,
    OFFICIAL_SOIL_CALIBRATION_VERSION,
    WET_REFERENCE_ADC,
    reading_is_recent,
    soil_calibration_note,
)

router = APIRouter(prefix="/api", tags=["soil calibration"])

OFFICIAL_REFERENCES = {
    "dry": {"value": DRY_REFERENCE_ADC, "min": None, "max": None, "percent": 0},
    "moderate": {"value": NORMAL_REFERENCE_ADC, "min": None, "max": None, "percent": 50},
    "wet": {"value": WET_REFERENCE_ADC, "min": None, "max": None, "percent": 100},
}


def _snapshot(db, cfg: dict[str, str]) -> dict:
    device_id = cfg.get("device_id", settings.device_id).strip()
    area = cfg.get("monitoring_area", "").strip()
    latest_row = None
    if device_id and area:
        latest_row = db.execute(
            "SELECT * FROM sensor_readings WHERE device_id=? AND monitoring_area=? "
            "ORDER BY received_at DESC, reading_id DESC LIMIT 1",
            (device_id, area),
        ).fetchone()
    latest = dict(latest_row) if latest_row else None
    counts = {"dry": 0, "normal": 0, "wet": 0}
    for row in rows_as_dicts(db.execute(
        "SELECT condition,COUNT(*) AS sample_count FROM soil_calibration_samples GROUP BY condition"
    ).fetchall()):
        key = row["condition"]
        if key in counts:
            counts[key] = int(row["sample_count"])
    return {
        "monitoring_area": area,
        "capture_window_seconds": 0,
        "required_samples_per_condition": 0,
        "soil_calibration_status": "verified",
        "soil_calibration_state": "calibrated",
        "soil_calibration_method": "fixed_reference_interpolation",
        "soil_calibration_reason": None,
        "soil_calibration_note": soil_calibration_note(cfg, device_id),
        "soil_classification_available": True,
        "soil_moisture_available": True,
        "soil_moisture_reason": None,
        "soil_calibration_version": OFFICIAL_SOIL_CALIBRATION_VERSION,
        "soil_calibration_references": OFFICIAL_REFERENCES,
        "soil_classification_thresholds": {
            "dry_max_moisture_percent": DRY_MAX_MOISTURE_PERCENT,
            "normal_max_moisture_percent": NORMAL_MAX_MOISTURE_PERCENT,
        },
        "soil_calibration_updated_at": cfg.get("soil_calibration_updated_at") or None,
        "latest_observed_at": latest.get("observed_at") if latest else None,
        "latest_is_recent": reading_is_recent(latest, cfg) if latest else False,
        "sample_counts": counts,
        "warnings": [],
    }


@router.get("/soil-calibration")
def soil_calibration_status():
    with connection() as db:
        cfg = get_settings(db)
        return _snapshot(db, cfg)


@router.post("/soil-calibration/capture")
def capture_calibration_samples(payload: CalibrationCaptureIn):
    raise HTTPException(409, "The official soil scale is fixed and active. New calibration captures are disabled.")


@router.post("/soil-calibration/save")
def save_soil_calibration():
    raise HTTPException(409, "The official soil scale is fixed and active. Existing reference history is preserved.")


@router.post("/soil-calibration/reset")
def reset_soil_calibration():
    raise HTTPException(409, "The official soil scale is fixed and active. Existing reference history is preserved.")
