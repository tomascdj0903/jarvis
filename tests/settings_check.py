"""Ouvre la vraie fenêtre Réglages sur Windows (GitHub) et en prend des captures d'écran :
vérifie que la section « Reconnaître ma voix » et le diagnostic Ollama s'affichent sans erreur,
puis capture l'orbe animée dans chaque état et l'écran de démarrage."""
import os
import sys
import time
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

# bulle d'aide « ? » au survol (capture), puis : les Réglages ne restent PLUS au-dessus des autres applis
from jarvis.settings import front_then_normal  # noqa: E402
bulles = []


def find_q(widget):
    for c in widget.winfo_children():
        if isinstance(c, tk.Label) and c.cget("text") == " ? ":
            bulles.append(c)
        find_q(c)


find_q(wiz._page)
print("bulles d'aide :", len(bulles))
assert len(bulles) >= 15, len(bulles)
wiz._cv.yview_moveto(0.0); pump(0.5)
bulles[0].event_generate("<Enter>"); pump(0.5)
tips = [t for t in bulles[0].winfo_children() if isinstance(t, tk.Toplevel)]  # la bulle est rattachée au « ? »
assert tips, "la bulle ne s'ouvre pas au survol"
from PIL import ImageGrab  # noqa: E402
x0, y0 = wiz.w.winfo_rootx(), wiz.w.winfo_rooty()
ImageGrab.grab(bbox=(x0, y0, x0 + wiz.w.winfo_width(), y0 + 360)).save(os.path.join(OUT, "reglages_bulle.png"))
print("capture : reglages_bulle.png")
bulles[0].event_generate("<Leave>"); pump(0.3)
assert not [t for t in bulles[0].winfo_children() if isinstance(t, tk.Toplevel)], "la bulle ne se ferme pas"
print("bulle d'aide : s'ouvre au survol et se ferme OK")
if sys.platform == "win32":
    import ctypes
    import subprocess
    from jarvis import fenetres as FN, actions as AC
    u = ctypes.windll.user32
    hwnd = u.GetParent(wiz.w.winfo_id())
    ex = u.GetWindowLongW(hwnd, -20)
    print(f"Réglages : toujours au-dessus = {bool(ex & 0x8)}, dans la barre des tâches = {FN._is_app_window(hwnd, 'python.exe', wiz.w.title())}")
    assert not ex & 0x8, "les Réglages restent au-dessus des autres fenêtres"
    assert FN._is_app_window(hwnd, "python.exe", wiz.w.title()), "les Réglages ne sont pas dans la barre des tâches"
    before = AC._hwnds()
    pn = subprocess.Popen(["notepad.exe"])
    assert AC._verify_launch("notepad", before, wait=15)
    pump(1.0)
    order = FN.app_windows()
    print("ordre des fenêtres :", [FN.label(e, t) for _, e, t in order][:4])
    i_note = next(i for i, w in enumerate(order) if w[1] == "notepad.exe")
    i_set = next(i for i, w in enumerate(order) if w[0] == hwnd)
    assert i_note < i_set, "le Bloc-notes devrait passer devant les Réglages"
    ImageGrab.grab().save(os.path.join(OUT, "reglages_derriere.png"))
    print("capture : reglages_derriere.png (Bloc-notes devant les Réglages)")
    front_then_normal(wiz.w, force=True)  # menu « Réglages » alors qu'ils sont déjà ouverts : ils reviennent devant
    pump(1.2)
    print("Réglages remis devant :", u.GetForegroundWindow() == hwnd)
    assert u.GetForegroundWindow() == hwnd
    assert not u.GetWindowLongW(hwnd, -20) & 0x8, "toujours au-dessus après les avoir remis devant"
    pn.kill()
    print("FENÊTRE NORMALE OK")
wiz.close()
pump(0.3)

# orbe animée (HUD) dans chaque état, et écran de démarrage
import threading  # noqa: E402
from PIL import ImageGrab  # noqa: E402
from jarvis.hud import HUD  # noqa: E402
from jarvis.app import splash  # noqa: E402

clicks = {"listen": 0, "type": 0}
hud = HUD(root, on_click=lambda: clicks.__setitem__("listen", clicks["listen"] + 1),
          on_type=lambda: clicks.__setitem__("type", clicks["type"] + 1))
if sys.platform == "win32":
    pump(0.5)
    assert hud.layer is not None and not hud.glass_error, "orbe en verre absente (ancien dessin) : " + hud.glass_error
    print("orbe en verre active")
