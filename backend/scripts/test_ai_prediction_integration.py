"""End-to-end checks for both RF APIs and persisted batch timing predictions.

Run from the repository root with:
  backend\\.venv\\Scripts\\python.exe backend\\scripts\\test_ai_prediction_integration.py

All database writes use an isolated temporary SQLite file.
"""
from __future__ import annotations

import asyncio
import csv
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
TEMP_ROOT = TemporaryDirectory(prefix="agrinursery-ai-integration-")
os.environ["DATABASE_PATH"] = str(Path(TEMP_ROOT.name) / "ai-integration.db")
os.environ["AI_ENABLED"] = "true"
os.environ["DEVICE_ID"] = "AGRINURSERY_AI_TEST_DEVICE"


class Response:
    def __init__(self, status_code: int, body: bytes):
        self.status_code = status_code
        self.text = body.decode("utf-8")

    def json(self):
        return json.loads(self.text)


class Client:
    def __init__(self, app):
        self.app = app

    def request(self, method: str, path: str, payload=None):
        return asyncio.run(self._request(method, path, payload))

    async def _request(self, method: str, path: str, payload=None):
        parsed = urlsplit(path)
        body = json.dumps(payload).encode("utf-8") if payload is not None else b""
        received = False
        messages = []

        async def receive():
            nonlocal received
            if not received:
                received = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)

        headers = [(b"host", b"ai-test")]
        if payload is not None:
            headers.append((b"content-type", b"application/json"))
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method.upper(), "scheme": "http", "path": parsed.path,
            "raw_path": parsed.path.encode(), "query_string": parsed.query.encode(),
            "root_path": "", "headers": headers, "client": ("127.0.0.1", 1000),
            "server": ("ai-test", 80),
        }
        await self.app(scope, receive, send)
        status = next(item["status"] for item in messages if item["type"] == "http.response.start")
        response_body = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
        return Response(status, response_body)

    def get(self, path: str):
        return self.request("GET", path)

    def post(self, path: str, payload):
        return self.request("POST", path, payload)


from app.db import connection, initialize_database, utc_now
from app.main import app
from agrinursery_ml.config import DATASET_PATH, EXPECTED_CROPS

initialize_database()
client = Client(app)

status = client.get("/api/ai/status")
assert status.status_code == 200
assert status.json()["available"] is True and status.json()["status"] == "available"
assert "dataset_status" not in status.json()

model_details = client.get("/api/ai/dual-rf/status")
assert model_details.status_code == 200
details = model_details.json()
assert details["available"] is True
assert details["training_dataset"]["rows"] == 800
assert details["training_dataset"]["rows_per_crop"] == {"Eggplant": 200, "Lettuce": 200, "Petchay": 200, "Tomato": 200}
assert details["training_dataset"]["sha256"]
assert details["artifacts"]["germination_timing"]["available"] is True
assert details["artifacts"]["germination_status"]["available"] is True
assert details["artifacts"]["crop_type"]["available"] is True

with DATASET_PATH.open(newline="", encoding="utf-8-sig") as handle:
    sample = next(csv.DictReader(handle))
regression = client.post("/api/ai/dual-rf/predict-batch-germination", {
    "seed_type": sample["seed_type"], "variety": sample["variety"],
    "planting_date": sample["planting_date"], "temperature": float(sample["temperature"]),
    "air_humidity": float(sample["air_humidity"]), "soil_moisture": float(sample["soil_moisture"]),
    "tray": sample["tray"], "monitoring_area": sample["monitoring_area"],
})
assert regression.status_code == 200 and regression.json()["estimated_days_to_germinate"] > 0
classification = client.post("/api/ai/dual-rf/predict-crop-type", {
    "days_to_germinate": max(1, (date.fromisoformat(sample["germination_date"]) - date.fromisoformat(sample["planting_date"])).days),
    "days_since_planting": int(sample["days_since_planting"]),
    "temperature": float(sample["temperature"]), "air_humidity": float(sample["air_humidity"]),
    "soil_moisture": float(sample["soil_moisture"]), "data_status": sample["data_status"],
    "tray": sample["tray"], "monitoring_area": sample["monitoring_area"],
})
assert classification.status_code == 200
assert classification.json()["predicted_crop"] in EXPECTED_CROPS
assert abs(sum(classification.json()["class_probabilities"].values()) - 1.0) < 1e-6

