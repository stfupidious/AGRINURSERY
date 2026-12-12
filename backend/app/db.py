"""Small SQLite data layer with idempotent initialization and explicit migrations."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .config import settings

DEVICE_BUZZER_MODE_PREFIX = "device_buzzer_mode:"
DEVICE_BUZZER_REVISION_PREFIX = "device_buzzer_revision:"


def device_buzzer_mode_key(device_id: str) -> str:
    return f"{DEVICE_BUZZER_MODE_PREFIX}{device_id}"


def device_buzzer_revision_key(device_id: str) -> str:
    return f"{DEVICE_BUZZER_REVISION_PREFIX}{device_id}"


def device_buzzer_mode(cfg: dict[str, str], device_id: str) -> str:
    mode = cfg.get(device_buzzer_mode_key(device_id), "auto").strip().lower()
    return mode if mode in {"auto", "force_off"} else "auto"


def device_buzzer_revision(cfg: dict[str, str], device_id: str) -> int:
    try:
        return max(0, int(cfg.get(device_buzzer_revision_key(device_id), "0")))
    except (TypeError, ValueError, OverflowError):
        return 0


def ensure_device_buzzer_settings(db: sqlite3.Connection, device_id: str) -> dict[str, str]:
    """Persist the automatic default for each newly configured physical device."""
    now = utc_now()
    db.execute(
        "INSERT OR IGNORE INTO system_settings(setting_name,setting_value,updated_at) VALUES(?,?,?)",
        (device_buzzer_mode_key(device_id), "auto", now),
    )
    db.execute(
        "INSERT OR IGNORE INTO system_settings(setting_name,setting_value,updated_at) VALUES(?,?,?)",
        (device_buzzer_revision_key(device_id), "1", now),
    )
    return get_settings(db)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@contextmanager
def connection() -> Iterator[sqlite3.Connection]:
    path = settings.database_path
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA journal_mode = WAL")
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  user_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
  username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'operator', created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS crops (
  crop_id INTEGER PRIMARY KEY AUTOINCREMENT, crop_name TEXT UNIQUE NOT NULL,
  description TEXT NOT NULL DEFAULT '', supported_varieties TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seedling_batches (
  batch_id INTEGER PRIMARY KEY AUTOINCREMENT, seed_id TEXT UNIQUE NOT NULL,
  crop_id INTEGER NOT NULL REFERENCES crops(crop_id), seed_variety TEXT NOT NULL,
  planting_date TEXT NOT NULL, monitoring_area TEXT NOT NULL,
  tray_identifier TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
  notes TEXT NOT NULL DEFAULT '', seeds_planted INTEGER CHECK(seeds_planted IS NULL OR seeds_planted BETWEEN 1 AND 1000000),
  seeds_germinated INTEGER CHECK(seeds_germinated IS NULL OR seeds_germinated BETWEEN 0 AND 1000000),
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sensor_readings (
  reading_id INTEGER PRIMARY KEY AUTOINCREMENT, device_id TEXT NOT NULL,
  message_id TEXT NOT NULL, temperature REAL, humidity REAL,
  batch_id INTEGER REFERENCES seedling_batches(batch_id) ON DELETE SET NULL,
  soil_raw INTEGER, soil_moisture REAL, observed_at TEXT NOT NULL,
  received_at TEXT NOT NULL, wifi_rssi INTEGER, device_ip TEXT,
  firmware_version TEXT, monitoring_area TEXT NOT NULL DEFAULT '',
  soil_calibration_version INTEGER, soil_moisture_source TEXT NOT NULL DEFAULT 'unknown',
  soil_calibration_status TEXT NOT NULL DEFAULT 'not_configured',
  soil_sensor_status TEXT NOT NULL DEFAULT 'unknown',
  soil_state TEXT NOT NULL DEFAULT 'unknown',
  device_calibration_status TEXT NOT NULL DEFAULT 'unknown',
  device_calibration_version INTEGER,
  device_soil_state TEXT NOT NULL DEFAULT 'unknown',
  soil_probability_dry REAL, soil_probability_moderate REAL, soil_probability_wet REAL,
  soil_prediction_confidence REAL, soil_predicted_condition TEXT,
  soil_prediction_status TEXT NOT NULL DEFAULT 'unavailable_legacy',
  buzzer_on INTEGER,
  observed_at_source TEXT NOT NULL DEFAULT 'device',
  UNIQUE(device_id, message_id)
);
CREATE TABLE IF NOT EXISTS soil_calibration_samples (
  sample_id INTEGER PRIMARY KEY AUTOINCREMENT,
  condition TEXT NOT NULL CHECK(condition IN ('dry','normal','wet')),
  calibration_round INTEGER NOT NULL DEFAULT 1,
  reading_id INTEGER NOT NULL REFERENCES sensor_readings(reading_id) ON DELETE CASCADE,
  soil_raw INTEGER NOT NULL CHECK(soil_raw BETWEEN 0 AND 4095),
  captured_at TEXT NOT NULL,
  operator_confirmed INTEGER NOT NULL CHECK(operator_confirmed IN (0,1)),
  UNIQUE(condition, reading_id)
);
CREATE TABLE IF NOT EXISTS growth_records (
  growth_record_id INTEGER PRIMARY KEY AUTOINCREMENT,
  batch_id INTEGER NOT NULL REFERENCES seedling_batches(batch_id) ON DELETE CASCADE,
  observation_date TEXT NOT NULL, measured_height REAL,
  actual_germination_date TEXT, notes TEXT NOT NULL DEFAULT '',
  temperature REAL, air_humidity REAL, soil_moisture REAL, soil_state TEXT,
  data_status TEXT NOT NULL DEFAULT 'REAL_SENSOR_AND_OBSERVATION_DATA',
  source_note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_predictions (
  prediction_id INTEGER PRIMARY KEY AUTOINCREMENT,
  batch_id INTEGER NOT NULL REFERENCES seedling_batches(batch_id) ON DELETE CASCADE,
  predicted_remaining_days REAL NOT NULL, estimated_germination_date TEXT NOT NULL,
  prediction_created_at TEXT NOT NULL, model_version TEXT NOT NULL,
  dataset_status TEXT NOT NULL, input_features TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pechay_germination_predictions (
  germination_prediction_id INTEGER PRIMARY KEY AUTOINCREMENT,
  reading_id INTEGER NOT NULL UNIQUE REFERENCES sensor_readings(reading_id),
  device_id TEXT NOT NULL,
  observed_at TEXT NOT NULL,
  temperature REAL,
  humidity REAL,
  soil_raw INTEGER,
  soil_state TEXT NOT NULL,
  prediction_status TEXT NOT NULL,
  suitability_category TEXT NOT NULL,
  temperature_assessment TEXT NOT NULL,
  humidity_assessment TEXT NOT NULL,
  soil_moisture_assessment TEXT NOT NULL,
  recommendations TEXT NOT NULL,
  historical_sample_count INTEGER NOT NULL DEFAULT 0,
  prediction_created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plant_germination_requirements (
  plant_id INTEGER PRIMARY KEY REFERENCES crops(crop_id) ON DELETE CASCADE,
  requirements_json TEXT NOT NULL,
  source_note TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plant_germination_predictions (
  plant_prediction_id INTEGER PRIMARY KEY AUTOINCREMENT,
  plant_id INTEGER NOT NULL REFERENCES crops(crop_id),
  reading_id INTEGER NOT NULL REFERENCES sensor_readings(reading_id),
  device_id TEXT NOT NULL,
  observed_at TEXT NOT NULL,
  temperature REAL,
  humidity REAL,
  soil_state TEXT NOT NULL,
  prediction_status TEXT NOT NULL,
  suitability_category TEXT NOT NULL,
  temperature_assessment TEXT NOT NULL,
  humidity_assessment TEXT NOT NULL,
  soil_moisture_assessment TEXT NOT NULL,
  recommendations TEXT NOT NULL,
  requirements_snapshot TEXT NOT NULL DEFAULT '{}',
  historical_sample_count INTEGER NOT NULL DEFAULT 0,
  prediction_created_at TEXT NOT NULL,
  UNIQUE(plant_id, reading_id)
);
CREATE TABLE IF NOT EXISTS germination_estimates (
  estimate_id INTEGER PRIMARY KEY AUTOINCREMENT,
  crop_id INTEGER NOT NULL REFERENCES crops(crop_id),
  crop_name TEXT NOT NULL,
  variety TEXT NOT NULL,
  device_id TEXT NOT NULL,
  reading_id INTEGER NOT NULL REFERENCES sensor_readings(reading_id),
  observed_at TEXT NOT NULL,
  temperature_celsius REAL NOT NULL,
  humidity_percent REAL NOT NULL,
  evaluation_temperature_celsius REAL NOT NULL,
  evaluation_humidity_percent REAL NOT NULL,
  soil_raw INTEGER NOT NULL CHECK(soil_raw BETWEEN 0 AND 4095),
  soil_state TEXT NOT NULL,
  normalized_soil_percent REAL,
  calibrated_soil_percent REAL,
  recent_sample_count INTEGER NOT NULL DEFAULT 1,
  duration_min_days INTEGER NOT NULL,
  duration_max_days INTEGER NOT NULL,
  estimated_date_start TEXT NOT NULL,
  estimated_date_end TEXT NOT NULL,
  suitability_score INTEGER NOT NULL CHECK(suitability_score BETWEEN 0 AND 100),
  suitability_category TEXT NOT NULL,
  temperature_assessment TEXT NOT NULL,
  humidity_assessment TEXT NOT NULL,
  soil_assessment TEXT NOT NULL,
  limitations_json TEXT NOT NULL,
  recommendations_json TEXT NOT NULL,
  source_snapshot_json TEXT NOT NULL,
  method_version TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
  alert_id INTEGER PRIMARY KEY AUTOINCREMENT, alert_type TEXT NOT NULL,
  severity TEXT NOT NULL, message TEXT NOT NULL,
  reading_id INTEGER REFERENCES sensor_readings(reading_id),
  created_at TEXT NOT NULL, acknowledged_at TEXT,
  status TEXT NOT NULL DEFAULT 'open', dedupe_key TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS device_logs (
  log_id INTEGER PRIMARY KEY AUTOINCREMENT, device_id TEXT NOT NULL,
  event_type TEXT NOT NULL, message TEXT NOT NULL, timestamp TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS system_settings (
  setting_id INTEGER PRIMARY KEY AUTOINCREMENT, setting_name TEXT UNIQUE NOT NULL,
  setting_value TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_readings_time ON sensor_readings(observed_at DESC);
CREATE INDEX IF NOT EXISTS idx_readings_device_time ON sensor_readings(device_id, received_at DESC);
CREATE INDEX IF NOT EXISTS idx_calibration_samples_condition ON soil_calibration_samples(condition, sample_id);
CREATE INDEX IF NOT EXISTS idx_batches_area ON seedling_batches(monitoring_area, status);
CREATE INDEX IF NOT EXISTS idx_growth_batch_date ON growth_records(batch_id, observation_date DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_status_date ON alerts(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_predictions_batch_date ON ai_predictions(batch_id, prediction_created_at DESC);
CREATE INDEX IF NOT EXISTS idx_pechay_predictions_time ON pechay_germination_predictions(prediction_created_at DESC);
CREATE INDEX IF NOT EXISTS idx_pechay_predictions_device_time ON pechay_germination_predictions(device_id, observed_at DESC);
CREATE INDEX IF NOT EXISTS idx_plant_germination_history ON plant_germination_predictions(plant_id, observed_at DESC);
CREATE INDEX IF NOT EXISTS idx_germination_estimate_history ON germination_estimates(crop_id, created_at DESC);
"""

