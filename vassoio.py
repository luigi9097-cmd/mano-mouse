"""
Icona di Mano Mouse vicino all'orologio (area di notifica) + avvio automatico con Windows.
Il menu non tocca direttamente il programma: manda dei "comandi" in una coda
che il ciclo principale esegue (cosi' non ci sono problemi tra thread).
"""
import os
import sys
import threading
import winreg

import pystray
from PIL import Image, ImageDraw, ImageFilter

CHIAVE_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
NOME = "ManoMouse"


# ---------------- avvio con Windows ----------------
def comando_avvio(script):
    if getattr(sys, "frozen", False):
        return '"%s"' % sys.executable
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return '"%s" "%s"' % (pyw if os.path.exists(pyw) else sys.executable, os.path.abspath(script))


def avvio_attivo():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHIAVE_RUN) as k:
            winreg.QueryValueEx(k, NOME)
            return True
    except OSError:
        return False


def imposta_avvio(acceso, script):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHIAVE_RUN, 0, winreg.KEY_SET_VALUE) as k:
        if acceso:
            winreg.SetValueEx(k, NOME, 0, winreg.REG_SZ, comando_avvio(script))
        else:
            try:
                winreg.DeleteValue(k, NOME)
            except OSError:
                pass


# ---------------- icona ----------------
def disegna_icona(attiva):
    s = 64
    col = (190, 70, 255) if attiva else (130, 130, 130)
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    alone = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(alone).ellipse((4, 4, 60, 60), fill=col + (170,))
    img.alpha_composite(alone.filter(ImageFilter.GaussianBlur(5)))
    d = ImageDraw.Draw(img)
    d.ellipse((14, 14, 50, 50), fill=col + (255,))
    d.ellipse((25, 25, 39, 39), fill=(255, 255, 255, 255))
    return img


class Vassoio:
    def __init__(self, coda, stato, script):
        """coda: queue dei comandi; stato(): dict con le impostazioni + 'pausa'."""
        self.coda, self.stato, self.script = coda, stato, script
        I, M = pystray.MenuItem, pystray.Menu
        cmd = lambda c: (lambda icon, item: coda.put(c))
        menu = M(
            I(lambda i: "Riprendi" if stato()["pausa"] else "Pausa   (Ctrl+Alt+M)", cmd("pausa"), default=True),
            I("Mostra webcam   (Ctrl+Alt+W)", cmd("webcam"), checked=lambda i: stato()["mostra_webcam"]),
            I("Effetti telecinesi", cmd("effetti"), checked=lambda i: stato()["effetti"]),
            I("Modalita' gioco (mani nel gioco)", M(
                I("Sempre attiva   (Ctrl+Alt+G)", cmd("gioco"), checked=lambda i: stato()["modo_gioco"]),
                I("Automatica quando il gioco e' aperto", cmd("gioco_auto"), checked=lambda i: stato()["gioco_auto"]),
            )),
            I("Gesti attivi", cmd("gesti_on"), checked=lambda i: stato()["gesti_attivi"]),
            I("Personalizza gesti...", cmd("gesti_ui")),
            I("Modalita'", M(
                I("Trackpad", cmd("trackpad"), checked=lambda i: stato()["modalita"] == "trackpad", radio=True),
                I("Assoluta", cmd("assoluta"), checked=lambda i: stato()["modalita"] == "assoluta", radio=True),
            )),
            I("Mano principale", M(
                I("Destra", cmd("mano_destra"), checked=lambda i: stato()["mano_principale"] == "destra", radio=True),
                I("Sinistra (mancini)", cmd("mano_sinistra"), checked=lambda i: stato()["mano_principale"] == "sinistra", radio=True),
            )),
            I(lambda i: "Sensibilita' (%.1f)" % stato()["sensibilita"], M(
                I("Piu' veloce", cmd("sens+")),
                I("Piu' lenta", cmd("sens-")),
            )),
            I("Calibra (muovi la mano 4 sec)", cmd("calibra")),
            I("Luce automatica", cmd("luce"), checked=lambda i: stato()["luce_auto"]),
            I("Cambia webcam", cmd("cam")),
            M.SEPARATOR,
            I("Avvia con Windows", self._avvio, checked=lambda i: avvio_attivo()),
            I("Esci", cmd("esci")),
        )
        self.icon = pystray.Icon(NOME, disegna_icona(True), "Mano Mouse", menu)
        threading.Thread(target=self.icon.run, daemon=True).start()

    def _avvio(self, icon, item):
        try:
            imposta_avvio(not avvio_attivo(), self.script)
        except OSError:
            pass
        self.icon.update_menu()

    def aggiorna(self, attiva):
        try:
            self.icon.icon = disegna_icona(attiva)
            self.icon.title = "Mano Mouse - attivo" if attiva else "Mano Mouse - in pausa"
            self.icon.update_menu()
        except Exception:
            pass

    def avvisa(self, testo):
        try:
            self.icon.notify(testo, "Mano Mouse")
        except Exception:
            pass

    def chiudi(self):
        try:
            self.icon.stop()
        except Exception:
            pass
