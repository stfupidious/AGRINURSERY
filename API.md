# AgriNursery AI API

Base URL in the supplied local setup: `http://192.168.51.150:8000`. Interactive OpenAPI documentation is disabled; this file is the API reference.

## Endpoints

| Method | Route | Description |
|---|---|---|
| GET | `/api/health` | API and SQLite health (`status`, `service`, and `database`) |
| POST | `/api/telemetry` | Validated ESP32 reading; unique `(device_id, message_id)` prevents duplicates |
| GET | `/api/telemetry/latest` | Newest received reading with `live`, `stale`, or `missing` status |
| GET | `/api/telemetry/history?start=&end=&limit=` | Stored history, newest first; limit 1–5000 |
| GET | `/api/analytics/summary?days=7` | Real sensor aggregates, soil-band distribution, crop/batch observations, saved estimates, alerts, and recorded device transitions; days 1–365 |
| GET | `/api/plants` | All registered plants, their profile requirements, and configuration status |
| GET | `/api/plants/{id}/requirements` | Selected plant's configured germination requirements |
| PUT | `/api/plants/{id}/requirements` | Configure or clear the selected plant's own environmental references |
| GET | `/api/plants/{id}/environmental-assessment` | Latest environmental assessment for the selected plant |
| GET | `/api/plants/{id}/germination-estimate` | Latest rule-based suitability category for the selected plant |
| GET | `/api/plants/germination-references` | Crop-level germination days, temperature ranges, delay guidance, and sources for Tomato, Eggplant, Lettuce, and Pechay |
| GET / POST | `/api/plants/{id}/germination-estimates` | Create a real-data nursery-pattern estimate from fresh telemetry when enough completed outcomes exist, otherwise a labeled crop baseline; read saved estimate history |
| GET | `/api/plants/{id}/prediction-history?limit=` | Selected plant's history; excludes raw ADC |
| GET | `/api/pechay/germination/latest` | Backward-compatible alias using Pechay's plant profile and shared service |
| GET | `/api/pechay/germination/history?limit=` | Backward-compatible Pechay history alias |
| GET | `/api/device/status` | Online state, latest successful communication, device details |
| GET | `/api/device/config` | Sampling interval, operator limits, soil calibration and the configured device's `buzzer_mode` for firmware |
| GET | `/api/soil-calibration` | Fixed reference values and classification thresholds; browser response omits raw ADC values |
| POST | `/api/soil-calibration/capture` | Retained compatibility route; returns HTTP 409 because the official scale is fixed |
| POST | `/api/soil-calibration/save` | Retained compatibility route; returns HTTP 409 and preserves reference history |
| POST | `/api/soil-calibration/reset` | Retained compatibility route; returns HTTP 409 because the official scale stays active |
| GET / PUT | `/api/device/buzzer-mode` | Read or change the configured ESP32's persistent `auto` / `force_off` soil-alert mode |
| GET | `/api/device/buzzer` | Legacy `buzzer_enabled` compatibility value; does not override `buzzer_mode` |
| GET | `/api/device/logs?limit=` | Restricted diagnostics endpoint (returns HTTP 403) |
| GET / POST | `/api/crops` | Read or register plant types; registration may include `germination_requirements` |
| GET | `/api/seeds` | Registered seed IDs and number of linked physical batches |
| POST | `/api/seeds` | Manually register seed ID/crop/variety; no data manager token required |
| GET / POST | `/api/batches` | Read or register physical batches under registered seed IDs |
| GET | `/api/batches/{id}` | Batch details and calculated planting age |
| PATCH | `/api/batches/{id}` | Update batch variety, dates, monitoring area, tray, notes or status |
| GET / POST | `/api/batches/{id}/growth` | Read or add actual growth observations |
| GET | `/api/batches/{id}/germination-outcome` | Read a batch's current verification state and first-germination date |
| GET | `/api/batches/{id}/germination-outcome/audit` | Read the append-only outcome correction/verification history |
| PUT | `/api/batches/{id}/germination-outcome` | Record or correct a confirmed first-germination date; corrections are audited and no token is required |
| GET | `/api/growth-records?limit=` | Recent observations across batches |
| GET | `/api/research/export.csv` | Exact 15-column production observation export with machine-readable provenance |
| GET | `/api/datasets/production-readiness` | Per-crop count of eligible real physical batches and missing verified data |
| GET | `/api/datasets/imports` | Source sensor import history |
| GET | `/api/datasets/imports/{id}/records?completeness=PARTIAL` | Read the preserved raw source rows and duplicate/import status for diagnostics |
| POST | `/api/datasets/import/sensor-csv` | Import original sensor values as shared nursery history; requires manager token |
| GET | `/api/alerts?status=&limit=` | Alert history and status |
| POST | `/api/alerts/{id}/acknowledge` | Acknowledge an open alert |
| GET | `/api/ai/status` | Model file/load status, feature list, target and limitations |
| GET | `/api/ai/dual-rf/status` | Status, evaluation metrics, and provenance for the active experimental RF models |
| POST | `/api/ai/dual-rf/predict-batch-germination` | Experimental germination-duration/date estimate |
| POST | `/api/ai/dual-rf/predict-crop-type` | Experimental crop-type estimate |
| GET | `/api/ai/prediction-readiness?batch_id=1` | Plain-language summary of recent sensor and model readiness |
| POST | `/api/ai/predict-germination` | Experimental RF batch estimate from current valid sensor readings; stored with synthetic/experimental provenance |
| GET | `/api/ai/predictions?limit=` | Saved real-data and `SYNTHETIC_EXPERIMENTAL` estimates, each with its data status |
| GET / PUT | `/api/settings` | Read or update validated nursery and alert settings; soil classification thresholds are fixed |
| GET | `/api/overview` | Dashboard counts and recent nursery activity |

