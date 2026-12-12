from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query

from ..config import settings
from ..db import connection, get_settings, utc_now
from ..schemas import GerminationEstimateIn, PlantGerminationRequirementsIn
from ..services.germination_estimation import estimate_and_store, decode_estimate, germination_reference_list
from ..services.plant_germination import assess_and_store_plant, decode_plant_prediction
from ..services.sensors import telemetry_is_current

router = APIRouter(prefix="/api/plants", tags=["plants and germination assessment"])

PREDICTION_COLUMNS = """plant_prediction_id,plant_id,reading_id,device_id,observed_at,temperature,humidity,
soil_state,prediction_status,suitability_category,temperature_assessment,humidity_assessment,
soil_moisture_assessment,recommendations,requirements_snapshot,historical_sample_count,prediction_created_at"""


def _profile(db, plant_id: int):
    return db.execute(
        "SELECT requirements_json,source_note,updated_at FROM plant_germination_requirements WHERE plant_id=?",
        (plant_id,),
    ).fetchone()


def _plant_item(row: dict, profile) -> dict:
    result = dict(row)
    result["supported_varieties"] = json.loads(result.get("supported_varieties") or "[]")
    if profile:
        try:
            requirements = json.loads(profile["requirements_json"])
        except (TypeError, json.JSONDecodeError):
            requirements = None
        configured = bool(
            requirements
            and any(requirements.get(key) for key in ("temperature", "humidity", "soil_moisture"))
        )
        result["germination_requirements"] = requirements
        result["requirements_source"] = profile["source_note"]
        result["requirements_updated_at"] = profile["updated_at"]
    else:
        configured = False
        result["germination_requirements"] = None
        result["requirements_source"] = None
        result["requirements_updated_at"] = None
    result["requirements_configured"] = configured
    return {
        key: result.get(key)
        for key in (
            "crop_id", "crop_name", "description", "supported_varieties",
            "germination_requirements", "requirements_source", "requirements_updated_at",
            "requirements_configured",
        )
    }


def _public_assessment(value: dict) -> dict:
    def public_factor(factor: dict, *, soil: bool = False) -> dict:
        result = {key: factor[key] for key in ("status", "category", "condition", "explanation") if key in factor}
        if soil:
            condition = str(result.get("condition", "")).strip().casefold().replace("_", " ")
            explanation = {
                "wet": "The soil condition is wet. Check drainage and avoid waterlogging.",
                "moderate": "The soil condition is moderate, within this plant's configured preference.",
                "moderately moist": "The soil condition is moderately moist, within this plant's configured preference.",
                "dry": "The soil condition is dry. Moisten the seed medium evenly and keep it damp.",
                "unknown": "A valid soil reading is needed to compare this plant's preference.",
            }.get(condition)
            if explanation:
                result["explanation"] = explanation
        return result

    fields = (
        "plant_name", "observed_at", "temperature", "humidity", "soil_state",
        "suitability_category", "explanation", "temperature_assessment",
        "humidity_assessment", "soil_moisture_assessment", "recommendations",
        "requirements_configured", "requirements", "requirements_source", "assessment_basis",
        "additional_requirements", "historical_sample_count", "prediction_created_at",
        "environment_status", "environment_message",
    )
    item = {key: value.get(key) for key in fields if key in value}
    for key in ("temperature_assessment", "humidity_assessment"):
        if isinstance(item.get(key), dict):
            item[key] = public_factor(item[key])
    if isinstance(item.get("soil_moisture_assessment"), dict):
        item["soil_moisture_assessment"] = public_factor(item["soil_moisture_assessment"], soil=True)
    if not value.get("requirements_configured") and value.get("environment_status") == "live":
        item["explanation"] = "Set this plant's growing requirements before comparing current conditions."
    return item


