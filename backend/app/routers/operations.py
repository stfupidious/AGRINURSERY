from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException, Query

from ..db import connection, rows_as_dicts, utc_now
from ..schemas import PredictIn
from ..services.ai import predict_batch, prediction_readiness, prediction_timing_fields, saved_prediction_extent_fields, user_model_status

router = APIRouter(prefix="/api", tags=["alerts and AI"])
logger = logging.getLogger(__name__)


ALERT_MESSAGES = {
    "temperature_low": "Temperature is below the nursery's set range.",
    "temperature_high": "Temperature is above the nursery's set range.",
    "humidity_low": "Humidity is below the nursery's set range.",
    "humidity_high": "Humidity is above the nursery's set range.",
    "soil_moisture_low": "Calibrated soil classification reports DRY at or below the fixed 20% threshold.",
    "soil_moisture_high": "Calibrated soil classification reports WET above the fixed 90% threshold.",
    "soil_prediction_dry": "The latest soil condition is dry.",
    "invalid_sensor": "A sensor measurement is missing. Check the monitoring device.",
    "device_offline": "The nursery monitoring device is disconnected.",
    "stale_reading": "No recent sensor readings have been received.",
}
ALERT_LABELS = {
    "temperature_low": "Low temperature",
    "temperature_high": "High temperature",
    "humidity_low": "Low humidity",
    "humidity_high": "High humidity",
    "soil_moisture_low": "DRY soil",
    "soil_moisture_high": "WET soil",
    "soil_prediction_dry": "Dry soil condition",
    "invalid_sensor": "Sensor reading unavailable",
    "device_offline": "Device disconnected",
    "stale_reading": "Reading out of date",
}


def public_alert(row: dict) -> dict:
    alert_type = row.get("alert_type", "")
    return {
        "alert_id": row.get("alert_id"),
        "alert_type": ALERT_LABELS.get(alert_type, "Nursery alert"),
        "severity": row.get("severity", "warning"),
        "message": ALERT_MESSAGES.get(alert_type, "A nursery alert needs attention."),
        "created_at": row.get("created_at"),
        "status": row.get("status", "open"),
    }


