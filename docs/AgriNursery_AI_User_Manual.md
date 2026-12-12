# AgriNursery AI

## AgriNursery AI: An ESP32-Based Smart Nursery Monitoring and AI-Powered Plant Growth Prediction System

### User Manual

Prepared for end users and nursery personnel  
Version 1.0  
Documentation date: December 2, 2026

---

## Table of Contents

*The Word and PDF editions include a generated page-numbered table of contents.*

1. Introduction
2. System Requirements
3. Accessing the System
4. User Account Registration and Access
5. Dashboard Overview
6. Crop and Seedling Registration
7. Seedling Height and Growth Record Management
8. Environmental Monitoring
9. AI-Powered Plant Growth Prediction
10. Alerts and Notifications
11. ESP32 Device and Connectivity
12. Viewing Monitoring History and Records
13. System Maintenance and Best Practices
14. Troubleshooting Guide
15. System Limitations and Important Reminders
Appendices A-F

> **How to read this manual:** Use Chapters 3-7 for everyday nursery work. Chapters 8-11 explain what readings, assessments, alerts, and device status mean. Appendix F is for the person who installs or maintains the local system.

---

# Chapter 1: Introduction

## 1.1 What AgriNursery AI is

AgriNursery AI is a local-network nursery monitoring application. An ESP32 reads air temperature and relative humidity from a DHT11 sensor and reads a soil-condition signal from a capacitive moisture sensor. The ESP32 sends readings over Wi-Fi to a local web application. The web application saves readings and nursery records in a SQLite database and presents them in a browser.

The system also records crop batches and actual growth observations. It can compare recent growing conditions with crop references and provide AI timing estimates. Treat an AI estimate as guidance: training data have not been validated against observed outcomes from physical nursery batches, and an estimate does not confirm that seeds have germinated.

## 1.2 Purpose and main functions

Nursery workers can use the system to:

- View current temperature, relative humidity, and soil-condition category.
- See whether the ESP32 has recently communicated with the web application.
- Review environmental charts, alert history, and summary statistics.
- Maintain a catalogue of crops and varieties.
- Register seedling batches with planting, tray, and monitoring-area details.
- Record measured seedling heights and observed germination dates.
- Review reference-based crop germination estimates and environmental assessments.
- Mute or restore the ESP32's local soil-alert buzzer.

## 1.3 Intended users

Nursery owners, caretakers, and workers can use the browser interface. A system administrator or technical person is needed to start the local services, configure Wi-Fi and the ESP32, maintain the database, and troubleshoot wiring or network issues. The project does not provide separate user roles or sign-in screens.

## 1.4 Crops

The supplied crop references and experimental batch model cover Tomato, Pechay, Eggplant, and Lettuce. These crops are present in a new database. The Crop catalogue can also hold additional crop names, but adding a name does not automatically create crop-specific references or make it supported by the batch model.

## 1.5 How it helps nursery work

Current readings help staff notice changes at the sensor location. Saved records help staff compare conditions over time and document actual growth. Crop assessments offer a reference point for discussion. Staff should still inspect plants and growing media directly and use their own agricultural judgment when deciding how to water, shade, ventilate, or otherwise care for seedlings.

## 1.6 Scope and limitations

AgriNursery AI is a prototype for one configured monitoring area and one configured ESP32 device. A sensor measures only the area around its probe. The data-manager token protects historical import and model training; seed registration, batch registration, and first-germination entry do not ask for a token. The token is not user-account authentication, so use the application on a trusted local network. Shared sensor readings are not automatically assigned to physical seedling batches. See Chapter 15 for more limitations.

---

# Chapter 2: System Requirements

## 2.1 Requirements for everyday users

| Requirement | What is needed |
|---|---|
| Browser device | A computer, laptop, tablet, or smartphone with a current browser and JavaScript enabled. The project does not specify a minimum screen size or a browser-specific support matrix. |
| Network | The browser device and nursery monitoring computer must be able to reach the same private Wi-Fi or hotspot network. |
| System address | The URL provided by the person running the application. The development setup normally uses the address printed by Vite, commonly on port 5173. |
| Account | No account is needed. No registration or login page is provided. |
| Sensor data | Readings appear only after the ESP32 is powered, connected, and sending data to the backend. |

Internet access is not normally needed for a user to open the local application once it is running and all software packages are installed. Internet may be needed by the technical person during first-time package installation and for time synchronization or opening source links.

## 2.2 Hardware requirements

| Hardware | Use |
|---|---|
| Computer or laptop | Runs the backend and the web interface in the supplied development setup. A phone or tablet can view the interface on the same network. |
| ESP32 development board | Reads the sensors and sends telemetry to the backend. |
| Capacitive soil moisture sensor | Provides an analog signal used to classify the soil condition. The supplied firmware reads GPIO 33. |
| DHT11 | Measures air temperature and relative humidity. The supplied firmware uses GPIO 32. |
| Compatible power supply | Powers the ESP32 and sensor circuit according to the board and sensor manufacturer specifications. Use a stable supply and protect it from water. |
| Active-high buzzer | Optional hardware output used for local soil alerts. The supplied firmware drives GPIO 14. |
| LED | No LED alert output is implemented in the supplied ESP32 firmware. |
| Network equipment | A private Wi-Fi access point or hotspot that allows the browser device and ESP32 to reach the computer running the backend. |

The project does not specify a required computer model, ESP32 board variant, or power-supply rating. A technical person should confirm electrical compatibility with the actual board and sensors before connecting power.

## 2.3 Software requirements for technical personnel

The supplied setup documentation describes a Windows computer with Python 3.10 or newer, Node.js 18 or newer, and npm. The backend uses FastAPI and SQLite; the web interface uses React and Vite. SQLite is included as a local file database; a separate database server is not required.

ESP32 firmware builds require the ESP32 Arduino core, the Adafruit DHT sensor library and its Adafruit Unified Sensor dependency, and ArduinoJson 6.x. Arduino IDE is used to select the board and port and upload the sketch. The application is configured for local development use. A separate production web-hosting setup is not included.

---

# Chapter 3: Accessing the System

## 3.1 Start-up procedure

**Purpose:** Start the local web application and backend so nursery information is available in a browser.

**Steps:**

