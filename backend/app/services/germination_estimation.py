"""Nursery-pattern germination estimates and labeled crop baselines from real data."""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import date, timedelta
from statistics import mean

from fastapi import HTTPException

from ..db import get_settings, utc_now
from ..services.sensors import (
    calculate_soil_moisture_percentage,
    classify_soil_adc,
    parse_timestamp,
    reading_is_recent,
)

METHOD_VERSION = "observed_nursery_pattern_v1"
RECENT_WINDOW_SECONDS = 5 * 60
MIN_PATTERN_BATCHES = 3

# Optimum soil-temperature ranges and germination times are crop-level values.
# No variety-specific data is stored for the nursery's selected variety names.
REFERENCES = {
    "tomato": {
        "name": "Tomato", "days": [6, 12], "minimum_celsius": 10.0,
        "preferred_celsius": [18.3, 29.4], "maximum_celsius": 35.0,
        "temperature_source": "https://extension.usu.edu/yardandgarden/research/grow-your-own-transplants-at-home",
        "limits_source": "https://extension.oregonstate.edu/catalog/soil-temperature-conditions-vegetable-seed-germination",
        "days_source": "https://extension.usu.edu/yardandgarden/research/grow-your-own-transplants-at-home",
    },
    "eggplant": {
        "name": "Eggplant", "days": [6, 10], "minimum_celsius": 15.6,
        "preferred_celsius": [18.3, 29.4], "maximum_celsius": 35.0,
        "temperature_source": "https://extension.usu.edu/yardandgarden/research/grow-your-own-transplants-at-home",
        "limits_source": "https://extension.oregonstate.edu/catalog/soil-temperature-conditions-vegetable-seed-germination",
        "days_source": "https://extension.usu.edu/yardandgarden/research/grow-your-own-transplants-at-home",
    },
    "lettuce": {
        "name": "Lettuce", "days": [6, 8], "minimum_celsius": 1.7,
        "preferred_celsius": [10.0, 18.3], "maximum_celsius": 26.7,
        "temperature_source": "https://extension.usu.edu/yardandgarden/research/grow-your-own-transplants-at-home",
        "limits_source": "https://extension.usu.edu/yardandgarden/research/lettuce-in-your-garden",
        "days_source": "https://extension.usu.edu/yardandgarden/research/grow-your-own-transplants-at-home",
    },
    "pechay": {
        "name": "Pechay", "days": [4, 8], "minimum_celsius": 10.0,
        "preferred_celsius": [15.0, 25.0], "maximum_celsius": 26.7,
        "temperature_source": "https://csi-ics.ca/sites/default/files/MP_2020%20Edition_English_compressed%20%282%29.pdf",
        "limits_source": "https://s3.amazonaws.com/assets.cce.cornell.edu/attachments/22749/Bok-choy.pdf?1493928220=",
        "days_source": "https://extension.unr.edu/publication.aspx?PubID=3904",
    },
}

MOISTURE_SOURCE = "https://extension.usu.edu/yardandgarden/research/grow-your-own-transplants-at-home"
SOIL_LABELS = {"wet": "WET", "moderate": "MODERATELY MOIST", "moderately_moist": "MODERATELY MOIST", "dry": "DRY"}


def germination_reference_list() -> dict:
    """Public crop-level references so staff can see the expected windows before estimating."""
    return {
        "method_version": METHOD_VERSION,
        "note": "These are crop-level reference windows, not variety-specific guarantees. Calendar dates require a fresh device observation and are still estimates.",
        "items": [
            {
                "crop_name": item["name"],
                "duration_min_days": item["days"][0],
                "duration_max_days": item["days"][1],
                "preferred_soil_temperature_celsius": item["preferred_celsius"],
                "broader_soil_temperature_celsius": [item["minimum_celsius"], item["maximum_celsius"]],
                "temperature_source": item["temperature_source"],
                "germination_days_source": item["days_source"],
                "delay_guidance": "Temperature outside the preferred range or seed medium that is too dry or waterlogged can make conditions less suitable. The nursery's air sensor is only a proxy for seed-medium temperature, and its fixed soil ADC band is not a moisture calibration.",
            }
            for item in REFERENCES.values()
        ],
    }


def _finite_number(value, minimum: float, maximum: float) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number < minimum or number > maximum:
        return None
    return number


def _reference_for_crop(crop_name: str) -> dict | None:
    key = crop_name.strip().casefold()
    return REFERENCES.get(key)


