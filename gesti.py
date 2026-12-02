"""
Gesti personalizzabili di Mano Mouse.
 - riconosce pose della mano (pollice su/giu', corna, tre dita, telefono) e scatti col segno V
 - esegue l'azione scelta (tasti multimediali, scorciatoie, apri programma/sito...)
 - finestra impostazioni (tkinter) per scegliere cosa fa ogni gesto
"""
import ctypes
import math
import os
import threading
import time
from collections import deque

user32 = ctypes.windll.user32

TENERE = 0.5          # secondi da tenere la posa
SWIPE_DIST = 0.16     # spostamento orizzontale (frazione immagine) per uno scatto
SWIPE_TEMPO = 0.3

GESTI = [
    ("pollice_su", "Pollice in su"),
    ("pollice_giu", "Pollice in giu'"),
    ("corna", "Corna (indice + mignolo)"),
    ("tre_dita", "Tre dita (indice, medio, anulare)"),
    ("shaka", "Telefono (pollice + mignolo)"),
    ("swipe_sinistra", "Segno V + scatto a sinistra"),
    ("swipe_destra", "Segno V + scatto a destra"),
    ("ruota_destra", "Due mani: ruota in senso orario"),
    ("ruota_sinistra", "Due mani: ruota in senso antiorario"),
]
NOMI_GESTI = dict(GESTI)

PREDEFINITI = {
    "pollice_su": {"azione": "Play/Pausa musica", "extra": ""},
    "pollice_giu": {"azione": "Muto", "extra": ""},
    "corna": {"azione": "Traccia successiva", "extra": ""},
    "tre_dita": {"azione": "Vista attivita' (Win+Tab)", "extra": ""},
    "shaka": {"azione": "Screenshot (Win+Shift+S)", "extra": ""},
    "swipe_sinistra": {"azione": "Indietro (browser)", "extra": ""},
    "swipe_destra": {"azione": "Avanti (browser)", "extra": ""},
    "ruota_destra": {"azione": "Nessuna", "extra": ""},
    "ruota_sinistra": {"azione": "Nessuna", "extra": ""},
}

# ---------------- tastiera ----------------
VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "enter": 0x0D, "invio": 0x0D, "esc": 0x1B,
      "space": 0x20, "spazio": 0x20, "tab": 0x09, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
      "sinistra": 0x25, "su": 0x26, "destra": 0x27, "giu": 0x28, "delete": 0x2E, "canc": 0x2E,
      "backspace": 0x08, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
      "playpause": 0xB3, "next": 0xB0, "prev": 0xB1, "volup": 0xAF, "voldown": 0xAE, "mute": 0xAD,
      "back": 0xA6, "forward": 0xA7}
VK.update({"f%d" % i: 0x6F + i for i in range(1, 13)})
ESTESI = {0x25, 0x26, 0x27, 0x28, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x5B, 0xB3, 0xB0, 0xB1, 0xAF, 0xAE, 0xAD, 0xA6, 0xA7}


def premi(*tasti):
    """premi('ctrl','c') -> tiene premuti i tasti in ordine e li rilascia al contrario."""
    codici = []
    for t in tasti:
        t = t.strip().lower()
        if t in VK:
            codici.append(VK[t])
        elif len(t) == 1:
            codici.append(ord(t.upper()))
    for c in codici:
        user32.keybd_event(c, 0, 1 if c in ESTESI else 0, 0)
    time.sleep(0.03)
    for c in reversed(codici):
        user32.keybd_event(c, 0, (1 if c in ESTESI else 0) | 2, 0)


def _apri(extra):
    if extra.strip():
        try:
            os.startfile(extra.strip())
        except OSError:
            pass


