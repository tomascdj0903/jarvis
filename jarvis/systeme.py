"""Outils « PC » : état du PC, nettoyage des fichiers temporaires, applis au démarrage de Windows,
presse-papiers, déplacement d'un fichier. Idées reprises d'OpenUltron (Apache 2.0), réécrites sans
dépendance nouvelle (ctypes + registre Windows).
Chaque fonction renvoie une phrase courte, lue à voix haute ou donnée à l'IA."""
import ctypes
import logging
import os
import re
import shutil
import subprocess
import time
import unicodedata
from pathlib import Path

log = logging.getLogger("jarvis")
NO_WINDOW = 0x08000000


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFD", str(t).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _size(n: float) -> str:
    """Taille lisible à voix haute : « 1,2 Go », « 350 Mo »."""
    if n >= 1024 ** 3:
        return f"{n / 1024 ** 3:.1f} Go".replace(".", ",").replace(",0 ", " ")
    if n >= 1024 ** 2:
        return f"{round(n / 1024 ** 2)} Mo"
    return f"{max(1, round(n / 1024))} Ko"


# ---------------------------------------------------------------- état du PC
def _cpu_percent(interval=0.5):
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32

    def times():
        idle, kern, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
            raise OSError("GetSystemTimes")
        v = lambda f: (f.dwHighDateTime << 32) | f.dwLowDateTime  # noqa: E731
        return v(idle), v(kern), v(user)
    i1, k1, u1 = times()
    time.sleep(interval)
    i2, k2, u2 = times()
    total = (k2 - k1) + (u2 - u1)  # le temps « noyau » compte aussi le temps inactif
    return 0.0 if total <= 0 else max(0.0, min(100.0, 100.0 * (1 - (i2 - i1) / total)))


def _memory():
    class MEMSTAT(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    m = MEMSTAT()
    m.dwLength = ctypes.sizeof(MEMSTAT)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        raise OSError("GlobalMemoryStatusEx")
    return m.dwMemoryLoad, m.ullTotalPhys, m.ullTotalPhys - m.ullAvailPhys


# processus système ou de fond : jamais cités comme « ce qui consomme »
QUIET = {"system", "registry", "memory compression", "svchost.exe", "dwm.exe", "csrss.exe", "lsass.exe",
         "services.exe", "wininit.exe", "winlogon.exe", "smss.exe", "fontdrvhost.exe", "msmpeng.exe",
         "searchindexer.exe", "searchhost.exe", "runtimebroker.exe", "sihost.exe", "taskhostw.exe",
         "ctfmon.exe", "conhost.exe", "system idle process", "secure system", "lsaiso.exe", "wudfhost.exe",
         "audiodg.exe", "spoolsv.exe", "explorer.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
         "textinputhost.exe", "widgets.exe", "phoneexperiencehost.exe", "smartscreen.exe", "dllhost.exe",
         "nissrv.exe", "securityhealthservice.exe", "mpdefendercoreservice.exe", "wmiprvse.exe", "tasklist.exe"}
NAMES = {"chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox", "code": "VS Code", "discord": "Discord",
         "spotify": "Spotify", "steam": "Steam", "steamwebhelper": "Steam", "teams": "Teams", "ms-teams": "Teams",
         "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "outlook": "Outlook", "olk": "Outlook",
         "onedrive": "OneDrive", "jarvis": "Jarvis", "python": "Python", "pythonw": "Python", "brave": "Brave",
         "opera": "Opera", "whatsapp": "WhatsApp", "obs64": "OBS", "epicgameslauncher": "Epic Games",
         "msedgewebview2": "Edge WebView"}


def parse_tasklist(csv_text: str) -> dict:
    """Sortie de « tasklist /FO CSV /NH » -> {exe: octets de mémoire, toutes instances additionnées}."""
    out = {}
    for line in csv_text.splitlines():
        cols = re.findall(r'"([^"]*)"', line)
        if len(cols) < 5:
            continue
        digits = re.sub(r"\D", "", cols[4])  # « 123 456 K », « 123,456 K », « 123 456 Ko »…
        if not digits:
            continue
        exe = cols[0].strip().lower()
        out[exe] = out.get(exe, 0) + int(digits) * 1024
    return out


def top_apps(mem: dict, n=3) -> list:
    """[(nom lisible, octets)] des applis qui utilisent le plus de mémoire."""
    grouped = {}
    for exe, b in mem.items():
        if exe in QUIET:
            continue
        stem = exe.removesuffix(".exe")
        name = NAMES.get(stem, stem[:1].upper() + stem[1:])
        grouped[name] = grouped.get(name, 0) + b
    return sorted(grouped.items(), key=lambda kv: -kv[1])[:n]


def status() -> str:
    """Processeur, mémoire, disque système et applis qui consomment le plus."""
    parts = []
    try:
        parts.append(f"Processeur à {round(_cpu_percent())} %")
    except Exception as e:
        log.warning("cpu: %s", e)
    try:
        load, total, used = _memory()
        parts.append(f"mémoire à {load} % ({_size(used)} sur {_size(total)})")
    except Exception as e:
        log.warning("mémoire: %s", e)
    try:
        drive = os.environ.get("SystemDrive", "C:") + "\\"
        du = shutil.disk_usage(drive)
        parts.append(f"disque {drive[0]} : {_size(du.free)} libres sur {_size(du.total)}")
    except Exception as e:
        log.warning("disque: %s", e)
    txt = (", ".join(parts) + ".") if parts else "Je n'arrive pas à lire l'état du PC."
    txt = txt[:1].upper() + txt[1:]
    try:
        r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=15,
                           creationflags=NO_WINDOW)
        top = top_apps(parse_tasklist(r.stdout))
        if top:
            txt += " Ce qui utilise le plus de mémoire : " + ", ".join(f"{n} ({_size(b)})" for n, b in top) + "."
    except Exception as e:
        log.warning("tasklist: %s", e)
    return txt


