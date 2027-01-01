"""Test RÉEL des outils PC sur Windows (lancé par GitHub sur une vraie machine Windows) :
état du PC, applis au démarrage (registre), presse-papiers, nettoyage de Temp, déplacement d'un fichier,
tâche répétée d'extinction (vraie commande Windows, puis annulée)."""
import os
import subprocess
import sys
import tempfile
import time
import winreg

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import systeme as S  # noqa: E402

yes = lambda q: print("   confirmation demandée :", q) or True  # noqa: E731

# 1. état du PC
st = S.status()
print("1. état du PC :", st)
assert st.startswith("Processeur à ") and "mémoire à " in st and "libres sur" in st, st
assert "Ce qui utilise le plus de mémoire" in st, st

# 2. applis au démarrage : une fausse appli dans HKCU\...\Run, désactivée puis réactivée comme le Gestionnaire des tâches
NAME = "ZorgTestApp"
with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, S.RUN, 0, winreg.KEY_SET_VALUE) as k:
    winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, r'"C:\Windows\notepad.exe"')
try:
    e = S.match_entry("zorg test app", S.startup_entries())
    assert e and e["name"] == NAME and e["enabled"], e
    print("2. au démarrage :", S.startup_apps())
    print("   ", S.set_startup("zorg test app", False, yes))
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, S.APPROVED + r"\Run") as k:
        data, kind = winreg.QueryValueEx(k, NAME)
    assert kind == winreg.REG_BINARY and data[0] == 3 and len(data) == 12, data
    assert not S.match_entry("zorg", S.startup_entries())["enabled"]
    assert "Désactivées : " in S.startup_apps() and NAME in S.startup_apps().split("Désactivées : ")[1]
    assert "déjà désactivé" in S.set_startup("zorg test app", False, yes)
    print("   ", S.set_startup("ZorgTestApp", True))
    assert S.match_entry("zorg", S.startup_entries())["enabled"]
    assert "Je ne trouve pas" in S.set_startup("appli qui n'existe pas du tout", False, yes)
    assert "Jarvis" in S.set_startup("jarvis", False, yes)
finally:
    for key in (S.RUN, S.APPROVED + r"\Run"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, NAME)
        except OSError:
            pass

# 3. presse-papiers (texte avec un code SMS masqué, puis des fichiers)
def ps(cmd):
    subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", cmd], check=True)
ps("Set-Clipboard -Value 'Mon code de vérification est 482913, merci'")
got = S.read_clipboard()
print("3. presse-papiers :", got)
assert got == "Mon code de vérification est [masqué], merci", got
assert S.clipboard_spoken() == "Vous avez copié : Mon code de vérification est [masqué], merci"
f = os.path.join(tempfile.gettempdir(), "zorg_copie.txt")
open(f, "w").write("x")
ps(f"Set-Clipboard -Path '{f}'")
got = S.read_clipboard()
print("   fichiers :", got)
assert got == "Le presse-papiers contient des fichiers : zorg_copie.txt.", got

# 4. nettoyage de Temp (dossiers Temp réels de la machine)
roots = S.temp_roots()
print("4. dossiers Temp :", roots)
d = os.path.join(roots[0], "zorg_vieux")
os.makedirs(d, exist_ok=True)
old = os.path.join(d, "vieux.bin")
open(old, "wb").write(b"x" * (3 * 1024 * 1024))
t = time.time() - 30 * 86400
os.utime(old, (t, t))
recent = os.path.join(d, "recent.bin")
open(recent, "wb").write(b"x" * 1024)
msg = S.clean_temp(yes)
print("   ", msg)
assert not os.path.exists(old) and os.path.exists(recent), msg
assert "libérés" in msg, msg

