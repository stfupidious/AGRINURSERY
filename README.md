# AgriNursery AI

A local-network nursery monitoring application with a FastAPI and SQLite backend, responsive React interface, interactive Three.js nursery model, and ESP32 firmware for the supplied DHT11 and soil-moisture wiring reference.

## Project inspection and supplied materials

The project contains the FastAPI backend, React dashboard, ESP32 firmware, SQLite database, plant-specific assessment service, and experimental Random Forest artifacts. SQLite initialization is idempotent and migrations preserve existing telemetry and nursery records.

## Requirements

- Windows laptop and Python 3.12 or newer.
- Node.js 18 or newer and npm.
- ESP32 Arduino core, Adafruit DHT sensor library, and ArduinoJson 6.x for firmware builds.
- Laptop, phone, and ESP32 connected to the same Wi-Fi or mobile hotspot.

## Backend setup

From PowerShell in the project folder:

```powershell
cd backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Review `backend\.env`. The configured defaults bind FastAPI to `0.0.0.0:8000`, advertise `http://192.168.51.150:8000`, allow the Vite local-network origin, and store the database at `backend/data/agrinursery.db`. Update the advertised IP if the laptop's Wi-Fi address changes. SQLite tables and default crop/setting rows are created automatically at first startup. Initialization is idempotent and does not delete existing records.

Start the API:

```powershell
python run.py
```

Check `http://192.168.51.150:8000/api/health`. Interactive API documentation is disabled; use the checked-in [API reference](API.md).

### AI model and data pipeline

The dual Random Forest is enabled in experimental mode (`AI_ENABLED=true`) and returns germination-duration and crop-type estimates from the supplied 200-row synthetic/curated research dataset. The training source includes shared nursery readings recorded after germination, so these estimates are for trial use and are not real-world validated. Production eligibility stays disabled until verified physical batches have first-germination outcomes and batch-specific environmental observations. The website exposes batch germination estimates; technical model status, data readiness, and import operations remain available through the documented backend API. Train both experimental artifacts from the canonical dataset with `backend/scripts/train_models.py`. See [docs/DATA_PIPELINE.md](docs/DATA_PIPELINE.md) for the schema, model features, evaluation, and commands.

## ESP32 firmware setup

Use the sketch in `firmware/AgriNurseryESP32/AgriNurseryESP32.ino`. Install the ESP32 Arduino core, Adafruit DHT sensor library, and ArduinoJson 6.x. Create `firmware/AgriNurseryESP32/secrets.h` locally with the required Wi-Fi name, password, backend root URL, and device ID. The private header is excluded from source control; keep its values private. For example:

```cpp
#define WIFI_SSID "your-wifi-name"
#define WIFI_PASSWORD "your-wifi-password"
#define SERVER_URL "http://192.168.1.100:8000"
#define DEVICE_ID "AGRINURSERY_ESP32_01"
```

The sketch posts to `/api/telemetry`, polls `/api/device/config` every two seconds, and keeps sensor sampling and buzzer timing in the foreground while HTTP runs in a FreeRTOS network task. GPIO 14 is active-high; DHT11 is GPIO 32 and soil ADC is GPIO 33.

## Frontend setup

In a second PowerShell window:

```powershell
cd frontend
npm install
npm run dev
```

Vite starts on `0.0.0.0:5173`. If that port is occupied, it automatically selects the next available port; use the address printed in the terminal. On the laptop, the current Wi-Fi address is `http://192.168.51.150:5173`. If your laptop gets a different address later, use the new address; `VITE_API_BASE_URL` can point the frontend to the backend, for example `http://192.168.51.150:8000`. When unset, the frontend uses the current browser host on port 8000 so the same build works from a phone.

For a production static build, run `npm run build`. The provided frontend is configured as a development server; deployment behind a production web server needs a separate static-host setup and an explicit API base URL.

## One-command launch

From the project root in PowerShell, run:

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

The script creates the backend virtual environment, copies `.env.example` when `.env` is missing, installs missing Python/npm packages, and opens the backend and Vite frontend in separate windows. On first launch, package installation requires an internet connection. Open the frontend address printed by Vite; if port 5173 is occupied it will choose another available port. Press Ctrl+C in each service window to stop it.

## Windows Firewall and phone access

For a trusted private hotspot only, add inbound TCP rules for port 8000 and the Vite port in Windows Defender Firewall → Advanced settings → Inbound Rules. The default is 5173; allow 5174 if Vite selects it because 5173 is already occupied. Use the Private profile and restrict Remote IP addresses to the hotspot subnet where practical. Do not expose the Vite development server or unauthenticated local API on a public network. Then connect the phone to the same hotspot and open the Vite network address printed in the terminal.

The laptop IPv4 address can change after reconnecting. Check it with `ipconfig`, then update:

1. `SERVER_PUBLIC_URL` and the matching entry in `FRONTEND_ORIGINS` in `backend/.env`.
2. `SERVER_URL` in `firmware/AgriNurseryESP32/secrets.h`.
3. The browser address used on the phone.

If the hotspot allows it, reserve the laptop's address or configure a stable DHCP lease. Restart the API and recompile/re-upload firmware after a firmware server URL change.

## ESP32 setup