def _recent_environment(
    db: sqlite3.Connection,
    device_id: str,
    current: dict,
    now,
    monitoring_area: str | None = None,
) -> tuple[list[dict], float | None, float | None]:
    cutoff = now - timedelta(seconds=RECENT_WINDOW_SECONDS)
    sql = (
        "SELECT reading_id,observed_at,observed_at_source,temperature,humidity FROM sensor_readings "
        "WHERE device_id=? AND observed_at_source='device' "
        "AND julianday(observed_at)>=julianday(?) AND julianday(observed_at)<=julianday(?)"
    )
    params: list[object] = [
        device_id,
        cutoff.isoformat(timespec="seconds").replace("+00:00", "Z"),
        now.isoformat(timespec="seconds").replace("+00:00", "Z"),
    ]
    if monitoring_area:
        sql += " AND lower(trim(monitoring_area))=lower(trim(?))"
        params.append(monitoring_area)
    sql += " ORDER BY observed_at DESC,reading_id DESC"
    rows = db.execute(sql, params).fetchall()
    readings = []
    for row in rows:
        item = dict(row)
        observed = parse_timestamp(item.get("observed_at"))
        if not observed or item.get("observed_at_source") != "device":
            continue
        age = (now - observed).total_seconds()
        if age < -60 or age > RECENT_WINDOW_SECONDS:
            continue
        temp = _finite_number(item.get("temperature"), -40, 80)
        humidity = _finite_number(item.get("humidity"), 0, 100)
        if temp is None and humidity is None:
            continue
        readings.append({**item, "temperature": temp, "humidity": humidity})
    temps = [item["temperature"] for item in readings if item["temperature"] is not None]
    humidities = [item["humidity"] for item in readings if item["humidity"] is not None]
    if not any(item.get("reading_id") == current.get("reading_id") for item in readings):
        return [], None, None
    return readings, mean(temps) if temps else None, mean(humidities) if humidities else None


def _temperature_result(
    reference: dict | None,
    current: float,
    evaluation: float,
    requirement: dict | None,
) -> dict:
    if requirement:
        preferred_low = requirement.get("preferred_minimum_celsius")
        preferred_high = requirement.get("preferred_maximum_celsius")
        absolute_low = requirement.get("minimum_celsius")
        absolute_high = requirement.get("maximum_celsius")
        if absolute_low is None:
            absolute_low = preferred_low
        if absolute_high is None:
            absolute_high = preferred_high
        if preferred_low is None:
            preferred_low = absolute_low
        if preferred_high is None:
            preferred_high = absolute_high
        low, high = preferred_low, preferred_high
        basis = "crop profile"
        source = None
    elif reference:
        low, high = reference["preferred_celsius"]
        absolute_low, absolute_high = reference["minimum_celsius"], reference["maximum_celsius"]
        basis = "published crop reference"
        source = reference["temperature_source"]
    else:
        return {
            "status": "NOT CONFIGURED",
            "current_air_celsius": round(current, 1),
            "evaluation_air_average_celsius": round(evaluation, 1),
            "preferred_soil_temperature_celsius": None,
            "broader_soil_temperature_celsius": None,
            "explanation": "Add temperature ranges to this crop profile or use a crop with a published reference.",
            "score_points": 0,
            "score_maximum": 0,
            "sensor_limit": "The DHT11 measures air temperature, not seed-medium temperature.",
            "basis": "not configured",
        }

    if evaluation < absolute_low:
        status = "BELOW RANGE"
        detail = f"Recent air temperature is below this {basis}'s acceptable minimum."
        points = 0
    elif evaluation > absolute_high:
        status = "ABOVE RANGE"
        detail = f"Recent air temperature is above this {basis}'s acceptable maximum."
        points = 0
    elif evaluation < low:
        status = "BELOW OPTIMUM"
        detail = f"Recent air temperature is below this {basis}'s preferred range but inside its acceptable range."
        points = 25
    elif evaluation > high:
        status = "ABOVE OPTIMUM"
        detail = f"Recent air temperature is above this {basis}'s preferred range but inside its acceptable range."
        points = 25
    else:
        status = "SUITABLE"
        detail = f"Recent air temperature is inside this {basis}'s preferred temperature range."
        points = 50
    return {
        "status": status,
        "current_air_celsius": round(current, 1),
        "evaluation_air_average_celsius": round(evaluation, 1),
        "preferred_soil_temperature_celsius": [low, high],
        "broader_soil_temperature_celsius": [absolute_low, absolute_high],
        "explanation": detail,
        "score_points": points,
        "score_maximum": 50,
        "sensor_limit": "The DHT11 measures air temperature; the cited crop values are soil-temperature references.",
        "basis": basis,
        "reference": source,
    }


