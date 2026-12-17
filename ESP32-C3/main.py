# main.py
# Programa principal del ESP32-C3 (MicroPython).
# Lee comandos por USB nativo (sys.stdin), mantiene el estado (MOD, SNR, SRC,
# TXT, FS, NB), transmite continuamente simbolos con ruido AWGN a la PC y
# responde a comandos de control.
#
# Fuente analogica: potenciometro en GPIO2 (ADC1_CH2) -> muestreo, cuantizacion
# y codificacion PCM a NB bits. Esos bits entran al modulador.
#
# Protocolo (linea por mensaje, "\n"):
#   PC->ESP32: MOD:<esquema>, SNR:<dB>, SRC:Texto|ADC, TXT:<texto>,
#              FS:<Hz 1..200>, NB:<bits 2..12>, TEST
#   ESP32->PC: READY, SYM:Itx,Qtx,Irx,Qrx (3 decimales), BITS:<64 bits>,
#              ADC:<t_ms>,<raw>,<cuant>,<codigo N bits>, ERR:<texto>,
#              TEST:<mod>,pot=..,gray=.., RATE:<sym/s>
#
# Notas del C3: no tiene FPU ni DAC. Solo se imprimen lineas del protocolo
# (nada de depuracion). El ritmo se controla con time.ticks_us().

import sys
import time
import math
import machine
import random
from machine import Pin, ADC
import select

import mapeo_esp
import canal_esp

# ---------------------------------------------------------------------
# Estado global (valores por defecto)
# ---------------------------------------------------------------------
MOD = "16-QAM"
SNR = 20
SRC = "Texto"
TXT = "HOLA ESP32"
FS = 50            # Hz (para ADC), max 200
NB = 8             # bits del cuantizador (para ADC)

# Fuente (bits pre-calculados)
bits_fuente = []
bits_fuente_pos = 0
bits_fuente_fijos = []   # [SUP #7] primeros 64 bits fijos para BITS:

# ADC en GPIO2 (ADC1_CH2) -> potenciometro como fuente del dato
adc = ADC(Pin(2))
adc.atten(ADC.ATTN_11DB)

# Aleatorizador
prbs = mapeo_esp.PRBS15()

# Tabla de simbolos precalculada (se rehace al recibir MOD:)
TI = None
TQ = None
K_SYM = 1

# Sigma del ruido precalculado (se rehace al recibir SNR:)
SIGMA = canal_esp.sigma_de_snr(SNR)

# Ritmo maximo de transmision (evita saturar el USB)
SYM_OBJETIVO = 1500          # simbolos/s
DT_SYM_US = int(1e6 / SYM_OBJETIVO)
ultimo_tick = time.ticks_us()
ultimo_rate = time.ticks_ms()
cont_sym_rate = 0

# Buffer circular de bits del ADC (64 muestras de hasta 12 bits)
BUFFER_ADC_BITS = 64 * 12
buffer_adc = [0] * BUFFER_ADC_BITS
buffer_adc_pos = 0           # [SUP #6] indice circular, no se desplaza
buffer_adc_lleno = False     # bandera: ya hay datos reales del ADC

# Buffer de lineas SYM para agrupar 8 por write [SUP #4]
buf_sym = []
SYM_POR_WRITE = 8

# Buffer de comandos (lectura no bloqueante)
_buf_comando = ""

# Poll registrado UNA sola vez [SUP #2]
_poll = select.poll()
_poll.register(sys.stdin, select.POLLIN)


# ---------------------------------------------------------------------
# Funciones auxiliares
# ---------------------------------------------------------------------
def emitir_error(texto):
    """Envia una linea 'ERR:<texto>' al PC."""
    sys.stdout.write("ERR:" + texto + "\n")


def emitir_ready():
    sys.stdout.write("READY\n")


def emitir_sym(itx, qtx, irx, qrx):
    """Formatea una linea SYM con 3 decimales y la agrupa [SUP #4]."""
    global buf_sym
    buf_sym.append("SYM:{:.3f},{:.3f},{:.3f},{:.3f}\n".format(itx, qtx, irx, qrx))
    if len(buf_sym) >= SYM_POR_WRITE:
        sys.stdout.write("".join(buf_sym))
        buf_sym = []


def flush_sym():
    """Vacia el buffer de SYM pendientes."""
    global buf_sym
    if buf_sym:
        sys.stdout.write("".join(buf_sym))
        buf_sym = []


def emitir_bits():
    """Envia los primeros 64 bits FIJOS de la fuente [SUP #7]."""
    if not bits_fuente_fijos:
        return
    n = min(64, len(bits_fuente_fijos))
    texto = "".join(str(b) for b in bits_fuente_fijos[:n])
    sys.stdout.write("BITS:" + texto + "\n")