for name, st, lvl, txt, note, det in (
        ("orbe_veille.png", "idle", 0, None, "Dites « Hey Jarvis », appuyez sur Ctrl+Alt+J ou cliquez sur l'orbe", None),
        ("orbe_ecoute.png", "listening", 0.7, "", None, None),
        ("orbe_analyse.png", "thinking", 0, "mets la musique de Stromae et baisse un peu le volume", None, None),
        ("orbe_reflechit.png", "ai", 0, "c'est quoi la capitale de l'Australie", None, None),
        ("orbe_action.png", "tool", 0, "ouvre Discord", None, "ouvre l'appli"),
        ("orbe_erreur.png", "error", 0, "Erreur : pas de connexion internet", None, None),
        ("orbe_parle.png", "speaking", 0, "C'est parti : Alors on danse de Stromae, volume à 40 %.", None, None)):
    if note:
        hud.notify(note, 30)
    else:
        hud.note_until = 0
    hud.set(st, lvl, txt, det)
    pump(1.2)
    assert hud.state == st, (st, hud.state)
    x, y = hud.win.winfo_rootx(), hud.win.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + hud.W, y + hud.H)).save(os.path.join(OUT, name))
    print("capture :", name)
# l'erreur ne reste que quelques secondes, et le micro ne la cache pas avant
hud.set("error", 0, "Erreur : test"); pump(0.3); hud.set("idle"); pump(0.3)
assert hud.state == "error", hud.state
hud.error_until = time.time(); pump(0.3)
assert hud.state == "idle" and hud.text == "", (hud.state, hud.text)
print("états de l'orbe (réfléchit, action, erreur) OK")
hud.set("speaking", 0, "C'est parti : Alors on danse de Stromae, volume à 40 %."); pump(0.5)

# vrai clic de souris Windows sur l'orbe en verre : la fenêtre à transparence réelle reçoit bien les clics
if sys.platform == "win32" and hud.layer is not None:
    import ctypes
    n0 = clicks["listen"]
    ocx, ocy = hud._center()
    ctypes.windll.user32.SetCursorPos(hud.win.winfo_rootx() + ocx, hud.win.winfo_rooty() + ocy)
    pump(0.2)
    ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)  # bouton gauche enfoncé
    ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)  # relâché
    pump(0.6)
    assert clicks["listen"] == n0 + 1, ("clic réel sur l'orbe non reçu", clicks)
    clicks["listen"] = n0
    assert not hud.glass_error, hud.glass_error  # toujours en verre après tous les états
    print("ORBE EN VERRE : VRAI CLIC OK")

