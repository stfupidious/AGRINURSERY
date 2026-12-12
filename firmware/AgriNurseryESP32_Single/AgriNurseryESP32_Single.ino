#include <Arduino.h>
#include <ArduinoJson.h>
#include <DHT.h>
#include <HTTPClient.h>
#include <math.h>
#include <Preferences.h>
#include <stdint.h>
#include <string.h>
#include <WiFi.h>
#include <time.h>

// Wi-Fi and backend settings for this sketch.
#define WIFI_SSID "jakilo"
#define WIFI_PASSWORD "123456789"
#define SERVER_URL "http://192.168.51.150:8000"
#define DEVICE_ID "AGRINURSERY_ESP32_01"

enum SoilCondition : uint8_t {
  SOIL_WET,
  SOIL_MODERATE,
  SOIL_DRY,
  SOIL_UNKNOWN
};

// AUTO is the local firmware default; the backend is only needed to receive
// an explicit website mute or unmute command.
enum BuzzerMode : uint8_t {
  BUZZER_AUTO,
  BUZZER_FORCE_OFF
};

class BuzzerController {
 private:
  enum WetPhase : uint8_t { WET_IDLE, BEEP_ON, BEEP_OFF, GROUP_PAUSE };

  uint8_t pin_;
  bool output_on_ = false;
  BuzzerMode mode_ = BUZZER_AUTO;
  SoilCondition previous_condition_ = SOIL_UNKNOWN;
  WetPhase wet_phase_ = WET_IDLE;
  uint8_t completed_beeps_ = 0;
  unsigned long phase_started_at_ = 0;

  static constexpr unsigned long BEEP_ON_MS = 180;
  static constexpr unsigned long BEEP_OFF_MS = 180;
  static constexpr unsigned long GROUP_PAUSE_MS = 700;
  static constexpr uint8_t BEEPS_PER_GROUP = 3;

  void write_(bool on) {
    output_on_ = on;
    digitalWrite(pin_, on ? HIGH : LOW);
  }

  void reset_wet_sequence_() {
    wet_phase_ = WET_IDLE;
    completed_beeps_ = 0;
    phase_started_at_ = millis();
  }

  void start_wet_group_(unsigned long now) {
    completed_beeps_ = 0;
    wet_phase_ = BEEP_ON;
    phase_started_at_ = now;
    write_(true);
  }

 public:
  explicit BuzzerController(uint8_t buzzer_pin) : pin_(buzzer_pin) {}

  void begin() {
    pinMode(pin_, OUTPUT);
    write_(false);
  }

  void setMode(BuzzerMode mode) {
    mode_ = mode;
    reset_wet_sequence_();
    if (mode_ == BUZZER_FORCE_OFF) {
      write_(false);
    }
  }

  BuzzerMode mode() const { return mode_; }
  bool isOn() const { return output_on_; }

  void update(SoilCondition condition) {
    const unsigned long now = millis();

    if (condition == SOIL_MODERATE) {
      reset_wet_sequence_();
      write_(false);
      previous_condition_ = condition;
      return;
    }

    // FORCE_OFF stays active until an explicit AUTO command arrives.
    if (mode_ == BUZZER_FORCE_OFF) {
      reset_wet_sequence_();
      write_(false);
      previous_condition_ = condition;
      return;
    }

    if (condition == SOIL_UNKNOWN) {
      reset_wet_sequence_();
      write_(false);
      previous_condition_ = condition;
      return;
    }

    if (condition == SOIL_DRY) {
      reset_wet_sequence_();
      write_(true);
      previous_condition_ = condition;
      return;
    }

    if (condition == SOIL_WET) {
      if (previous_condition_ != SOIL_WET || wet_phase_ == WET_IDLE) {
        start_wet_group_(now);
      } else if (wet_phase_ == BEEP_ON && now - phase_started_at_ >= BEEP_ON_MS) {
        write_(false);
        ++completed_beeps_;
        phase_started_at_ = now;
        wet_phase_ = completed_beeps_ == BEEPS_PER_GROUP ? GROUP_PAUSE : BEEP_OFF;
      } else if (wet_phase_ == BEEP_OFF && now - phase_started_at_ >= BEEP_OFF_MS) {
        write_(true);
        phase_started_at_ = now;
        wet_phase_ = BEEP_ON;
      } else if (wet_phase_ == GROUP_PAUSE && now - phase_started_at_ >= GROUP_PAUSE_MS) {
        start_wet_group_(now);
      }
      previous_condition_ = condition;
      return;
    }

    reset_wet_sequence_();
    write_(false);
    previous_condition_ = SOIL_UNKNOWN;
  }
};