AZIONI = {
    "Nessuna": lambda e: None,
    "Play/Pausa musica": lambda e: premi("playpause"),
    "Traccia successiva": lambda e: premi("next"),
    "Traccia precedente": lambda e: premi("prev"),
    "Volume su": lambda e: [premi("volup") for _ in range(3)],
    "Volume giu'": lambda e: [premi("voldown") for _ in range(3)],
    "Muto": lambda e: premi("mute"),
    "Cambia finestra (Alt+Tab)": lambda e: premi("alt", "tab"),
    "Mostra desktop (Win+D)": lambda e: premi("win", "d"),
    "Vista attivita' (Win+Tab)": lambda e: premi("win", "tab"),
    "Screenshot (Win+Shift+S)": lambda e: premi("win", "shift", "s"),
    "Indietro (browser)": lambda e: premi("back"),
    "Avanti (browser)": lambda e: premi("forward"),
    "Nuova scheda (Ctrl+T)": lambda e: premi("ctrl", "t"),
    "Chiudi scheda (Ctrl+W)": lambda e: premi("ctrl", "w"),
    "Copia (Ctrl+C)": lambda e: premi("ctrl", "c"),
    "Incolla (Ctrl+V)": lambda e: premi("ctrl", "v"),
    "Annulla (Ctrl+Z)": lambda e: premi("ctrl", "z"),
    "Invio": lambda e: premi("enter"),
    "Esc": lambda e: premi("esc"),
    "Spazio": lambda e: premi("space"),
    "Scorciatoia personalizzata...": lambda e: premi(*e.split("+")) if e.strip() else None,
    "Apri programma o sito...": _apri,
}
CON_EXTRA = {"Scorciatoia personalizzata...": "es. ctrl+shift+t   oppure   alt+f4",
             "Apri programma o sito...": "es. https://youtube.com   oppure   C:\\...\\programma.exe"}


def esegui(conf):
    f = AZIONI.get(conf.get("azione", "Nessuna"))
    if f:
        threading.Thread(target=f, args=(conf.get("extra", ""),), daemon=True).start()


def etichetta(conf):
    a = conf.get("azione", "")
    if a in CON_EXTRA and conf.get("extra"):
        return conf["extra"]
    return a


