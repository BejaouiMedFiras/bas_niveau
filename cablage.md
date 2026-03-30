ESP32        BTS7960 / Encodeur / Moteur
-----------------------------------------
GPIO 25  -> RPWM
GPIO 26  -> LPWM
GPIO 27  -> R_EN
GPIO 14  -> L_EN
5V       -> VCC (BTS7960 + encodeur)
GND      -> GND (BTS7960 + encodeur)
GPIO 32  -> Encodeur A
GPIO 33  -> Encodeur B
Motor+   -> M+
Motor-   -> M-
B+       -> +12V batterie
B-       -> GND batterie
GPIO 35 -> OUT (ACS712)
RS485 Module    →    ESP32
VCC             →    3.3V
GND             →    GND
RXD             →    GPIO 16 (RX2)
TXD             →    GPIO 17 (TX2)
DE + RE         →    GPIO 4  (Direction control)

RS485 Module    →    Jetson Nano
VCC             →    3.3V
GND             →    GND
RXD             →    /dev/ttyTHS1 RX  (pin 10)
TXD             →    /dev/ttyTHS1 TX  (pin 8)
DE + RE         →    GPIO pin (ex: 18)