// Keep these references and thresholds in sync with backend/app/services/sensors.py.
static constexpr int SOIL_PIN = 33;
static constexpr int DHT_PIN = 32;
static constexpr int BUZZER_PIN = 14;
static constexpr int DRY_REFERENCE_ADC = 4095;
static constexpr int NORMAL_REFERENCE_ADC = 1820;
static constexpr int WET_REFERENCE_ADC = 1286;
static constexpr float DRY_MAX_MOISTURE_PERCENT = 20.0f;
static constexpr float NORMAL_MAX_MOISTURE_PERCENT = 90.0f;

static constexpr uint32_t DHT_SAMPLE_INTERVAL_MS = 2000;
static constexpr uint32_t SOIL_SAMPLE_INTERVAL_MS = 500;
static constexpr uint32_t CONFIG_CHECK_INTERVAL_MS = 2000;
static constexpr uint32_t TELEMETRY_RETRY_INTERVAL_MS = 5000;
static constexpr uint32_t SERIAL_STATUS_INTERVAL_MS = 5000;
static constexpr uint32_t DEFAULT_SAMPLE_INTERVAL_SECONDS = 30;
static constexpr uint32_t WIFI_RETRY_INTERVAL_MS = 10000;
static constexpr uint32_t HTTP_CONNECT_TIMEOUT_MS = 5000;
static constexpr uint32_t HTTP_TIMEOUT_MS = 8000;
static constexpr char FIRMWARE_VERSION[] = "3.3.0";

DHT dht(DHT_PIN, DHT11);
BuzzerController buzzer(BUZZER_PIN);
Preferences preferences;

struct SensorSnapshot {
  float temperature;
  float humidity;
  bool temperatureValid;
  bool humidityValid;
  bool soilValid;
  int soilRaw;
  SoilCondition soilCondition;
  uint32_t soilGeneration;
  time_t observedEpoch;
};

struct BuzzerSnapshot {
  BuzzerMode mode;
  bool on;
  uint32_t commandRevision;
};

struct PendingBuzzerCommand {
  bool available;
  BuzzerMode mode;
  uint32_t revision;
};

enum BackendStatus : uint8_t {
  BACKEND_DISCONNECTED,
  BACKEND_REACHABLE,
  BACKEND_ONLINE,
  BACKEND_ERROR
};

struct BackendSnapshot {
  BackendStatus status;
  int httpStatus;
  bool telemetryAccepted;
  char responseMessage[160];
};

static portMUX_TYPE stateMux = portMUX_INITIALIZER_UNLOCKED;
static SensorSnapshot sensorState = {NAN, NAN, false, false, false, 0, SOIL_UNKNOWN, 0, 0};
static BuzzerSnapshot buzzerState = {BUZZER_AUTO, false, 0};
static PendingBuzzerCommand pendingCommand = {false, BUZZER_AUTO, 0};
static BackendSnapshot backendSnapshot = {BACKEND_DISCONNECTED, 0, false, "No telemetry attempt yet"};
static uint32_t configuredSampleIntervalSeconds = DEFAULT_SAMPLE_INTERVAL_SECONDS;
static uint64_t messageCounter = 0;
static String messageDeviceSuffix;
static String backendCalibrationStatus = "not_configured";
static String backendCalibrationState = "calibration_required";
static uint32_t backendCalibrationVersion = 0;

