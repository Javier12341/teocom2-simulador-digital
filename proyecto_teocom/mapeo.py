# mapeo.py  (versión corregida por el supervisor)
"""
Módulo de mapeo y demodulación de símbolos I/Q.
Implementa:
  - Codificación de fuente ASCII a bits.
  - Modulaciones: ASK (OOK y 4-ASK), FSK ortogonal, BPSK, QPSK, 8-PSK,
    16-QAM, 64-QAM, 256-QAM, 1024-QAM.
  - Codificación Gray por eje en QAM y PSK.
  - Demodulación hard decision (símbolo más cercano) y BER/SER reales.
  - BER teórica por modulación con math.erfc.
  - Filtro coseno alzado (raised cosine) para el diagrama de ojo.

Solo se usa numpy, math, random y la biblioteca estándar.
"""
import numpy as np
import math

# =====================================================================
# 1. FUENTE: ASCII -> BITS
# =====================================================================

def texto_a_bits(texto: str) -> np.ndarray:
    """Convierte texto a un array de bits (cada char ASCII = 8 bits)."""
    bits = []
    for c in texto:
        v = ord(c)
        for i in range(7, -1, -1):
            bits.append((v >> i) & 1)
    return np.array(bits, dtype=np.uint8)


# =====================================================================
# 2. UTILIDADES
# =====================================================================

def bits_a_entero(bloque: np.ndarray) -> int:
    """Convierte un bloque de bits (MSB primero) a un entero."""
    valor = 0
    for b in bloque:
        valor = (valor << 1) | int(b)
    return valor


def gray_encode(n: int) -> int:
    """Código Gray de un entero: g = n XOR (n >> 1)."""
    return n ^ (n >> 1)


def gray_decode(g: int) -> int:
    """Decodificación Gray: acumula XOR sucesivos."""
    n = 0
    while g:
        n ^= g
        g >>= 1
    return n


# =====================================================================
# 3. MODULACIONES
# =====================================================================

def mapear_ask(bits: np.ndarray, M: int = 2):
    """
    ASK real:
      - OOK (M=2): bit 0 -> 0.0, bit 1 -> sqrt(2). Potencia media 1.
      - 4-ASK (M=4): niveles positivos {0, 1, 2, 3} normalizados a potencia 1.
    Retorna (I, Q, bits_usados) con Q = 0 siempre.
    """
    if M == 2:
        k = 1
        n_sym = len(bits) // k
        bits_u = bits[:n_sym * k]
        I = np.where(bits_u == 1, np.sqrt(2.0), 0.0)
    elif M == 4:
        # 4-ASK, niveles {0,1,2,3}, normalización a potencia media 1
        # Potencia media = (0+1+4+9)/4 = 3.5 -> norma = sqrt(3.5)
        k = 2
        n_sym = len(bits) // k
        bits_u = bits[:n_sym * k].reshape(-1, 2)
        idx = np.array([gray_decode(bits_a_entero(b)) for b in bits_u])  # Gray
        niveles = np.array([0.0, 1.0, 2.0, 3.0])
        I = niveles[idx] / np.sqrt(3.5)
    else:
        raise ValueError("ASK soporta M=2 (OOK) o M=4")
    Q = np.zeros_like(I)
    return I, Q, bits_u


def mapear_fsk(bits: np.ndarray):
    """
    FSK binaria ortogonal en banda base (I/Q):
      bit 0 -> (1, 0), bit 1 -> (0, 1).
    En banda real, correspondería a dos portadoras cos(2*pi*f0*t) y cos(2*pi*f1*t)
    con f0 y f1 separadas >= 1/Ts (ortogonales).
    """
    k = 1
    n_sym = len(bits) // k
    bits_u = bits[:n_sym * k]
    I = np.where(bits_u == 0, 1.0, 0.0)
    Q = np.where(bits_u == 1, 1.0, 0.0)
    return I, Q, bits_u


