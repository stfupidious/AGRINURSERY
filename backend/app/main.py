from __future__ import annotations

import logging
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import settings
from .db import connection, initialize_database, utc_now
from .routers import analytics, calibration, datasets, dual_rf, management, operations, pechay, plants, settings as settings_router, telemetry

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("agrinursery")


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    logger.info("Database initialized at %s", settings.database_path)
    yield


app = FastAPI(title="AgriNursery AI API", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.frontend_origins),
    allow_origin_regex=settings.frontend_origin_regex,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-Data-Manager-Token"],
)


@app.middleware("http")
async def prevent_api_cache(request: Request, call_next):
    response = await call_next(request)
    if request.method == "GET" and request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return response


app.include_router(telemetry.router)
app.include_router(analytics.router)
app.include_router(pechay.router)
app.include_router(plants.router)
app.include_router(calibration.router)
app.include_router(management.router)
app.include_router(datasets.router)
app.include_router(dual_rf.router)
app.include_router(operations.router)
app.include_router(settings_router.router)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    safe_errors = [{"location": error.get("loc", []), "type": error.get("type", "validation_error")} for error in exc.errors()]
    logger.warning("Request validation failed path=%s errors=%s", request.url.path, safe_errors)
    if request.url.path == "/api/telemetry":
        try:
            with connection() as db:
                device_id = settings.device_id
                body = await request.json()
                if isinstance(body, dict) and isinstance(body.get("device_id"), str):
                    device_id = body["device_id"][:80]
                issue_labels = []
                for error in safe_errors:
                    location = ".".join(str(part) for part in error["location"] if part != "body") or "request"
                    issue_labels.append(f"{location} ({error['type']})")
                issue_summary = "; ".join(issue_labels)[:240] or "request validation failed"
                message = f"ESP32 telemetry validation failed: {issue_summary}."
                db.execute("INSERT INTO device_logs(device_id,event_type,message,timestamp) VALUES(?,?,?,?)", (device_id, "invalid_telemetry", message, utc_now()))
                from .services.alerts import record_device_alert
                record_device_alert(db, "invalid_sensor", "warning", message)
        except Exception:
            logger.exception("Could not record invalid telemetry event")
    detail = "Device data could not be accepted." if request.url.path == "/api/telemetry" else "Please review the information and try again."
    return JSONResponse(status_code=422, content={"detail": detail})


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    safe_details = {
        400: "Please review the information and try again.",
        403: "This action is unavailable.",
        404: "The requested information could not be found.",
        409: "This change could not be completed with the current information.",
        422: "Please review the information and try again.",
        503: "The system is temporarily unavailable. Please try again.",
    }
    detail = safe_details.get(exc.status_code, "The request could not be completed. Please try again.")
    is_growth_submission = (
        request.method == "POST"
        and request.url.path.startswith("/api/batches/")
        and request.url.path.endswith("/growth")
    )
    if is_growth_submission and exc.status_code in {409, 422} and isinstance(exc.detail, str):
        detail = exc.detail
    if request.url.path == "/api/ai/predict-germination" and exc.status_code == 409:
        detail = "A batch estimate is unavailable. Check model availability and ensure current sensor readings are ready."
    if (
        request.method == "POST"
        and request.url.path.startswith("/api/plants/")
        and request.url.path.endswith("/germination-estimates")
        and exc.status_code == 409
    ):
        detail = str(exc.detail)
    return JSONResponse(status_code=exc.status_code, content={"detail": detail}, headers=exc.headers)


@app.exception_handler(Exception)
async def unexpected_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled request error path=%s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "The system is temporarily unavailable. Please try again."})


@app.get("/api/health", tags=["system"])
def health():
    try:
        with connection() as db:
            db.execute("SELECT 1").fetchone()
        return {"status": "ok", "service": "agrinursery-api", "database": "ok"}
    except Exception:
        logger.exception("Health check failed")
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable", "service": "agrinursery-api", "database": "unavailable"},
        )


@app.get("/api/overview", tags=["system"])
def overview():
    from .routers.telemetry import device_status, latest_telemetry
    from .services.ai import prediction_timing_fields, saved_prediction_extent_fields, user_model_status
    device = device_status()
    latest = latest_telemetry()
    with connection() as db:
        counts = {"crops": db.execute("SELECT COUNT(*) FROM crops").fetchone()[0], "active_batches": db.execute("SELECT COUNT(*) FROM seedling_batches WHERE status='active'").fetchone()[0], "active_alerts": db.execute("SELECT COUNT(*) FROM alerts WHERE status IN ('open','acknowledged')").fetchone()[0]}
        growth = [dict(row) for row in db.execute("SELECT g.observation_date,g.measured_height,g.actual_germination_date,b.seed_id,c.crop_name FROM growth_records g JOIN seedling_batches b USING(batch_id) JOIN crops c USING(crop_id) ORDER BY g.observation_date DESC LIMIT 5")]
        predictions = [dict(row) for row in db.execute("SELECT 'AI Prediction' AS prediction_label,p.predicted_remaining_days,NULL AS predicted_germination_count,NULL AS estimated_germination_percentage,0 AS predicted_germination_count_available,0 AS estimated_germination_percentage_available,b.seeds_planted,b.seeds_germinated AS actual_germinated_count,CASE WHEN b.seeds_planted>0 AND b.seeds_germinated IS NOT NULL THEN ROUND(100.0*b.seeds_germinated/b.seeds_planted,1) ELSE NULL END AS actual_germination_percentage,p.estimated_germination_date,p.prediction_created_at,p.input_features,b.seed_id,c.crop_name FROM ai_predictions p JOIN seedling_batches b USING(batch_id) JOIN crops c USING(crop_id) ORDER BY p.prediction_created_at DESC LIMIT 5")]
        for prediction in predictions:
            try:
                features = json.loads(prediction.pop("input_features") or "{}")
            except (TypeError, json.JSONDecodeError):
                features = {}
            prediction.update(prediction_timing_fields(features))
            prediction.update(saved_prediction_extent_fields(features, prediction.get("seeds_planted")))
            prediction["predicted_germination_status"] = features.get("predicted_germination_status")
            prediction["probability_germinated_by_observation_date"] = features.get("probability_germinated_by_observation_date")
            warning_text = features.get("training_data_range_warnings")
            prediction["range_warnings"] = [part for part in warning_text.split("; ") if part] if isinstance(warning_text, str) else []
            if prediction["timing_status"] == "window_passed":
                prediction["predicted_remaining_days"] = None
        alert_rows = [dict(row) for row in db.execute("SELECT alert_id,alert_type,severity,message,created_at,status FROM alerts WHERE status IN ('open','acknowledged') ORDER BY created_at DESC LIMIT 5")]
    from .routers.operations import public_alert
    alerts = []
    for row in alert_rows:
        alert = public_alert(row)
        alert.pop("alert_id", None)
        alerts.append(alert)
    return {"counts": counts, "device": device, "latest": latest, "growth": growth, "predictions": predictions, "alerts": alerts, "ai": user_model_status()}
