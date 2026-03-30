// ============================================
// ESP32 — SLAVE RS485 MULTI-SLAVE
// VERSION CORRIGÉE v2
//   - L_EN corrigé : GPIO 14 (était 13)
//   - ledcAttach API moderne (ESP32 Arduino Core 3.x)
// ============================================
//
// !! IMPORTANT !!
// Changer SLAVE_ID selon la carte :
//   Slave 1  →  #define SLAVE_ID  1
//   Slave 2  →  #define SLAVE_ID  2
//
// PROTOCOLE :
//   Commande  : "ID:CMD:VALEUR\n"
//   Broadcast : "0:CMD:VALEUR\n"  (tous les slaves)
//   Réponse   : "OK|ID:x|DIR:x|SPD:x|PAS:x|TRS:x|AMP:x\n"
//
// BRANCHEMENTS :
//   GPIO 25 → RPWM       GPIO 27 → R_EN
//   GPIO 26 → LPWM       GPIO 14 → L_EN   ← (corrigé, était 13)
//   GPIO 32 → ENC_A      GPIO 33 → ENC_B
//   GPIO 35 → ACS        GPIO 17 → TX2 (RS485 DI)
//   GPIO 16 → RX2 (RS485 RO)   GPIO 4 → DE+RE
//   A RS485 → Bus A       B RS485 → Bus B
// ============================================

// !! CHANGER ICI SELON LA CARTE !!
#define SLAVE_ID   1   // 1 pour slave1, 2 pour slave2

// ── Pins ──────────────────────────────────
#define RPWM      25
#define LPWM      26
#define R_EN      27
#define L_EN      14    // ← CORRIGÉ (était GPIO 13, câblage réel = 14)
#define ENC_A     32
#define ENC_B     33
#define ACS       35
#define RX2       16
#define TX2       17
#define RS485_DE   4

// ── Config ────────────────────────────────
#define PWM_FREQ        1000
#define PWM_RESOLUTION     8
#define PULSES_PER_REV  341.2f
#define DEBOUNCE_US      2000
#define ACS_SENSITIVITY  0.185f   // ACS712-05B : 185mV/A
#define ACS_VREF         3.3f
#define ACS_BITS         4096

// ── Variables ─────────────────────────────
volatile long     encoderCount = 0;
volatile uint32_t lastISRus    = 0;
float             acsOffset    = 0.0f;
int               motorSpeed   = 0;
char              motorDir     = 'S';
String            rxBuffer     = "";

// ─────────────────────────────────────────
// ISR ENCODEUR
// ─────────────────────────────────────────
void IRAM_ATTR encoderISR() {
  uint32_t now = micros();
  if (now - lastISRus < DEBOUNCE_US) return;
  lastISRus = now;
  encoderCount += (digitalRead(ENC_B) == HIGH) ? 1 : -1;
}

// ─────────────────────────────────────────
// RS485
// ─────────────────────────────────────────
void rs485Send(const String& msg) {
  digitalWrite(RS485_DE, HIGH);
  delayMicroseconds(500);   // au lieu de 200
  Serial2.print(msg);
  Serial2.flush();
  delayMicroseconds(500);
  digitalWrite(RS485_DE, LOW);
}

// ─────────────────────────────────────────
// MOTEUR
// ─────────────────────────────────────────
void motorForward(int spd) {
  spd = constrain(spd, 0, 255);
  motorDir = 'F'; motorSpeed = spd;
  ledcWrite(RPWM, spd);
  ledcWrite(LPWM, 0);
}

void motorBackward(int spd) {
  spd = constrain(spd, 0, 255);
  motorDir = 'B'; motorSpeed = spd;
  ledcWrite(RPWM, 0);
  ledcWrite(LPWM, spd);
}

void motorStop() {
  motorDir = 'S'; motorSpeed = 0;
  ledcWrite(RPWM, 0);
  ledcWrite(LPWM, 0);
}

// ─────────────────────────────────────────
// ACS712
// ─────────────────────────────────────────
float readCurrent() {
  long sum = 0;
  for (int i = 0; i < 200; i++) {
    sum += analogRead(ACS);
    delayMicroseconds(100);
  }
  float v = ((float)sum / 200.0f / (float)ACS_BITS) * ACS_VREF;
  return (v - acsOffset) / ACS_SENSITIVITY;
}

void calibrateACS() {
  Serial.print("ACS712 calibration... ");
  long sum = 0;
  for (int i = 0; i < 500; i++) {
    sum += analogRead(ACS);
    delayMicroseconds(200);
  }
  acsOffset = ((float)sum / 500.0f / (float)ACS_BITS) * ACS_VREF;
  Serial.print("offset="); Serial.println(acsOffset, 4);
}

// ─────────────────────────────────────────
// BUILD STATUS
// ─────────────────────────────────────────
String buildStatus() {
  float tours   = (float)encoderCount / PULSES_PER_REV;
  float current = readCurrent();
  return "OK"
         "|ID:"  + String(SLAVE_ID)
       + "|DIR:" + String(motorDir)
       + "|SPD:" + String(motorSpeed)
       + "|PAS:" + String(encoderCount)
       + "|TRS:" + String(tours, 2)
       + "|AMP:" + String(current, 3)
       + "\n";
}

