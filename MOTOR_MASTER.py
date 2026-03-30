#!/usr/bin/env python3
# ============================================
# Jetson Nano ? MASTER RS485 MULTI-SLAVE
# VERSION CORRIG�E v2
#   Fix 1 : purge �cho TX (USB-RS485 reboucle les octets �mis)
#   Fix 2 : bug op�rateur Python  `and/or`  sans parenth�ses
#   Fix 3 : GPIO=None safe (adaptateur USB g�re DE/RE tout seul)
# ============================================
# INSTALLATION :
#   sudo systemctl stop nvgetty
#   sudo systemctl disable nvgetty
#   sudo chmod 666 /dev/ttyTHS1
#   sudo pip3 install pyserial
# ============================================

import serial
import time
import sys

# ?? Passer � True pour voir chaque octet re�u
DEBUG_RX = False

# ?? GPIO ??????????????????????????????????
try:
    import Jetson.GPIO as GPIO
    PLATFORM = "jetson"
except ImportError:
    try:
        import RPi.GPIO as GPIO
        PLATFORM = "rpi"
    except ImportError:
        GPIO     = None
        PLATFORM = "none"
        print("[INFO] GPIO non dispo ? adaptateur USB-RS485 g�re DE/RE")

# ?? Config ????????????????????????????????
RS485_PORT   = '/dev/ttyTHS1'
RS485_BAUD   = 115200
RS485_DE_PIN = 18
TIMEOUT_SEC  = 2.0

# Dur�e de purge de l'�cho TX en ms.
# Les adaptateurs USB-RS485 rebouclent les octets �mis en RX.
# On attend cette dur�e APR�S l'�mission, puis on vide le buffer
# AVANT de lire les vraies r�ponses des slaves.
#
# Contrainte :  ECHO_PURGE_MS  <  antiCollision slave 1  (= 1 * 15 ms)
# ? 12 ms est safe. Baisser � 8 si slave 1 ne r�pond pas.
ECHO_PURGE_MS = 12


