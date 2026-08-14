#include <CapacitiveSensor.h>

CapacitiveSensor   cs = CapacitiveSensor(A1,A0);        // 10M resistor between pins 4 & 2, pin 2 is sensor pin, add a wire and or foil if desired

double newValue = 0 ;

double lambda = 0.1 ;

void setup() {
  // put your setup code here, to run once:
  cs.set_CS_AutocaL_Millis(0xFFFFFFFF);     // turn off autocalibrate on channel 1 - just as an example

  Serial.begin(115200);
}

void loop() {
  // put your main code here, to run repeatedly:
  double start = millis();
  double total =  cs.capacitiveSensor(30);
  if (total < 0)
    total = 0 ;

  newValue = lambda * total + (1-lambda)*newValue ;

  /*
  Serial.print(0);                  // print sensor output 1
  Serial.print("\t") ;
  Serial.print(4000);                  // print sensor output 1
  Serial.print("\t") ;
  */
  Serial.print((int) 0);                  // print sensor output 1
  Serial.print(",");                  // print sensor output 1
  Serial.print((int) (newValue));                  // print sensor output 1
  Serial.print(",");                  // print sensor output 1
  Serial.println((int) 4000);                  // print sensor output 1

  delay(10);                             // arbitrary delay to limit data to serial port
}