def _public_estimate(value: dict) -> dict:
    temperature = value.get("temperature_assessment") or {}
    humidity = value.get("humidity_assessment") or {}
    soil = value.get("soil_assessment") or {}
    sources = value.get("sources") or {}
    progress = value.get("progress") or {}
    soil_state = value.get("soil_state")
    soil_explanations = {
        "wet": "The soil condition is wet. Check drainage and avoid waterlogging.",
        "moderate": "The soil condition is moderate, within this crop's preferred range.",
        "moderately_moist": "The soil condition is moderately moist, within this crop's preferred range.",
        "dry": "The soil condition is dry. Moisten the seed medium evenly and keep it damp.",
    }
    return {
        "estimate_id": value.get("estimate_id"),
        "crop_name": value.get("crop_name"),
        "variety": value.get("variety"),
        "temperature_celsius": value.get("temperature_celsius"),
        "humidity_percent": value.get("humidity_percent"),
        "evaluation_temperature_celsius": value.get("evaluation_temperature_celsius"),
        "evaluation_humidity_percent": value.get("evaluation_humidity_percent"),
        "soil_state": soil_state,
        "recent_sample_count": value.get("recent_sample_count"),
        "duration_min_days": value.get("duration_min_days"),
        "duration_max_days": value.get("duration_max_days"),
        "estimated_date_start": value.get("estimated_date_start"),
        "estimated_date_end": value.get("estimated_date_end"),
        "suitability_score": value.get("suitability_score"),
        "suitability_category": value.get("suitability_category"),
        "temperature_assessment": {key: temperature[key] for key in ("status", "explanation", "score_points") if key in temperature},
        "humidity_assessment": {
            key: humidity[key] for key in (
                "status", "explanation", "score_points", "score_maximum", "configured_range_percent"
            ) if key in humidity
        },
        "soil_assessment": {
            key: soil[key] for key in ("status", "score_points") if key in soil
        } | {"explanation": soil_explanations.get(soil_state, "Soil condition could not be assessed.")},
        "limitations": value.get("limitations", []),
        "recommendations": value.get("recommendations", []),
        "sources": {
            key: sources[key] for key in (
                "germination_days", "temperature_range", "broader_temperature_limits",
                "moisture_guidance", "assessment_basis", "germination_days_basis",
                "profile_source_note", "batch_id", "seed_id", "monitoring_area", "date_basis",
                "predicted_days", "pattern_sample_count", "pattern_matched_count",
                "pattern_variety_basis", "pattern_environment_basis",
                "temperature_sample_count", "humidity_sample_count",
                "calibrated_soil_percent_basis", "soil_calibration_note",
            ) if key in sources
        },
        "created_at": value.get("created_at"),
        "progress": {"message": progress.get("message", "Record actual emergence in Growth records to track germination progress.")},
    }


def _public_plant_prediction(value: dict) -> dict:
    fields = (
        "plant_name", "observed_at", "temperature", "humidity", "soil_state", "assessment_basis",
        "suitability_category", "explanation", "temperature_assessment",
        "humidity_assessment", "soil_moisture_assessment", "recommendations",
        "requirements_configured", "requirements", "requirements_source",
        "additional_requirements", "historical_sample_count", "prediction_created_at",
    )
    return {key: value.get(key) for key in fields if key in value}