def emitir_adc(t_ms, raw, cuant, n_bits):
    """Envia una linea ADC:t_ms,raw,cuant,codigo (codigo en binario N bits)."""
    cod_str = format(cuant, "0{}b".format(n_bits))
    sys.stdout.write("ADC:{},{},{},{}\n".format(t_ms, raw, cuant, cod_str))


def emitir_rate():
    """Envia RATE:<sym/s> cada 2 s [SUP #5]."""
    global cont_sym_rate, ultimo_rate
    ahora = time.ticks_ms()
    dt = time.ticks_diff(ahora, ultimo_rate)
    if dt >= 2000:
        tasa = cont_sym_rate * 1000.0 / dt
        sys.stdout.write("RATE:{:.0f}\n".format(tasa))
        cont_sym_rate = 0
        ultimo_rate = ahora


def cargar_bits_texto():
    """Recalcula los bits de la fuente a partir del texto."""
    global bits_fuente, bits_fuente_pos, bits_fuente_fijos
    bits_fuente = mapeo_esp.texto_a_bits(TXT)
    bits_fuente_pos = 0
    if len(bits_fuente) == 0:
        bits_fuente = [0]
        bits_fuente_pos = 0
    # [SUP #7] primeros 64 bits fijos (repitiendo si el texto es corto)
    reps = (64 // len(bits_fuente)) + 1
    bits_fuente_fijos = (bits_fuente * reps)[:64]


def actualizar_tabla():
    """Recalcula TI/TQ/k al recibir MOD: [SUP #3]."""
    global TI, TQ, K_SYM
    TI, TQ, K_SYM = mapeo_esp.tabla_modulacion(MOD)


def actualizar_sigma():
    """Recalcula SIGMA al recibir SNR: [SUP #3]."""
    global SIGMA
    SIGMA = canal_esp.sigma_de_snr(SNR)


def procesar_comando(linea):
    """Procesa una linea de comando y actualiza el estado global.
    [SUP #1] try/except global emitiendo ERR:<texto>."""
    global MOD, SNR, SRC, TXT, FS, NB
    global bits_fuente, bits_fuente_pos, bits_fuente_fijos
    global buffer_adc_pos, buffer_adc_lleno

    try:
        if linea == "TEST":
            resultados = mapeo_esp.autotest()
            for mod, pot, gray_ok in resultados:
                sys.stdout.write("TEST:{},pot={:.3f},gray={}\n".format(
                    mod, pot, "OK" if gray_ok else "FALLO"))
            return

        if ":" not in linea:
            emitir_error("comando desconocido: " + linea)
            return

        cmd, arg = linea.split(":", 1)

        if cmd == "MOD":
            if arg in mapeo_esp.PARAMS_MOD:
                MOD = arg
                prbs.reset()
                bits_fuente_pos = 0
                actualizar_tabla()
            else:
                emitir_error("MOD invalido: " + arg)

        elif cmd == "SNR":
            try:
                v = int(arg)
                if 0 <= v <= 45:
                    SNR = v
                    actualizar_sigma()
                else:
                    emitir_error("SNR fuera de rango")
            except Exception:
                emitir_error("SNR no numerico")

        elif cmd == "SRC":
            s = arg.upper()
            if s == "TEXTO":
                SRC = "Texto"
                cargar_bits_texto()
                prbs.reset()
            elif s == "ADC":
                SRC = "ADC"
                prbs.reset()
                # Reiniciar buffer circular: los bits del ADC llenaran la fuente
                buffer_adc_pos = 0
                buffer_adc_lleno = False
                bits_fuente_pos = 0
                bits_fuente_fijos = []
            else:
                emitir_error("SRC invalido: " + arg)

        elif cmd == "TXT":
            TXT = arg
            if SRC == "Texto":
                cargar_bits_texto()
                emitir_bits()

        elif cmd == "FS":
            try:
                v = int(arg)
                if 1 <= v <= 200:
                    FS = v
                else:
                    emitir_error("FS fuera de rango (1..200)")
            except Exception:
                emitir_error("FS no numerico")

        elif cmd == "NB":
            try:
                v = int(arg)
                if 2 <= v <= 12:
                    NB = v
                    # Reiniciar buffer circular al cambiar NB
                    buffer_adc_pos = 0
                    buffer_adc_lleno = False
                    bits_fuente_pos = 0
                else:
                    emitir_error("NB fuera de rango (2..12)")
            except Exception:
                emitir_error("NB no numerico")

        else:
            emitir_error("comando desconocido: " + cmd)

    except Exception as e:
        emitir_error("procesar_comando: " + str(e))


# ---------------------------------------------------------------------
# Lectura no bloqueante de comandos (USB nativo)
# ---------------------------------------------------------------------
def leer_comando():
    """
    Lee un caracter del USB si esta disponible. Devuelve el comando completo
    cuando encuentra '\\n', o None si no hay linea completa.
    Usa select.poll() registrado una sola vez [SUP #2].
    """
    global _buf_comando
    try:
        eventos = _poll.poll(0)
        if not eventos:
            return None
        # Hay datos disponibles: leer hasta encontrar '\n' o agotar
        while True:
            c = sys.stdin.read(1)
            if not c:
                return None
            if c == "\n":
                linea = _buf_comando.strip()
                _buf_comando = ""
                return linea
            if c != "\r":
                _buf_comando += c
            if len(_buf_comando) > 256:
                _buf_comando = ""
                return "ERR:comando demasiado largo"
    except OSError:
        return None
    except Exception:
        return None


# ---------------------------------------------------------------------
# Bucle principal
# ---------------------------------------------------------------------
def main():
    global bits_fuente, bits_fuente_pos, ultimo_tick, cont_sym_rate
    global SRC, MOD, SNR, TXT, FS, NB
    global buffer_adc_pos, buffer_adc_lleno, bits_fuente_fijos

    # Inicializacion
    cargar_bits_texto()
    actualizar_tabla()
    actualizar_sigma()
    ultimo_adc = time.ticks_us()
    emitir_ready()
    emitir_bits()

    while True:
        try:
            # 1) Procesar comandos entrantes
            cmd = leer_comando()
            if cmd is not None:
                procesar_comando(cmd)

            # 2) Fuente ADC: leer una muestra cada 1/FS y actualizar buffer circular
            if SRC == "ADC":
                ahora = time.ticks_us()
                if time.ticks_diff(ahora, ultimo_adc) >= int(1e6 / FS):
                    ultimo_adc = ahora
                    raw = adc.read_u16() >> 4           # 12 bits
                    cuant = raw >> (12 - NB)             # a N bits
                    t_ms = time.ticks_ms()
                    emitir_adc(t_ms, raw, cuant, NB)
                    # [SUP #6] escribir en buffer circular sin desplazar
                    for b in range(NB - 1, -1, -1):
                        buffer_adc[buffer_adc_pos] = (cuant >> b) & 1
                        buffer_adc_pos = (buffer_adc_pos + 1) % BUFFER_ADC_BITS
                    # Fuente = buffer circular completo (sin resetear pos)
                    bits_fuente = buffer_adc
                    bits_fuente_pos = 0
                    # Si el buffer se lleno por primera vez, actualizar BITS:
                    if not buffer_adc_lleno and buffer_adc_pos == 0:
                        buffer_adc_lleno = True
                        # Primeros 64 bits reales del ADC para BITS:
                        if len(buffer_adc) >= 64:
                            bits_fuente_fijos = buffer_adc[:64]
                        else:
                            bits_fuente_fijos = buffer_adc + [0] * (64 - len(buffer_adc))
                        emitir_bits()

            # 3) Ritmo de transmision
            ahora = time.ticks_us()
            if time.ticks_diff(ahora, ultimo_tick) < DT_SYM_US:
                continue
            ultimo_tick = ahora

            # 4) Tomar k bits de la fuente (repitiendo ciclicamente)
            k = K_SYM
            idx = 0
            for _ in range(k):
                b = bits_fuente[bits_fuente_pos]
                # Aleatorizar con PRBS-15
                b = b ^ prbs.next_bit()
                idx = (idx << 1) | b
                bits_fuente_pos += 1
                if bits_fuente_pos >= len(bits_fuente):
                    bits_fuente_pos = 0

            # 5) Mapear con la tabla precalculada [SUP #3]
            itx = TI[idx]
            qtx = TQ[idx]

            # 6) Canal AWGN: un par de ruido por simbolo [SUP #3]
            ni, nq = canal_esp.ruido_complejo(SIGMA)
            irx = itx + ni
            qrx = qtx + nq

            # 7) Emitir linea SYM (agrupada de 8 en 8) [SUP #4]
            emitir_sym(itx, qtx, irx, qrx)
            cont_sym_rate += 1

            # 8) RATE cada 2 s [SUP #5]
            emitir_rate()

        except Exception as e:
            # [SUP #1] try/except en cada iteracion
            try:
                emitir_error("loop: " + str(e))
            except Exception:
                pass
            time.sleep_ms(10)


if __name__ == "__main__":
    main()