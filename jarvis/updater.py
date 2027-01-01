"""Mises à jour automatiques depuis les Releases GitHub."""
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import requests

from . import __version__, config

REPO = "tomascdj0903/jarvis"
API = f"https://api.github.com/repos/{REPO}/releases/latest"


def _v(s: str):
    return tuple(int(x) for x in s.lstrip("vV").split(".") if x.isdigit())


def cleanup_temp():
    """Supprime les dossiers de mise à jour des fois précédentes (~350 Mo chacun)."""
    import shutil
    cur = Path(sys.executable).resolve()
    import time
    if updating():
        return
    for d in Path(tempfile.gettempdir()).glob("jarvis_upd_*"):
        try:
            # jamais le dossier d'où l'on s'exécute, ni une mise à jour récente (peut-être en cours)
            if d not in cur.parents and time.time() - d.stat().st_mtime > 3600:
                shutil.rmtree(d, ignore_errors=True)
        except Exception:
            pass


def exe_machine(path) -> str:
    """Processeur visé par un .exe (en-tête PE) : « x64 », « ARM64 » ou « x86 »."""
    import struct
    with open(path, "rb") as f:
        f.seek(0x3C)
        pe = struct.unpack("<I", f.read(4))[0]
        f.seek(pe + 4)
        mach = struct.unpack("<H", f.read(2))[0]
    return {0x8664: "x64", 0xAA64: "ARM64", 0x14C: "x86"}.get(mach, hex(mach))


def native_arm64() -> bool:
    """Vrai si Windows tourne sur un processeur ARM64 (même si ce Jarvis est la version x64 émulée)."""
    try:
        import ctypes
        pm, nm = ctypes.c_ushort(), ctypes.c_ushort()
        k = ctypes.windll.kernel32
        if k.IsWow64Process2(k.GetCurrentProcess(), ctypes.byref(pm), ctypes.byref(nm)):
            return nm.value == 0xAA64
    except Exception:
        pass
    return False


def check():
    """Renvoie (version, url_zip, notes) si une version plus récente existe, sinon None.
    check.failed = True quand GitHub n'a pas pu être joint (None ne veut alors PAS dire « à jour »)."""
    check.failed = False
    try:
        r = requests.get(API, timeout=8, headers={"Accept": "application/vnd.github+json"})
        if r.status_code != 200:
            check.failed = True
            return None
        d = r.json()
        tag = d.get("tag_name", "")
        if not tag or _v(tag) <= _v(__version__):
            return None
        assets = d.get("assets", [])
        arm = native_arm64() and any(a["name"] == "Jarvis-Windows-ARM64.pkg" for a in assets)
        want = "Jarvis-Windows-ARM64.pkg" if arm else "Jarvis-Windows.zip"
        # nom EXACT : jamais la version d'un autre processeur
        zips = [a for a in assets if a["name"] == want]
        sums = [a for a in assets if a["name"] == zips[0]["name"] + ".sha256"] if zips else []
        if zips:
            url = zips[0]["browser_download_url"]
            check.sha_url = sums[0]["browser_download_url"] if sums else None
            check.light = False
            check.tag = tag
            light = None if arm else _light_asset(assets)
            if light:  # mêmes bibliothèques qu'ici : seulement le code (quelques Mo au lieu du gros zip)
                url, check.sha_url, check.light = light[0], light[1], True
            return tag, url, (d.get("body") or "")[:400]
    except Exception:
        check.failed = True
    return None


check.failed = False
check.light = False
check.tag = ""
LIGHT_ZIP = "Jarvis-Windows-code.zip"


def local_deps() -> str:
    """Empreinte des bibliothèques de CE Jarvis (deps.txt écrit à la publication), '' si inconnue."""
    try:
        return (Path(sys.executable).parent / "deps.txt").read_text(encoding="ascii").strip()
    except OSError:
        return ""


