from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..config import settings
from ..db import connection, get_settings, put_setting
from ..schemas import SettingsIn
from ..services.sensors import (
    DRY_MAX_MOISTURE_PERCENT,
    NORMAL_MAX_MOISTURE_PERCENT,
    OFFICIAL_SOIL_CALIBRATION_VERSION,
    soil_calibration_note,
)

router = APIRouter(prefix="/api", tags=["settings"])

NUMERIC_LIMITS = {
    "temperature_warning_min": (-40, 80), "temperature_warning_max": (-40, 80),
    "temperature_critical_min": (-40, 80), "temperature_critical_max": (-40, 80),
    "humidity_warning_min": (0, 100), "humidity_warning_max": (0, 100),
    "soil_moisture_warning_min": (0, 100), "soil_moisture_warning_max": (0, 100),
    "soil_moisture_critical_min": (0, 100), "soil_moisture_critical_max": (0, 100),
    "soil_raw_dry": (0, 4095), "soil_raw_wet": (0, 4095),
    "soil_raw_moderate": (0, 4095),
    "soil_raw_dry_min": (0, 4095), "soil_raw_dry_max": (0, 4095),
    "soil_raw_moderate_min": (0, 4095), "soil_raw_moderate_max": (0, 4095),
    "soil_raw_wet_min": (0, 4095), "soil_raw_wet_max": (0, 4095),
    "soil_calibration_version": (0, 2147483647),
    "humidity_high_threshold": (0, 100),
    "sensor_interval_seconds": (10, 3600),
}
TEXT_KEYS = {"nursery_name", "monitoring_area", "device_batch_id"}
BOOLEAN_KEYS = {"buzzer_enabled"}
USER_NUMERIC_KEYS = {
    "temperature_warning_min", "temperature_warning_max",
    "temperature_critical_min", "temperature_critical_max",
    "humidity_warning_min", "humidity_warning_max", "humidity_high_threshold",
    "soil_moisture_warning_min", "soil_moisture_warning_max",
    "soil_moisture_critical_min", "soil_moisture_critical_max",
}
FIXED_SOIL_CLASSIFICATION_SETTINGS = {
    "soil_moisture_warning_min": DRY_MAX_MOISTURE_PERCENT,
    "soil_moisture_warning_max": NORMAL_MAX_MOISTURE_PERCENT,
    "soil_moisture_critical_min": DRY_MAX_MOISTURE_PERCENT,
    "soil_moisture_critical_max": NORMAL_MAX_MOISTURE_PERCENT,
}
PUBLIC_SETTING_KEYS = USER_NUMERIC_KEYS | TEXT_KEYS | BOOLEAN_KEYS | {
    "soil_calibration_status", "soil_calibration_updated_at",
}
@router.get("/settings")
def read_settings():
    with connection() as db:
        raw = get_settings(db)
    result = {}
    for key, value in raw.items():
        if key not in PUBLIC_SETTING_KEYS:
            continue
        if key in NUMERIC_LIMITS:
            try:
                result[key] = float(value) if value != "" else None
            except ValueError:
                result[key] = None
        elif key in BOOLEAN_KEYS:
            result[key] = str(value).lower() == "true"
        elif key in TEXT_KEYS or key in {"soil_calibration_status", "soil_calibration_updated_at"}:
            result[key] = value
    device_id = str(raw.get("device_id", settings.device_id)).strip()
    result.update(FIXED_SOIL_CLASSIFICATION_SETTINGS)
    result["soil_calibration_status"] = "verified"
    result["soil_calibration_state"] = "calibrated"
    result["soil_calibration_method"] = "fixed_reference_interpolation"
    result["soil_calibration_note"] = soil_calibration_note(raw, device_id)
    result["soil_calibration_version"] = OFFICIAL_SOIL_CALIBRATION_VERSION
    result["soil_moisture_available"] = True
    result["soil_moisture_reason"] = None
    return result


@router.put("/settings")
def update_settings(payload: SettingsIn):
    allowed = USER_NUMERIC_KEYS | TEXT_KEYS | BOOLEAN_KEYS
    unknown = set(payload.values) - allowed
    if unknown:
        raise HTTPException(422, f"Unsupported setting: {sorted(unknown)[0]}")
    normalized: dict[str, str] = {}
    for key, value in payload.values.items():
        if key in NUMERIC_LIMITS:
            if key in {"soil_raw_dry", "soil_raw_wet"} and str(value).strip() == "":
                normalized[key] = ""
                continue
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise HTTPException(422, f"{key} must be numeric.") from exc
            low, high = NUMERIC_LIMITS[key]
            if not low <= number <= high:
                raise HTTPException(422, f"{key} must be between {low} and {high}.")
            if key in FIXED_SOIL_CLASSIFICATION_SETTINGS and number != FIXED_SOIL_CLASSIFICATION_SETTINGS[key]:
                raise HTTPException(422, f"{key} is fixed by the soil classification thresholds.")
            if key in FIXED_SOIL_CLASSIFICATION_SETTINGS:
                continue
            normalized[key] = str(int(number) if number.is_integer() else number)
        elif key in BOOLEAN_KEYS:
            item = str(value).strip().lower()
            if item not in {"true", "false"}:
                raise HTTPException(422, f"{key} must be true or false.")
            normalized[key] = item
        else:
            item = str(value).strip()
            if key == "device_batch_id" and item == "":
                normalized[key] = ""
                continue
            if not item or len(item) > 120:
                raise HTTPException(422, f"{key} must contain 1 to 120 characters.")
            normalized[key] = item
    with connection() as db:
        current = get_settings(db)
        merged = {**current, **normalized}
        assigned_batch_id = normalized.get("device_batch_id", "").strip()
        if assigned_batch_id:
            try:
                batch_id = int(assigned_batch_id)
            except ValueError as exc:
                raise HTTPException(422, "Choose a registered tray for the ESP32 assignment.") from exc
            batch = db.execute(
                "SELECT monitoring_area FROM seedling_batches WHERE batch_id=?",
                (batch_id,),
            ).fetchone()
            if not batch:
                raise HTTPException(422, "Choose a registered tray for the ESP32 assignment.")
            if str(batch["monitoring_area"] or "").strip().casefold() != str(merged.get("monitoring_area", "")).strip().casefold():
                raise HTTPException(422, "The assigned tray must use the primary monitoring area configured for this ESP32.")
        for low_key, high_key in (
            ("temperature_warning_min", "temperature_warning_max"),
            ("temperature_critical_min", "temperature_critical_max"),
            ("humidity_warning_min", "humidity_warning_max"),
            ("soil_moisture_warning_min", "soil_moisture_warning_max"),
            ("soil_moisture_critical_min", "soil_moisture_critical_max"),
        ):
            try:
                if float(merged[low_key]) >= float(merged[high_key]):
                    raise HTTPException(422, f"{low_key} must be lower than {high_key}.")
            except (KeyError, ValueError):
                pass
        for key, value in normalized.items():
            put_setting(db, key, value)
    return {"saved": sorted(normalized), "settings": read_settings()}