DEFAULTS = {
    "nursery_name": "AgriNursery AI",
    "temperature_warning_min": 18,
    "temperature_warning_max": 35,
    "temperature_critical_min": 12,
    "temperature_critical_max": 40,
    "humidity_warning_min": 40,
    "humidity_warning_max": 90,
    "soil_moisture_warning_min": 20,
    "soil_moisture_warning_max": 90,
    "soil_moisture_critical_min": 20,
    "soil_moisture_critical_max": 90,
    "soil_raw_dry": "",
    "soil_raw_moderate": "",
    "soil_raw_wet": "",
    "soil_raw_dry_min": "",
    "soil_raw_dry_max": "",
    "soil_raw_moderate_min": "",
    "soil_raw_moderate_max": "",
    "soil_raw_wet_min": "",
    "soil_raw_wet_max": "",
    "soil_calibration_status": "not_configured",
    "soil_calibration_updated_at": "",
    "soil_calibration_version": 0,
    "soil_calibration_device_id": "",
    "soil_calibration_capture_round": 1,
    "soil_prediction_min_confidence": 85,
    "pechay_temp_favorable_min": 15,
    "pechay_temp_favorable_max": 25,
    "pechay_temp_tolerable_min": 10,
    "pechay_temp_tolerable_max": 26.7,
    "pechay_humidity_reference_min": 55,
    "pechay_humidity_reference_max": 65,
    "humidity_high_threshold": 80,
    "sensor_interval_seconds": 30,
    "buzzer_enabled": "false",
    "monitoring_area": settings.default_monitoring_area,
    "device_id": settings.device_id,
}