def mapear_psk(bits: np.ndarray, M: int):
    """
    PSK con Gray:
    - BPSK: 1 bit -> fase 0 o pi.
    - QPSK: 2 bits -> fase pi/4 + pi/2 * gray(bits).
    - 8-PSK: 3 bits -> fase pi/8 + pi/4 * gray(bits).
    """
    k = int(math.log2(M))
    n_sym = len(bits) // k
    bits_u = bits[:n_sym * k].reshape(-1, k)
    idx_bin = np.array([bits_a_entero(b) for b in bits_u])
    idx_gray = np.array([gray_decode(int(x)) for x in idx_bin])
    offset = 0.0 if M == 2 else np.pi / M   # BPSK: fases 0 y pi
    fase = 2 * np.pi * idx_gray / M + offset
    I = np.cos(fase)
    Q = np.sin(fase)
    return I, Q, bits_u


def mapear_qam(bits: np.ndarray, M: int):
    """
    M-QAM cuadrado con Gray por eje.
    k = log2(M), k/2 bits para I, k/2 para Q.
    Cada grupo de k/2 bits se codifica con Gray y se mapea a un nivel PAM.
    Niveles: {-(L-1), ..., -1, 1, ..., (L-1)} con L = sqrt(M).
    Normalización a potencia media 1: sqrt(2*(M-1)/3).
    """
    k = int(math.log2(M))
    k_eje = k // 2
    L = int(math.sqrt(M))
    n_sym = len(bits) // k
    bits_u = bits[:n_sym * k].reshape(-1, k)

    # Separar en bits de I y de Q
    bits_I = bits_u[:, :k_eje]
    bits_Q = bits_u[:, k_eje:]

    # Convertir a índices (binario directo)
    idx_I_bin = np.array([bits_a_entero(b) for b in bits_I])
    idx_Q_bin = np.array([bits_a_entero(b) for b in bits_Q])

    # Aplicar Gray: el índice Gray se convierte a nivel PAM
    idx_I_gray = np.array([gray_decode(int(x)) for x in idx_I_bin])
    idx_Q_gray = np.array([gray_decode(int(x)) for x in idx_Q_bin])

    # Mapear a niveles PAM simétricos
    I = 2.0 * idx_I_gray - (L - 1)
    Q = 2.0 * idx_Q_gray - (L - 1)

    norma = math.sqrt(2.0 * (M - 1) / 3.0)
    return I / norma, Q / norma, bits_u


# (M, bits por símbolo) de cada esquema. La interfaz debe importar esto en vez de repetirlo.
PARAMS_MOD = {
    "OOK": (2, 1), "ASK-4": (4, 2), "FSK": (2, 1),
    "BPSK": (2, 1), "QPSK": (4, 2), "8-PSK": (8, 3),
    "16-QAM": (16, 4), "64-QAM": (64, 6),
    "256-QAM": (256, 8), "1024-QAM": (1024, 10),
}


def mapear(modulacion: str, bits: np.ndarray, rellenar_ceros: bool = True):
    """
    Mapea bits a símbolos I/Q según la modulación.
    Si `rellenar_ceros=True`, pad al final con ceros para completar el último símbolo.
    Devuelve (I, Q, bits_usados, k) donde k = bits por símbolo.
    """
    if modulacion not in PARAMS_MOD:
        raise ValueError(f"Modulación no soportada: {modulacion}")
    M, k = PARAMS_MOD[modulacion]

    # Padding con ceros
    if rellenar_ceros and len(bits) % k != 0:
        pad = k - (len(bits) % k)
        bits = np.concatenate([bits, np.zeros(pad, dtype=np.uint8)])

    if modulacion in ("OOK", "ASK-4"):
        I, Q, bits_u = mapear_ask(bits, M)
    elif modulacion == "FSK":
        I, Q, bits_u = mapear_fsk(bits)
    elif modulacion in ("BPSK", "QPSK", "8-PSK"):
        I, Q, bits_u = mapear_psk(bits, M)
    elif "QAM" in modulacion:
        I, Q, bits_u = mapear_qam(bits, M)
    else:
        raise ValueError("Modulación no reconocida")
    return I, Q, bits_u.flatten(), k


# =====================================================================
# 4. DEMODULACIÓN (HARD DECISION)
# =====================================================================

