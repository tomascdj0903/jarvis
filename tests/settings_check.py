"""Ouvre la vraie fenêtre Réglages sur Windows (GitHub) et en prend des captures d'écran :
vérifie que la section « Reconnaître ma voix » et le diagnostic Ollama s'affichent sans erreur."""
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


for _ in range(30):  # laisse le diagnostic (réseau, micros, applis, Ollama) se terminer
    pump(1)
    if wiz.diag.winfo_children():
        break
pump(1)
shot("reglages_haut.png")
target = wiz.vid_status
frame_h = target.master.winfo_height()
wiz._cv.yview_moveto(max(0.0, (target.winfo_y() - 160) / max(1, frame_h)))
pump(0.8)
shot("reglages_voix.png")
wiz._cv.yview_moveto(1.0)
pump(0.8)
shot("reglages_bas.png")
status = wiz.vid_status.cget("text")
print("section voix :", status)
assert "Pas encore apprise" in status or "Voix apprise" in status, status
diag = [w.cget("text") for row in wiz.diag.winfo_children() for w in row.winfo_children() if isinstance(w, tk.Label)]
print("diagnostic :", diag)
assert any("Ollama" in t for t in diag), diag
assert not errors, errors
wiz.close()
pump(0.3)
root.destroy()
print("RÉGLAGES OK")
