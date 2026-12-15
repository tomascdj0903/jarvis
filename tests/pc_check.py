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
print("OUTILS PC OK")
