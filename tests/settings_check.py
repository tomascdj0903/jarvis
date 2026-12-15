"""Ouvre la vraie fenêtre Réglages sur Windows (GitHub) et en prend des captures d'écran :
vérifie que la section « Reconnaître ma voix » et le diagnostic Ollama s'affichent sans erreur,
puis capture l'orbe animée dans chaque état et l'écran de démarrage."""
import os
import sys
import tkinter as tk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import config  # noqa: E402
from jarvis.settings import Wizard  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else "captures"
os.makedirs(OUT, exist_ok=True)
errors = []
root = tk.Tk()
root.withdraw()
root.report_callback_exception = lambda *a: errors.append(a[1])
cfg = config.load()
wiz = Wizard(root, cfg, first_run=False)


def pump(seconds):
    # vraie boucle Tk (comme dans Jarvis) : les fils de fond (diagnostic) peuvent y parler à la fenêtre
    root.after(int(seconds * 1000), root.quit)
    root.mainloop()


def shot(name):
    from PIL import ImageGrab
    wiz.w.lift(); pump(0.5)
    x, y = wiz.w.winfo_rootx(), wiz.w.winfo_rooty()
    img = ImageGrab.grab(bbox=(x, y, x + wiz.w.winfo_width(), y + wiz.w.winfo_height()))
    img.save(os.path.join(OUT, name))
    print("capture :", name, img.size)


def diag_texts():
    return [w.cget("text") for row in wiz.diag.winfo_children() if isinstance(row, tk.Frame)
            for w in row.winfo_children() if isinstance(w, tk.Label)]


for _ in range(40):  # laisse le diagnostic (réseau, micros, applis, Ollama) se terminer
    pump(1)
    if any("Ollama" in t for t in diag_texts()):
        break
pump(1)
shot("reglages_haut.png")
page = wiz._page
y = wiz.vid_status.winfo_rooty() - page.winfo_rooty()
wiz._cv.yview_moveto(max(0.0, (y - 160) / max(1, page.winfo_height())))
pump(0.8)
shot("reglages_voix.png")
wiz._cv.yview_moveto(1.0)
pump(0.8)
shot("reglages_bas.png")
status = wiz.vid_status.cget("text")
print("section voix :", status)
assert "Pas encore apprise" in status or "Voix apprise" in status, status
diag = diag_texts()
print("diagnostic :", diag)
assert any("Ollama" in t for t in diag), diag
assert not errors, errors
wiz.close()
pump(0.3)

# orbe animée (HUD) dans chaque état, et écran de démarrage
import threading  # noqa: E402
from PIL import ImageGrab  # noqa: E402
from jarvis.hud import HUD  # noqa: E402
from jarvis.app import splash  # noqa: E402

hud = HUD(root)
for name, st, lvl, txt, note in (
        ("orbe_veille.png", "idle", 0, None, "Dites « Hey Jarvis », appuyez sur Ctrl+Alt+J ou cliquez sur l'orbe"),
        ("orbe_ecoute.png", "listening", 0.7, "", None),
        ("orbe_analyse.png", "thinking", 0, "mets la musique de Stromae et baisse un peu le volume", None),
        ("orbe_parle.png", "speaking", 0, "C'est parti : Alors on danse de Stromae, volume à 40 %.", None)):
    if note:
        hud.notify(note, 30)
    else:
        hud.note_until = 0
    hud.set(st, lvl, txt)
    pump(1.2)
    x, y = hud.win.winfo_rootx(), hud.win.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + hud.W, y + hud.H)).save(os.path.join(OUT, name))
    print("capture :", name)
done = threading.Event()
splash(root, done)
pump(1.0)
sp = [t for t in root.winfo_children() if isinstance(t, tk.Toplevel) and t is not hud.win][-1]
x, y = sp.winfo_rootx(), sp.winfo_rooty()
ImageGrab.grab(bbox=(x, y, x + sp.winfo_width(), y + sp.winfo_height())).save(os.path.join(OUT, "demarrage.png"))
print("capture : demarrage.png")
done.set()
pump(0.5)
assert not errors, errors
root.destroy()
print("RÉGLAGES OK")
