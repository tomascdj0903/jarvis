"""Fenêtres en verre (2.2.35), pour de vrai sur Windows (GitHub) :
- les Réglages s'ouvrent dans une vraie fenêtre WebView2 (pas le vieux moteur IE, pas Edge de secours) ;
- capture de chaque onglet ; « Enregistrer » (comme la page) écrit la config, ferme la fenêtre et prévient Jarvis ;
- la croix = Annuler ; rouvrir quand c'est déjà ouvert la remet devant au lieu d'en ouvrir une 2e ;
- la fenêtre de mise à jour : proposition, téléchargement (anneau), redémarrage, puis fermeture ;
- le premier lancement guidé (2.2.37) : vraie fenêtre, la croix arrête, « Terminer » enregistre et prévient Jarvis."""
import ctypes
import json
import os
import sys
import threading
import time
import urllib.request
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["APPDATA"] = os.path.join(os.environ.get("TEMP", "."), "jarvis_verre_test")
os.makedirs(os.environ["APPDATA"], exist_ok=True)
from jarvis import accueil, bienvenue, capacites, config, maj, reglages, webui  # noqa: E402

ctypes.windll.shcore.SetProcessDpiAwareness(2)  # captures en vrais pixels
OUT = sys.argv[1] if len(sys.argv) > 1 else "captures"
os.makedirs(OUT, exist_ok=True)
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
u = ctypes.windll.user32


def post(name, body=None):
    s = webui.server()
    rq = urllib.request.Request(f"http://127.0.0.1:{s.server_port}/api/{name}", data=json.dumps(body or {}).encode(),
                                method="POST", headers={"X-Jarvis": s.token, "Content-Type": "application/json"})
    return json.loads(op.open(rq, timeout=10).read())


def hwnd_of(win, timeout=40):
    t0 = time.time()
    while win.proc is None and not win.closed.is_set() and time.time() - t0 < 10:  # lancement en cours
        time.sleep(0.05)
    assert win.proc is not None, "aucune fenêtre lancée"
    pid = win.proc.pid
    while time.time() - t0 < timeout:
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        def cb(h, _):
            p = wintypes.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(p))
            if p.value == pid and u.IsWindowVisible(h) and u.GetWindowTextLengthW(h):
                found.append(h)
            return True
        u.EnumWindows(cb, 0)
        if found:
            return found[0]
        time.sleep(0.3)
    raise AssertionError("la fenêtre n'est jamais apparue")


def shot(h, name, wait=1.5):
    from PIL import ImageGrab
    time.sleep(wait)
    from jarvis.actions import _force_front
    _force_front(h)
    time.sleep(0.4)
    r = wintypes.RECT()
    u.GetWindowRect(h, ctypes.byref(r))
    ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom), all_screens=True).save(os.path.join(OUT, name))
    print("capture :", name, f"{r.right - r.left}x{r.bottom - r.top}")


cfg = dict(config.DEFAULTS, groq_api_key="gsk_cle_fausse_pour_le_test", user_name="Tomas", index_files=False)
saved = []
real_save = config.save
config.save = lambda c: saved.append(dict(c))

# 1. une fenêtre par onglet, chacune capturée
for i, tab in enumerate(["essentiel", "general", "voix", "ia", "services", "telephone", "prive", "pc"]):
    res = []
    w = reglages.open_window(cfg, on_done=res.append, on_fail=lambda: res.append("ÉCHEC"), onglet=tab)
    h = hwnd_of(w)
    assert w.kind == "webview", f"fenêtre {w.kind} au lieu de WebView2"
    shot(h, f"verre_{i + 1}_{tab}.png", wait=6 if tab == "pc" else 2.5)
    if i == 0:  # déjà ouverte : « Réglages » la remet devant, pas de 2e fenêtre
        assert reglages.open_window(cfg, on_done=res.append) is w
        title = ctypes.create_unicode_buffer(200)
        u.GetWindowTextW(h, title, 200)
        assert "Réglages" in title.value, title.value
        print("titre :", title.value)
    if tab == "telephone":  # la croix = Annuler : rien d'enregistré
        u.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE
        assert w.closed.wait(15) and res == [False], res
    else:
        post("reglages/cancel")
        assert w.closed.wait(15) and res == [False], res
    assert not saved
print("onglets : 8 captures OK")

# 2. « Enregistrer » comme le ferait la page : config écrite, fenêtre fermée, Jarvis prévenu
res = []
w = reglages.open_window(cfg, on_done=res.append, onglet="general")
hwnd_of(w)
time.sleep(2)
st = post("reglages/state")
v = dict(st["values"], user_name="Nico", sens=9)
assert post("reglages/save", {"values": dict(v, groq_api_key="")})["ok"] is False  # clé vide refusée
r = post("reglages/save", {"values": v})
assert r["ok"] and w.closed.wait(15) and res == [True], (r, res)
assert saved and saved[-1]["user_name"] == "Nico" and saved[-1]["wake_threshold"] == 0.21
assert cfg["user_name"] == "Nico"
print("ENREGISTRER OK")