## Telemetry contract

```json
{
  "device_id": "AGRINURSERY_ESP32_01",
  "message_id": "unique-device-message-id",
  "temperature": 29.5,
  "humidity": 81.0,
  "soil_raw": 3000,
  "soil_state": "WET",
  "soil_sensor_status": "valid",
  "soil_calibration_status": "verified",
  "soil_calibration_version": 1,
  "observed_at": "2026-11-22T12:00:00Z",
  "wifi_rssi": -62,
  "device_ip": "192.168.214.151",
  "firmware_version": "3.0.0",
  "buzzer_on": false,
  "buzzer_mode": "auto",
  "buzzer_command_revision": 1
}
```

These values illustrate field shape; they are not readings from the nursery. Temperature is limited to -40…80 °C, humidity and soil percentage to 0…100%, and valid soil ADC to 0…4095. Sensor values can be `null` when unavailable, but at least one sensor measurement must be present. Out-of-range or boolean soil ADC values are marked invalid and classified as UNKNOWN while otherwise valid telemetry is retained. Other schema violations return HTTP 422 and are logged with safe field/type diagnostics. Repeated IDs return `200` with `duplicate: true` without adding another row.

The backend stores the ESP32-reported soil state for diagnostics, then derives the authoritative percentage and classification from `soil_raw`. The fixed piecewise linear references are 4095 ADC = 0%, 1820 ADC = 50%, and 1286 ADC = 100%; values below 1286 clamp to 100%. The percentage is relative to these references, not laboratory-measured volumetric water content. Classification uses DRY at or below 20%, MODERATELY MOIST above 20% through 90%, WET above 90%, and UNKNOWN for invalid readings. A supplied `soil_moisture` value is optional and the backend recomputes from `soil_raw` without rounding before classification. Latest and history responses expose `soil_moisture_percent` and `soil_state`; historical rows are projected from their stored raw ADC and are not rewritten.

Dashboard, device and latest-reading requests refresh every 5 seconds while visible; historical charts and analytics refresh at most every 30 seconds. Polling pauses in hidden tabs and runs immediately when a tab becomes visible. The frontend displays the last successful sync and does not treat an old saved reading as live after a failed request. Analytics reports saved soil categories, actual crop/batch observations and stored estimate types, and recorded connection events. Uptime percentage is omitted because the system does not continuously sample device availability.

Every accepted telemetry record is assessed for every registered plant. The shared rule-based service retrieves each plant's own configured requirements from the database and stores the temperature, humidity, soil-condition assessments, suitability category, recommendations, and timestamp. Soil condition is derived from the stored raw ADC using the fixed references and thresholds, so a stale ESP32 label cannot change plant assessments. If a plant has no assessable profile, its result is `INSUFFICIENT DATA / REQUIREMENTS NOT CONFIGURED`; the service does not borrow or invent another plant's ranges. Results assess environmental suitability and do not claim that seeds germinated. Profile behavior and the migrated Pechay source notes are documented in [`docs/PLANT_GERMINATION.md`](docs/PLANT_GERMINATION.md).

If `observed_at` is absent, server receipt time is retained for diagnostics but tagged as server-generated; it does not satisfy prediction freshness. A timestamp without a timezone is interpreted as UTC, and timestamps more than 60 seconds in the future are rejected. `received_at` is generated by the server and is checked separately from the device observation time. A device is considered offline when it has not communicated within `DEVICE_ONLINE_TIMEOUT_SECONDS` (90 seconds by default). A stale last value remains in history but is explicitly not a live reading.

## Batch and observation records

`seed_id` is a registered seed identity and may be linked to multiple physical batches. Each physical batch has its own numeric `batch_id`, planting date, monitoring area, and tray identifier. Seed registration and batch creation must match the registered crop and variety.

