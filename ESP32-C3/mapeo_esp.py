# mapeo_esp.py
# Mapeo I/Q y utilidades para el ESP32-C3 (MicroPython).
# Implementa: ASCII -> bits, PRBS-15, modulaciones OOK, ASK-4, FSK,
# BPSK, QPSK, 8-PSK, 16-QAM, 64-QAM, 256-QAM, 1024-QAM.
# Sin numpy: solo math y random.
import math
import random

# Parámetros (M, k) por esquema. Coincide con PARAMS_MOD de la PC.
PARAMS_MOD = {
    "OOK": (2, 1),
    "ASK-4": (4, 2),
    "FSK": (2, 1),
    "BPSK": (2, 1),
    "QPSK": (4, 2),
    "8-PSK": (8, 3),
    "16-QAM": (16, 4),
    "64-QAM": (64, 6),
    "256-QAM": (256, 8),
    "1024-QAM": (1024, 10),
}


# ---------------------------------------------------------------------
# 1) Texto ASCII -> bits (MSB primero, 8 bits por carácter)
# ---------------------------------------------------------------------
def texto_a_bits(texto):
    """
    Convierte un texto a una lista de bits (0/1), MSB primero.
    Ejemplo: 'A' (65) -> [0,1,0,0,0,0,0,1]
    """
    bits = []
    for c in texto:
        v = ord(c)
        for i in range(7, -1, -1):
            bits.append((v >> i) & 1)
    return bits


# ---------------------------------------------------------------------
# 2) Gray decode
# ---------------------------------------------------------------------
def gray_decode(g):
    """
    Decodifica un código Gray a binario natural.
    Algoritmo: b = g; s = g >> 1; mientras s: b ^= s; s >>= 1.
    """
    b = g
    s = g >> 1
    while s:
        b ^= s
        s >>= 1
    return b


# ---------------------------------------------------------------------
# 3) Aleatorizador PRBS-15
# ---------------------------------------------------------------------
class PRBS15:
    """
    Generador de secuencia pseudoaleatoria de 15 bits.
    Polinomio: x^15 + x^14 + 1.
    bit_salida = bit_fuente XOR nuevo. Continúa entre símbolos y se
    reinicia al cambiar de modulación o fuente.
    """
    def __init__(self):
        self.reset()

    def reset(self):
        self.reg = 0x7FFF

    def next_bit(self):
        nuevo = ((self.reg >> 14) ^ (self.reg >> 13)) & 1
        self.reg = ((self.reg << 1) | nuevo) & 0x7FFF
        return nuevo


# ---------------------------------------------------------------------
# 4) Mapeo I/Q por modulación (potencia media = 1)
# ---------------------------------------------------------------------
def mapear(modulacion, bits):
    """
    Recibe un nombre de modulación y una lista de bits (0/1).
    Devuelve (I, Q, bits_usados, k) donde:
      - I, Q son listas de floats.
      - bits_usados es la lista de bits que efectivamente se agruparon.
      - k es el número de bits por símbolo.
    Si la lista no es múltiplo de k, se rellena con ceros.
    """
    if modulacion not in PARAMS_MOD:
        raise ValueError("Modulacion no soportada: " + modulacion)
    M, k = PARAMS_MOD[modulacion]

    # Padding con ceros
    if len(bits) % k != 0:
        falta = k - (len(bits) % k)
        bits = list(bits) + [0] * falta

    n_sym = len(bits) // k
    I = [0.0] * n_sym
    Q = [0.0] * n_sym

    for s in range(n_sym):
        bloque = bits[s * k:(s + 1) * k]
        idx_bin = 0
        for b in bloque:
            idx_bin = (idx_bin << 1) | b

        if modulacion == "OOK":
            # OOK: 0 -> (0,0), 1 -> (sqrt(2), 0)
            if idx_bin == 0:
                I[s] = 0.0
                Q[s] = 0.0
            else:
                I[s] = math.sqrt(2.0)
                Q[s] = 0.0

        elif modulacion == "ASK-4":
            # 4-ASK: idx = gray_decode(2 bits); I = idx / sqrt(3.5)
            idx = gray_decode(idx_bin)
            I[s] = idx / math.sqrt(3.5)
            Q[s] = 0.0

        elif modulacion == "FSK":
            # FSK: bit 0 -> (1,0), bit 1 -> (0,1)
            if idx_bin == 0:
                I[s] = 1.0
                Q[s] = 0.0
            else:
                I[s] = 0.0
                Q[s] = 1.0

        elif modulacion in ("BPSK", "QPSK", "8-PSK"):
            # PSK: fase = 2*pi*idx / M + offset
            idx = gray_decode(idx_bin)
            if M == 2:
                offset = 0.0
            else:
                offset = math.pi / M
            fase = 2.0 * math.pi * idx / M + offset
            I[s] = math.cos(fase)
            Q[s] = math.sin(fase)

        else:
            # M-QAM cuadrada (16, 64, 256, 1024)
            k_eje = k // 2
            L = int(round(math.sqrt(M)))
            # Los k_eje bits altos -> I, los k_eje bajos -> Q
            bits_i = (idx_bin >> k_eje) & ((1 << k_eje) - 1)
            bits_q = idx_bin & ((1 << k_eje) - 1)
            idx_i = gray_decode(bits_i)
            idx_q = gray_decode(bits_q)
            nivel_i = 2 * idx_i - (L - 1)
            nivel_q = 2 * idx_q - (L - 1)
            norma = math.sqrt(2.0 * (M - 1) / 3.0)
            I[s] = nivel_i / norma
            Q[s] = nivel_q / norma

    return I, Q, bits, k