# ---------------------------------------------------------------- fichiers temporaires
TEMP_DAYS = 7  # même règle que le Nettoyage de disque de Windows : rien de récent n'est touché


def temp_roots() -> list:
    roots = []
    for p in (os.environ.get("TEMP"), os.environ.get("TMP"),
              os.path.join(os.environ.get("LOCALAPPDATA", ""), "Temp") if os.environ.get("LOCALAPPDATA") else None):
        if p and os.path.isdir(p):
            rp = os.path.realpath(p)
            if rp not in roots:
                roots.append(rp)
    return roots


def _reparse(path) -> bool:
    """Lien symbolique ou point de jonction Windows : on ne le suit jamais (on pourrait sortir de Temp)."""
    try:
        st = os.lstat(path)
    except OSError:
        return True
    return os.path.islink(path) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def _old_temp_files(roots, days=TEMP_DAYS, now=None):
    """[(chemin, taille)] des fichiers non modifiés depuis « days » jours, sans suivre aucun lien."""
    limit = (now or time.time()) - days * 86400
    found = []
    for root in roots:
        for d, dirs, files in os.walk(root, followlinks=False):
            if os.path.realpath(d) == root:
                dirs[:] = [x for x in dirs if not x.lower().startswith("jarvis")]  # Jarvis gère les siens
                files = [x for x in files if not x.lower().startswith("jarvis")]
            dirs[:] = [x for x in dirs if not _reparse(os.path.join(d, x))]
            for f in files:
                p = os.path.join(d, f)
                try:
                    if _reparse(p):
                        continue
                    st = os.lstat(p)
                    if st.st_mtime > limit or not os.path.realpath(p).startswith(root + os.sep):
                        continue
                    found.append((p, st.st_size))
                except OSError:
                    pass
    return found


