"""Test RÉEL de l'installateur Jarvis-Setup.exe sur Windows (lancé par GitHub) :
installation silencieuse, raccourcis, entrée « Applications installées », auto-test du Jarvis installé,
réinstallation par-dessus un Jarvis ouvert, désinstallation (réglages gardés par défaut)."""
import os
import subprocess
import sys
import time
import winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from jarvis import __version__  # noqa: E402

SETUP = ROOT / "Jarvis-Setup.exe"
APP = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Jarvis"
APPDATA = Path(os.environ["APPDATA"])
KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\JarvisAssistant_is1"
LNKS = {"menu Démarrer": APPDATA / r"Microsoft\Windows\Start Menu\Programs\Jarvis.lnk",
        "démarrage avec Windows": APPDATA / r"Microsoft\Windows\Start Menu\Programs\Startup\Jarvis.lnk",
        "Bureau": Path(os.environ["USERPROFILE"]) / "Desktop" / "Jarvis.lnk"}


def reg():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            return {n: winreg.QueryValueEx(k, n)[0] for n in ("DisplayName", "DisplayVersion", "InstallLocation",
                                                               "UninstallString")}
    except OSError:
        return None


def install(label):
    t0 = time.time()
    r = subprocess.run([str(SETUP), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/TASKS=desktopicon,startup",
                        f"/LOG={ROOT / ('setup_' + label + '.log')}"], timeout=600)
    print(f"   {label} : code {r.returncode} en {time.time() - t0:.0f} s")
    assert r.returncode == 0, (label, r.returncode)


assert SETUP.exists(), SETUP
print(f"1. Jarvis-Setup.exe : {SETUP.stat().st_size / 1e6:.0f} Mo")
if len(sys.argv) > 1:  # capture de la première page de l'installateur (ce que voit l'utilisateur au double-clic)
    from PIL import ImageGrab
    w = subprocess.Popen([str(SETUP)])
    time.sleep(6)
    os.makedirs(sys.argv[1], exist_ok=True)
    ImageGrab.grab().save(os.path.join(sys.argv[1], "installateur.png"))
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(w.pid)], capture_output=True)
    subprocess.run(["taskkill", "/F", "/IM", "Jarvis-Setup.tmp"], capture_output=True)
    time.sleep(2)
    print("   capture : installateur.png")
install("installation")
assert (APP / "Jarvis.exe").exists() and (APP / "unins000.exe").exists(), list(APP.iterdir())[:10]
for name, lnk in LNKS.items():
    assert lnk.exists(), f"raccourci {name} absent : {lnk}"
print("   raccourcis : " + ", ".join(LNKS))
info = reg()
print("   Applications installées :", info)
assert info and info["DisplayVersion"] == __version__ and info["DisplayName"] == "J.A.R.V.I.S.", info
assert os.path.normcase(info["InstallLocation"].rstrip("\\")) == os.path.normcase(str(APP)), info

# 2. le Jarvis installé fonctionne (tout est bien embarqué)
p = subprocess.run([str(APP / "Jarvis.exe"), "--selftest", "--offline"], timeout=300)
out = (APP / "selftest.txt").read_text(encoding="utf-8", errors="replace")
print("2. auto-test du Jarvis installé :", out.strip().splitlines()[-1])
assert p.returncode == 0, out
(APP / "selftest.txt").unlink()

# 3. après une mise à jour automatique, Windows affiche la nouvelle version
from jarvis import updater  # noqa: E402
sys.frozen, real_exe = True, sys.executable
sys.executable = str(APP / "Jarvis.exe")
try:
    assert updater.sync_installed_version("9.9.9") and reg()["DisplayVersion"] == "9.9.9"
    assert updater.sync_installed_version(__version__) and reg()["DisplayVersion"] == __version__
finally:
    sys.executable = real_exe
    del sys.frozen
print("3. version affichée par Windows suivie après mise à jour : OK")

# 4. réinstaller alors que Jarvis est ouvert : il est fermé puis remplacé
(APPDATA / "Jarvis").mkdir(exist_ok=True)
marker = APPDATA / "Jarvis" / "test_reglages.txt"
marker.write_text("mes réglages")
running = subprocess.Popen([str(APP / "Jarvis.exe")], cwd=str(APP))
time.sleep(8)
print("4. Jarvis ouvert pendant la réinstallation :", running.poll() is None)


def titres():
    import ctypes
    from ctypes import wintypes
    u, out = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _):
        n = u.GetWindowTextLengthW(h)
        if n and u.IsWindowVisible(h):
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            out.append(b.value)
        return True
    u.EnumWindows(cb, 0)
    return out