1. Ask the system administrator to start AgriNursery AI on the nursery computer. For the supplied Windows setup, the administrator can run `powershell -ExecutionPolicy Bypass -File .\start.ps1` from the project folder.
2. If this is the first start, allow the administrator to complete package installation. Internet access is required during that installation.
3. Wait for the backend and frontend terminal windows to report that they are running. The Vite window prints the browser address. The address can change if the usual port is already in use.
4. Connect the computer or phone you will use to the same private Wi-Fi or hotspot network as the nursery computer.
5. Open a current web browser and enter the address printed by Vite. On the nursery computer, `http://localhost:5173` may work when Vite selected the default port. For another device, use the nursery computer's network address and the port printed by Vite.
6. If the page does not open, ask the administrator to confirm the services are running and that the private-network firewall allows the frontend and backend ports.

**Expected result:** The browser opens the AgriNursery AI Overview page. The application checks backend health and displays the most recent available nursery information.

**Important note:** The configured default frontend port is 5173 and the backend port is 8000. Use the actual address shown by the running computer; its network address may change. Do not expose the unauthenticated development server or API to a public network.

## 3.2 Understanding the opening page

There is no separate marketing homepage. The application opens directly to **Overview**, which contains current sensor cards, an environmental assessment, crop assessments, trend charts, a nursery-model link, recent alerts, recent growth activity, and batch-estimate status. The small “Monitoring ready” indicator describes whether the backend can respond; it does not by itself mean the ESP32 is connected.

## 3.3 Main navigation

Use the left navigation on a computer. On a phone, use the menu button to open it. The navigation groups can be collapsed.

| Menu | What it opens |
|---|---|
| Overview | Dashboard summary and shortcuts. |
| Live environment | Current sensor values, environmental status, trends, and a 3D view. |
| 3D nursery | Interactive, photo-referenced nursery model. |
| Crop catalogue | Crop names, varieties, and sourced crop reference details. |
| Seedlings & batches | Register and manage planting groups. |
| Growth records | Add actual growth observations and export observation CSV. |
| Crop germination | Review crop conditions and germination timing from similar completed batches when enough real outcomes are available; otherwise view a provisional crop window. |
| Batch estimates | Check readiness and request an AI timing estimate from the selected batch and current sensor readings. |
| Alerts & notifications | Review alert records and mute or restore the local buzzer. |
| Monitoring history | Review sensor readings, charts, summary analytics, and alerts by time period. |
| Device status | Check ESP32 connection, monitoring area, and latest reading. |
| Settings | Change nursery details and alert limits; technical staff can also capture soil calibration. |

> **Figure 1 placeholder — Overview page.** Capture the actual Overview page from the running application. Include the sensor cards, connection status, and visible dashboard panels. No screenshot was available during preparation.

---

# Chapter 4: User Account Registration and Access

AgriNursery AI does not provide user account registration, login, logout, password recovery, or user-role selection in its browser interface. Nursery users open the local application URL directly. The project database contains a legacy `users` table, but the current user interface does not implement account authentication. A database table alone does not create a working login feature.

Because sign-in is not implemented, anyone who can reach the application on the local network can use its available functions. Keep the application on a trusted private network and restrict network access through the administrator's firewall configuration.

---

# Chapter 5: Dashboard Overview

## 5.1 Overview cards and connection states

| Item | What it means | How to use it |
|---|---|---|
| Temperature | Latest current air temperature from the DHT11, shown in degrees Celsius (°C). | Compare the value and status label with nursery conditions. If it is missing, check Device status. |
| Humidity | Latest current relative humidity, shown as a percentage (% RH). | Use it as an air-condition reading at the sensor location. It is not soil moisture. |
| Soil condition | Categorical sensor state: **WET**, **MODERATELY MOIST**, **DRY**, or **UNKNOWN**. | Check the medium directly before acting. A category is not a calibrated percentage. |
| Environmental status | A plain-language summary such as “Moderately moist soil,” “Dry soil condition,” “Heat stress,” or an unavailable/stale message. | Read the detail line and the individual sensor labels. It summarizes configured bands and current sensor state; it is not a crop diagnosis. |
| Device status | Whether the backend has received a recent update from the configured ESP32. | Open Device status for last communication time and assigned area. |
| Backend status | “Monitoring ready” or “Temporarily unavailable” in the top bar. | This confirms backend reachability only. It is separate from ESP32 connectivity. |

The application distinguishes these live-reading states:

- **LIVE / Current:** the latest accepted reading is within the configured freshness window.
- **STALE / Out of date:** a saved reading exists, but it is too old to show as current.
- **WAITING:** no reading has arrived yet.
- **OFFLINE:** the device is not currently considered connected.

The configured device timeout is 90 seconds by default. The effective reading-freshness period also accounts for the selected sensor interval. Old values may appear in history, but the interface does not present them as current.

## 5.2 Status labels

Temperature labels use configured warning and critical limits. The initial settings are 18-35 °C for warning boundaries and 12-40 °C for critical boundaries. Humidity labels use a configured display range; the initial display range is 40-90%. A “Normal,” “Warm,” or “Humid” label is a monitoring band, not a universal crop optimum. Soil labels follow the raw ADC classification bands described in Chapter 8.

The plant assessment can show **FAVORABLE**, **MODERATE**, **UNFAVORABLE**, **INSUFFICIENT DATA**, or **requirements not configured**. This is an environment-to-profile comparison. It does not detect seed emergence. On a fresh supplied database, Pechay has a saved assessment profile; Tomato, Eggplant, and Lettuce do not have profiles until technical personnel add their requirements. The current browser interface does not provide a profile editor. This does not prevent using the separate Crop germination reference workflow for the four supplied crops.

## 5.3 Other Overview panels

- **Environmental trends:** temperature and humidity charts from stored readings. Select **View history** for a date range and details.
- **Nursery layout:** shortcut to the interactive 3D nursery model. Its dimensions and concealed construction are approximate.
- **Recent alerts:** up to four recent alerts and their severity. Select **All alerts** to acknowledge an open alert or review the log.
- **Growing activity:** recent user-entered actual growth observations.
- **Latest batch estimates:** saved AI timing results, if any. If there are none, use **Batch estimates** to check model availability and batch readiness; use **Crop germination** for the crop-condition assessment.
- **Plant assessments:** per-plant environmental assessment and history. Requirements are plant-specific; unconfigured crops show insufficient data rather than borrowing another crop's ranges.

