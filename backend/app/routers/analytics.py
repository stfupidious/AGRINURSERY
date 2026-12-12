from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from statistics import mean

from fastapi import APIRouter, Query

from ..config import settings
from ..db import connection, get_settings, utc_now
from ..services.ai import prediction_timing_fields
from ..services.sensors import classify_soil_adc, freshness_timeout_seconds, timestamp_age_seconds

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


def _summary(values: list[float]) -> dict:
    if not values:
        return {"sample_count": 0, "average": None, "minimum": None, "maximum": None}
    return {
        "sample_count": len(values),
        "average": round(mean(values), 2),
        "minimum": round(min(values), 2),
        "maximum": round(max(values), 2),
    }


@router.get("/summary")
def analytics_summary(days: int = Query(default=7, ge=1, le=365)):
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    start_text = start.isoformat(timespec="seconds").replace("+00:00", "Z")
    end_text = end.isoformat(timespec="seconds").replace("+00:00", "Z")

    with connection() as db:
        cfg = get_settings(db)
        device_id = (cfg.get("device_id") or settings.device_id).strip()
        readings = [dict(row) for row in db.execute(
            "SELECT reading_id,soil_raw,soil_sensor_status,soil_state,temperature,humidity,observed_at,received_at "
            "FROM sensor_readings WHERE device_id=? AND julianday(observed_at)>=julianday(?) "
            "AND julianday(observed_at)<=julianday(?) ORDER BY observed_at ASC,reading_id ASC",
            (device_id, start_text, end_text),
        ).fetchall()]

        soil_counts = {"dry": 0, "moderate": 0, "wet": 0, "unknown": 0}
        temperatures: list[float] = []
        humidities: list[float] = []
        for row in readings:
            temp, humidity = row.get("temperature"), row.get("humidity")
            if isinstance(temp, (int, float)) and -40 <= temp <= 80:
                temperatures.append(float(temp))
            if isinstance(humidity, (int, float)) and 0 <= humidity <= 100:
                humidities.append(float(humidity))
            category = classify_soil_adc(row.get("soil_raw"), row.get("soil_sensor_status"))
            soil_counts[category] = soil_counts.get(category, 0) + 1
        soil_total = sum(soil_counts.values())
        soil_distribution = {
            "sample_count": soil_total,
            "categories": {
                name: {"count": count, "percent": round(count * 100 / soil_total, 1) if soil_total else None}
                for name, count in soil_counts.items()
            },
            "method": "Based on sensor readings collected during this period.",
        }

        crop_rows = db.execute("SELECT crop_id,crop_name FROM crops ORDER BY crop_name").fetchall()
        crop_summaries = []
        for crop in crop_rows:
            crop_id = crop["crop_id"]
            batch_counts = db.execute(
                "SELECT COUNT(*) AS total,SUM(CASE WHEN status='active' THEN 1 ELSE 0 END) AS active "
                "FROM seedling_batches WHERE crop_id=?",
                (crop_id,),
            ).fetchone()
            growth_counts = db.execute(
                "SELECT COUNT(*) AS observations,COUNT(actual_germination_date) AS observed_germinations "
                "FROM growth_records g JOIN seedling_batches b USING(batch_id) "
                "WHERE b.crop_id=? AND g.observation_date>=? AND g.observation_date<=?",
                (crop_id, start.date().isoformat(), end.date().isoformat()),
            ).fetchone()
            crop_summaries.append({
                "crop_name": crop["crop_name"],
                "batches_total": batch_counts["total"] or 0,
                "batches_active": batch_counts["active"] or 0,
                "growth_observations": growth_counts["observations"] or 0,
                "observed_germinations": growth_counts["observed_germinations"] or 0,
            })

        model_rows = [dict(row) for row in db.execute(
            "SELECT p.predicted_remaining_days,p.input_features "
            "FROM ai_predictions p JOIN seedling_batches b USING(batch_id) "
            "WHERE julianday(p.prediction_created_at)>=julianday(?) AND julianday(p.prediction_created_at)<=julianday(?)",
            (start_text, end_text),
        ).fetchall()]
        model_days = []
        for row in model_rows:
            try:
                features = json.loads(row["input_features"] or "{}")
            except (TypeError, json.JSONDecodeError):
                features = {}
            timing = prediction_timing_fields(features)
            remaining = row["predicted_remaining_days"]
            if timing["timing_status"] != "window_passed" and remaining is not None:
                model_days.append(float(remaining))

        reference_rows = [dict(row) for row in db.execute(
            "SELECT crop_name,suitability_score,suitability_category FROM germination_estimates "
            "WHERE julianday(created_at)>=julianday(?) AND julianday(created_at)<=julianday(?)",
            (start_text, end_text),
        ).fetchall()]
        reference_by_crop: dict[str, dict] = {}
        for row in reference_rows:
            item = reference_by_crop.setdefault(row["crop_name"], {"estimate_count": 0, "score_total": 0, "categories": {}})
            item["estimate_count"] += 1
            item["score_total"] += row["suitability_score"]
            category = row["suitability_category"]
            item["categories"][category] = item["categories"].get(category, 0) + 1
        for item in reference_by_crop.values():
            item["average_suitability_score"] = round(item.pop("score_total") / item["estimate_count"], 1)

        timeout = freshness_timeout_seconds(cfg)
        latest = db.execute(
            "SELECT received_at,observed_at FROM sensor_readings WHERE device_id=? "
            "ORDER BY received_at DESC,reading_id DESC LIMIT 1",
            (device_id,),
        ).fetchone()
        last_communication = latest["received_at"] if latest else None
        receive_age = timestamp_age_seconds(last_communication)
        device_online = receive_age is not None and receive_age <= timeout

        alert_rows = [dict(row) for row in db.execute(
            "SELECT alert_id,alert_type,severity,message,created_at,status FROM alerts "
            "WHERE julianday(created_at)>=julianday(?) AND julianday(created_at)<=julianday(?) "
            "ORDER BY created_at DESC,alert_id DESC LIMIT 50",
            (start_text, end_text),
        ).fetchall()]

    from .operations import public_alert
    public_alert_rows = []
    for row in alert_rows:
        item = public_alert(row)
        item.pop("alert_id", None)
        public_alert_rows.append(item)

    return {
        "period": {"days": days},
        "measurement_count": len(readings),
        "environment": {"temperature_celsius": _summary(temperatures), "humidity_percent": _summary(humidities)},
        "soil_distribution": {key: value for key, value in soil_distribution.items() if key != "sample_count"},
        "crops": crop_summaries,
        "germination_predictions": {
            "batch_model_count": len(model_rows),
            "batch_model_average_remaining_days": round(mean(model_days), 1) if model_days else None,
            "reference_estimate_count": len(reference_rows),
            "reference_estimates_by_crop": reference_by_crop,
            "note": "Model predictions and crop-reference estimates are separate saved estimate types; neither confirms actual seed emergence.",
        },
        "device_availability": {
            "current_status": "online" if device_online else "offline",
            "last_communication": last_communication,
            "note": "Status is based on the latest device update.",
        },
        "alerts": public_alert_rows,
    }