static String soilConditionText(SoilCondition condition) {
  switch (condition) {
    case SOIL_WET: return "WET";
    case SOIL_MODERATE: return "MODERATELY MOIST";
    case SOIL_DRY: return "DRY";
    default: return "UNKNOWN";
  }
}

static String buzzerModeText(BuzzerMode mode) {
  return mode == BUZZER_FORCE_OFF ? "FORCE_OFF" : "AUTO";
}

static String buildApiUrl(const char *path) {
  String base = String(SERVER_URL);
  while (base.endsWith("/")) base.remove(base.length() - 1);
  // Accept either a server root or a mistakenly configured root ending in
  // /api, but always produce exactly one /api path segment.
  if (base.endsWith("/api")) base.remove(base.length() - 4);
  return base + "/api/" + path;
}

static float soilMoisturePercentage(int adc) {
  if (adc < 0 || adc > 4095) return -1.0f;
  if (adc >= NORMAL_REFERENCE_ADC) {
    return ((DRY_REFERENCE_ADC - adc) / static_cast<float>(DRY_REFERENCE_ADC - NORMAL_REFERENCE_ADC)) * 50.0f;
  }
  if (adc >= WET_REFERENCE_ADC) {
    return 50.0f + ((NORMAL_REFERENCE_ADC - adc) / static_cast<float>(NORMAL_REFERENCE_ADC - WET_REFERENCE_ADC)) * 50.0f;
  }
  return 100.0f;
}

static SoilCondition classifySoil(int raw, bool valid) {
  if (!valid) return SOIL_UNKNOWN;
  const float percent = soilMoisturePercentage(raw);
  if (percent < 0.0f) return SOIL_UNKNOWN;
  if (percent <= DRY_MAX_MOISTURE_PERCENT) return SOIL_DRY;
  if (percent <= NORMAL_MAX_MOISTURE_PERCENT) return SOIL_MODERATE;
  return SOIL_WET;
}

static void publishBuzzerState() {
  portENTER_CRITICAL(&stateMux);
  buzzerState.mode = buzzer.mode();
  buzzerState.on = buzzer.isOn();
  portEXIT_CRITICAL(&stateMux);
}

static void persistBuzzerState() {
  uint32_t revision;
  portENTER_CRITICAL(&stateMux);
  revision = buzzerState.commandRevision;
  portEXIT_CRITICAL(&stateMux);
  preferences.putString("buz_mode", buzzer.mode() == BUZZER_FORCE_OFF ? "force_off" : "auto");
  preferences.putUInt("buz_revision", revision);
  publishBuzzerState();
}

static void queueBuzzerCommand(const char *modeText, uint32_t revision) {
  BuzzerMode mode;
  if (strcmp(modeText, "force_off") == 0) {
    mode = BUZZER_FORCE_OFF;
  } else if (strcmp(modeText, "auto") == 0) {
    mode = BUZZER_AUTO;
  } else {
    return; // Missing or unknown values never change local automatic operation.
  }

  portENTER_CRITICAL(&stateMux);
  if (!pendingCommand.available || revision > pendingCommand.revision) {
    pendingCommand.available = true;
    pendingCommand.mode = mode;
    pendingCommand.revision = revision;
  }
  portEXIT_CRITICAL(&stateMux);
}

static void applyPendingBuzzerCommand() {
  PendingBuzzerCommand command;
  portENTER_CRITICAL(&stateMux);
  command = pendingCommand;
  pendingCommand.available = false;
  portEXIT_CRITICAL(&stateMux);

  if (!command.available || command.revision <= buzzerState.commandRevision) return;
  portENTER_CRITICAL(&stateMux);
  buzzerState.commandRevision = command.revision;
  portEXIT_CRITICAL(&stateMux);
  buzzer.setMode(command.mode); // FORCE_OFF immediately drives GPIO 14 LOW.
  persistBuzzerState();
  Serial.printf("Buzzer command applied: %s (revision %lu)\n",
                buzzerModeText(command.mode).c_str(),
                static_cast<unsigned long>(command.revision));
}

static SensorSnapshot copySensorState() {
  SensorSnapshot copy;
  portENTER_CRITICAL(&stateMux);
  copy = sensorState;
  portEXIT_CRITICAL(&stateMux);
  return copy;
}