def _humidity_result(current: float, evaluation: float, requirement: dict | None) -> dict:
    if requirement:
        low = requirement["minimum_percent"]
        high = requirement["maximum_percent"]
        required = bool(requirement.get("required", False))
        within_range = low <= evaluation <= high
        status = "SUITABLE" if within_range else "OUTSIDE RANGE"
        if required:
            return {
                "status": status,
                "current_relative_humidity_percent": round(current, 1),
                "evaluation_average_percent": round(evaluation, 1),
                "configured_range_percent": [low, high],
                "explanation": "Recent humidity is inside this crop's required range." if within_range else "Recent humidity is outside this crop's required range.",
                "score_points": 50 if within_range else 0,
                "score_maximum": 50,
                "basis": "crop profile",
            }
        return {
            "status": "INFORMATIONAL" if within_range else "OUTSIDE OPTIONAL RANGE",
            "current_relative_humidity_percent": round(current, 1),
            "evaluation_average_percent": round(evaluation, 1),
            "configured_range_percent": [low, high],
            "explanation": "Humidity is inside this crop's optional reference range." if within_range else "Humidity is outside this crop's optional reference range; it does not affect the score.",
            "score_points": 0,
            "score_maximum": 0,
            "basis": "crop profile",
        }

    return {
        "status": "INFORMATIONAL",
        "current_relative_humidity_percent": round(current, 1),
        "evaluation_average_percent": round(evaluation, 1),
        "explanation": "Ambient relative humidity is shown for context but is not scored: it does not measure humidity around the seed and no common validated crop-specific range is configured.",
        "score_points": 0,
        "score_maximum": 0,
        "basis": "context only",
    }


def _soil_result(state: str, raw: int, percent: float | None, requirement: dict | None) -> dict:
    state = "moderate" if state in {"normal", "moderately_moist"} else state
    percentage_fields = {
        "calibrated_soil_moisture_percent": round(percent, 1) if percent is not None else None,
        "soil_moisture_percent": round(percent, 1) if percent is not None else None,
        "moisture_percent_basis": "fixed three-point reference interpolation" if percent is not None else "unavailable; no valid ADC reading",
    }
    if requirement:
        label = SOIL_LABELS[state]
        preferred = str(requirement.get("preferred_condition", "ANY")).upper()
        if preferred == "MODERATE":
            preferred = "MODERATELY MOIST"
        matches = preferred == "ANY" or preferred == label
        return {
            "status": "SUITABLE" if matches else "OUTSIDE PREFERENCE",
            "soil_raw": raw,
            "fixed_band_classification": label,
            "preferred_condition": preferred,
            **percentage_fields,
            "explanation": "Soil condition matches this crop's configured preference." if matches else f"Soil condition is {label}; this crop's configured preference is {preferred}.",
            "score_points": 50 if matches else 0,
            "score_maximum": 50,
            "basis": "crop profile",
            "reference": None,
        }

    if state == "moderate":
        status, explanation, points = "SUITABLE", "The calibrated soil category is MODERATELY MOIST, consistent with keeping seed medium damp without waterlogging; the percentage is relative to the supplied references.", 50
    elif state == "wet":
        status, explanation, points = "TOO WET", "The calibrated soil category is WET. Check drainage; the percentage is relative to the supplied references.", 25
    else:
        status, explanation, points = "TOO DRY", "The calibrated soil category is DRY; seeds need consistently damp medium to germinate. The percentage is relative to the supplied references.", 0
    return {
        "status": status,
        "soil_raw": raw,
        "fixed_band_classification": SOIL_LABELS[state],
        **percentage_fields,
        "explanation": explanation,
        "score_points": points,
        "score_maximum": 50,
        "basis": "general moisture guidance",
        "reference": MOISTURE_SOURCE,
    }


def _soil_pattern_label(value: object) -> str | None:
    label = str(value or "").strip().lower().replace(" ", "_")
    if label in {"normal", "moderate", "moderately_moist"}:
        return "moderately_moist"
    return label if label in {"wet", "dry"} else None


