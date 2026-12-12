# AgriNursery dual Random Forest pipeline

## Canonical dataset

The training pipeline reads the repository dataset at `backend/data/agrinursery_seed_observation_filled_200-v2.csv`. Its path is centralized as `DATASET_PATH` in `backend/agrinursery_ml/config.py`, which the API also imports.

At load time, `backend/agrinursery_ml/train.py` verifies the exact 15-column schema, 200 total rows, 50 rows for each of Tomato, Lettuce, Eggplant, and Pechay, tray `A1` throughout, no blank or null fields, valid dates and finite numeric values. It computes `days_to_germinate` as germination date minus planting date and requires a positive duration. It also checks that `days_since_planting` agrees with the observation and planting dates.

The JSON `recorded_environment` field is parsed for provenance warnings and excluded from both models. The pipeline also excludes `seed_id`, `batch_id`, and all raw dates from model inputs.

## Important data limitation

The supplied rows have complete fields, but the environment metadata for each row says `measurement_scope=shared_nursery` and `association_source=nursery_assignment_to_seed_batch`. Its source note says the ESP32 reading was not measured for that individual batch. All observation dates also occur after the listed germination dates.

The reported evaluation measures how these models fit this dataset. It does not show that they can forecast germination before it happens or identify crop type from prospective batch conditions. The artifacts are available for experimental estimates and clearly report synthetic/curated training provenance; status and inference responses set `production_eligible: false` and `real_world_validated: false`. The separate production-readiness gate remains in place.

## Models and validation

Both pipelines use passthrough numeric columns and `OneHotEncoder(handle_unknown="ignore", sparse_output=False)` for categorical columns. Each uses an 80/20 holdout split with `random_state=42` and crop-stratified sampling.

### Germination duration regressor

- Target: `days_to_germinate`
- Numeric inputs: `temperature`, `air_humidity`, `soil_moisture`
- Categorical inputs: `seed_type`, `variety`, `monitoring_area`, `tray`
- Estimator: `RandomForestRegressor(n_estimators=200, max_depth=10, random_state=42, n_jobs=-1)`
- Validation: five-fold shuffled KFold cross-validation; holdout MAE, median absolute error, RMSE, MAPE, R², within-one-day accuracy, and per-crop MAE
- Artifact: `backend/models/rf_batch_germination_estimator.joblib`

### Crop type classifier

- Target: `seed_type`
- Numeric inputs: `days_to_germinate`, `days_since_planting`, `temperature`, `air_humidity`, `soil_moisture`
- Categorical inputs: `monitoring_area`, `tray`, `data_status`
- Estimator: `RandomForestClassifier(n_estimators=200, random_state=42, n_jobs=-1)`
- Validation: five-fold shuffled StratifiedKFold cross-validation; holdout accuracy, macro precision/recall/F1, multiclass ROC-AUC OvR, Cohen's kappa, Matthews correlation coefficient, per-class report, and raw/normalized confusion matrices
- Artifact: `backend/models/rf_crop_estimator.joblib`

Cross-validation runs inside the 80% training partition; the 20% holdout remains separate. Training saves metadata sidecars with dataset and artifact hashes, scikit-learn version, evaluation metrics, provenance warnings, and `production_eligible: false`. The complete report is `backend/reports/model_evaluation.json` and its readable version is `backend/reports/model_evaluation.md`.

## Train and smoke-check on Windows

From the `backend` directory, activate the project environment and run:

```powershell
.\.venv\Scripts\Activate.ps1
python scripts/train_models.py
python scripts/smoke_test_dual_rf.py
```

The smoke check loads both verified artifacts, generates both outputs for one example row from each of the four crops, validates the predicted date format and probability totals, and checks JSON serialization.

For Google Colab, use the notebook at `backend/models/AgriNursery_Random_Forest_Crop_Batch_Germination-v2.ipynb`. Point it at the repository checkout and canonical CSV so package files and artifacts stay under `backend/`. Copy the two `.joblib` files and their `.metadata.json` sidecars to `backend/models/`, and copy `model_evaluation.json` to `backend/reports/`. The API checks the artifacts against the exact CSV and runtime scikit-learn version before use.

## Experimental inference API

`AI_ENABLED=true` enables experimental RF inference after the artifacts pass their dataset, artifact, feature-contract, and scikit-learn checks. It does not mark the model as production eligible.

`GET /api/ai/dual-rf/status` returns model enablement, artifact availability, metrics, warnings, training provenance, and `production_eligible: false`.

`POST /api/ai/dual-rf/predict-batch-germination` accepts:

```json
{
  "seed_type": "Tomato",
  "variety": "Roma VF",
  "planting_date": "2026-12-01",
  "temperature": 29.5,
  "air_humidity": 78,
  "soil_moisture": 52,
  "tray": "A1",
  "monitoring_area": "Main Nursery"
}
```

It returns the estimated duration and a date calculated from the planting date. This is an active experimental estimate, not a field-validated forecast.

`POST /api/ai/dual-rf/predict-crop-type` accepts `days_to_germinate`, `days_since_planting`, temperature, air humidity, soil moisture, `data_status`, and optional tray and monitoring area. It returns the predicted crop and class probabilities.

The website's batch estimate action also uses the regressor when a supported active batch has current, valid readings from its assigned area and no verified germination outcome. Each result retains `SYNTHETIC_EXPERIMENTAL` as internal provenance, which keeps it out of real-data training and dashboard totals. The dashboard uses standard prediction labels; production eligibility still requires verified outcomes and batch-specific observations.