def demodular_psk(I: np.ndarray, Q: np.ndarray, M: int) -> np.ndarray:
    """Demodula PSK midiendo fase y redondeando al índice más cercano."""
    k = int(math.log2(M))
    fase = np.arctan2(Q, I)
    offset = 0.0 if M == 2 else np.pi / M
    fase = (fase - offset) % (2 * np.pi)
    idx_gray = np.round(fase / (2 * np.pi) * M).astype(int) % M
    idx = np.array([gray_encode(int(x)) for x in idx_gray])
    bits = []
    for i in idx:
        for b in range(k - 1, -1, -1):
            bits.append((i >> b) & 1)
    return np.array(bits, dtype=np.uint8)


def demodular_qam(I: np.ndarray, Q: np.ndarray, M: int) -> np.ndarray:
    """Demodula M-QAM cuadrado buscando el nivel más cercano en cada eje."""
    k = int(math.log2(M))
    k_eje = k // 2
    L = int(math.sqrt(M))
    norma = math.sqrt(2.0 * (M - 1) / 3.0)
    I_n = I * norma
    Q_n = Q * norma
    niveles = np.arange(-(L - 1), L, 2)
    I_idx = np.argmin(np.abs(I_n[:, None] - niveles[None, :]), axis=1)
    Q_idx = np.argmin(np.abs(Q_n[:, None] - niveles[None, :]), axis=1)
    # Convertir niveles a índices Gray (inverso de gray_decode = gray_encode)
    I_gray = np.array([gray_encode(int(x)) for x in I_idx])
    Q_gray = np.array([gray_encode(int(x)) for x in Q_idx])
    # Reconstruir el bloque de bits
    bits = []
    for i_g, q_g in zip(I_gray, Q_gray):
        for b in range(k_eje - 1, -1, -1):
            bits.append((i_g >> b) & 1)
        for b in range(k_eje - 1, -1, -1):
            bits.append((q_g >> b) & 1)
    return np.array(bits, dtype=np.uint8)


def demodular_ask(I: np.ndarray, Q: np.ndarray, M: int) -> np.ndarray:
    """Demodula ASK (OOK o 4-ASK)."""
    if M == 2:
        bits = (I > np.sqrt(2.0) / 2).astype(np.uint8)
        return bits
    else:
        niveles = np.array([0.0, 1.0, 2.0, 3.0]) / np.sqrt(3.5)
        I_n = I
        idx = np.argmin(np.abs(I_n[:, None] - niveles[None, :]), axis=1)
        bits = []
        for i in idx:
            g = gray_encode(int(i))
            bits.append((g >> 1) & 1)
            bits.append(g & 1)
        return np.array(bits, dtype=np.uint8)


def demodular_fsk(I: np.ndarray, Q: np.ndarray) -> np.ndarray:
    """Demodula FSK binaria: decide por energía en I vs Q."""
    return (Q > I).astype(np.uint8)


def demodular(modulacion: str, I: np.ndarray, Q: np.ndarray) -> np.ndarray:
    """Demodulador general. Devuelve los bits recibidos."""
    if modulacion in ("OOK", "ASK-4"):
        return demodular_ask(I, Q, 2 if modulacion == "OOK" else 4)
    elif modulacion == "FSK":
        return demodular_fsk(I, Q)
    elif modulacion in ("BPSK", "QPSK", "8-PSK"):
        M = {"BPSK": 2, "QPSK": 4, "8-PSK": 8}[modulacion]
        return demodular_psk(I, Q, M)
    elif "QAM" in modulacion:
        M = int(modulacion.split("-")[0])
        return demodular_qam(I, Q, M)
    raise ValueError("Modulación no reconocida")


# =====================================================================
# 5. BER y SER REALES
# =====================================================================

def calcular_ber_ser(bits_tx: np.ndarray, bits_rx: np.ndarray, k: int = 1):
    """
    Calcula BER y SER comparando bits transmitidos vs recibidos.
    Trunca ambos al mínimo de longitudes.
    """
    n = min(len(bits_tx), len(bits_rx))
    if n == 0:
        return 0.0, 0.0
    err = (bits_tx[:n] != bits_rx[:n])
    ber = float(np.mean(err))
    n_sym = n // k
    ser = float(np.mean(err[:n_sym * k].reshape(n_sym, k).any(axis=1))) if n_sym else 0.0
    return ber, ser


# =====================================================================
# 6. BER TEÓRICA POR MODULACIÓN
# =====================================================================

