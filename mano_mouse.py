"""
MANO MOUSE v4 - controlla il mouse di Windows con la mano (telecinesi!)

Gesti:
  - Muovi la mano             -> muove il cursore
  - Avvicina POLLICE e INDICE -> MIRINO: il cursore rallenta per la precisione
  - Pizzica POLLICE+INDICE    -> click sinistro (tieni pizzicato = trascina)
  - Pizzica POLLICE+MEDIO     -> click destro
  - INDICE+MEDIO alzati (V)   -> scroll: muovi su/giu'
  - PUGNO chiuso per 1 sec    -> pausa / riprendi
  - Trascina una finestra e mollala in corsa -> la LANCI

Il programma vive nell'icona vicino all'orologio (clic destro = menu).
Scorciatoie ovunque:  Ctrl+Alt+M pausa/riprendi   Ctrl+Alt+W mostra/nascondi webcam
Tasti con la finestrella webcam selezionata:
  Q/ESC esci   P pausa   M modalita'   +/- sensibilita'   K calibra   E effetti   L luce   C webcam

Avvio:  pythonw mano_mouse.py [numero_webcam]
"""
import ctypes
import json
import math
import os
import queue
import socket
import sys
import threading
import time
from collections import deque
from ctypes import wintypes as wt

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

import effetti as fxmod
import gesti
import vassoio

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32


def messaggio(testo):
    user32.MessageBoxW(None, testo, "Mano Mouse", 0x40 | 0x40000)


# ---------------- una sola copia alla volta ----------------
kernel32.CreateMutexW.restype = ctypes.c_void_p
_mutex = kernel32.CreateMutexW(None, False, "ManoMouse_una_sola_copia")
if kernel32.GetLastError() == 183:
    messaggio("Mano Mouse e' gia' aperto!\nLo trovi nell'icona vicino all'orologio.")
    sys.exit(0)

# ---------------- cartelle ----------------
DATI = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))        # modello (anche da .exe)
CASA = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
FILE_IMP = os.path.join(CASA, "impostazioni.json")
SCRIPT = os.path.abspath(__file__)

# ---------------- impostazioni (salvate in impostazioni.json) ----------------
IMP = {
    "camera": 0,
    "modalita": "trackpad",        # "trackpad" o "assoluta"
    "sensibilita": 1.0,
    "zona": [0.18, 0.18, 0.82, 0.82],
    "luce_auto": True,
    "effetti": True,
    "mostra_webcam": True,
    "gesti_attivi": True,
    "gesti": {},
    "mano_principale": "destra",   # quella che muove il cursore quando ci sono due mani
    "modo_gioco": False,           # True = le mani vanno al gioco (niente mouse) sempre
    "gioco_auto": True,            # attiva da sola la modalita' gioco quando il gioco e' in primo piano
}

# ---------------- modalita' gioco: le mani vanno al gioco via UDP ----------------
PORTA_GIOCO = 47474
GIOCHI = ("Sovietic Extraction Zombie",)     # titoli delle finestre che attivano la modalita' gioco
udp_gioco = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    with open(FILE_IMP, encoding="utf-8") as f:
        IMP.update(json.load(f))
except Exception:
    pass
for _k, _v in gesti.PREDEFINITI.items():          # aggiunge i gesti nuovi senza toccare quelli scelti
    IMP["gesti"].setdefault(_k, dict(_v))
if len(sys.argv) > 1 and sys.argv[1].isdigit():
    IMP["camera"] = int(sys.argv[1])


def salva():
    try:
        with open(FILE_IMP, "w", encoding="utf-8") as f:
            json.dump(IMP, f, indent=2)
    except Exception:
        pass


# soglie gesti (distanza dita / grandezza mano)
PIZZICO_ON = 0.28
PIZZICO_OFF = 0.42
MIRINO = 0.65
BLOCCO_CLICK = 0.15
SCROLL_VEL = 2500
PUGNO_SEC = 1.0
LANCIO_MIN = 1200
ATTESA_DUE_MANI = 0.15   # con due mani in vista il click aspetta questo tempo (per capire se e' uno zoom)

# ---------------- mouse Windows ----------------
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    user32.SetProcessDPIAware()
SW, SH = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
VX, VY, VW, VH = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))   # tutti i monitor
LDOWN, LUP, RDOWN, RUP, WHEEL = 0x02, 0x04, 0x08, 0x10, 0x0800


