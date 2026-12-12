from __future__ import annotations

import json
import logging
import math
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from zoneinfo import ZoneInfo

from ..config import settings
from ..db import connection, get_settings, utc_now
from .sensors import classify_soil_adc, parse_timestamp, reading_is_recent

MODEL_VERSION = "1.1.0"
DATASET_STATUS = "COLAB_RESEARCH_UNVERIFIED"
FEATURES = ["elapsed_days_from_dates", "temperature", "air_humidity", "soil_moisture", "seed_type", "variety"]
PREDICTION_TARGET = "days_to_germinate"
SUPPORTED_CROPS = {"Tomato", "Eggplant", "Lettuce", "Pechay"}
RECENT_WINDOW_SECONDS = 5 * 60
MIN_TRAINING_BATCHES_PER_CROP = 5
COLLECTION_BATCHES_PER_CROP = 200
logger = logging.getLogger(__name__)


def user_model_status() -> dict:
    """Return plain-language availability for the ordinary application UI."""
    status = model_status()
    available = bool(status.get("available"))
    return {
        "available": available,
        "status": "available" if available else "unavailable",
        "message": "Prediction Available" if available else "The germination prediction model is unavailable.",
        "algorithm": "Random Forest",
        "model_version": status.get("model_version"),
        "supported_crops": status.get("supported_crops", []),
        "prediction_target": "germination_timing_and_expected_germination_share" if available else None,
        # The classifier estimates germination probability. The UI can express
        # this as an expected share/count when a batch size is recorded.
        "predicted_germination_count_available": available,
        "estimated_germination_percentage_available": available,
    }


def model_status() -> dict:
    """Expose the trained RF as an experimental model, never as production-validated AI."""
    from .dual_random_forest import dual_rf_status

    dual_status = dual_rf_status()
    artifacts_ready = bool(dual_status.get("available"))
    enabled = bool(settings.ai_enabled and artifacts_ready)
    if not settings.ai_enabled:
        current_status = "disabled"
        message = "The germination prediction model is disabled. Enable it and restart the backend."
    elif not artifacts_ready:
        current_status = "artifacts_unavailable"
        message = "The trained germination model is unavailable or does not match its training data."
    else:
        current_status = "active_experimental"
        message = "Prediction Available"

    status = {
        "available": enabled,
        "status": current_status,
        "model_loaded": artifacts_ready,
        "model_file": "random_forest_days_to_germination.joblib" if artifacts_ready else None,
        "count_model_file": dual_status.get("artifacts", {}).get("germination_count", {}).get("filename") if artifacts_ready else None,
        "status_model_file": dual_status.get("artifacts", {}).get("germination_status", {}).get("filename") if artifacts_ready else None,
        "algorithm": "Random Forest Regression",
        "supported_crops": sorted(SUPPORTED_CROPS),
        "input_features": ["elapsed_days_from_dates", "temperature", "air_humidity", "soil_moisture", "seed_type", "variety"],
        "expected_input_features": ["elapsed_days_from_dates", "temperature", "air_humidity", "soil_moisture", "seed_type", "variety"],
        "prediction_target": "days_to_germinate" if artifacts_ready else None,
        "expected_prediction_target": "days_to_germinate",
        "dataset_status": "COLAB_RESEARCH_UNVERIFIED",
        "training_provenance_status": dual_status.get("training_data_provenance"),
        "training_data_provenance": dual_status.get("training_data_provenance"),
        "count_training_dataset": dual_status.get("count_training_dataset"),
        "status_training_dataset": dual_status.get("status_training_dataset"),
        "artifacts": dual_status.get("artifacts"),
        "metrics": dual_status.get("metrics"),
        "dataset": dual_status.get("dataset"),
        "training_dataset": dual_status.get("training_dataset"),
        "model_version": MODEL_VERSION if artifacts_ready else None,
        "timing_model_version": dual_status.get("artifacts", {}).get("germination_timing", {}).get("model_version"),
        "count_model_version": dual_status.get("artifacts", {}).get("germination_count", {}).get("model_version"),
        "production_eligible": False,
        "real_world_validated": False,
        "limitations": dual_status.get("notice"),
        "warnings": dual_status.get("warnings", []),
        "message": message,
    }
    try:
        with connection() as db:
            from .datasets import production_training_data
            _, readiness = production_training_data(db)
        status["production_readiness"] = readiness
    except Exception as exc:
        logger.warning("Production model readiness could not be checked (%s)", type(exc).__name__)
    return status