def q_func(x):
    """Función Q(x) = 0.5 * erfc(x / sqrt(2)). Vectorizable."""
    return 0.5 * np.vectorize(math.erfc)(x / math.sqrt(2.0))


def ber_teorica(modulacion: str, snr_es_n0_db: np.ndarray) -> np.ndarray:
    """
    BER teórica con SNR = Es/N0 (dB).
    BPSK/QPSK: Pb = Q(sqrt(2*Eb/N0)) con Eb/N0 = Es/N0 (k=1)
    M-PSK:     Pb ≈ (2/k) * Q(sqrt(2*k*Eb/N0) * sin(pi/M))
    M-QAM:     Ps ≈ 4*(1 - 1/sqrt(M)) * Q(sqrt(3*SNR/(M-1)))
               Pb ≈ Ps / k
    FSK ortogonal coherente: Pb = Q(sqrt(SNR))
    ASK (OOK): Pb = Q(sqrt(SNR/2))
    """
    snr_lin = 10.0 ** (snr_es_n0_db / 10.0)
    if modulacion == "BPSK":
        return q_func(np.sqrt(2 * snr_lin))
    if modulacion == "QPSK":                      # Eb/N0 = SNR/2
        return q_func(np.sqrt(snr_lin))
    if modulacion == "8-PSK":
        k = 3
        return (2/k) * q_func(np.sqrt(2 * snr_lin) * np.sin(np.pi / 8))
    if "QAM" in modulacion:
        M = int(modulacion.split("-")[0])
        k = int(math.log2(M))
        ps = 4 * (1 - 1/np.sqrt(M)) * q_func(np.sqrt(3 * snr_lin / (M - 1)))
        return ps / k
    if modulacion == "FSK":
        return q_func(np.sqrt(snr_lin))
    if modulacion == "OOK":                       # d/(2 sigma) = sqrt(SNR)
        return q_func(np.sqrt(snr_lin))
    if modulacion == "ASK-4":                     # Ps = 1.5 Q(sqrt(SNR/7)), Gray: Pb = Ps/2
        return 0.75 * q_func(np.sqrt(snr_lin / 7.0))
    raise ValueError("Modulación no soportada")


# =====================================================================
# 7. OJO: FILTRO COSENO ALZADO
# =====================================================================

def pulso_coseno_alzado(beta: float, sps: int, span: int = 8, normalizar: bool = True) -> np.ndarray:
    """
    Filtro coseno alzado (raised cosine) con roll-off beta.
    sps = muestras por símbolo. span = símbolos a cada lado.
    """
    t = np.arange(-span * sps, span * sps + 1) / sps
    p = np.zeros_like(t, dtype=float)
    for i, ti in enumerate(t):
        if ti == 0:
            p[i] = 1.0
        elif beta > 0 and abs(abs(ti) - 1/(2*beta)) < 1e-9:
            p[i] = (np.pi/4) * np.sinc(1/(2*beta))
        else:
            p[i] = np.sinc(ti) * np.cos(np.pi*beta*ti) / (1 - (2*beta*ti)**2)
    return p / np.sqrt(np.sum(p**2)) if normalizar else p


def generar_ojo(simbolos: np.ndarray, sps: int = 32, n_trazos: int = 80,
                beta: float = 0.35, span: int = 6) -> np.ndarray:
    """
    Diagrama de ojo de UN eje (I o Q) a partir de los simbolos reales.
    1) Sobremuestreo: se inserta sps-1 ceros entre simbolos (tren de impulsos).
    2) Filtro coseno alzado con pico 1 (cruces por cero en multiplos de Ts => sin ISI).
    3) Cada traza dura 2 Ts y esta centrada en el instante de decision (indice sps).
    Retorna (n_trazos, 2*sps); el eje X va de -1 a +1 Ts.
    """
    n = len(simbolos)
    if n < 2 * span + 2:
        return np.zeros((0, 2 * sps))
    pulso = pulso_coseno_alzado(beta, sps, span, normalizar=False)
    x = np.zeros(n * sps)
    x[::sps] = simbolos
    senal = np.convolve(x, pulso, mode="full")      # simbolo m queda en m*sps + span*sps
    trazos = []
    for m in range(span, n - span):
        c = m * sps + span * sps
        trazos.append(senal[c - sps:c + sps])
        if len(trazos) >= n_trazos:
            break
    return np.array(trazos)