# --- écrire au lieu de parler ---
# 1. clic sur la bulle = saisie ; clic sur l'orbe = écoute ; clic droit = saisie
hb = hud.bubble_box
assert hb, "pas de bulle affichée"
cx, cy = hud._center()
hud.c.event_generate("<Button-1>", x=(hb[0] + hb[2]) // 2, y=(hb[1] + hb[3]) // 2)
hud.c.event_generate("<Button-1>", x=cx, y=cy)
hud.c.event_generate("<Button-3>", x=cx, y=cy)
pump(0.3)
print("clics :", clicks)
assert clicks == {"listen": 1, "type": 2}, clicks
# 2. en veille, au survol : bouton « ✎ Écrire » sous l'orbe
hud.note_until = 0
hud.set("idle")
hud.hover_until = time.time() + 30
pump(0.5)
assert hud.pen_box, "pas de bouton Écrire"
pb = hud.pen_box
hud.c.event_generate("<Button-1>", x=(pb[0] + pb[2]) // 2, y=(pb[1] + pb[3]) // 2)
pump(0.2)
assert clicks["type"] == 3, clicks
x, y = hud.win.winfo_rootx(), hud.win.winfo_rooty()
ImageGrab.grab(bbox=(x, y, x + hud.W, y + hud.H)).save(os.path.join(OUT, "orbe_ecrire.png"))
print("capture : orbe_ecrire.png")
# 3. la fenêtre de saisie reçoit VRAIMENT le clavier (vraies touches Windows), Entrée envoie
got = []
box = hud.ask_text(got.append)
pump(0.8)
bx, by = box.winfo_rootx(), box.winfo_rooty()
ImageGrab.grab(bbox=(bx, by, bx + box.winfo_width(), by + box.winfo_height())).save(os.path.join(OUT, "saisie.png"))
print("capture : saisie.png")
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class KI(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class INP(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("ki", KI), ("pad", ctypes.c_byte * 32)]
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    def key(vk=0, scan=0, flags=0):
        i = INP(type=1); i.ki = KI(vk, scan, flags, 0, 0)
        ctypes.windll.user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INP))

    for ch in "quelle heure est-il":
        key(scan=ord(ch), flags=4); key(scan=ord(ch), flags=4 | 2)  # KEYEVENTF_UNICODE
        pump(0.02)
    pump(0.3)
    print("case de saisie :", repr(hud.entry.get()) if hud.box else None)
    key(vk=0x0D); key(vk=0x0D, flags=2)  # Entrée
else:
    hud.entry.insert(0, "quelle heure est-il")
    hud.entry.event_generate("<Return>")
pump(0.5)
print("envoyé :", got)
assert got == ["quelle heure est-il"], got
assert hud.box is None, "la saisie n'est pas refermée"
box = hud.ask_text(got.append)  # Échap ferme sans rien envoyer
pump(0.3)
hud.entry.insert(0, "rien")
hud.entry.event_generate("<Escape>")
pump(0.2)
assert hud.box is None and got == ["quelle heure est-il"], got

# 4. la phrase écrite est vraiment exécutée, et une confirmation passe par des boutons (pas par le micro)
from tkinter import messagebox  # noqa: E402
from jarvis import app as A  # noqa: E402
J = A.Jarvis.__new__(A.Jarvis)
said = []
J.cfg, J.hud, J.root, J.voice = dict(config.load(), log_utterances=False), hud, root, None
J._proc_lock, J._busy, J._ctx = threading.Lock(), False, threading.local()
J.brain = type("B", (), {"ask": lambda self, t: "réponse de l'IA"})()
J.say = said.append
import jarvis.router as R  # noqa: E402
R.route.confirm = J.confirm
asked = []
real_ask = messagebox.askyesno
messagebox.askyesno = lambda title, q: asked.append(q) or False  # l'utilisateur clique « Non »
try:
    th = threading.Thread(target=J.handle_typed, args=("quelle heure est-il",)); th.start()
    while th.is_alive():
        pump(0.1)
    print("réponse :", said[-1])
    assert said[-1].startswith("Nous sommes ") and " il est " in said[-1], said
    th = threading.Thread(target=J.handle_typed, args=("raconte-moi une blague",)); th.start()
    while th.is_alive():
        pump(0.1)
    assert said[-1] == "réponse de l'IA", said
    import tempfile  # un vieux fichier temporaire : la question de confirmation est forcément posée
    old = os.path.join(tempfile.gettempdir(), "zorg_vieux_test.bin")
    open(old, "wb").write(b"x" * 1024 * 1024)
    os.utime(old, (time.time() - 30 * 86400,) * 2)
    th = threading.Thread(target=J.handle_typed, args=("nettoie les fichiers temporaires",)); th.start()
    while th.is_alive():
        pump(0.1)
    print("confirmation (bouton) :", asked, "->", said[-1])
    assert asked and asked[0].endswith("Je les supprime ?") and said[-1] == "Nettoyage annulé.", (asked, said)
    assert os.path.exists(old), "« Non » cliqué : rien ne doit être supprimé"
    os.remove(old)
    # 5. commande venue du téléphone (Discord) : réponse renvoyée (pas dite), confirmation par le téléphone
    J.say = A.Jarvis.say.__get__(J)
    phone = []
    rep = J.remote_command("quelle heure est-il", lambda q: phone.append(q) or True)
    print("téléphone :", rep)
    assert rep.startswith("Nous sommes ") and not phone, rep
    open(old, "wb").write(b"x" * 1024 * 1024)
    os.utime(old, (time.time() - 30 * 86400,) * 2)
    n = len(asked)
    rep = J.remote_command("nettoie les fichiers temporaires", lambda q: phone.append(q) or False)
    print("téléphone, confirmation :", phone, "->", rep)
    assert phone and phone[0].endswith("Je les supprime ?") and rep == "Nettoyage annulé.", (phone, rep)
    assert len(asked) == n, "la question doit partir sur le téléphone, pas dans une fenêtre du PC"
    assert os.path.exists(old)
    os.remove(old)
    assert not getattr(J._ctx, "quiet", False) and not getattr(J._ctx, "ask", None)
    # 6. historique : chaque commande est notée (avec sa source), sauf les questions sur l'historique
    from jarvis import historique as H
    lines = H._read_lines()
    assert lines and lines[-1]["src"] == "téléphone" and lines[-1]["rep"] == "Nettoyage annulé.", lines[-2:]
    assert any(l["src"] == "écrit" and l["req"] == "quelle heure est-il" for l in lines), lines[-5:]
    n = len(lines)
    rep = J.remote_command("qu'est-ce que tu as fait aujourd'hui", lambda q: True)
    print("historique :", rep[:160])
    assert rep.startswith("Aujourd'hui,") and "Nettoyage annulé" in rep and len(H._read_lines()) == n, rep
finally:
    messagebox.askyesno = real_ask
    del R.route.confirm
print("ÉCRIRE À JARVIS OK")

# 7. premier lancement guidé : 5 étapes, une mauvaise clé bloque (vrai appel Groq refusé), captures de chaque étape
from jarvis import guide as G  # noqa: E402
saved_cfg = dict(config.load())
gcfg = dict(saved_cfg, groq_api_key="", user_name="", wake_word="Hey Jarvis")
res = []
gd = G.Guide(root, gcfg, on_done=res.append)


def gshot(name):
    gd.w.lift(); pump(0.6)
    x, y = gd.w.winfo_rootx(), gd.w.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + gd.w.winfo_width(), y + gd.w.winfo_height())).save(os.path.join(OUT, name))
    print("capture :", name)


