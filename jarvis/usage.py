"""Temps passé sur les applis : « combien de temps j'ai joué à Brawlhalla aujourd'hui ? », « mon temps d'écran ».

Toutes les 5 s, Jarvis note quelle appli est au premier plan, sauf si personne ne touche au PC depuis 2 min
(un jeu ou une vidéo en plein écran compte quand même). Seuls les NOMS d'applis sont gardés, jamais les titres
de fenêtres (ils peuvent contenir un objet de mail ou un nom de document). Fichier %APPDATA%\\Jarvis\\usage.json,
35 jours, jamais envoyé. Désactivable dans Réglages → Vie privée."""
import datetime as dt
import json
import logging
import re
import threading
import time
import unicodedata

from . import config

log = logging.getLogger("jarvis")
FILE = config.APP_DIR / "usage.json"
INTERVAL = 5
IDLE_LIMIT = 120
KEEP_DAYS = 35
IGNORE = {"jarvis", "lockapp", "searchhost", "shellexperiencehost", "startmenuexperiencehost", "applicationframehost",
          "textinputhost", "searchui", "dwm", "python", "pythonw", "", "idle", "system"}
NAMES = {"chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox", "opera": "Opera", "brave": "Brave",
         "discord": "Discord", "spotify": "Spotify", "code": "VS Code", "explorer": "l'Explorateur",
         "steam": "Steam", "steamwebhelper": "Steam", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint",
         "outlook": "Outlook", "olk": "Outlook", "ms-teams": "Teams", "teams": "Teams", "notion": "Notion",
         "whatsapp": "WhatsApp", "telegram": "Telegram", "vlc": "VLC", "obs64": "OBS", "epicgameslauncher": "Epic Games",
         "riotclientux": "Riot", "leagueclientux": "League of Legends", "league of legends": "League of Legends",
         "valorant-win64-shipping": "Valorant", "fortniteclient-win64-shipping": "Fortnite",
         "robloxplayerbeta": "Roblox", "minecraft": "Minecraft", "javaw": "Minecraft", "cmd": "l'invite de commandes",
         "windowsterminal": "le Terminal", "notepad": "le Bloc-notes", "photos": "Photos", "calculatorapp": "la Calculatrice",
         "systemsettings": "les Paramètres", "taskmgr": "le Gestionnaire des tâches"}
_lock = threading.Lock()
_data = None
_dirty = [0]


def pretty(exe: str) -> str:
    stem = re.sub(r"\.exe$", "", (exe or "").lower())
    return NAMES.get(stem) or stem[:1].upper() + stem[1:]


def _norm(t):
    t = "".join(c for c in unicodedata.normalize("NFD", str(t).lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"^(l'|le |la |les )", "", t)).strip()


def _load():
    global _data
    if _data is None:
        try:
            _data = config.read_json(FILE, dict, dict)
        except OSError:
            _data = {}
    return _data


def _save():
    data = _load()
    cut = (dt.date.today() - dt.timedelta(days=KEEP_DAYS)).isoformat()
    for k in [k for k in data if k < cut]:
        del data[k]
    config.write_json(FILE, data, indent=None)
    _dirty[0] = 0


def add(app: str, seconds: float, day: dt.date = None):
    """Ajoute du temps à une appli (nom lisible)."""
    if not app:
        return
    with _lock:
        d = _load().setdefault((day or dt.date.today()).isoformat(), {})
        d[app] = round(d.get(app, 0) + seconds, 1)
        _dirty[0] += 1
        if _dirty[0] >= 12:  # écrit sur le disque toutes les minutes environ
            _save()


def flush():
    with _lock:
        if _dirty[0]:
            _save()


# ---------------------------------------------------------------- Windows
def foreground():
    """(nom de l'exe au premier plan, plein écran ?) — Windows uniquement."""
    import ctypes
    from ctypes import wintypes
    user32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return "", False
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = ""
    h = k32.OpenProcess(0x1000, False, pid.value)
    if h:
        buf = ctypes.create_unicode_buffer(512)
        n = wintypes.DWORD(512)
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            exe = buf.value.rsplit("\\", 1)[-1]
        k32.CloseHandle(h)
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    full = (r.right - r.left) >= user32.GetSystemMetrics(0) and (r.bottom - r.top) >= user32.GetSystemMetrics(1)
    return exe, full


def idle_seconds() -> float:
    import ctypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    li = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li))
    return max(0, (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000.0)


def sample(fg=foreground, idle=idle_seconds):
    """Un relevé : l'appli à compter maintenant, ou None (personne devant le PC, écran verrouillé…)."""
    exe, full = fg()
    stem = re.sub(r"\.exe$", "", (exe or "").lower())
    if stem in IGNORE:
        return None
    if idle() > IDLE_LIMIT and not full:
        return None
    return pretty(exe)


def start(cfg):
    """Toujours lancé : la case des Réglages est relue à chaque relevé (avant, la cocher ne servait qu'au redémarrage suivant)."""
    def run():
        last = time.time()
        while True:
            time.sleep(INTERVAL)
            now = time.time()
            gap, last = now - last, now
            try:
                if cfg.get("track_usage", True) and gap < INTERVAL * 3:  # PC en veille entre deux relevés : rien
                    add(sample(), gap)
            except Exception:
                log.debug("temps d'écran", exc_info=True)
    threading.Thread(target=run, daemon=True, name="usage").start()
    import atexit
    atexit.register(flush)


# ---------------------------------------------------------------- réponses
def _dur(s: float) -> str:
    m = int(round(s / 60))
    if m < 1:
        return "moins d'une minute"
    h, m = divmod(m, 60)
    if not h:
        return f"{m} min"
    return f"{h} h {m:02d}" if m else f"{h} h"


def _days(when: str):
    t = _norm(when or "aujourd'hui")
    today = dt.date.today()
    if "hier" in t:
        return [today - dt.timedelta(days=1)], "hier"
    if "semaine" in t or "7 jours" in t:
        return [today - dt.timedelta(days=i) for i in range(7)], "ces 7 derniers jours"
    return [today], "aujourd'hui"


def totals(days):
    out = {}
    with _lock:
        data = _load()
        for d in days:
            for app, s in data.get(d.isoformat(), {}).items():
                out[app] = out.get(app, 0) + s
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def summary(when="aujourd'hui") -> str:
    days, label = _days(when)
    tot = totals(days)
    tot = {a: s for a, s in tot.items() if s >= 60}
    if not tot:
        return f"Je n'ai rien compté {label}." + ("" if config.load().get("track_usage", True) else
                                                   " Le suivi est désactivé dans les Réglages.")
    total = sum(tot.values())
    top = ", ".join(f"{a} {_dur(s)}" for a, s in list(tot.items())[:5])
    return f"Temps d'écran {label} : {_dur(total)}. Surtout {top}."


def app_time(name: str, when="aujourd'hui") -> str:
    days, label = _days(when)
    tot = totals(days)
    want = _norm(name)
    hit = [(a, s) for a, s in tot.items() if want and (want in _norm(a) or _norm(a) in want)]
    if not hit:
        name = name.strip()
        return f"Je n'ai pas vu {name[:1].upper() + name[1:]} {label}."
    app, s = max(hit, key=lambda x: x[1])
    return f"Vous avez passé {_dur(s)} sur {app} {label}."
