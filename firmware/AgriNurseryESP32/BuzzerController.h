#pragma once

#include <Arduino.h>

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