def _light_asset(assets):
    """(url_zip, url_sha) du paquet léger si ses bibliothèques sont EXACTEMENT celles de ce PC, sinon None."""
    if not getattr(sys, "frozen", False):
        return None
    mine = local_deps()
    by = {a["name"]: a["browser_download_url"] for a in assets}
    if not mine or not all(n in by for n in (LIGHT_ZIP, LIGHT_ZIP + ".sha256", "Jarvis-Windows-code.deps")):
        return None
    try:
        theirs = requests.get(by["Jarvis-Windows-code.deps"], timeout=10).text.strip()
    except Exception:
        return None
    return (by[LIGHT_ZIP], by[LIGHT_ZIP + ".sha256"]) if theirs == mine else None


CACHE = Path(os.environ.get("APPDATA", tempfile.gettempdir())) / "Jarvis" / "maj"


def _cached(url) -> Path:
    import hashlib
    return CACHE / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".zip")


def _sha_ok(path, sha_url) -> bool:
    if not sha_url:
        return True
    import hashlib
    want = requests.get(sha_url, timeout=15).text.split()[0].strip().lower()
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest() == want


def _download(url, dest, progress=lambda p: None):
    part = Path(str(dest) + ".part")
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0)) or 1
        done = 0
        with open(part, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
                done += len(chunk)
                progress(done / total)
    os.replace(part, dest)


def prefetch() -> bool:
    """Télécharge EN AVANCE (en arrière-plan, Jarvis ouvert) la mise à jour qui existe : au prochain démarrage,
    l'installation est immédiate. Vérifiée par SHA-256 ; l'ancien téléchargement est effacé."""
    if not getattr(sys, "frozen", False):
        return False
    info = check()
    if not info:
        return False
    dest = _cached(info[1])
    if dest.exists():
        return True
    CACHE.mkdir(parents=True, exist_ok=True)
    for old in CACHE.glob("*.zip*"):
        try:
            old.unlink()
        except OSError:
            pass
    _download(info[1], dest)
    if not _sha_ok(dest, getattr(check, "sha_url", None)):
        dest.unlink()
        return False
    _log(f"mise à jour {info[0]} téléchargée en avance ({'légère' if check.light else 'complète'})")
    return True


def install(url: str, progress=lambda p: None) -> bool:
    """Télécharge le zip, puis remplace le dossier de l'exe et relance Jarvis.
    Ne fonctionne que pour la version .exe (en mode script, utiliser git pull)."""
    if not getattr(sys, "frozen", False):
        return False
    app_dir = Path(sys.executable).parent
    tmp = Path(tempfile.mkdtemp(prefix="jarvis_upd_"))
    zpath = tmp / "jarvis.zip"
    sha_url = getattr(check, "sha_url", None)
    pre = _cached(url)
    if pre.exists():  # déjà téléchargée en avance (prefetch) : rien à attendre
        import shutil
        shutil.move(str(pre), zpath)
        progress(1.0)
    else:
        _download(url, zpath, progress)
    # contrôle d'intégrité : le fichier reçu doit être exactement celui publié
    if not _sha_ok(zpath, sha_url):
        raise RuntimeError("fichier de mise à jour corrompu ou modifié (somme SHA-256 différente) — annulé")
    new = build_new(zpath, tmp, app_dir, light=getattr(check, "light", False))
    # sécurité : le .exe téléchargé doit pouvoir tourner sur CE processeur
    m = exe_machine(new / "Jarvis.exe")
    if m == "ARM64" and not native_arm64():
        raise RuntimeError("la mise à jour reçue est pour processeur ARM (Snapdragon), pas pour ce PC — annulée")
    # Le NOUVEAU Jarvis.exe (dans le dossier temporaire) fait lui-même le remplacement :
    # plus de script PowerShell (souvent bloqué par l'antivirus), et le dossier cible n'est pas verrouillé.
    flags = 0x00000008 | 0x00000200 | 0x08000000  # détaché, nouveau groupe, sans fenêtre
    args = [str(new / "Jarvis.exe"), "--apply-update", str(new), str(app_dir), str(os.getpid())]
    try:
        subprocess.Popen(args, creationflags=flags | 0x01000000, close_fds=True)  # + sortie du job parent
    except OSError:
        subprocess.Popen(args, creationflags=flags, close_fds=True)
    return True


def build_new(zpath, tmp, app_dir, light=False) -> Path:
    """Dossier complet de la nouvelle version. Paquet léger : copie du Jarvis actuel + le nouveau code par-dessus
    (le nouvel exe doit pouvoir se tester lui-même avec ses bibliothèques avant de remplacer quoi que ce soit)."""
    import shutil
    tmp = Path(tmp)
    with zipfile.ZipFile(zpath) as z:
        z.extractall(tmp / "new")
    new = tmp / "new"
    inner = [p for p in new.iterdir() if p.is_dir()]
    if len(inner) == 1 and (inner[0] / "Jarvis.exe").exists():
        new = inner[0]
    if light:
        full = tmp / "full" / "Jarvis"
        shutil.copytree(app_dir, full, ignore=shutil.ignore_patterns("selftest.txt"))
        shutil.copytree(new, full, dirs_exist_ok=True)
        new = full
    return new


LOG = Path(os.environ.get("APPDATA", tempfile.gettempdir())) / "Jarvis" / "update.log"
LOCK = Path(os.environ.get("APPDATA", tempfile.gettempdir())) / "Jarvis" / "updating.lock"


def updating() -> bool:
    """Vrai si une mise à jour est en train de s'installer (verrou de moins de 10 minutes)."""
    import time
    try:
        return LOCK.exists() and time.time() - LOCK.stat().st_mtime < 600
    except OSError:
        return False


def _kill_installed(dst: Path):
    """Ferme TOUS les Jarvis lancés depuis le dossier d'installation (sauf ce processus)."""
    ps = ("Get-Process -Name Jarvis -ErrorAction SilentlyContinue | "
          f"Where-Object {{ $_.Id -ne {os.getpid()} -and $_.Path -and $_.Path.StartsWith($env:JARVIS_DOSSIER, 'OrdinalIgnoreCase') }} | "
          "Stop-Process -Force -ErrorAction SilentlyContinue")
    from . import outils
    outils.powershell(ps, timeout=30, dossier=f"{dst}\\")


def _log(msg):
    import datetime
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def apply_update(src: str, dst: str, pid: str):
    """Exécuté par le nouveau Jarvis.exe : attend la fermeture de l'ancien, copie, relance."""
    import ctypes
    import shutil
    import time
    src, dst = Path(src), Path(dst)
    _log(f"application de la mise à jour {src} -> {dst}")
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    LOCK.write_text(str(os.getpid()))  # contrôle ok : simple marqueur
    try:
        return _apply(src, dst, pid)
    finally:
        try:
            LOCK.unlink()
        except OSError:
            pass


def _apply(src, dst, pid):
    import ctypes
    import shutil
    import time
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
    if h:
        k32.WaitForSingleObject(h, 20000)
        k32.CloseHandle(h)
    _kill_installed(dst)
    time.sleep(1.5)
    # 1. le nouveau Jarvis se teste lui-même AVANT de remplacer quoi que ce soit
    from . import outils
    t = outils.run([str(src / "Jarvis.exe"), "--selftest", "--offline"], timeout=240)  # (trop lent ou bloqué par l'antivirus : -1,
    if t.returncode != 0:                                       # jamais d'erreur ici, sinon Jarvis restait fermé après la mise à jour)
        _log(f"auto-test de la nouvelle version ÉCHOUÉ (code {t.returncode}) : mise à jour annulée")
        subprocess.Popen([str(dst / "Jarvis.exe")], cwd=str(dst), creationflags=0x00000008, close_fds=True)
        return False
    # 2. sauvegarde de la version actuelle (retour arrière possible)
    backup = dst.parent / (dst.name + ".prev")
    try:
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        shutil.copytree(dst, backup)
    except Exception as e:
        _log(f"sauvegarde impossible : {e}")
        backup = None
    last = None
    for attempt in range(15):
        try:
            _kill_installed(dst)  # au cas où Jarvis aurait été relancé entre-temps
            shutil.copytree(src, dst, dirs_exist_ok=True)
            _log("mise à jour installée")
            subprocess.Popen([str(dst / "Jarvis.exe")], cwd=str(dst), creationflags=0x00000008, close_fds=True)
            return True
        except Exception as e:
            last = e
            _log(f"essai {attempt + 1} : {e}")
            time.sleep(2)
    _log(f"ÉCHEC : {last}")
    if backup and backup.exists():  # 3. retour à la version précédente
        try:
            _kill_installed(dst); time.sleep(1)
            shutil.copytree(backup, dst, dirs_exist_ok=True)
            _log("version précédente restaurée")
            subprocess.Popen([str(dst / "Jarvis.exe")], cwd=str(dst), creationflags=0x00000008, close_fds=True)
        except Exception as e:
            _log(f"restauration impossible : {e}")
    import tkinter as tk
    from tkinter import messagebox
    r = tk.Tk(); r.withdraw()
    messagebox.showerror("J.A.R.V.I.S.", f"La mise à jour n'a pas pu remplacer les fichiers :\n{last}\n\n"
                         f"Dossier : {dst}\nJournal : {LOG}")
    return False


def rollback() -> bool:
    """Revient à la version précédente (menu « Revenir à la version précédente »)."""
    import shutil
    if not getattr(sys, "frozen", False):
        return False
    dst = Path(sys.executable).parent
    backup = dst.parent / (dst.name + ".prev")
    if not (backup / "Jarvis.exe").exists():
        return False
    tmp = Path(tempfile.mkdtemp(prefix="jarvis_upd_"))
    shutil.copytree(backup, tmp / "Jarvis")
    args = [str(tmp / "Jarvis" / "Jarvis.exe"), "--apply-update", str(tmp / "Jarvis"), str(dst), str(os.getpid())]
    subprocess.Popen(args, creationflags=0x00000008 | 0x00000200 | 0x08000000, close_fds=True)
    return True


UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\JarvisAssistant_is1"


def sync_installed_version(version: str) -> bool:
    """Installé avec Jarvis-Setup.exe : après une mise à jour automatique, « Applications installées » de Windows
    affiche la bonne version. Ne fait rien pour une version dézippée à la main."""
    if not getattr(sys, "frozen", False) or os.name != "nt":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            loc = winreg.QueryValueEx(k, "InstallLocation")[0]
            if os.path.normcase(os.path.abspath(loc)).rstrip("\\") != os.path.normcase(str(Path(sys.executable).parent)):
                return False
            if winreg.QueryValueEx(k, "DisplayVersion")[0] != version:
                winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, version)
                winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "J.A.R.V.I.S.")
            return True
    except OSError:
        return False