try:
    gshot("guide_1_bienvenue.png")
    gd.v_name.set("Nico")
    gd.next(); pump(0.3)
    assert gd.step == 1, gd.step
    gd.v_key.set("gsk_cle_fausse_pour_le_test")
    gd.next()
    for _ in range(40):  # vraie vérification chez Groq : refusée
        pump(0.5)
        if "refusée" in gd.key_st.cget("text") or "internet" in gd.key_st.cget("text"):
            break
    print("clé fausse :", gd.key_st.cget("text"))
    gshot("guide_2_cle.png")
    assert gd.step == 1 and "refusée" in gd.key_st.cget("text"), "une mauvaise clé ne doit pas laisser passer"
    real_check = G.check_key
    G.check_key = lambda k: (True, "✓ Clé valide.", True)  # (pas de vraie clé sur GitHub)
    gd.next()
    for _ in range(20):
        pump(0.3)
        if gd.step == 2:
            break
    G.check_key = real_check
    assert gd.step == 2, "clé valide : étape suivante"
    pump(1.0)
    gshot("guide_3_micro.png")
    print("micro :", gd.mic_st.cget("text"))
    gd.skip(); pump(0.3)
    assert gd.step == 3
    gshot("guide_4_reveil.png")
    gd.v_wake.set("Ordinateur")
    gd.skip(); pump(0.3)
    gshot("guide_5_voix.png")
    gd.skip(); pump(0.3)
    assert gd.step == 5 and gd.next_b.cget("text") == "Terminer"
    gshot("guide_6_pret.png")
    gd.back(); pump(0.2); assert gd.step == 4
    gd.next(); pump(0.2); assert gd.step == 5
    gd.next(); pump(0.3)
    assert res == [True], res
    print("valeurs :", {k: (v if k != "groq_api_key" else "…") for k, v in gd.values().items()})
    assert gcfg["user_name"] == "Nico" and gcfg["wake_word"] == "Ordinateur" and gcfg["groq_api_key"] == "gsk_cle_fausse_pour_le_test"
    assert config.load()["user_name"] == "Nico"
    print("PREMIER LANCEMENT GUIDÉ OK")
finally:
    config.save(saved_cfg)  # remet la config du test d'avant

done = threading.Event()
sret = splash(root, done)
pump(1.0)
if sys.platform == "win32":
    from jarvis.app import _SplashText  # noqa: E402
    assert isinstance(sret, _SplashText), "écran de démarrage en verre absent (ancien écran)"
    print("ÉCRAN DE DÉMARRAGE EN VERRE OK")
sp = [t for t in root.winfo_children() if isinstance(t, tk.Toplevel) and t is not hud.win][-1]
x, y = sp.winfo_rootx(), sp.winfo_rooty()
ImageGrab.grab(bbox=(x, y, x + sp.winfo_width(), y + sp.winfo_height())).save(os.path.join(OUT, "demarrage.png"))
print("capture : demarrage.png")
done.set()
pump(0.5)

# Jarvis offert, protégé par un code : la petite fenêtre s'ouvre et rend le code tapé (31/12)
import types  # noqa: E402
from jarvis.app import Jarvis as _J  # noqa: E402
seen = []


def fill():
    box = [t for t in root.winfo_children() if isinstance(t, tk.Toplevel) and "J.A.R.V.I.S." == t.title() and hasattr(t, "entry")]
    if not box:
        return root.after(200, fill)
    seen.append(bool(box[-1].winfo_viewable()))
    box[-1].entry.insert(0, "4821 7390")
    box[-1].ok()


root.after(500, fill)
got_code = _J._gift_code(types.SimpleNamespace(root=root), "Tomas", "")
print("code du cadeau :", got_code, "| fenêtre visible :", seen)
assert got_code == "4821 7390" and seen == [True], (got_code, seen)
print("CODE DU CADEAU OK")
assert not errors, errors
root.destroy()
print("RÉGLAGES OK")