# ---------------- riconoscimento ----------------
def _d(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def pollice_fuori(p):
    """Pollice aperto di lato (lontano dalla base dell'indice e non piegato sulle dita)."""
    mano = _d(p[0], p[9]) + 1e-6
    return _d(p[4], p[5]) / mano > 0.6 and _d(p[4], p[9]) > _d(p[3], p[9])


def posa(p, su):
    """Restituisce il nome della posa o None. su = [indice, medio, anulare, mignolo] alzati."""
    mano = _d(p[0], p[9]) + 1e-6
    ind, med, anu, mig = su
    fuori = pollice_fuori(p)
    if not any(su):
        altre = [p[i].y for i in range(5, 21)]
        # pollice su: la punta sta sopra a TUTTE le nocche, ed e' dritto verso l'alto
        if p[4].y < min(altre) - 0.25 * mano and p[4].y < p[3].y < p[2].y:
            return "pollice_su"
        # pollice giu': la punta sta sotto a tutte le nocche
        if p[4].y > max(altre) + 0.25 * mano and p[4].y > p[3].y > p[2].y:
            return "pollice_giu"
    if ind and mig and not med and not anu:
        return "corna"
    if ind and med and anu and not mig:
        return "tre_dita"
    if mig and fuori and not ind and not med and not anu:
        return "shaka"
    return None


class Riconoscitore:
    def __init__(self):
        self.attuale, self.da, self.usata = None, 0.0, False
        self.scia = deque()
        self.ultimo_swipe = -1e9

    def tieni(self, nome, ora):
        """Chiamala ogni fotogramma con la posa vista. Ritorna (scattato, progresso 0..1)."""
        if nome != self.attuale:
            self.attuale, self.da, self.usata = nome, ora, False
        if nome is None or self.usata:
            return None, 0.0
        prog = min((ora - self.da) / TENERE, 1.0)
        if prog >= 1.0:
            self.usata = True          # una volta sola finche' non cambi posa
            return nome, 1.0
        return None, prog

    def swipe(self, x, y, ora):
        """Chiamala mentre la mano fa il segno V. Ritorna 'swipe_sinistra'/'swipe_destra'/None."""
        self.scia.append((ora, x, y))
        while self.scia and ora - self.scia[0][0] > SWIPE_TEMPO:
            self.scia.popleft()
        if ora - self.ultimo_swipe < 0.7 or len(self.scia) < 3:
            return None
        dx = self.scia[-1][1] - self.scia[0][1]
        dy = self.scia[-1][2] - self.scia[0][2]
        if abs(dx) > SWIPE_DIST and abs(dx) > 2 * abs(dy):
            self.ultimo_swipe = ora
            self.scia.clear()
            return "swipe_destra" if dx > 0 else "swipe_sinistra"
        return None

    def reset_swipe(self):
        self.scia.clear()


# ---------------- finestra impostazioni ----------------
_aperta = False


def apri_impostazioni(attuali, attivi, al_salva):
    """Apre la finestra in un thread suo. al_salva(nuovi_gesti, attivi) viene chiamata su 'Salva'."""
    global _aperta
    if _aperta:
        return
    _aperta = True
    threading.Thread(target=_finestra, args=(dict(attuali), attivi, al_salva), daemon=True).start()


def _finestra(attuali, attivi, al_salva):
    global _aperta
    try:
        import tkinter as tk
        from tkinter import ttk
        r = tk.Tk()
        r.title("Mano Mouse - Gesti")
        r.attributes("-topmost", True)
        r.configure(padx=16, pady=12)
        st = ttk.Style(r)
        try:
            st.theme_use("vista")
        except tk.TclError:
            pass
        ttk.Label(r, text="Gesti personalizzati", font=("Segoe UI", 14, "bold")).grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(r, text="Le pose si attivano tenendole ferme mezzo secondo. Lo scatto si fa col segno V (quello dello scroll).\n"
                          "Due mani: pizzica con entrambe e allarga/stringi = zoom; gira come un volante = 'ruota' (es. Ctrl+R in Foto).",
                  foreground="#666").grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))
        var_attivi = tk.BooleanVar(value=attivi)
        ttk.Checkbutton(r, text="Gesti attivi", variable=var_attivi).grid(row=2, column=0, sticky="w", pady=(0, 8))
        ttk.Label(r, text="Gesto", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w")
        ttk.Label(r, text="Azione", font=("Segoe UI", 9, "bold")).grid(row=3, column=1, sticky="w")
        ttk.Label(r, text="Scorciatoia / programma / sito", font=("Segoe UI", 9, "bold")).grid(row=3, column=2, sticky="w")
        righe = {}
        for i, (chiave, nome) in enumerate(GESTI):
            conf = attuali.get(chiave, PREDEFINITI[chiave])
            ttk.Label(r, text=nome).grid(row=4 + i, column=0, sticky="w", padx=(0, 12), pady=3)
            va = tk.StringVar(value=conf.get("azione", "Nessuna"))
            ve = tk.StringVar(value=conf.get("extra", ""))
            cb = ttk.Combobox(r, textvariable=va, values=list(AZIONI), state="readonly", width=30)
            cb.grid(row=4 + i, column=1, sticky="w", padx=(0, 12))
            en = ttk.Entry(r, textvariable=ve, width=38)
            en.grid(row=4 + i, column=2, sticky="w")

            def aggiorna_extra(_=None, va=va, en=en):
                en.configure(state="normal" if va.get() in CON_EXTRA else "disabled")
            cb.bind("<<ComboboxSelected>>", aggiorna_extra)
            aggiorna_extra()
            righe[chiave] = (va, ve)
        ttk.Label(r, text="Esempi: scorciatoia  ctrl+shift+t   |   sito  https://youtube.com   |   programma  C:\\Windows\\notepad.exe",
                  foreground="#666").grid(row=4 + len(GESTI), column=0, columnspan=3, sticky="w", pady=(10, 0))
        bott = ttk.Frame(r)
        bott.grid(row=5 + len(GESTI), column=0, columnspan=3, sticky="e", pady=(12, 0))

        def salva():
            al_salva({k: {"azione": va.get(), "extra": ve.get().strip()} for k, (va, ve) in righe.items()}, var_attivi.get())
            r.destroy()

        def predefiniti():
            for k, (va, ve) in righe.items():
                va.set(PREDEFINITI[k]["azione"]); ve.set("")
            for w in r.grid_slaves():
                if isinstance(w, ttk.Combobox):
                    w.event_generate("<<ComboboxSelected>>")

        ttk.Button(bott, text="Predefiniti", command=predefiniti).pack(side="left", padx=4)
        ttk.Button(bott, text="Annulla", command=r.destroy).pack(side="left", padx=4)
        ttk.Button(bott, text="Salva", command=salva).pack(side="left", padx=4)
        r.mainloop()
    finally:
        _aperta = False
