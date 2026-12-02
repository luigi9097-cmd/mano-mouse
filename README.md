# 🖐️ Mano Mouse

**Controlla il mouse di Windows con la mano, usando solo la webcam.** Muovi la mano e il cursore ti segue, pizzichi le dita e clicchi, lanci le finestre come con la telecinesi. 🔮

Non servono sensori o hardware speciale: basta una normale webcam. Il riconoscimento della mano usa [MediaPipe](https://github.com/google-ai-edge/mediapipe) di Google e gira tutto sul tuo PC, senza internet.

> *English: control the Windows mouse with your hand using just a webcam — move, click, scroll, zoom with two hands, custom gestures and "telekinesis" effects. Italian UI.*

---

## ⬇️ Scarica (Windows)

Vai su **[Releases](../../releases)**, scarica `ManoMouse.zip`, **estrai tutto** e fai doppio clic su `ManoMouse.exe`.
Non serve installare niente.

Se Windows mostra "PC protetto da Windows": *Ulteriori informazioni* → *Esegui comunque* (l'exe non ha una firma digitale a pagamento).

---

## ✋ Gesti

| Gesto | Cosa fa |
|---|---|
| Muovi la mano | Muove il cursore |
| Avvicina pollice e indice | **Mirino**: il cursore rallenta per la precisione |
| Pollice + indice che si toccano | Click sinistro (tieni chiuso = trascina) |
| Pollice + medio che si toccano | Click destro |
| Indice e medio alzati (✌️) su/giù | Scroll |
| Pugno chiuso 1 secondo | Pausa / riprendi |
| Pizzica con **due mani** e allarga/stringi | Zoom (Ctrl + rotellina) |

### Gesti personalizzabili
Tieni la posa mezzo secondo. Ognuno si può collegare a quello che vuoi (tasti multimediali, volume, qualsiasi scorciatoia come `ctrl+shift+t`, aprire un programma o un sito):

👍 Pollice su · 👎 Pollice giù · 🤘 Corna · 🖖 Tre dita · 🤙 Telefono · ✌️ + scatto a sinistra/destra · rotazione con due mani

### Telecinesi 🔮
- Aura luminosa sul cursore, onde d'urto ai click, energia e fulmini quando trascini
- **Lancia le finestre**: afferrale dalla barra del titolo e mollale in corsa → volano e rimbalzano sui bordi

---

## ⚙️ Uso

- Vive nell'**icona vicino all'orologio** (clic destro = menu con tutte le opzioni, anche "Avvia con Windows")
- **Ctrl+Alt+M** pausa · **Ctrl+Alt+W** mostra/nascondi webcam · **Ctrl+Alt+G** modalità gioco
- Due modalità: **Trackpad** (piccoli movimenti, mano anche appoggiata) e **Assoluta** (la mano = posizione sullo schermo)
- Mano principale destra o sinistra (per i mancini)

### Modalità gioco 🎮
In modalità gioco Mano Mouse non muove il mouse: manda le mani (21 punti per mano) in UDP a `127.0.0.1:47474` in JSON, così un gioco può mostrare le **tue mani vere** in prima persona:

```json
{"mani": [{"lato": "destra", "img": [[x, y, z], ...21], "mondo": [[x, y, z], ...21], "chiusa": false, "pizzico": false}]}
```
`img` = punti nell'immagine (0..1, a specchio) · `mondo` = punti in metri attorno alla mano.

---

## 🛠️ Dal codice

Serve **Python 3.12** (MediaPipe non supporta ancora le versioni più nuove).

```bat
py -3.12 -m venv venv
venv\Scripts\pip install -r requirements.txt
venv\Scripts\pythonw mano_mouse.py
```
oppure doppio clic su `avvia.pyw` dopo aver creato il `venv` (niente file .bat: alcuni antivirus li bloccano).

| File | Cosa contiene |
|---|---|
| `mano_mouse.py` | Programma principale: webcam, riconoscimento, mouse, modalità gioco |
| `effetti.py` | Effetti telecinesi (finestra trasparente sopra a tutto) e lancio delle finestre |
| `gesti.py` | Gesti personalizzabili e finestra impostazioni |
| `vassoio.py` | Icona vicino all'orologio e avvio con Windows |
| `avvia.pyw` | Avvio con doppio clic (usa il Python del `venv`) |
| `hand_landmarker.task` | Modello della mano di Google MediaPipe (Apache 2.0) |

---

## ⚠️ Da sapere

- Con poca luce il riconoscimento peggiora: meglio una luce davanti a te.
- Se la webcam è usata da un altro programma (Teams, Discord, OBS, NVIDIA Broadcast…) Mano Mouse non la può aprire.
- Muovere il mouse con la mano è divertente ma meno preciso di un mouse vero.

## 📄 Licenza

[MIT](LICENSE) © 2026 **Ciulla Studio**. Il modello `hand_landmarker.task` è di Google MediaPipe (Apache 2.0).