Dashboard and device information refreshes about every five seconds while the page is visible. Historical charts and analytics refresh about every 30 seconds. Polling pauses when the browser tab is hidden and refreshes when it becomes visible again.

> **Figure 2 placeholder — Dashboard environmental cards and panels.** Capture the actual Overview page after the backend has loaded. Keep the displayed freshness label visible so readers can distinguish current values from stale data.

---

# Chapter 6: Crop and Seedling Registration

AgriNursery AI has a **Crop catalogue** for crop names and varieties and a separate **Seedlings & batches** page for each planting group. Register or confirm the crop first, then register the batch.

## 6.1 Add or edit a crop catalogue entry

**Purpose:** Make a crop and its known varieties available when recording batches.

**Steps:**

1. Open **Crop catalogue**.
2. Select **Add crop**.
3. Enter the crop name. This field is required and may contain up to 80 characters.
4. Optionally enter variety names separated by commas. Up to 50 varieties are allowed, with no more than 120 characters for each name. Do not include a comma inside an individual variety name.
5. Select **Add crop** to save. To change an existing entry, select **Edit**, update the name or varieties, then select **Save changes**.
6. Select **Details** to review any sourced germination reference and its source links.

**Expected result:** The crop appears as a card in the catalogue. Its varieties are available for batch registration and crop germination assessment.

**Important note:** A crop linked to saved nursery records cannot be deleted. Deleting an unlinked crop removes that catalogue entry. Adding a custom crop does not provide an automatic germination reference or model support.

> **Figure 3 placeholder — Crop catalogue and Add crop form.** Capture both the catalogue cards and the actual crop form. Do not substitute a designed mock-up.

## 6.2 Register a seedling batch

**Purpose:** Create a record for one planting group so it can be associated with an area, tray, growth observations, and readings.

**Steps:**

1. Open **Seedlings & batches** and select **Register batch**.
2. Enter a unique **Seed or batch ID**, for example `TOM-2026-01`. This is required and can contain up to 80 characters.
3. Choose a crop from the catalogue.
4. Enter the **Seed variety**. This is required even when the catalogue has no variety list; use the variety name printed on the seed packet or a clear local label.
5. Enter **Number of seeds planted** as a whole number from 1 to 1,000,000.
6. Enter the **Planting date** using the date picker.
7. Enter the **Monitoring area**. Batches used for prediction readiness need an area that matches the area assigned to the ESP32 in Settings.
8. Enter a **Tray identifier**, such as `Tray A1`.
9. Optionally add **Notes** such as seed lot information or sowing conditions.
10. Select **Save batch**.

**Expected result:** A success message appears and the new batch is listed with crop, variety, seed count, planting date, calculated days growing, area, tray, and Active status.

**Important note:** The seed/batch ID must be unique. Required fields cannot be blank. If the form reports an error, check the ID, crop selection, date, and numeric seed count before trying again.

**Example — illustrative registration:**

| Field | Example value |
|---|---|
| Seed / batch ID | TOM-2026-01 |
| Crop | Tomato |
| Seed variety | Cherry Tomato |
| Number of seeds planted | 24 |
| Planting date | December 1, 2026 |
| Monitoring area | Main Nursery |
| Tray identifier | Tray A1 |
| Notes | Sample entry for training; values are illustrative. |

## 6.3 View and update a batch

In **Seedlings & batches**, find the row for the batch. Select **Edit** to update variety, seed count, planting date, monitoring area, tray, status, or notes. The crop and batch ID are not editable from this form. Use the status selector to mark a batch **Active**, **Completed**, or **Archived**. There is no delete button for a batch in the user interface.

> **Figure 4 placeholder — Register batch form.** Capture the actual form with all fields visible.  
> **Figure 5 placeholder — Registered batch list and edit/status controls.** Capture a real saved batch only if the nursery team authorizes showing its details; otherwise capture a clearly identified training record.

---

# Chapter 7: Seedling Height and Growth Record Management

## 7.1 Record actual growth and first-germination outcomes

**Purpose:** Save measurements taken for one physical seedling batch and record actual emergence as a separate verified outcome.

**Steps for a batch observation:**

1. Open **Growth records** and choose the physical batch and tray.
2. Enter the true observation date and, if measured, seedling height in centimeters.
3. Enter temperature and relative humidity, then choose the observed soil condition: Wet, Moderate, or Dry. If you have an ADC reading, use the listed bands to choose. Do not copy shared nursery ESP32 values into a batch record.
4. Add the actual observation method/source note (for example, probe position in the tray and the person or instrument that recorded it).
5. Select **Save actual observation**.

**Steps for the actual first-germination outcome:**

1. In **Verify first germination**, choose the physical batch and the earliest date on which emergence was observed.
2. Describe the observation source and confirm that this was the first observed emergence.
3. Enter the configured data-manager token and save.
4. If correcting an existing date, provide a correction reason. The database retains both the earlier and corrected dates in the audit history.

**Expected result:** Batch-specific measurements appear in Recent observations. A verified germination date is stored separately; estimates are never saved as observed outcomes. Migrated legacy dates require explicit verification before they count toward training.
## 7.2 Review and export observations

Recent observations lists batch-specific user-entered records and source notes. **Export CSV** returns the fixed 15-column production schema. The actual first-germination date remains blank until it has been verified; do not fill it with an estimate. Shared sensor history remains separate from the batch export.

> **Figure 6 placeholder — Growth records form and observation list.** Capture the actual batch-specific measurement fields, source/method note, and separate first-germination verification form.

---

# Chapter 8: Environmental Monitoring

Sensor readings describe conditions where the sensors are installed. The air sensors do not measure the temperature or humidity inside every tray, and a single soil probe cannot represent every pot or seedling.

## 8.1 Soil condition monitoring

The capacitive sensor produces a raw analog-to-digital converter (ADC) count from 0 to 4095. The firmware labels these fixed bands:

| Raw ADC reading | Displayed category |
|---|---|
| 0-1900 | WET |
| 1901-2600 | MODERATELY MOIST |
| 2601-4095 | DRY |