# ?????????????????????????????????????????
# BUS RS485
# ?????????????????????????????????????????
class RS485Bus:

    def __init__(self, port=RS485_PORT, baud=RS485_BAUD, de_pin=RS485_DE_PIN):
        self.de_pin   = de_pin
        self.use_gpio = (GPIO is not None)

        if self.use_gpio:
            GPIO.setmode(GPIO.BCM)
            GPIO.setup(self.de_pin, GPIO.OUT)
            GPIO.output(self.de_pin, GPIO.LOW)

        try:
            self.ser = serial.Serial(
                port     = port,
                baudrate = baud,
                bytesize = serial.EIGHTBITS,
                parity   = serial.PARITY_NONE,
                stopbits = serial.STOPBITS_ONE,
                timeout  = TIMEOUT_SEC
            )
        except serial.SerialException as e:
            print("[ERREUR] Impossible d'ouvrir %s" % port)
            print("  Detail : %s" % e)
            print("  Essaie : sudo chmod 666 %s" % port)
            sys.exit(1)

        time.sleep(0.5)
        print("[RS485] Bus connecte sur %s @ %d baud  GPIO:%s" % (
            port, baud, "ON pin%d" % de_pin if self.use_gpio else "OFF (USB auto)"))

    # ?? Contr�le direction ????????????????
    def _tx_mode(self):
        if self.use_gpio:
            GPIO.output(self.de_pin, GPIO.HIGH)
            time.sleep(0.005)

    def _rx_mode(self):
        if self.use_gpio:
            time.sleep(0.010)       # laisser les octets finir de partir
            GPIO.output(self.de_pin, GPIO.LOW)

    # ?? Envoi + lecture ???????????????????
    def send(self, cmd, wait_responses=1):
        """
        Envoie une commande et attend N r�ponses.
        Retourne une liste de cha�nes r�ponses.
        """
        try:
            self.ser.reset_input_buffer()

            # Emission
            self._tx_mode()
            self.ser.write((cmd.strip() + '\n').encode('utf-8'))
            self.ser.flush()
            self._rx_mode()

            # ?? FIX 1 : purge de l'�cho TX ??????????????????????????????
            # L'adaptateur USB-RS485 reboucle les octets �mis vers RX.
            # On attend ECHO_PURGE_MS (< 15ms = antiCollision slave 1),
            # puis on vide le buffer.  Les vraies r�ponses arrivent apr�s.
            time.sleep(ECHO_PURGE_MS / 1000.0)
            if DEBUG_RX:
                echo = self.ser.read(self.ser.in_waiting or 1)
                if echo:
                    print("[DBG echo] %r" % echo)
            else:
                self.ser.reset_input_buffer()
            # ????????????????????????????????????????????????????????????

            # Lecture des r�ponses slaves
            responses = []
            deadline  = time.time() + TIMEOUT_SEC
            buf       = ''

            while time.time() < deadline:
                waiting = self.ser.in_waiting
                if waiting:
                    chunk = self.ser.read(waiting).decode('utf-8', errors='ignore')
                    if DEBUG_RX:
                        print("[DBG rx] %r" % chunk)
                    buf += chunk

                    while '\n' in buf:
                        line, buf = buf.split('\n', 1)
                        line = line.strip()

                        # FIX 2 : parenth�ses obligatoires autour du `or`
                        # Sans elles Python �value :
                        #   (line and line.startswith('OK')) or startswith('ERR') or ...
                        # ce qui est True pour n'importe quelle ligne non-vide
                        # commen�ant par 'ERR' ou 'READY' m�me si line='' !
                        if line and (line.startswith('OK')
                                     or line.startswith('ERR')
                                     or line.startswith('READY')):
                            responses.append(line)
                            if len(responses) >= wait_responses:
                                return responses

                time.sleep(0.005)

            return responses if responses else ['ERR|NO_RESPONSE']

        except Exception as e:
            return ['ERR|EXCEPTION:%s' % e]

    def close(self):
        self.ser.close()
        if self.use_gpio:
            GPIO.cleanup()
        print("[RS485] Bus ferme.")


# ?????????????????????????????????????????
# SLAVE
# ?????????????????????????????????????????
class Slave:

    def __init__(self, bus, slave_id):
        self.bus         = bus
        self.id          = slave_id
        self.current_dir = 'S'
        self.current_spd = 0

    def _send(self, cmd):
        full = "%d:%s" % (self.id, cmd)
        resp = self.bus.send(full, wait_responses=1)
        return resp[0] if resp else 'ERR|NO_RESPONSE'

    def _update(self, resp, d=None, s=None):
        if 'OK' in resp:
            if d is not None: self.current_dir = d
            if s is not None: self.current_spd = s

    def forward(self, speed=128):
        speed = max(0, min(255, int(speed)))
        r = self._send('F:%d' % speed)
        self._update(r, 'F', speed)
        return r

    def backward(self, speed=128):
        speed = max(0, min(255, int(speed)))
        r = self._send('B:%d' % speed)
        self._update(r, 'B', speed)
        return r

    def stop(self):
        r = self._send('S:0')
        self._update(r, 'S', 0)
        return r

    def set_speed(self, speed):
        speed = max(0, min(255, int(speed)))
        if   self.current_dir == 'F': r = self._send('F:%d' % speed)
        elif self.current_dir == 'B': r = self._send('B:%d' % speed)
        else:
            r = self._send('F:%d' % speed)
            if 'OK' in r: self.current_dir = 'F'
        if 'OK' in r: self.current_spd = speed
        return r

    def reset_encoder(self):
        return self._send('R:0')

    def get_status(self):
        raw  = self._send('?')
        data = {'raw': raw, 'id': str(self.id)}
        if raw.startswith('OK|'):
            for part in raw[3:].split('|'):
                if ':' in part:
                    k, v = part.split(':', 1)
                    data[k] = v
        return data

    def print_status(self):
        s = self.get_status()
        if 'DIR' in s:
            print("  [M%d] DIR:%-2s  SPD:%-3s  PAS:%-9s  TRS:%-7s  AMP:%sA" % (
                self.id,
                s.get('DIR', '?'), s.get('SPD', '?'),
                s.get('PAS', '?'), s.get('TRS', '?'),
                s.get('AMP', '?')
            ))
        else:
            print("  [M%d] Pas de reponse  (raw: %s)" % (self.id, s.get('raw', '?')))
        return s


