# interfaz.py - v18 (correcciones PENDIENTE 1 aplicadas)
"""
Interfaz principal del Simulador Teocom II.
Usa mapeo.py (version del supervisor) y canal.py.
Correcciones aplicadas:
  [SUP #1] BER/SER recalculados en cada tick en modo ESP32.
  [SUP #2] Buffers vaciados al enviar MOD: o SNR: en modo ESP32.
  [SUP #3] Pestana digitalizacion con ADC real (deque ~200 lineas ADC:).
  [SUP #4] self._ojo_cache=None en _generar_todo.
  [SUP #5] _dibujar_formacion usa mapeo.generar_ojo para el panel derecho.
  [SUP #6] READY -> reenviar MOD/SNR/SRC/TXT/FS/NB; dtr=False/rts=False;
           BAUDIOS=921600 (en config.py); tope de simbolos ~4000 si M>=256.
"""
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import serial
import serial.tools.list_ports
import numpy as np
import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
import threading, time, os, queue
from collections import deque
from datetime import datetime
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
import math
import config
import mapeo
import canal

# ================= VENTANA DE INICIO =================
class SplashScreen:
    def __init__(self, root):
        self.root = root
        self.root.title("Bienvenido - Teocom II")
        self.root.geometry("500x300")
        self.root.configure(bg=config.COLOR_FONDO)
        self.root.resizable(False, False)
        self.carpeta = None

        tk.Label(root, text="SIMULADOR TEORIA DE COMUNICACIONES II",
                 bg=config.COLOR_FONDO, fg=config.COLOR_ACENTO,
                 font=("Segoe UI", 14, "bold")).pack(pady=(30, 10))
        tk.Label(root, text="Selecciona donde guardar capturas y metricas",
                 bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO_SUAVE,
                 font=("Segoe UI", 10)).pack(pady=5)

        self.lbl_ruta = tk.Label(root, text="Carpeta por defecto: ./Resultados",
                 bg=config.COLOR_PANEL, fg=config.COLOR_VERDE,
                 font=("Consolas", 9), width=55, pady=8)
        self.lbl_ruta.pack(pady=15)

        frame_btn = tk.Frame(root, bg=config.COLOR_FONDO)
        frame_btn.pack(pady=10)
        tk.Button(frame_btn, text="Elegir carpeta", command=self._elegir_carpeta,
                  bg=config.COLOR_PANEL, fg="white", font=("Segoe UI", 10),
                  bd=0, padx=15, pady=5).pack(side=tk.LEFT, padx=10)
        tk.Button(frame_btn, text="INICIAR", command=self._iniciar,
                  bg=config.COLOR_VERDE, fg="white", font=("Segoe UI", 10, "bold"),
                  bd=0, padx=20, pady=5).pack(side=tk.LEFT, padx=10)

    def _elegir_carpeta(self):
        ruta = filedialog.askdirectory(title="Selecciona carpeta de resultados")
        if ruta:
            self.carpeta = ruta
            self.lbl_ruta.config(text=ruta)

    def _iniciar(self):
        if not self.carpeta:
            self.carpeta = os.path.join(os.getcwd(), "Resultados")
        if not os.path.exists(self.carpeta):
            os.makedirs(self.carpeta)
        self.root.destroy()

def lanzar_splash():
    root_splash = tk.Tk()
    app = SplashScreen(root_splash)
    root_splash.mainloop()
    return app.carpeta