The sketch uses DHT11 GPIO 32, soil ADC GPIO 33, and an active-HIGH buzzer on GPIO 14. Firmware defaults to AUTO without waiting for backend configuration: DRY sounds continuously, MODERATELY MOIST and UNKNOWN stay silent, and WET repeats three short beeps with a group pause. FORCE_OFF remains active until AUTO is selected in the dashboard. All buzzer timing uses millis() and remains non-blocking.

1. Install the ESP32 board package, **DHT sensor library by Adafruit**, its Adafruit Unified Sensor dependency, and **ArduinoJson 6.x** in Arduino IDE.
2. Create `firmware/AgriNurseryESP32/secrets.h` locally using the placeholder fields above, and set your actual hotspot name, password, and laptop backend URL. Do not commit it or share its values.
3. Open `AgriNurseryESP32.ino`, select the correct ESP32 board and port, then upload.
4. Open Serial Monitor at 115200 baud. It reports connection state, measurement validity, retries, and backend responses, but never prints Wi-Fi credentials.

The firmware reconnects to Wi-Fi, requests UTC time from NTP, samples soil on GPIO 33 and the DHT11 on GPIO 32, and sends raw ADC to the backend for authoritative calculation. Calibration references are 4095 ADC = 0%, 1820 = 50%, and 1286 = 100%; classification is DRY at or below 20%, MODERATELY MOIST above 20% through 90%, and WET above 90%. Device config polling and telemetry retry run in a separate FreeRTOS network task; the soil status and reference-based percentage are logged in Serial Monitor. These percentages are relative to the supplied references, not laboratory-measured volumetric water content.

The three reference points and percentage thresholds are fixed in firmware and backend. Existing saved calibration samples and historical rows remain in the database for audit; API percentage and classification fields are derived from each row's raw ADC without rewriting stored history.

## Refresh and analytics

Latest readings, dashboard overview and device status refresh every 5 seconds while their page is visible. Historical charts and the selected-period analytics refresh at most every 30 seconds. Polling pauses while a browser tab is hidden and refreshes when it becomes visible. The UI labels the website-data refresh timestamp separately from ESP32 connection status, and shows offline/stale states and refresh errors. Analytics uses stored readings, crop and batch records, saved model and reference estimates, alerts, and device-transition logs. It does not calculate uptime percent because availability is not sampled continuously.

SQLite migrations are additive and idempotent. Existing telemetry, calibration samples, crop registrations, seedling batches, growth records, and prediction history remain in place. Soil percentages and classifications are projected from each preserved raw ADC value; startup does not rewrite historical readings or seed legacy calibration points, and the database is never recreated.

### Isolated integration check

From the `backend` directory, run `python scripts/mock_telemetry.py`. It starts a loopback-only API with a temporary database, exercises calibration and prediction-input readiness with clearly labeled test telemetry, then removes that database. It does not write to the nursery database.

## First use

1. Start the backend and frontend.
2. Open **Device status** to check the live backend connection.
3. Connect the ESP32. Confirm its online status and the latest received time.
4. Soil percentage and classification are available immediately from the fixed shared references; no per-device recalibration is required.
5. Create each physical planting batch in **Seedlings & batches**, entering its crop, variety, planting date, and tray. Seed registration happens as part of batch creation; multiple batches may share one seed ID.
6. Record measured batch-specific values and the source method in **Growth records**. Verify first emergence separately; corrections require a reason and are audited. Shared ESP32 readings remain unlinked nursery history.
7. Export the research CSV from **Growth records** when needed. Use **Crop germination** for the crop-condition assessment. Backend readiness and import routes are listed in [API.md](API.md); experimental Random Forest inference is available while production eligibility remains gated on real-data readiness and artifact checks.

## Mock telemetry check

The development check uses FastAPI's in-process test client and a throwaway SQLite database under the operating system temporary directory. It exercises health, accepted telemetry, duplicate message handling, history, connection state, and invalid-value rejection. It cannot send to a configured ESP32 or to the regular database:

```powershell
cd backend
py -3 -m venv .venv   # skip if already created
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python scripts/mock_telemetry.py
```

The temporary database is deleted when the script exits. Mock values never enter the nursery database.

## API reference

See [API.md](API.md) for routes, payload shape, validation, data relationships, and status behavior.

## AI limitations

The active experimental dual Random Forest estimates germination duration and crop type from `agrinursery_seed_observation_filled_200-v2.csv`. The source metadata says sensor readings are shared across the nursery and assigned to batches; all readings postdate germination. The metrics are not evidence of prospective accuracy. These experimental estimates can be used for trial planning, while production eligibility stays disabled until a separately validated model uses real, batch-specific observations. See [docs/DATA_PIPELINE.md](docs/DATA_PIPELINE.md).

## Known limits

- The dual Random Forest preprocessing and artifact checks are defined in the checked-in training pipeline. Its synthetic/curated source data has not been prospectively validated against physical batches. The 3D scene uses supplied prototype photos, but exact dimensions and concealed construction details are approximate.
- The backend derives the soil percentage and classification from stored raw ADC. Historical records remain stored unchanged; history responses project the fixed reference interpolation and thresholds at read time.
- Device online state is inferred from backend receipt age (90 seconds by default); Wi-Fi status is reported only when an ESP32 telemetry message includes it.
- No account authentication is implemented. Use the application only on a trusted local network and keep firewall scope private.