static BuzzerSnapshot copyBuzzerState() {
  BuzzerSnapshot copy;
  portENTER_CRITICAL(&stateMux);
  copy = buzzerState;
  portEXIT_CRITICAL(&stateMux);
  return copy;
}

static const char *backendStatusText(BackendStatus status) {
  switch (status) {
    case BACKEND_REACHABLE: return "REACHABLE";
    case BACKEND_ONLINE: return "ONLINE";
    case BACKEND_ERROR: return "ERROR";
    default: return "DISCONNECTED";
  }
}

static void setBackendSnapshot(BackendStatus status, int httpStatus, bool accepted, const char *responseMessage) {
  char message[sizeof(backendSnapshot.responseMessage)] = {};
  if (responseMessage && responseMessage[0] != '\0') {
    snprintf(message, sizeof(message), "%s", responseMessage);
  }
  portENTER_CRITICAL(&stateMux);
  backendSnapshot.status = status;
  backendSnapshot.httpStatus = httpStatus;
  backendSnapshot.telemetryAccepted = accepted;
  memcpy(backendSnapshot.responseMessage, message, sizeof(message));
  portEXIT_CRITICAL(&stateMux);
}

static BackendSnapshot copyBackendSnapshot() {
  BackendSnapshot copy;
  portENTER_CRITICAL(&stateMux);
  copy = backendSnapshot;
  portEXIT_CRITICAL(&stateMux);
  return copy;
}

static String responseDetail(const String &body) {
  if (body.length() == 0) return "";
  DynamicJsonDocument response(1024);
  if (deserializeJson(response, body) != DeserializationError::Ok) return "";
  const char *detail = response["detail"] | "";
  if (detail[0] != '\0') return String(detail);
  const char *message = response["message"] | "";
  if (message[0] != '\0') return String(message);
  return "";
}

static void updateSensorReadings() {
  static uint32_t lastSoilSample = 0;
  static uint32_t lastDhtSample = 0;
  const uint32_t now = millis();

  if (now - lastSoilSample >= SOIL_SAMPLE_INTERVAL_MS) {
    lastSoilSample = now;
    const int raw = analogRead(SOIL_PIN);
    const bool valid = raw >= 0 && raw <= 4095;
    const SoilCondition next = classifySoil(raw, valid);
    portENTER_CRITICAL(&stateMux);
    if (next != sensorState.soilCondition) ++sensorState.soilGeneration;
    sensorState.soilRaw = raw;
    sensorState.soilValid = valid;
    sensorState.soilCondition = next;
    sensorState.observedEpoch = time(nullptr);
    portEXIT_CRITICAL(&stateMux);
  }

  if (now - lastDhtSample >= DHT_SAMPLE_INTERVAL_MS) {
    lastDhtSample = now;
    const float temperature = dht.readTemperature();
    const float humidity = dht.readHumidity();
    portENTER_CRITICAL(&stateMux);
    sensorState.temperature = temperature;
    sensorState.humidity = humidity;
    sensorState.temperatureValid = isfinite(temperature) && temperature >= -40.0f && temperature <= 80.0f;
    sensorState.humidityValid = isfinite(humidity) && humidity >= 0.0f && humidity <= 100.0f;
    sensorState.observedEpoch = time(nullptr);
    portEXIT_CRITICAL(&stateMux);
  }
}

static void writeObservedAt(JsonDocument &payload, time_t epoch) {
  // The backend uses this field for freshness and falls back to receipt time
  // when clock skew exceeds its tolerance. Omit it until NTP is plausible.
  if (epoch < 1700000000) return;
  struct tm utc;
  gmtime_r(&epoch, &utc);
  char stamp[25];
  strftime(stamp, sizeof(stamp), "%Y-%m-%dT%H:%M:%SZ", &utc);
  payload["observed_at"] = stamp;
}