def _environment_pattern(
    db: sqlite3.Connection,
    device_id: str,
    monitoring_area: str,
    start_date: str,
    end_date: str,
    batch_id: int | None = None,
) -> dict:
    """Summarize real saved sensor/growth observations over one batch's life."""
    if monitoring_area:
        end_exclusive = (date.fromisoformat(end_date) + timedelta(days=1)).isoformat() + "T00:00:00"
        telemetry_rows = db.execute(
            """SELECT temperature,humidity,soil_raw,soil_sensor_status
                 FROM sensor_readings
                WHERE device_id=? AND monitoring_area=? AND observed_at_source='device'
                  AND soil_sensor_status='valid' AND soil_raw BETWEEN 0 AND 4095 AND observed_at>=? AND observed_at<?""",
            (device_id, monitoring_area, start_date + "T00:00:00", end_exclusive),
        ).fetchall()
        if telemetry_rows:
            counts = {"moderate": 0, "wet": 0, "dry": 0}
            temperatures = []
            humidities = []
            for telemetry in telemetry_rows:
                category = classify_soil_adc(telemetry["soil_raw"], telemetry["soil_sensor_status"])
                if category in counts:
                    counts[category] += 1
                temperature = _finite_number(telemetry["temperature"], -40, 80)
                humidity = _finite_number(telemetry["humidity"], 0, 100)
                if temperature is not None:
                    temperatures.append(temperature)
                if humidity is not None:
                    humidities.append(humidity)
            valid_states = {key: count for key, count in counts.items() if count}
            pattern = {
                "temperature": mean(temperatures) if temperatures else None,
                "humidity": mean(humidities) if humidities else None,
                "soil_state": max(valid_states, key=valid_states.get) if valid_states else None,
                "sample_count": len(telemetry_rows),
                "source": "saved ESP32 telemetry",
            }
            if any(pattern.get(key) is not None for key in ("temperature", "humidity", "soil_state")):
                return pattern

    if batch_id is None:
        return {"temperature": None, "humidity": None, "soil_state": None, "sample_count": 0, "source": "no recorded conditions"}
    rows = db.execute(
        """SELECT temperature,air_humidity,soil_state FROM growth_records
            WHERE batch_id=? AND data_status='REAL_SENSOR_AND_OBSERVATION_DATA'
              AND observation_date>=? AND observation_date<=?
            ORDER BY observation_date""",
        (batch_id, start_date, end_date),
    ).fetchall()
    temperatures = [value for row in rows if (value := _finite_number(row["temperature"], -40, 80)) is not None]
    humidities = [value for row in rows if (value := _finite_number(row["air_humidity"], 0, 100)) is not None]
    state_counts: dict[str, int] = {}
    for row in rows:
        state = _soil_pattern_label(row["soil_state"])
        if state:
            state_counts[state] = state_counts.get(state, 0) + 1
    return {
        "temperature": sum(temperatures) / len(temperatures) if temperatures else None,
        "humidity": sum(humidities) / len(humidities) if humidities else None,
        "soil_state": max(state_counts, key=state_counts.get) if state_counts else None,
        "sample_count": len(rows),
        "source": "recorded growth observations",
    }


def _pattern_quantile(values: list[int], fraction: float) -> int:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    portion = position - lower
    return max(1, round(ordered[lower] * (1 - portion) + ordered[upper] * portion))


