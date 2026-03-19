#include <CapacitiveSensor.h>

CapacitiveSensor   cs_4_2 = CapacitiveSensor(2,4);        // 10M resistor between pins 4 & 2, pin 2 is sensor pin, add a wire and or foil if desired
CapacitiveSensor   cs_6_2 = CapacitiveSensor(2,6);        // 10M resistor between pins 8 & 6, pin 6 is sensor pin, add a wire and or foil if desired
CapacitiveSensor   cs_8_2 = CapacitiveSensor(2,8);        // 10M resistor between pins 8 & 6, pin 6 is sensor pin, add a wire and or foil if desired

double newValue01 = 0 ;
double newValue02 = 0 ;
double newValue03 = 0 ;

double lambda = 0.1 ;

void setup() {
  // put your setup code here, to run once:
  cs_4_2.set_CS_AutocaL_Millis(0xFFFFFFFF);     // turn off autocalibrate on channel 1 - just as an example

  Serial.begin(115200);
}

void loop() {
  // put your main code here, to run repeatedly:
  double start = millis();
  double total01 =  cs_4_2.capacitiveSensor(30);
  double total02 =  cs_6_2.capacitiveSensor(30);
  double total03 =  cs_8_2.capacitiveSensor(30);

  /*
  Serial.print(total) ;
  Serial.print("\t") ;
  */


  /*
  Serial.print(total) ;
  Serial.print("\t") ;
  */

  if (total01 < 0)
    total01 = 0 ;

  if (total02 < 0)
    total02 = 0 ;

  if (total03 < 0)
    total03 = 0 ;

  newValue01 = lambda * total01 + (1-lambda)*newValue01 ;
  newValue02 = lambda * total02 + (1-lambda)*newValue02 ;
  newValue03 = lambda * total03 + (1-lambda)*newValue03 ;

  /*
  Serial.print(0);                  // print sensor output 1
  Serial.print("\t") ;
  Serial.print(4000);                  // print sensor output 1
  Serial.print("\t") ;
  */
  Serial.print((int) (newValue01));                  // print sensor output 1
  Serial.print(",") ;
  Serial.print((int) (newValue02));                  // print sensor output 1
  Serial.print(",") ;
  Serial.println((int) (newValue03));                  // print sensor output 1

  delay(10);                             // arbitrary delay to limit data to serial port


}