# ?????????????????????????????????????????
# BROADCAST
# ?????????????????????????????????????????
class BroadcastController:

    def __init__(self, bus, slaves):
        self.bus    = bus
        self.slaves = slaves

    def _broadcast(self, cmd):
        full      = "0:%s" % cmd
        responses = self.bus.send(full, wait_responses=len(self.slaves))
        for resp in responses:
            sid = '?'
            for part in resp.split('|'):
                if part.startswith('ID:'):
                    sid = part[3:]
            print("  [M%s] %s" % (sid, resp))
        return responses

    def forward(self, speed=128):
        speed = max(0, min(255, int(speed)))
        print("BROADCAST avant %d :" % speed)
        return self._broadcast('F:%d' % speed)

    def backward(self, speed=128):
        speed = max(0, min(255, int(speed)))
        print("BROADCAST arriere %d :" % speed)
        return self._broadcast('B:%d' % speed)

    def stop(self):
        print("BROADCAST stop :")
        return self._broadcast('S:0')

    def status_all(self):
        print("STATUS TOUS LES SLAVES :")
        for s in self.slaves:
            s.print_status()


# ?????????????????????????????????????????
# MODE DEMO
# ?????????????????????????????????????????
def demo(m1, m2, bc):
    print("\n" + "=" * 50)
    print("         DEMO MULTI-SLAVE")
    print("=" * 50)

    print("\n[1] Reset encodeurs")
    print("  M1 ->", m1.reset_encoder())
    print("  M2 ->", m2.reset_encoder())
    time.sleep(0.5)

    print("\n[2] Moteur 1 ? avant 50%  (3 sec)")
    print("  M1 ->", m1.forward(128))
    for _ in range(3):
        time.sleep(1.0)
        m1.print_status()

    print("\n[3] Stop M1")
    print("  M1 ->", m1.stop())
    time.sleep(0.5)

    print("\n[4] Moteur 2 ? arriere 75%  (3 sec)")
    print("  M2 ->", m2.backward(192))
    for _ in range(3):
        time.sleep(1.0)
        m2.print_status()

    print("\n[5] Stop M2")
    print("  M2 ->", m2.stop())
    time.sleep(0.5)

    print("\n[6] Les deux ? avant 50%  (3 sec)")
    print("  M1 ->", m1.forward(128))
    print("  M2 ->", m2.forward(128))
    for _ in range(3):
        time.sleep(1.0)
        m1.print_status()
        m2.print_status()

    print("\n[7] BROADCAST stop")
    bc.stop()
    time.sleep(0.5)

    print("\n[8] Status final")
    bc.status_all()

    print("\n" + "=" * 50)
    print("         FIN DEMO")
    print("=" * 50)


