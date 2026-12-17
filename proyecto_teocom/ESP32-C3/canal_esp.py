# canal_esp.py
# Canal AWGN para el ESP32-C3 (MicroPython).
# Usa Box-Muller propio sobre uniformes generados con random.getrandbits.
import math
import random


def box_muller():
    """
    Genera DOS muestras gaussianas independientes N(0,1) con Box-Muller.
    Justificación:
      Si u1, u2 ~ Uniforme(0,1) independientes, entonces
          r = sqrt(-2 * ln(u1))
          z1 = r * cos(2*pi*u2)
          z2 = r * sin(2*pi*u2)
      son normales estándar independientes. La independencia se debe a que
      la transformación (u1,u2) -> (z1,z2) es biyectiva y preserva la
      medida de probabilidad (teorema de transformación de variables).
    """
    # Evitar u1 = 0 (log(0) = -inf)
    u1 = (random.getrandbits(24) + 1) / 16777217.0
    u2 = random.getrandbits(24) / 16777216.0
    r = math.sqrt(-2.0 * math.log(u1))
    ang = 2.0 * math.pi * u2
    z1 = r * math.cos(ang)
    z2 = r * math.sin(ang)
    return z1, z2


def agregar_awgn(I_tx, Q_tx, snr_db):
    """
    Añade ruido AWGN complejo a los símbolos I/Q.
    Con potencia media de señal = 1:
        sigma^2 = 1 / (2 * 10^(SNR/10))
    Cada componente (I y Q) lleva su propio ruido gaussiano independiente.
    Devuelve (I_rx, Q_rx) como listas de floats.
    """
    snr_lin = 10.0 ** (snr_db / 10.0)
    sigma = math.sqrt(1.0 / (2.0 * snr_lin))
    I_rx = [0.0] * len(I_tx)
    Q_rx = [0.0] * len(Q_tx)
    i = 0
    n = len(I_tx)
    while i < n:
        z1, z2 = box_muller()
        I_rx[i] = I_tx[i] + sigma * z1
        Q_rx[i] = Q_tx[i] + sigma * z2
        i += 1
    return I_rx, Q_rx