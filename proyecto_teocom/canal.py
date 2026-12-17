# canal.py
"""
Módulo del canal AWGN. Implementa:
  - Generación de ruido gaussiano complejo.
  - Box-Muller manual para poder explicar la generación en la demo.
  - Relación SNR = Es/N0 y Eb/N0 = SNR/k.

Solo se usa numpy y math.
"""
import numpy as np
import math


def box_muller(n: int, sigma: float, seed=None) -> np.ndarray:
    """
    Genera n muestras gaussianas N(0, sigma^2) con Box-Muller manual.
    Explicación: dados U1, U2 ~ Uniforme(0,1),
        z1 = sqrt(-2 ln U1) * cos(2 pi U2)
        z2 = sqrt(-2 ln U1) * sin(2 pi U2)
    son normales estándar independientes.
    Esto es exactamente lo que haría el ESP32 con floats.
    """
    rng = np.random.default_rng(seed)
    U1 = rng.uniform(1e-12, 1.0, n)
    U2 = rng.uniform(0.0, 1.0, n)
    z1 = np.sqrt(-2.0 * np.log(U1)) * np.cos(2.0 * np.pi * U2)
    return z1 * sigma


def awgn(I: np.ndarray, Q: np.ndarray, snr_db: float, seed=None):
    """
    Canal AWGN complejo. Con potencia media de señal = 1,
        sigma^2 = 1 / (2 * 10^(SNR/10))
    Se aplica el mismo sigma a I y a Q (ruido complejo simétrico).
    Retorna (Ir, Qr).
    """
    snr_lin = 10.0 ** (snr_db / 10.0)
    sigma = math.sqrt(1.0 / (2.0 * snr_lin))
    n = len(I)
    ruido_i = box_muller(n, sigma, seed)
    ruido_q = box_muller(n, sigma, None if seed is None else seed + 1)
    return I + ruido_i, Q + ruido_q


def snr_a_ebn0(snr_es_n0_db: float, k: int) -> float:
    """
    Convierte SNR = Es/N0 (dB) a Eb/N0 (dB).
    Relación: Es = k * Eb, luego Eb/N0 = (Es/N0) / k.
    """
    return snr_es_n0_db - 10.0 * math.log10(k)