def mouse(evento, dati=0):
    user32.mouse_event(evento, 0, 0, ctypes.c_int(dati), 0)


def pos_cursore():
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


# ---------------- comandi (da tastiera, icona, scorciatoie) ----------------
comandi = queue.Queue()


def scorciatoie():
    """Ctrl+Alt+M e Ctrl+Alt+W funzionano in qualsiasi programma."""
    mod = 0x0001 | 0x0002 | 0x4000      # ALT | CTRL | NOREPEAT
    if not user32.RegisterHotKey(None, 1, mod, ord("M")):
        return
    user32.RegisterHotKey(None, 2, mod, ord("W"))
    user32.RegisterHotKey(None, 3, mod, ord("G"))
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == 0x0312:   # WM_HOTKEY
            comandi.put({1: "pausa", 2: "webcam", 3: "gioco"}.get(msg.wParam, "pausa"))


threading.Thread(target=scorciatoie, daemon=True).start()


# ---------------- filtro One Euro (anti-tremolio senza ritardo) ----------------
class OneEuro:
    def __init__(self, min_cut=1.0, beta=15.0, d_cut=1.0):
        self.min_cut, self.beta, self.d_cut = min_cut, beta, d_cut
        self.reset()

    def reset(self):
        self.x = self.dx = self.t = None

    @staticmethod
    def _a(cut, dt):
        tau = 1.0 / (2 * math.pi * cut)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x, t):
        if self.t is None:
            self.x, self.dx, self.t = x, 0.0, t
            return x
        dt = max(t - self.t, 1e-3)
        dx = (x - self.x) / dt
        a_d = self._a(self.d_cut, dt)
        self.dx = a_d * dx + (1 - a_d) * self.dx
        a = self._a(self.min_cut + self.beta * abs(self.dx), dt)
        self.x = a * x + (1 - a) * self.x
        self.t = t
        return self.x


# ---------------- webcam letta in un thread (sempre l'ultimo fotogramma) ----------------
class Webcam:
    def __init__(self, i):
        self.cap, self.indice = self._apri(i)
        self.frame, self.nuovo, self.vivo = None, False, True
        self.lock = threading.Lock()
        threading.Thread(target=self._leggi, daemon=True).start()

    @staticmethod
    def _apri(i):
        for j in list(range(i, 5)) + list(range(0, i)):
            c = cv2.VideoCapture(j, cv2.CAP_DSHOW)
            c.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            c.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            c.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            if c.isOpened():
                for _ in range(10):
                    ok, f = c.read()
                    if ok and f is not None and f.size:
                        print("Uso la webcam", j)
                        return c, j
            c.release()
        messaggio("Nessuna webcam disponibile.\nChiudi le app che la stanno usando (Teams, Discord, OBS, NVIDIA Broadcast...) e riapri Mano Mouse.")
        os._exit(1)

    def _leggi(self):
        while self.vivo:
            ok, f = self.cap.read()
            if ok and f is not None and f.size:
                with self.lock:
                    self.frame, self.nuovo = f, True
            else:
                time.sleep(0.01)

    def prendi(self):
        with self.lock:
            if not self.nuovo:
                return None
            self.nuovo = False
            return self.frame

    def chiudi(self):
        self.vivo = False
        time.sleep(0.05)
        self.cap.release()


# ---------------- luce automatica ----------------
def schiarisci(frame):
    luce = float(frame.mean())
    if luce >= 95:
        return frame, False
    gamma = min(max(math.log(0.42) / math.log(max(luce, 5) / 255.0), 0.3), 1.0)
    lut = (np.power(np.arange(256) / 255.0, gamma) * 255).astype(np.uint8)
    return cv2.LUT(frame, lut), True


# ---------------- modello mano ----------------
rilevatore = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
    base_options=BaseOptions(model_asset_path=os.path.join(DATI, "hand_landmarker.task")),
    running_mode=vision.RunningMode.VIDEO,
    num_hands=2,
    min_hand_detection_confidence=0.55,
    min_hand_presence_confidence=0.5,
    min_tracking_confidence=0.5,
))