# =====================================================================
# 7b. APERTURA DEL OJO (disminuye al cerrarse el ojo)
# =====================================================================

def apertura_ojo(muestras: np.ndarray, niveles: np.ndarray) -> float:
    """
    Apertura vertical del ojo en el instante de decisión, en % (100 = ojo ideal).
    muestras: valores del eje I (o Q) en el instante de decisión (p. ej. los símbolos recibidos).
    niveles : niveles ideales de ese eje (p. ej. np.unique(np.round(I_tx, 6))).
    Para cada par de niveles vecinos (a < b):
        apertura = (min(muestras cercanas a b) - max(muestras cercanas a a)) / (b - a)
    Se devuelve la peor de todas las aperturas (el ojo más cerrado), acotada a [0, 100].
    Con ruido creciente las nubes de a y b se tocan y la apertura baja hasta 0.
    """
    niveles = np.sort(np.asarray(niveles, dtype=float))
    muestras = np.asarray(muestras, dtype=float)
    if len(niveles) < 2 or len(muestras) == 0:
        return 0.0
    idx = np.argmin(np.abs(muestras[:, None] - niveles[None, :]), axis=1)
    aperturas = []
    for j in range(len(niveles) - 1):
        inf, sup = muestras[idx == j], muestras[idx == j + 1]
        if len(inf) and len(sup):
            aperturas.append((sup.min() - inf.max()) / (niveles[j + 1] - niveles[j]))
    if not aperturas:
        return 0.0
    return float(max(0.0, min(aperturas)) * 100.0)


# =====================================================================
# 7c. ALEATORIZADOR PRBS-15 (para que un texto corto cubra toda la constelación)
# =====================================================================

_PRBS15 = None

def prbs15_periodo() -> np.ndarray:
    """Un periodo (32767 bits) de la secuencia LFSR x^15 + x^14 + 1."""
    global _PRBS15
    if _PRBS15 is None:
        reg, out = 0x7FFF, np.empty(32767, dtype=np.uint8)
        for i in range(32767):
            nuevo = ((reg >> 14) ^ (reg >> 13)) & 1
            out[i] = nuevo
            reg = ((reg << 1) | nuevo) & 0x7FFF
        _PRBS15 = out
    return _PRBS15


def aleatorizar(bits: np.ndarray) -> np.ndarray:
    """
    Aleatorizador (scrambler): bits XOR PRBS-15. Es su propia inversa (volver a aplicarlo
    desaleatoriza). Un texto de 80 bits repetido da solo unos pocos símbolos distintos;
    con el aleatorizador los símbolos se reparten por toda la constelación.
    """
    p = prbs15_periodo()
    reps = int(np.ceil(len(bits) / len(p)))
    return (bits ^ np.tile(p, reps)[:len(bits)]).astype(np.uint8)


# =====================================================================
# 7d. DIGITALIZACIÓN (muestreo + cuantización + codificación PCM)
# =====================================================================

def digitalizar(f: float, amp: float, fs: float, N: int, rango: float,
                duracion: float = 1.0, t0: float = 0.0):
    """
    Fuente analógica x(t) = amp*sin(2*pi*f*t) -> PCM de N bits. Devuelve
    (ts, muestras, codigos, reconstruida, bits). Los 'bits' son los que deben entrar al modulador.
      1) Muestreo   : x[n] = x(n/fs)               (Nyquist: fs >= 2f)
      2) Cuantizar  : codigo = round((x+rango)/(2*rango)*(2^N-1)), saturado a [0, 2^N-1]
      3) Codificar  : cada código -> N bits (MSB primero)
    """
    ts = t0 + np.arange(int(round(duracion * fs))) / fs
    muestras = amp * np.sin(2 * np.pi * f * ts)
    niveles = 2 ** int(N)
    codigos = np.clip(np.round((muestras + rango) / (2 * rango) * (niveles - 1)),
                      0, niveles - 1).astype(np.int64)
    reconstruida = codigos / (niveles - 1) * 2 * rango - rango
    bits = ((codigos[:, None] >> np.arange(N - 1, -1, -1)) & 1).astype(np.uint8).ravel()
    return ts, muestras, codigos, reconstruida, bits