# ?????????????????????????????????????????
# MODE INTERACTIF
# ?????????????????????????????????????????
def interactive(m1, m2, bc):
    speed1 = 128
    speed2 = 128

    print("\n" + "=" * 50)
    print(" MODE INTERACTIF ? 2 MOTEURS")
    print("=" * 50)
    print("  MOTEUR 1 :")
    print("    1f / 1b / 1s     -> avant / arriere / stop")
    print("    1+ / 1-          -> vitesse +20 / -20")
    print("    1r               -> reset encodeur")
    print("    1?               -> status moteur 1")
    print("  MOTEUR 2 :")
    print("    2f / 2b / 2s     -> avant / arriere / stop")
    print("    2+ / 2-          -> vitesse +20 / -20")
    print("    2r               -> reset encodeur")
    print("    2?               -> status moteur 2")
    print("  LES DEUX :")
    print("    af / ab / as     -> avant / arriere / stop broadcast")
    print("    a?               -> status les deux")
    print("  dbg                -> activer/desactiver DEBUG_RX")
    print("  q                  -> quitter")
    print("=" * 50 + "\n")

    global DEBUG_RX
    running = True

    while running:
        try:
            prompt = "[M1:%s/%d  M2:%s/%d] cmd> " % (
                m1.current_dir, speed1,
                m2.current_dir, speed2
            )
            key = input(prompt).strip().lower()
        except (KeyboardInterrupt, EOFError):
            print()
            break

        if   key == '':    pass

        # ?? Moteur 1 ????????????????????????
        elif key == '1f':  print("M1 ->", m1.forward(speed1))
        elif key == '1b':  print("M1 ->", m1.backward(speed1))
        elif key == '1s':  print("M1 ->", m1.stop())
        elif key == '1+':
            speed1 = min(255, speed1 + 20)
            print("M1 -> Vitesse %d: %s" % (speed1, m1.set_speed(speed1)))
        elif key == '1-':
            speed1 = max(20, speed1 - 20)
            print("M1 -> Vitesse %d: %s" % (speed1, m1.set_speed(speed1)))
        elif key == '1r':  print("M1 ->", m1.reset_encoder())
        elif key == '1?':  m1.print_status()

        # ?? Moteur 2 ????????????????????????
        elif key == '2f':  print("M2 ->", m2.forward(speed2))
        elif key == '2b':  print("M2 ->", m2.backward(speed2))
        elif key == '2s':  print("M2 ->", m2.stop())
        elif key == '2+':
            speed2 = min(255, speed2 + 20)
            print("M2 -> Vitesse %d: %s" % (speed2, m2.set_speed(speed2)))
        elif key == '2-':
            speed2 = max(20, speed2 - 20)
            print("M2 -> Vitesse %d: %s" % (speed2, m2.set_speed(speed2)))
        elif key == '2r':  print("M2 ->", m2.reset_encoder())
        elif key == '2?':  m2.print_status()

        # ?? Broadcast ???????????????????????
        elif key == 'af':  bc.forward(max(speed1, speed2))
        elif key == 'ab':  bc.backward(max(speed1, speed2))
        elif key == 'as':  bc.stop()
        elif key == 'a?':  bc.status_all()

        # ?? Debug ???????????????????????????
        elif key == 'dbg':
            DEBUG_RX = not DEBUG_RX
            print("  DEBUG_RX =", DEBUG_RX)

        # ?? Vitesse directe : 1:180  2:200 ??
        elif len(key) >= 3 and key[0] in ('1', '2') and key[1] == ':':
            try:
                val = max(0, min(255, int(key[2:])))
                if key[0] == '1':
                    speed1 = val
                    print("M1 -> Vitesse reglee: %d" % speed1)
                else:
                    speed2 = val
                    print("M2 -> Vitesse reglee: %d" % speed2)
            except ValueError:
                print("  Valeur invalide ? ex: 1:180  ou  2:200")

        elif key == 'q':
            running = False

        else:
            print("  Commande inconnue ? exemples: 1f  2b  1?  a?  as  dbg")


# ?????????????????????????????????????????
# MAIN
# ?????????????????????????????????????????
if __name__ == '__main__':

    bus = RS485Bus()
    m1  = Slave(bus, slave_id=1)
    m2  = Slave(bus, slave_id=2)
    bc  = BroadcastController(bus, [m1, m2])

    mode = sys.argv[1] if len(sys.argv) > 1 else 'interactive'

    try:
        if mode == 'demo':
            demo(m1, m2, bc)
        else:
            interactive(m1, m2, bc)
    except KeyboardInterrupt:
        print("\n[INFO] Arret clavier")
    finally:
        m1.stop()
        m2.stop()
        bus.close()