These are software categories shared by the firmware and backend. The project documentation says the supplied bands are not a validated moisture calibration. A raw ADC count is not a soil-water percentage. The dashboard shows calibrated moisture as unavailable until the dry/wet endpoints pass calibration checks.

When **DRY** appears, inspect the probe and check the medium by hand before watering. When **WET** appears, check drainage and the sensor placement. When **UNKNOWN** or **Sensor unavailable** appears, check the probe connection and Device status. Do not use a single category as an automatic instruction to water or stop watering.

Technical staff can open **Settings → Soil calibration capture**. Calibration requires five new unique device readings for each labeled dry, moderately moist, and wet reference condition, with the probe actually placed in the stated medium. The system validates the captures before enabling calibrated moisture percentages. The verified percentage uses the wet and dry endpoints; the moderately moist samples are retained for review and are not an interpolation point. Calibration is specific to the configured device. Until the interface reports verified calibration, treat soil percentages as unavailable.

## 8.2 Temperature

The DHT11 measures air temperature. The dashboard and history use degrees Celsius (°C). The default warning boundaries are 18 °C and 35 °C; critical boundaries are 12 °C and 40 °C. These are configurable nursery alert limits, not certified optimum ranges for every supported crop. If the reading is missing or implausible, inspect the DHT11 wiring and compare the value with a separate thermometer.

## 8.3 Relative humidity

The DHT11 measures relative humidity in percent (% RH). The interface displays the reading and compares it with nursery settings. The default display warning range is 40-90%; the website alert for high humidity uses the separate **Buzzer high humidity** setting, which defaults to 80%. Despite its label, that setting triggers a website humidity alert only; it does not sound the physical buzzer. Humidity is an air measurement, not soil moisture. Check sensor placement and compare with a separate hygrometer if the value appears unusual.

## 8.4 Reading freshness and status

The ESP32 samples the DHT11 about every two seconds and reads soil about every half second. It sends telemetry on the configured interval (30 seconds by default) and when the soil category changes; failed transmissions are retried. The website refreshes its current sensor view about every five seconds. A recent status is required for the website to call a sensor value live.

> **Figure 7 placeholder — Live environment page.** Capture the actual live sensor cards, status labels, soil sensor details, and history charts. If no hardware is connected, leave the values in their real waiting/offline state.

---

# Chapter 9: AI-Powered Plant Growth Prediction

The interface contains two different estimate workflows. Neither should be treated as a measured plant outcome.

## 9.1 Crop germination: nursery-pattern estimate

**Purpose:** Estimate timing from similar completed nursery batches using their actual germination dates and recorded conditions. A published or configured range is shown as a baseline when there is not enough local history.

**Steps:**

1. Open **Crop germination**.
2. Select a crop and a registered variety. Variety choices come from the Crop catalogue and saved batches.
3. Check the device connection status and the latest observed time.
4. Wait for a fresh reading that includes temperature, humidity, and a valid soil-condition reading. The page explains which input is missing when the estimate is not ready.
5. Select **Generate germination estimate**.
6. Review the likely timing, matched real batch count, suitability category, current readings, recommendations, and limitations. The interface labels any configured or published fallback as a baseline.
7. Record actual germination in **Growth records** only after observing it.

**Expected result:** When at least three completed batches have actual germination dates and recorded environmental conditions, the estimate matches the current temperature, humidity, and soil pattern against similar batches and uses their observed timing. It prefers the same variety when at least three completed batches of that variety exist. Otherwise, the saved crop range or published range is shown as a provisional baseline. The suitability score summarizes temperature and soil-condition comparisons (up to 50 points each); humidity is displayed for context unless the crop profile marks it required. The score is not a germination probability.

The current crop-level reference durations shown by the system are:

| Crop | Reference germination window |
|---|---|
| Tomato | 6-12 days |
| Eggplant | 6-10 days |
| Lettuce | 6-8 days |
| Pechay | 4-8 days |

These are published baselines, not learned predictions or guaranteed timing for a specific seed variety or batch. Pattern estimates use actual outcomes saved in Growth records and current ESP32 telemetry. The **Batch estimates** screen can also show an AI Prediction; treat it as guidance because its training data have not been validated against actual nursery outcomes.

**Important note:** The selected batch provides the planting date, which anchors its projected date range. When the app has enough real completed batches, the timing estimate matches recorded conditions and actual germination dates. The air sensor does not measure seed-medium temperature. Environmental conditions do not confirm germination.

## 9.2 Batch estimates: model availability and current behavior

The Batch estimates screen uses the available model artifacts to create AI timing estimates when the model, selected batch, and current readings are ready. The model's training data were not collected prospectively from each individual batch: ESP32 readings are shared nursery measurements assigned to batch rows, and all sensor dates are after the recorded germination dates. The reported metrics describe only that dataset and do not establish forecast accuracy for physical nursery batches. These results are guidance, not confirmed germination outcomes; predicted counts and percentages are not available from this model.

Saved results use ordinary **AI Prediction** labels in the website. Their dataset provenance and production-readiness status remain available through the backend model-status and prediction APIs. Production eligibility remains disabled until a model is validated with verified outcomes and batch-specific observations.

The crop-pattern estimate remains a separate feature that uses actual completed nursery batches when its own requirements are met. Training-data provenance and production-readiness details remain available through the backend model-status and prediction APIs. See [DATA_PIPELINE.md](DATA_PIPELINE.md) for the canonical CSV, feature definitions, evaluation metrics, and Windows/Colab training steps.
## 9.3 Illustrative example only

The following values are for explaining the screen, not results from the nursery: a Tomato batch is assigned to Main Nursery; the current sensor reading shows 27.0 °C, 72% relative humidity, and MODERATELY MOIST soil. A crop-reference assessment might display a suitability category, a score, and a crop-level reference window. The displayed score is not “72% likely to germinate,” and the projected window is not a measured time remaining from the planting date. The exact result depends on the current saved crop reference and sensor data.

> **Figure 8 placeholder — Crop germination selection and result.** Capture the actual crop/variety selectors, readiness warning or true result, and reference explanation. Label any training data as illustrative.  
> **Figure 9 placeholder — Batch estimates.** Capture the actual readiness checklist and an AI timing estimate when available. Keep predicted timing separate from actual germination observations.

---

# Chapter 10: Alerts and Notifications