now = datetime.now(timezone.utc)
timestamp = now.isoformat(timespec="seconds").replace("+00:00", "Z")
planting_date = (now.date() - timedelta(days=90)).isoformat()
with connection() as db:
    crop = db.execute("SELECT crop_id FROM crops WHERE crop_name='Tomato'").fetchone()
    db.execute(
        "INSERT INTO seed_registry(seed_id,crop_id,seed_variety,registration_source,created_at) VALUES(?,?,?,?,?)",
        ("AI-TEST-SEED", crop["crop_id"], "Roma VF", "TEST", timestamp),
    )
    cursor = db.execute(
        "INSERT INTO seedling_batches(seed_id,crop_id,seed_variety,planting_date,monitoring_area,tray_identifier,status,notes,seeds_planted,seeds_germinated,created_at,data_source,dataset_mode) "
        "VALUES(?,?,?,?,?,'A1','active','',100,30,?,'TEST','production')",
        ("AI-TEST-SEED", crop["crop_id"], "Roma VF", planting_date, "Main Nursery", timestamp),
    )
    batch_id = cursor.lastrowid
    db.execute(
        "INSERT INTO sensor_readings(device_id,message_id,temperature,humidity,soil_raw,soil_moisture,observed_at,received_at,monitoring_area,soil_sensor_status,soil_calibration_status,observed_at_source) "
        "VALUES(?,?,?,?,?,?,?,?,?,'valid','verified','device')",
        ("AGRINURSERY_AI_TEST_DEVICE", "AI-TEST-READING", 28.0, 70.0, 1800, 51.0, timestamp, timestamp, "Main Nursery"),
    )
    db.execute(
        "INSERT INTO ai_predictions(batch_id,predicted_remaining_days,estimated_germination_date,prediction_created_at,model_version,dataset_status,input_features) VALUES(?,?,?,?,?,?,?)",
        (batch_id, 3.0, (now.date() + timedelta(days=3)).isoformat(), timestamp, "historical-model-v1", "REAL_SENSOR_AND_OBSERVATION_DATA", "{}"),
    )

readiness = client.get(f"/api/ai/prediction-readiness?batch_id={batch_id}")
assert readiness.status_code == 200 and readiness.json()["ready"] is True
assert "dataset_status" not in readiness.json()
assert "dataset_status" not in readiness.json()["model"]

prediction = client.post("/api/ai/predict-germination", {"batch_id": batch_id})
assert prediction.status_code == 200, prediction.text
body = prediction.json()
assert body["prediction_label"] == "AI Prediction"
assert body["timing_status"] == "window_passed"
assert body["predicted_total_days_to_germinate"] > 0
assert body["days_since_planting"] == 90
assert body["predicted_remaining_days"] is None
assert body["predicted_germination_count"] is None
assert body["estimated_germination_percentage"] is None
assert body["actual_germinated_count"] == 30 and body["actual_germination_percentage"] == 30.0
assert "dataset_status" not in body

history = client.get("/api/ai/predictions?limit=20")
assert history.status_code == 200
items = history.json()["items"]
assert len(items) == 2, "The new estimate and existing historical record should both be retrievable."
assert all("dataset_status" not in item for item in items)
assert all(item["predicted_germination_count"] is None for item in items)
assert any(item["model_version"] == "historical-model-v1" for item in items)
saved_prediction = next(item for item in items if item["model_version"] == "1.0.0")
assert saved_prediction["timing_status"] == "window_passed"
assert saved_prediction["predicted_remaining_days"] is None

overview = client.get("/api/overview")
assert overview.status_code == 200 and overview.json()["predictions"]
assert all("dataset_status" not in item for item in overview.json()["predictions"])
assert overview.json()["predictions"][0]["timing_status"] == "window_passed"
assert overview.json()["predictions"][0]["predicted_remaining_days"] is None

analytics = client.get("/api/analytics/summary?days=7")
assert analytics.status_code == 200
germination_summary = analytics.json()["germination_predictions"]
assert germination_summary["batch_model_count"] == 2
assert germination_summary["batch_model_average_remaining_days"] == 3.0, "Expired windows must not reduce the average remaining time to zero."

with connection() as db:
    saved = db.execute(
        "SELECT model_version,dataset_status FROM ai_predictions WHERE batch_id=? ORDER BY prediction_id DESC LIMIT 1",
        (batch_id,),
    ).fetchone()
    old = db.execute(
        "SELECT dataset_status FROM ai_predictions WHERE model_version='historical-model-v1'"
    ).fetchone()
    assert saved["model_version"] == "1.0.0"
    assert saved["dataset_status"] == "COLAB_RESEARCH_UNVERIFIED"
    assert old["dataset_status"] == "REAL_SENSOR_AND_OBSERVATION_DATA"

print("PASS: both Random Forest APIs, clean model provenance details, prediction API, database persistence, and historical retrieval.")
TEMP_ROOT.cleanup()