OSSA = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10), (10, 11),
        (11, 12), (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (17, 18), (18, 19), (19, 20), (0, 17)]


def dist(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def dito_alzato(p, punta, nocca):
    return dist(p[0], p[punta]) > dist(p[0], p[nocca]) * 1.15


def centro_palmo(p):
    return (p[0].x + p[5].x + p[17].x) / 3, (p[0].y + p[5].y + p[17].y) / 3


def scegli_principale(ris, palmo_prec):
    """Con due mani: quale muove il cursore. Prima la continuita' (quella che lo stava gia' muovendo),
    poi la mano scelta nelle impostazioni (destra/sinistra)."""
    mani = ris.hand_landmarks
    if len(mani) < 2:
        return 0
    if palmo_prec is not None:
        d = [math.hypot(centro_palmo(m)[0] - palmo_prec[0], centro_palmo(m)[1] - palmo_prec[1]) for m in mani[:2]]
        if abs(d[0] - d[1]) > 0.05:
            return 0 if d[0] < d[1] else 1
    voluta = "Right" if IMP["mano_principale"] == "destra" else "Left"
    try:
        etichette = [ris.handedness[i][0].category_name for i in range(2)]
        if etichette[0] != etichette[1] and voluta in etichette:
            return etichette.index(voluta)
    except (IndexError, AttributeError):
        pass
    xs = [centro_palmo(m)[0] for m in mani[:2]]     # immagine a specchio: la destra sta a destra
    return xs.index(max(xs)) if IMP["mano_principale"] == "destra" else xs.index(min(xs))


def titolo_in_primo_piano():
    h = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(h, buf, 256)
    return buf.value


def mano_chiusa(p):
    """Per il gioco: almeno 3 dita piegate = mano chiusa (prendi)."""
    piegate = sum(dist(p[0], p[t]) < dist(p[0], p[n]) * 1.12 for t, n in ((8, 6), (12, 10), (16, 14), (20, 18)))
    return piegate >= 3


def invia_al_gioco(ris):
    """Manda le mani al gioco: punti nell'immagine + punti in metri (world landmarks)."""
    pacchetto = []
    etichette = []
    for i in range(len(ris.hand_landmarks)):
        try:
            etichette.append("destra" if ris.handedness[i][0].category_name == "Right" else "sinistra")
        except (IndexError, AttributeError):
            etichette.append("destra")
    if len(etichette) == 2 and etichette[0] == etichette[1]:      # etichette uguali: decide la posizione
        xs = [centro_palmo(m)[0] for m in ris.hand_landmarks[:2]]
        etichette = ["destra", "sinistra"] if xs[0] > xs[1] else ["sinistra", "destra"]
    for i, p in enumerate(ris.hand_landmarks):
        if i >= len(ris.hand_world_landmarks):
            break
        mw = ris.hand_world_landmarks[i]
        mano = dist(p[0], p[9]) + 1e-6
        pacchetto.append({
            "lato": etichette[i],
            "img": [[round(q.x, 4), round(q.y, 4), round(q.z, 4)] for q in p],
            "mondo": [[round(q.x, 4), round(q.y, 4), round(q.z, 4)] for q in mw],
            "chiusa": mano_chiusa(p),
            "pizzico": dist(p[4], p[8]) / mano < PIZZICO_ON,
        })
    try:
        udp_gioco.sendto(json.dumps({"mani": pacchetto}).encode(), ("127.0.0.1", PORTA_GIOCO))
    except OSError:
        pass


def zoom_tacca(verso):
    """Un 'click' di zoom: Ctrl + rotellina."""
    user32.keybd_event(0x11, 0, 0, 0)
    mouse(WHEEL, 120 * verso)
    user32.keybd_event(0x11, 0, 2, 0)


# ---------------- finestrella webcam ----------------
FIN = "Mano Mouse"
finestra_aperta = False


def apri_finestra():
    global finestra_aperta
    if not finestra_aperta:
        cv2.namedWindow(FIN, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(FIN, 400, 300)
        cv2.setWindowProperty(FIN, cv2.WND_PROP_TOPMOST, 1)
        finestra_aperta = True


def chiudi_finestra():
    global finestra_aperta
    if finestra_aperta:
        try:
            cv2.destroyWindow(FIN)
            cv2.waitKey(1)
        except cv2.error:
            pass
        finestra_aperta = False


# ---------------- avvio ----------------
cam = Webcam(IMP["camera"])
IMP["camera"] = cam.indice

filtro_x, filtro_y = OneEuro(), OneEuro()
cx, cy = map(float, pos_cursore())
ultimo_set = (int(cx), int(cy))
prec = None
sinistro = destro = False
blocco_fino = 0.0
pausa = False
pausa_mostrata = False
pugno_da = None
scroll_y = None
scroll_acc = 0.0
calib_fino = 0.0
calib = None
t0 = time.time()
ultimo_ts = -1
fps, t_fps = 0.0, time.time()
storia = deque()
presa = None
esci = False
palmo_princ = None          # dov'era la mano principale (per non scambiarla con l'altra)
zoom_on = False
zoom_rif = None
zoom_acc = ang_acc = 0.0
zoom_fx = None
click_attesa = None
aspetta_rilascio = False
gioco_attivo = False
gioco_visto = False
t_titolo = 0.0

fx = fxmod.Effetti()
fx.visibili = IMP["effetti"]
ric = gesti.Riconoscitore()
messaggio_gesto = ("", 0.0)     # testo mostrato nella finestrella webcam


def fai_gesto(nome, ora):
    global messaggio_gesto
    conf = IMP["gesti"].get(nome, {})
    if conf.get("azione", "Nessuna") == "Nessuna":
        return
    gesti.esegui(conf)
    testo = gesti.etichetta(conf)
    fx.evento("testo", cx, cy, testo)
    messaggio_gesto = (testo, ora)
icona = vassoio.Vassoio(comandi, lambda: dict(IMP, pausa=pausa), SCRIPT)
icona.avvisa("Attivo! Ctrl+Alt+M = pausa, Ctrl+Alt+W = webcam.\nClic destro sull'icona per le opzioni.")


def velocita_cursore(ora):
    vecchi = [s for s in storia if ora - s[0] <= 0.12]
    if len(vecchi) < 2:
        return 0.0, 0.0
    (ta, xa, ya), (tb, xb, yb) = vecchi[0], vecchi[-1]
    dt = max(tb - ta, 1e-3)
    return (xb - xa) / dt, (yb - ya) / dt


def rilascia_tutto():
    global sinistro, destro
    if sinistro:
        mouse(LUP); sinistro = False
    if destro:
        mouse(RUP); destro = False


def esegui(c, ora):
    """Esegue un comando arrivato da tastiera, icona o scorciatoia."""
    global pausa, prec, calib_fino, calib, cam, esci
    if isinstance(c, tuple) and c[0] == "gesti_salva":
        IMP["gesti"], IMP["gesti_attivi"] = c[1], c[2]
        salva()
    elif c == "gesti_ui":
        gesti.apri_impostazioni(IMP["gesti"], IMP["gesti_attivi"],
                                lambda nuovi, attivi: comandi.put(("gesti_salva", nuovi, attivi)))
    elif c == "gioco":
        IMP["modo_gioco"] = not IMP["modo_gioco"]; salva()
        icona.avvisa("Modalita' gioco SEMPRE attiva" if IMP["modo_gioco"] else "Modalita' gioco: solo quando il gioco e' in primo piano"
                     if IMP["gioco_auto"] else "Modalita' gioco spenta")
    elif c == "gioco_auto":
        IMP["gioco_auto"] = not IMP["gioco_auto"]; salva()
    elif c in ("mano_destra", "mano_sinistra"):
        IMP["mano_principale"] = c.split("_")[1]; salva()
    elif c == "gesti_on":
        IMP["gesti_attivi"] = not IMP["gesti_attivi"]; salva()
    elif c == "esci":
        esci = True
    elif c == "pausa":
        pausa = not pausa
        rilascia_tutto()
    elif c == "webcam":
        IMP["mostra_webcam"] = not IMP["mostra_webcam"]; salva()
    elif c in ("trackpad", "assoluta", "modo"):
        IMP["modalita"] = c if c != "modo" else ("assoluta" if IMP["modalita"] == "trackpad" else "trackpad")
        prec = None; salva()
    elif c == "sens+":
        IMP["sensibilita"] = round(min(IMP["sensibilita"] + 0.1, 3.0), 1); salva()
    elif c == "sens-":
        IMP["sensibilita"] = round(max(IMP["sensibilita"] - 0.1, 0.3), 1); salva()
    elif c == "calibra":
        calib_fino, calib = ora + 4, None
        if not IMP["mostra_webcam"]:
            icona.avvisa("Calibrazione: muovi la mano nella zona comoda per 4 secondi")
    elif c == "effetti":
        IMP["effetti"] = fx.visibili = not IMP["effetti"]; salva()
    elif c == "luce":
        IMP["luce_auto"] = not IMP["luce_auto"]; salva()
    elif c == "cam":
        cam.chiudi()
        cam = Webcam((cam.indice + 1) % 5)
        IMP["camera"] = cam.indice; salva()
        icona.avvisa("Webcam %d" % cam.indice)
    icona.aggiorna(not pausa)


TASTI = {ord("q"): "esci", 27: "esci", ord("p"): "pausa", ord("m"): "modo", ord("+"): "sens+", ord("="): "sens+",
         ord("-"): "sens-", ord("k"): "calibra", ord("e"): "effetti", ord("l"): "luce", ord("c"): "cam",
         ord("g"): "gesti_ui"}

# ---------------- ciclo principale ----------------
while not esci:
    ora = time.time()
    while not comandi.empty():
        esegui(comandi.get(), ora)
    if esci:
        break
    if pausa != pausa_mostrata:
        icona.aggiorna(not pausa)
        pausa_mostrata = pausa

    if IMP["mostra_webcam"]:
        apri_finestra()
    else:
        chiudi_finestra()

    frame = cam.prendi()
    if frame is None:
        if finestra_aperta:
            t = cv2.waitKey(1) & 0xFF
            if t in TASTI:
                comandi.put(TASTI[t])
        else:
            time.sleep(0.004)
        continue

    fps = 0.9 * fps + 0.1 / max(ora - t_fps, 1e-3)
    t_fps = ora
    frame = cv2.flip(frame, 1)
    luce_on = False
    if IMP["luce_auto"]:
        frame, luce_on = schiarisci(frame)
    h, w = frame.shape[:2]
    ts = max(int((ora - t0) * 1000), ultimo_ts + 1)
    ultimo_ts = ts
    ris = rilevatore.detect_for_video(
        mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)), ts)

    # se hai mosso il mouse vero, riparti da li'
    reale = pos_cursore()
    if abs(reale[0] - ultimo_set[0]) > 3 or abs(reale[1] - ultimo_set[1]) > 3:
        cx, cy = float(reale[0]), float(reale[1])
        ultimo_set = reale

    stato, colore = ("PAUSA (pugno 1s o Ctrl+Alt+M)", (0, 0, 255)) if pausa else ("nessuna mano", (150, 150, 150))
    if finestra_aperta and (IMP["modalita"] == "assoluta" or ora < calib_fino):
        z = IMP["zona"]
        cv2.rectangle(frame, (int(z[0] * w), int(z[1] * h)), (int(z[2] * w), int(z[3] * h)), (90, 90, 90), 1)

    # --- modalita' gioco: il gioco e' in primo piano (o attivata a mano) -> mani al gioco, niente mouse ---
    if ora - t_titolo > 0.5:
        t_titolo = ora
        gioco_visto = any(g in titolo_in_primo_piano() for g in GIOCHI)
    era_gioco = gioco_attivo
    gioco_attivo = (IMP["modo_gioco"] or (IMP["gioco_auto"] and gioco_visto)) and not pausa
    if gioco_attivo != era_gioco:
        rilascia_tutto()
        icona.aggiorna(not pausa)
        if not finestra_aperta:
            icona.avvisa("Modalita' gioco ATTIVA: le mani vanno al gioco" if gioco_attivo else "Modalita' gioco spenta: controlli di nuovo il mouse")
    if gioco_attivo:
        if ris.hand_landmarks:
            invia_al_gioco(ris)
        stato, colore = "MODALITA' GIOCO: %d mani al gioco" % len(ris.hand_landmarks), (255, 120, 60)
        if finestra_aperta:
            for mano_g in ris.hand_landmarks:
                for a, b in OSSA:
                    cv2.line(frame, (int(mano_g[a].x * w), int(mano_g[a].y * h)), (int(mano_g[b].x * w), int(mano_g[b].y * h)),
                             (60, 120, 255) if not mano_chiusa(mano_g) else (255, 80, 200), 2)

    if ris.hand_landmarks and not gioco_attivo:
        i_princ = scegli_principale(ris, palmo_princ)
        p = ris.hand_landmarks[i_princ]
        altra = ris.hand_landmarks[1 - i_princ] if len(ris.hand_landmarks) > 1 else None
        palmo_princ = centro_palmo(p)
        if finestra_aperta:
            for mano_disegno, col_ossa in ((p, (0, 200, 0)), (altra, (255, 150, 0))):
                if mano_disegno is not None:
                    for a, b in OSSA:
                        cv2.line(frame, (int(mano_disegno[a].x * w), int(mano_disegno[a].y * h)),
                                 (int(mano_disegno[b].x * w), int(mano_disegno[b].y * h)), col_ossa, 2)

        mano = dist(p[0], p[9]) + 1e-6
        d_ind = dist(p[4], p[8]) / mano
        d_med = dist(p[4], p[12]) / mano
        su = [dito_alzato(p, t, n) for t, n in ((8, 6), (12, 10), (16, 14), (20, 18))]
        px, py = centro_palmo(p)
        sx, sy = filtro_x(px, ora), filtro_y(py, ora)

        # --- calibrazione ---
        if ora < calib_fino:
            calib = [min(calib[0], px), min(calib[1], py), max(calib[2], px), max(calib[3], py)] if calib else [px, py, px, py]
            stato, colore = "CALIBRA: muovi la mano ovunque %.0f" % (calib_fino - ora), (0, 255, 255)
            prec = None
        elif calib:
            if calib[2] - calib[0] > 0.1 and calib[3] - calib[1] > 0.1:
                m = 0.03
                IMP["zona"] = [max(calib[0] + m, 0), max(calib[1] + m, 0), min(calib[2] - m, 1), min(calib[3] - m, 1)]
                salva()
                if not finestra_aperta:
                    icona.avvisa("Calibrazione salvata")
            calib = None

        # --- pugno = pausa (ma non se e' "pollice su/giu'") ---
        if (not any(su) and d_ind > PIZZICO_ON and d_med > PIZZICO_ON
                and gesti.posa(p, su) not in ("pollice_su", "pollice_giu")):
            if pugno_da is None:
                pugno_da = ora
            elif ora - pugno_da > PUGNO_SEC:
                pausa = not pausa
                pugno_da = float("inf")
                rilascia_tutto()
        else:
            pugno_da = None

        # --- DUE MANI: pizzica con entrambe -> zoom (allarga/stringi) e rotazione ---
        if altra is not None and not pausa and ora >= calib_fino:
            d_altra = dist(altra[4], altra[8]) / (dist(altra[0], altra[9]) + 1e-6)
            if not zoom_on and not sinistro and d_ind < PIZZICO_ON and d_altra < PIZZICO_ON:
                zoom_on, zoom_rif, zoom_acc, ang_acc, click_attesa = True, None, 0.0, 0.0, None
                fx.evento("click", cx, cy)
            elif zoom_on and (d_ind > PIZZICO_OFF or d_altra > PIZZICO_OFF):
                zoom_on, aspetta_rilascio, prec = False, True, None
        elif zoom_on:
            zoom_on, aspetta_rilascio, prec = False, True, None

        posa_g = gesti.posa(p, su) if (IMP["gesti_attivi"] and not sinistro and not destro and not zoom_on) else None
        scattato, progresso = ric.tieni(posa_g if not pausa else None, ora)
        if zoom_on:
            ax, ay = (p[4].x + p[8].x) / 2, (p[4].y + p[8].y) / 2
            bx, by = (altra[4].x + altra[8].x) / 2, (altra[4].y + altra[8].y) / 2
            d_mani = max(math.hypot(bx - ax, by - ay), 1e-3)
            ang = math.atan2(by - ay, bx - ax)
            if zoom_rif is not None:
                zoom_acc += math.log(d_mani / zoom_rif[0])
                da = (ang - zoom_rif[1] + math.pi) % (2 * math.pi) - math.pi
                ang_acc += da
                passo = math.log(1.12)
                while zoom_acc > passo:
                    zoom_tacca(+1); zoom_acc -= passo
                while zoom_acc < -passo:
                    zoom_tacca(-1); zoom_acc += passo
                if ang_acc > math.radians(40):
                    fai_gesto("ruota_destra", ora); ang_acc = 0.0
                elif ang_acc < -math.radians(40):
                    fai_gesto("ruota_sinistra", ora); ang_acc = 0.0
            zoom_rif = (d_mani, ang)
            prec = None
            zoom_fx = (d_mani * SW * 0.5, ang)
            stato, colore = "ZOOM / RUOTA  (allarga, stringi, gira)", (255, 255, 120)
            if finestra_aperta:
                cv2.line(frame, (int(ax * w), int(ay * h)), (int(bx * w), int(by * h)), (255, 255, 120), 2)
        elif not pausa and ora >= calib_fino and posa_g:
            # --- gesto personalizzato: cursore fermo mentre tieni la posa ---
            prec = None
            scroll_y = None
            ric.reset_swipe()
            nome_azione = gesti.etichetta(IMP["gesti"].get(posa_g, {}))
            stato, colore = "%s -> %s" % (gesti.NOMI_GESTI[posa_g], nome_azione), (255, 120, 255)
            if scattato:
                fai_gesto(scattato, ora)
            elif finestra_aperta:
                cv2.rectangle(frame, (10, 66), (10 + int(200 * progresso), 74), (255, 120, 255), -1)
        elif not pausa and ora >= calib_fino:
            scroll = su[0] and su[1] and not su[2] and not su[3] and d_ind > PIZZICO_OFF
            if not scroll:
                ric.reset_swipe()
            elif IMP["gesti_attivi"]:
                sw = ric.swipe(sx, sy, ora)
                if sw:
                    fai_gesto(sw, ora)
            if scroll:
                stato, colore = "SCROLL", (255, 200, 0)
                if scroll_y is not None:
                    scroll_acc += (scroll_y - sy) * SCROLL_VEL * IMP["sensibilita"]
                    if abs(scroll_acc) >= 20:
                        mouse(WHEEL, int(scroll_acc))
                        scroll_acc = 0.0
                scroll_y = sy
                prec = (sx, sy)
            else:
                scroll_y = None
                mirino = d_ind < MIRINO and not sinistro
                fermo = ora < blocco_fino

                if IMP["modalita"] == "trackpad":
                    if prec is not None and not fermo:
                        dx, dy = sx - prec[0], sy - prec[1]
                        dt = 1.0 / max(fps, 10)
                        vel = math.hypot(dx, dy) / dt
                        acc = 0.8 + 3.2 * min(max((vel - 0.08) / 0.9, 0), 1) ** 1.5
                        g = acc * IMP["sensibilita"] * (0.3 if mirino else 1.0)
                        cx += dx * SW * g
                        cy += dy * SW * g
                    prec = (sx, sy)
                else:
                    z = IMP["zona"]
                    tx = min(max((sx - z[0]) / (z[2] - z[0]), 0), 1) * (SW - 1)
                    ty = min(max((sy - z[1]) / (z[3] - z[1]), 0), 1) * (SH - 1)
                    if not fermo:
                        k = 0.25 if mirino else 1.0
                        cx += (tx - cx) * k
                        cy += (ty - cy) * k

                cx = min(max(cx, VX), VX + VW - 1)
                cy = min(max(cy, VY), VY + VH - 1)
                if (int(cx), int(cy)) != ultimo_set:
                    user32.SetCursorPos(int(cx), int(cy))
                    ultimo_set = (int(cx), int(cy))
                storia.append((ora, cx, cy))
                while storia and ora - storia[0][0] > 0.3:
                    storia.popleft()
                stato, colore = ("MIRINO", (0, 200, 255)) if mirino else ("muovi", (0, 255, 0))

                # click sinistro / trascina / lancio
                if d_ind > PIZZICO_OFF:
                    aspetta_rilascio = False
                if d_ind >= PIZZICO_ON:
                    click_attesa = None
                # con due mani in vista il click aspetta un attimo: magari stai per fare lo zoom
                pronto = False
                if not sinistro and d_ind < PIZZICO_ON and not aspetta_rilascio:
                    if altra is None:
                        pronto = True
                    else:
                        click_attesa = click_attesa or ora
                        pronto = ora - click_attesa > ATTESA_DUE_MANI
                if pronto:
                    click_attesa = None
                    mouse(LDOWN); sinistro = True; blocco_fino = ora + BLOCCO_CLICK
                    fx.evento("click", cx, cy)
                    h_sotto = fxmod.finestra_sotto(cx, cy)
                    if h_sotto:
                        fx.ferma_lancio(h_sotto)
                        presa = (h_sotto, fxmod.rett(h_sotto))
                    else:
                        presa = None
                elif sinistro and d_ind > PIZZICO_OFF:
                    vx, vy = velocita_cursore(ora)
                    mouse(LUP); sinistro = False; blocco_fino = ora + BLOCCO_CLICK
                    if presa and math.hypot(vx, vy) > LANCIO_MIN:
                        r0, r1 = presa[1], fxmod.rett(presa[0])
                        if abs(r1[0] - r0[0]) + abs(r1[1] - r0[1]) > 20 and (r1[2] - r1[0]) == (r0[2] - r0[0]):
                            fx.lancia(presa[0], vx * 1.2, vy * 1.2)
                    presa = None
                # click destro
                if not destro and not sinistro and d_med < PIZZICO_ON and d_ind >= PIZZICO_ON:
                    mouse(RDOWN); destro = True; blocco_fino = ora + BLOCCO_CLICK
                    fx.evento("destro", cx, cy)
                elif destro and d_med > PIZZICO_OFF:
                    mouse(RUP); destro = False
                if sinistro:
                    stato, colore = "CLICK / TRASCINA", (0, 0, 255)
                elif destro:
                    stato, colore = "CLICK DESTRO", (255, 0, 255)

            if finestra_aperta:
                cv2.circle(frame, (int(px * w), int(py * h)), 8, colore, -1)
        elif pausa:
            prec = None
        if pugno_da is not None and pugno_da != float("inf"):
            stato = "pugno... %.1f" % max(PUGNO_SEC - (ora - pugno_da), 0)
    else:
        prec = None
        pugno_da = None
        scroll_y = None
        zoom_on = False
        palmo_princ = None
        filtro_x.reset(); filtro_y.reset()

    if pausa or not ris.hand_landmarks or gioco_attivo:
        rilascia_tutto()
        presa = None
        storia.clear()

    # effetti telecinesi
    attivo = bool(ris.hand_landmarks) and not pausa and ora >= calib_fino and not gioco_attivo
    modo = ("zoom" if zoom_on else "drag" if sinistro else "destro" if destro else "scroll" if stato == "SCROLL"
            else "mirino" if stato == "MIRINO" else "muovi")
    fx.aggiorna(cx, cy, attivo, modo, zoom_fx if zoom_on else None)

    # ---------------- finestrella ----------------
    if finestra_aperta:
        cv2.putText(frame, stato, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.85, colore, 2)
        info = "%s  sens %.1f  %d fps%s" % (IMP["modalita"].upper(), IMP["sensibilita"], fps, "  LUCE+" if luce_on else "")
        cv2.putText(frame, info, (10, 58), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        if ora - messaggio_gesto[1] < 1.5:
            cv2.putText(frame, messaggio_gesto[0], (10, 100), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 120, 255), 2)
        cv2.putText(frame, "Ctrl+Alt+W nascondi   menu: icona vicino all'orologio", (10, h - 12),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
        cv2.imshow(FIN, frame)
        t = cv2.waitKey(1) & 0xFF
        if t in TASTI:
            comandi.put(TASTI[t])
        # chiudere la finestrella con la X la nasconde soltanto: il programma resta nell'icona
        try:
            if cv2.getWindowProperty(FIN, cv2.WND_PROP_VISIBLE) < 1:
                finestra_aperta = False
                IMP["mostra_webcam"] = False; salva()
                icona.avvisa("Continuo a funzionare qui. Ctrl+Alt+W per rivedere la webcam, clic destro per uscire.")
        except cv2.error:
            finestra_aperta = False

rilascia_tutto()
fx.chiudi()
icona.chiudi()
cam.chiudi()
chiudi_finestra()
os._exit(0)