# 5. déplacer un fichier entre deux dossiers autorisés
base = tempfile.mkdtemp()
os.makedirs(os.path.join(base, "Projets", "Archives"))
src = os.path.join(base, "Projets", "Rapport_Final.txt")
open(src, "w").write("rapport")
cfg = {"allowed_folders": [base]}
asked = []
msg = S.move_file("rapport final", "archives", cfg, lambda q: asked.append(q) or True)
print("5. déplacement :", msg, asked)
assert os.path.exists(os.path.join(base, "Projets", "Archives", "Rapport_Final.txt")) and not os.path.exists(src), msg
assert asked == ["Je déplace Rapport_Final.txt vers Archives ?"], asked
open(src, "w").write("autre")
assert "je ne l'écrase pas" in S.move_file("rapport final", "archives", cfg, yes)
assert "Je ne trouve aucun fichier" in S.move_file("zzzz introuvable", "archives", cfg, yes)
# 6. tâche répétée « tous les soirs à 22h, éteins l'ordi » : vraie commande d'arrêt Windows, puis « annule l'arrêt »
import datetime as dt  # noqa: E402
from pathlib import Path  # noqa: E402
from jarvis import taches as T  # noqa: E402
from jarvis import router as R  # noqa: E402

T.FILE = Path(tempfile.mkdtemp()) / "taches.json"
R.route.confirm = yes
said = []
try:
    msg = R.route("Hey Jarvis, tous les soirs à 22h éteins l'ordi")
    print("6. tâche :", msg)
    assert msg.startswith("C'est programmé : tous les jours à 22 h, éteindre l'ordinateur"), msg
    day = dt.date.today()
    T._save([dict(T.load()[0], last_run=None)])
    due = T.due(dt.datetime.combine(day, dt.time(22, 0, 5)))
    assert len(due) == 1, due
    T.run(due[0], said.append, lambda m, s=0: None)
    print("   Jarvis dit :", said[-1])
    # un arrêt est bien programmé : Windows refuse d'en programmer un second (erreur 1190)
    again = subprocess.run(["shutdown", "/s", "/t", "300"], capture_output=True)
    print("   second arrêt refusé par Windows :", again.returncode)
    assert again.returncode != 0, "aucun arrêt programmé par la tâche"
    print("   ", R.route("annule l'arrêt"))
    left = subprocess.run(["shutdown", "/a"], capture_output=True)
    print("   plus rien à annuler :", left.returncode)
    assert left.returncode != 0, "l'arrêt n'a pas été annulé"
    assert T.due(dt.datetime.combine(day, dt.time(22, 3))) == []  # une seule fois par jour
    print("   ", R.route("quelles sont mes tâches"))
    assert R.route("supprime la tâche de 22h") == "Tâche supprimée." and T.load() == []
finally:
    subprocess.run(["shutdown", "/a"], capture_output=True)  # sécurité : jamais d'extinction de la machine de test
    del R.route.confirm

# 7. index des fichiers : VRAIE analyse de tous les disques de la machine, puis recherche à la voix (approximative)
import sqlite3  # noqa: E402
from jarvis import fichiers as F, config as C  # noqa: E402
docs = C.known_folder("Documents")
plant = [os.path.join(docs, "Cours Jarvis Test", "Rapport_Stage_v3_FINAL.docx"),
         os.path.join(docs, "Exposé Histoire Révolution.pptx")]
for p in plant:
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").write("x")
F.DB = type(F.DB)(tempfile.mkdtemp()) / "fichiers.db"
F.OPENS = F.DB.with_name("ouverts.json")
roots = F.default_roots(C.load())
t0 = time.time()
n = F.scan(C.load(), pause=0)
took = time.time() - t0
print(f"7. index des fichiers : {n} noms appris en {took:.0f} s sur {roots}")
assert n > 1000 and took < 900, (n, took)
con = sqlite3.connect(str(F.DB))
bad = con.execute("SELECT COUNT(*) FROM f WHERE lower(path) LIKE '%\\windows\\system32\\%' "
                  "OR lower(path) LIKE '%\\appdata\\%' OR lower(path) LIKE '%\\program files%'").fetchone()[0]
