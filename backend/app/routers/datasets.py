from __future__ import annotations

import hmac

from fastapi import APIRouter, Header, HTTPException

from ..config import settings
from ..db import connection, utc_now
from ..schemas import SeedRegistrationIn, SensorCsvImportIn
from ..services.datasets import import_sensor_csv, production_training_data

router = APIRouter(prefix="/api", tags=["dataset pipeline"])


def _require_data_manager(token: str | None) -> str:
    configured = settings.data_manager_token
    if not configured:
        raise HTTPException(503, "Data manager actions are disabled until DATA_MANAGER_TOKEN is configured.")
    if not token or not hmac.compare_digest(token, configured):
        raise HTTPException(403, "A valid data manager token is required.")
    return "data_manager"


@router.get("/seeds")
def list_registered_seeds():
    with connection() as db:
        rows = db.execute(
            "SELECT s.seed_id,s.crop_id,c.crop_name,s.seed_variety,s.registration_source,s.created_at,"
            "COUNT(b.batch_id) AS physical_batch_count FROM seed_registry s "
            "JOIN crops c USING(crop_id) LEFT JOIN seedling_batches b USING(seed_id,crop_id) "
            "GROUP BY s.seed_id,s.crop_id ORDER BY s.seed_id"
        ).fetchall()
        return {"items": [dict(row) for row in rows]}


@router.post("/seeds", status_code=201)
def register_seed(payload: SeedRegistrationIn):
    with connection() as db:
        if not db.execute("SELECT 1 FROM crops WHERE crop_id=?", (payload.crop_id,)).fetchone():
            raise HTTPException(404, "Crop was not found.")
        existing = db.execute("SELECT * FROM seed_registry WHERE seed_id=?", (payload.seed_id,)).fetchone()
        if existing:
            if existing["crop_id"] != payload.crop_id or existing["seed_variety"].casefold() != payload.seed_variety.casefold():
                raise HTTPException(409, "This seed ID is already registered to a different crop or variety.")
            return {**dict(existing), "already_registered": True}
        now = utc_now()
        db.execute(
            "INSERT INTO seed_registry(seed_id,crop_id,seed_variety,registration_source,created_at) VALUES(?,?,?,?,?)",
            (payload.seed_id, payload.crop_id, payload.seed_variety.strip(), "OPERATOR_REGISTERED", now),
        )
        return {
            "seed_id": payload.seed_id, "crop_id": payload.crop_id,
            "seed_variety": payload.seed_variety.strip(), "registration_source": "OPERATOR_REGISTERED",
            "created_at": now, "already_registered": False,
        }


@router.get("/datasets/production-readiness")
def production_readiness():
    with connection() as db:
        _, report = production_training_data(db)
        return report


@router.get("/datasets/imports")
def import_history(limit: int = 50):
    if not 1 <= limit <= 200:
        raise HTTPException(422, "Limit must be between 1 and 200.")
    with connection() as db:
        rows = db.execute("SELECT * FROM dataset_imports ORDER BY imported_at DESC LIMIT ?", (limit,)).fetchall()
        return {"items": [dict(row) for row in rows]}


@router.get("/datasets/imports/{import_id}/records")
def import_records(import_id: int, completeness: str | None = None, limit: int = 1000):
    if not 1 <= limit <= 5000:
        raise HTTPException(422, "Limit must be between 1 and 5000.")
    if completeness not in {None, "COMPLETE", "PARTIAL"}:
        raise HTTPException(422, "Completeness must be COMPLETE or PARTIAL.")
    with connection() as db:
        if not db.execute("SELECT 1 FROM dataset_imports WHERE import_id=?", (import_id,)).fetchone():
            raise HTTPException(404, "Dataset import was not found.")
        rows = db.execute(
            "SELECT import_record_id,source_record_id,source_line_number,import_status,sensor_reading_id,raw_record_json,detail "
            "FROM dataset_import_records WHERE import_id=? ORDER BY source_line_number,import_record_id",
            (import_id,),
        ).fetchall()
        import json
        items = []
        for row in rows:
            item = dict(row)
            try:
                item["source_record"] = json.loads(item.pop("raw_record_json"))
            except (TypeError, json.JSONDecodeError):
                item["source_record"] = None
                item.pop("raw_record_json", None)
            if completeness and (item.get("source_record") or {}).get("measurement_completeness") != completeness:
                continue
            items.append(item)
            if len(items) >= limit:
                break
        return {"import_id": import_id, "count": len(items), "items": items}


@router.post("/datasets/import/sensor-csv")
def import_sensor_history(payload: SensorCsvImportIn, x_data_manager_token: str | None = Header(default=None)):
    actor = _require_data_manager(x_data_manager_token)
    try:
        with connection() as db:
            return import_sensor_csv(
                db, source_file=payload.source_file, csv_content=payload.csv_content,
                source_timezone=payload.source_timezone,
                device_id=payload.device_id or settings.device_id, imported_by=actor,
            )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