def clean_temp(confirm, roots=None, days=TEMP_DAYS) -> str:
    """Supprime les fichiers temporaires vieux de plus d'une semaine, après confirmation (taille annoncée)."""
    roots = [os.path.realpath(r) for r in roots] if roots is not None else temp_roots()
    files = _old_temp_files(roots, days)
    total = sum(s for _, s in files)
    if total < 1024 * 1024:
        return "Rien à nettoyer : les fichiers temporaires sont déjà propres."
    if not confirm(f"Je peux libérer environ {_size(total)} de fichiers temporaires. Je les supprime ?"):
        return "Nettoyage annulé."
    freed, kept = 0, 0
    for p, s in files:
        try:
            os.remove(p)
            freed += s
        except OSError:
            kept += 1  # fichier utilisé par un programme : on n'y touche pas
    msg = f"{_size(freed)} libérés." if freed else "Je n'ai rien pu supprimer."
    if kept:
        msg += f" {kept} fichier{'s' if kept > 1 else ''} en cours d'utilisation laissé{'s' if kept > 1 else ''} de côté."
    return msg


# ---------------------------------------------------------------- applis au démarrage de Windows
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN32 = r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"


def approved_enabled(data) -> bool:
    """Valeur « StartupApproved » (comme le Gestionnaire des tâches) : 1er octet impair = désactivé."""
    return not data or not (data[0] & 1)


def approved_value(enabled: bool, now=None) -> bytes:
    if enabled:
        return b"\x02" + b"\x00" * 11
    ft = int(((now or time.time()) + 11644473600) * 10_000_000)  # FILETIME (100 ns depuis 1601)
    return b"\x03\x00\x00\x00" + ft.to_bytes(8, "little")


def _startup_folder(common=False):
    base = os.environ.get("PROGRAMDATA" if common else "APPDATA", "")
    sub = r"Microsoft\Windows\Start Menu\Programs\StartUp" if common else r"Microsoft\Windows\Start Menu\Programs\Startup"
    return os.path.join(base, sub) if base else ""


def startup_entries() -> list:
    """[{name, enabled, hive, approved_key, value}] : clés Run (utilisateur, machine) et dossiers Démarrage."""
    import winreg
    out = []
    sources = [(winreg.HKEY_CURRENT_USER, RUN, "Run"), (winreg.HKEY_LOCAL_MACHINE, RUN, "Run"),
               (winreg.HKEY_LOCAL_MACHINE, RUN32, "Run32")]
    for hive, key, appr in sources:
        try:
            with winreg.OpenKey(hive, key) as k:
                i = 0
                while True:
                    try:
                        name, _cmd, _t = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    if name:
                        out.append({"name": name, "hive": hive, "approved_key": APPROVED + "\\" + appr, "value": name})
        except OSError:
            pass
    for common in (False, True):
        folder = _startup_folder(common)
        try:
            for f in os.listdir(folder):
                if f.lower() == "desktop.ini":
                    continue
                out.append({"name": os.path.splitext(f)[0],
                            "hive": winreg.HKEY_LOCAL_MACHINE if common else winreg.HKEY_CURRENT_USER,
                            "approved_key": APPROVED + "\\StartupFolder", "value": f})
        except OSError:
            pass
    for e in out:
        try:
            with winreg.OpenKey(e["hive"], e["approved_key"]) as k:
                data, _ = winreg.QueryValueEx(k, e["value"])
        except OSError:
            data = None
        e["enabled"] = approved_enabled(data)
    return out


def startup_apps() -> str:
    try:
        entries = startup_entries()
    except Exception as e:
        return f"Je n'arrive pas à lire les applis au démarrage : {e}."
    on = sorted({e["name"] for e in entries if e["enabled"]}, key=str.lower)
    off = sorted({e["name"] for e in entries if not e["enabled"]} - set(on), key=str.lower)
    if not on and not off:
        return "Aucune appli ne se lance au démarrage de Windows."
    txt = ("Au démarrage de Windows : " + ", ".join(on) + ".") if on else "Aucune appli active au démarrage."
    if off:
        txt += " Désactivées : " + ", ".join(off) + "."
    return txt


