#include <Arduino.h>
#include <EEPROM.h>
void setup() {
  Serial.begin(115200);
  for (uint16_t i = 0; i < EEPROM.length(); ++i) EEPROM.update(i, 0);
  uint16_t bad = 0;
  for (uint16_t i = 0; i < EEPROM.length(); ++i) if (EEPROM.read(i) != 0) ++bad;
  Serial.print(F("EEPROM geloescht, Bytes: ")); Serial.print(EEPROM.length());
  Serial.print(F(", Fehler: ")); Serial.println(bad);
}
void loop() {}