// ─────────────────────────────────────────
// PARSER COMMANDES
//
// Format  : "ID:CMD:VALEUR\n"
// ID = 0  → broadcast
// ID = n  → seulement slave n
//
// Commandes :
//   F:128  → avant
//   B:200  → arrière
//   S:0    → stop
//   V:180  → vitesse (garde direction)
//   R:0    → reset encodeur
//   ?      → status
// ─────────────────────────────────────────
void parseCommand(String cmd) {
  cmd.trim();
  if (cmd.length() == 0) return;

  int firstColon = cmd.indexOf(':');
  if (firstColon < 0) return;

  int targetID = cmd.substring(0, firstColon).toInt();
  if (targetID != SLAVE_ID && targetID != 0) return;

  String rest = cmd.substring(firstColon + 1);
  rest.trim();

  Serial.print("[ID"); Serial.print(SLAVE_ID);
  Serial.print("] RX: "); Serial.println(rest);

  // Anti-collision : slave 2 répond 15ms après slave 1
  int antiCollision = 0;

  // ── Status ──────────────────────────────
  if (rest == "?") {
    delay(antiCollision);
    rs485Send(buildStatus());
    return;
  }

  // ── Reset encodeur ──────────────────────
  if (rest.startsWith("R:")) {
    encoderCount = 0;
    delay(antiCollision);
    rs485Send("OK|ID:" + String(SLAVE_ID) + "|RESET\n");
    return;
  }

  // ── CMD:VALEUR ──────────────────────────
  int sep = rest.indexOf(':');
  if (sep < 0) {
    delay(antiCollision);
    rs485Send("ERR|ID:" + String(SLAVE_ID) + "|BAD_FORMAT\n");
    return;
  }

  char key   = rest.charAt(0);
  int  value = constrain(rest.substring(sep + 1).toInt(), 0, 255);

  delay(antiCollision);

  switch (key) {
    case 'F':
      motorForward(value);
      rs485Send("OK|ID:" + String(SLAVE_ID) + "|F:" + String(value) + "\n");
      break;
    case 'B':
      motorBackward(value);
      rs485Send("OK|ID:" + String(SLAVE_ID) + "|B:" + String(value) + "\n");
      break;
    case 'S':
      motorStop();
      rs485Send("OK|ID:" + String(SLAVE_ID) + "|STOP\n");
      break;
    case 'V':
      if      (motorDir == 'F') motorForward(value);
      else if (motorDir == 'B') motorBackward(value);
      else                      motorForward(value);
      rs485Send("OK|ID:" + String(SLAVE_ID) + "|V:" + String(value) + "\n");
      break;
    default:
      rs485Send("ERR|ID:" + String(SLAVE_ID) + "|UNKNOWN\n");
  }
}

// ─────────────────────────────────────────
// SETUP
// ─────────────────────────────────────────
void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("================================");
  Serial.print  ("  SLAVE ID = "); Serial.println(SLAVE_ID);
  Serial.println("  L_EN = GPIO 14 (corrige)");
  Serial.println("================================");

  // Enable pins BTS7960
  pinMode(R_EN, OUTPUT);
  pinMode(L_EN, OUTPUT);
  digitalWrite(R_EN, HIGH);
  digitalWrite(L_EN, HIGH);

  // PWM (ESP32 Arduino Core 3.x : ledcAttach prend pin, freq, resolution)
  ledcAttach(RPWM, PWM_FREQ, PWM_RESOLUTION);
  ledcAttach(LPWM, PWM_FREQ, PWM_RESOLUTION);
  ledcWrite(RPWM, 0);
  ledcWrite(LPWM, 0);

  // Encodeur
  pinMode(ENC_A, INPUT_PULLUP);
  pinMode(ENC_B, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(ENC_A), encoderISR, RISING);

  // ACS712
  calibrateACS();

  // RS485
  pinMode(RS485_DE, OUTPUT);
  digitalWrite(RS485_DE, LOW);
  Serial2.begin(115200, SERIAL_8N1, RX2, TX2);
  delay(100);

  // Test moteur
  Serial.println("Test moteur 1 sec...");
  motorForward(150);
  delay(1000);
  motorStop();
  encoderCount = 0;
  Serial.print("Test OK — pulses ignores: "); Serial.println(encoderCount);
  encoderCount = 0;

  Serial.print("SLAVE "); Serial.print(SLAVE_ID);
  Serial.println(" pret !");
  rs485Send("READY|ID:" + String(SLAVE_ID) + "\n");
}

// ─────────────────────────────────────────
// LOOP
// ─────────────────────────────────────────
void loop() {

  while (Serial2.available()) {
    char c = (char)Serial2.read();
    if (c == '\n') {
      if (rxBuffer.length() > 0) {
        parseCommand(rxBuffer);
        rxBuffer = "";
      }
    } else if (c != '\r') {
      rxBuffer += c;
      if (rxBuffer.length() > 64) rxBuffer = "";  // anti-flood
    }
  }

  // Debug série locale toutes les 3 secondes
  static unsigned long lastDebug  = 0;
  static long          lastStable = 0;

  if (millis() - lastDebug > 3000) {
    long cur   = encoderCount;
    long drift = abs(cur - lastStable);
    Serial.print("[ID"); Serial.print(SLAVE_ID); Serial.print("]");
    Serial.print(" PAS:"); Serial.print(cur);
    Serial.print(" TRS:"); Serial.print((float)cur / PULSES_PER_REV, 2);
    Serial.print(" DIR:"); Serial.print(motorDir);
    Serial.print(" SPD:"); Serial.print(motorSpeed);
    if (motorDir == 'S' && drift > 10) {
      Serial.print(" [BRUIT:"); Serial.print(drift); Serial.print("]");
    }
    Serial.println();
    lastStable = cur;
    lastDebug  = millis();
  }
}