con.close()
assert bad == 0, f"{bad} fichiers système indexés"
t0 = time.time()
h = F.find("mon rapport de stade")
print(f"   « mon rapport de stade » -> {h[0]['path'] if h else None} ({(time.time() - t0) * 1000:.0f} ms)")
assert h and h[0]["path"].lower() == plant[0].lower(), h
h = F.find("expose histoire revolution", "powerpoint")
assert h and h[0]["path"].lower() == plant[1].lower(), h
print("   ", F.where("rapport de stage"))
opened = []
F._startfile = opened.append
R.route.confirm = lambda q: True
print("   ", R.route("ouvre mon exposé d'histoire sur la révolution"))
assert opened and opened[-1].lower() == plant[1].lower(), opened
del R.route.confirm
for p in plant:
    os.remove(p)

# 8. feuille de route : appli lancée PUIS vérifiée, fenêtres ouvertes, « reviens à la fenêtre d'avant »,
#    « lis ce texte » (vraie reconnaissance de texte de Windows), sorties audio
from jarvis import actions as A, fenetres as FN, ocr as O  # noqa: E402
TK = ("import tkinter as t; r=t.Tk(); r.title('Jarvis Test Lecture'); r.geometry('1100x300+80+80');"
      "t.Label(r, text='Bonjour Nico\\nles devoirs de maths sont pour jeudi', font=('Segoe UI', 36), bg='white').pack(fill='both', expand=1);"
      "r.mainloop()")
before = A._hwnds()
pa = subprocess.Popen([sys.executable, "-c", TK])
ok = A._verify_launch("jarvis test lecture", before, wait=15)
print("8. fenêtre de test lancée et vue :", ok)
assert ok
time.sleep(1)
txt = O.screen_text(window=True)
print("   texte lu :", txt.replace("\n", " | "))
assert "devoirs" in txt.lower() and "jeudi" in txt.lower(), txt
print("   lecture à voix haute :", O.read_screen())
before = A._hwnds()
pb = subprocess.Popen(["notepad.exe"])
ok = A._verify_launch("notepad", before, wait=15)
print("   Bloc-notes lancé et vu :", ok)
assert ok
time.sleep(1)
lw = FN.list_windows()
print("  ", lw)
assert "Bloc-notes" in lw and "Jarvis Test Lecture" in lw, lw
back = FN.previous_window()
print("  ", back)
assert back.startswith("Retour sur") and "Jarvis Test Lecture" in back, back
time.sleep(1)
import ctypes  # noqa: E402
fg = ctypes.windll.user32.GetForegroundWindow()
buf = ctypes.create_unicode_buffer(256)
ctypes.windll.user32.GetWindowTextW(fg, buf, 256)
print("   fenêtre devant maintenant :", buf.value)
assert buf.value == "Jarvis Test Lecture", buf.value
pa.kill(); pb.kill()
print("   sorties audio :", FN.list_outputs())
print("   « mets le son sur le casque » :", FN.set_output("casque"))

# 9. audit du 28/12 : volume relu après réglage, extinction VRAIMENT programmée puis annulée par « stop »
from jarvis import annuler as AN, router as RT  # noqa: E402
lvl = FN.master_volume()
print("9. volume lu :", lvl)
if lvl is not None:
    print("  ", A.set_volume(30), "| relu :", FN.master_volume())
    assert abs(FN.master_volume() - 30) <= 2
    print("  ", AN.undo(), "| relu :", FN.master_volume())
    assert abs(FN.master_volume() - lvl) <= 2
RT.route.confirm = lambda q: True
try:
    r = RT.route("Éteins l'ordinateur dans 60 minutes")
    print("  ", r)
    assert r.startswith("Arrêt dans 60 minutes"), r
    r = RT.route("Stop !")
    print("   « Stop ! » :", r)
    assert r == "Arrêt annulé.", r
    r = A.system("cancel_shutdown")
    print("   plus rien à annuler :", r)
    assert r == "Aucun arrêt n'était prévu.", r
finally:
    subprocess.run(["shutdown", "/a"], capture_output=True)
print("EXTINCTION ANNULÉE PAR « STOP » OK")