static void readServerCommand(JsonDocument &response) {
  const char *mode = response["buzzer_mode"] | "";
  if (mode[0] == '\0' || !response["buzzer_command_revision"].is<uint32_t>()) return;
  queueBuzzerCommand(mode, response["buzzer_command_revision"].as<uint32_t>());
}

static bool fetchDeviceConfig() {
  if (WiFi.status() != WL_CONNECTED) return false;
  const String endpoint = buildApiUrl("device/config");
  HTTPClient http;
  http.setConnectTimeout(HTTP_CONNECT_TIMEOUT_MS);
  http.setTimeout(HTTP_TIMEOUT_MS);
  if (!http.begin(endpoint)) {
    Serial.printf("Device config setup failed: cannot open %s; Wi-Fi status=%d, backend=%s\n",
                  endpoint.c_str(), static_cast<int>(WiFi.status()), SERVER_URL);
    return false;
  }
  const int status = http.GET();
  bool success = false;
  String responseBody;
  if (status >= 200 && status < 300) {
    DynamicJsonDocument response(4096);
    if (deserializeJson(response, http.getString()) == DeserializationError::Ok) {
      readServerCommand(response);
      const uint32_t sampleSeconds = response["sample_interval_seconds"] | DEFAULT_SAMPLE_INTERVAL_SECONDS;
      configuredSampleIntervalSeconds = constrain(sampleSeconds, 10UL, 3600UL);
      const char *calibrationStatus = response["soil_calibration_status"] | "not_configured";
      backendCalibrationStatus = calibrationStatus;
      const char *calibrationState = response["soil_calibration_state"] | "calibration_required";
      backendCalibrationState = calibrationState;
      backendCalibrationVersion = response["soil_calibration_version"] | 0U;
      success = true;
    }
  } else if (status > 0) {
    responseBody = http.getString();
    responseBody.replace('\r', ' ');
    responseBody.replace('\n', ' ');
    if (responseBody.length() > 180) responseBody.remove(180);
  }
  const String errorText = status <= 0 ? http.errorToString(status) : String();
  http.end();
  if (status <= 0) {
    Serial.printf("Device config connection failed: HTTP %d (%s); Wi-Fi status=%d, ESP32 IP=%s, backend=%s, endpoint=%s\n",
                  status, errorText.c_str(), static_cast<int>(WiFi.status()),
                  WiFi.localIP().toString().c_str(), SERVER_URL, endpoint.c_str());
  } else if (!success) {
    Serial.printf("Device config rejected: HTTP %d from %s; response=%s\n",
                  status, endpoint.c_str(), responseBody.c_str());
  }
  return success;
}

static String makeMessageId() {
  ++messageCounter;
  const size_t savedBytes = preferences.putULong64("msg_seq", messageCounter);
  if (savedBytes != sizeof(messageCounter)) {
    Serial.println("Warning: telemetry sequence could not be saved to NVS.");
    return "";
  }
  char suffix[40];
  snprintf(suffix, sizeof(suffix), "%s-%llu", messageDeviceSuffix.c_str(),
           static_cast<unsigned long long>(messageCounter));
  return String(DEVICE_ID) + "-" + suffix;
}

