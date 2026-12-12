#include <cassert>

#include "../AgriNurseryESP32/BuzzerController.h"

unsigned long fakeMillis = 0;

static void updateAt(BuzzerController &controller, SoilCondition condition, unsigned long now) {
  fakeMillis = now;
  controller.update(condition);
}

int main() {
  BuzzerController buzzer(14);
  buzzer.begin();
  assert(!buzzer.isOn());

  updateAt(buzzer, SOIL_DRY, 1000);
  assert(buzzer.isOn());
  updateAt(buzzer, SOIL_DRY, 100000);
  assert(buzzer.isOn());
  updateAt(buzzer, SOIL_MODERATE, 100001);
  assert(!buzzer.isOn());
  updateAt(buzzer, SOIL_UNKNOWN, 100002);
  assert(!buzzer.isOn());

  updateAt(buzzer, SOIL_WET, 200000);
  assert(buzzer.isOn());
  updateAt(buzzer, SOIL_WET, 200179);
  assert(buzzer.isOn());
  updateAt(buzzer, SOIL_WET, 200180);
  assert(!buzzer.isOn());
  updateAt(buzzer, SOIL_WET, 200359);
  assert(!buzzer.isOn());
  updateAt(buzzer, SOIL_WET, 200360);
  assert(buzzer.isOn());
  updateAt(buzzer, SOIL_WET, 200540);
  assert(!buzzer.isOn());
  updateAt(buzzer, SOIL_WET, 200720);
  assert(buzzer.isOn());
  updateAt(buzzer, SOIL_WET, 200900);
  assert(!buzzer.isOn());
  updateAt(buzzer, SOIL_WET, 201599);
  assert(!buzzer.isOn());
  updateAt(buzzer, SOIL_WET, 201600);
  assert(buzzer.isOn());

  buzzer.setMode(BUZZER_FORCE_OFF);
  assert(!buzzer.isOn());
  updateAt(buzzer, SOIL_DRY, 201601);
  assert(!buzzer.isOn());
  assert(buzzer.mode() == BUZZER_FORCE_OFF);
  updateAt(buzzer, SOIL_WET, 201602);
  assert(!buzzer.isOn());
  updateAt(buzzer, SOIL_UNKNOWN, 201603);
  assert(!buzzer.isOn());

  buzzer.setMode(BUZZER_AUTO);
  updateAt(buzzer, SOIL_DRY, 201604);
  assert(buzzer.isOn());
  updateAt(buzzer, SOIL_UNKNOWN, 201605);
  assert(!buzzer.isOn());
  return 0;
}