# 10. « lance Discord et Steam » ouvrait Spotify (Nico, 31/12) : deux VRAIES applis ouvertes puis fermées, même mal transcrit
A.scan_apps()
S32 = os.path.join(os.environ["SystemRoot"], "System32")
APPS2 = {"notepad": "notepad.exe", "paint": "mspaint.exe", "character map": "charmap.exe", "wordpad": "wordpad.exe"}
for n, exe in (("notepad", "notepad.exe"), ("character map", "charmap.exe")):
    if n not in A._APPS and os.path.exists(os.path.join(S32, exe)):
        A._APPS[n] = os.path.join(S32, exe)
two = [n for n in APPS2 if n in A._APPS][:2]
print("10. deux applis de ce PC :", two)
assert len(two) == 2, two
musics = []
real_play, A.play_music = A.play_music, lambda *a, **k: musics.append(a) or "MUSIQUE"
running = lambda: {w[1] for w in A._windows()}


def wait_for(want, there):
    for _ in range(40):
        if all((APPS2[n] in running()) == there for n in want):
            return True
        time.sleep(0.5)
    return False


try:
    for phrase in ("Lance {0} est {1}", "ouvre {0}, {1} s'il te plaît"):
        r = RT.route(phrase.format(*two))
        print("  ", phrase.format(*two), "->", r)
        assert wait_for(two, True) and not musics, (r, musics, running())
        r = RT.route("ferme {0} et aussi {1}".format(*two))
        print("   ferme les deux ->", r)
        assert wait_for(two, False), (r, running())
    r = RT.route("Annule ça")
    print("   « Annule ça » rouvre la dernière fermée ->", r)
    assert wait_for(two[1:], True), r
finally:
    A.play_music = real_play
    for exe in APPS2.values():
        subprocess.run(["taskkill", "/F", "/IM", exe], capture_output=True)
print("DEUX APPLIS OUVERTES ET FERMÉES, JAMAIS UNE MUSIQUE OK")

# 11. un seul endroit pour parler à Windows (outils.py) : accents, apostrophes, presse-papiers, capture copiée (jamais copiée avant le 01/01/2027)
from jarvis import outils as OU, notifs as NO, updater as UP  # noqa: E402
text = "Élève à 5 € — l'été « d'accord » 100 % $env:PATH `test`\nligne 2 ☀️"
assert OU.set_clipboard(text), "presse-papiers"
kind, back = S._clipboard_raw()
assert kind == "text" and back.replace("\r\n", "\n") == text, (kind, back)
got = OU.powershell("Write-Output $env:JARVIS_MOT", mot="l'été à « Nice » $(1+1) ; exit")
assert got.returncode == 0 and got.stdout.strip() == "l'été à « Nice » $(1+1) ; exit", (got.stdout, got.stderr)
t0 = time.time()
assert OU.run(["ping", "-n", "30", "127.0.0.1"], timeout=2).returncode == -1 and time.time() - t0 < 10, "limite de temps"
assert OU.run(["programme_absent_zorg"]).returncode == -1
said = A.screenshot()
print("11. capture :", said)
assert "copiée" in said and S._clipboard_raw()[0] == "image", "la capture doit être dans le presse-papiers"
NO._state["warned"] = 0
print("   notifications lues :", len(NO.recent()), "| base présente :", NO.db_path().exists(), "| lecture impossible :", bool(NO._state.get("warned")))
# désinstallation : un nom Windows accentué (« Léane ») laissait tout en place
fake = Path(tempfile.mkdtemp()) / "Léane & Cie" / "Jarvis"
data = fake.parent / "données é"
for x in (fake, Path(f"{fake}.prev"), data):
    x.mkdir(parents=True)
    (x / "fichier é.txt").write_text("x")
line, env = UP.remove_command(fake, data)
subprocess.Popen(line, env=env, cwd=tempfile.gettempdir(), creationflags=0x08000000, close_fds=True)
for _ in range(40):
    if not any(x.exists() for x in (fake, Path(f"{fake}.prev"), data)):
        break
    time.sleep(0.5)
assert not any(x.exists() for x in (fake, Path(f"{fake}.prev"), data)), "dossiers pas effacés"
print("OUTILS WINDOWS (accents, presse-papiers, capture, désinstallation) OK")
print("OUTILS PC OK")