static bool sendTelemetry(const String &messageId, const SensorSnapshot &reading, const BuzzerSnapshot &buzzerCopy) {
  const String endpoint = buildApiUrl("telemetry");
  if (WiFi.status() != WL_CONNECTED) {
    setBackendSnapshot(BACKEND_DISCONNECTED, 0, false, "Wi-Fi is disconnected");
    Serial.printf("Telemetry skipped: Wi-Fi disconnected (status=%d); backend=%s, endpoint=%s\n",
                  static_cast<int>(WiFi.status()), SERVER_URL, endpoint.c_str());
    return false;
  }

  DynamicJsonDocument payload(1024);
  payload["device_id"] = DEVICE_ID;
  payload["message_id"] = messageId;
  if (reading.temperatureValid) payload["temperature"] = reading.temperature;
  else payload["temperature"] = nullptr;
  if (reading.humidityValid) payload["humidity"] = reading.humidity;
  else payload["humidity"] = nullptr;
  if (reading.soilValid) payload["soil_raw"] = reading.soilRaw;
  else payload["soil_raw"] = nullptr;
  String soilState = soilConditionText(reading.soilCondition);
  soilState.toLowerCase();
  soilState.replace(" ", "_");
  payload["soil_state"] = soilState;
  payload["soil_sensor_status"] = reading.soilValid ? "valid" : "sensor_unavailable";
  payload["soil_calibration_status"] = backendCalibrationStatus;
  payload["soil_calibration_state"] = backendCalibrationState;
  payload["soil_calibration_version"] = backendCalibrationVersion;
  payload["wifi_rssi"] = WiFi.RSSI();
  payload["device_ip"] = WiFi.localIP().toString();
  payload["firmware_version"] = FIRMWARE_VERSION;
  payload["buzzer_on"] = buzzerCopy.on;
  payload["buzzer_mode"] = buzzerCopy.mode == BUZZER_FORCE_OFF ? "force_off" : "auto";
  payload["buzzer_command_revision"] = buzzerCopy.commandRevision;
  writeObservedAt(payload, reading.observedEpoch);

  String body;
  serializeJson(payload, body);
  const String temperatureText = reading.temperatureValid ? String(reading.temperature, 2) : String("unavailable");
  const String humidityText = reading.humidityValid ? String(reading.humidity, 2) : String("unavailable");
  const String soilRawText = reading.soilValid ? String(reading.soilRaw) : String("unavailable");
  Serial.printf("Telemetry outgoing: device=%s message=%s temperature=%s C temperature_status=%s humidity=%s %% humidity_status=%s soil_raw=%s soil_state=%s soil_sensor_status=%s\n",
                DEVICE_ID, messageId.c_str(), temperatureText.c_str(), reading.temperatureValid ? "valid" : "invalid",
                humidityText.c_str(),
                reading.humidityValid ? "valid" : "invalid",
                soilRawText.c_str(), soilConditionText(reading.soilCondition).c_str(),
                reading.soilValid ? "valid" : "sensor_unavailable");
  Serial.printf("Telemetry JSON: %s\n", body.c_str());
  HTTPClient http;
  http.setConnectTimeout(HTTP_CONNECT_TIMEOUT_MS);
  http.setTimeout(HTTP_TIMEOUT_MS);
  if (!http.begin(endpoint)) {
    setBackendSnapshot(BACKEND_DISCONNECTED, -1, false, "HTTP client could not open the telemetry endpoint");
    const String localIp = WiFi.localIP().toString();
    Serial.printf("Telemetry setup failed: HTTPClient could not open %s; Wi-Fi IP=%s, backend=%s\n",
                  endpoint.c_str(), localIp.c_str(), SERVER_URL);
    return false;
  }
  http.addHeader("Content-Type", "application/json");
  const int status = http.POST(body);
  bool accepted = false;
  bool acceptanceFieldPresent = false;
  bool duplicate = false;
  String responseBody;
  if (status > 0) responseBody = http.getString();
  if (status >= 200 && status < 300) {
    DynamicJsonDocument response(2048);
    if (deserializeJson(response, responseBody) == DeserializationError::Ok) {
      acceptanceFieldPresent = response["accepted"].is<bool>();
      accepted = acceptanceFieldPresent && response["accepted"].as<bool>();
      duplicate = response["duplicate"] | false;
    }
    if (accepted) {
      readServerCommand(response);
    }
  }
  const String errorText = status <= 0 ? http.errorToString(status) : String();
  String responseMessage;
  if (status <= 0) {
    responseMessage = errorText.length() ? errorText : "No HTTP response from backend";
  } else if (accepted) {
    responseMessage = duplicate ? "Duplicate retry acknowledged; original telemetry is stored" : "Telemetry accepted and stored";
  } else {
    responseMessage = responseDetail(responseBody);
    if (responseMessage.length() == 0 && status >= 200 && status < 300 && !acceptanceFieldPresent) {
      responseMessage = "Backend response did not contain a Boolean accepted field";
    } else if (responseMessage.length() == 0) {
      responseMessage = "Backend returned no response message";
    }
  }
  BackendStatus nextStatus = BACKEND_ERROR;
  if (status <= 0) nextStatus = BACKEND_DISCONNECTED;
  else if (accepted) nextStatus = BACKEND_ONLINE;
  else if (status == 422 || (status >= 200 && status < 300 && acceptanceFieldPresent)) nextStatus = BACKEND_REACHABLE;
  http.end();
  setBackendSnapshot(nextStatus, status, accepted, responseMessage.c_str());
  Serial.printf("Backend Status: %s\nHTTP Status: %d\nTelemetry Accepted: %s\nResponse Message: %s\n",
                backendStatusText(nextStatus), status, accepted ? "YES" : "NO", responseMessage.c_str());
  if (status <= 0) {
    const String localIp = WiFi.localIP().toString();
    Serial.printf("Telemetry connection failed: HTTP %d (%s); Wi-Fi status=%d, ESP32 IP=%s, backend=%s, endpoint=%s\n",
                  status, errorText.c_str(), static_cast<int>(WiFi.status()),
                  localIp.c_str(), SERVER_URL, endpoint.c_str());
  } else if (!accepted) {
    Serial.printf("Telemetry not accepted by %s\n", endpoint.c_str());
  }
  return accepted;
}