def match_entry(name: str, entries: list):
    """L'entrée la plus proche de « name » (« discord » -> « Discord », « teams » -> « com.squirrel.Teams.Teams »)."""
    want = _norm(name)
    if not want:
        return None

    def words(n):  # « SpotifyWebHelper » -> spotify web helper ; « com.squirrel.Teams » -> com squirrel teams
        return _norm(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", n))
    flat = want.replace(" ", "")
    exact = [e for e in entries if words(e["name"]).replace(" ", "") == flat or _norm(e["name"]).replace(" ", "") == flat]
    if exact:
        return exact[0]
    # chaque mot demandé doit commencer un mot du nom (« steam » ne doit PAS trouver « squirrel.Teams »)
    part = [e for e in entries if all(any(t.startswith(w) for t in words(e["name"]).split()) for w in want.split())]
    return min(part, key=lambda e: len(e["name"])) if part else None


def set_startup(name: str, enabled: bool, confirm=None) -> str:
    """Active ou désactive une appli au démarrage, de façon réversible (comme le Gestionnaire des tâches)."""
    if "jarvis" in _norm(name):
        return "Pour Jarvis lui-même, utilisez « Lancer au démarrage » dans le menu de son icône près de l'horloge."
    import winreg
    try:
        entries = startup_entries()
    except Exception as e:
        return f"Je n'arrive pas à lire les applis au démarrage : {e}."
    e = match_entry(name, entries)
    if not e:
        return f"Je ne trouve pas « {name} » parmi les applis au démarrage."
    if e["enabled"] == enabled:
        return f"{e['name']} est déjà {'activé' if enabled else 'désactivé'} au démarrage."
    if not enabled and confirm and not confirm(f"Je désactive {e['name']} au démarrage de Windows ?"):
        return "Rien n'a été changé."
    try:
        with winreg.CreateKeyEx(e["hive"], e["approved_key"], 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, e["value"], 0, winreg.REG_BINARY, approved_value(enabled))
    except PermissionError:
        return f"{e['name']} est réglé pour tout le PC : il faut les droits administrateur pour le changer."
    except OSError as ex:
        return f"Je n'ai pas pu changer {e['name']} : {ex}."
    return f"{e['name']} {'se lancera' if enabled else 'ne se lancera plus'} au démarrage de Windows."


# ---------------------------------------------------------------- presse-papiers
def _clipboard_raw():
    """(type, contenu) : ("text", str), ("files", [noms]), ("image", None) ou ("empty", None)."""
    from ctypes import wintypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    u.OpenClipboard.argtypes, u.OpenClipboard.restype = [wintypes.HWND], wintypes.BOOL
    u.GetClipboardData.argtypes, u.GetClipboardData.restype = [wintypes.UINT], wintypes.HANDLE
    u.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    k.GlobalLock.argtypes, k.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
    k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    for _ in range(10):  # une autre appli peut tenir le presse-papiers une fraction de seconde
        if u.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise OSError("presse-papiers occupé")
    try:
        if u.IsClipboardFormatAvailable(13):  # CF_UNICODETEXT
            h = u.GetClipboardData(13)
            p = k.GlobalLock(h) if h else None
            if p:
                try:
                    return "text", ctypes.wstring_at(p)
                finally:
                    k.GlobalUnlock(h)
        if u.IsClipboardFormatAvailable(15):  # CF_HDROP : fichiers copiés dans l'Explorateur
            shell = ctypes.windll.shell32
            shell.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
            h = u.GetClipboardData(15)
            n = shell.DragQueryFileW(h, 0xFFFFFFFF, None, 0)
            names = []
            for i in range(min(n, 20)):
                buf = ctypes.create_unicode_buffer(520)
                shell.DragQueryFileW(h, i, buf, 520)
                names.append(os.path.basename(buf.value))
            return "files", names
        if u.IsClipboardFormatAvailable(2) or u.IsClipboardFormatAvailable(8):  # image
            return "image", None
        return "empty", None
    finally:
        u.CloseClipboard()


def read_clipboard(cfg=None, limit=1500) -> str:
    """Contenu du presse-papiers, secrets masqués (pour l'IA : résumer, traduire, expliquer…)."""
    from .privacy import redact
    try:
        kind, data = _clipboard_raw()
    except Exception as e:
        return f"Je n'arrive pas à lire le presse-papiers : {e}."
    if kind == "files":
        return "Le presse-papiers contient des fichiers : " + ", ".join(data) + "."
    if kind == "image":
        return "Le presse-papiers contient une image."
    text = (data or "").strip() if kind == "text" else ""
    if not text:
        return "Le presse-papiers est vide."
    text = redact(text, cfg)
    return text if len(text) <= limit else text[:limit] + " […]"


def clipboard_spoken(cfg=None) -> str:
    """Version lue à voix haute (courte)."""
    txt = read_clipboard(cfg, limit=100000)
    if txt.startswith(("Le presse-papiers", "Je n'arrive pas")):
        return txt
    words = txt.split()
    if len(words) > 60:
        return "Vous avez copié : " + " ".join(words[:60]) + "… Le texte continue, demandez-moi de le résumer."
    return "Vous avez copié : " + txt


# ---------------------------------------------------------------- déplacer un fichier
KNOWN = {"bureau": "Desktop", "documents": "Documents", "telechargements": "Downloads", "musique": "Music",
         "musiques": "Music", "images": "Pictures", "photos": "Pictures", "videos": "Videos", "video": "Videos"}


def _dest_folder(name: str, cfg):
    from . import actions, config
    key = _norm(name)
    key = re.sub(r"^(le |la |les |mes |mon |ma |dossier |le dossier |mon dossier )+", "", key).strip()
    if key in KNOWN:
        return Path(config.known_folder(KNOWN[key]))
    hits = actions._search(key, cfg, dirs_only=True, limit=1)
    return Path(hits[0]) if hits else None


def move_file(name: str, folder: str, cfg, confirm) -> str:
    """Déplace un fichier (trouvé par son nom dans les dossiers autorisés) vers un dossier autorisé.
    Toujours confirmé, jamais d'écrasement."""
    from . import actions
    hits = [h for h in actions._search(name, cfg) if os.path.isfile(h)]
    if not hits:
        return f"Je ne trouve aucun fichier nommé « {name} »."
    dest = _dest_folder(folder, cfg)
    if not dest or not dest.is_dir():
        return f"Je ne trouve aucun dossier nommé « {folder} »."
    # s'il y a plusieurs fichiers de ce nom, on prend celui qui n'est pas déjà dans le dossier visé
    src = Path(next((h for h in hits if Path(h).parent.resolve() != dest.resolve()), hits[0]))
    if not actions._allowed(src, cfg) or not actions._allowed(dest, cfg):
        return "Ce fichier ou ce dossier n'est pas dans les dossiers autorisés."
    if src.parent.resolve() == dest.resolve():
        return f"{src.name} est déjà dans {dest.name}."
    target = dest / src.name
    if target.exists():
        return f"Il y a déjà un fichier {src.name} dans {dest.name} : je ne l'écrase pas."
    if not confirm(f"Je déplace {src.name} vers {dest.name} ?"):
        return "Rien n'a été déplacé."
    shutil.move(str(src), str(target))
    if not target.exists() or src.exists():  # vérifié avant de l'annoncer
        return f"Le déplacement de {src.name} n'a pas marché."
    return f"{src.name} déplacé dans {dest.name}."
