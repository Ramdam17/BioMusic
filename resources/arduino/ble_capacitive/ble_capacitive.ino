/*
 * BioMusic — BLE capacitive sensor peripheral (Adafruit Feather 32u4 Bluefruit LE).
 *
 * Publishes the EMA-smoothed capacitive reading as a uint16 (little-endian) by
 * notification on characteristic 0xFFF1 of custom service 0xFFF0. The Python
 * bridge discovers the board by service UUID, subscribes, and feeds the value
 * into the calibration -> MIDI note pipeline.
 *
 * Wiring: 10M resistor between A1 (reference) and A0 (sense).
 * The onboard Bluefruit module uses pins 8 (CS), 7 (IRQ), 4 (RST) — no conflict
 * with the analog sensor pins.
 */

#include <Arduino.h>
#include <SPI.h>
#include <CapacitiveSensor.h>
#include "Adafruit_BLE.h"
#include "Adafruit_BluefruitLE_SPI.h"

#define BLUEFRUIT_SPI_CS   8
#define BLUEFRUIT_SPI_IRQ  7
#define BLUEFRUIT_SPI_RST  4

// Sensor: 10M resistor between A1 and A0; A0 is the sense pin
CapacitiveSensor cs = CapacitiveSensor(A1, A0);

Adafruit_BluefruitLE_SPI ble(BLUEFRUIT_SPI_CS, BLUEFRUIT_SPI_IRQ, BLUEFRUIT_SPI_RST);

// EMA smoothing — same lambda as the serial firmware, preserves signal character
static const double LAMBDA = 0.1;
static double smoothed = 0.0;

// Samples per capacitive read — matches the original serial test sketch.
//
// Two measured properties to keep in mind before changing this value:
//   - Read time is linear in the sample count: 16.6 ms per sample in the setup
//     measured here, so 5 -> 12 Hz, 10 -> 6 Hz, 20 -> 3 Hz, 30 -> 2 Hz.
//   - capacitiveSensor(N) returns a SUM over N samples, not an average, so the
//     value scale moves with N. Changing this invalidates the a/b/c/d
//     calibration thresholds and requires recalibrating.
// Short-term noise measured ~0.03% of signal regardless of N, so raising the
// count does not help the multi-second wander seen in practice.
static const uint8_t CS_SAMPLES = 30;
static const uint16_t LOOP_DELAY_MS = 5;

// Autocalibration disabled, as in the original test sketch. The library default
// is 20 s; enabling it absorbs baseline wander but also swallows any touch held
// longer than the period, and re-zeroes the signal after each recalibration.
// To enable, pass a period in ms (e.g. 20000UL) instead of 0xFFFFFFFF below.
static const unsigned long AUTOCAL_MILLIS = 0xFFFFFFFF;

static int32_t charId = 0;

// Re-print forever rather than printing once: the 32u4's USB CDC discards
// output written while no host is attached, so a print-once error message is
// invisible unless a monitor happens to be open at that instant.
static void fatal(const __FlashStringHelper *msg) {
  while (1) {
    Serial.print(F("FATAL: "));
    Serial.println(msg);
    delay(1000);
  }
}

void setup() {
  cs.set_CS_AutocaL_Millis(AUTOCAL_MILLIS);  // disabled — see constant above

  Serial.begin(115200);
  // Deliberately not waiting for a USB host — the board must run untethered

  if (!ble.begin(false)) {
    fatal(F("Bluefruit module not found — check the board variant"));
  }

  // ATI: confirms this is a Bluefruit LE module and reports its firmware
  // version. The USB PID alone cannot distinguish this board from the
  // Feather 32u4 Basic Proto.
  Serial.println(F("--- Bluefruit module info (ATI) ---"));
  ble.info();

  // Rebuild the GATT table on every boot so board state is deterministic
  // rather than dependent on whatever is left in the module's NVM.
  if (!ble.sendCommandCheckOK(F("AT+GATTCLEAR"))) {
    fatal(F("AT+GATTCLEAR failed"));
  }
  if (!ble.sendCommandCheckOK(F("AT+GAPDEVNAME=BioMusic"))) {
    fatal(F("AT+GAPDEVNAME failed"));
  }

  int32_t serviceId = 0;
  if (!ble.sendCommandWithIntReply(F("AT+GATTADDSERVICE=UUID=0xFFF0"), &serviceId)) {
    fatal(F("AT+GATTADDSERVICE failed"));
  }

  // No DATATYPE parameter: this module ships Bluefruit firmware 0.6.7, which
  // rejects it outright ("Option Error: DATATYPE=2"). Omitting it yields the
  // default byte-array behaviour, which is exactly what is wanted — values are
  // written as explicit little-endian hex byte pairs below.
  if (!ble.sendCommandWithIntReply(
        F("AT+GATTADDCHAR=UUID=0xFFF1,PROPERTIES=0x12,MIN_LEN=2,MAX_LEN=2,VALUE=00-00"),
        &charId)) {
    fatal(F("AT+GATTADDCHAR failed"));
  }

  // MANDATORY: on Bluefruit AT firmware a custom service UUID does NOT reach
  // the advertisement on its own. Without this, a central scanning by service
  // UUID finds nothing.
  //   02 01 06      flags: LE General Discoverable, BR/EDR not supported
  //   03 02 F0 FF   16-bit service UUID list, 0xFFF0 little-endian
  if (!ble.sendCommandCheckOK(F("AT+GAPSETADVDATA=02-01-06-03-02-F0-FF"))) {
    fatal(F("AT+GAPSETADVDATA failed"));
  }

  ble.sendCommandCheckOK(F("AT+GATTLIST"));  // debug echo of the GATT table

  ble.reset();  // ATZ — required for the new GATT table to take effect

  Serial.print(F("BLE ready — service 0xFFF0 / char 0xFFF1, charId="));
  Serial.println(charId);
}

void loop() {
  long total = cs.capacitiveSensor(CS_SAMPLES);
  if (total < 0) total = 0;

  smoothed = LAMBDA * (double) total + (1.0 - LAMBDA) * smoothed;

  // Clamp to uint16 — raw readings exceed 1023 (calibration threshold d=4096)
  uint32_t clamped = (uint32_t) smoothed;
  if (clamped > 65535UL) clamped = 65535UL;
  uint16_t value = (uint16_t) clamped;

  // Little-endian hex byte pair: low byte first
  char payload[6];
  snprintf(payload, sizeof(payload), "%02X-%02X",
           (unsigned int) (value & 0xFF),
           (unsigned int) ((value >> 8) & 0xFF));

  ble.print(F("AT+GATTCHAR="));
  ble.print(charId);
  ble.print(F(","));
  ble.println(payload);
  ble.waitForOK();

  Serial.println(value);  // USB debug mirror; harmless with no host attached

  delay(LOOP_DELAY_MS);
}
