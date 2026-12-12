"""Plant-profile-driven germination environment assessments.

The service evaluates recorded environmental conditions against the selected
plant's configured requirements. It does not claim seeds have germinated and
does not generate ML probabilities or days-to-germination estimates.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timedelta, timezone
from statistics import mean

from ..db import utc_now
from .germination_estimation import REFERENCES
from .sensors import classify_soil_adc, parse_timestamp

HISTORY_MAX_AGE_SECONDS = 5 * 60
SOIL_LABELS = {
    "wet": "WET",
    "moderate": "MODERATELY MOIST",
    "dry": "DRY",
    "unknown": "UNKNOWN",
}


def decode_plant_prediction(row: dict) -> dict:
    result = dict(row)
    for key in (
        "temperature_assessment", "humidity_assessment", "soil_moisture_assessment",
        "recommendations", "requirements_snapshot",
    ):
        try:
            result[key] = json.loads(result[key])
        except (TypeError, json.JSONDecodeError):
            result[key] = [] if key == "recommendations" else {}
    result["germination_estimate"] = {
        "status": result["prediction_status"],
        "category": result["suitability_category"],
        "prediction_timestamp": result["prediction_created_at"],
        "meaning": "Environmental suitability category only; this is not an observation that seeds germinated.",
    }
    result["prediction_type"] = "PLANT_REQUIREMENT_RULES"
    return result


def _usable_number(value, minimum: float | None = None, maximum: float | None = None) -> float | None:
    try:
        parsed = float(value)
        if not math.isfinite(parsed):
            return None
        if minimum is not None and parsed < minimum:
            return None
        if maximum is not None and parsed > maximum:
            return None
        return parsed
    except (TypeError, ValueError):
        return None


def _assessment(status: str, category: str, explanation: str, **values) -> dict:
    return {"status": status, "category": category, "explanation": explanation, **values}


def _temperature_assessment(value: float | None, current: float | None, req: dict | None) -> dict:
    if not req:
        return _assessment("not_configured", "NOT CONFIGURED", "No temperature requirement is configured for this plant.", current_celsius=current, evaluation_celsius=value)
    minimum = req.get("minimum_celsius")
    maximum = req.get("maximum_celsius")
    preferred_min = req.get("preferred_minimum_celsius")
    preferred_max = req.get("preferred_maximum_celsius")
    common = {
        "current_celsius": current,
        "evaluation_celsius": value,
        "acceptable_range_celsius": [minimum, maximum] if minimum is not None and maximum is not None else None,
        "preferred_range_celsius": [preferred_min, preferred_max] if preferred_min is not None and preferred_max is not None else None,
    }
    if value is None:
        return _assessment("insufficient_data", "INSUFFICIENT DATA", "A usable recent temperature reading is required by this plant's configured profile.", **common)
    if minimum is not None and (value < minimum or value > maximum):
        return _assessment("unfavorable", "UNFAVORABLE", "Temperature is outside this plant's configured minimum and maximum.", **common)
    if preferred_min is not None and preferred_min <= value <= preferred_max:
        return _assessment("favorable", "FAVORABLE", "Temperature is inside this plant's configured preferred range.", **common)
    if preferred_min is not None:
        return _assessment("moderate", "MODERATE", "Temperature is inside the configured acceptable range but outside the preferred range." if minimum is not None else "Temperature is outside the preferred range; no acceptable minimum and maximum are configured to determine whether it is unfavorable.", **common)
    return _assessment("favorable", "FAVORABLE", "Temperature is inside this plant's configured minimum and maximum.", **common)


def _humidity_assessment(value: float | None, current: float | None, count: int, req: dict | None) -> dict:
    if not req:
        return _assessment("not_configured", "NOT CONFIGURED", "No humidity requirement is configured for this plant.", current_percent=current, recent_average_percent=value)
    minimum, maximum = req["minimum_percent"], req["maximum_percent"]
    required = bool(req.get("required", False))
    common = {
        "current_percent": current,
        "recent_average_percent": value,
        "configured_range_percent": [minimum, maximum],
        "required_for_overall": required,
        "historical_readings_used": count,
    }
    if value is None:
        status = "insufficient_data" if required else "informational"
        return _assessment(status, "INSUFFICIENT DATA", "No usable recent humidity reading is available for this configured requirement." if required else "Humidity is configured as optional; no recent reading is available.", **common)
    if minimum <= value <= maximum:
        return _assessment("favorable", "FAVORABLE", "Humidity is inside this plant's configured range.", **common)
    if required:
        return _assessment("unfavorable", "UNFAVORABLE", "Humidity is outside this plant's configured required range.", **common)
    return _assessment("informational", "OUTSIDE PREFERRED RANGE", "Humidity is outside this optional plant reference range and does not change overall suitability.", **common)


def _soil_assessment(condition: str, req: dict | None) -> dict:
    label = SOIL_LABELS.get(condition, "UNKNOWN")
    if not req:
        return _assessment("not_configured", "NOT CONFIGURED", "No soil moisture preference is configured for this plant.", condition=label)
    preferred = str(req.get("preferred_condition", "")).upper()
    if preferred in {"MODERATE", "MODERATELY MOIST"}:
        preferred = "MODERATELY MOIST"
    if condition == "unknown":
        return _assessment("insufficient_data", "INSUFFICIENT DATA", "A valid raw-ADC soil classification is required for this configured plant.", condition=label, preferred_condition=preferred)
    if preferred == "ANY" or label == preferred:
        return _assessment("favorable", "FAVORABLE", "The calibrated soil classification matches this plant's configured preference.", condition=label, preferred_condition=preferred)
    return _assessment("moderate", "MODERATE", "The soil condition differs from this plant's configured preference; a preference alone does not define a hard failure range.", condition=label, preferred_condition=preferred)


def build_plant_assessment(
    db: sqlite3.Connection,
    plant: dict,
    reading: dict | None,
    requirements: dict | None,
    source_note: str = "",
) -> dict:
    """Assess one plant using its database profile and a sensor snapshot."""
    req = dict(requirements or {})
    reference = REFERENCES.get(str(plant.get("crop_name") or "").strip().casefold())
    profile_has_temperature = isinstance(req.get("temperature"), dict)
    profile_has_humidity = isinstance(req.get("humidity"), dict)
    profile_has_soil = isinstance(req.get("soil_moisture"), dict)
    reference_temperature_used = bool(reference and not profile_has_temperature)
    if reference_temperature_used:
        req["temperature"] = {
            "minimum_celsius": reference["minimum_celsius"],
            "maximum_celsius": reference["maximum_celsius"],
            "preferred_minimum_celsius": reference["preferred_celsius"][0],
            "preferred_maximum_celsius": reference["preferred_celsius"][1],
        }
    temperature_req = req.get("temperature") if isinstance(req.get("temperature"), dict) else None
    humidity_req = req.get("humidity") if isinstance(req.get("humidity"), dict) else None
    soil_req = req.get("soil_moisture") if isinstance(req.get("soil_moisture"), dict) else None
    additional = req.get("additional_requirements") if isinstance(req.get("additional_requirements"), list) else []
    has_assessable_requirements = bool(temperature_req or humidity_req or soil_req)
    requirements_configured = has_assessable_requirements
    profile_has_assessable = profile_has_temperature or profile_has_humidity or profile_has_soil
    if profile_has_assessable and reference_temperature_used:
        assessment_basis = "crop profile with published reference fallbacks"
    elif profile_has_assessable:
        assessment_basis = "crop profile"
    elif reference:
        assessment_basis = "published crop reference"
    else:
        assessment_basis = "not configured"

    temp = _usable_number(reading.get("temperature"), -40, 80) if reading else None
    humidity = _usable_number(reading.get("humidity"), 0, 100) if reading else None
    raw_status = (reading.get("soil_sensor_status") or ("valid" if reading and reading.get("soil_raw") is not None else "sensor_unavailable")) if reading else "sensor_unavailable"
    # Re-derive from the actual ADC value so legacy stored labels cannot reverse
    # the official category in a current assessment.
    soil_state = classify_soil_adc(reading.get("soil_raw") if reading else None, raw_status)

    reference_time = (parse_timestamp(reading.get("observed_at")) if reading else None) or datetime.now(timezone.utc)
    history = []
    if reading and reading.get("observed_at"):
        cutoff = reference_time - timedelta(seconds=HISTORY_MAX_AGE_SECONDS)
        history_rows = db.execute(
            "SELECT temperature,humidity,observed_at FROM sensor_readings "
            "WHERE device_id=? AND lower(trim(monitoring_area))=lower(trim(?)) "
            "AND observed_at_source='device' AND julianday(observed_at)>=julianday(?) "
            "AND julianday(observed_at)<=julianday(?) ORDER BY observed_at DESC,reading_id DESC",
            (
                reading["device_id"], reading.get("monitoring_area") or "",
                cutoff.isoformat(timespec="seconds").replace("+00:00", "Z"),
                reference_time.isoformat(timespec="seconds").replace("+00:00", "Z"),
            ),
        ).fetchall()
        history = [
            dict(row) for row in history_rows
            if (observed := parse_timestamp(row["observed_at"])) is not None
            and 0 <= (reference_time - observed).total_seconds() <= HISTORY_MAX_AGE_SECONDS
            and (
                _usable_number(row["temperature"], -40, 80) is not None
                or _usable_number(row["humidity"], 0, 100) is not None
            )
        ]
    temperatures = [_usable_number(row.get("temperature"), -40, 80) for row in history]
    temperatures = [value for value in temperatures if value is not None]
    humidities = [_usable_number(row.get("humidity"), 0, 100) for row in history]
    humidities = [value for value in humidities if value is not None]
    temp_eval = mean(temperatures) if temperatures else temp
    humidity_eval = mean(humidities) if humidities else humidity

    temp_assessment = _temperature_assessment(temp_eval, temp, temperature_req)
    humidity_assessment = _humidity_assessment(humidity_eval, humidity, len(humidities), humidity_req)
    soil_assessment = _soil_assessment(soil_state, soil_req)

    if not requirements_configured:
        category = "INSUFFICIENT DATA"
        status = "requirements_not_configured"
        explanation = "INSUFFICIENT DATA / REQUIREMENTS NOT CONFIGURED"
        recommendations = ["Add this crop's environmental ranges to its catalogue profile before assessing it."]
    else:
        relevant = []
        if temperature_req:
            relevant.append(temp_assessment["status"])
        if humidity_req and humidity_req.get("required", False):
            relevant.append(humidity_assessment["status"])
        if soil_req:
            relevant.append(soil_assessment["status"])
        if not relevant:
            category, status = "INSUFFICIENT DATA", "insufficient_data"
            explanation = "No required sensor-based conditions are configured for an overall assessment."
        elif "insufficient_data" in relevant:
            category, status = "INSUFFICIENT DATA", "insufficient_data"
            explanation = "One or more sensor values required by this plant's configured profile are unavailable."
        elif "unfavorable" in relevant:
            category, status = "UNFAVORABLE", "available"
            explanation = "At least one required condition is outside this plant's configured range."
        elif "moderate" in relevant:
            category, status = "MODERATE", "available"
            explanation = "The conditions meet configured requirements but do not all match the preferred conditions."
        else:
            category, status = "FAVORABLE", "available"
            explanation = (
                "All required sensor-based conditions match the crop profile and available published fallback ranges."
                if assessment_basis != "crop profile"
                else "All required sensor-based conditions match this plant's configured profile."
            )
        recommendations = []
        if temp_assessment["status"] in {"moderate", "unfavorable"}:
            recommendations.append("Adjust the growing area toward this plant's configured preferred temperature range.")
        if humidity_req and humidity_req.get("required", False) and humidity_assessment["status"] == "unfavorable":
            recommendations.append("Adjust humidity toward this plant's configured required range.")
        if soil_assessment["status"] == "moderate":
            recommendations.append("Adjust the seed medium toward this plant's configured soil moisture preference while maintaining drainage.")
        if soil_assessment["status"] == "insufficient_data":
            recommendations.append("Check the soil probe and restore a valid raw-ADC reading.")
        if any(value == "insufficient_data" for value in relevant):
            recommendations.append("Check the missing sensor values before interpreting suitability.")
        if not recommendations:
            recommendations.append("Continue monitoring conditions against this plant's configured requirements.")
        if additional:
            recommendations.append("Additional configured requirements are recorded but cannot be evaluated from the available temperature, humidity, and soil sensors.")

    created_at = utc_now()
    result = {
        "plant_prediction_id": None,
        "plant_id": plant["crop_id"],
        "plant_name": plant["crop_name"],
        "reading_id": reading.get("reading_id") if reading else None,
        "device_id": reading.get("device_id") if reading else None,
        "observed_at": reading.get("observed_at") if reading else None,
        "temperature": temp,
        "humidity": humidity,
        "soil_state": soil_state,
        "prediction_status": status,
        "suitability_category": category,
        "explanation": explanation,
        "temperature_assessment": temp_assessment,
        "humidity_assessment": humidity_assessment,
        "soil_moisture_assessment": soil_assessment,
        "recommendations": recommendations,
        "requirements_configured": requirements_configured,
        "requirements": req,
        "requirements_source": source_note or ("Published crop reference" if reference_temperature_used else None),
        "assessment_basis": assessment_basis,
        "additional_requirements": additional,
        "historical_sample_count": len(history),
        "prediction_created_at": created_at,
        "prediction_type": "PLANT_REQUIREMENT_RULES",
        "germination_estimate": {
            "status": status,
            "category": category,
            "prediction_timestamp": created_at,
            "meaning": "Environmental suitability category only; this is not an observation that seeds germinated.",
        },
    }
    return result


def assess_and_store_plant(
    db: sqlite3.Connection,
    plant: dict,
    reading: dict | None,
) -> dict:
    profile = db.execute(
        "SELECT requirements_json,source_note FROM plant_germination_requirements WHERE plant_id=?",
        (plant["crop_id"],),
    ).fetchone()
    requirements = None
    source_note = ""
    if profile:
        try:
            decoded = json.loads(profile["requirements_json"])
            requirements = decoded if isinstance(decoded, dict) else None
        except (TypeError, json.JSONDecodeError):
            requirements = None
        source_note = profile["source_note"] or ""

    result = build_plant_assessment(db, plant, reading, requirements, source_note)
    if reading and reading.get("reading_id") is not None:
        cursor = db.execute(
            """INSERT INTO plant_germination_predictions(
                plant_id,reading_id,device_id,observed_at,temperature,humidity,soil_state,
                prediction_status,suitability_category,temperature_assessment,humidity_assessment,
                soil_moisture_assessment,recommendations,requirements_snapshot,
                historical_sample_count,prediction_created_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(plant_id,reading_id) DO UPDATE SET
                device_id=excluded.device_id,observed_at=excluded.observed_at,
                temperature=excluded.temperature,humidity=excluded.humidity,soil_state=excluded.soil_state,
                prediction_status=excluded.prediction_status,suitability_category=excluded.suitability_category,
                temperature_assessment=excluded.temperature_assessment,humidity_assessment=excluded.humidity_assessment,
                soil_moisture_assessment=excluded.soil_moisture_assessment,recommendations=excluded.recommendations,
                requirements_snapshot=excluded.requirements_snapshot,historical_sample_count=excluded.historical_sample_count,
                prediction_created_at=excluded.prediction_created_at""",
            (
                plant["crop_id"], reading["reading_id"], reading["device_id"], reading["observed_at"],
                result["temperature"], result["humidity"], result["soil_state"], result["prediction_status"],
                result["suitability_category"], json.dumps(result["temperature_assessment"]),
                json.dumps(result["humidity_assessment"]), json.dumps(result["soil_moisture_assessment"]),
                json.dumps(result["recommendations"]), json.dumps(result["requirements"]),
                result["historical_sample_count"], result["prediction_created_at"],
            ),
        )
        row = db.execute(
            "SELECT plant_prediction_id FROM plant_germination_predictions WHERE plant_id=? AND reading_id=?",
            (plant["crop_id"], reading["reading_id"]),
        ).fetchone()
        result["plant_prediction_id"] = row["plant_prediction_id"] if row else cursor.lastrowid
    return result


def assess_all_registered_plants(db: sqlite3.Connection, reading: dict) -> list[dict]:
    plants = db.execute("SELECT crop_id,crop_name FROM crops ORDER BY crop_id").fetchall()
    return [assess_and_store_plant(db, dict(plant), reading) for plant in plants]

