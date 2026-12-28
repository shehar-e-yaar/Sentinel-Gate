#include <Servo.h>
#include <string.h>

// Set 3 for a 3x4 keypad (7 wires), or 4 for a 4x4 keypad (8 wires).
const byte columns = 4;
const byte rowPins[4] = {3, 4, 5, 6};
const byte columnPins[4] = {7, 8, 9, 10};
const char keys3[4][3] = {
  {'1', '2', '3'}, {'4', '5', '6'}, {'7', '8', '9'}, {'*', '0', '#'}
};
const char keys4[4][4] = {
  {'1', '2', '3', 'A'}, {'4', '5', '6', 'B'},
  {'7', '8', '9', 'C'}, {'*', '0', '#', 'D'}
};
#include "gate_pin.h"  // Define const char password[] locally. See README.
const byte closedAngle = 160;
const byte openAngle = 90;
const byte ledPin = 11;
const unsigned long unlockDelay = 1000;
const unsigned long travelTime = 700;
const unsigned long servoStepInterval = 20;
const unsigned long openTime = 6000;
const unsigned long pinTimeout = 10000;
static_assert(columns == 3 || columns == 4, "Choose 3 or 4 keypad columns");
static_assert(sizeof(password) >= 5 && sizeof(password) <= 9, "Use a PIN of 4 to 8 digits");
Servo door;
enum GateState : byte { GateClosed, GateWaiting, GateOpening, GateOpen, GateClosing };
GateState gateState = GateClosed;
unsigned long stateStartedAt;
unsigned long lastServoStepAt;
byte motionFrom;
byte motionTo;
char pin[9] = {};
byte pinLength = 0;
bool pinOverflow = false;
unsigned long lastKeyAt;
char serialCommand[4];
byte serialLength = 0;
bool serialOverflow = false;
byte failures = 0;
bool locked = false;
unsigned long lockedAt;

void clearPin() {
  pinLength = 0;
  pin[0] = '\0';
  pinOverflow = false;
}

void openGate() {
  if (gateState != GateClosed) return;
  clearPin();
  stateStartedAt = millis();
  gateState = GateWaiting;
  Serial.println(F("Access granted. Opening shortly..."));
}

void beginMotion(bool opening) {
  motionFrom = opening ? closedAngle : openAngle;
  motionTo = opening ? openAngle : closedAngle;
  gateState = opening ? GateOpening : GateClosing;
  stateStartedAt = millis();
  lastServoStepAt = stateStartedAt;
  if (opening) digitalWrite(ledPin, HIGH);
}

void updateGate() {
  unsigned long now = millis();
  unsigned long elapsed = now - stateStartedAt;
  if (gateState == GateWaiting && elapsed >= unlockDelay) {
    beginMotion(true);
    return;
  }
  if (gateState == GateOpen && elapsed >= openTime) {
    beginMotion(false);
    return;
  }
  if (gateState != GateOpening && gateState != GateClosing) return;

  if (elapsed >= travelTime) {
    door.write(motionTo);
    if (gateState == GateOpening) {
      gateState = GateOpen;
      stateStartedAt = now;
      Serial.println(F("OPENED"));
    } else {
      gateState = GateClosed;
      digitalWrite(ledPin, LOW);
      Serial.println(F("CLOSED"));
    }
    return;
  }

  if (now - lastServoStepAt < servoStepInterval) return;
  lastServoStepAt = now;
  // Ease in and out so the gate starts and stops gradually.
  float progress = (float)elapsed / travelTime;
  float eased = progress * progress * (3.0f - 2.0f * progress);
  float angle = motionFrom + ((int)motionTo - (int)motionFrom) * eased;
  door.write((int)(angle + 0.5f));
}

char scanKey() {
  char pressed = 0;
  byte count = 0;
  for (byte row = 0; row < 4; row++) {
    digitalWrite(rowPins[row], LOW);
    pinMode(rowPins[row], OUTPUT);
    delayMicroseconds(5);
    for (byte col = 0; col < columns; col++) {
      if (digitalRead(columnPins[col]) == LOW) {
        pressed = columns == 3 ? keys3[row][col] : keys4[row][col];
        count++;
      }
    }
    pinMode(rowPins[row], INPUT);  // Inactive rows stay high impedance.
  }
  return count > 1 ? '!' : pressed;
}

char readKey() {
  static char previous = 0;
  static unsigned long changedAt = 0;
  static bool released = true;
  char current = scanKey();
  if (current != previous) {
    changedAt = millis();
    previous = current;
  }
  if (millis() - changedAt < 30) return 0;
  if (current == 0) released = true;
  if (current && released) {
    released = false;
    if (current != '!') return current;
  }
  return 0;
}

void handleKey(char key) {
  if (locked || gateState != GateClosed) return;
  lastKeyAt = millis();
  if (key == '*') {
    clearPin();
    Serial.println(F("PIN cleared"));
  } else if (key == '#') {
    if (!pinOverflow && strcmp(pin, password) == 0) {
      failures = 0;
      openGate();
    } else {
      clearPin();
      Serial.println(F("Wrong PIN"));
      if (++failures >= 3) {
        locked = true;
        lockedAt = millis();
        Serial.println(F("Keypad locked for 30 seconds"));
      }
    }
  } else if (key >= '0' && key <= '9') {
    if (pinLength < sizeof(pin) - 1) {
      pin[pinLength++] = key;
      pin[pinLength] = '\0';
    } else {
      pinOverflow = true;
    }
  }
}

void readFaceCommand() {
  // Read one byte per loop so keypad and gate timing always get serviced.
  if (!Serial.available()) return;
  char ch = Serial.read();
  if (ch == '\r' || ch == '\n') {
    if (!serialOverflow && serialLength == 4 &&
        memcmp(serialCommand, "OPEN", 4) == 0) openGate();
    serialLength = 0;
    serialOverflow = false;
  } else if (serialLength < sizeof(serialCommand)) {
    serialCommand[serialLength++] = ch;
  } else {
    serialOverflow = true;
  }
}

void setup() {
  pinMode(ledPin, OUTPUT);
  digitalWrite(ledPin, LOW);
  for (byte row = 0; row < 4; row++) pinMode(rowPins[row], INPUT);
  for (byte col = 0; col < columns; col++) pinMode(columnPins[col], INPUT_PULLUP);
  door.write(closedAngle);
  door.attach(12);
  Serial.begin(9600);
  Serial.println(F("Ready. Face OPEN or PIN then #. * clears."));
}

void loop() {
  updateGate();
  if (locked && millis() - lockedAt >= 30000) {
    locked = false;
    failures = 0;
    Serial.println(F("Keypad ready"));
  }
  if ((pinLength || pinOverflow) && millis() - lastKeyAt >= pinTimeout) clearPin();
  char key = readKey();
  if (key) handleKey(key);
  readFaceCommand();
}