## 10.1 Website alert log

The website stores alert records when configured conditions are crossed or sensor data is invalid. Alerts can include low or high temperature, low or high humidity, low or high calibrated soil moisture, a DRY soil category, and missing sensor measurements. Alert rows show severity, message, time, and status. An open alert can be acknowledged. Conditions that clear may be marked resolved. Persistent conditions are grouped to reduce repeated alerts for every sample.

The initial alert limits are:

| Measurement | Default warning limit | Default critical limit / additional setting |
|---|---|---|
| Temperature low | Below 18 °C | Below 12 °C |
| Temperature high | Above 35 °C | Above 40 °C |
| Relative humidity low | Below 40% | No separate critical humidity limit is implemented. |
| Relative humidity high | Above 80% high-humidity setting | No separate critical humidity limit is implemented. |
| Calibrated soil moisture low | Below 30% | Below 15% |
| Calibrated soil moisture high | Above 80% | Above 95% |
| Soil category | DRY category creates a warning | The category alert is independent of calibrated percent. |

Limits can be changed in **Settings**. The form labels the high-humidity threshold “Buzzer high humidity,” but that threshold creates a website alert; the ESP32's physical buzzer responds to soil condition only. Soil-percentage alerts can only operate when calibrated soil-moisture values are available. Temperature and humidity alerts require valid sensor values. These are user-configurable operational limits, not crop-specific medical or agricultural advice.

There are no browser push notifications, email, or text-message alerts in the supplied interface. The alert log is viewed in **Alerts & notifications** or **Monitoring history**.

## 10.2 Local ESP32 buzzer

The active-high buzzer uses the current locally sampled soil category and runs independently of the website connection:

| Soil state / mode | Local buzzer behavior |
|---|---|
| DRY in AUTO mode | Sounds continuously. |
| WET in AUTO mode | Plays one group of exactly five short beeps when the state changes into WET. |
| MODERATELY MOIST | Silent. A transition into this state can clear a saved mute. |
| UNKNOWN / unavailable | Silent. |
| FORCE_OFF / muted | Silent for all soil states until automatic mode is restored, or a qualifying transition into moderately moist occurs. |

There is no LED pattern configured in the firmware. The **Mute alerts** and **Restore alerts** controls on the website save an ESP32 buzzer mode command. A disconnected ESP32 receives the new command after it reconnects. The automatic local buzzer continues to react to its sensor when Wi-Fi or the backend is unavailable; website alert history and remote sound-control changes require connectivity.

> **Figure 10 placeholder — Alerts and sound controls.** Capture the real alert log, acknowledge action, automatic/muted state, and mute/restore control.

---

# Chapter 11: ESP32 Device and Connectivity

## 11.1 Everyday connection check

**Purpose:** Confirm the monitoring device is sending readings.

**Steps:**

1. Open **Device status**.
2. Check **Connection**, **Monitoring area**, **Latest reading**, and **Last device update**.
3. Confirm that the last update is recent and that the displayed monitoring area matches the batch area you are monitoring.
4. If disconnected, ask the technical person to check device power, Wi-Fi, backend availability, and the ESP32 status in Serial Monitor.

**Expected result:** The page shows Connected, a monitoring area, a current or recent reading, and a last communication time.

## 11.2 Technical setup for the responsible person

1. Disconnect power before wiring. Follow the manufacturer specifications for the particular ESP32 and sensor modules.
2. Wire DHT11 data to GPIO 32, soil sensor analog output to GPIO 33, and the optional active-high buzzer to GPIO 14. Connect a common ground as required by the circuit. No LED pin is defined by the supplied firmware.
3. Install the ESP32 Arduino core, Adafruit DHT library and Adafruit Unified Sensor dependency, and ArduinoJson 6.x.
4. The firmware includes `secrets.h` when present; otherwise it tries to include `secrets.example.h`. The supplied project checkout does not contain `secrets.example.h`. Prepare a private `secrets.h` with the Wi-Fi name, Wi-Fi password, backend root URL, and device ID expected by the sketch. Keep credentials private and do not put them in the frontend or documentation.
5. Open `firmware/AgriNurseryESP32/AgriNurseryESP32.ino` in Arduino IDE, select the correct ESP32 board and serial port, then upload the sketch.
6. Open Serial Monitor at 115200 baud. Review connection state, sensor validity, retry messages, backend response, soil category, and buzzer state. The firmware is written not to print the Wi-Fi password.
7. Confirm that the browser's Device status page shows the device and a recent update.

**Connectivity behavior:** The firmware retries Wi-Fi about every ten seconds. It requests device configuration about every two seconds and normally sends telemetry every 30 seconds or when the soil category changes; a failed network request is retried. The firmware requests time from NTP. If Wi-Fi is lost, the website receives no new readings until communication returns. The device continues sampling and local buzzer behavior while disconnected; the project does not provide a durable offline history of every sample.

**Expected result:** Serial Monitor reports Wi-Fi connected and backend communication succeeds; the browser shows current readings. If Wi-Fi or backend communication fails, the device page changes to disconnected or stale after its freshness window.

> **Figure 11 placeholder — Device status page.** Capture actual connection state, monitoring area, latest reading, and calibration status.  
> **Figure 13 placeholder — Settings and soil calibration.** Capture the actual settings panels only if calibration is being documented; do not expose private network names, passwords, or device credentials.

---

# Chapter 12: Viewing Monitoring History and Records

## 12.1 Sensor history

Open **Monitoring history** and choose **Last 24 hours**, **Last 7 days**, **Last 30 days**, or **Last year**. The page displays analytics, temperature and humidity charts, a soil-moisture chart when calibrated percentages are available, and a table of timestamped readings. The table labels readings as Current, Out of date, or Past reading and shows the soil category separately from calibrated moisture.

The page includes current device availability and recent website alerts for the selected period. The interface loads up to the 1,000 newest sensor readings for its charts and table; at very high sample volumes, an older part of a selected period may fall outside that set. The charts and analytics summarize stored measurements; they do not repair missing readings. There is no user search box or sensor-history CSV download in the current interface.

## 12.2 Crop growth and alert records

Use **Growth records** for actual measured observations. That page loads recent observations and provides the **Export CSV** action for those observation records. **Alerts & notifications** contains the alert log and acknowledgment control. The website does not present the restricted technical device log as a user-facing event history.