def _apply_pipeline_migration_22(db: sqlite3.Connection) -> None:
    """Separate seed registrations from physical batches without dropping rows."""
    # SQLite only permits toggling FK enforcement outside an active transaction.
    # Earlier additive migrations are committed before this table rebuild; this
    # rebuild itself remains atomic and is checked before enforcement is restored.
    db.commit()
    db.execute("PRAGMA foreign_keys=OFF")
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS seed_registry (
              seed_id TEXT PRIMARY KEY,
              crop_id INTEGER NOT NULL REFERENCES crops(crop_id),
              seed_variety TEXT NOT NULL,
              registration_source TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(seed_id,crop_id)
            )
        """)
        existing_batches = db.execute(
            "SELECT seed_id,crop_id,seed_variety,MIN(created_at) AS created_at "
            "FROM seedling_batches GROUP BY seed_id,crop_id,seed_variety ORDER BY seed_id"
        ).fetchall()
        for row in existing_batches:
            existing = db.execute("SELECT crop_id,seed_variety FROM seed_registry WHERE seed_id=?", (row["seed_id"],)).fetchone()
            if existing and (existing["crop_id"] != row["crop_id"] or existing["seed_variety"] != row["seed_variety"]):
                raise RuntimeError(f"Seed ID {row['seed_id']} is registered to conflicting crops or varieties.")
            db.execute(
                "INSERT OR IGNORE INTO seed_registry(seed_id,crop_id,seed_variety,registration_source,created_at) VALUES(?,?,?,?,?)",
                (row["seed_id"], row["crop_id"], row["seed_variety"], "MIGRATED_EXISTING_REGISTRATION", row["created_at"] or utc_now()),
            )
        if not existing_batches and db.execute("SELECT COUNT(*) FROM seed_registry").fetchone()[0] == 0:
            official = {
                "Tomato": ("01", "Roma VF"),
                "Pechay": ("02", "Native Pechay"),
                "Lettuce": ("03", "Green Leaf Lettuce"),
                "Eggplant": ("04", "Long Purple Eggplant"),
            }
            for crop_name, (seed_id, variety) in official.items():
                crop = db.execute("SELECT crop_id FROM crops WHERE lower(crop_name)=lower(?)", (crop_name,)).fetchone()
                if crop:
                    db.execute(
                        "INSERT INTO seed_registry(seed_id,crop_id,seed_variety,registration_source,created_at) VALUES(?,?,?,?,?)",
                        (seed_id, crop["crop_id"], variety, "USER_SUPPLIED_CROP_REGISTER", utc_now()),
                    )

        db.execute("""
            CREATE TABLE seedling_batches_v22 (
              batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
              seed_id TEXT NOT NULL,
              crop_id INTEGER NOT NULL REFERENCES crops(crop_id),
              seed_variety TEXT NOT NULL,
              planting_date TEXT NOT NULL,
              monitoring_area TEXT NOT NULL,
              tray_identifier TEXT NOT NULL,
              status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','completed','archived')),
              notes TEXT NOT NULL DEFAULT '',
              seeds_planted INTEGER CHECK(seeds_planted IS NULL OR seeds_planted BETWEEN 1 AND 1000000),
              seeds_germinated INTEGER CHECK(seeds_germinated IS NULL OR seeds_germinated BETWEEN 0 AND 1000000),
              created_at TEXT NOT NULL,
              data_source TEXT NOT NULL DEFAULT 'OPERATOR_REGISTERED',
              dataset_mode TEXT NOT NULL DEFAULT 'production',
              FOREIGN KEY(seed_id,crop_id) REFERENCES seed_registry(seed_id,crop_id)
            )
        """)
        db.execute("""
            INSERT INTO seedling_batches_v22(
              batch_id,seed_id,crop_id,seed_variety,planting_date,monitoring_area,tray_identifier,
              status,notes,seeds_planted,seeds_germinated,created_at,data_source,dataset_mode
            )
            SELECT batch_id,seed_id,crop_id,seed_variety,planting_date,monitoring_area,tray_identifier,
                   status,notes,seeds_planted,seeds_germinated,created_at,'MIGRATED_EXISTING_BATCH','production'
            FROM seedling_batches ORDER BY batch_id
        """)
        db.execute("DROP TABLE seedling_batches")
        db.execute("ALTER TABLE seedling_batches_v22 RENAME TO seedling_batches")
        db.execute("CREATE INDEX IF NOT EXISTS idx_batches_area ON seedling_batches(monitoring_area,status)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_batches_seed_crop ON seedling_batches(seed_id,crop_id,batch_id)")
        db.execute("UPDATE sqlite_sequence SET seq=(SELECT COALESCE(MAX(batch_id),0) FROM seedling_batches) WHERE name='seedling_batches'")
        if not db.execute("SELECT 1 FROM sqlite_sequence WHERE name='seedling_batches'").fetchone():
            db.execute("INSERT INTO sqlite_sequence(name,seq) VALUES('seedling_batches',(SELECT COALESCE(MAX(batch_id),0) FROM seedling_batches))")

        growth_columns = {row["name"] for row in db.execute("PRAGMA table_info(growth_records)")}
        for name, definition in {
            "soil_raw": "INTEGER CHECK(soil_raw IS NULL OR soil_raw BETWEEN 0 AND 4095)",
            "soil_state_source": "TEXT NOT NULL DEFAULT 'unknown'",
            "measurement_scope": "TEXT NOT NULL DEFAULT 'unknown'",
            "association_source": "TEXT NOT NULL DEFAULT ''",
            "associated_at": "TEXT",
            "source_record_id": "TEXT",
            "dataset_mode": "TEXT NOT NULL DEFAULT 'production'",
        }.items():
            if name not in growth_columns:
                db.execute(f"ALTER TABLE growth_records ADD COLUMN {name} {definition}")

        reading_columns = {row["name"] for row in db.execute("PRAGMA table_info(sensor_readings)")}
        for name, definition in {
            "dataset_mode": "TEXT NOT NULL DEFAULT 'production'",
            "record_scope": "TEXT NOT NULL DEFAULT 'unknown'",
            "source_record_id": "TEXT",
            "source_provenance": "TEXT NOT NULL DEFAULT ''",
            "batch_id": "INTEGER REFERENCES seedling_batches(batch_id) ON DELETE SET NULL",
        }.items():
            if name not in reading_columns:
                db.execute(f"ALTER TABLE sensor_readings ADD COLUMN {name} {definition}")
        db.execute("UPDATE sensor_readings SET record_scope='shared_nursery' WHERE record_scope='unknown' AND trim(monitoring_area)!=''")

        db.execute("""
            CREATE TABLE IF NOT EXISTS batch_germination_outcomes (
              batch_id INTEGER PRIMARY KEY REFERENCES seedling_batches(batch_id) ON DELETE CASCADE,
              actual_first_germination_date TEXT NOT NULL,
              verification_status TEXT NOT NULL CHECK(verification_status IN ('verified','needs_review')),
              source_note TEXT NOT NULL,
              recorded_by TEXT NOT NULL,
              recorded_at TEXT NOT NULL,
              updated_at TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS batch_germination_outcome_audit (
              audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
              batch_id INTEGER NOT NULL REFERENCES seedling_batches(batch_id) ON DELETE CASCADE,
              action TEXT NOT NULL CHECK(action IN ('migrated','recorded','verified','corrected')),
              previous_date TEXT,
              new_date TEXT NOT NULL,
              changed_by TEXT NOT NULL,
              source_note TEXT NOT NULL,
              correction_reason TEXT NOT NULL DEFAULT '',
              changed_at TEXT NOT NULL
            )
        """)
        legacy_outcomes = db.execute(
            "SELECT batch_id,MIN(actual_germination_date) AS germination_date, "
            "MIN(source_note) AS source_note FROM growth_records "
            "WHERE actual_germination_date IS NOT NULL GROUP BY batch_id"
        ).fetchall()
        for row in legacy_outcomes:
            if not db.execute("SELECT 1 FROM batch_germination_outcomes WHERE batch_id=?", (row["batch_id"],)).fetchone():
                now = utc_now()
                db.execute(
                    "INSERT INTO batch_germination_outcomes(batch_id,actual_first_germination_date,verification_status,source_note,recorded_by,recorded_at,updated_at) VALUES(?,?,'needs_review',?,'migration',?,?)",
                    (row["batch_id"], row["germination_date"], "Migrated legacy outcome; verify that this is the first observed germination before training. " + (row["source_note"] or ""), now, now),
                )
                db.execute(
                    "INSERT INTO batch_germination_outcome_audit(batch_id,action,previous_date,new_date,changed_by,source_note,changed_at) VALUES(?,'migrated',NULL,?,'migration',?,?)",
                    (row["batch_id"], row["germination_date"], row["source_note"] or "Legacy growth record", now),
                )

        db.execute("""
            CREATE TABLE IF NOT EXISTS dataset_imports (
              import_id INTEGER PRIMARY KEY AUTOINCREMENT,
              source_file TEXT NOT NULL,
              source_sha256 TEXT NOT NULL,
              dataset_mode TEXT NOT NULL CHECK(dataset_mode='production'),
              source_timezone TEXT NOT NULL,
              imported_by TEXT NOT NULL,
              imported_at TEXT NOT NULL,
              total_rows INTEGER NOT NULL,
              inserted_rows INTEGER NOT NULL,
              duplicate_rows INTEGER NOT NULL,
              partial_rows INTEGER NOT NULL,
              UNIQUE(source_sha256,dataset_mode)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS dataset_import_records (
              import_record_id INTEGER PRIMARY KEY AUTOINCREMENT,
              import_id INTEGER NOT NULL REFERENCES dataset_imports(import_id) ON DELETE CASCADE,
              source_record_id TEXT NOT NULL,
              source_line_number INTEGER,
              import_status TEXT NOT NULL CHECK(import_status IN ('imported','duplicate')),
              sensor_reading_id INTEGER REFERENCES sensor_readings(reading_id),
              raw_record_json TEXT NOT NULL,
              detail TEXT NOT NULL DEFAULT '',
              UNIQUE(import_id,source_record_id)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS model_training_runs (
              run_id INTEGER PRIMARY KEY AUTOINCREMENT,
              dataset_mode TEXT NOT NULL CHECK(dataset_mode IN ('simulation','production')),
              status TEXT NOT NULL,
              started_at TEXT NOT NULL,
              finished_at TEXT,
              dataset_id TEXT NOT NULL DEFAULT '',
              details_json TEXT NOT NULL DEFAULT '{}'
            )
        """)
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_sensor_source_record ON sensor_readings(device_id,source_record_id) WHERE source_record_id IS NOT NULL")
        db.execute("CREATE INDEX IF NOT EXISTS idx_sensor_mode_scope_time ON sensor_readings(dataset_mode,record_scope,observed_at DESC)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_sensor_batch_time ON sensor_readings(batch_id,observed_at DESC,received_at DESC)")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_growth_source_record ON growth_records(source_record_id) WHERE source_record_id IS NOT NULL")
        db.execute("CREATE INDEX IF NOT EXISTS idx_outcomes_status ON batch_germination_outcomes(verification_status,batch_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_import_records_source ON dataset_import_records(source_record_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_training_runs_mode_time ON model_training_runs(dataset_mode,started_at DESC)")

        violations = db.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(f"Pipeline migration would leave {len(violations)} foreign-key violations.")
        db.execute("INSERT INTO schema_migrations(version,applied_at) VALUES(22,?)", (utc_now(),))
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.execute("PRAGMA foreign_keys=ON")


def initialize_database() -> None:
    with connection() as db:
        db.executescript(SCHEMA)
        reading_columns = {row["name"] for row in db.execute("PRAGMA table_info(sensor_readings)")}
        migrations = {
            "monitoring_area": "TEXT NOT NULL DEFAULT ''",
            "soil_calibration_version": "INTEGER",
            "soil_moisture_source": "TEXT NOT NULL DEFAULT 'unknown'",
            "observed_at_source": "TEXT NOT NULL DEFAULT 'legacy_unknown'",
        }
        for column, definition in migrations.items():
            if column not in reading_columns:
                db.execute(f"ALTER TABLE sensor_readings ADD COLUMN {column} {definition}")
        db.execute("CREATE INDEX IF NOT EXISTS idx_readings_area_device_time ON sensor_readings(monitoring_area, device_id, received_at DESC)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_readings_device_area_observed ON sensor_readings(device_id, monitoring_area, observed_at)")
        now = utc_now()
        db.execute("INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(1, ?)", (now,))
        db.execute("INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES(2, ?)", (now,))
        reading_columns = {row["name"] for row in db.execute("PRAGMA table_info(sensor_readings)")}
        reading_metadata = {
            "soil_calibration_status": "TEXT NOT NULL DEFAULT 'not_configured'",
            "soil_sensor_status": "TEXT NOT NULL DEFAULT 'unknown'",
            "soil_state": "TEXT NOT NULL DEFAULT 'unknown'",
            "device_calibration_status": "TEXT NOT NULL DEFAULT 'unknown'",
            "device_calibration_version": "INTEGER",
        }
        for column, definition in reading_metadata.items():
            if column not in reading_columns:
                db.execute(f"ALTER TABLE sensor_readings ADD COLUMN {column} {definition}")
        migration = db.execute("SELECT 1 FROM schema_migrations WHERE version=3").fetchone()
        for name in ("Tomato", "Eggplant", "Lettuce", "Pechay"):
            db.execute(
                "INSERT OR IGNORE INTO crops(crop_name, description, supported_varieties, created_at) VALUES (?, ?, '[]', ?)",
                (name, f"Seedling batches for {name.lower()}.", now),
            )
        for key, value in DEFAULTS.items():
            db.execute(
                "INSERT OR IGNORE INTO system_settings(setting_name, setting_value, updated_at) VALUES (?, ?, ?)",
                (key, str(value), now),
            )
        cfg = get_settings(db)
        if migration is None:
            # The fixed reference scale is defined in the shared sensor
            # service; legacy saved calibration metadata stays audit-only.
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(3, ?)", (now,))
            cfg = get_settings(db)
        if (
            cfg.get("soil_calibration_status") == "not_configured"
            and cfg.get("soil_raw_dry")
            and cfg.get("soil_raw_wet")
        ):
            # Older installations allowed direct endpoint entry. Keep those
            # values visible, but require sample review before using them.
            put_setting(db, "soil_calibration_status", "needs_review")

        migration_v4 = db.execute("SELECT 1 FROM schema_migrations WHERE version=4").fetchone()
        if migration_v4 is None:
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(4, ?)", (now,))

        migration_v5 = db.execute("SELECT 1 FROM schema_migrations WHERE version=5").fetchone()
        if migration_v5 is None:
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(5, ?)", (now,))

        migration_v6 = db.execute("SELECT 1 FROM schema_migrations WHERE version=6").fetchone()
        if migration_v6 is None:
            reading_columns = {row["name"] for row in db.execute("PRAGMA table_info(sensor_readings)")}
            probability_columns = {
                "soil_probability_dry": "REAL",
                "soil_probability_moderate": "REAL",
                "soil_probability_wet": "REAL",
                "soil_prediction_confidence": "REAL",
                "soil_predicted_condition": "TEXT",
                "soil_prediction_status": "TEXT NOT NULL DEFAULT 'unavailable_legacy'",
            }
            for column, definition in probability_columns.items():
                if column not in reading_columns:
                    db.execute(f"ALTER TABLE sensor_readings ADD COLUMN {column} {definition}")
            db.execute(
                "INSERT OR IGNORE INTO system_settings(setting_name, setting_value, updated_at) VALUES(?,?,?)",
                ("soil_prediction_min_confidence", "85", now),
            )
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(6, ?)", (now,))

        migration_v7 = db.execute("SELECT 1 FROM schema_migrations WHERE version=7").fetchone()
        if migration_v7 is None:
            reading_columns = {row["name"] for row in db.execute("PRAGMA table_info(sensor_readings)")}
            if "device_soil_state" not in reading_columns:
                db.execute("ALTER TABLE sensor_readings ADD COLUMN device_soil_state TEXT NOT NULL DEFAULT 'unknown'")
            # Copy the pre-migration condition into diagnostic metadata. The
            # original historical category stays intact; API responses derive
            # the current classification from raw ADC without rewriting rows.
            db.execute("UPDATE sensor_readings SET device_soil_state=soil_state WHERE device_soil_state='unknown' AND soil_state!='unknown'")
            for key, value in {
                "pechay_temp_favorable_min": "15",
                "pechay_temp_favorable_max": "25",
                "pechay_temp_tolerable_min": "10",
                "pechay_temp_tolerable_max": "26.7",
                "pechay_humidity_reference_min": "55",
                "pechay_humidity_reference_max": "65",
            }.items():
                db.execute(
                    "INSERT OR IGNORE INTO system_settings(setting_name, setting_value, updated_at) VALUES(?,?,?)",
                    (key, value, now),
                )
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(7, ?)", (now,))

        migration_v8 = db.execute("SELECT 1 FROM schema_migrations WHERE version=8").fetchone()
        if migration_v8 is None:
            # Version 8 introduced the legacy Pechay history table. Shared
            # plant history is backfilled by migration 10 after profiles exist.
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(8, ?)", (utc_now(),))

        migration_v9 = db.execute("SELECT 1 FROM schema_migrations WHERE version=9").fetchone()
        if migration_v9 is None:
            # Move existing Pechay references onto its plant profile. Other
            # registered plants intentionally remain unconfigured until an
            # operator supplies plant-specific requirements.
            cfg = get_settings(db)
            pechay = db.execute("SELECT crop_id FROM crops WHERE lower(crop_name)='pechay'").fetchone()
            if pechay:
                try:
                    req = {
                        "temperature": {
                            "minimum_celsius": float(cfg["pechay_temp_tolerable_min"]),
                            "maximum_celsius": float(cfg["pechay_temp_tolerable_max"]),
                            "preferred_minimum_celsius": float(cfg["pechay_temp_favorable_min"]),
                            "preferred_maximum_celsius": float(cfg["pechay_temp_favorable_max"]),
                        },
                        "humidity": {
                            "minimum_percent": float(cfg["pechay_humidity_reference_min"]),
                            "maximum_percent": float(cfg["pechay_humidity_reference_max"]),
                            "required": False,
                        },
                        "soil_moisture": {"preferred_condition": "MODERATELY MOIST"},
                        "additional_requirements": [],
                    }
                    if (
                        req["temperature"]["minimum_celsius"] >= req["temperature"]["maximum_celsius"]
                        or req["temperature"]["preferred_minimum_celsius"] >= req["temperature"]["preferred_maximum_celsius"]
                        or req["humidity"]["minimum_percent"] >= req["humidity"]["maximum_percent"]
                    ):
                        raise ValueError("Invalid legacy Pechay reference ranges")
                    db.execute(
                        "INSERT OR IGNORE INTO plant_germination_requirements(plant_id,requirements_json,source_note,updated_at) VALUES(?,?,?,?)",
                        (
                            pechay["crop_id"],
                            json.dumps(req),
                            "Migrated from the existing Pechay reference settings. Temperature references are documented in docs/PLANT_GERMINATION.md; humidity is an optional experimental context only.",
                            now,
                        ),
                    )
                except (KeyError, TypeError, ValueError):
                    # Keep Pechay visible but unconfigured if its legacy
                    # operator-entered settings are invalid.
                    pass

            db.execute(
                """INSERT OR IGNORE INTO plant_germination_predictions(
                    plant_id,reading_id,device_id,observed_at,temperature,humidity,soil_state,
                    prediction_status,suitability_category,temperature_assessment,humidity_assessment,
                    soil_moisture_assessment,recommendations,requirements_snapshot,
                    historical_sample_count,prediction_created_at
                )
                SELECT c.crop_id,p.reading_id,p.device_id,p.observed_at,p.temperature,p.humidity,p.soil_state,
                    p.prediction_status,p.suitability_category,p.temperature_assessment,p.humidity_assessment,
                    p.soil_moisture_assessment,p.recommendations,'{}',p.historical_sample_count,p.prediction_created_at
                FROM pechay_germination_predictions p
                JOIN crops c ON lower(c.crop_name)='pechay'"""
            )
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(9, ?)", (utc_now(),))

        migration_v10 = db.execute("SELECT 1 FROM schema_migrations WHERE version=10").fetchone()
        if migration_v10 is None:
            # Create shared history for every registered plant and every
            # existing reading, without overwriting already-copied Pechay
            # assessments or assigning unconfigured plants invented ranges.
            from .services.plant_germination import assess_and_store_plant

            plants = [dict(row) for row in db.execute("SELECT crop_id,crop_name FROM crops ORDER BY crop_id").fetchall()]
            readings = [dict(row) for row in db.execute("SELECT * FROM sensor_readings ORDER BY observed_at ASC,reading_id ASC").fetchall()]
            existing = {
                (row["plant_id"], row["reading_id"])
                for row in db.execute("SELECT plant_id,reading_id FROM plant_germination_predictions").fetchall()
            }
            for reading in readings:
                for plant in plants:
                    key = (plant["crop_id"], reading["reading_id"])
                    if key not in existing:
                        assess_and_store_plant(db, plant, reading)
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(10, ?)", (utc_now(),))

        migration_v11 = db.execute("SELECT 1 FROM schema_migrations WHERE version=11").fetchone()
        if migration_v11 is None:
            # New firmware runs autonomously by default. The legacy boolean is
            # retained for compatibility but never controls soil-alert mode.
            cfg = get_settings(db)
            device_id = cfg.get("device_id", settings.device_id).strip()
            db.execute(
                "INSERT OR IGNORE INTO system_settings(setting_name,setting_value,updated_at) VALUES(?,?,?)",
                (device_buzzer_mode_key(device_id), "auto", utc_now()),
            )
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(11, ?)", (utc_now(),))

        migration_v12 = db.execute("SELECT applied_at FROM schema_migrations WHERE version=12").fetchone()
        if migration_v12 is None:
            cfg = get_settings(db)
            device_id = cfg.get("device_id", settings.device_id).strip()
            mode_key = device_buzzer_mode_key(device_id)
            mode_row = db.execute(
                "SELECT setting_value,updated_at FROM system_settings WHERE setting_name=?",
                (mode_key,),
            ).fetchone()
            legacy_disabled = cfg.get("buzzer_enabled", "false").strip().lower() != "true"
            v11 = db.execute("SELECT applied_at FROM schema_migrations WHERE version=11").fetchone()
            # Correct only the exact legacy value seeded by the earlier v11
            # migration. Preserve any later, explicit website mute command.
            if (
                mode_row
                and mode_row["setting_value"].strip().lower() == "force_off"
                and legacy_disabled
                and v11
                and mode_row["updated_at"] <= v11["applied_at"]
            ):
                db.execute(
                    "UPDATE system_settings SET setting_value='auto',updated_at=? WHERE setting_name=?",
                    (utc_now(), mode_key),
                )
            db.execute(
                "INSERT OR IGNORE INTO system_settings(setting_name,setting_value,updated_at) VALUES(?,?,?)",
                (mode_key, "auto", utc_now()),
            )
            db.execute(
                "INSERT OR IGNORE INTO system_settings(setting_name,setting_value,updated_at) VALUES(?,?,?)",
                (device_buzzer_revision_key(device_id), "1", utc_now()),
            )
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(12, ?)", (utc_now(),))

        migration_v13 = db.execute("SELECT 1 FROM schema_migrations WHERE version=13").fetchone()
        if migration_v13 is None:
            reading_columns = {row["name"] for row in db.execute("PRAGMA table_info(sensor_readings)")}
            if "buzzer_on" not in reading_columns:
                db.execute("ALTER TABLE sensor_readings ADD COLUMN buzzer_on INTEGER")
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(13, ?)", (utc_now(),))

        migration_v14 = db.execute("SELECT 1 FROM schema_migrations WHERE version=14").fetchone()
        if migration_v14 is None:
            growth_columns = {row["name"] for row in db.execute("PRAGMA table_info(growth_records)")}
            if "soil_state" not in growth_columns:
                db.execute("ALTER TABLE growth_records ADD COLUMN soil_state TEXT")
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(14, ?)", (utc_now(),))

        migration_v15 = db.execute("SELECT 1 FROM schema_migrations WHERE version=15").fetchone()
        if migration_v15 is None:
            # Legacy soil_state values are retained. Live API projections
            # re-derive the category from soil_raw using the active scale.
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(15, ?)", (utc_now(),))

        migration_v16 = db.execute("SELECT 1 FROM schema_migrations WHERE version=16").fetchone()
        if migration_v16 is None:
            # Do not rewrite historic categories; derived API fields are
            # calculated from the raw sample at read time.
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(16, ?)", (utc_now(),))

        migration_v17 = db.execute("SELECT 1 FROM schema_migrations WHERE version=17").fetchone()
        if migration_v17 is None:
            batch_columns = {row["name"] for row in db.execute("PRAGMA table_info(seedling_batches)")}
            if "seeds_planted" not in batch_columns:
                db.execute("ALTER TABLE seedling_batches ADD COLUMN seeds_planted INTEGER")
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(17, ?)", (utc_now(),))

        migration_v18 = db.execute("SELECT 1 FROM schema_migrations WHERE version=18").fetchone()
        if migration_v18 is None:
            # Preserve historical reading fields. The API derives soil
            # percentage and classification without in-place data changes.
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(18, ?)", (utc_now(),))

        migration_v19 = db.execute("SELECT 1 FROM schema_migrations WHERE version=19").fetchone()
        if migration_v19 is None:
            batch_columns = {row["name"] for row in db.execute("PRAGMA table_info(seedling_batches)")}
            if "seeds_germinated" not in batch_columns:
                db.execute(
                    "ALTER TABLE seedling_batches ADD COLUMN seeds_germinated INTEGER "
                    "CHECK(seeds_germinated IS NULL OR seeds_germinated BETWEEN 0 AND 1000000)"
                )
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(19, ?)", (utc_now(),))

        migration_v20 = db.execute("SELECT 1 FROM schema_migrations WHERE version=20").fetchone()
        if migration_v20 is None:
            estimate_columns = {
                row["name"]: row for row in db.execute("PRAGMA table_info(germination_estimates)")
            }
            if (
                "calibrated_soil_percent" not in estimate_columns
                or "normalized_soil_percent" not in estimate_columns
                or estimate_columns["normalized_soil_percent"]["notnull"]
            ):
                # Preserve old rows, but keep their former uncalibrated ADC
                # index separate from future calibration-derived values.
                db.execute("ALTER TABLE germination_estimates RENAME TO germination_estimates_legacy_v20")
                db.execute("""
                    CREATE TABLE germination_estimates (
                      estimate_id INTEGER PRIMARY KEY AUTOINCREMENT,
                      crop_id INTEGER NOT NULL REFERENCES crops(crop_id),
                      crop_name TEXT NOT NULL,
                      variety TEXT NOT NULL,
                      device_id TEXT NOT NULL,
                      reading_id INTEGER NOT NULL REFERENCES sensor_readings(reading_id),
                      observed_at TEXT NOT NULL,
                      temperature_celsius REAL NOT NULL,
                      humidity_percent REAL NOT NULL,
                      evaluation_temperature_celsius REAL NOT NULL,
                      evaluation_humidity_percent REAL NOT NULL,
                      soil_raw INTEGER NOT NULL CHECK(soil_raw BETWEEN 0 AND 4095),
                      soil_state TEXT NOT NULL,
                      normalized_soil_percent REAL,
                      calibrated_soil_percent REAL,
                      recent_sample_count INTEGER NOT NULL DEFAULT 1,
                      duration_min_days INTEGER NOT NULL,
                      duration_max_days INTEGER NOT NULL,
                      estimated_date_start TEXT NOT NULL,
                      estimated_date_end TEXT NOT NULL,
                      suitability_score INTEGER NOT NULL CHECK(suitability_score BETWEEN 0 AND 100),
                      suitability_category TEXT NOT NULL,
                      temperature_assessment TEXT NOT NULL,
                      humidity_assessment TEXT NOT NULL,
                      soil_assessment TEXT NOT NULL,
                      limitations_json TEXT NOT NULL,
                      recommendations_json TEXT NOT NULL,
                      source_snapshot_json TEXT NOT NULL,
                      method_version TEXT NOT NULL,
                      created_at TEXT NOT NULL
                    )
                """)
                db.execute("""
                    INSERT INTO germination_estimates(
                      estimate_id,crop_id,crop_name,variety,device_id,reading_id,observed_at,
                      temperature_celsius,humidity_percent,evaluation_temperature_celsius,
                      evaluation_humidity_percent,soil_raw,soil_state,normalized_soil_percent,
                      calibrated_soil_percent,recent_sample_count,duration_min_days,duration_max_days,
                      estimated_date_start,estimated_date_end,suitability_score,suitability_category,
                      temperature_assessment,humidity_assessment,soil_assessment,limitations_json,
                      recommendations_json,source_snapshot_json,method_version,created_at
                    )
                    SELECT estimate_id,crop_id,crop_name,variety,device_id,reading_id,observed_at,
                      temperature_celsius,humidity_percent,evaluation_temperature_celsius,
                      evaluation_humidity_percent,soil_raw,soil_state,normalized_soil_percent,NULL,
                      recent_sample_count,duration_min_days,duration_max_days,estimated_date_start,
                      estimated_date_end,suitability_score,suitability_category,temperature_assessment,
                      humidity_assessment,soil_assessment,limitations_json,recommendations_json,
                      source_snapshot_json,method_version,created_at
                    FROM germination_estimates_legacy_v20
                """)
                db.execute("DROP TABLE germination_estimates_legacy_v20")
                db.execute(
                    "CREATE INDEX IF NOT EXISTS idx_germination_estimate_history "
                    "ON germination_estimates(crop_id, created_at DESC)"
                )
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(20, ?)", (utc_now(),))

        migration_v21 = db.execute("SELECT 1 FROM schema_migrations WHERE version=21").fetchone()
        if migration_v21 is None:
            prediction_columns = {row["name"] for row in db.execute("PRAGMA table_info(ai_predictions)")}
            for name, definition in {
                "sensor_reading_id": "INTEGER REFERENCES sensor_readings(reading_id)",
                "sensor_observed_at": "TEXT",
                "monitoring_area": "TEXT",
            }.items():
                if name not in prediction_columns:
                    db.execute(f"ALTER TABLE ai_predictions ADD COLUMN {name} {definition}")
            db.execute("INSERT INTO schema_migrations(version, applied_at) VALUES(21, ?)", (utc_now(),))

        migration_v22 = db.execute("SELECT 1 FROM schema_migrations WHERE version=22").fetchone()
        if migration_v22 is None:
            _apply_pipeline_migration_22(db)

        migration_v23 = db.execute("SELECT 1 FROM schema_migrations WHERE version=23").fetchone()
        if migration_v23 is None:
            _apply_synthetic_dataset_migration_23(db)

        migration_v24 = db.execute("SELECT 1 FROM schema_migrations WHERE version=24").fetchone()
        if migration_v24 is None:
            reading_columns = {row["name"] for row in db.execute("PRAGMA table_info(sensor_readings)")}
            if "batch_id" not in reading_columns:
                db.execute(
                    "ALTER TABLE sensor_readings ADD COLUMN batch_id "
                    "INTEGER REFERENCES seedling_batches(batch_id) ON DELETE SET NULL"
                )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_sensor_batch_time "
                "ON sensor_readings(batch_id,observed_at DESC,received_at DESC)"
            )
            db.execute("INSERT INTO schema_migrations(version,applied_at) VALUES(24,?)", (utc_now(),))


def _apply_synthetic_dataset_migration_23(db: sqlite3.Connection) -> None:
    """Store imported synthetic packages in tables isolated from nursery records."""
    db.commit()
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("""
            CREATE TABLE IF NOT EXISTS synthetic_dataset_imports (
              dataset_id TEXT PRIMARY KEY,
              package_sha256 TEXT NOT NULL UNIQUE,
              package_name TEXT NOT NULL,
              data_status TEXT NOT NULL CHECK(data_status='SYNTHETIC_SIMULATED_NOT_REAL'),
              imported_by TEXT NOT NULL,
              imported_at TEXT NOT NULL,
              batch_count INTEGER NOT NULL,
              training_record_count INTEGER NOT NULL,
              sensor_observation_count INTEGER NOT NULL,
              source_files_json TEXT NOT NULL,
              summary_json TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS synthetic_batch_register (
              dataset_id TEXT NOT NULL REFERENCES synthetic_dataset_imports(dataset_id) ON DELETE CASCADE,
              batch_id TEXT NOT NULL,
              seed_id TEXT NOT NULL,
              seed_type TEXT NOT NULL,
              variety TEXT NOT NULL,
              planting_date TEXT NOT NULL,
              monitoring_area TEXT NOT NULL,
              tray TEXT NOT NULL,
              actual_germination_date TEXT,
              recorded_environment TEXT NOT NULL,
              notes TEXT NOT NULL,
              data_status TEXT NOT NULL CHECK(data_status='SYNTHETIC_SIMULATED_NOT_REAL'),
              raw_record_json TEXT NOT NULL,
              PRIMARY KEY(dataset_id,batch_id)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS synthetic_training_rows (
              dataset_id TEXT NOT NULL,
              batch_id TEXT NOT NULL,
              observation_date TEXT NOT NULL,
              days_since_planting INTEGER NOT NULL,
              temperature REAL NOT NULL,
              air_humidity REAL NOT NULL,
              soil_moisture REAL NOT NULL,
              germination_date TEXT,
              data_status TEXT NOT NULL CHECK(data_status='SYNTHETIC_SIMULATED_NOT_REAL'),
              raw_record_json TEXT NOT NULL,
              PRIMARY KEY(dataset_id,batch_id),
              FOREIGN KEY(dataset_id,batch_id) REFERENCES synthetic_batch_register(dataset_id,batch_id) ON DELETE CASCADE
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS synthetic_sensor_observations (
              dataset_id TEXT NOT NULL,
              batch_id TEXT NOT NULL,
              seed_id TEXT NOT NULL,
              seed_type TEXT NOT NULL,
              variety TEXT NOT NULL,
              observation_date TEXT NOT NULL,
              days_since_planting INTEGER NOT NULL,
              temperature REAL NOT NULL,
              air_humidity REAL NOT NULL,
              soil_moisture REAL NOT NULL,
              germination_observed INTEGER NOT NULL CHECK(germination_observed IN (0,1)),
              data_status TEXT NOT NULL CHECK(data_status='SYNTHETIC_SIMULATED_NOT_REAL'),
              source_note TEXT NOT NULL,
              raw_record_json TEXT NOT NULL,
              PRIMARY KEY(dataset_id,batch_id,observation_date),
              FOREIGN KEY(dataset_id,batch_id) REFERENCES synthetic_batch_register(dataset_id,batch_id) ON DELETE CASCADE
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_synthetic_batch_crop ON synthetic_batch_register(dataset_id,seed_type,batch_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_synthetic_observation_time ON synthetic_sensor_observations(dataset_id,batch_id,observation_date)")
        db.execute("INSERT INTO schema_migrations(version,applied_at) VALUES(23,?)", (utc_now(),))
        db.commit()
    except Exception:
        db.rollback()
        raise


def rows_as_dicts(rows: list[sqlite3.Row]) -> list[dict]:
    return [dict(row) for row in rows]


def get_settings(db: sqlite3.Connection) -> dict[str, str]:
    return {row["setting_name"]: row["setting_value"] for row in db.execute("SELECT * FROM system_settings")}


def put_setting(db: sqlite3.Connection, key: str, value: str) -> None:
    db.execute(
        "INSERT INTO system_settings(setting_name, setting_value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(setting_name) DO UPDATE SET setting_value=excluded.setting_value, updated_at=excluded.updated_at",
        (key, str(value), utc_now()),
    )