def _observed_germination_pattern(
    db: sqlite3.Connection,
    device_id: str,
    crop_id: int,
    variety: str,
    current_batch: dict | None,
    current_environment: dict,
    current_soil_state: str,
) -> dict | None:
    """Match current real conditions to completed batches with actual emergence dates."""
    sql = """SELECT b.batch_id,b.seed_variety,b.planting_date,b.monitoring_area,
                    o.actual_first_germination_date AS germination_date
               FROM seedling_batches b JOIN batch_germination_outcomes o USING(batch_id)
              WHERE b.crop_id=? AND b.dataset_mode='production' AND o.verification_status='verified'
                AND EXISTS (SELECT 1 FROM growth_records g WHERE g.batch_id=b.batch_id
                            AND g.data_status='REAL_SENSOR_AND_OBSERVATION_DATA')"""
    params: list[object] = [crop_id]
    if current_batch and current_batch.get("batch_id") is not None:
        sql += " AND b.batch_id<>?"
        params.append(current_batch["batch_id"])
    sql += " GROUP BY b.batch_id,b.seed_variety,b.planting_date,b.monitoring_area"
    rows = db.execute(sql, params).fetchall()
    samples = []
    for row in rows:
        try:
            planted = date.fromisoformat(row["planting_date"])
            germinated = date.fromisoformat(row["germination_date"])
        except (TypeError, ValueError):
            continue
        duration = (germinated - planted).days
        if not 1 <= duration <= 365:
            continue
        environment = _environment_pattern(
            db,
            device_id,
            str(row["monitoring_area"] or "").strip(),
            planted.isoformat(),
            germinated.isoformat(),
            int(row["batch_id"]),
        )
        if not any(environment.get(key) is not None for key in ("temperature", "humidity", "soil_state")):
            continue
        samples.append({
            "variety": str(row["seed_variety"] or "").strip(),
            "days": duration,
            "environment": environment,
        })

    if len(samples) < MIN_PATTERN_BATCHES:
        return None
    variety_samples = [sample for sample in samples if sample["variety"].casefold() == variety.strip().casefold()]
    if len(variety_samples) >= MIN_PATTERN_BATCHES:
        pool = variety_samples
        variety_basis = "same crop and variety"
    else:
        pool = samples
        variety_basis = "same crop; fewer than three completed batches for this variety"

    current = {
        "temperature": current_environment.get("temperature"),
        "humidity": current_environment.get("humidity"),
        "soil_state": _soil_pattern_label(current_soil_state),
    }
    if current.get("temperature") is None:
        current["temperature"] = current_environment.get("recent_temperature")
    if current.get("humidity") is None:
        current["humidity"] = current_environment.get("recent_humidity")

    def similarity(sample: dict) -> float:
        historical = sample["environment"]
        distances = []
        if current["temperature"] is not None and historical.get("temperature") is not None:
            distances.append(abs(current["temperature"] - historical["temperature"]) / 5.0)
        if current["humidity"] is not None and historical.get("humidity") is not None:
            distances.append(abs(current["humidity"] - historical["humidity"]) / 20.0)
        if current["soil_state"] and historical.get("soil_state"):
            distances.append(0.0 if current["soil_state"] == historical["soil_state"] else 1.0)
        return sum(distances) / len(distances) if distances else float("inf")

    ranked = sorted(((similarity(sample), sample) for sample in pool), key=lambda item: item[0])
    ranked = [item for item in ranked if math.isfinite(item[0])]
    if len(ranked) < MIN_PATTERN_BATCHES:
        return None
    nearest = ranked[:min(5, len(ranked))]
    weighted_days = sorted(
        (sample["days"], 1.0 / (1.0 + distance))
        for distance, sample in nearest
    )
    halfway = sum(weight for _, weight in weighted_days) / 2
    elapsed = 0.0
    predicted_days = weighted_days[-1][0]
    for days, weight in weighted_days:
        elapsed += weight
        if elapsed >= halfway:
            predicted_days = days
            break
    matched_days = [sample["days"] for _, sample in nearest]
    return {
        "duration_min_days": _pattern_quantile(matched_days, 0.25),
        "duration_max_days": _pattern_quantile(matched_days, 0.75),
        "predicted_days": predicted_days,
        "sample_count": len(pool),
        "matched_count": len(nearest),
        "variety_basis": variety_basis,
        "environment_basis": "temperature, humidity, and soil condition where recorded",
    }


def decode_estimate(row: dict) -> dict:
    result = dict(row)
    for column, key in (
        ("temperature_assessment", "temperature_assessment"),
        ("humidity_assessment", "humidity_assessment"),
        ("soil_assessment", "soil_assessment"),
        ("limitations_json", "limitations"),
        ("recommendations_json", "recommendations"),
        ("source_snapshot_json", "sources"),
    ):
        try:
            result[key] = json.loads(result.pop(column))
        except (TypeError, json.JSONDecodeError):
            result[key] = [] if key in {"limitations", "recommendations"} else {}
    result["estimated_germination_period_days"] = [result["duration_min_days"], result["duration_max_days"]]
    result["estimated_date_range"] = [result["estimated_date_start"], result["estimated_date_end"]]
    result["progress"] = {
        "status": "unobserved",
        "message": "Environmental sensors cannot measure seed emergence. Record an actual observation in Growth records to track germination progress.",
    }
    result["model_version"] = result["method_version"]
    return result