def _bounded_number(value, low: float, high: float) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) and low <= number <= high else None
    except (TypeError, ValueError):
        return None


def _finite_number(value, low: float, high: float) -> bool:
    return _bounded_number(value, low, high) is not None


def _requirement(key: str, label: str, ready: bool, message: str) -> dict:
    return {"key": key, "label": label, "ready": bool(ready), "message": message}


def prediction_timing_fields(input_features: dict) -> dict:
    """Explain whether the model's total duration is still a future window."""
    try:
        total_days = int(input_features["predicted_total_days_to_germinate"])
        elapsed_days = int(input_features["days_since_planting"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return {
            "predicted_total_days_to_germinate": None,
            "days_since_planting": None,
            "timing_status": "unknown",
        }
    timing_status = (
        "upcoming" if total_days > elapsed_days
        else "due_today" if total_days == elapsed_days
        else "window_passed"
    )
    return {
        "predicted_total_days_to_germinate": total_days,
        "days_since_planting": elapsed_days,
        "timing_status": timing_status,
    }


def germination_extent_fields(predicted_count, seeds_planted) -> dict:
    """Convert the count model output to a batch count and percentage."""
    try:
        planted = int(seeds_planted)
        if planted <= 0:
            planted = None
    except (TypeError, ValueError, OverflowError):
        planted = None
    try:
        predicted_count = float(predicted_count)
        if not math.isfinite(predicted_count) or predicted_count < 0:
            predicted_count = None
    except (TypeError, ValueError):
        predicted_count = None

    capped = predicted_count is not None and planted is not None and predicted_count > planted
    expected_count = min(predicted_count, planted) if capped else predicted_count
    count = round(expected_count, 1) if expected_count is not None else None
    percentage = round(count * 100 / planted, 1) if count is not None and planted is not None else None
    return {
        "predicted_germination_count": count,
        "estimated_germination_percentage": percentage,
        "predicted_germination_count_available": count is not None,
        "estimated_germination_percentage_available": percentage is not None,
        "germination_estimate_basis": "germinated_count_random_forest" if count is not None else None,
        "germination_estimate_warning": "Model count exceeded the planted total and was limited to the batch size." if capped else None,
    }


def saved_prediction_extent_fields(input_features: dict, seeds_planted) -> dict:
    """Return count/percentage for a saved prediction, including older rows."""
    predicted_count = input_features.get("estimated_germinated_count")
    if predicted_count is None:
        try:
            from .dual_random_forest import predict_saved_count
            predicted_count = predict_saved_count(input_features).get("estimated_germinated_count")
        except (FileNotFoundError, ValueError, RuntimeError):
            predicted_count = None
    return germination_extent_fields(predicted_count, seeds_planted)


def _prediction_context(batch_id: int) -> dict:
    model = model_status()
    with connection() as db:
        batch_row = db.execute(
            "SELECT b.*, c.crop_name FROM seedling_batches b JOIN crops c USING(crop_id) WHERE batch_id=?",
            (batch_id,),
        ).fetchone()
        if not batch_row:
            raise LookupError("Seedling batch was not found.")
        batch = dict(batch_row)
        cfg = get_settings(db)
        outcome = db.execute(
            "SELECT actual_first_germination_date,verification_status "
            "FROM batch_germination_outcomes WHERE batch_id=?",
            (batch_id,),
        ).fetchone()
        verified_germination_date = (
            outcome["actual_first_germination_date"]
            if outcome and outcome["verification_status"] == "verified"
            else None
        )

        batch_area = (batch.get("monitoring_area") or "").strip()
        assigned_area = (cfg.get("monitoring_area") or "").strip()
        device_id = (cfg.get("device_id") or "").strip()
        area_matches = bool(batch_area and assigned_area and batch_area.casefold() == assigned_area.casefold())
        area_is_assigned = bool(device_id and assigned_area)

        reading = None
        if device_id and batch_area and area_matches:
            row = db.execute(
                "SELECT * FROM sensor_readings WHERE device_id=? AND lower(trim(monitoring_area))=lower(trim(?)) "
                "ORDER BY received_at DESC, reading_id DESC LIMIT 1",
                (device_id, batch_area),
            ).fetchone()
            reading = dict(row) if row else None

        recent = reading_is_recent(reading, cfg) if reading else False
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=RECENT_WINDOW_SECONDS)
        window_rows = []
        if device_id and batch_area and area_matches:
            rows = db.execute(
                "SELECT reading_id,observed_at,observed_at_source,temperature,humidity "
                "FROM sensor_readings WHERE device_id=? "
                "AND lower(trim(monitoring_area))=lower(trim(?)) AND observed_at_source='device' "
                "AND julianday(observed_at)>=julianday(?) AND julianday(observed_at)<=julianday(?) "
                "ORDER BY observed_at DESC,reading_id DESC",
                (
                    device_id, batch_area,
                    cutoff.isoformat(timespec="seconds").replace("+00:00", "Z"),
                    now.isoformat(timespec="seconds").replace("+00:00", "Z"),
                ),
            ).fetchall()
            for row in rows:
                item = dict(row)
                observed_item = parse_timestamp(item.get("observed_at"))
                age = (now - observed_item).total_seconds() if observed_item else None
                if age is None or age < -60 or age > RECENT_WINDOW_SECONDS:
                    continue
                window_rows.append(item)

        temperatures = [
            value for row in window_rows
            if (value := _bounded_number(row.get("temperature"), -40, 80)) is not None
        ]
        humidities = [
            value for row in window_rows
            if (value := _bounded_number(row.get("humidity"), 0, 100)) is not None
        ]
        temperature_average = mean(temperatures) if temperatures else None
        humidity_average = mean(humidities) if humidities else None
        temp_ok = recent and temperature_average is not None
        humidity_ok = recent and humidity_average is not None
        soil_state = classify_soil_adc(
            reading.get("soil_raw") if reading else None,
            reading.get("soil_sensor_status") if reading else "sensor_unavailable",
        ).replace("_", " ").upper()
        measured_soil_moisture = _bounded_number(reading.get("soil_moisture"), 0, 100) if reading else None
        if measured_soil_moisture is None and reading:
            from .sensors import calculate_soil_moisture_percentage
            measured_soil_moisture = calculate_soil_moisture_percentage(reading.get("soil_raw"))
        soil_ok = bool(
            recent
            and reading
            and reading.get("soil_sensor_status") == "valid"
            and _bounded_number(reading.get("soil_raw"), 0, 4095) is not None
            and _bounded_number(measured_soil_moisture, 0, 100) is not None
        )
        crop_supported = batch["crop_name"] in SUPPORTED_CROPS

        requirements = [
            _requirement("model", "AI model", model["available"], model["message"]),
            _requirement("supported_crop", "Supported crop", crop_supported, "Crop is covered by this model." if crop_supported else "This model is limited to Tomato, Eggplant, Lettuce, and Pechay."),
            _requirement("batch_active", "Active seedling batch", batch.get("status") == "active", "Batch is active." if batch.get("status") == "active" else "Select an active seedling batch."),
            _requirement("not_already_germinated", "No verified germination outcome", not verified_germination_date, "No verified first-germination date has been recorded." if not verified_germination_date else f"This batch already has a verified first-germination date ({verified_germination_date}); record the outcome instead of estimating."),
            _requirement("monitoring_area", "Batch monitoring area", bool(batch_area), "Batch area: " + batch_area if batch_area else "Batch has no monitoring area assigned."),
            _requirement("device_assigned", "ESP32 device assignment", area_is_assigned, f"{device_id} is assigned to {assigned_area}." if area_is_assigned else "No ESP32 device is assigned to a monitoring area."),
            _requirement("area_match", "Batch and ESP32 area match", area_matches, f"ESP32 {device_id} is assigned to {assigned_area}; batch belongs to {batch_area}." if not area_matches else f"ESP32 {device_id} and batch are assigned to {assigned_area}."),
            _requirement("recent_reading", "Recent timestamped ESP32 reading", recent, "A fresh device-timestamped reading is available." if recent else "No recent timestamped reading is available from the assigned ESP32 in this area."),
            _requirement("environment_window", "Five-minute sensor window", bool(window_rows), f"{len(window_rows)} validly timestamped readings were found in the last five minutes." if window_rows else "No device-timestamped readings were found in the last five minutes."),
        ]

        requirements.extend([
            _requirement("temperature", "Temperature", temp_ok, f"Five-minute average from {len(temperatures)} valid readings." if temp_ok else "No valid temperature readings are available in the last five minutes."),
            _requirement("humidity", "Humidity", humidity_ok, f"Five-minute average from {len(humidities)} valid readings." if humidity_ok else "No valid humidity readings are available in the last five minutes."),
        ])

        requirements.append(_requirement(
            "soil_moisture",
            "Soil moisture reading",
            soil_ok,
            "A current valid soil-moisture value is available." if soil_ok else "A current valid soil-moisture value is required by the germination model.",
        ))

        observed = parse_timestamp(reading.get("observed_at")) if reading else None
        observed_at = observed.isoformat(timespec="seconds").replace("+00:00", "Z") if observed else None
        try:
            planting_date = date.fromisoformat(str(batch.get("planting_date") or ""))
            observed_local_date = observed.astimezone(ZoneInfo(settings.data_source_timezone)).date() if observed else None
            days_since_planting = (observed_local_date - planting_date).days if observed_local_date and planting_date <= observed_local_date else None
        except (TypeError, ValueError):
            days_since_planting = None
        planting_date_ok = days_since_planting is not None

        requirements.append(_requirement(
            "planting_date",
            "Batch planting date",
            planting_date_ok,
            "Batch planting date is available." if planting_date_ok else "Batch has no valid planting date.",
        ))

        features = None
        if temp_ok and humidity_ok and soil_ok and planting_date_ok:
            features = {
                "seed_type": batch["crop_name"],
                "seed_variety": batch["seed_variety"],
                "days_since_planting": days_since_planting,
                "temperature": float(temperature_average),
                "humidity": float(humidity_average),
                "soil_moisture": float(measured_soil_moisture),
                "soil_state": soil_state,
            }
        return {
            "batch": batch,
            "config": cfg,
            "reading": reading,
            "features": features,
            "model": model,
            "requirements": requirements,
            "ready": all(item["ready"] for item in requirements),
            "sensor_reading": {
                "reading_id": reading.get("reading_id") if reading else None,
                "device_id": device_id or None,
                "monitoring_area": reading.get("monitoring_area") if reading else batch_area or None,
                "observed_at": observed_at,
                "temperature": reading.get("temperature") if reading else None,
                "humidity": reading.get("humidity") if reading else None,
                "temperature_five_minute_average": temperature_average,
                "humidity_five_minute_average": humidity_average,
                "temperature_sample_count": len(temperatures),
                "humidity_sample_count": len(humidities),
                "soil_sensor_status": reading.get("soil_sensor_status") if reading else None,
                "soil_raw": reading.get("soil_raw") if reading else None,
                "soil_state": soil_state if reading else None,
                "five_minute_window_sample_count": len(window_rows),
            },
        }


def prediction_readiness(batch_id: int) -> dict:
    context = _prediction_context(batch_id)
    missing = [item["label"] + ": " + item["message"] for item in context["requirements"] if not item["ready"]]
    failed = {item["key"] for item in context["requirements"] if not item["ready"]}
    if context["ready"]:
        status = "ready"
    elif "model" in failed:
        status = "prediction_unavailable"
    elif "supported_crop" in failed:
        status = "unsupported_crop"
    else:
        status = "insufficient_information"
    return {
        "batch_id": batch_id,
        "ready": context["ready"],
        "monitoring_area": context["batch"]["monitoring_area"],
        "sensor_reading": context["sensor_reading"],
        "requirements": context["requirements"],
        "missing_requirements": missing,
        "model": user_model_status(),
        "readiness_status": status,
    }


def predict_batch(batch_id: int) -> dict:
    context = _prediction_context(batch_id)
    if not context["ready"]:
        missing = [item["label"] + ": " + item["message"] for item in context["requirements"] if not item["ready"]]
        raise ValueError("Germination timing estimate unavailable: " + " ".join(missing))

    from .dual_random_forest import predict_batch_germination

    batch = context["batch"]
    features = context["features"]
    reading = context["reading"]
    soil_moisture = features["soil_moisture"]
    if soil_moisture is None:
        raise ValueError("A valid soil-moisture reading is required for the germination estimate.")

    estimate = predict_batch_germination(
        seed_type=batch["crop_name"],
        variety=batch["seed_variety"],
        planting_date=batch["planting_date"],
        temperature=features["temperature"],
        air_humidity=features["humidity"],
        soil_moisture=soil_moisture,
        tray=batch["tray_identifier"],
        monitoring_area=batch["monitoring_area"],
        elapsed_days_from_dates=features["days_since_planting"],
    )
    predicted_total_days = int(estimate["estimated_days_to_germinate"])
    elapsed_days = int(features["days_since_planting"])
    remaining_days = max(0, predicted_total_days - elapsed_days)
    predicted_count = estimate.get("estimated_germinated_count")
    extent = germination_extent_fields(predicted_count, batch.get("seeds_planted"))
    result_features = {
        "seed_type": batch["crop_name"],
        "variety": batch["seed_variety"],
        "days_since_planting": elapsed_days,
        "temperature": features["temperature"],
        "air_humidity": features["humidity"],
        "soil_moisture": soil_moisture,
        "monitoring_area": batch["monitoring_area"],
        "tray": batch["tray_identifier"],
        "predicted_total_days_to_germinate": predicted_total_days,
        "predicted_germination_status": estimate["predicted_germination_status"],
        "status_model_version": estimate.get("status_model_version"),
        "probability_germinated_by_observation_date": estimate["probability_germinated_by_observation_date"],
        "estimated_germinated_count": predicted_count,
        "count_model_version": estimate.get("count_model_version"),
        **extent,
        "seeds_planted": batch.get("seeds_planted"),
        "training_data_range_warnings": "; ".join(estimate["range_warnings"]),
    }
    created_at = utc_now()
    reading_meta = context["sensor_reading"]
    with connection() as db:
        db.execute(
            "INSERT INTO ai_predictions(batch_id,predicted_remaining_days,estimated_germination_date,"
            "prediction_created_at,model_version,dataset_status,input_features,sensor_reading_id,"
            "sensor_observed_at,monitoring_area) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                batch_id,
                float(remaining_days),
                estimate["estimated_germination_date"],
                created_at,
                MODEL_VERSION,
                DATASET_STATUS,
                json.dumps(result_features, allow_nan=False),
                reading_meta["reading_id"],
                reading_meta["observed_at"],
                batch["monitoring_area"],
            ),
        )
    return {
        "prediction_label": "AI Prediction",
        "predicted_remaining_days": float(remaining_days),
        **prediction_timing_fields(result_features),
        **extent,
        "estimated_germination_date": estimate["estimated_germination_date"],
        "prediction_created_at": created_at,
        "model_version": MODEL_VERSION,
        "sensor_reading_id": reading_meta["reading_id"],
        "sensor_observed_at": reading_meta["observed_at"],
        "sensor_monitoring_area": batch["monitoring_area"],
        "input_features": result_features,
        "predicted_germination_status": estimate["predicted_germination_status"],
        "status_model_version": estimate.get("status_model_version"),
        "probability_germinated_by_observation_date": estimate["probability_germinated_by_observation_date"],
        "range_warnings": estimate["range_warnings"],
        "notice": "The count and percentage use the count Random Forest and the registered planted total. Germination status by observation date is a separate model output; record actual sprouting separately in Growth records.",
        "production_eligible": False,
        "real_world_validated": False,
    }
