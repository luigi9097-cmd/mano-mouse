"""
Effetti "telecinesi" per Mano Mouse.
Una finestra trasparente sopra a tutto (i click ci passano attraverso) dove disegniamo
aura, scintille, onde d'urto e fulmini. Gira in un thread suo a ~60 fps.
Gestisce anche il LANCIO delle finestre (inerzia + rimbalzo sui bordi).
"""
import ctypes
import math
import random
import threading
import time
from ctypes import wintypes as wt

import cv2
import numpy as np

u32 = ctypes.windll.user32
g32 = ctypes.windll.gdi32
VP = ctypes.c_void_p

u32.CreateWindowExW.restype = VP
u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, VP, VP, VP, VP]
u32.GetDC.restype = VP
u32.GetDC.argtypes = [VP]
u32.ReleaseDC.argtypes = [VP, VP]
u32.ShowWindow.argtypes = [VP, ctypes.c_int]
u32.DestroyWindow.argtypes = [VP]
u32.PeekMessageW.argtypes = [VP, VP, wt.UINT, wt.UINT, wt.UINT]
u32.TranslateMessage.argtypes = [VP]
u32.DispatchMessageW.argtypes = [VP]
u32.UpdateLayeredWindow.argtypes = [VP, VP, VP, VP, VP, VP, wt.DWORD, VP, wt.DWORD]
u32.SetWindowPos.argtypes = [VP, VP, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
u32.GetWindowRect.argtypes = [VP, ctypes.POINTER(wt.RECT)]
u32.WindowFromPoint.restype = VP
u32.WindowFromPoint.argtypes = [wt.POINT]
u32.GetAncestor.restype = VP
u32.GetAncestor.argtypes = [VP, wt.UINT]
u32.IsZoomed.argtypes = [VP]
u32.IsWindow.argtypes = [VP]
u32.GetClassNameW.argtypes = [VP, wt.LPWSTR, ctypes.c_int]
g32.CreateCompatibleDC.restype = VP
g32.CreateCompatibleDC.argtypes = [VP]
g32.CreateDIBSection.restype = VP
g32.CreateDIBSection.argtypes = [VP, VP, wt.UINT, ctypes.POINTER(VP), VP, wt.DWORD]
g32.SelectObject.restype = VP
g32.SelectObject.argtypes = [VP, VP]
g32.DeleteObject.argtypes = [VP]
g32.DeleteDC.argtypes = [VP]


class BMIH(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


class BLEND(ctypes.Structure):
    _fields_ = [("op", ctypes.c_ubyte), ("flags", ctypes.c_ubyte), ("alpha", ctypes.c_ubyte), ("fmt", ctypes.c_ubyte)]


# schermo virtuale (tutti i monitor)
VX, VY = u32.GetSystemMetrics(76), u32.GetSystemMetrics(77)
VW, VH = u32.GetSystemMetrics(78), u32.GetSystemMetrics(79)

# colori BGR per ogni stato
COLORI = {
    "muovi": (255, 200, 60),     # azzurro
    "mirino": (40, 200, 255),    # ambra
    "drag": (255, 70, 190),      # viola
    "destro": (200, 60, 255),    # magenta
    "scroll": (60, 230, 255),    # giallo
    "zoom": (255, 240, 120),     # celeste elettrico
}
NO_LANCIO = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


def finestra_sotto(x, y):
    """Finestra principale sotto il punto (None se e' desktop/barra applicazioni)."""
    h = u32.WindowFromPoint(wt.POINT(int(x), int(y)))
    if not h:
        return None
    h = u32.GetAncestor(h, 2)  # GA_ROOT
    buf = ctypes.create_unicode_buffer(64)
    u32.GetClassNameW(h, buf, 64)
    return None if buf.value in NO_LANCIO else h


def rett(h):
    r = wt.RECT()
    u32.GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


class Effetti:
    def __init__(self):
        self.lock = threading.Lock()
        self.x = self.y = 0.0
        self.attivo = False
        self.modo = "muovi"
        self.extra = None
        self.eventi = []
        self.lanci = []
        self.vivo = True
        self.visibili = True
        threading.Thread(target=self._giro, daemon=True).start()

    # ---------- chiamate dal programma principale ----------
    def aggiorna(self, x, y, attivo, modo, extra=None):
        """extra per modo 'zoom': (distanza in pixel tra le due sfere, angolo)."""
        with self.lock:
            self.x, self.y, self.attivo, self.modo, self.extra = float(x), float(y), attivo, modo, extra

    def evento(self, tipo, x, y, testo=""):
        with self.lock:
            self.eventi.append((tipo, float(x), float(y), testo))

    def lancia(self, hwnd, vx, vy):
        if u32.IsZoomed(hwnd):
            return
        l, t, r, b = rett(hwnd)
        with self.lock:
            self.lanci = [z for z in self.lanci if z["h"] != hwnd]
            self.lanci.append({"h": hwnd, "x": float(l), "y": float(t), "w": r - l, "h_": b - t,
                               "vx": vx, "vy": vy, "t0": time.time()})
            self.eventi.append(("lancio", (l + r) / 2, (t + b) / 2, ""))

    def ferma_lancio(self, hwnd):
        with self.lock:
            self.lanci = [z for z in self.lanci if z["h"] != hwnd]

    def chiudi(self):
        self.vivo = False

    # ---------- thread grafico ----------
    def _mostra(self, img, x, y):
        h, w = img.shape[:2]
        hdc = u32.GetDC(None)
        mdc = g32.CreateCompatibleDC(hdc)
        bmi = BMIH(ctypes.sizeof(BMIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = VP()
        hbmp = g32.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        if hbmp and bits.value:
            ctypes.memmove(bits.value, img.ctypes.data, w * h * 4)
            old = g32.SelectObject(mdc, hbmp)
            u32.UpdateLayeredWindow(self.hwnd, hdc, ctypes.byref(wt.POINT(int(x), int(y))),
                                    ctypes.byref(wt.SIZE(w, h)), mdc, ctypes.byref(wt.POINT(0, 0)), 0,
                                    ctypes.byref(BLEND(0, 0, 255, 1)), 2)
            g32.SelectObject(mdc, old)
            g32.DeleteObject(hbmp)
        g32.DeleteDC(mdc)
        u32.ReleaseDC(None, hdc)

    def _muovi_lanci(self, dt):
        with self.lock:
            lanci = list(self.lanci)
        finiti = []
        for z in lanci:
            if not u32.IsWindow(z["h"]):
                finiti.append(z["h"]); continue
            attrito = 0.06 ** dt                      # rallenta piano piano
            z["vx"] *= attrito
            z["vy"] *= attrito
            z["x"] += z["vx"] * dt
            z["y"] += z["vy"] * dt
            # rimbalzo sui bordi (se la finestra ci sta nello schermo)
            if z["w"] < VW:
                if z["x"] < VX:
                    z["x"], z["vx"] = VX, abs(z["vx"]) * 0.7
                elif z["x"] + z["w"] > VX + VW:
                    z["x"], z["vx"] = VX + VW - z["w"], -abs(z["vx"]) * 0.7
            if z["h_"] < VH:
                if z["y"] < VY:
                    z["y"], z["vy"] = VY, abs(z["vy"]) * 0.7
                elif z["y"] + z["h_"] > VY + VH:
                    z["y"], z["vy"] = VY + VH - z["h_"], -abs(z["vy"]) * 0.7
            u32.SetWindowPos(z["h"], None, int(z["x"]), int(z["y"]), 0, 0, 0x1 | 0x4 | 0x10)
            # scia dietro la finestra
            v = math.hypot(z["vx"], z["vy"])
            for _ in range(int(min(v / 300, 6))):
                self.part.append([z["x"] + z["w"] / 2 + random.uniform(-z["w"] / 3, z["w"] / 3),
                                  z["y"] + z["h_"] / 2 + random.uniform(-z["h_"] / 3, z["h_"] / 3),
                                  -z["vx"] * 0.1 + random.uniform(-60, 60), -z["vy"] * 0.1 + random.uniform(-60, 60),
                                  0.5, 0.5, random.uniform(2, 4), COLORI["drag"]])
            if v < 40 or time.time() - z["t0"] > 2.5:
                finiti.append(z["h"])
        if finiti:
            with self.lock:
                self.lanci = [z for z in self.lanci if z["h"] not in finiti]

    def _giro(self):
        self.hwnd = u32.CreateWindowExW(0x80000 | 0x20 | 0x8 | 0x80 | 0x8000000, "Static", "Mano Mouse FX",
                                        0x80000000, 0, 0, 1, 1, None, None, None, None)
        u32.ShowWindow(self.hwnd, 4)
        self.part = []        # [x, y, vx, vy, vita, vita_max, raggio, colore]
        anelli = []           # [x, y, t0, colore, durata, raggio_max]
        fulmini = []          # [punti, t0, colore]
        scritte = []          # [x, y, t0, testo]
        msg = wt.MSG()
        vuoto = False
        ox = oy = None
        t_prec = time.time()
        fase = 0.0
        while self.vivo:
            ora = time.time()
            dt = min(ora - t_prec, 0.05)
            t_prec = ora
            fase += dt
            while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                u32.TranslateMessage(ctypes.byref(msg))
                u32.DispatchMessageW(ctypes.byref(msg))

            with self.lock:
                x, y, attivo, modo, extra = self.x, self.y, self.attivo and self.visibili, self.modo, self.extra
                eventi, self.eventi = self.eventi, []
                visibili = self.visibili
            col = COLORI.get(modo, COLORI["muovi"])

            self._muovi_lanci(dt)

            if not visibili:
                self.part, anelli, fulmini, scritte = [], [], [], []
                eventi = []

            # due sfere collegate da un raggio (zoom a due mani)
            sfere = None
            if attivo and modo == "zoom" and extra:
                meta, ang = max(extra[0] / 2, 30), extra[1]
                sfere = ((x - math.cos(ang) * meta, y - math.sin(ang) * meta),
                         (x + math.cos(ang) * meta, y + math.sin(ang) * meta))
                (ax, ay), (bx, by) = sfere
                for _ in range(2):          # raggio elettrico tra le sfere
                    pts, k = [], 12
                    for i in range(k + 1):
                        t = i / k
                        j = 0 if i in (0, k) else random.uniform(-14, 14)
                        pts.append((ax + (bx - ax) * t - math.sin(ang) * j, ay + (by - ay) * t + math.cos(ang) * j))
                    fulmini.append([pts, ora, col])
                for s in sfere:
                    for _ in range(3):
                        a = random.uniform(0, 2 * math.pi); v = random.uniform(20, 120)
                        self.part.append([s[0], s[1], math.cos(a) * v, math.sin(a) * v, 0.4, 0.4, random.uniform(2, 4), col])

            # --- nuove particelle ---
            if attivo and modo != "zoom":
                spost = 0.0 if ox is None else math.hypot(x - ox, y - oy)
                n = (6 if modo == "drag" else 1) + int(min(spost / 12, 10))
                for _ in range(n):
                    a = random.uniform(0, 2 * math.pi)
                    if modo == "drag":
                        s = random.uniform(40, 220)
                        r0 = random.uniform(5, 25)
                        self.part.append([x + math.cos(a) * r0, y + math.sin(a) * r0,
                                          math.cos(a) * s - math.sin(a) * s, math.sin(a) * s + math.cos(a) * s,
                                          0.7, 0.7, random.uniform(2, 5), col])
                    else:
                        s = random.uniform(10, 60)
                        self.part.append([x + random.uniform(-4, 4), y + random.uniform(-4, 4),
                                          math.cos(a) * s, math.sin(a) * s, 0.45, 0.45, random.uniform(1.5, 3), col])
                if modo == "drag" and random.random() < 0.5:     # fulmini
                    a = random.uniform(0, 2 * math.pi)
                    L = random.uniform(50, 130)
                    pts, k = [], 7
                    for i in range(k + 1):
                        d = L * i / k
                        j = 0 if i in (0, k) else random.uniform(-12, 12)
                        pts.append((x + math.cos(a) * d - math.sin(a) * j, y + math.sin(a) * d + math.cos(a) * j))
                    fulmini.append([pts, ora, col])
                ox, oy = x, y
            else:
                ox = oy = None

            for tipo, ex, ey, testo in eventi:
                if tipo == "testo":
                    scritte = [[ex, ey - 40, ora, testo]]
                    anelli.append([ex, ey, ora, (255, 120, 255), 0.5, 120])
                    for _ in range(30):
                        a = random.uniform(0, 2 * math.pi); s = random.uniform(150, 450)
                        self.part.append([ex, ey, math.cos(a) * s, math.sin(a) * s, 0.5, 0.5, random.uniform(2, 4),
                                          (255, 120, 255)])
                elif tipo == "click":
                    anelli.append([ex, ey, ora, col, 0.35, 70])
                    for _ in range(22):
                        a = random.uniform(0, 2 * math.pi); s = random.uniform(200, 600)
                        self.part.append([ex, ey, math.cos(a) * s, math.sin(a) * s, 0.4, 0.4, random.uniform(2, 4), col])
                elif tipo == "destro":
                    anelli.append([ex, ey, ora, COLORI["destro"], 0.35, 55])
                elif tipo == "lancio":
                    anelli.append([ex, ey, ora, COLORI["drag"], 0.6, 260])
                    anelli.append([ex, ey, ora + 0.08, (255, 255, 255), 0.5, 180])
                    for _ in range(50):
                        a = random.uniform(0, 2 * math.pi); s = random.uniform(300, 900)
                        self.part.append([ex, ey, math.cos(a) * s, math.sin(a) * s, 0.6, 0.6, random.uniform(2, 5),
                                          COLORI["drag"]])

            # --- aggiorna ---
            att = 0.04 ** dt
            vive = []
            for p in self.part:
                p[4] -= dt
                if p[4] > 0:
                    p[0] += p[2] * dt; p[1] += p[3] * dt
                    p[2] *= att; p[3] *= att
                    vive.append(p)
            self.part = vive[-700:]
            anelli = [a for a in anelli if ora - a[2] < a[4]]
            fulmini = [f for f in fulmini if ora - f[1] < 0.12]
            scritte = [s for s in scritte if ora - s[2] < 1.4]
            misure = []
            for s in scritte:
                (tw, th), _ = cv2.getTextSize(s[3], cv2.FONT_HERSHEY_DUPLEX, 1.0, 2)
                misure.append((tw, th))

            # --- area da disegnare ---
            xs, ys = [p[0] for p in self.part], [p[1] for p in self.part]
            for a in anelli:
                xs += [a[0] - a[5], a[0] + a[5]]; ys += [a[1] - a[5], a[1] + a[5]]
            if attivo:
                xs += [x - 40, x + 40]; ys += [y - 40, y + 40]
            if sfere:
                for s in sfere:
                    xs += [s[0] - 40, s[0] + 40]; ys += [s[1] - 40, s[1] + 40]
            for f in fulmini:
                xs += [q[0] for q in f[0]]; ys += [q[1] for q in f[0]]
            for s, (tw, th) in zip(scritte, misure):
                sale = (ora - s[2]) * 30
                xs += [s[0] - tw / 2, s[0] + tw / 2]; ys += [s[1] - sale - th, s[1] - sale + 8]
            if not xs:
                if not vuoto:
                    self._mostra(np.zeros((1, 1, 4), np.uint8), 0, 0)
                    vuoto = True
                time.sleep(1 / 60)
                continue
            vuoto = False
            pad = 30
            bx0 = int(max(min(xs) - pad, VX)); by0 = int(max(min(ys) - pad, VY))
            bx1 = int(min(max(xs) + pad, VX + VW)); by1 = int(min(max(ys) + pad, VY + VH))
            W, H = max(bx1 - bx0, 4), max(by1 - by0, 4)
            if W * H > 2_500_000:      # troppo grande: limita al centro
                W, H = min(W, 1800), min(H, 1300)
            tela = np.zeros((H, W, 3), np.uint8)

            for p in self.part:
                f = max(p[4] / p[5], 0)
                c = tuple(int(v * f) for v in p[7])
                cv2.circle(tela, (int(p[0] - bx0), int(p[1] - by0)), max(int(p[6] * (0.4 + 0.6 * f)), 1), c, -1, cv2.LINE_AA)
            for a in anelli:
                k = max((ora - a[2]) / a[4], 0)
                c = tuple(int(v * (1 - k)) for v in a[3])
                cv2.circle(tela, (int(a[0] - bx0), int(a[1] - by0)), int(8 + a[5] * k), c, max(int(4 * (1 - k)), 1), cv2.LINE_AA)
            for f in fulmini:
                pts = np.array([[q[0] - bx0, q[1] - by0] for q in f[0]], np.int32)
                cv2.polylines(tela, [pts], False, f[2], 2, cv2.LINE_AA)
                cv2.polylines(tela, [pts], False, (255, 255, 255), 1, cv2.LINE_AA)
            for s, (tw, th) in zip(scritte, misure):
                k = (ora - s[2]) / 1.4
                f = 1.0 if k < 0.6 else max(1 - (k - 0.6) / 0.4, 0)
                pos = (int(s[0] - tw / 2 - bx0), int(s[1] - (ora - s[2]) * 30 - by0))
                cv2.putText(tela, s[3], pos, cv2.FONT_HERSHEY_DUPLEX, 1.0, tuple(int(v * f) for v in (255, 120, 255)), 4, cv2.LINE_AA)
                cv2.putText(tela, s[3], pos, cv2.FONT_HERSHEY_DUPLEX, 1.0, tuple(int(255 * f) for _ in range(3)), 1, cv2.LINE_AA)
            if attivo:
                cx, cy = int(x - bx0), int(y - by0)
                puls = 0.5 + 0.5 * math.sin(fase * 6)
                if sfere:
                    for s in sfere:
                        c2 = (int(s[0] - bx0), int(s[1] - by0))
                        cv2.circle(tela, c2, int(14 + 3 * puls), col, 2, cv2.LINE_AA)
                        cv2.circle(tela, c2, 6, (255, 255, 255), -1, cv2.LINE_AA)
                    cv2.circle(tela, (cx, cy), 3, (255, 255, 255), -1, cv2.LINE_AA)
                elif modo == "mirino":
                    r = int(16 + 4 * puls)
                    cv2.circle(tela, (cx, cy), r, col, 2, cv2.LINE_AA)
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        cv2.line(tela, (cx + dx * (r - 5), cy + dy * (r - 5)), (cx + dx * (r + 7), cy + dy * (r + 7)), col, 2, cv2.LINE_AA)
                    cv2.circle(tela, (cx, cy), 2, (255, 255, 255), -1, cv2.LINE_AA)
                else:
                    r = (10 if modo == "drag" else 6) + int(2 * puls)
                    cv2.circle(tela, (cx, cy), r + 6, col, 2, cv2.LINE_AA)
                    cv2.circle(tela, (cx, cy), r // 2, (255, 255, 255), -1, cv2.LINE_AA)

            # bagliore: sfocatura a bassa risoluzione sommata all'immagine
            piccola = cv2.resize(tela, (max(W // 4, 1), max(H // 4, 1)), interpolation=cv2.INTER_AREA)
            piccola = cv2.GaussianBlur(piccola, (0, 0), 2.5)
            glow = cv2.resize(piccola, (W, H), interpolation=cv2.INTER_LINEAR)
            out = cv2.add(tela, glow)
            out = cv2.add(out, glow)
            alfa = out.max(axis=2)
            img = np.ascontiguousarray(np.dstack((out, alfa)))
            self._mostra(img, bx0, by0)

            resto = 1 / 60 - (time.time() - ora)
            if resto > 0:
                time.sleep(resto)

        u32.DestroyWindow(self.hwnd)