Growth observations require batch-specific measurements and a source/method note. Shared nursery telemetry cannot be assigned to a physical batch through this endpoint. First-germination dates are stored in a separate audited outcome record; migrated historical dates need explicit confirmation. Corrections require a reason and retain the prior value in the audit table.

`GET /api/research/export.csv` emits the exact 15 columns documented in [`docs/DATA_PIPELINE.md`](docs/DATA_PIPELINE.md). The `recorded_environment` column is machine-readable JSON with scope, association, source, raw ADC when measured, and the selected or ADC-derived soil state. `germination_date` remains blank until the outcome is verified.
## Prediction contract

Request:

```json
{ "batch_id": 1 }
```

The production feature contract is `seed_type`, `seed_variety`, `days_since_planting`, `temperature`, `humidity`, and categorical `soil_state` (`WET`, `MODERATE`, `DRY`). When raw ADC is recorded, state comes from measured bands: WET 0–1900, MODERATE 1901–2600, DRY 2601–4095. Growth records may instead save a directly observed category with `operator_selected_category_v1` provenance; that does not create or imply an ADC measurement. State is not derived from the displayed soil-moisture percentage.

Set `AI_ENABLED=true` to enable the experimental Random Forest endpoints and website estimate flow. The models train on the supplied synthetic/curated research CSV, so responses include an experimental notice, `production_eligible: false`, and `real_world_validated: false`. Artifact loading checks the artifact SHA-256, dataset SHA-256, feature contract, metadata, and scikit-learn version. Saved experiments use `SYNTHETIC_EXPERIMENTAL` and do not enter real-data dashboard totals or production training. See [`docs/DATA_PIPELINE.md`](docs/DATA_PIPELINE.md).

The crop-pattern estimator separately matches current environmental conditions to actual completed nursery batches when enough records exist. No valid model predicts germination percentage or expected emerged-seed counts. Environmental suitability remains a separate rule-based assessment.

The separate plant-profile endpoints (`/api/plants/{id}/environmental-assessment` and `/api/plants/{id}/germination-estimate`) are the suitability path. The crop-pattern estimator uses `POST /api/plants/{id}/germination-estimates` with `{"variety":"Roma VF"}` and fresh telemetry from the configured ESP32; `GET /api/plants/{id}/germination-estimates?limit=25` returns saved history. Timing uses similar completed nursery batches with actual outcomes when enough records exist. Otherwise, configured crop timing or published timing is saved and labeled as a baseline. The suitability score is a separate transparent rule assessment, not a probability. Ambient humidity is informational unless the crop profile marks it required, and the DHT11 air temperature is only a proxy for cited soil temperatures.
## Settings and defaults

Use `GET /api/settings` to retrieve current values. Update a subset with:

```json
{"values":{"temperature_warning_min":18,"humidity_high_threshold":80}}
```

Temperature and humidity alert defaults remain configurable operational limits, not validated crop optima. Soil references are fixed and calibration capture endpoints remain disabled. Both firmware and backend use the same piecewise calculation and percentage thresholds; the backend derives the API percentage and classification from raw ADC. Soil alerts are deduplicated by persistent condition and resolve when readings leave the DRY or WET state. `/api/device/config` retains the existing compatibility fields and reports the fixed calibration metadata.

`buzzer_mode` is stored per configured ESP32 in `system_settings` using device-specific mode and command-revision keys. AUTO is the default in the backend and ESP32 Preferences. The legacy `buzzer_enabled` value is retained for compatibility and never controls soil-alert mode. Migrations 12-14 correct legacy defaults and add nullable buzzer output and observation soil-state fields without deleting data.

Read the mode and revision with `GET /api/device/buzzer-mode`. Mute or restore AUTO with `PUT /api/device/buzzer-mode` and a payload such as `{"device_id":"AGRINURSERY_ESP32_01","buzzer_mode":"force_off"}`. The `device_id` must match the configured ESP32. `/api/device/config` returns `buzzer_mode` and `buzzer_command_revision`; firmware polls every two seconds and persists commands locally. On GPIO 14, AUTO runs without a backend connection: DRY is continuously ON, MODERATELY MOIST is OFF, WET repeats three non-blocking beeps (180 ms ON, 180 ms between beeps, 700 ms group pause), and UNKNOWN is OFF. FORCE_OFF immediately silences and cancels the sequence and stays active until AUTO is explicitly selected. The ESP32 reports its command revision with telemetry so stale commands cannot override a newer setting. The website shows output state from telemetry. The legacy `/api/device/buzzer` and `buzzer_enabled` remain compatibility-only.

Fresh soil-state changes create one timestamped `soil_state_changed` alert-history row per transition. Repeated polls in the same condition do not add rows. A manual `FORCE_OFF` buzzer command remains active until an explicit `AUTO` command restores automatic behavior.
