#pragma once

#include <cstdint>

using uint8_t = std::uint8_t;
extern unsigned long fakeMillis;

constexpr int OUTPUT = 1;
constexpr int LOW = 0;
constexpr int HIGH = 1;

inline unsigned long millis() { return fakeMillis; }
inline void pinMode(uint8_t, int) {}
inline void digitalWrite(uint8_t, int) {}