> **Figure 12 placeholder — Monitoring history.** Capture the date-range filter, charts, timestamped reading table, and recent alerts panel.

---

# Chapter 13: System Maintenance and Best Practices

## 13.1 Daily checklist

- Confirm the web application is reachable on the private nursery network.
- Check the device status and the time of the last reading.
- Review live temperature, humidity, and soil category; investigate missing or stale values.
- Inspect the probe placement and compare the displayed soil category with the actual medium.
- Review open alerts and acknowledge them only after they have been reviewed.
- Record actual planting, growth, and germination observations with the correct date and source note.
- Keep the ESP32, power connection, and cables protected from water and accidental pulling.

## 13.2 Weekly checklist

- Inspect sensor wires and connectors for looseness, corrosion, or damage.
- Gently clean the probe and sensor housing using manufacturer-approved methods. Do not immerse electronics or scrub the sensor coating.
- Check that the DHT11 is not directly exposed to watering spray or trapped against a heat source.
- Confirm the ESP32 power source and Wi-Fi signal are stable.
- Compare sensor readings with a separate thermometer, hygrometer, or manual soil check when a value seems unusual.
- Review batch areas and tray identifiers; ensure the intended prediction area matches the device's assigned area.
- Review database storage and backups with the system administrator. The application uses SQLite in write-ahead logging mode; do not copy only a live database file without a consistent backup procedure.

## 13.3 Good recordkeeping

Use one unique batch ID per planting group. Record measurements on a consistent schedule and note the measuring method. Record an actual germination date only after emergence is observed. Keep the ESP32 and sensors at a representative location and document moves, recalibration, or wiring changes.

---

# Chapter 14: Troubleshooting Guide

For every issue, first note the time, page, status label, and any displayed error. Do not change wiring while the ESP32 is powered. Ask the system administrator or technical person when a problem persists or involves wiring, firmware, firewall, database, or calibration.

## 14.1 Website cannot be accessed

**Possible causes:** Frontend service is stopped; the URL or Vite port changed; phone and computer are on different networks; firewall blocks the private-network port; browser has no network access.  
**Steps:** Check the Vite terminal for its current URL; reconnect to the same private Wi-Fi; try the URL on the nursery computer; ask the administrator to confirm frontend and backend services and private firewall rules.  
**Expected result:** The Overview page loads and backend status becomes Monitoring ready.  
**Contact technical personnel when:** The service is running but no device on the trusted network can reach it, or a firewall/network setting must change.

## 14.2 Dashboard shows no readings

**Possible causes:** Device has not sent telemetry; backend is unavailable; sensor values are invalid; the screen is waiting for its first update.  
**Steps:** Open Device status; check the last communication time; confirm ESP32 power and Wi-Fi; check Serial Monitor and wiring with the technical person.  
**Expected result:** A new accepted reading appears and the status becomes Current/LIVE.  
**Contact technical personnel when:** The device is powered and connected but no telemetry reaches the page.

## 14.3 ESP32 appears offline or stale

**Possible causes:** Power interruption, Wi-Fi disconnection, changed laptop address, backend unavailable, incorrect firmware backend URL, or the latest packet is older than the freshness window.  
**Steps:** Check power and Wi-Fi; confirm the backend is running; compare the configured backend URL with the current computer address; inspect Serial Monitor for connection failures.  
**Expected result:** After reconnection and a successful telemetry post, Device status shows a recent update.  
**Contact technical personnel when:** Reconnection does not succeed or firmware network settings need to be changed.

## 14.4 Soil reading looks incorrect or unstable

**Possible causes:** Probe is loose, damaged, poorly placed, near an edge, affected by inconsistent medium contact, or using unverified ADC bands/calibration.  
**Steps:** Check the probe's position and cable; compare the medium manually; review raw ADC and category in soil sensor details; do not treat the value as a percentage unless calibration is verified.  
**Expected result:** The probe produces a stable raw value and a plausible category for its position.  
**Contact technical personnel when:** Wiring is damaged, the ADC is saturated, or calibration capture/validation is needed.

## 14.5 DHT11 does not show temperature or humidity

**Possible causes:** Loose power/data/ground wire, incorrect pin, faulty sensor, unsupported board wiring, or an unavailable DHT sample.  
**Steps:** Check the sensor connection with power removed; confirm firmware uses GPIO 32; review Serial Monitor for an unavailable value; compare with a separate instrument.  
**Expected result:** Valid values appear on Live environment and the next telemetry update.  
**Contact technical personnel when:** The sensor remains unavailable after the wiring and supply are checked.

## 14.6 Buzzer does not respond

**Possible causes:** No buzzer installed; wiring or polarity/output type is incompatible; buzzer mode is muted; soil category is moderate or unknown; expected pattern has already played on entry into WET.  
**Steps:** Open Alerts & notifications and check whether sound alerts are Automatic or Muted; restore alerts if appropriate; review the current soil category; ask a technician to verify the active-high GPIO 14 circuit.  
**Expected result:** In AUTO mode, DRY sounds continuously, WET gives one five-beep group on entry, and MODERATELY MOIST/UNKNOWN remain quiet.  
**Contact technical personnel when:** AUTO is selected and the device reports a valid DRY/WET condition but the compatible buzzer does not respond.

## 14.7 Crop or batch registration fails

**Possible causes:** Required field is empty; batch ID already exists; seed count is outside 1-1,000,000; date is invalid; crop list failed to load.  
**Steps:** Review the form, use a unique ID, choose an existing crop, check the whole-number seed count and planting date, then save again.  
**Expected result:** A confirmation appears and the crop or batch is listed.  
**Contact technical personnel when:** The catalogue is unavailable or a valid form repeatedly returns a server error.

## 14.8 Growth observation cannot be saved

**Possible causes:** No batch selected; observation date missing; source/method note missing; a numeric value is invalid; backend connection failed.  
**Steps:** Select a batch, choose a valid date, enter the required source/method note, check numeric values, and retry. Leave unknown optional values blank.  
**Expected result:** A confirmation appears and the new record appears in Recent observations.  
**Contact technical personnel when:** The form is valid but save repeatedly fails. The interface does not offer editing/deleting saved observations.