static void networkTask(void *parameter) {
  (void)parameter;
  uint32_t lastConfigAttempt = 0;
  uint32_t lastTelemetryAttempt = 0;
  uint32_t lastSuccessfulTelemetry = 0;
  uint32_t postedSoilGeneration = 0;
  bool hasPostedTelemetry = false;
  String pendingMessageId;
  SensorSnapshot pendingSensorSnapshot;
  BuzzerSnapshot pendingBuzzerSnapshot;

  for (;;) {
    const uint32_t now = millis();
    if (WiFi.status() != WL_CONNECTED) {
      setBackendSnapshot(BACKEND_DISCONNECTED, 0, false, "Wi-Fi is disconnected");
      vTaskDelay(pdMS_TO_TICKS(300));
      continue;
    }

    if (now - lastConfigAttempt >= CONFIG_CHECK_INTERVAL_MS) {
      lastConfigAttempt = now;
      fetchDeviceConfig();
    }

    const SensorSnapshot reading = copySensorState();
    const bool stateChanged = !hasPostedTelemetry || reading.soilGeneration != postedSoilGeneration;
    const uint32_t sampleInterval = configuredSampleIntervalSeconds * 1000UL;
    const bool intervalElapsed = !hasPostedTelemetry || now - lastSuccessfulTelemetry >= sampleInterval;
    const bool retryElapsed = now - lastTelemetryAttempt >= TELEMETRY_RETRY_INTERVAL_MS;
    if ((stateChanged || intervalElapsed) && retryElapsed) {
      lastTelemetryAttempt = now;
      if (pendingMessageId.length() == 0) {
        pendingMessageId = makeMessageId();
        if (pendingMessageId.length() == 0) {
          vTaskDelay(pdMS_TO_TICKS(100));
          continue;
        }
        pendingSensorSnapshot = reading;
        pendingBuzzerSnapshot = copyBuzzerState();
      }
      if (sendTelemetry(pendingMessageId, pendingSensorSnapshot, pendingBuzzerSnapshot)) {
        hasPostedTelemetry = true;
        postedSoilGeneration = pendingSensorSnapshot.soilGeneration;
        lastSuccessfulTelemetry = millis();
        pendingMessageId = "";
      }
    }
    vTaskDelay(pdMS_TO_TICKS(100));
  }
}

