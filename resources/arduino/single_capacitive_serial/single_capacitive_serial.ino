/*
 * BioMusic — single capacitive sensor over USB serial (reference sketch).
 *
 * Known-good test firmware, kept for fallback and comparison against the BLE
 * variant in ../ble_capacitive/. Prints "0,<value>,4000" so the Arduino IDE
 * serial plotter shows fixed guide lines around the signal.
 *
 * Wiring: 10M resistor between A1 (reference) and A0 (sense); add a wire
 * and/or foil to the sense pin as the electrode.
 */

#include <CapacitiveSensor.h>

CapacitiveSensor cs = CapacitiveSensor(A1, A0);

double newValue = 0;
double lambda = 0.1;

void setup() {
  cs.set_CS_AutocaL_Millis(0xFFFFFFFF);  // disable autocalibration
  Serial.begin(115200);
}

void loop() {
  double total = cs.capacitiveSensor(30);
  if (total < 0) total = 0;

  newValue = lambda * total + (1 - lambda) * newValue;

  Serial.print((int) 0);
  Serial.print(",");
  Serial.print((int) newValue);
  Serial.print(",");
  Serial.println((int) 4000);

  delay(10);  // limit the serial data rate
}
