from pathlib import Path

# Centralized project paths. Change DATASET_PATH here if your repository uses
# a different canonical data location.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
DATASET_FILENAME = "agrinursery_seed_observation_filled_200-v2.csv"
DATASET_PATH = DATA_DIR / DATASET_FILENAME
MODEL_DIR = PROJECT_ROOT / "models"
REPORT_DIR = PROJECT_ROOT / "reports"

BATCH_MODEL_PATH = MODEL_DIR / "rf_batch_germination_estimator.joblib"
CROP_MODEL_PATH = MODEL_DIR / "rf_crop_estimator.joblib"
METRICS_JSON_PATH = REPORT_DIR / "model_evaluation.json"
METRICS_MARKDOWN_PATH = REPORT_DIR / "model_evaluation.md"

EXPECTED_CROPS = ("Tomato", "Lettuce", "Eggplant", "Pechay")
EXPECTED_ROWS = 200
EXPECTED_ROWS_PER_CROP = 50
EXPECTED_TRAY = "A1"
MODEL_VERSION = "agrinursery-dual-random-forest-v2"
METADATA_VERSION = 1

REQUIRED_COLUMNS = (
    "seed_id", "seed_type", "observation_date", "days_since_planting",
    "temperature", "air_humidity", "soil_moisture", "germination_date",
    "variety", "batch_id", "planting_date", "monitoring_area", "tray",
    "recorded_environment", "data_status",
)

NUMERIC_BATCH_FEATURES = ["temperature", "air_humidity", "soil_moisture"]
CATEGORICAL_BATCH_FEATURES = ["seed_type", "variety", "monitoring_area", "tray"]
BATCH_FEATURES = NUMERIC_BATCH_FEATURES + CATEGORICAL_BATCH_FEATURES

NUMERIC_CROP_FEATURES = [
    "days_to_germinate", "days_since_planting", "temperature",
    "air_humidity", "soil_moisture",
]
CATEGORICAL_CROP_FEATURES = ["monitoring_area", "tray", "data_status"]
CROP_FEATURES = NUMERIC_CROP_FEATURES + CATEGORICAL_CROP_FEATURES

FORBIDDEN_RAW_FEATURES = {
    "seed_id", "batch_id", "planting_date", "germination_date",
    "observation_date", "recorded_environment",
}

MODEL_CONTRACTS = {
    BATCH_MODEL_PATH.name: {
        "task": "batch_germination_regression",
        "features": BATCH_FEATURES,
        "estimator": "RandomForestRegressor",
    },
    CROP_MODEL_PATH.name: {
        "task": "crop_type_classification",
        "features": CROP_FEATURES,
        "estimator": "RandomForestClassifier",
    },
}