static void maintainWiFi() {
  static uint32_t lastAttempt = 0;
  static bool firstAttemptMade = false;
  if (WiFi.status() == WL_CONNECTED || (firstAttemptMade && millis() - lastAttempt < WIFI_RETRY_INTERVAL_MS)) return;
  firstAttemptMade = true;
  lastAttempt = millis();
  Serial.printf("Connecting Wi-Fi: %s\n", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

static void printStatus() {
  const SensorSnapshot reading = copySensorState();
  const BuzzerSnapshot buzzerCopy = copyBuzzerState();
  const BackendSnapshot backend = copyBackendSnapshot();

  Serial.println("========================================");
  Serial.println("AGRINURSERY ESP32 MONITOR");
  Serial.println("========================================");
  Serial.printf("Device ID: %s\n", DEVICE_ID);
  if (reading.temperatureValid) Serial.printf("Temperature: %.2f C\n", reading.temperature);
  else Serial.println("Temperature: unavailable");
  if (reading.humidityValid) Serial.printf("Humidity: %.2f %%\n", reading.humidity);
  else Serial.println("Humidity: unavailable");
  if (reading.soilValid) Serial.printf("Soil Raw ADC: %d\n", reading.soilRaw);
  else Serial.println("Soil Raw ADC: unavailable");
  Serial.printf("Soil Status: %s\n", soilConditionText(reading.soilCondition).c_str());
  Serial.printf("Buzzer Mode: %s\n", buzzerModeText(buzzerCopy.mode).c_str());
  Serial.printf("Buzzer State: %s\n", buzzerCopy.on ? "ON" : "OFF");
  Serial.printf("WiFi Status: %s (code %d)", WiFi.status() == WL_CONNECTED ? "CONNECTED" : "DISCONNECTED", static_cast<int>(WiFi.status()));
  if (WiFi.status() == WL_CONNECTED) Serial.printf(" (%d dBm)", WiFi.RSSI());
  Serial.println();
  const String localIp = WiFi.localIP().toString();
  const String telemetryEndpoint = buildApiUrl("telemetry");
  Serial.printf("ESP32 IP: %s\n", localIp.c_str());
  Serial.printf("Backend URL: %s\n", SERVER_URL);
  Serial.printf("Telemetry endpoint: %s\n", telemetryEndpoint.c_str());
  Serial.printf("Backend Status: %s\n", backendStatusText(backend.status));
  if (backend.httpStatus == 0) Serial.println("HTTP Status: N/A");
  else Serial.printf("HTTP Status: %d\n", backend.httpStatus);
  Serial.printf("Telemetry Accepted: %s\n", backend.telemetryAccepted ? "YES" : "NO");
  Serial.printf("Response Message: %s\n", backend.responseMessage);
  Serial.println("========================================");
}

void setup() {
  Serial.begin(115200);
  analogReadResolution(12);
  pinMode(SOIL_PIN, INPUT);
  dht.begin();
  buzzer.begin();

  preferences.begin("agrinursery", false);
  messageCounter = preferences.getULong64("msg_seq", 0);
  const String savedMode = preferences.getString("buz_mode", "auto");
  buzzerState.commandRevision = preferences.getUInt("buz_revision", 0);
  buzzer.setMode(savedMode == "force_off" ? BUZZER_FORCE_OFF : BUZZER_AUTO);
  publishBuzzerState();

  WiFi.mode(WIFI_STA);
  messageDeviceSuffix = WiFi.macAddress();
  messageDeviceSuffix.replace(":", "");
  configTime(0, 0, "pool.ntp.org", "time.nist.gov");
  maintainWiFi();

  xTaskCreatePinnedToCore(networkTask, "AgriNurseryNetwork", 8192, nullptr, 1, nullptr, 0);
  Serial.println("AgriNursery firmware ready; local buzzer mode defaults to AUTO.");
}

void loop() {
  static uint32_t lastSerialStatus = 0;
  const BuzzerMode priorMode = buzzer.mode();

  maintainWiFi();
  updateSensorReadings();
  const SensorSnapshot reading = copySensorState();
  buzzer.update(reading.soilCondition);
  applyPendingBuzzerCommand();

  // Applying a remote AUTO command resumes the current condition immediately.
  buzzer.update(reading.soilCondition);
  if (buzzer.mode() != priorMode) persistBuzzerState();
  else publishBuzzerState();

  if (millis() - lastSerialStatus >= SERIAL_STATUS_INTERVAL_MS) {
    lastSerialStatus = millis();
    printStatus();
  }
  yield();
}