# 3. fenêtre de mise à jour
config.save = real_save


def fake_install(url, prog):
    for k in range(41):
        prog(k / 40)
        time.sleep(0.08)
    time.sleep(1.5)
    return True


out = []
th = threading.Thread(target=lambda: out.append(maj.propose("v9.9.9", "## Nouveautés\n- Réglages en verre\n- Mise à jour animée",
                                                            "2.2.35", "u", fake_install)), daemon=True)
th.start()
while maj._etat is None or maj._etat.window is None:
    time.sleep(0.05)
e = maj._etat
h = hwnd_of(e.window)
assert e.window.kind == "webview"
shot(h, "verre_maj_1_proposition.png", wait=2)
r = wintypes.RECT()
u.GetWindowRect(h, ctypes.byref(r))
assert r.right - r.left < 760, f"fenêtre de mise à jour trop large : {r.right - r.left} px"  # 560 voulus (vu : 900)
assert post("maj/go")["ok"]
time.sleep(1.6)
shot(h, "verre_maj_2_telechargement.png", wait=0)
th.join(30)
assert out == [True], out
assert e.window.closed.is_set()
print("MISE À JOUR OK")

# 4. premier lancement guidé
saved.clear()
config.save = lambda c: saved.append(dict(c))
neuf = dict(config.DEFAULTS, groq_api_key="", user_name="")
res = []
w = bienvenue.open_window(neuf, on_done=res.append, on_fail=lambda: res.append("ÉCHEC"))
h = hwnd_of(w)
assert w.kind == "webview", f"fenêtre {w.kind} au lieu de WebView2"
shot(h, "verre_bienvenue_1.png", wait=2.5)
u.PostMessageW(h, 0x0010, 0, 0)  # la croix : Jarvis s'arrête, rien d'enregistré
assert w.closed.wait(15) and res == [False] and not saved, (res, saved)
res = []
w = bienvenue.open_window(neuf, on_done=res.append)
hwnd_of(w)
time.sleep(2)
st = post("bienvenue/state")
assert st["values"]["key_set"] is False and len(st["steps"]) == 5
assert post("bienvenue/finish", {"values": {"user_name": "Léa"}})["ok"] is False  # pas de clé : refusé
r = post("bienvenue/finish", {"values": {"user_name": "Léa", "groq_api_key": "gsk_test", "wake_word": "Hey Jarvis"}})
assert r["ok"] and w.closed.wait(15) and res == [True], (r, res)
assert saved[-1]["user_name"] == "Léa" and saved[-1]["groq_api_key"] == "gsk_test"
config.save = real_save
print("PREMIER LANCEMENT OK")

# 5. « Ce que je sais faire » : vraie fenêtre, rouverte = remise devant, « Essayer » transmis à Jarvis
tried = []
w = capacites.open_window(on_try=tried.append, wake="Hey Jarvis")
h = hwnd_of(w)
assert w.kind == "webview"
shot(h, "verre_capacites.png", wait=2.5)
assert capacites.open_window(on_try=tried.append) is w
assert post("capacites/essayer", {"phrase": "Quel temps fait-il demain ?"})["ok"] and tried == ["Quel temps fait-il demain ?"]
post("capacites/fermer")
assert w.closed.wait(15)
print("CE QUE JE SAIS FAIRE OK")

# 6. accueil du tout premier démarrage (cadeau de Noël) : démarrage animé puis tout ce qu'il sait faire
tried = []
cfg = dict(config.DEFAULTS, user_name="Nico", groq_api_key="gsk_test", address="tu")
gift = {"name": "Nico", "message": "Profite bien de ton nouvel assistant !", "de": "Tomas"}
w = accueil.open_window(cfg, gift, on_try=tried.append)
h = hwnd_of(w)
assert w.kind == "webview"
shot(h, "verre_accueil_demarrage.png", wait=4.5)
shot(h, "verre_accueil.png", wait=7)
st = post("accueil/state")
assert st["name"] == "Nico" and st["gift"]["de"] == "Tomas" and st["lines"][1] == ["Cerveau", "Groq"], st
assert post("accueil/essayer", {"phrase": "Quelle heure est-il ?"})["ok"] and tried == ["Quelle heure est-il ?"]
post("accueil/fermer")
assert w.closed.wait(15)
print("ACCUEIL DU PREMIER DÉMARRAGE OK")
print("FENÊTRES EN VERRE OK")