def estimate_and_store(
    db: sqlite3.Connection,
    crop: dict,
    variety: str,
    batch: dict | None = None,
) -> dict:
    """Validate the configured live reading, assess it, and save a snapshot."""
    reference = _reference_for_crop(crop["crop_name"])
    profile_row = db.execute(
        "SELECT requirements_json,source_note FROM plant_germination_requirements WHERE plant_id=?",
        (crop["crop_id"],),
    ).fetchone()
    profile = {}
    profile_source = ""
    if profile_row:
        try:
            decoded = json.loads(profile_row["requirements_json"])
            profile = decoded if isinstance(decoded, dict) else {}
        except (TypeError, json.JSONDecodeError):
            profile = {}
        profile_source = profile_row["source_note"] or ""

    temperature_requirement = profile.get("temperature") if isinstance(profile.get("temperature"), dict) else None
    humidity_requirement = profile.get("humidity") if isinstance(profile.get("humidity"), dict) else None
    soil_requirement = profile.get("soil_moisture") if isinstance(profile.get("soil_moisture"), dict) else None
    cfg = get_settings(db)
    device_id = (cfg.get("device_id") or "").strip()
    if not device_id:
        raise HTTPException(409, "No ESP32 device is configured for this nursery.")

    monitoring_area = str(batch.get("monitoring_area") or "").strip() if batch else ""
    assigned_area = str(cfg.get("monitoring_area") or "").strip()
    if monitoring_area and assigned_area.casefold() != monitoring_area.casefold():
        raise HTTPException(409, "The ESP32 monitoring area does not match the selected batch. Assign the device to the batch area before estimating.")
    reading_sql = "SELECT * FROM sensor_readings WHERE device_id=?"
    reading_params: list[object] = [device_id]
    if monitoring_area:
        reading_sql += " AND lower(trim(monitoring_area))=lower(trim(?))"
        reading_params.append(monitoring_area)
    reading_sql += " ORDER BY received_at DESC,reading_id DESC LIMIT 1"
    row = db.execute(reading_sql, reading_params).fetchone()
    if not row:
        raise HTTPException(409, "No telemetry is available from the configured ESP32; a live estimate cannot be generated.")
    reading = dict(row)
    if not reading_is_recent(reading, cfg):
        raise HTTPException(409, "The ESP32 is offline or its latest device-timestamped telemetry is stale. Send a fresh reading before estimating.")

    temperature = _finite_number(reading.get("temperature"), -40, 80)
    humidity = _finite_number(reading.get("humidity"), 0, 100)
    raw = reading.get("soil_raw")
    if temperature is None:
        raise HTTPException(422, "The latest ESP32 reading has missing or invalid temperature; no live estimate was saved.")
    if humidity is None:
        raise HTTPException(422, "The latest ESP32 reading has missing or invalid humidity; no live estimate was saved.")
    if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= 4095:
        raise HTTPException(422, "The latest ESP32 reading has missing or invalid soil ADC (expected 0–4095); no live estimate was saved.")
    if reading.get("soil_sensor_status") != "valid":
        raise HTTPException(422, "The latest soil sensor is not marked valid; no live estimate was saved.")

    canonical_variety = None
    supported_value = crop.get("supported_varieties") or []
    try:
        supported = json.loads(supported_value) if isinstance(supported_value, str) else supported_value
    except (TypeError, json.JSONDecodeError):
        supported = []
    candidates = supported if isinstance(supported, list) else []
    candidates.extend(item[0] for item in db.execute(
        "SELECT DISTINCT seed_variety FROM seedling_batches WHERE crop_id=? AND trim(seed_variety)!='' ORDER BY seed_variety COLLATE NOCASE",
        (crop["crop_id"],),
    ).fetchall())
    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip().casefold() == variety.strip().casefold():
            canonical_variety = candidate.strip()
            break
    if not canonical_variety:
        available = sorted({item.strip() for item in candidates if isinstance(item, str) and item.strip()}, key=str.casefold)
        detail = "The selected variety is not registered for this crop."
        if available:
            detail += " Registered varieties: " + ", ".join(available) + "."
        else:
            detail += " Add it to the crop catalogue or an existing seedling batch first."
        raise HTTPException(422, detail)

    now = parse_timestamp(utc_now())
    recent, evaluation_temp, evaluation_humidity = _recent_environment(
        db, device_id, reading, now, monitoring_area or None
    )
    if not recent or evaluation_temp is None or evaluation_humidity is None:
        raise HTTPException(409, "Valid device-timestamped temperature and humidity readings from the last five minutes are required before estimating.")
    soil_state = classify_soil_adc(raw, reading.get("soil_sensor_status"))
    if soil_state == "unknown":
        raise HTTPException(422, "The latest soil ADC could not be classified; no live estimate was saved.")
    soil_percent = calculate_soil_moisture_percentage(raw)
    temperature_assessment = _temperature_result(reference, temperature, evaluation_temp, temperature_requirement)
    humidity_assessment = _humidity_result(humidity, evaluation_humidity, humidity_requirement)
    soil_assessment = _soil_result(soil_state, raw, soil_percent, soil_requirement)
    scored_factors = [temperature_assessment, soil_assessment]
    if humidity_requirement and humidity_requirement.get("required", False):
        scored_factors.append(humidity_assessment)
    score_maximum = sum(item["score_maximum"] for item in scored_factors)
    score_points = sum(item["score_points"] for item in scored_factors)
    score = round(score_points * 100 / score_maximum) if score_maximum else 0
    category = "INSUFFICIENT DATA" if not score_maximum else "FAVORABLE" if score >= 80 else "MODERATE" if score >= 40 else "LIMITED"

    observed = parse_timestamp(reading["observed_at"])
    if observed is None:
        raise HTTPException(422, "The latest ESP32 observation timestamp is invalid; no estimate was saved.")
    if batch and batch.get("planting_date"):
        try:
            period_start = date.fromisoformat(batch["planting_date"])
        except (TypeError, ValueError):
            raise HTTPException(422, "The selected batch has an invalid planting date; no estimate was saved.")
        date_basis = "batch planting date"
    else:
        period_start = observed.date()
        date_basis = "latest sensor reading"

    current_pattern_environment = {
        "temperature": None,
        "humidity": None,
        "recent_temperature": evaluation_temp,
        "recent_humidity": evaluation_humidity,
    }
    if batch and period_start <= observed.date():
        current_pattern_environment.update(_environment_pattern(
            db,
            device_id,
            monitoring_area,
            period_start.isoformat(),
            observed.date().isoformat(),
            int(batch["batch_id"]),
        ))
        current_pattern_environment["recent_temperature"] = evaluation_temp
        current_pattern_environment["recent_humidity"] = evaluation_humidity
    pattern = _observed_germination_pattern(
        db, device_id, crop["crop_id"], canonical_variety, batch, current_pattern_environment, soil_state
    ) if batch else None
    if pattern:
        day_min, day_max = pattern["duration_min_days"], pattern["duration_max_days"]
        predicted_days = pattern["predicted_days"]
        germination_days_basis = "observed nursery pattern"
    else:
        raise HTTPException(
            409,
            "No timing estimate was created. A real nursery pattern needs at least three completed batches of this crop with actual germination dates and comparable recorded environmental conditions. Custom and published day ranges remain references; they are not used as predictions.",
        )

    start_date = (period_start + timedelta(days=day_min)).isoformat()
    end_date = (period_start + timedelta(days=day_max)).isoformat()
    limitations = [
        "This is an environment-based estimate, not confirmation that a seed has germinated.",
        "Environmental assessment uses arithmetic averages of valid device-timestamped readings from the latest five-minute window.",
        "The DHT11 reports air temperature; it does not measure seed-medium temperature.",
        "Configured crop requirements take priority; published crop references are used only for fields not configured in the crop profile.",
        f"Timing uses real germination dates from {pattern['matched_count']} similar completed nursery batches. This local pattern is an estimate, not a validated biological model.",
        (
            "Soil moisture percentage is interpolated from the fixed 4095, 1820, and 1286 ADC references. It is relative to those references, not laboratory-measured volumetric water content."
            if soil_percent is not None
            else "No soil moisture percentage is reported because the ADC reading is unavailable or invalid. The displayed soil category comes from the calibrated moisture thresholds."
        ),
        (
            "The date range starts from the selected batch's planting date."
            if batch else "The calendar range is projected from the latest reading because no batch planting date was supplied."
        ),
    ]
    if pattern and pattern["variety_basis"] != "same crop and variety":
        limitations.append("Fewer than three completed batches were available for this exact variety, so the pattern uses other varieties of the same crop.")
    if not (humidity_requirement and humidity_requirement.get("required", False)):
        limitations.append("Ambient humidity is shown for context and is not included in the score unless marked required in the crop profile.")
    recommendations = []
    if temperature_assessment["score_points"] < 50:
        recommendations.append("Check seed-tray or medium temperature against the configured crop range; the air sensor is only a proxy.")
    if humidity_requirement and humidity_requirement.get("required", False) and humidity_assessment["score_points"] < 50:
        recommendations.append("Adjust humidity toward the required range saved for this crop.")
    if soil_requirement and soil_assessment["score_points"] < 50:
        recommendations.append("Adjust the seed medium toward this crop's configured soil preference.")
    elif not soil_requirement and soil_state == "wet":
        recommendations.append("Check drainage and let excess water drain while keeping the seed medium damp.")
    elif not soil_requirement and soil_state == "dry":
        recommendations.append("Moisten the seed medium evenly and keep it damp without waterlogging.")
    if not recommendations:
        recommendations.append("Continue monitoring the live conditions and check the seeds directly during the configured germination period.")
    recommendations.append("Record actual emergence in Growth records; the environmental sensors cannot measure germination progress.")

    created_at = utc_now()
    custom_environment = bool(temperature_requirement or humidity_requirement or soil_requirement)
    reference_fallback_used = bool(reference and not temperature_requirement)
    if custom_environment and reference_fallback_used:
        assessment_basis = "crop profile with published reference fallbacks"
    elif custom_environment:
        assessment_basis = "crop profile"
    elif reference:
        assessment_basis = "published crop reference"
    else:
        assessment_basis = "not configured"
    sources = {
        "crop_reference_name": reference["name"] if reference else crop["crop_name"],
        "variety_reference_note": "No variety-specific profile is stored; crop-level requirements are used.",
        "assessment_basis": assessment_basis,
        "germination_days_basis": germination_days_basis,
        "germination_days": "",
        "predicted_days": predicted_days,
        "pattern_sample_count": pattern["sample_count"],
        "pattern_matched_count": pattern["matched_count"],
        "pattern_variety_basis": pattern["variety_basis"],
        "pattern_environment_basis": pattern["environment_basis"],
        "temperature_sample_count": sum(item.get("temperature") is not None for item in recent),
        "humidity_sample_count": sum(item.get("humidity") is not None for item in recent),
        "temperature_range": reference["temperature_source"] if reference and not temperature_requirement else "",
        "broader_temperature_limits": reference["limits_source"] if reference and not temperature_requirement else "",
        "moisture_guidance": MOISTURE_SOURCE,
        "calibrated_soil_percent_basis": "fixed three-point reference interpolation" if soil_percent is not None else "unavailable",
        "soil_calibration_note": "4095 ADC = 0%, 1820 ADC = 50%, and 1286 ADC = 100%; percentages are relative to these references.",
        "profile_source_note": profile_source,
        "batch_id": batch.get("batch_id") if batch else None,
        "seed_id": batch.get("seed_id") if batch else None,
        "monitoring_area": monitoring_area or None,
        "date_basis": date_basis,
        "method": METHOD_VERSION,
    }
    db.execute(
        """INSERT INTO germination_estimates(
            crop_id,crop_name,variety,device_id,reading_id,observed_at,temperature_celsius,humidity_percent,
            evaluation_temperature_celsius,evaluation_humidity_percent,soil_raw,soil_state,normalized_soil_percent,calibrated_soil_percent,
            recent_sample_count,duration_min_days,duration_max_days,estimated_date_start,estimated_date_end,
            suitability_score,suitability_category,temperature_assessment,humidity_assessment,soil_assessment,
            limitations_json,recommendations_json,source_snapshot_json,method_version,created_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            crop["crop_id"], crop["crop_name"], canonical_variety, device_id, reading["reading_id"],
            reading["observed_at"], temperature, humidity, evaluation_temp, evaluation_humidity,
            raw, soil_state, None, soil_percent, len(recent), day_min, day_max, start_date, end_date,
            score, category, json.dumps(temperature_assessment), json.dumps(humidity_assessment),
            json.dumps(soil_assessment), json.dumps(limitations), json.dumps(recommendations),
            json.dumps(sources), METHOD_VERSION, created_at,
        ),
    )
    estimate = dict(db.execute("SELECT * FROM germination_estimates WHERE estimate_id=last_insert_rowid()").fetchone())
    return decode_estimate(estimate)
