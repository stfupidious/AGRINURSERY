"""Pipeline and data-integrity checks using isolated temporary databases/artifacts.

Run from the repository root with:
  backend\\.venv\\Scripts\\python.exe backend\\scripts\\test_data_pipeline.py
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
TEMP_ROOT = TemporaryDirectory(prefix="agrinursery-pipeline-")
ROOT = Path(TEMP_ROOT.name)
os.environ["DATABASE_PATH"] = str(ROOT / "pipeline.db")
os.environ["DATA_MANAGER_TOKEN"] = "pipeline-test-token"
os.environ["AI_ENABLED"] = "false"


class Response:
    def __init__(self, status: int, body: bytes):
        self.status_code = status
        self.text = body.decode("utf-8")

    def json(self):
        return json.loads(self.text)


class Client:
    def __init__(self, app):
        self.app = app

    def request(self, method: str, url: str, payload=None, headers=None):
        return asyncio.run(self._request(method, url, payload, headers or {}))

    async def _request(self, method, url, payload, extra_headers):
        parsed = urlsplit(url)
        body = json.dumps(payload).encode() if payload is not None else b""
        sent = False
        messages = []

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)

        headers = [(b"host", b"pipeline-test")]
        if payload is not None:
            headers.append((b"content-type", b"application/json"))
        headers.extend((name.lower().encode(), value.encode()) for name, value in extra_headers.items())
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method.upper(), "scheme": "http", "path": parsed.path,
            "raw_path": parsed.path.encode(), "query_string": parsed.query.encode(),
            "root_path": "", "headers": headers, "client": ("127.0.0.1", 1000),
            "server": ("pipeline-test", 80),
        }
        await self.app(scope, receive, send)
        status = next(item["status"] for item in messages if item["type"] == "http.response.start")
        data = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
        return Response(status, data)

    def get(self, path, headers=None): return self.request("GET", path, headers=headers)
    def post(self, path, payload, headers=None): return self.request("POST", path, payload, headers)
    def put(self, path, payload, headers=None): return self.request("PUT", path, payload, headers)


from app.db import SCHEMA, connection, initialize_database, utc_now
from app.main import app
from app.services.datasets import (
    FEATURES, TARGET, TRAINING_EXPORT_COLUMNS,
    classify_rf_soil_adc, production_training_data, validate_production_csv,
)
def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def test_migration_preserves_legacy_ids_and_records():
    from app.db import _apply_pipeline_migration_22
    path = ROOT / "legacy.db"
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)
    now = utc_now()
    db.execute("INSERT INTO crops(crop_id,crop_name,description,supported_varieties,created_at) VALUES(1,'Tomato','','[]',?)", (now,))
    db.execute("INSERT INTO seedling_batches(batch_id,seed_id,crop_id,seed_variety,planting_date,monitoring_area,tray_identifier,status,created_at) VALUES(17,'LEGACY-17',1,'Roma VF','2026-11-01','Main Nursery','Tray 17','active',?)", (now,))
    db.execute("INSERT INTO growth_records(batch_id,observation_date,actual_germination_date,source_note) VALUES(17,'2026-11-03','2026-11-02','legacy note')")
    db.execute("INSERT INTO schema_migrations(version,applied_at) VALUES(21,?)", (now,))
    db.commit()
    _apply_pipeline_migration_22(db)
    check(db.execute("SELECT batch_id FROM seedling_batches").fetchone()[0] == 17, "Migration changed the physical batch ID")
    check(db.execute("SELECT source_note FROM growth_records WHERE batch_id=17").fetchone()[0] == "legacy note", "Migration changed a legacy growth record")
    check(db.execute("SELECT verification_status FROM batch_germination_outcomes WHERE batch_id=17").fetchone()[0] == "needs_review", "Legacy outcome was trusted without verification")
    db.execute("INSERT INTO seedling_batches(seed_id,crop_id,seed_variety,planting_date,monitoring_area,tray_identifier,created_at) VALUES('LEGACY-17',1,'Roma VF','2026-11-05','Main Nursery','Tray 18',?)", (now,))
    check(db.execute("SELECT COUNT(*) FROM seedling_batches WHERE seed_id='LEGACY-17'").fetchone()[0] == 2, "Multiple physical batches cannot share a seed ID")
    check(not db.execute("PRAGMA foreign_key_check").fetchall(), "Migration created FK violations")
    db.close()


test_migration_preserves_legacy_ids_and_records()
initialize_database()
client = Client(app)
TOKEN = {"X-Data-Manager-Token": "pipeline-test-token"}

# New installation preserves the four official seed IDs and never invents physical batches.
seeds = client.get("/api/seeds")
check(seeds.status_code == 200, "Seed register endpoint failed")
check({row["seed_id"] for row in seeds.json()["items"]} == {"01", "02", "03", "04"}, "Official registered seed IDs changed")
initial = client.get("/api/datasets/production-readiness")
check(initial.status_code == 200 and initial.json()["production_eligible"] is False, "Empty real dataset should not be production eligible")
check(all(values["eligible_batch_count"] == 0 for values in initial.json()["per_crop"].values()), "Migration should not create fake batches")

crop = next(row for row in client.get("/api/crops").json()["items"] if row["crop_name"] == "Tomato")
today = date.today().isoformat()
seed_payload = {"seed_id": "TEST-TOM-01", "crop_id": crop["crop_id"], "seed_variety": "Roma VF"}
check(client.post("/api/seeds", seed_payload).status_code == 201, "Manual seed registration should not require a manager token")
batch_payload = {
    **seed_payload, "planting_date": (date.today() - timedelta(days=5)).isoformat(),
    "monitoring_area": "Main Nursery", "tray_identifier": "Test Tray A", "seeds_planted": 40,
}
unregistered = client.post("/api/batches", {**batch_payload, "seed_id": "NOT-REGISTERED"})
check(unregistered.status_code == 409, "Unregistered seed was accepted as a physical batch")
batch_one = client.post("/api/batches", batch_payload)
check(batch_one.status_code == 201, f"Batch create failed: {batch_one.text}")
batch_id = batch_one.json()["batch_id"]
batch_two = client.post("/api/batches", {**batch_payload, "tray_identifier": "Test Tray B"})
check(batch_two.status_code == 201 and batch_two.json()["batch_id"] != batch_id, "A seed ID could not have multiple physical batches")
check(client.post("/api/batches", {**batch_payload, "seed_variety": "Other"}).status_code == 409, "Batch variety did not match seed register")

# Batch-specific observations only; shared measurements cannot be falsely linked to a tray.
observation = {
    "observation_date": (date.today() - timedelta(days=1)).isoformat(), "measured_height": 1.2, "notes": "day four",
    "temperature": 29.1, "air_humidity": 81.0, "soil_raw": 2000,
    "measurement_scope": "batch_specific", "source_note": "Probe readings taken in Test Tray A",
}
check(client.post(f"/api/batches/{batch_id}/growth", {**observation, "measurement_scope": "shared_nursery"}).status_code == 422, "Shared nursery data was linked to a physical batch")
created_observation = client.post(f"/api/batches/{batch_id}/growth", observation)
check(created_observation.status_code == 201, f"Batch observation save failed: {created_observation.text}")
check(created_observation.json()["soil_state"] == "MODERATE", "RF soil state was not derived from raw ADC")
check(client.post(f"/api/batches/{batch_id}/growth", observation).status_code == 409, "Duplicate batch/date observation was accepted")
second_observation = client.post(f"/api/batches/{batch_id}/growth", {**observation, "observation_date": (date.today() - timedelta(days=2)).isoformat(), "source_note": "Second day specific tray measurement"})
check(second_observation.status_code == 201, "A second observation for the same real batch was rejected")
bad_before_plant = client.post(f"/api/batches/{batch_id}/growth", {**observation, "observation_date": (date.today() - timedelta(days=10)).isoformat()})
check(bad_before_plant.status_code == 422, "Observation before planting was accepted")

# Outcome verification uses a separate endpoint with a durable correction audit.
outcome = {
    "actual_first_germination_date": today, "source_note": "Supervisor observed first emerged seed",
    "confirmed_first_germination": True, "correction_reason": "",
}
check(client.put(f"/api/batches/{batch_id}/germination-outcome", {**outcome, "confirmed_first_germination": False}).status_code == 422, "Unconfirmed first-germination outcome was accepted")
check(client.put(f"/api/batches/{batch_id}/germination-outcome", {**outcome, "actual_first_germination_date": (date.today() - timedelta(days=10)).isoformat()}).status_code == 422, "Germination before planting was accepted")
with connection() as db:
    before_outcome_rows, before_outcome_readiness = production_training_data(db)
    check(not before_outcome_rows and before_outcome_readiness["per_crop"]["Tomato"]["eligible_batch_count"] == 0, "Missing first-germination outcomes did not block training")
check(client.put(f"/api/batches/{batch_id}/germination-outcome", outcome).status_code == 200, "First-germination outcome could not be recorded without a supervisor token")
correction_date = (date.today() - timedelta(days=1)).isoformat()
correction = {**outcome, "actual_first_germination_date": correction_date}
check(client.put(f"/api/batches/{batch_id}/germination-outcome", correction).status_code == 422, "Correction without a reason was accepted")
corrected = client.put(f"/api/batches/{batch_id}/germination-outcome", {**correction, "correction_reason": "Reviewed dated observation sheet"})
check(corrected.status_code == 200, "Outcome correction with reason failed")
saved_outcome = client.get(f"/api/batches/{batch_id}/germination-outcome")
saved_audit = client.get(f"/api/batches/{batch_id}/germination-outcome/audit")
check(saved_outcome.status_code == 200 and saved_outcome.json()["outcome"]["verification_status"] == "verified", "Saved outcome status is not readable")
check(saved_audit.status_code == 200 and len(saved_audit.json()["items"]) == 2, "Outcome correction audit is not readable")
with connection() as db:
    audit = db.execute("SELECT action,previous_date,new_date,correction_reason FROM batch_germination_outcome_audit WHERE batch_id=? ORDER BY audit_id", (batch_id,)).fetchall()
    check(len(audit) == 2 and audit[-1]["action"] == "corrected" and audit[-1]["previous_date"] == today, "Outcome correction audit omitted the old value")
    rows, readiness = production_training_data(db)
    tomato_stats = readiness["per_crop"]["Tomato"]
    check(len(rows) == 2 and tomato_stats["eligible_batch_count"] == 1 and readiness["production_eligible"] is False, "Repeated observations increased the unique-batch count or the 200-batch gate failed")

# The export has the exact fixed schema and machine-readable provenance.
export = client.get("/api/research/export.csv")
check(export.status_code == 200, "Research export failed")
parsed_export = list(csv.DictReader(io.StringIO(export.text)))
check(list(csv.DictReader(io.StringIO(export.text)).fieldnames or []) == TRAINING_EXPORT_COLUMNS, "Research export column order drifted")
check(len(parsed_export) == 2, "Export should contain the two saved observations for one physical production batch")
export_env = json.loads(parsed_export[0]["recorded_environment"])
check(export_env["measurement_scope"] == "batch_specific" and export_env["soil_raw_adc"] == 2000, "Export lost RF source provenance or raw ADC")
checked_rows, checked_report = validate_production_csv(export.text)
check(len(checked_rows) == 2 and checked_report["production_eligible"] is False, "CSV validator did not enforce the 200-batch threshold independently of row count")
invalid_environment = json.loads(parsed_export[0]["recorded_environment"])
invalid_environment.pop("soil_raw_adc", None)
bad_environment_csv = io.StringIO()
bad_writer = csv.DictWriter(bad_environment_csv, fieldnames=TRAINING_EXPORT_COLUMNS)
bad_writer.writeheader()
for index, record in enumerate(parsed_export):
    current = dict(record)
    if index == 0:
        current["recorded_environment"] = json.dumps(invalid_environment)
    bad_writer.writerow(current)
_, bad_unit_report = validate_production_csv(bad_environment_csv.getvalue())
check(not bad_unit_report["production_eligible"] and any("soil unit is unverified" in issue for issue in bad_unit_report["issues"]), "CSV validator guessed a missing raw ADC soil unit")
wrong_header = export.text.replace("seed_id,seed_type", "seed_type,seed_id", 1)
check(validate_production_csv(wrong_header)[1]["production_eligible"] is False, "CSV validator accepted a reordered schema")

# Sensor CSV source import keeps partial records and is idempotent; all remain shared and unlinked.
source_csv = "esp32_record_id,observation_timestamp_local,temperature_c,air_humidity_pct,soil_moisture_pct,soil_condition,monitoring_area,source_provenance,record_scope,source_line_number\n" \
    "ESP32-X-001,2026-12-01T08:00:00,29.1,80.0,54.0,moderate,Main Nursery,ORIGINAL_SHARED_NURSERY_EXPORT,SHARED_NURSERY_NOT_LINKED_TO_BATCH,2\n" \
    "ESP32-X-002,2026-12-01T08:00:30,,,51.0,moderate,Main Nursery,ORIGINAL_SHARED_NURSERY_EXPORT,SHARED_NURSERY_NOT_LINKED_TO_BATCH,3\n"
import_payload = {"source_file": "sensor-source.csv", "csv_content": source_csv, "source_timezone": "Asia/Manila", "device_id": "PIPELINE_TEST_DEVICE"}
check(client.post("/api/datasets/import/sensor-csv", import_payload).status_code == 403, "Sensor import accepted no manager token")
imported = client.post("/api/datasets/import/sensor-csv", import_payload, TOKEN)
check(imported.status_code == 200, f"Sensor source import failed: {imported.text}")
import_summary = imported.json()
check(import_summary["inserted_rows"] == 2 and import_summary["partial_rows"] == 1 and import_summary["batch_links_created"] == 0, "Source import dropped a partial measurement or created a batch link")
duplicate_import = client.post("/api/datasets/import/sensor-csv", import_payload, TOKEN)
check(duplicate_import.status_code == 200 and duplicate_import.json()["already_imported"], "Sensor import was not idempotent")
with connection() as db:
    imported_rows = db.execute("SELECT * FROM sensor_readings WHERE device_id='PIPELINE_TEST_DEVICE' ORDER BY reading_id").fetchall()
    check(len(imported_rows) == 2 and all(row["record_scope"] == "shared_nursery" and row["soil_raw"] is None for row in imported_rows), "Imported data was not retained as shared, uncalibrated history")
    first_time = imported_rows[0]["observed_at"]
    check(first_time.startswith("2026-12-01T00:00:00"), "Naive source timestamp was not converted from Manila time to UTC")

# The same duplicate/partial behavior expected for the real 986 + 14 archive rows.
from app.services.datasets import import_sensor_csv
fixture_source = io.StringIO()
fixture_writer = csv.DictWriter(fixture_source, fieldnames=["esp32_record_id", "observation_timestamp_local", "temperature_c", "air_humidity_pct", "soil_moisture_pct", "soil_condition", "monitoring_area", "source_provenance", "record_scope", "source_line_number"])
fixture_writer.writeheader()
complete_records = []
partial_records = []
base_source_time = datetime(2026, 11, 1, tzinfo=timezone.utc)
with connection() as db:
    for index in range(986):
        stamp = (base_source_time + timedelta(seconds=30 * index)).isoformat(timespec="seconds").replace("+00:00", "Z")
        temp, humidity, soil = 28.0 + (index % 20) / 10, 75.0 + index % 15, 40.0 + index % 30
        db.execute("INSERT INTO sensor_readings(device_id,message_id,temperature,humidity,soil_raw,soil_moisture,observed_at,received_at,monitoring_area,observed_at_source,dataset_mode,record_scope,soil_moisture_source) VALUES(?,?,?,?,NULL,?,?,?,?,'device','production','shared_nursery','imported_reported_percentage')", ("ARCHIVE_FIXTURE", f"complete-{index}", temp, humidity, soil, stamp, stamp, "Main Nursery"))
        source_row = {"esp32_record_id": f"ESP32-C-{index:04d}", "observation_timestamp_local": stamp, "temperature_c": temp, "air_humidity_pct": humidity, "soil_moisture_pct": soil, "soil_condition": "moderate", "monitoring_area": "Main Nursery", "source_provenance": "ORIGINAL_SHARED_NURSERY_EXPORT", "record_scope": "SHARED_NURSERY_NOT_LINKED_TO_BATCH", "source_line_number": index + 2}
        complete_records.append((source_row, stamp))
    for index in range(14):
        stamp = (base_source_time + timedelta(days=2, seconds=30 * index)).isoformat(timespec="seconds").replace("+00:00", "Z")
        soil = 48.0 + index
        partial = {"esp32_record_id": f"ESP32-P-{index:04d}", "observation_timestamp_local": stamp, "temperature_c": "", "air_humidity_pct": "", "soil_moisture_pct": soil, "soil_condition": "moderate", "monitoring_area": "Main Nursery", "source_provenance": "ORIGINAL_SHARED_NURSERY_EXPORT", "record_scope": "SHARED_NURSERY_NOT_LINKED_TO_BATCH", "source_line_number": 1000 + index}
        partial_records.append((partial, stamp, soil))
    # Two partial measurements already exist in history and must stay in the import audit ledger.
    for index in range(2):
        _, stamp, soil = partial_records[index]
        db.execute("INSERT INTO sensor_readings(device_id,message_id,temperature,humidity,soil_raw,soil_moisture,observed_at,received_at,monitoring_area,observed_at_source,dataset_mode,record_scope,soil_moisture_source) VALUES(?,?,NULL,NULL,NULL,?,?,?,?,'imported_historical','production','shared_nursery','imported_reported_percentage')", ("ARCHIVE_FIXTURE", f"partial-existing-{index}", soil, stamp, stamp, "Main Nursery"))
    for row, _ in complete_records:
        fixture_writer.writerow(row)
    for row, _, _ in partial_records:
        fixture_writer.writerow(row)
    archive_like = import_sensor_csv(db, source_file="986-complete-14-partial.csv", csv_content=fixture_source.getvalue(), source_timezone="Asia/Manila", device_id="ARCHIVE_FIXTURE")
    archive_import_id = archive_like["import_id"]
    check(archive_like["total_rows"] == 1000 and archive_like["duplicate_rows"] == 988 and archive_like["inserted_rows"] == 12 and archive_like["partial_rows"] == 14, "1000-row archive fixture was not deduplicated or retained correctly")
    audit_total = db.execute("SELECT COUNT(*) FROM dataset_import_records WHERE import_id=?", (archive_like["import_id"],)).fetchone()[0]
    audit_partial = db.execute("SELECT COUNT(*) FROM dataset_import_records r JOIN dataset_imports i USING(import_id) WHERE i.import_id=? AND json_extract(r.raw_record_json,'$.measurement_completeness')='PARTIAL'", (archive_like["import_id"],)).fetchone()[0]
    check(audit_total == 1000 and audit_partial == 14, "Original source rows or all 14 partial rows were not retained in the import ledger")
    check(db.execute("SELECT COUNT(*) FROM sensor_readings WHERE device_id='ARCHIVE_FIXTURE'").fetchone()[0] == 1000, "New source import unexpectedly duplicated complete readings or lost unique partials")
    check(db.execute("SELECT COUNT(*) FROM growth_records WHERE measurement_scope='shared_nursery'").fetchone()[0] == 0, "Shared source import created batch-linked growth observations")
partial_diagnostics = client.get(f"/api/datasets/imports/{archive_import_id}/records?completeness=PARTIAL")
check(partial_diagnostics.status_code == 200 and partial_diagnostics.json()["count"] == 14, "Historical diagnostics cannot retrieve all 14 original partial source rows")
check(all(item["source_record"]["measurement_completeness"] == "PARTIAL" for item in partial_diagnostics.json()["items"]), "Partial diagnostic rows lost their original completeness metadata")

# RF soil categories follow raw ADC thresholds; none are computed from percentage values.
check(classify_rf_soil_adc(0) == "WET" and classify_rf_soil_adc(1900) == "WET", "Wet ADC boundary is incorrect")
check(classify_rf_soil_adc(1901) == "MODERATE" and classify_rf_soil_adc(2600) == "MODERATE", "Moderate ADC boundary is incorrect")
check(classify_rf_soil_adc(2601) == "DRY" and classify_rf_soil_adc(4095) == "DRY", "Dry ADC boundary is incorrect")
check(classify_rf_soil_adc(4096) is None and classify_rf_soil_adc(None) is None, "Invalid raw ADC was assigned a soil category")

offline = client.get(f"/api/ai/prediction-readiness?batch_id={batch_id}")
check(offline.status_code == 200 and offline.json()["environment_ready"] is False and offline.json()["ready"] is False, "Missing/offline ESP32 conditions were presented as prediction-ready")
check(client.post("/api/ai/predict-germination", {"batch_id": batch_id}).status_code == 409, "Production prediction ran with AI disabled or no live device data")

status = client.get("/api/ai/status")
check(status.status_code == 200 and status.json()["status"] == "unavailable" and not status.json()["available"], "AI_ENABLED=false did not disable prediction")

with connection() as db:
    check(db.execute("SELECT COUNT(*) FROM seedling_batches").fetchone()[0] == 2, "Test setup should contain only its two physical production batches")
    check(not db.execute("PRAGMA foreign_key_check").fetchall(), "Pipeline requests introduced foreign-key violations")

print("PASS: data pipeline migration, API validation, source provenance, and production model gating checks completed.")
TEMP_ROOT.cleanup()