# ---------------------------------------------------------------------
# 5) Autoprueba (potencia media y Gray)
# ---------------------------------------------------------------------
def autotest():
    """
    Devuelve una lista de tuplas (modulacion, potencia_media, gray_ok).
    - potencia_media se mide con 5000 símbolos aleatorios.
    - gray_ok verifica que dos niveles vecinos de QAM/ASK-4 difieran en 1 bit.
    """
    resultados = []
    rng = random.Random(1234)

    for mod in PARAMS_MOD:
        M, k = PARAMS_MOD[mod]
        # Generar 5000 símbolos aleatorios
        n_bits = 5000 * k
        bits = [rng.getrandbits(1) for _ in range(n_bits)]
        I, Q, _, _ = mapear(mod, bits)
        # Potencia media
        pot = 0.0
        for i in range(len(I)):
            pot += I[i] * I[i] + Q[i] * Q[i]
        pot /= max(1, len(I))

        # Test Gray (solo para QAM y ASK-4)
        gray_ok = True
        if "QAM" in mod:
            k_eje = k // 2
            # Para cada símbolo, comparar con su vecino horizontal
            L = int(round(math.sqrt(M)))
            for idx in range(M):
                # Vecino horizontal en I (si no es el borde derecho)
                i_gray = (idx >> k_eje) & ((1 << k_eje) - 1)
                q_gray = idx & ((1 << k_eje) - 1)
                i_bin = gray_decode(i_gray)
                q_bin = gray_decode(q_gray)
                if i_bin < L - 1:
                    # Vecino en I
                    i_gray_v = i_gray + 1
                    idx_v = (i_gray_v << k_eje) | q_gray
                    bits_a = [(idx >> b) & 1 for b in range(k - 1, -1, -1)]
                    bits_b = [(idx_v >> b) & 1 for b in range(k - 1, -1, -1)]
                    dif = 0
                    for a, b in zip(bits_a, bits_b):
                        if a != b:
                            dif += 1
                    if dif != 1:
                        gray_ok = False
                        break
        elif mod == "ASK-4":
            # ASK-4: cada incremento de nivel debe cambiar 1 bit
            for idx in range(4):
                if idx < 3:
                    bits_a = [(idx >> b) & 1 for b in range(k - 1, -1, -1)]
                    bits_b = [((idx + 1) >> b) & 1 for b in range(k - 1, -1, -1)]
                    dif = 0
                    for a, b in zip(bits_a, bits_b):
                        if a != b:
                            dif += 1
                    if dif != 1:
                        gray_ok = False
                        break

        resultados.append((mod, pot, gray_ok))
    return resultados