## 14.9 Growth prediction or crop estimate is unavailable

**Possible causes:** No fresh reading; batch area and device area do not match; crop variety is not registered; soil state is unknown; crop requirements are not configured; the model is unavailable.  
**Steps:** Check the readiness panel and device status; confirm crop and variety; wait for a fresh reading in the matching monitoring area; use **Batch estimates** for AI timing or **Crop germination** for a crop-condition assessment and local timing pattern.  
**Expected result:** The AI timing estimate appears when the batch and current sensor conditions pass checks. Crop-pattern estimates use actual completed batches with recorded environmental conditions when at least three are available. Otherwise, the app shows a configured or published day range as a provisional baseline. AI results retain their training-data provenance for technical review and remain separate from observed germination.  
**Contact technical personnel when:** All displayed requirements appear ready but the result still fails, or the model/dataset is being deliberately replaced.

## 14.10 Historical records are missing

**Possible causes:** Wrong date range; no telemetry or observations were recorded during the period; device clock was unavailable; requested information belongs to the separate Growth records or Alerts page.  
**Steps:** Select a wider time range; confirm the device sent readings; check Growth records for observations and Alerts for alert history; check local database health with the administrator.  
**Expected result:** Existing records within the selected period appear with timestamps.  
**Contact technical personnel when:** The backend reports a database error or known records are absent from all relevant pages.

## 14.11 Wi-Fi is interrupted

**Possible causes:** Access point/hotspot interruption, changed password, weak signal, or nursery computer address change.  
**Steps:** Restore the private Wi-Fi; confirm the ESP32 reconnects; check that the backend computer is reachable; have the technician update firmware/network configuration if the address or password changed.  
**Expected result:** New telemetry appears after connectivity returns. Local buzzer behavior continues while disconnected, but the system does not retain a complete offline sensor history for later upload.  
**Contact technical personnel when:** The ESP32 cannot reconnect or its firmware credentials/URL must be changed.

---

# Chapter 15: System Limitations and Important Reminders

- A sensor reports the conditions at its placement. A single device does not cover the whole nursery or every tray.
- The DHT11 and capacitive soil probe have finite accuracy and can be affected by placement, wiring, supply stability, condensation, medium composition, and wear.
- The soil-state ADC bands are software categories, not validated moisture percentages. Calibrated percentage display requires successful device-specific calibration.
- Internet is not needed for routine browser access on the same local network after installation, but local Wi-Fi and computer/device power are required for connected monitoring. No new website readings arrive during a connectivity interruption.
- The local buzzer can continue its soil alert behavior without internet. Website alert history and remote buzzer commands need the local application/network connection.
- AI timing estimates are available when the model, batch, and current sensor readings are ready. The model has not been validated against observed outcomes from physical nursery batches, so treat estimates as guidance.
- Crop-pattern estimates use real saved germination dates and environmental conditions from completed batches when enough history exists. If it does not, the crop's configured or published day range is shown as a baseline, not as a learned prediction. Estimates do not confirm germination; check seeds directly and record actual emergence in Growth records.
- The system does not measure seed quality, sowing depth, seed-medium temperature, light, watering volume, pests, or disease.
- Historical analysis depends on readings and observations that were actually recorded. Missing periods cannot be reconstructed from the interface.
- No authentication or role separation is implemented. Use the system on a trusted private network only.
- Human inspection and agricultural judgment remain necessary. The application supports nursery decisions; it does not replace proper plant care or professional agricultural advice.

---

# Appendix A: Glossary of Terms

| Term | Simple meaning |
|---|---|
| ADC | A number produced when the ESP32 converts an analog sensor signal into a digital reading. |
| AI / machine learning | A computer model that estimates a result from input data. The app provides AI timing estimates, which should be compared with actual germination observations. |
| Batch | A group of seeds or seedlings planted and tracked together. |
| Calibrated moisture | A soil-moisture percentage calculated from verified reference samples for the configured sensor. |
| Crop-pattern estimate | An estimate based on similar completed batches and their actual germination dates when enough recorded data exists; otherwise a clearly labeled configured or published baseline. |
| DHT11 | The sensor used by the project to read air temperature and relative humidity. |
| ESP32 | The small controller that reads sensors, runs the local buzzer logic, and sends readings over Wi-Fi. |
| Fresh / live reading | A recent sensor record that falls within the application's configured freshness period. |
| Germination | The process where a seed begins growing and emerges. Only an observed event should be entered as actual germination. |
| Relative humidity | The amount of water vapor in air, shown as a percentage. |
| Soil condition | The firmware's categorical label: WET, MODERATELY MOIST, DRY, or UNKNOWN. |
| Stale reading | A saved reading that is too old to be treated as current. |
| Suitability score | A reference comparison score, not a probability of germination. |

# Appendix B: Sensor Measurement Units

| Reading | Unit / representation | Notes |
|---|---|---|
| Air temperature | Degrees Celsius (°C) | Read by DHT11. |
| Relative humidity | Percent (% RH) | Read by DHT11; describes air, not soil. |
| Soil raw reading | ADC count, 0-4095 | Used for categorical soil-state bands; not a percentage. |
| Soil condition | WET / MODERATELY MOIST / DRY / UNKNOWN | Fixed software classification from the soil sensor. |
| Calibrated soil moisture | Percent (%) or unavailable | Available only after the configured calibration is verified. |
| Seedling height | Centimeters (cm) | Manually measured and entered in Growth records. |
| Dates and times | Local browser display; device observations stored with timestamps | Time may depend on ESP32 clock synchronization. |

# Appendix C: Sample Crop Registration

This is an illustrative example, not an existing nursery record.

| Field | Example |
|---|---|
| Crop name | Tomato |
| Supported variety | Cherry Tomato |
| Seed / batch ID | TOM-2026-01 |
| Seeds planted | 24 |
| Planting date | December 1, 2026 |
| Monitoring area | Main Nursery |
| Tray identifier | Tray A1 |
| Initial status | Active |

# Appendix D: Sample Seedling Growth Record

This is an illustrative example. It must not be copied as an actual observation unless these values are measured in the nursery.

