"""Test RÉEL sur Windows : une appli Chrome (--app, comme YouTube Music installée) avec une liste de titres.
Jarvis doit trouver « Armistice de Jossman » (titre et artiste dans deux éléments de la même ligne) puis cliquer dessus.
Sans réveil de l'accessibilité, Chrome n'expose rien : c'est exactement le bug vu le 16/11 (« best: rien »)."""
import ctypes
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from jarvis import uiclick  # noqa: E402

d = pathlib.Path(tempfile.mkdtemp())
page = d / "ytm.html"
rows = [("Sec", "Jossman"), ("Limpide", "Owen"), ("Armistice (Live)", "Autre Artiste"), ("Armistice", "Jossman"), ("ODD", "PNL")]
items = "".join(f'<div role="listitem" class="row"><a href="#" onclick="document.title=\'CLIQUE {t} - {a}\';return false">{t}</a>'
                f'<span> {a}</span><span> 3:12</span></div>' for t, a in rows)
carousel = ('<div style="width:300px;overflow:hidden;white-space:nowrap;border:1px solid #ccc">'
            '<div style="display:inline-block;width:240px">Mix rose</div>'
            '<a href="#" style="display:inline-block;width:260px" '
            'onclick="document.title=\'CLIQUE Pistolet\';return false">Pistolet Rose 2 - A COLORS SHOW</a></div>')
# tuiles façon YouTube Music (19/12 : « SANS RÉCOMPENSE » encadré mais pas lancé) : le texte est DANS un lien au nom
# plus long ; et une carte qui n'est pas un lien du tout (seulement un clic JavaScript)
tiles = ('<div class="tile"><a href="#" aria-describedby="t1" onclick="document.title=\'CLIQUE Sans\';return false">'
         '<span id="t1">SANS RÉCOMPENSE</span></a><span> Titre • OENN</span></div>'
         '<div class="tile" onclick="document.title=\'CLIQUE Jamais\'"><span>JAMAIS RENTRÉ - CYPHER</span></div>')
page.write_text(f"<!doctype html><html><head><meta charset=utf-8><title>Test Jarvis</title></head>"
                f"<body><h1>Résultats</h1><div role=list>{items}</div><h2>Carrousel</h2>{carousel}"
                f"<h2>Réécouter</h2>{tiles}</body></html>",
                encoding="utf-8")
chrome = next(p for p in [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                          r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"] if os.path.exists(p))
proc = subprocess.Popen([chrome, f"--app={page.as_uri()}", f"--user-data-dir={d / 'profil'}", "--no-first-run",
                         "--no-default-browser-check", "--window-size=900,700"])
user32 = ctypes.windll.user32


def window(title):
    buf = ctypes.create_unicode_buffer(256)
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, _):
        user32.GetWindowTextW(h, buf, 256)
        if user32.IsWindowVisible(h) and buf.value.startswith(title):
            found.append(h)
        return True
    user32.EnumWindows(cb, 0)
    return found[0] if found else None


hwnd = None
for _ in range(60):
    hwnd = window("Test Jarvis")
    if hwnd:
        break
    time.sleep(0.5)
assert hwnd, "fenêtre Chrome --app introuvable"
time.sleep(2)
print("zones de page Chrome :", uiclick.wake_chrome(hwnd))
ctrl, sc = uiclick.find("la musique armistice de jossman", hwnd=hwnd)
print("trouvé :", ctrl.Name if ctrl else None, round(sc, 2))
try:
    assert ctrl is not None and ctrl.Name.startswith("Armistice") and "Live" not in ctrl.Name, \
        "le titre n'a pas été trouvé dans l'appli Chrome"
    assert sc >= 0.85, f"score trop bas ({sc:.2f}) : Jarvis passerait à la vision"
    user32.SetForegroundWindow(hwnd)
    res = uiclick.click_here("armistice de jossman", (ctrl, sc))
    time.sleep(1)
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, buf, 256)
    print("clic :", res, "| titre de la fenêtre :", buf.value)
    assert buf.value.startswith("CLIQUE Armistice - Jossman"), "le clic n'a pas atteint le bon titre"
    print("CLIC PRÉCIS DANS UNE APPLI CHROME : OK")
    # élément à moitié caché dans un carrousel (cas « Pistolet Rose 2 » du 16/11 : trouvé mais clic à côté)
    ctrl, sc = uiclick.find("pistolet rose 2 a l'ecran", hwnd=hwnd)
    print("carrousel, trouvé :", ctrl.Name if ctrl else None, round(sc, 2))
    assert ctrl is not None and ctrl.Name.startswith("Pistolet Rose 2"), "titre du carrousel introuvable"
    res = uiclick.click_here("pistolet rose 2", (ctrl, sc))
    time.sleep(1)
    user32.GetWindowTextW(hwnd, buf, 256)
    print("clic :", res, "| titre de la fenêtre :", buf.value)
    assert buf.value == "CLIQUE Pistolet", "le titre à moitié caché n'a pas été déclenché"
    print("ÉLÉMENT À MOITIÉ CACHÉ : OK")
    for want, title in (("la musique sans récompense", "CLIQUE Sans"), ("jamais rentré cypher", "CLIQUE Jamais")):
        user32.SetForegroundWindow(hwnd)
        ctrl, sc = uiclick.find(want, hwnd=hwnd)
        print(f"tuile « {want} », trouvé :", ctrl.Name if ctrl else None, ctrl.ControlTypeName if ctrl else "", round(sc, 2))
        assert ctrl is not None and sc >= 0.85, "tuile introuvable"
        res = uiclick.click_here(want, (ctrl, sc), hwnd)
        time.sleep(1)
        user32.GetWindowTextW(hwnd, buf, 256)
        print("clic :", res, "| titre de la fenêtre :", buf.value)
        assert buf.value == title, f"la tuile « {want} » n'a pas été lancée"
    print("TUILES FAÇON YOUTUBE MUSIC : OK")
