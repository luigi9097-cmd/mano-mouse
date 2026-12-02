"""Avvia Mano Mouse con il Python del venv (doppio clic, senza finestra nera e senza .bat)."""
import ctypes
import os
import subprocess
import sys

qui = os.path.dirname(os.path.abspath(__file__))
pyw = os.path.join(qui, "venv", "Scripts", "pythonw.exe")
if not os.path.exists(pyw):
    ctypes.windll.user32.MessageBoxW(
        None,
        "Prima crea l'ambiente Python (una volta sola), nella cartella di Mano Mouse:\n\n"
        "py -3.12 -m venv venv\n"
        "venv\\Scripts\\pip install -r requirements.txt\n\n"
        "Oppure scarica la versione .exe dalla pagina Releases di GitHub.",
        "Mano Mouse", 0x40)
    sys.exit(1)
subprocess.Popen([pyw, os.path.join(qui, "mano_mouse.py")] + sys.argv[1:], cwd=qui)