| Field | Illustrative value |
|---|---|
| Seedling batch | TOM-2026-01 · Tomato |
| Observation date | December 8, 2026 |
| Measured height | 3.4 cm, measured from medium surface to the highest leaf |
| First germination date | Leave blank unless actually observed and known |
| Temperature | 27.0 °C, if read at the observation time |
| Air humidity | 72% RH, if read at the observation time |
| Soil status | MODERATELY MOIST, if actually read at the observation time |
| Source / method note | “Ruler measurement from medium surface; Tray A1.” |

# Appendix E: Frequently Asked Questions

**Do I need to register an account?**  
No. The supplied interface has no user registration or login feature.

**Why is the soil value a word instead of a percentage?**  
The default sensor function reports a raw ADC category. A percentage is shown only after calibration is verified for the device.

**Does FAVORABLE mean my seeds have germinated?**  
No. It describes how the measured environment compares with configured crop references. Record actual emergence separately in Growth records.

**Can the system tell me the exact number of days left?**  
Yes. Select a supported active batch with a current valid sensor reading from its assigned area. The app labels the result as an AI Prediction and keeps it separate from actual germination observations. Its training data have not been validated against real nursery outcomes.

**Can I use an older sensor reading for an estimate?**  
No. Estimate workflows require fresh readings and report when required inputs are missing or stale.

**Why is the buzzer sounding?**  
In automatic mode, DRY soil causes a continuous sound. Entering WET causes one group of five short beeps. Moderate and unknown soil states are quiet. Check the actual medium and sensor before responding.

**Will the buzzer work if Wi-Fi is disconnected?**  
Yes, the local firmware uses the sensor and buzzer without requiring the website. New website readings and remote sound-control commands need connectivity.

**Can I download all sensor readings?**  
The current interface has time-filtered charts and tables but no sensor-history export. Growth observation records can be downloaded as CSV.

**Why is a crop missing from the germination assessment?**  
Check the Crop catalogue, variety list, live sensor connection, and batch area. A custom crop can be registered without having a crop-specific reference or model support.

**Who should I contact for help?**  
Contact the nursery's system administrator or the technical person responsible for the ESP32 and local application. No support email or phone number is specified in the project.

# Appendix F: Technical Support and System Information

## F.1 Where the system stores information

The backend uses the local SQLite database at `backend/data/agrinursery.db` by default. The database has relationships between crop entries, seedling batches, growth observations, sensor readings, calibration samples, environmental assessments, saved estimates, alerts, and application settings. Batch observations belong to a batch; sensor assessments and estimates refer to a crop and a sensor reading. Migrations are additive and designed to preserve existing records.

The main data groups are:

| Data group | Stored information |
|---|---|
| Crop catalogue and batches | Crop names, supported varieties, seed/batch ID, crop, variety, dates, monitoring area, tray, status, notes, seed count. |
| Sensor telemetry | Device and message identifiers, temperature, humidity, raw soil ADC, soil category, timestamps, validity, and connection metadata. |
| Calibration | Labeled dry, moderately moist, and wet reference samples and calibration status. |
| Growth observations | Observation date, manually measured height, actual germination date if known, optional environmental values, notes, and source/method note. |
| Assessments and estimates | Crop-profile environmental assessments and crop-reference estimates; the database also retains model prediction tables. |
| Alerts and settings | Alert status/history, nursery labels, warning/critical thresholds, area, sensor interval, and buzzer mode. |

## F.2 Application setup locations

| Item | Project location / setting |
|---|---|
| Start script | `start.ps1` in the project folder. |
| Backend environment configuration | `backend/.env`; key names are documented in `backend/.env.example`. Do not share secret values. |
| Backend API | FastAPI, normally port 8000. Health check: `/api/health`. Interactive API documentation is disabled. |
| Frontend | `frontend`; Vite development server normally uses port 5173 and prints the active URL. |
| Database | `backend/data/agrinursery.db` unless `DATABASE_PATH` changes it. |
| ESP32 sketch | `firmware/AgriNurseryESP32/AgriNurseryESP32.ino`. |
| ESP32 private configuration | `firmware/AgriNurseryESP32/secrets.h` for Wi-Fi name/password, server root URL, and device ID. Do not publish credentials. |

Environment keys used by the backend include `SERVER_HOST`, `SERVER_PORT`, `SERVER_PUBLIC_URL`, `FRONTEND_ORIGINS`, `DATABASE_PATH`, `AI_ENABLED`, `DATA_MANAGER_TOKEN`, `DATA_SOURCE_TIMEZONE`, `DEVICE_ID`, `DEVICE_ONLINE_TIMEOUT_SECONDS`, and `DEFAULT_MONITORING_AREA`. Set `AI_ENABLED=true` to enable experimental Random Forest estimates; production eligibility remains false. The canonical training dataset path is defined in backend configuration. Set a private data-manager token for protected data actions. It is not an account login system; keep the app on a trusted local network.

## F.3 Support handoff checklist

When reporting a problem to the administrator, provide:

- The date and approximate time of the problem.
- The browser page and exact status or error shown.
- Whether the backend health indicator is ready.
- Whether Device status says connected, stale, or disconnected.
- The time of the last successful reading.
- Whether power, Wi-Fi, sensor wiring, or the laptop network address recently changed.
- A redacted Serial Monitor message, if requested. Never send Wi-Fi passwords or private configuration files in a support screenshot.

**Support contact:** The repository does not specify an individual, help-desk address, or phone number. Contact the nursery's designated system administrator or technical personnel.

---

## Screenshot Capture Register

Replace the placeholders in the DOCX/PDF with actual screenshots from the running application when a safe, populated local instance is available. Capture the user interface as it appears; do not add controls or results that are not present.

| Figure | Page or view to capture |
|---|---|
| 1 | Overview page and navigation |
| 2 | Dashboard cards, live/stale status, and panels |
| 3 | Crop catalogue and crop form |
| 4 | Batch registration form |
| 5 | Registered batch list and status/edit controls |
| 6 | Growth records entry form and recent observations |
| 7 | Live environment cards and sensor details |
| 8 | Crop germination selectors, readiness, and actual result or unavailable state |
| 9 | Batch estimate readiness and AI timing result |
| 10 | Alert log and buzzer controls |
| 11 | Device status page |
| 12 | Monitoring history filter, charts, table, and alerts |
| 13 | Settings and calibration, with sensitive network information hidden |