def _plant_or_404(db, plant_id: int) -> dict:
    row = db.execute("SELECT * FROM crops WHERE crop_id=?", (plant_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Registered plant was not found.")
    profile = _profile(db, plant_id)
    return _plant_item(dict(row), profile)


def _latest_reading(db) -> dict | None:
    cfg = get_settings(db)
    device_id = cfg.get("device_id", settings.device_id)
    row = db.execute(
        "SELECT * FROM sensor_readings WHERE device_id=? ORDER BY received_at DESC,reading_id DESC LIMIT 1",
        (device_id,),
    ).fetchone()
    return dict(row) if row else None


@router.get("")
def list_registered_plants():
    with connection() as db:
        plants = db.execute("SELECT * FROM crops ORDER BY crop_name").fetchall()
        return {"items": [_plant_item(dict(row), _profile(db, row["crop_id"])) for row in plants]}


@router.get("/germination-references")
def list_germination_references():
    result = germination_reference_list()
    return {"note": result["note"], "items": result["items"]}


@router.get("/{plant_id}/requirements")
def get_plant_requirements(plant_id: int):
    with connection() as db:
        plant = _plant_or_404(db, plant_id)
    return {
        "plant_name": plant["crop_name"],
        "requirements_configured": plant["requirements_configured"],
        "requirements": plant["germination_requirements"],
        "source_note": plant["requirements_source"],
        "updated_at": plant["requirements_updated_at"],
    }


@router.put("/{plant_id}/requirements")
def save_plant_requirements(plant_id: int, payload: PlantGerminationRequirementsIn):
    requirements = payload.model_dump(exclude_none=True, exclude={"source_note"})
    assessable = any(requirements.get(key) for key in (
        "temperature", "humidity", "soil_moisture", "germination_days_min",
        "germination_days_max",
    ))
    with connection() as db:
        plant_row = db.execute("SELECT crop_id,crop_name FROM crops WHERE crop_id=?", (plant_id,)).fetchone()
        if not plant_row:
            raise HTTPException(404, "Registered plant was not found.")
        if assessable or requirements.get("additional_requirements"):
            db.execute(
                """INSERT INTO plant_germination_requirements(plant_id,requirements_json,source_note,updated_at)
                VALUES(?,?,?,?) ON CONFLICT(plant_id) DO UPDATE SET
                requirements_json=excluded.requirements_json,source_note=excluded.source_note,updated_at=excluded.updated_at""",
                (plant_id, json.dumps(requirements), payload.source_note, utc_now()),
            )
        else:
            db.execute("DELETE FROM plant_germination_requirements WHERE plant_id=?", (plant_id,))
        plant = _plant_or_404(db, plant_id)
    return {
        "plant_name": plant["crop_name"],
        "requirements_configured": plant["requirements_configured"],
        "requirements": plant["germination_requirements"],
        "source_note": plant["requirements_source"],
        "updated_at": plant["requirements_updated_at"],
    }


def _latest_assessment(db, plant_id: int) -> tuple[dict, dict]:
    plant = _plant_or_404(db, plant_id)
    reading = _latest_reading(db)
    cfg = get_settings(db)
    expected_area = (cfg.get("monitoring_area") or "").strip()
    reading_area = (reading.get("monitoring_area") or "").strip() if reading else ""
    area_matches = bool(expected_area and reading_area and expected_area.casefold() == reading_area.casefold())
    if reading and area_matches and telemetry_is_current(reading, cfg):
        result = assess_and_store_plant(db, plant, reading)
        result["environment_status"] = "live"
        result["environment_message"] = "Current ESP32 conditions are shown."
    else:
        result = assess_and_store_plant(db, plant, None)
        if not reading:
            result["environment_status"] = "waiting_for_sensor"
            result["environment_message"] = "Waiting for the first ESP32 reading; no current environmental values are available."
        elif not area_matches:
            result["environment_status"] = "area_mismatch"
            result["environment_message"] = "The latest sensor reading is from a different monitoring area, so it is not shown as current for this nursery."
        else:
            result["environment_status"] = "offline"
            result["environment_message"] = "The ESP32 is offline; previous readings remain in history and are not shown as current conditions."
        result["explanation"] = result["environment_message"]
        result["suitability_category"] = "INSUFFICIENT DATA"
        result["prediction_status"] = result["environment_status"]
        result["germination_estimate"].update(
            status=result["prediction_status"],
            category=result["suitability_category"],
        )
    return plant, result


@router.get("/{plant_id}/environmental-assessment")
def latest_plant_assessment(plant_id: int):
    with connection() as db:
        plant, assessment = _latest_assessment(db, plant_id)
    return {
        "plant": {"plant_name": plant["crop_name"]},
        "requirements_configured": assessment["requirements_configured"],
        "assessment": _public_assessment(assessment),
    }


@router.get("/{plant_id}/germination-estimate")
def latest_plant_germination_estimate(plant_id: int):
    with connection() as db:
        plant, assessment = _latest_assessment(db, plant_id)
    return {
        "plant": {"plant_name": plant["crop_name"]},
        "germination_estimate": assessment["germination_estimate"],
        "assessment": _public_assessment(assessment),
    }


@router.post("/{plant_id}/germination-estimates")
def create_germination_estimate(plant_id: int, payload: GerminationEstimateIn):
    with connection() as db:
        plant = _plant_or_404(db, plant_id)
        batch = None
        if payload.batch_id is not None:
            row = db.execute(
                "SELECT batch_id,seed_id,crop_id,seed_variety,monitoring_area,planting_date FROM seedling_batches WHERE batch_id=?",
                (payload.batch_id,),
            ).fetchone()
            if not row:
                raise HTTPException(404, "Seedling batch was not found.")
            batch = dict(row)
            if batch["crop_id"] != plant_id:
                raise HTTPException(422, "The selected batch does not belong to this crop.")
            if batch["seed_variety"].strip().casefold() != payload.variety.strip().casefold():
                raise HTTPException(422, "The selected variety does not match this seedling batch.")
        estimate = estimate_and_store(db, plant, payload.variety, batch)
    return {"plant": {"plant_name": plant["crop_name"]}, "estimate": _public_estimate(estimate)}


@router.get("/{plant_id}/germination-estimates")
def germination_estimate_history(
    plant_id: int,
    limit: int = Query(default=50, ge=1, le=500),
    variety: str | None = Query(default=None, min_length=1, max_length=120),
):
    with connection() as db:
        plant = _plant_or_404(db, plant_id)
        if variety:
            rows = db.execute(
                "SELECT * FROM germination_estimates WHERE crop_id=? AND lower(variety)=lower(?) "
                "ORDER BY created_at DESC,estimate_id DESC LIMIT ?",
                (plant_id, variety.strip(), limit),
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT * FROM germination_estimates WHERE crop_id=? "
                "ORDER BY created_at DESC,estimate_id DESC LIMIT ?",
                (plant_id, limit),
            ).fetchall()
    items = [_public_estimate(decode_estimate(dict(row))) for row in rows]
    return {"plant": {"plant_name": plant["crop_name"]}, "count": len(items), "items": items}


@router.get("/{plant_id}/prediction-history")
def plant_prediction_history(plant_id: int, limit: int = Query(default=500, ge=1, le=5000)):
    with connection() as db:
        plant = _plant_or_404(db, plant_id)
        rows = db.execute(
            f"SELECT {PREDICTION_COLUMNS} FROM plant_germination_predictions WHERE plant_id=? "
            "ORDER BY observed_at DESC,plant_prediction_id DESC LIMIT ?",
            (plant_id, limit),
        ).fetchall()
    items = [_public_plant_prediction(decode_plant_prediction(dict(row))) for row in rows]
    return {
        "plant": {"plant_name": plant["crop_name"]},
        "count": len(items),
        "items": items,
    }