finally:
    proc.kill()

# ---------- Spotify et Discord (journaux de Nico, 28/12) : pages avec les MÊMES noms de boutons que les vraies applis ----------
from jarvis import discord_app, spotify  # noqa: E402


def appli(title, body):
    f = d / f"{title.split()[0]}.html"
    f.write_text(f"<!doctype html><html lang=fr><head><meta charset=utf-8><title>{title}</title></head><body>{body}</body></html>",
                 encoding="utf-8")
    p = subprocess.Popen([chrome, f"--app={f.as_uri()}", f"--user-data-dir={d / title.split()[0]}", "--no-first-run",
                          "--no-default-browser-check", "--window-size=900,700"])
    for _ in range(80):
        h = window(title)
        if h:
            time.sleep(1.5)
            return p, h
        time.sleep(0.5)
    raise AssertionError(f"fenêtre {title} introuvable")


def titre(h):
    b = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(h, b, 256)
    return b.value


def bouton(nom, effet, extra=""):
    return f'<button aria-label="{nom}" {extra} onclick="document.title=\'{effet}\'">▶</button>'


# la barre du bas (« Lecture ») relancerait l'ANCIENNE musique : elle ne doit jamais être choisie
p1, h1 = appli("Spotify Test", "<h2>Meilleur résultat</h2>" + bouton("Lire Béné de PNL", "JOUE Bene")
               + "".join(bouton(f"Lire {t} de {a}", f"JOUE {t}") for t, a in (("Au DD", "PNL"), ("Béné (Remix)", "DJ Autre"), ("Da", "PNL")))
               + "<footer>" + bouton("Lecture", "ANCIENNE") + "</footer>")
try:
    r = uiclick._run("uimod", __import__("json").dumps({"m": "spotify", "f": "play_cli", "a": {"hwnd": h1, "title": "Béné", "artist": "PNL"}}), 25)
    time.sleep(0.8)
    print("Spotify :", r, "| titre :", titre(h1))
    assert titre(h1) == "JOUE Bene", (r, titre(h1))
    print("SPOTIFY, LE BON BOUTON LIRE : OK")
finally:
    p1.kill()

p2, h2 = appli("Discord Test", '<ul role="tree"><li role="treeitem" tabindex="0" aria-label="Les Potes">P</li>'
               '<li role="treeitem" tabindex="0" aria-label="⋆⁺‧₊☽ Lunaria ☾₊‧⁺⋆" onclick="document.getElementById(\'s\').hidden=false">L</li></ul>'
               '<div id="s" hidden><a href="#" role="button" aria-label="Vocal 1 (salon vocal), 0 utilisateur" onclick="document.title=\'VOCAL 1\';return false">1</a> '
               '<a href="#" role="button" aria-label="Vocal 2 (salon vocal)" onclick="document.title=\'VOCAL 2\';return false">2</a></div>'
               + bouton("Rendre muet", "MUET"))
try:
    call = lambda f, a: uiclick._run("uimod", __import__("json").dumps({"m": "discord_app", "f": f, "a": a}), 25)
    msg = discord_app.join("vocal une", "l'unarrière", call=call, ready=lambda: h2)  # tel que transcrit chez Nico
    time.sleep(0.8)
    print("Discord :", msg, "| titre :", titre(h2))
    if titre(h2) != "VOCAL 1":  # pour comprendre : ce que Windows voit vraiment dans la page
        import uiautomation as _au
        for c, _ in _au.WalkControl(_au.ControlFromHandle(h2), maxDepth=40):
            if c.Name:
                print("   vu :", c.ControlTypeName, repr(c.Name[:60]))
    assert titre(h2) == "VOCAL 1" and "Lunaria" in msg, (msg, titre(h2))
    assert "Je ne trouve pas le serveur" in discord_app.join("vocal 1", "Kaamelott", call=call, ready=lambda: h2)
    msg = discord_app.press("mute", call=call, ready=lambda: h2)
    time.sleep(0.8)
    print("Discord :", msg, "| titre :", titre(h2))
    assert titre(h2) == "MUET" and "coupé" in msg, (msg, titre(h2))
    print("DISCORD, SERVEUR + SALON VOCAL + MICRO : OK")
finally:
    p2.kill()