# 2.2.35 plantait au lancement (boîte « Unhandled exception in script ») et ce test ne le voyait pas :
# le processus restait vivant derrière la boîte d'erreur. On regarde maintenant les fenêtres ouvertes.
t = titres()
crash = [x for x in t if "unhandled exception" in x.lower() or "failed to execute" in x.lower()]
assert running.poll() is None and not crash, f"Jarvis a planté au lancement : {crash}"
assert any("J.A.R.V.I.S" in x for x in t), f"aucune fenêtre de Jarvis : {t}"
print("   fenêtres :", [x for x in t if "J.A.R.V.I.S" in x])
install("réinstallation")
time.sleep(2)
assert running.poll() is not None, "l'ancien Jarvis n'a pas été fermé"
assert (APP / "Jarvis.exe").exists() and reg()["DisplayVersion"] == __version__

# 4 bis. Jarvis offert : « cadeau.jarvis » posé à côté de l'installateur (clé USB) est recopié dans %APPDATA%\Jarvis
import shutil
import tempfile
gift_dir = Path(tempfile.mkdtemp()) / "Cadeau Test"
gift_dir.mkdir()
shutil.copy2(SETUP, gift_dir / "Jarvis-Setup.exe")
gift = '{"jarvis_cadeau": 1, "values": {"user_name": "Test"}, "message": "", "de": "", "source": "ci"}'
(gift_dir / "cadeau.jarvis").write_text(gift, encoding="utf-8")
copied = APPDATA / "Jarvis" / "cadeau.jarvis"
r = subprocess.run([str(gift_dir / "Jarvis-Setup.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=600)
assert r.returncode == 0, r.returncode
assert copied.exists() and copied.read_text(encoding="utf-8") == gift, "cadeau.jarvis non recopié par l'installateur"
copied.unlink()
print("4 bis. cadeau posé à côté de l'installateur : recopié pour Jarvis OK")

# 4 ter. Jarvis offert en UN SEUL fichier : le cadeau est collé à la fin de l'installateur, qui doit toujours marcher
from jarvis import cadeau  # noqa: E402
solo_dir = Path(tempfile.mkdtemp()) / "Cadeau de Noël"
solo_dir.mkdir()
ok, msg = cadeau.prepare({"user_name": "Léo", "groq_api_key": "gsk_test", "message": "Joyeux Noël", "code": True}, None, desktop=solo_dir,
                         download=lambda url, dest, up=None: shutil.copy2(SETUP, dest), cfg={"install_id": "ci"})
assert ok, msg
solo = solo_dir / "Jarvis-Léo.exe"
import re  # noqa: E402
code = re.search(r"le code (\d{4} \d{4})", msg).group(1)
assert b"gsk_test" not in solo.read_bytes()[-200_000:], "clé lisible dans le cadeau"
assert [x.name for x in solo_dir.iterdir()] == [solo.name], list(solo_dir.iterdir())
r = subprocess.run([str(solo), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=600)
assert r.returncode == 0, r.returncode
assert copied.exists() and copied.read_text(encoding="utf-8") == cadeau.embedded(solo), "cadeau non sorti de l'installateur"
chez_leo = {}
codes = iter(["1111 1111", code])  # un mauvais code, puis le bon
assert cadeau.apply(chez_leo, paths=[copied], save=lambda c: None, ask=lambda de, err: next(codes))["name"] == "Léo" and not copied.exists()
assert chez_leo["groq_api_key"] == "gsk_test"
install("sans_cadeau")  # l'installateur normal : aucun cadeau inventé
assert not copied.exists()
print("4 ter. cadeau DANS l'installateur (un seul fichier) : installé et réglé OK")

# 5. désinstallation (comme depuis « Applications installées ») : programme, raccourcis et entrée retirés,
#    réglages GARDÉS (réponse par défaut « Non » : on peut réinstaller sans tout refaire)
r = subprocess.run([str(APP / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=300)
for _ in range(60):  # le désinstalleur se relance depuis un dossier temporaire : on attend qu'il ait fini
    if not APP.exists() and reg() is None:
        break
    time.sleep(1)
print("5. désinstallation : code", r.returncode, "| dossier restant :", APP.exists(), "| entrée Windows :", reg())
assert not APP.exists(), list(APP.iterdir())
assert reg() is None
for name, lnk in LNKS.items():
    assert not lnk.exists(), f"raccourci {name} resté"
assert marker.exists(), "les réglages ont été effacés sans qu'on le demande"
marker.unlink()
print("INSTALLATEUR OK")
