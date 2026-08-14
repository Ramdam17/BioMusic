/*
 * BioMusic — single capacitive sensor over USB serial (reference sketch).
 *
 * Known-good fallback firmware for the --source serial pipeline. Prints ONE
 * integer per line, which is the format SerialReader expects (n_sensors=1);
 * the original test sketch's "0,<value>,4000" plotter guides would be
 * rejected by the line parser.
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

  Serial.println((int) newValue);  // one value per line — SerialReader format

  delay(10);  // limit the serial data rate
}
