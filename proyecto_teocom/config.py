# config.py
# Configuracion global del Simulador Teocom II

PUERTO_DEFECTO = "COM3"
BAUDIOS = 921600          # [SUP #6] 921600 para alta velocidad de SYM:
TIMEOUT = 0.5

# --- Paleta "cyber" oscura ---
COLOR_FONDO       = "#0d1117"
COLOR_PANEL       = "#161b22"
COLOR_BORDE       = "#30363d"
COLOR_TEXTO       = "#e6edf3"
COLOR_TEXTO_SUAVE = "#8b949e"
COLOR_ACENTO      = "#58a6ff"
COLOR_VERDE       = "#3fb950"
COLOR_AMARILLO    = "#d29922"
COLOR_ROJO        = "#f85149"
COLOR_PUNTOS      = "#58a6ff"

# --- Modulaciones soportadas (debe coincidir con mapeo.PARAMS_MOD) ---
MODULACIONES = [
    "OOK", "ASK-4", "FSK", "BPSK", "QPSK", "8-PSK",
    "16-QAM", "64-QAM", "256-QAM", "1024-QAM"
]

# --- Colores por modulacion para los titulos ---
COLOR_MOD = {
    "OOK": "#f0883e", "ASK-4": "#f0883e",
    "FSK": "#db6d28",
    "BPSK": "#a371f7", "QPSK": "#a371f7", "8-PSK": "#a371f7",
    "16-QAM": "#3fb950", "64-QAM": "#58a6ff",
    "256-QAM": "#d29922", "1024-QAM": "#f85149",
}

# --- Formato Serial ---
PREFIJO_BITS = "BITS:"
SEPARADOR_IQ = ","