def uninstall():
    """Désinstallation : démarrage auto, raccourcis, réglages et programme."""
    import shutil
    appdata = Path(os.environ.get("APPDATA", ""))
    for lnk in (appdata / r"Microsoft\Windows\Start Menu\Programs\Startup\Jarvis.lnk",
                appdata / r"Microsoft\Windows\Start Menu\Programs\Jarvis.lnk",
                Path(config.known_folder("Desktop")) / "Jarvis.lnk"):
        try:
            lnk.unlink()
        except OSError:
            pass
    shutil.rmtree(appdata / "Jarvis", ignore_errors=True)
    if getattr(sys, "frozen", False):
        line, env = remove_command(Path(sys.executable).parent, appdata / "Jarvis")
        subprocess.Popen(line, env=env, cwd=tempfile.gettempdir(), creationflags=0x08000000, close_fds=True)


def remove_command(app: Path, data: Path):
    """(commande, variables) qui efface le programme une fois Jarvis fermé. Les dossiers passent par des variables : avec un fichier .bat,
    « C:\\Users\\Léane » devenait illisible (accents) et rien n'était effacé."""
    unins = app / "unins000.exe"
    wait = "ping -n 4 127.0.0.1 >nul"
    # installé avec Jarvis-Setup.exe : le vrai désinstalleur (retire aussi l'entrée de Windows)
    act = ('"%JARVIS_UNINS%" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART' if unins.exists() else
           'rmdir /s /q "%JARVIS_APP%" & rmdir /s /q "%JARVIS_APP%.prev"')
    return (f'cmd /d /s /c "{wait} & {act} & rmdir /s /q "%JARVIS_DATA%""',
            {**os.environ, "JARVIS_APP": str(app), "JARVIS_UNINS": str(unins), "JARVIS_DATA": str(data)})