@router.get("/alerts")
def list_alerts(status: str | None = None, limit: int = Query(default=200, ge=1, le=1000)):
    with connection() as db:
        sql, values = "SELECT alert_id,alert_type,severity,created_at,status FROM alerts", []
        if status:
            sql += " WHERE status=?"
            values.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        values.append(limit)
        return {"items": [public_alert(row) for row in rows_as_dicts(db.execute(sql, values).fetchall())]}


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: int):
    with connection() as db:
        cur = db.execute("UPDATE alerts SET status='acknowledged', acknowledged_at=? WHERE alert_id=? AND status='open'", (utc_now(), alert_id))
        if cur.rowcount == 0:
            row = db.execute("SELECT status FROM alerts WHERE alert_id=?", (alert_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Alert was not found.")
            if row["status"] != "acknowledged":
                raise HTTPException(409, "Only open alerts can be acknowledged.")
        return public_alert(dict(db.execute("SELECT alert_id,alert_type,severity,created_at,status FROM alerts WHERE alert_id=?", (alert_id,)).fetchone()))


@router.get("/ai/status")
def ai_status():
    return user_model_status()


@router.post("/ai/predict-germination")
def germination_prediction(payload: PredictIn):
    try:
        result = predict_batch(payload.batch_id)
        with connection() as db:
            batch = db.execute(
                "SELECT b.batch_id,b.seed_id,c.crop_name,b.seeds_planted,b.seeds_germinated,"
                "CASE WHEN b.seeds_planted>0 AND b.seeds_germinated IS NOT NULL "
                "THEN ROUND(100.0*b.seeds_germinated/b.seeds_planted,1) ELSE NULL END AS actual_germination_percentage "
                "FROM seedling_batches b JOIN crops c USING(crop_id) WHERE b.batch_id=?",
                (payload.batch_id,),
            ).fetchone()
        return {
            "prediction_label": "AI Prediction",
            "batch_id": batch["batch_id"] if batch else payload.batch_id,
            "seed_id": batch["seed_id"] if batch else None,
            "crop_name": batch["crop_name"] if batch else None,
            "predicted_remaining_days": None if result.get("timing_status") == "window_passed" else result.get("predicted_remaining_days"),
            "predicted_total_days_to_germinate": result.get("predicted_total_days_to_germinate"),
            "days_since_planting": result.get("days_since_planting"),
            "timing_status": result.get("timing_status", "unknown"),
            "predicted_germination_status": result.get("predicted_germination_status"),
            "probability_germinated_by_observation_date": result.get("probability_germinated_by_observation_date"),
            "range_warnings": result.get("range_warnings", []),
            "predicted_germination_count": result.get("predicted_germination_count"),
            "estimated_germination_percentage": result.get("estimated_germination_percentage"),
            "predicted_germination_count_available": result.get("predicted_germination_count_available", False),
            "estimated_germination_percentage_available": result.get("estimated_germination_percentage_available", False),
            "germination_estimate_basis": result.get("germination_estimate_basis"),
            "germination_estimate_warning": result.get("germination_estimate_warning"),
            "seeds_planted": batch["seeds_planted"] if batch else None,
            "actual_germinated_count": batch["seeds_germinated"] if batch else None,
            "actual_germination_percentage": batch["actual_germination_percentage"] if batch else None,
            "estimated_germination_date": result.get("estimated_germination_date"),
            "prediction_created_at": result.get("prediction_created_at"),
            "model_version": result.get("model_version"),
            "sensor_reading_id": result.get("sensor_reading_id"),
            "sensor_observed_at": result.get("sensor_observed_at"),
            "sensor_monitoring_area": result.get("sensor_monitoring_area"),
            "input_features": result.get("input_features"),
            "notice": result.get("notice") or "This is an estimate. Record observed germination in Growth records.",
        }
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except RuntimeError as exc:
        logger.exception("Could not generate germination estimate for batch %s", payload.batch_id, exc_info=exc)
        raise HTTPException(503, "Unable to generate the germination estimate. Please check the batch information.") from exc


@router.get("/ai/prediction-readiness")
def ai_prediction_readiness(batch_id: int = Query(gt=0)):
    try:
        readiness = prediction_readiness(batch_id)
        environment_keys = {
            "monitoring_area", "device_assigned", "area_match", "recent_reading",
            "environment_window", "temperature", "humidity", "soil_moisture", "planting_date",
        }
        environment_ready = all(
            item["ready"] for item in readiness["requirements"] if item["key"] in environment_keys
        )
        model_available = user_model_status()["available"]
        ready = bool(readiness["ready"])
        issues = []
        if not environment_ready:
            issues.append("Fresh, valid readings from the batch's monitoring area are needed before estimating.")
        if not model_available:
            issues.append(readiness["model"].get("message", "The trained model is not ready."))
        for item in readiness["requirements"]:
            if not item["ready"] and item["key"] in {"supported_crop", "batch_active"}:
                issues.append(item["message"])
        message = "The batch and model passed readiness checks." if ready else " ".join(issues) or "The batch is not ready for an estimate yet."
        return {
            "ready": ready,
            "environment_ready": environment_ready,
            "readiness_status": readiness["readiness_status"],
            "message": message,
            "missing_requirements": readiness["missing_requirements"],
            "requirements": readiness["requirements"],
            "sensor_reading": readiness["sensor_reading"],
            "model": readiness["model"],
        }
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/ai/predictions")
def prediction_history(limit: int = Query(default=20, ge=1, le=200)):
    with connection() as db:
        sql = "SELECT b.batch_id,b.seed_id,c.crop_name,p.predicted_remaining_days,NULL AS predicted_germination_count,NULL AS estimated_germination_percentage,0 AS predicted_germination_count_available,0 AS estimated_germination_percentage_available,b.seeds_planted,b.seeds_germinated AS actual_germinated_count,CASE WHEN b.seeds_planted>0 AND b.seeds_germinated IS NOT NULL THEN ROUND(100.0*b.seeds_germinated/b.seeds_planted,1) ELSE NULL END AS actual_germination_percentage,p.estimated_germination_date,p.prediction_created_at,p.model_version,p.input_features,p.sensor_reading_id,p.sensor_observed_at,p.monitoring_area FROM ai_predictions p JOIN seedling_batches b USING(batch_id) JOIN crops c USING(crop_id) ORDER BY prediction_created_at DESC LIMIT ?"
        items = rows_as_dicts(db.execute(sql, (limit,)).fetchall())
        for item in items:
            item["prediction_label"] = "AI Prediction"
            try:
                item["input_features"] = json.loads(item["input_features"])
            except (TypeError, json.JSONDecodeError):
                item["input_features"] = None
            item.update(prediction_timing_fields(item["input_features"] or {}))
            features = item["input_features"] or {}
            item["predicted_germination_status"] = features.get("predicted_germination_status")
            item["probability_germinated_by_observation_date"] = features.get("probability_germinated_by_observation_date")
            item.update(saved_prediction_extent_fields(features, item.get("seeds_planted")))
            warning_text = features.get("training_data_range_warnings")
            item["range_warnings"] = [part for part in warning_text.split("; ") if part] if isinstance(warning_text, str) else []
            if item["timing_status"] == "window_passed":
                item["predicted_remaining_days"] = None
        return {"items": items}