def sqnr_teorico(N: int, amp: float, rango: float) -> float:
    """SQNR de un seno de amplitud amp con rango +-rango: 6.02*N + 1.76 + 20*log10(amp/rango) dB."""
    return 6.02 * N + 1.76 + 20.0 * math.log10(amp / rango)


# =====================================================================
# 8. BLOQUE DE TESTS (asserts)
# =====================================================================

if __name__ == "__main__":
    print("Ejecutando tests de mapeo.py...\n")

    modulaciones = ["OOK", "ASK-4", "FSK", "BPSK", "QPSK", "8-PSK",
                     "16-QAM", "64-QAM", "256-QAM", "1024-QAM"]

    # TEST 1: potencia media = 1 por esquema
    print("TEST 1: potencia media = 1")
    for m in modulaciones:
        bits = np.random.randint(0, 2, 20000, dtype=np.uint8)
        I, Q, _, _ = mapear(m, bits)
        pot = np.mean(I**2 + Q**2)
        assert abs(pot - 1.0) < 0.05, f"{m}: potencia {pot:.4f}"
        print(f"  {m:10s} potencia = {pot:.4f}")
    print("  PASS\n")

    # TEST 2: vecinos en QAM con Gray difieren en 1 bit
    print("TEST 2: Gray en QAM (vecinos físicos difieren en 1 bit)")
    for m in ["16-QAM", "64-QAM", "256-QAM"]:
        M = int(m.split("-")[0])
        k = int(math.log2(M))
        L = int(math.sqrt(M))
        k_eje = k // 2

        # Para cada índice binario, calcular su nivel PAM en I
        # Niveles PAM para el eje: {0, 1, ..., L-1} (índice Gray decode)
        # Necesitamos encontrar pares de índices binarios cuyos niveles PAM
        # de I difieran en 1 y cuyo nivel PAM de Q sea igual.

        # Generar todos los índices binarios y sus niveles PAM
        niveles_i = {}
        niveles_q = {}
        for idx in range(M):
            bits_i = (idx >> k_eje) & ((1 << k_eje) - 1)
            bits_q = idx & ((1 << k_eje) - 1)
            niveles_i[idx] = gray_decode(bits_i)
            niveles_q[idx] = gray_decode(bits_q)

        # Buscar vecinos físicos: pares (i,j) con nivel_i[j] = nivel_i[i]+1
        # y nivel_q[j] = nivel_q[i]. Verificar que difieren en 1 bit.
        fallos = 0
        verificados = 0
        for i in range(M):
            for j in range(M):
                if niveles_i[j] == niveles_i[i] + 1 and niveles_q[j] == niveles_q[i]:
                    verificados += 1
                    bits_i = [(i >> b) & 1 for b in range(k - 1, -1, -1)]
                    bits_j = [(j >> b) & 1 for b in range(k - 1, -1, -1)]
                    dif = sum(a != c for a, c in zip(bits_i, bits_j))
                    if dif != 1:
                        fallos += 1
        assert fallos == 0, f"{m}: {fallos} vecinos físicos no difieren en 1 bit"
        print(f"  {m:10s} OK ({verificados} vecinos verificados)")
    print("  PASS\n")

    # TEST 3: BER ≈ 0 a SNR = 45 dB en los 10 esquemas (usando canal.awgn)
    import canal
    print("TEST 3: BER ≈ 0 a SNR = 45 dB (todos los esquemas)")
    for m in modulaciones:
        bits = np.random.randint(0, 2, 8000, dtype=np.uint8)
        I, Q, bu, k = mapear(m, bits)
        Ir, Qr = canal.awgn(I, Q, 45)
        rx = demodular(m, Ir, Qr)
        ber, ser = calcular_ber_ser(bu, rx, k)
        assert ber < 1e-3, f"{m}: BER a 45 dB = {ber}"
        print(f"  {m:10s} BER = {ber:.2e}")
    print("  PASS\n")

    # TEST 4: BER simulada ≈ BER teórica en LOS 10 esquemas
    print("TEST 4: BER simulada vs teórica (10 esquemas)")
    pruebas = [("OOK", 8), ("ASK-4", 14), ("FSK", 8), ("BPSK", 6), ("QPSK", 6),
               ("8-PSK", 12), ("16-QAM", 12), ("64-QAM", 18), ("256-QAM", 26), ("1024-QAM", 32)]
    for m, snr_db in pruebas:
        bits = np.random.randint(0, 2, 200000, dtype=np.uint8)
        I, Q, bu, k = mapear(m, bits)
        Ir, Qr = canal.awgn(I, Q, snr_db)
        ber_sim, ser_sim = calcular_ber_ser(bu, demodular(m, Ir, Qr), k)
        ber_teo = float(ber_teorica(m, np.array([snr_db]))[0])
        ratio = ber_sim / ber_teo
        assert 0.7 < ratio < 1.4, f"{m}@{snr_db}dB: sim {ber_sim:.2e} vs teo {ber_teo:.2e} (ratio {ratio:.2f})"
        print(f"  {m:10s} SNR={snr_db:3d}dB  sim={ber_sim:.2e}  teo={ber_teo:.2e}  ratio={ratio:.2f}  SER={ser_sim:.2e}")
    print("  PASS\n")

    # TEST 5: BPSK sobre el eje I (fases 0 y pi) y FSK ortogonal
    print("TEST 5: BPSK en eje I")
    I, Q, _, _ = mapear("BPSK", np.array([0, 1, 0, 1], dtype=np.uint8))
    assert np.allclose(np.abs(I), 1.0) and np.allclose(Q, 0.0, atol=1e-12), "BPSK debe estar en (+-1, 0)"
    print("  PASS\n")

    # TEST 6: la apertura del ojo DISMINUYE al bajar la SNR
    print("TEST 6: apertura del ojo vs SNR (16-QAM)")
    bits = np.random.randint(0, 2, 4000 * 4, dtype=np.uint8)
    I, Q, _, _ = mapear("16-QAM", bits)
    niveles = np.unique(np.round(I, 6))
    aperturas = []
    for snr_db in [45, 30, 22, 15, 8]:
        Ir, _ = canal.awgn(I, Q, snr_db)
        aperturas.append(apertura_ojo(Ir, niveles))
        print(f"  SNR={snr_db:2d} dB  apertura={aperturas[-1]:5.1f} %")
    assert aperturas[0] > 85 and aperturas[-1] < 10, "la apertura debe pasar de ~100% a ~0%"
    assert all(a >= b - 1e-9 for a, b in zip(aperturas, aperturas[1:])), "apertura no monótona"
    print("  PASS\n")

    # TEST 7: ojo limpio (zero-ISI) y aleatorizador
    print("TEST 7: ojo sin ruido y aleatorizador")
    sim = np.random.choice([-1.0, 1.0], 300)
    tr = generar_ojo(sim, sps=32, n_trazos=100)
    centro = tr[:, tr.shape[1] // 2]
    assert np.allclose(np.abs(centro), 1.0, atol=1e-2), "el centro del ojo debe valer +-1 sin ruido"
    b = texto_a_bits("HOLA ESP32")
    assert np.array_equal(aleatorizar(aleatorizar(b)), b), "el aleatorizador debe ser involutivo"
    nb = 3000 * 10
    I, Q, _, _ = mapear("1024-QAM", aleatorizar(np.tile(b, nb // len(b) + 1)[:nb]))
    distintos = len(set(zip(np.round(I, 6), np.round(Q, 6))))
    assert distintos > 800, f"1024-QAM con texto aleatorizado: solo {distintos} puntos"
    print(f"  1024-QAM con texto: {distintos} puntos distintos de 1024  PASS\n")

    # TEST 8: digitalización
    print("TEST 8: digitalización")
    ts, x, cod, rec, bits = digitalizar(f=2, amp=1.0, fs=200, N=8, rango=1.5)
    assert len(bits) == len(x) * 8
    err = np.mean((x - rec) ** 2)
    sqnr = 10 * np.log10(np.mean(x ** 2) / err)
    assert abs(sqnr - sqnr_teorico(8, 1.0, 1.5)) < 1.5, f"SQNR medido {sqnr:.1f} vs teórico"
    print(f"  SQNR medido = {sqnr:.1f} dB, teórico = {sqnr_teorico(8, 1.0, 1.5):.1f} dB  PASS\n")

    print("TODOS LOS TESTS PASARON ✓")