# ================= INTERFAZ PRINCIPAL =================
class SimuladorUI:
    def __init__(self, root, carpeta_resultados):
        self.root = root
        self.carpeta = carpeta_resultados
        self.root.title("Simulador Teocom II - ESP32 Digital TX/RX")
        self.root.geometry("1440x900")
        self.root.configure(bg=config.COLOR_FONDO)
        self.root.minsize(1200, 740)

        self.serial_port = None
        self.leyendo = False
        self.cola_serial = queue.Queue()
        self.modo_prueba = tk.BooleanVar(value=True)

        self.fuente = tk.StringVar(value="Texto")
        self.texto_fuente = tk.StringVar(value="HOLA ESP32")
        self.modulacion = tk.StringVar(value="16-QAM")
        self.snr_db = 20
        self.jitter = 0.0

        self.bits_tx = np.array([])
        self.bits_rx = np.array([])
        self.ix_tx = np.array([]); self.qx_tx = np.array([])
        self.ix_rx = np.array([]); self.qx_rx = np.array([])

        self._bits_ultimo_rx = 0
        self._kx = 4
        self._params = (16, 4)
        self._ojo_cache = None
        self._ojo_snr = None
        self._ojo_mod = None

        self.dig_f = 2.0
        self.dig_amp = 1.0
        self.dig_fs = 20.0
        self.dig_N = 12
        self.dig_rango = 1.5
        self.dig_tiempo = 0.0
        self.dig_pausado = tk.BooleanVar(value=False)

        # [SUP #3] deque de ADC con maximo 200 muestras
        self.adc_deque = deque(maxlen=100)
        self.ultimo_adc = None
        self.adc_serial = None     # (t, raw, cuant, codigo)

        self._frame_const = 0
        self._frame_ojo = 0
        self._frame_anl = 0

        # [SUP #6] estado de READY / reenvio
        self._ready_recibido = False
        self._t_ultimo_reenvio = 0.0

        self._crear_layout()
        self._actualizar_puertos()
        self._actualizar_params_mod()
        self._loop_actualizacion()

    # ============== LAYOUT ==============
    def _crear_layout(self):
        header = tk.Frame(self.root, bg=config.COLOR_PANEL, height=56)
        header.pack(side=tk.TOP, fill=tk.X)
        header.pack_propagate(False)
        tk.Label(header, text="TEORIA DE LAS COMUNICACIONES II",
                 bg=config.COLOR_PANEL, fg=config.COLOR_ACENTO,
                 font=("Segoe UI", 14, "bold")).pack(side=tk.LEFT, padx=18, pady=12)
        tk.Label(header, text="Ruta: " + self.carpeta, bg=config.COLOR_PANEL,
                 fg=config.COLOR_TEXTO_SUAVE, font=("Segoe UI", 9)).pack(side=tk.RIGHT, padx=18)

        estilo = ttk.Style()
        estilo.theme_use("clam")
        estilo.configure("TNotebook", background=config.COLOR_FONDO, borderwidth=0)
        estilo.configure("TNotebook.Tab", background=config.COLOR_PANEL,
                          foreground=config.COLOR_TEXTO_SUAVE,
                          padding=[18, 8], font=("Segoe UI", 10, "bold"))
        estilo.map("TNotebook.Tab",
                    background=[("selected", config.COLOR_ACENTO)],
                    foreground=[("selected", "white")])

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=10, pady=8)

        self.tab_vis = tk.Frame(self.notebook, bg=config.COLOR_FONDO)
        self.tab_ctrl = tk.Frame(self.notebook, bg=config.COLOR_FONDO)
        self.tab_anl = tk.Frame(self.notebook, bg=config.COLOR_FONDO)
        self.tab_form = tk.Frame(self.notebook, bg=config.COLOR_FONDO)
        self.tab_dig = tk.Frame(self.notebook, bg=config.COLOR_FONDO)

        self.notebook.add(self.tab_vis, text="  CONSTELACION Y OJO  ")
        self.notebook.add(self.tab_ctrl, text="  CONTROL  ")
        self.notebook.add(self.tab_anl, text="  METRICAS  ")
        self.notebook.add(self.tab_form, text="  FORMACION DEL OJO  ")
        self.notebook.add(self.tab_dig, text="  DIGITALIZACION  ")

        self._crear_tab_visualizacion()
        self._crear_tab_control()
        self._crear_tab_analisis()
        self._crear_tab_formacion()
        self._crear_tab_digitalizacion()

        self.status = tk.Label(self.root, text="Modo prueba activo",
                 bg=config.COLOR_PANEL, fg=config.COLOR_AMARILLO,
                 font=("Segoe UI", 9), anchor="w", padx=10, pady=4)
        self.status.pack(side=tk.BOTTOM, fill=tk.X)

    # ============== PESTANA VISUALIZACION ==============
    def _crear_tab_visualizacion(self):
        top = tk.Frame(self.tab_vis, bg=config.COLOR_FONDO)
        top.pack(side=tk.TOP, fill=tk.X, padx=6, pady=(4, 4))
        self.lbl_bits = tk.Label(top, text="Bits: -", bg=config.COLOR_PANEL,
                 fg=config.COLOR_VERDE, font=("Consolas", 11), anchor="w", padx=10, pady=5)
        self.lbl_bits.pack(side=tk.LEFT, fill=tk.X, expand=True)
        tk.Button(top, text="Guardar PNG", command=self._guardar_png,
                  bg=config.COLOR_PANEL, fg=config.COLOR_TEXTO, bd=0,
                  font=("Segoe UI", 9, "bold"), padx=10).pack(side=tk.RIGHT, padx=4)

        cuerpo = tk.Frame(self.tab_vis, bg=config.COLOR_FONDO)
        cuerpo.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=6)
        graficas = tk.Frame(cuerpo, bg=config.COLOR_FONDO)
        graficas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.fig = Figure(figsize=(10, 4.6), dpi=90, facecolor=config.COLOR_FONDO)
        self.ax_const = self.fig.add_subplot(1, 2, 1, facecolor=config.COLOR_FONDO)
        self.ax_ojo = self.fig.add_subplot(1, 2, 2, facecolor=config.COLOR_FONDO)
        self.fig.subplots_adjust(left=0.06, right=0.98, top=0.90, bottom=0.10, wspace=0.22)

        self.canvas = FigureCanvasTkAgg(self.fig, master=graficas)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        panel = tk.Frame(cuerpo, bg=config.COLOR_PANEL, width=230)
        panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(8, 0))
        panel.pack_propagate(False)

        tk.Label(panel, text="ESTADO DEL CANAL", bg=config.COLOR_PANEL,
                 fg=config.COLOR_TEXTO_SUAVE, font=("Segoe UI", 9, "bold")).pack(pady=(12, 4))
        self.lbl_estado = tk.Label(panel, text="OPTIMO", bg=config.COLOR_VERDE,
                 fg="white", font=("Segoe UI", 11, "bold"), width=18, pady=6)
        self.lbl_estado.pack(pady=3)

        self.lbl_snr_panel = tk.Label(panel, text="SNR (Es/N0): 20 dB", bg=config.COLOR_PANEL,
                 fg=config.COLOR_TEXTO, font=("Segoe UI", 10), anchor="w")
        self.lbl_snr_panel.pack(fill=tk.X, padx=12, pady=(10, 2))
        self.lbl_ebn0 = tk.Label(panel, text="Eb/N0: 14 dB", bg=config.COLOR_PANEL,
                 fg=config.COLOR_TEXTO, font=("Segoe UI", 10), anchor="w")
        self.lbl_ebn0.pack(fill=tk.X, padx=12, pady=2)
        self.lbl_simbolos = tk.Label(panel, text="Simbolos: 0", bg=config.COLOR_PANEL,
                 fg=config.COLOR_TEXTO, font=("Segoe UI", 10), anchor="w")
        self.lbl_simbolos.pack(fill=tk.X, padx=12, pady=2)
        self.lbl_evm = tk.Label(panel, text="EVM: -", bg=config.COLOR_PANEL,
                 fg=config.COLOR_TEXTO, font=("Segoe UI", 10), anchor="w")
        self.lbl_evm.pack(fill=tk.X, padx=12, pady=2)
        self.lbl_ber_est = tk.Label(panel, text="BER: -", bg=config.COLOR_PANEL,
                 fg=config.COLOR_TEXTO, font=("Segoe UI", 10), anchor="w")
        self.lbl_ber_est.pack(fill=tk.X, padx=12, pady=2)
        self.lbl_ser_est = tk.Label(panel, text="SER: -", bg=config.COLOR_PANEL,
                 fg=config.COLOR_TEXTO, font=("Segoe UI", 10), anchor="w")
        self.lbl_ser_est.pack(fill=tk.X, padx=12, pady=2)
        self.lbl_ojo = tk.Label(panel, text="Apertura ojo: -", bg=config.COLOR_PANEL,
                 fg=config.COLOR_TEXTO, font=("Segoe UI", 10), anchor="w")
        self.lbl_ojo.pack(fill=tk.X, padx=12, pady=2)

        tk.Label(panel, text="Calidad de senal", bg=config.COLOR_PANEL,
                 fg=config.COLOR_TEXTO_SUAVE, font=("Segoe UI", 8), anchor="w").pack(fill=tk.X, padx=12, pady=(12, 2))
        self.barra = tk.Canvas(panel, height=14, bg=config.COLOR_FONDO, highlightthickness=0)
        self.barra.pack(fill=tk.X, padx=12)
        self._barra_rect = self.barra.create_rectangle(0, 0, 0, 14, fill=config.COLOR_VERDE, outline="")

        self._config_ejes()

    # ============== PESTANA CONTROL ==============
    def _crear_tab_control(self):
        cont = tk.Frame(self.tab_ctrl, bg=config.COLOR_FONDO)
        cont.pack(fill=tk.BOTH, expand=True, padx=20, pady=20)

        box1 = tk.LabelFrame(cont, text=" Conexion ", bg=config.COLOR_FONDO,
                              fg=config.COLOR_ACENTO, font=("Segoe UI", 10, "bold"),
                              bd=1, relief=tk.GROOVE)
        box1.pack(fill=tk.X, pady=(0, 12))
        tk.Label(box1, text="Puerto:", bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO,
                 font=("Segoe UI", 9)).grid(row=0, column=0, padx=10, pady=8, sticky="w")
        self.combo_puerto = ttk.Combobox(box1, width=12, state="readonly")
        self.combo_puerto.grid(row=0, column=1, padx=4, pady=8)
        tk.Button(box1, text="Refrescar", command=self._actualizar_puertos,
                  bg=config.COLOR_PANEL, fg=config.COLOR_TEXTO, bd=0,
                  font=("Segoe UI", 9, "bold")).grid(row=0, column=2, padx=4)
        self.btn_conectar = tk.Button(box1, text="CONECTAR", command=self._toggle_conexion,
                  bg=config.COLOR_VERDE, fg="white", bd=0,
                  font=("Segoe UI", 9, "bold"), padx=14)
        self.btn_conectar.grid(row=0, column=3, padx=8)
        self.chk_prueba = tk.Checkbutton(box1, text="Modo prueba (PC)", variable=self.modo_prueba,
                 command=self._cambiar_modo_prueba,
                 bg=config.COLOR_FONDO, fg=config.COLOR_AMARILLO, selectcolor=config.COLOR_PANEL,
                 activebackground=config.COLOR_FONDO, activeforeground=config.COLOR_AMARILLO,
                 font=("Segoe UI", 9))
        self.chk_prueba.grid(row=0, column=4, padx=14)

        box2 = tk.LabelFrame(cont, text=" Fuente de informacion ", bg=config.COLOR_FONDO,
                              fg=config.COLOR_ACENTO, font=("Segoe UI", 10, "bold"),
                              bd=1, relief=tk.GROOVE)
        box2.pack(fill=tk.X, pady=(0, 12))
        tk.Radiobutton(box2, text="Texto (ASCII)", variable=self.fuente,
                 value="Texto", bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO,
                 selectcolor=config.COLOR_PANEL, activebackground=config.COLOR_FONDO,
                 font=("Segoe UI", 9)).grid(row=0, column=0, padx=10, pady=4, sticky="w")
        tk.Radiobutton(box2, text="ADC (analogica)", variable=self.fuente,
                 value="ADC", bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO,
                 selectcolor=config.COLOR_PANEL, activebackground=config.COLOR_FONDO,
                 font=("Segoe UI", 9)).grid(row=0, column=1, padx=10, pady=4, sticky="w")
        tk.Label(box2, text="Texto:", bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO_SUAVE,
                 font=("Segoe UI", 9)).grid(row=1, column=0, padx=10, sticky="w")
        self.entry_texto = tk.Entry(box2, width=42, bg=config.COLOR_PANEL,
                 fg=config.COLOR_TEXTO, insertbackground=config.COLOR_TEXTO, bd=0, textvariable=self.texto_fuente)
        self.entry_texto.grid(row=1, column=1, columnspan=2, padx=10, pady=4, sticky="w")
        tk.Button(box2, text="Enviar al ESP32", command=self._enviar_texto,
                  bg=config.COLOR_ACENTO, fg="white", bd=0,
                  font=("Segoe UI", 9, "bold"), padx=10).grid(row=2, column=0, padx=10, pady=(4, 10), sticky="w")
        self.lbl_ascii = tk.Label(box2, text="ASCII: -", bg=config.COLOR_FONDO,
                 fg=config.COLOR_VERDE, font=("Consolas", 9), anchor="w")
        self.lbl_ascii.grid(row=2, column=1, columnspan=2, padx=10, pady=(4, 10), sticky="w")

        box3 = tk.LabelFrame(cont, text=" Modulacion y Canal ", bg=config.COLOR_FONDO,
                              fg=config.COLOR_ACENTO, font=("Segoe UI", 10, "bold"),
                              bd=1, relief=tk.GROOVE)
        box3.pack(fill=tk.X, pady=(0, 12))
        tk.Label(box3, text="Esquema:", bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO,
                 font=("Segoe UI", 9)).grid(row=0, column=0, padx=10, pady=8, sticky="w")
        self.combo_mod = ttk.Combobox(box3, values=config.MODULACIONES, width=12, state="readonly")
        self.combo_mod.set("16-QAM")
        self.combo_mod.grid(row=0, column=1, padx=4)
        self.combo_mod.bind("<<ComboboxSelected>>", self._cambiar_modulacion)

        tk.Label(box3, text="SNR (Es/N0) dB:", bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO,
                 font=("Segoe UI", 9)).grid(row=1, column=0, padx=10, sticky="w")
        self.slider_snr = tk.Scale(box3, from_=0, to=45, orient=tk.HORIZONTAL,
                 bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO, highlightthickness=0,
                 troughcolor=config.COLOR_PANEL, length=300, command=self._cambiar_snr)
        self.slider_snr.set(20)
        self.slider_snr.grid(row=1, column=1, padx=4, pady=4, sticky="w")
        self.lbl_snr = tk.Label(box3, text="20 dB", bg=config.COLOR_FONDO,
                 fg=config.COLOR_ACENTO, font=("Segoe UI", 10, "bold"))
        self.lbl_snr.grid(row=1, column=2, padx=8)

        tk.Label(box3, text="Jitter (Ts):", bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO,
                 font=("Segoe UI", 9)).grid(row=2, column=0, padx=10, sticky="w")
        self.slider_jitter = tk.Scale(box3, from_=0, to=0.5, resolution=0.01, orient=tk.HORIZONTAL,
                 bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO, highlightthickness=0,
                 troughcolor=config.COLOR_PANEL, length=300, command=self._cambiar_jitter)
        self.slider_jitter.set(0)
        self.slider_jitter.grid(row=2, column=1, padx=4, pady=4, sticky="w")
        self.lbl_jitter = tk.Label(box3, text="0 %", bg=config.COLOR_FONDO,
                 fg=config.COLOR_AMARILLO, font=("Segoe UI", 10, "bold"))
        self.lbl_jitter.grid(row=2, column=2, padx=8)

    # ============== PESTANA METRICAS ==============
    def _crear_tab_analisis(self):
        cont = tk.Frame(self.tab_anl, bg=config.COLOR_FONDO)
        cont.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        top = tk.Frame(cont, bg=config.COLOR_FONDO)
        top.pack(side=tk.TOP, fill=tk.X, pady=(0, 6))
        tk.Label(top, text="Curva BER teorica vs simulada",
                 bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO,
                 font=("Segoe UI", 11, "bold")).pack(side=tk.LEFT, padx=4)

        self.btn_sweep = tk.Button(top, text="Iniciar sweep SNR", command=self._toggle_sweep,
                  bg=config.COLOR_ACENTO, fg="white", bd=0,
                  font=("Segoe UI", 9, "bold"), padx=12)
        self.btn_sweep.pack(side=tk.RIGHT, padx=4)
        tk.Button(top, text="Exportar a Excel", command=self._exportar_metricas_excel,
                  bg=config.COLOR_PANEL, fg=config.COLOR_TEXTO, bd=0,
                  font=("Segoe UI", 9, "bold"), padx=12).pack(side=tk.RIGHT, padx=4)

        tarjetas = tk.Frame(cont, bg=config.COLOR_FONDO)
        tarjetas.pack(side=tk.TOP, fill=tk.X, pady=(0, 8))

        def crear_tarjeta(parent, titulo, subtitulo):
            f = tk.Frame(parent, bg=config.COLOR_PANEL)
            f.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
            tk.Label(f, text=titulo, bg=config.COLOR_PANEL, fg=config.COLOR_TEXTO_SUAVE,
                     font=("Segoe UI", 9, "bold")).pack(pady=(10, 0))
            val = tk.Label(f, text="-", bg=config.COLOR_PANEL, fg=config.COLOR_VERDE,
                     font=("Segoe UI", 18, "bold"))
            val.pack(pady=(0, 2))
            tk.Label(f, text=subtitulo, bg=config.COLOR_PANEL,
                     fg=config.COLOR_TEXTO_SUAVE, font=("Segoe UI", 8)).pack(pady=(0, 10))
            return val

        self.card_evm = crear_tarjeta(tarjetas, "EVM", "Error Vector Magnitude")
        self.card_ber = crear_tarjeta(tarjetas, "BER", "Tasa de error de bit")
        self.card_ser = crear_tarjeta(tarjetas, "SER", "Tasa de error de simbolo")
        self.card_pot = crear_tarjeta(tarjetas, "Potencia recibida", "Potencia media")

        self.fig_anl = Figure(figsize=(10, 4.2), dpi=90, facecolor=config.COLOR_FONDO)
        self.ax_ber = self.fig_anl.add_subplot(1, 2, 1, facecolor=config.COLOR_FONDO)
        self.ax_evm = self.fig_anl.add_subplot(1, 2, 2, facecolor=config.COLOR_FONDO)
        self.fig_anl.subplots_adjust(left=0.08, right=0.98, top=0.88, bottom=0.12, wspace=0.25)

        self.canvas_anl = FigureCanvasTkAgg(self.fig_anl, master=cont)
        self.canvas_anl.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        self._dibujar_metricas()

    # ============== PESTANA FORMACION DEL OJO ==============
    def _crear_tab_formacion(self):
        cont = tk.Frame(self.tab_form, bg=config.COLOR_FONDO)
        cont.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        tk.Label(cont, text="Concepto: rebanado de la senal en periodos de simbolo",
                 bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO,
                 font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 6))

        self.fig_form = Figure(figsize=(10, 5), dpi=90, facecolor=config.COLOR_FONDO)
        self.ax_form_senal = self.fig_form.add_subplot(1, 2, 1, facecolor=config.COLOR_FONDO)
        self.ax_form_ojo = self.fig_form.add_subplot(1, 2, 2, facecolor=config.COLOR_FONDO)
        self.fig_form.subplots_adjust(left=0.06, right=0.98, top=0.90, bottom=0.10, wspace=0.2)

        self.canvas_form = FigureCanvasTkAgg(self.fig_form, master=cont)
        self.canvas_form.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    # ============== PESTANA DIGITALIZACION ==============
    def _crear_tab_digitalizacion(self):
        cont = tk.Frame(self.tab_dig, bg=config.COLOR_FONDO)
        cont.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        controles = tk.Frame(cont, bg=config.COLOR_FONDO)
        controles.pack(side=tk.TOP, fill=tk.X, pady=(0, 6))
        tk.Label(controles, text="Digitalizacion: muestreo -> cuantizacion -> codificacion",
                 bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO,
                 font=("Segoe UI", 11, "bold")).pack(side=tk.LEFT, padx=4)

        tk.Label(controles, text="  f(Hz):", bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO_SUAVE,
                 font=("Segoe UI", 9)).pack(side=tk.LEFT)
        self.slider_f = tk.Scale(controles, from_=1, to=10, resolution=0.5, orient=tk.HORIZONTAL,
                 bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO, highlightthickness=0,
                 troughcolor=config.COLOR_PANEL, length=120, command=self._cambiar_f_dig)
        self.slider_f.set(2)
        self.slider_f.pack(side=tk.LEFT, padx=2)

        tk.Label(controles, text="  fs(Hz):", bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO_SUAVE,
                 font=("Segoe UI", 9)).pack(side=tk.LEFT)
        self.slider_fs = tk.Scale(controles, from_=4, to=60, resolution=1, orient=tk.HORIZONTAL,
                 bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO, highlightthickness=0,
                 troughcolor=config.COLOR_PANEL, length=120, command=self._cambiar_fs_dig)
        self.slider_fs.set(20)
        self.slider_fs.pack(side=tk.LEFT, padx=2)

        tk.Label(controles, text="  N(bits):", bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO_SUAVE,
                 font=("Segoe UI", 9)).pack(side=tk.LEFT)
        self.slider_N = tk.Scale(controles, from_=4, to=12, resolution=1, orient=tk.HORIZONTAL,
                 bg=config.COLOR_FONDO, fg=config.COLOR_TEXTO, highlightthickness=0,
                 troughcolor=config.COLOR_PANEL, length=100, command=self._cambiar_N_dig)
        self.slider_N.set(12)
        self.slider_N.pack(side=tk.LEFT, padx=2)

        tk.Checkbutton(controles, text="Pausa", variable=self.dig_pausado,
                       bg=config.COLOR_FONDO, fg=config.COLOR_AMARILLO, selectcolor=config.COLOR_PANEL,
                       activebackground=config.COLOR_FONDO, activeforeground=config.COLOR_AMARILLO,
                       font=("Segoe UI", 9)).pack(side=tk.LEFT, padx=10)

        self.fig_dig = Figure(figsize=(10, 6), dpi=90, facecolor=config.COLOR_FONDO)
        self.ax_analog = self.fig_dig.add_subplot(3, 1, 1, facecolor=config.COLOR_FONDO)
        self.ax_muestreo = self.fig_dig.add_subplot(3, 1, 2, facecolor=config.COLOR_FONDO)
        self.ax_cuant = self.fig_dig.add_subplot(3, 1, 3, facecolor=config.COLOR_FONDO)
        self.fig_dig.subplots_adjust(left=0.08, right=0.98, top=0.94, bottom=0.08, hspace=0.45)

        self.canvas_dig = FigureCanvasTkAgg(self.fig_dig, master=cont)
        self.canvas_dig.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    # ============== PARAMETROS DE LA MODULACION ==============
    def _actualizar_params_mod(self):
        mod = self.modulacion.get()
        if mod in mapeo.PARAMS_MOD:
            self._params = mapeo.PARAMS_MOD[mod]
            self._kx = self._params[1]
        else:
            self._params = (16, 4)
            self._kx = 4

    # ============== EVENTOS ==============
    def _config_ejes(self):
        for ax, titulo in [(self.ax_const, "Diagrama de Constelacion"),
                            (self.ax_ojo, "Diagrama de Ojo")]:
            ax.set_facecolor(config.COLOR_FONDO)
            ax.set_title(titulo, color=config.COLOR_TEXTO,
                         fontsize=11, fontweight="bold", pad=10)
            ax.tick_params(colors=config.COLOR_TEXTO_SUAVE, labelsize=8)
            for s in ax.spines.values():
                s.set_color(config.COLOR_BORDE)
            ax.grid(True, color=config.COLOR_BORDE, alpha=0.35, linestyle="--", linewidth=0.5)
        self.ax_const.set_xlabel("I (Fase)", color=config.COLOR_TEXTO_SUAVE, fontsize=9)
        self.ax_const.set_ylabel("Q (Cuadratura)", color=config.COLOR_TEXTO_SUAVE, fontsize=9)
        self.ax_ojo.set_xlabel("Tiempo (Ts)", color=config.COLOR_TEXTO_SUAVE, fontsize=9)
        self.ax_ojo.set_ylabel("Amplitud", color=config.COLOR_TEXTO_SUAVE, fontsize=9)

    def _actualizar_puertos(self):
        puertos = [p.device for p in serial.tools.list_ports.comports()]
        self.combo_puerto["values"] = puertos
        if puertos:
            self.combo_puerto.current(0)

    def _cambiar_modo_prueba(self):
        self._limpiar_todo()
        # [SUP #3] reiniciar ultimo_adc y adc_deque al cambiar de modo
        self.ultimo_adc = None
        self.adc_deque.clear()
        self._ready_recibido = False
        if self.modo_prueba.get():
            self.status.config(text="Modo prueba activo (PC)", fg=config.COLOR_AMARILLO)
        else:
            if self.serial_port and self.serial_port.is_open:
                self.status.config(text="Modo ESP32 — esperando SYM:...", fg=config.COLOR_ACENTO)
            else:
                self.status.config(text="Modo ESP32 sin conexion — conecta el puerto", fg=config.COLOR_ROJO)

    def _cambiar_modulacion(self, event=None):
        self.modulacion.set(self.combo_mod.get())
        self._actualizar_params_mod()
        self._ojo_cache = None
        # [SUP #2] vaciar buffers al cambiar MOD:
        if not self.modo_prueba.get():
            self.ix_tx = np.array([]); self.qx_tx = np.array([])
            self.ix_rx = np.array([]); self.qx_rx = np.array([])
            self.bits_tx = np.array([]); self.bits_rx = np.array([])
        self._actualizar_panel()
        self._enviar_serial("MOD:" + self.modulacion.get())

    def _cambiar_snr(self, val):
        self.snr_db = int(float(val))
        self.lbl_snr.config(text=str(self.snr_db) + " dB")
        self._ojo_cache = None
        # [SUP #2] vaciar buffers al cambiar SNR:
        if not self.modo_prueba.get():
            self.ix_tx = np.array([]); self.qx_tx = np.array([])
            self.ix_rx = np.array([]); self.qx_rx = np.array([])
            self.bits_tx = np.array([]); self.bits_rx = np.array([])
        self._actualizar_panel()
        self._enviar_serial("SNR:" + str(self.snr_db))

    def _cambiar_jitter(self, val):
        self.jitter = float(val)
        self.lbl_jitter.config(text=str(int(self.jitter * 100)) + " %")
        self._ojo_cache = None

    def _cambiar_f_dig(self, val):
        self.dig_f = float(val)

    def _cambiar_fs_dig(self, val):
        self.dig_fs = float(val)
        self.adc_deque.clear()        # <-- limpiar al cambiar FS
        self.ultimo_adc = None
        self._enviar_serial("FS:" + str(int(self.dig_fs)))

    def _cambiar_N_dig(self, val):
        self.dig_N = int(float(val))
        self.adc_deque.clear()        # <-- limpiar al cambiar NB
        self.ultimo_adc = None
        self._enviar_serial("NB:" + str(self.dig_N))

    def _enviar_serial(self, msg):
        if self.serial_port and self.serial_port.is_open:
            try:
                self.serial_port.write((msg + "\n").encode())
            except Exception:
                pass

    def _enviar_texto(self):
        texto = self.texto_fuente.get()
        if not texto:
            return
        self.adc_deque.clear()        # <-- limpiar al cambiar fuente
        self.ultimo_adc = None
        bits = mapeo.texto_a_bits(texto)
        self.lbl_ascii.config(text="ASCII: " + " ".join(str(ord(c)) for c in texto[:8]) + "  |  Bits: " + "".join(str(b) for b in bits[:32]) + "...")
        self._enviar_serial("TXT:" + texto)
        self._enviar_serial("SRC:" + self.fuente.get())

    def _toggle_conexion(self):
        if self.serial_port and self.serial_port.is_open:
            self.leyendo = False
            time.sleep(0.2)
            try: self.serial_port.close()
            except: pass
            self.serial_port = None
            self.btn_conectar.config(text="CONECTAR", bg=config.COLOR_VERDE)
            self.status.config(text="Desconectado", fg=config.COLOR_AMARILLO)
            return
        puerto = self.combo_puerto.get()
        if not puerto:
            messagebox.showerror("Error", "Selecciona un puerto COM")
            return
        try:
            # Abrir el puerto SIN dtr/rts en el constructor
            self.serial_port = serial.Serial(
                puerto, config.BAUDIOS, timeout=config.TIMEOUT
            )
            # Asignar dtr/rts DESPUES de abrir
            self.serial_port.dtr = False
            self.serial_port.rts = False
            self.leyendo = True
            self.modo_prueba.set(False)
            self._ready_recibido = False
            self.btn_conectar.config(text="DESCONECTAR", bg=config.COLOR_ROJO)
            self.status.config(text="Conectado a " + puerto, fg=config.COLOR_VERDE)
            threading.Thread(target=self._leer_serial, daemon=True).start()
        except Exception as e:
            messagebox.showerror("Error de conexion", str(e))

    # ============== SERIAL ==============
    def _leer_serial(self):
        while self.leyendo and self.serial_port and self.serial_port.is_open:
            try:
                linea = self.serial_port.readline().decode("utf-8", errors="ignore").strip()
                if not linea:
                    continue
                self.cola_serial.put(linea)
            except Exception:
                time.sleep(0.05)

    def _reenviar_estado(self):
        """[SUP #6] Reenvia MOD/SNR/SRC/TXT/FS/NB al ESP32."""
        self._enviar_serial("MOD:" + self.modulacion.get())
        self._enviar_serial("SNR:" + str(self.snr_db))
        self._enviar_serial("SRC:" + self.fuente.get())
        self._enviar_serial("TXT:" + self.texto_fuente.get())
        self._enviar_serial("FS:" + str(int(self.dig_fs)))
        self._enviar_serial("NB:" + str(self.dig_N))

    def _procesar_cola_serial(self):
        while not self.cola_serial.empty():
            linea = self.cola_serial.get()
            if linea == "READY":
                # [SUP #6] reenviar estado al recibir READY
                self._ready_recibido = True
                self._t_ultimo_reenvio = time.time()
                self._reenviar_estado()
                self.status.config(text="ESP32 listo — estado reenviado", fg=config.COLOR_VERDE)
            elif linea.startswith("SYM:"):
                try:
                    partes = linea[4:].split(",")
                    if len(partes) == 4:
                        itx, qtx, irx, qrx = map(float, partes)
                        self.ix_tx = np.append(self.ix_tx, itx)
                        self.qx_tx = np.append(self.qx_tx, qtx)
                        self.ix_rx = np.append(self.ix_rx, irx)
                        self.qx_rx = np.append(self.qx_rx, qrx)
                        # [SUP #6] tope de simbolos ~4000 si M>=256
                        M = self._params[0]
                        tope = 4000 if M >= 256 else 2000
                        if len(self.ix_tx) > tope:
                            self.ix_tx = self.ix_tx[-tope:]
                            self.qx_tx = self.qx_tx[-tope:]
                            self.ix_rx = self.ix_rx[-tope:]
                            self.qx_rx = self.qx_rx[-tope:]
                        self._ojo_cache = None
                except Exception:
                    pass
            elif linea.startswith("BITS:"):
                bits = linea[5:].strip()
                self.lbl_bits.config(text="Bits: " + bits[:64] + ("..." if len(bits) > 64 else ""))
            elif linea.startswith("ADC:"):
                # [SUP #3] guardar en deque
                try:
                    partes = linea[4:].split(",")
                    if len(partes) == 4:
                        self.ultimo_adc = tuple(partes)
                        self.adc_deque.append((float(partes[0]), float(partes[1]),
                                               float(partes[2]), int(partes[3])))
                except Exception:
                    pass
            elif linea.startswith("RATE:"):
                try:
                    tasa = linea[5:].strip()
                    self.status.config(text="RATE: " + tasa + " sym/s", fg=config.COLOR_ACENTO)
                except Exception:
                    pass
            elif linea.startswith("ERR:"):
                self.status.config(text="ESP32: " + linea[4:], fg=config.COLOR_ROJO)

    # ============== GENERACION SIMULADA ==============
    def _generar_todo(self):
        mod = self.modulacion.get()
        if self.fuente.get() == "Texto":
            bits = mapeo.texto_a_bits(self.texto_fuente.get())
            if len(bits) < 10:
                bits = np.random.randint(0, 2, 600, dtype=np.uint8)
        else:
            _, _, _, _, bits = mapeo.digitalizar(
                self.dig_f, self.dig_amp, self.dig_fs, self.dig_N, self.dig_rango, duracion=0.1
            )

        k = self._kx
        M = self._params[0]
        n_sym_deseados = 600 if M <= 64 else 3000
        n_bits_necesarios = n_sym_deseados * k
        if len(bits) < n_bits_necesarios:
            reps = int(np.ceil(n_bits_necesarios / len(bits)))
            bits = np.tile(bits, reps)[:n_bits_necesarios]
        bits = mapeo.aleatorizar(bits)

        I_tx, Q_tx, bits_usados, _ = mapeo.mapear(mod, bits)
        I_rx, Q_rx = canal.awgn(I_tx, Q_tx, self.snr_db)
        self.bits_tx = bits_usados
        self.ix_tx = I_tx; self.qx_tx = Q_tx
        self.ix_rx = I_rx; self.qx_rx = Q_rx
        self.bits_rx = mapeo.demodular(mod, I_rx, Q_rx)
        # [SUP #4] invalidar cache del ojo en modo prueba
        self._ojo_cache = None

    # ============== DIBUJO ==============
    def _dibujar_constelacion(self):
        mod = self.modulacion.get()
        ax = self.ax_const
        ax.clear()
        ax.set_facecolor(config.COLOR_FONDO)
        ax.tick_params(colors=config.COLOR_TEXTO_SUAVE, labelsize=8)
        for s in ax.spines.values():
            s.set_color(config.COLOR_BORDE)
        ax.grid(True, color=config.COLOR_BORDE, alpha=0.35, linestyle="--", linewidth=0.5)
        ax.set_xlabel("I (Fase)", color=config.COLOR_TEXTO_SUAVE, fontsize=9)
        ax.set_ylabel("Q (Cuadratura)", color=config.COLOR_TEXTO_SUAVE, fontsize=9)

        M = self._params[0]
        if "QAM" in mod:
            L = int(math.sqrt(M))
            norma = math.sqrt(2*(M-1)/3)
            niveles = np.arange(-(L-1), L, 2) / norma
            XX, YY = np.meshgrid(niveles, niveles)
            ax.scatter(XX.flatten(), YY.flatten(), s=20, facecolors="none",
                       edgecolors=config.COLOR_TEXTO_SUAVE, linewidths=0.6, alpha=0.5)
        elif mod in ("BPSK", "QPSK", "8-PSK"):
            fase = np.linspace(0, 2*np.pi, 200)
            ax.plot(np.cos(fase), np.sin(fase), color=config.COLOR_BORDE, lw=0.6, alpha=0.6)
            if mod == "BPSK":
                ax.scatter([1, -1], [0, 0], s=30, facecolors="none", edgecolors=config.COLOR_TEXTO_SUAVE)
            else:
                k_m = {"QPSK": 4, "8-PSK": 8}[mod]
                for i in range(k_m):
                    fase_i = 2*np.pi*i/k_m + np.pi/k_m
                    ax.scatter([np.cos(fase_i)], [np.sin(fase_i)], s=30, facecolors="none",
                               edgecolors=config.COLOR_TEXTO_SUAVE)
        elif mod == "OOK":
            ax.scatter([0, np.sqrt(2)], [0, 0], s=30, facecolors="none", edgecolors=config.COLOR_TEXTO_SUAVE)
        elif mod == "ASK-4":
            for n in [0, 1, 2, 3]:
                ax.scatter([n / math.sqrt(3.5)], [0], s=30, facecolors="none", edgecolors=config.COLOR_TEXTO_SUAVE)
        elif mod == "FSK":
            ax.scatter([1, 0], [0, 1], s=30, facecolors="none", edgecolors=config.COLOR_TEXTO_SUAVE)

        color = config.COLOR_MOD.get(mod, config.COLOR_PUNTOS)
        if len(self.ix_rx) > 0:
            ax.scatter(self.ix_rx, self.qx_rx, s=10, c=color, alpha=0.65, edgecolors="none")

        ax.set_title("Constelacion — " + mod + "  |  SNR = " + str(self.snr_db) + " dB",
                      color=color, fontsize=12, fontweight="bold", pad=10)
        ax.set_xlim(-1.6, 1.6)
        ax.set_ylim(-1.6, 1.6)
        ax.set_aspect("equal")
        self.canvas.draw_idle()

    def _dibujar_ojo(self):
        mod = self.modulacion.get()
        cache_obsoleta = (self._ojo_cache is None or self._ojo_snr != self.snr_db
                          or self._ojo_mod != mod or self._bits_ultimo_rx != len(self.ix_rx))
        if cache_obsoleta:
            simbolos = self.ix_rx[:1000] if len(self.ix_rx) > 1000 else self.ix_rx
            self._ojo_cache = mapeo.generar_ojo(simbolos, sps=32, n_trazos=80)
            self._ojo_snr = self.snr_db
            self._ojo_mod = mod
            self._bits_ultimo_rx = len(self.ix_rx)
            if self.jitter > 0 and len(self._ojo_cache) > 0:
                rng = np.random.default_rng()
                jit = rng.normal(0, self.jitter * 32, len(self._ojo_cache)).astype(int)
                self._ojo_cache = np.array([np.roll(tr, int(j)) for tr, j in zip(self._ojo_cache, jit)])

        ax = self.ax_ojo
        ax.clear()
        ax.set_facecolor(config.COLOR_FONDO)
        ax.tick_params(colors=config.COLOR_TEXTO_SUAVE, labelsize=8)
        for s in ax.spines.values():
            s.set_color(config.COLOR_BORDE)
        ax.grid(True, color=config.COLOR_BORDE, alpha=0.35, linestyle="--", linewidth=0.5)
        ax.set_xlabel("Tiempo (Ts)", color=config.COLOR_TEXTO_SUAVE, fontsize=9)
        ax.set_ylabel("Amplitud", color=config.COLOR_TEXTO_SUAVE, fontsize=9)

        trazos = self._ojo_cache
        if trazos is None or len(trazos) == 0:
            ax.text(0.5, 0.5, "Sin datos", transform=ax.transAxes, ha="center", va="center",
                    color=config.COLOR_TEXTO_SUAVE, fontsize=11)
            self.canvas.draw_idle()
            return

        n = trazos.shape[1]
        t = np.linspace(-1, 1, n)
        for tr in trazos:
            ax.plot(t, tr, color=config.COLOR_ACENTO, alpha=0.18, lw=0.7)
        ax.set_title("Diagrama de Ojo — Jitter: " + str(int(self.jitter*100)) + "%",
                      color=config.COLOR_ACENTO, fontsize=12, fontweight="bold", pad=10)
        ax.set_xlim(-1, 1)

        niveles = np.unique(np.round(self.ix_tx, 6)) if len(self.ix_tx) > 0 else np.array([-1, 1])
        if len(self.ix_rx) > 0:
            ap = mapeo.apertura_ojo(self.ix_rx, niveles)
            self.lbl_ojo.config(text="Apertura ojo: " + str(int(ap)) + "%")
        self.canvas.draw_idle()

    def _dibujar_metricas(self):
        mod = self.modulacion.get()
        ax = self.ax_ber
        ax.clear()
        ax.set_facecolor(config.COLOR_FONDO)
        ax.set_title("BER: teorica vs simulada", color=config.COLOR_TEXTO, fontsize=10, fontweight="bold")
        ax.tick_params(colors=config.COLOR_TEXTO_SUAVE, labelsize=8)
        for s in ax.spines.values(): s.set_color(config.COLOR_BORDE)
        ax.grid(True, color=config.COLOR_BORDE, alpha=0.3, linestyle="--", linewidth=0.5)
        snr_arr = np.linspace(0, 45, 200)
        try:
            ber_teo = mapeo.ber_teorica(mod, snr_arr)
            ax.semilogy(snr_arr, np.maximum(ber_teo, 1e-6), color=config.COLOR_ACENTO, lw=1.5, label="Teorica")
        except Exception:
            pass
        if len(self.bits_tx) > 0 and len(self.bits_rx) > 0:
            ber, _ = mapeo.calcular_ber_ser(self.bits_tx, self.bits_rx, self._kx)
            ax.scatter([self.snr_db], [max(ber, 1e-6)], color=config.COLOR_AMARILLO, s=60, zorder=5, label="Simulada")
        ax.set_xlabel("SNR = Es/N0 (dB)", color=config.COLOR_TEXTO_SUAVE, fontsize=8)
        ax.set_ylabel("BER", color=config.COLOR_TEXTO_SUAVE, fontsize=8)
        ax.legend(facecolor=config.COLOR_PANEL, edgecolor=config.COLOR_BORDE, labelcolor=config.COLOR_TEXTO, fontsize=8)

        ax = self.ax_evm
        ax.clear()
        ax.set_facecolor(config.COLOR_FONDO)
        ax.set_title("EVM por simbolo", color=config.COLOR_TEXTO, fontsize=10, fontweight="bold")
        ax.tick_params(colors=config.COLOR_TEXTO_SUAVE, labelsize=8)
        for s in ax.spines.values(): s.set_color(config.COLOR_BORDE)
        ax.grid(True, color=config.COLOR_BORDE, alpha=0.3, linestyle="--", linewidth=0.5)
        if len(self.ix_rx) > 0 and len(self.ix_tx) > 0:
            n = min(len(self.ix_rx), len(self.ix_tx))
            evm = np.sqrt((self.ix_rx[:n] - self.ix_tx[:n])**2 + (self.qx_rx[:n] - self.qx_tx[:n])**2)
            ax.plot(evm[:200], color=config.COLOR_AMARILLO, lw=0.8)
            ax.set_xlabel("Simbolo", color=config.COLOR_TEXTO_SUAVE, fontsize=8)
            ax.set_ylabel("|Error|", color=config.COLOR_TEXTO_SUAVE, fontsize=8)
        self.canvas_anl.draw_idle()

    def _dibujar_digitalizacion(self):
        if self.dig_pausado.get():
            return

        # === DATOS REALES DEL ESP32 (ADC) ===
        if not self.modo_prueba.get() and len(self.adc_deque) > 1:
            datos = list(self.adc_deque)
            t_ms = np.array([d[0] for d in datos], dtype=float)
            raw = np.array([d[1] for d in datos], dtype=float)
            cuant = np.array([d[2] for d in datos], dtype=float)
            codigos = np.array([d[3] for d in datos], dtype=int)
            N = self.dig_N

            # 1) Eje X relativo al ultimo dato (0 = ahora, negativo = pasado)
            t = (t_ms - t_ms[-1]) / 1000.0

            # 2) Ventana deslizante de 2 segundos: solo lo que paso en los ultimos 2 s
            mascara = t >= -2.0
            t = t[mascara]
            raw_plot = raw[mascara]
            cuant_plot = cuant[mascara]
            cod_plot = codigos[mascara]

            if len(t) < 2:
                return

            # 3) Escala de cuantizacion a la misma altura que raw (0..4095)
            niveles = float(2 ** N)
            cuant_rescalado = cuant_plot * (4095.0 / max(niveles - 1.0, 1.0))

            bits_cod = ""
            for c in cod_plot[:4]:
                for b in range(N - 1, -1, -1):
                    bits_cod += str((int(c) >> b) & 1)
                bits_cod += " "

            for ax, titulo in [
                (self.ax_analog, "1. Senal analogica (ADC del ESP32)"),
                (self.ax_muestreo, "2. Muestreo (fs = %d Hz)" % int(self.dig_fs)),
                (self.ax_cuant, "3. Cuantizacion (%d bits, %d niveles)" % (N, 2 ** N)),
            ]:
                ax.clear()
                ax.set_facecolor(config.COLOR_FONDO)
                ax.set_title(titulo, color=config.COLOR_TEXTO, fontsize=10, fontweight="bold", loc="left")
                ax.tick_params(colors=config.COLOR_TEXTO_SUAVE, labelsize=8)
                for s in ax.spines.values():
                    s.set_color(config.COLOR_BORDE)
                ax.grid(True, color=config.COLOR_BORDE, alpha=0.3, linestyle="--", linewidth=0.5)

            self.ax_analog.plot(t, raw_plot, color=config.COLOR_ACENTO, lw=1.5)
            self.ax_analog.set_xlim(-2.0, 0.0)
            self.ax_muestreo.stem(t, raw_plot, linefmt=config.COLOR_VERDE, markerfmt="o", basefmt=" ")
            self.ax_muestreo.set_xlim(-2.0, 0.0)
            self.ax_cuant.step(t, cuant_rescalado, where="mid", color=config.COLOR_AMARILLO, lw=1.5)
            self.ax_cuant.plot(t, raw_plot, "o", color=config.COLOR_VERDE, markersize=4)
            self.ax_cuant.set_xlim(-2.0, 0.0)
            self.ax_cuant.set_xlabel("Codigos (%d bits): %s" % (N, bits_cod),
                                      color=config.COLOR_VERDE, fontsize=9)
            self.canvas_dig.draw_idle()
            return

        # === MODO PRUEBA (simulacion PC) ===
        self.dig_tiempo += 0.02
        ts, muestras, codigos, reconstruida, bits = mapeo.digitalizar(
            self.dig_f, self.dig_amp, self.dig_fs, self.dig_N, self.dig_rango,
            duracion=1.0, t0=self.dig_tiempo
        )
        t = ts
        analog = muestras
        aliasing = self.dig_fs < 2 * self.dig_f
        bits_cod = ""
        N = self.dig_N
        for c in codigos[:4]:
            for b in range(N - 1, -1, -1):
                bits_cod += str((c >> b) & 1)
            bits_cod += " "

        for ax, titulo in [
            (self.ax_analog, "1. Senal analogica (fuente)"),
            (self.ax_muestreo, "2. Muestreo (fs = %d Hz, Nyquist: fs >= %d Hz)" % (int(self.dig_fs), int(2 * self.dig_f))),
            (self.ax_cuant, "3. Cuantizacion (%d bits, %d niveles)" % (N, 2 ** N)),
        ]:
            ax.clear()
            ax.set_facecolor(config.COLOR_FONDO)
            ax.set_title(titulo, color=config.COLOR_TEXTO, fontsize=10, fontweight="bold", loc="left")
            ax.tick_params(colors=config.COLOR_TEXTO_SUAVE, labelsize=8)
            for s in ax.spines.values():
                s.set_color(config.COLOR_BORDE)
            ax.grid(True, color=config.COLOR_BORDE, alpha=0.3, linestyle="--", linewidth=0.5)

        self.ax_analog.plot(t, analog, color=config.COLOR_ACENTO, lw=1.5)
        self.ax_analog.set_xlim(self.dig_tiempo, self.dig_tiempo + 1)
        if aliasing:
            self.ax_analog.text(0.5, 0.9, "ALIASING (fs < 2f)", transform=self.ax_analog.transAxes,
                                ha="center", color=config.COLOR_ROJO, fontsize=10, fontweight="bold")
        self.ax_muestreo.plot(t, analog, color=config.COLOR_BORDE, lw=0.8, alpha=0.5)
        self.ax_muestreo.stem(t, muestras, linefmt=config.COLOR_VERDE, markerfmt="o", basefmt=" ")
        self.ax_muestreo.set_xlim(self.dig_tiempo, self.dig_tiempo + 1)
        self.ax_cuant.step(t, reconstruida, where="mid", color=config.COLOR_AMARILLO, lw=1.5)
        self.ax_cuant.plot(t, muestras, "o", color=config.COLOR_VERDE, markersize=4)
        self.ax_cuant.set_xlim(self.dig_tiempo, self.dig_tiempo + 1)
        self.ax_cuant.set_xlabel("Codigos (%d bits): %s" % (N, bits_cod), color=config.COLOR_VERDE, fontsize=9)
        sqnr_teo = mapeo.sqnr_teorico(N, self.dig_amp, self.dig_rango)
        err = muestras - reconstruida
        pot_error = np.mean(err ** 2)
        pot_senal = np.mean(muestras ** 2)
        sqnr_med = 10 * np.log10(pot_senal / pot_error) if pot_error > 1e-12 else float('inf')
        self.ax_cuant.text(0.98, 0.05, f"SQNR teorico: {sqnr_teo:.1f} dB  |  medido: {sqnr_med:.1f} dB",
                           transform=self.ax_cuant.transAxes, ha="right", color=config.COLOR_TEXTO_SUAVE, fontsize=8)
        self.canvas_dig.draw_idle()

    def _dibujar_formacion(self):
        mod = self.modulacion.get()
        simbolos = self.ix_rx[:30] if len(self.ix_rx) > 30 else np.zeros(30)
        sps = 32
        pulso = mapeo.pulso_coseno_alzado(0.35, sps, span=6, normalizar=False)
        x = np.zeros(len(simbolos) * sps)
        x[::sps] = simbolos
        senal = np.convolve(x, pulso, mode="full")
        t = np.arange(len(senal)) / sps

        ax = self.ax_form_senal
        ax.clear()
        ax.set_facecolor(config.COLOR_FONDO)
        ax.set_title("Senal en banda base (continua)", color=config.COLOR_TEXTO, fontsize=10, fontweight="bold")
        ax.tick_params(colors=config.COLOR_TEXTO_SUAVE, labelsize=8)
        for s in ax.spines.values(): s.set_color(config.COLOR_BORDE)
        ax.grid(True, color=config.COLOR_BORDE, alpha=0.3, linestyle="--", linewidth=0.5)
        ax.plot(t, senal, color=config.COLOR_ACENTO, lw=1.2)
        for i in range(0, len(senal), sps):
            ax.axvline(t[i], color=config.COLOR_AMARILLO, linestyle=":", alpha=0.6)
        ax.set_xlabel("Tiempo (Ts)", color=config.COLOR_TEXTO_SUAVE, fontsize=9)

        ax = self.ax_form_ojo
        ax.clear()
        ax.set_facecolor(config.COLOR_FONDO)
        ax.set_title("Tramos superpuestos (formacion del ojo)", color=config.COLOR_TEXTO, fontsize=10, fontweight="bold")
        ax.tick_params(colors=config.COLOR_TEXTO_SUAVE, labelsize=8)
        for s in ax.spines.values(): s.set_color(config.COLOR_BORDE)
        ax.grid(True, color=config.COLOR_BORDE, alpha=0.3, linestyle="--", linewidth=0.5)
        # [SUP #5] usar mapeo.generar_ojo para el panel derecho
        trazos = mapeo.generar_ojo(simbolos, sps=sps, n_trazos=40)
        if len(trazos) > 0:
            n = trazos.shape[1]
            tt = np.linspace(-1, 1, n)
            for tr in trazos:
                ax.plot(tt, tr, color=config.COLOR_VERDE, alpha=0.3, lw=0.8)
        ax.set_xlabel("Tiempo (Ts)", color=config.COLOR_TEXTO_SUAVE, fontsize=9)
        self.canvas_form.draw_idle()

    # ============== PANEL Y METRICAS ==============
    def _actualizar_panel(self):
        mod = self.modulacion.get()
        snr = self.snr_db
        k = self._kx
        ebn0 = canal.snr_a_ebn0(snr, k)

        if snr >= 20: texto, color = "OPTIMO", config.COLOR_VERDE
        elif snr >= 10: texto, color = "ACEPTABLE", config.COLOR_AMARILLO
        else: texto, color = "RUIDOSO", config.COLOR_ROJO
        self.lbl_estado.config(text=texto, bg=color)
        self.lbl_snr_panel.config(text=f"SNR (Es/N0): {snr} dB")
        self.lbl_ebn0.config(text=f"Eb/N0: {ebn0:.1f} dB")
        self.lbl_simbolos.config(text=f"Simbolos: {len(self.ix_rx)}")

        # [SUP #1] recalcular BER/SER en cada tick en modo ESP32
        if not self.modo_prueba.get() and len(self.ix_tx) > 0 and len(self.ix_rx) > 0:
            try:
                self.bits_tx = mapeo.demodular(mod, self.ix_tx, self.qx_tx)
                self.bits_rx = mapeo.demodular(mod, self.ix_rx, self.qx_rx)
                ber, ser = mapeo.calcular_ber_ser(self.bits_tx, self.bits_rx, self._kx)
                self.lbl_ber_est.config(text=f"BER: {ber:.4e}")
                self.lbl_ser_est.config(text=f"SER: {ser:.4e}")
                self.card_ber.config(text=f"{ber:.2e}")
                self.card_ser.config(text=f"{ser:.2e}")
            except Exception:
                pass
        elif len(self.bits_tx) > 0 and len(self.bits_rx) > 0:
            ber, ser = mapeo.calcular_ber_ser(self.bits_tx, self.bits_rx, self._kx)
            self.lbl_ber_est.config(text=f"BER: {ber:.4e}")
            self.lbl_ser_est.config(text=f"SER: {ser:.4e}")
            self.card_ber.config(text=f"{ber:.2e}")
            self.card_ser.config(text=f"{ser:.2e}")
        else:
            self.lbl_ber_est.config(text="BER: -")
            self.lbl_ser_est.config(text="SER: -")
            self.card_ber.config(text="-")
            self.card_ser.config(text="-")

        if len(self.ix_rx) > 0 and len(self.ix_tx) > 0:
            n = min(len(self.ix_rx), len(self.ix_tx))
            evm = np.sqrt(np.mean((self.ix_rx[:n] - self.ix_tx[:n])**2 + (self.qx_rx[:n] - self.qx_tx[:n])**2))
            pot = np.mean(self.ix_tx[:n]**2 + self.qx_tx[:n]**2)
            evm_pct = evm / np.sqrt(pot) * 100 if pot > 0 else 0
            self.lbl_evm.config(text=f"EVM: {evm_pct:.2f} %")
            self.card_evm.config(text=f"{evm_pct:.2f} %")
            pot_recv = np.mean(self.ix_rx[:n]**2 + self.qx_rx[:n]**2)
            self.card_pot.config(text=f"{pot_recv:.4f}")

        pct = max(0, min(100, snr / 45 * 100))
        ancho = self.barra.winfo_width()
        if ancho > 0:
            self.barra.coords(self._barra_rect, 0, 0, ancho * pct / 100, 14)
            self.barra.itemconfig(self._barra_rect, fill=color)

        if len(self.bits_tx) > 0:
            bits_str = "".join(str(b) for b in self.bits_tx[:48])
            if len(self.bits_tx) > 48: bits_str += "..."
            self.lbl_bits.config(text="Bits: " + bits_str)

    def _exportar_metricas_excel(self):
        try:
            fecha = datetime.now().strftime("%Y%m%d_%H%M%S")
            archivo = os.path.join(self.carpeta, "metricas_" + fecha + ".xlsx")
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "Metricas"
            cabecera = Font(bold=True, color="FFFFFF")
            fondo = PatternFill(start_color="0D47A1", end_color="0D47A1", fill_type="solid")
            centro = Alignment(horizontal="center")
            ws.append(["Parametro", "Valor"])
            ws["A1"].font = cabecera; ws["A1"].fill = fondo; ws["A1"].alignment = centro
            ws["B1"].font = cabecera; ws["B1"].fill = fondo; ws["B1"].alignment = centro

            mod = self.modulacion.get()
            ws.append(["Modulacion", mod])
            ws.append(["SNR (Es/N0) dB", self.snr_db])
            if len(self.bits_tx) > 0 and len(self.bits_rx) > 0:
                ber, ser = mapeo.calcular_ber_ser(self.bits_tx, self.bits_rx, self._kx)
                ws.append(["BER", ber])
                ws.append(["SER", ser])
            ws.append(["Jitter", self.jitter])
            ws.column_dimensions["A"].width = 20
            ws.column_dimensions["B"].width = 20
            wb.save(archivo)
            self.status.config(text="Exportado: " + archivo, fg=config.COLOR_VERDE)
        except Exception as e:
            self.status.config(text="Error: " + str(e), fg=config.COLOR_ROJO)

    def _guardar_png(self):
        try:
            fecha = datetime.now().strftime("%Y%m%d_%H%M%S")
            nombre = os.path.join(self.carpeta, "captura_" + fecha + ".png")
            self.fig.savefig(nombre, facecolor=config.COLOR_FONDO, dpi=150)
            self.status.config(text="Guardado: " + nombre, fg=config.COLOR_VERDE)
        except Exception as e:
            self.status.config(text="Error: " + str(e), fg=config.COLOR_ROJO)

    def _toggle_sweep(self):
        self.sweep_activo = not getattr(self, 'sweep_activo', False)
        if self.sweep_activo:
            self.sweep_snr = 45
            self.btn_sweep.config(text="Detener sweep", bg=config.COLOR_ROJO)
        else:
            self.btn_sweep.config(text="Iniciar sweep SNR", bg=config.COLOR_ACENTO)

    def _actualizar_sweep(self):
        if getattr(self, 'sweep_activo', False):
            self.sweep_snr = max(0, self.sweep_snr - 1)
            self.slider_snr.set(self.sweep_snr)
            self.snr_db = self.sweep_snr
            self.lbl_snr.config(text=str(self.snr_db) + " dB")
            self._ojo_cache = None
            if self.sweep_snr == 0:
                self.sweep_activo = False
                self.btn_sweep.config(text="Iniciar sweep SNR", bg=config.COLOR_ACENTO)

    def _limpiar_todo(self):
        self.bits_tx = np.array([])
        self.bits_rx = np.array([])
        self.ix_tx = np.array([]); self.qx_tx = np.array([])
        self.ix_rx = np.array([]); self.qx_rx = np.array([])
        self._ojo_cache = None
        self._bits_ultimo_rx = 0
        self.lbl_bits.config(text="Bits: -")
        self.lbl_simbolos.config(text="Simbolos: 0")
        self.lbl_evm.config(text="EVM: -")
        self.lbl_ber_est.config(text="BER: -")
        self.lbl_ser_est.config(text="SER: -")
        self.lbl_ojo.config(text="Apertura ojo: -")
        self.card_evm.config(text="-")
        self.card_ber.config(text="-")
        self.card_ser.config(text="-")
        self.card_pot.config(text="-")

    # ============== LOOP PRINCIPAL ==============
    def _loop_actualizacion(self):
        try:
            self._procesar_cola_serial()
            self._actualizar_sweep()

            # [SUP #6] si no llega READY y estamos en modo ESP32, reenviar tras 2 s
            if not self.modo_prueba.get() and not self._ready_recibido:
                ahora = time.time()
                if ahora - self._t_ultimo_reenvio > 2.0 and self.serial_port and self.serial_port.is_open:
                    self._t_ultimo_reenvio = ahora
                    self._reenviar_estado()

            pestana_actual = self.notebook.index(self.notebook.select())

            if self.modo_prueba.get():
                self._generar_todo()

            if pestana_actual == 0 and (len(self.ix_rx) > 0 or self.modo_prueba.get()):
                self._frame_const += 1
                self._dibujar_constelacion()
                if self._frame_const % 2 == 0:
                    self._dibujar_ojo()
                self._actualizar_panel()
            elif pestana_actual == 2:
                self._frame_anl += 1
                if self._frame_anl % 4 == 0:
                    self._dibujar_metricas()
                    self._actualizar_panel()
            elif pestana_actual == 3:
                self._dibujar_formacion()
            elif pestana_actual == 4:
                self._dibujar_digitalizacion()

        except Exception as e:
            self.status.config(text="Error: " + str(e), fg=config.COLOR_ROJO)
        finally:
            self.root.after(50, self._loop_actualizacion)


if __name__ == "__main__":
    ruta = lanzar_splash()
    if ruta:
        root = tk.Tk()
        app = SimuladorUI(root, ruta)
        root.mainloop()