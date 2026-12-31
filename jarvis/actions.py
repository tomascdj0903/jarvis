"""Tout ce que Jarvis sait faire sur le PC. Chaque fonction renvoie un texte court
que le cerveau utilise pour formuler sa réponse."""
import logging
import re
import ctypes
import datetime
import os
import subprocess
import time
import webbrowser
from pathlib import Path

from . import annuler, config

log = logging.getLogger("jarvis")
user32 = ctypes.windll.user32 if os.name == "nt" else None

# ---------- Premier plan ----------
BROWSERS = ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe")


def _windows():
    """[(hwnd, exe, titre)] des fenêtres visibles."""
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    res = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            h = k32.OpenProcess(0x1000, False, pid.value)
            exe = ""
            if h:
                buf = ctypes.create_unicode_buffer(512); n = wintypes.DWORD(512)
                if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                    exe = buf.value.rsplit("\\", 1)[-1].lower()
                k32.CloseHandle(h)
            t = ctypes.create_unicode_buffer(512); user32.GetWindowTextW(hwnd, t, 512)
            res.append((hwnd, exe, t.value))
        return True
    user32.EnumWindows(cb, 0)
    return res  # ordre Z : la plus récemment active en premier


def _force_front(hwnd):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    # astuce Alt : Windows autorise alors le changement de premier plan
    user32.keybd_event(0x12, 0, 0, 0); user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)


def bring_to_front(exes=BROWSERS, title_hint="", delay=1.2, tries=6):
    """Met au premier plan la fenêtre qui vient d'être ouverte (navigateur ou appli)."""
    import threading

    def run():
        time.sleep(delay)
        for _ in range(tries):
            try:
                wins = [w for w in _windows() if (not exes or w[1] in exes)
                        and (not title_hint or title_hint.lower() in w[2].lower())]
                if wins:
                    _force_front(wins[0][0])
                    if user32.GetForegroundWindow() == wins[0][0]:
                        return
            except Exception:
                return
            time.sleep(0.6)
    threading.Thread(target=run, daemon=True).start()


# ---------- Vérifier avant de dire « c'est fait » ----------
on_problem = None  # app : prévient (bulle + voix) quand une action vérifiée après coup a échoué


def _problem(text):
    log.warning("vérification : %s", text)
    try:
        if on_problem:
            on_problem(text)
    except Exception:
        log.exception("vérification")


def _hint_words(key):
    import unicodedata
    k = "".join(c for c in unicodedata.normalize("NFD", key.lower()) if unicodedata.category(c) != "Mn")
    return [w for w in re.split(r"[^a-z0-9]+", k) if len(w) >= 3] or [k]


def _new_window(before, key):
    """Fenêtre apparue depuis le lancement, qui ressemble à l'appli (titre ou nom du programme)."""
    import unicodedata
    words = _hint_words(key)
    fresh = []
    for hwnd, exe, title in _windows():
        if hwnd in before or exe == "jarvis.exe":
            continue
        hay = "".join(c for c in unicodedata.normalize("NFD", (title + " " + exe).lower()) if unicodedata.category(c) != "Mn")
        if any(w in hay for w in words):
            return hwnd
        fresh.append(hwnd)
    return fresh[0] if len(fresh) == 1 else None


def _verify_launch(key, before, wait=4.0, later=30.0):
    """True si une fenêtre de l'appli est apparue (et mise devant). Sinon on continue à surveiller en arrière-plan
    et on prévient seulement si elle n'arrive jamais."""
    import threading
    end = time.time() + wait
    while time.time() < end:
        time.sleep(0.4)
        try:
            h = _new_window(before, key)
        except Exception:
            return True  # impossible de vérifier : on ne crie pas au loup
        if h:
            _force_front(h)
            return True

    def watch():
        stop = time.time() + later
        while time.time() < stop:
            time.sleep(1.0)
            try:
                h = _new_window(before, key)
            except Exception:
                return
            if h:
                _force_front(h)
                return
        _problem(f"{key} ne s'est toujours pas affiché. Il est peut-être réduit près de l'horloge, "
                 "ou son lancement a échoué.")
    threading.Thread(target=watch, daemon=True).start()
    return False


def _hwnds():
    try:
        return {w[0] for w in _windows()}
    except Exception:
        return set()


def open_url(url: str):
    import webbrowser
    webbrowser.open(url)
    bring_to_front()


# ---------- Touches média / volume ----------
VK = {
    "next": 0xB0, "previous": 0xB1, "stop": 0xB2, "play_pause": 0xB3,
    "mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF,
}


def _press(vk: int, times: int = 1):
    for _ in range(times):
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 2, 0)
        time.sleep(0.03)


def media(action: str) -> str:
    if action not in ("next", "previous", "stop", "play_pause"):
        return "Action média inconnue."
    _press(VK[action])
    return {"next": "Piste suivante.", "previous": "Piste précédente.",
            "stop": "Lecture arrêtée.", "play_pause": "Lecture/pause basculée."}[action]


def _level(value=None):
    """Volume lu (et réglé) directement auprès de Windows ; None si ce n'est pas possible."""
    if os.name != "nt":
        return None
    from . import fenetres
    return fenetres.master_volume(value)


def volume(action: str, steps: int = 5) -> str:
    if action == "mute":
        _press(VK["mute"])
        annuler.push("le son coupé", lambda: _press(VK["mute"]))
        return "Son coupé/rétabli."
    if action in ("up", "down"):
        n = max(1, min(int(steps), 50))
        before = _level()
        if before is not None:
            want = max(0, min(100, before + (2 * n if action == "up" else -2 * n)))
            now = _level(want)
            if now is None or abs(now - want) > 3:
                return "Je n'ai pas réussi à changer le volume."
            annuler.push("le volume", lambda: f"Volume remis à {_level(before)} %.")
            return f"Volume à {now} %." + (" C'est le maximum." if now >= 100 else " C'est le minimum." if now <= 0 else "")
        _press(VK["volume_" + action], n)
        other = "down" if action == "up" else "up"
        annuler.push("le volume", lambda: _press(VK["volume_" + other], n))
        return f"Volume {'augmenté' if action == 'up' else 'baissé'}."
    return "Action volume inconnue."


def set_volume(percent: int) -> str:
    """Volume exact : 50 crans vers le bas (0 %), puis remontée (1 cran = 2 %)."""
    p = max(0, min(100, int(percent)))
    before = _level()
    if before is not None:
        now = _level(p)
        if now is None or abs(now - p) > 3:  # relu après coup : jamais « réglé » sans l'être
            return "Je n'ai pas réussi à régler le volume."
        annuler.push("le volume", lambda: f"Volume remis à {_level(before)} %.")
        return f"Volume réglé à {now if abs(now - p) > 1 else p} %."
    _press(VK["volume_down"], 50)
    _press(VK["volume_up"], round(p / 2))
    return f"Volume réglé à {p} %."


def _lum():
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightness).CurrentBrightness"],
                       capture_output=True, text=True, creationflags=0x08000000)
    try:
        return int((r.stdout or "").split()[0])
    except (ValueError, IndexError):
        return None


def set_brightness(percent: int, undo=True) -> str:
    """Luminosité de l'écran intégré (portable) via WMI. Les écrans externes ne sont pas pilotables ainsi."""
    p = max(0, min(100, int(percent)))
    before = _lum() if undo else None
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)"
                        f".WmiSetBrightness(1,{p})"], capture_output=True, text=True, creationflags=0x08000000)
    if r.returncode != 0 or "Exception" in (r.stderr or ""):
        return "Impossible de régler la luminosité de cet écran."
    if before is not None:
        annuler.push("la luminosité", lambda: set_brightness(before, undo=False))
    return f"Luminosité réglée à {p} %."


def brightness(direction: str, step: int = 20) -> str:
    """« Monte / baisse la luminosité » : lit la valeur actuelle (WMI) et ajoute ou retire 20 %."""
    now = _lum()
    if now is None:
        return "Impossible de régler la luminosité de cet écran."
    return set_brightness(now + (step if direction == "up" else -step))


# ---------- Applications ----------
_APPS: dict[str, str] = {}
_ALTS: dict[str, list] = {}   # nom -> toutes les cibles trouvées (raccourci, appli Store…), essayées dans l'ordre


def scan_apps() -> dict:
    """Indexe les raccourcis du menu Démarrer, du Bureau (même déplacé dans OneDrive), de la barre des tâches, les
    applis du Store, les applis web installées et les jeux (Steam, Epic)."""
    from . import config, jeux
    pins = Path(os.environ.get("APPDATA", "")) / r"Microsoft\Internet Explorer\Quick Launch\User Pinned"
    roots = [
        Path(os.environ.get("ProgramData", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
        Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
        Path(config.known_folder("Desktop")),  # chez Nico, le Bureau est dans OneDrive : Spotify « introuvable »
        Path.home() / "Desktop",
        Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop",
        pins / "TaskBar", pins / "StartMenu",  # « le Spotify qui est dans ma barre des tâches »
    ]
    apps, alts = {}, {}
    for root in dict.fromkeys(roots):
        if root.exists():
            for p in root.rglob("*"):
                if p.suffix.lower() in (".lnk", ".url") and "uninstall" not in p.stem.lower() \
                        and "désinstaller" not in p.stem.lower():
                    # « Call of Duty®.url » : jeu Steam (on lance son numéro, on saura s'il a vraiment démarré)
                    k = re.sub(r"[®™©]", "", re.sub(r" - (raccourci|shortcut)( \(\d+\))?$", "", p.stem.lower())).strip()
                    tgt = (jeux.url_target(p) if p.suffix.lower() == ".url" else "") or str(p)
                    apps.setdefault(k, tgt)
                    alts.setdefault(k, []).append(tgt)
    try:  # Jeux Steam, sur tous les disques
        for name, appid in jeux.steam_games().items():
            apps[re.sub(r"[®™©]", "", name.lower()).strip()] = f"steam://rungameid/{appid}"
    except Exception:
        log.exception("jeux Steam")
    # Jeux Epic Games
    man = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / r"Epic\EpicGamesLauncher\Data\Manifests"
    if man.exists():
        import json
        for item in man.glob("*.item"):
            try:
                d = json.loads(item.read_text(encoding="utf-8", errors="ignore"))
                if d.get("DisplayName") and d.get("AppName"):
                    apps.setdefault(d["DisplayName"].lower(),
                                    f"com.epicgames.launcher://apps/{d['AppName']}?action=launch&silent=true")
            except Exception:
                pass
    # Applis du Microsoft Store / Xbox (WhatsApp, Netflix, Minecraft…)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
                            "Get-StartApps | ForEach-Object { $_.Name + '|' + $_.AppID }"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
                           creationflags=0x08000000)
        for line in r.stdout.splitlines():
            if "|" in line and "!" not in line:  # appli classique ou appli web installée (Chrome / Edge)
                nm, aid = line.rsplit("|", 1)
                k, aid = nm.strip().lower(), aid.strip()
                if k and aid and not aid.lower().startswith(("http:", "https:")) \
                        and not re.search(r"uninstall|désinstaller|\.(?:txt|html?|pdf|chm|url)$", f"{k} {aid.lower()}"):
                    tgt = f"shell:AppsFolder\\{aid}"
                    apps.setdefault(k, tgt)
                    alts.setdefault(k, []).append(tgt)
            elif "|" in line:  # AppID des applis Store
                nm, aid = line.rsplit("|", 1)
                k, tgt = nm.strip().lower(), f"shell:AppsFolder\\{aid.strip()}"
                apps[k] = tgt                         # l'appli Store enregistrée passe avant un vieux raccourci
                alts.setdefault(k, []).insert(0, tgt)
    except Exception:
        pass
    for k, proto in (("spotify", "spotify"), ("steam", "steam"), ("discord", "discord")):
        # installée d'une façon inhabituelle, sans raccourci : Windows sait quand même l'ouvrir par son lien « spotify: »
        if not any(k in name for name in apps) and _protocol(proto):
            apps[k] = {"steam": "steam://open/main", "discord": "discord://-/"}.get(k, f"{proto}:")
    _APPS.clear()
    _APPS.update(apps)
    _ALTS.clear()
    _ALTS.update(alts)
    return apps


def _protocol(name: str) -> bool:
    """Un programme installé s'occupe-t-il des liens « name: » ?"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, name) as k:
            winreg.QueryValueEx(k, "URL Protocol")
        for sub in (rf"{name}\shell\open\command", rf"{name}\shell"):
            try:
                winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, sub))
                return True
            except OSError:
                pass
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\{name}"):
            return True  # appli du Store
    except (ImportError, OSError):
        return False


_scanned = [0.0]


def _rescan() -> bool:
    """Appli introuvable : elle a peut-être été installée depuis le démarrage de Jarvis. Liste refaite (au plus toutes
    les 20 s). True si elle a changé."""
    if time.time() - _scanned[0] < 20:
        return False
    _scanned[0] = time.time()
    before = set(_APPS)
    try:
        scan_apps()
    except Exception:
        log.exception("liste des applis")
        return False
    new = set(_APPS) - before
    if new:
        log.info("applis nouvelles : %s", ", ".join(sorted(new))[:200])
    return bool(new)


def _find_app(name: str):
    if not _APPS:
        scan_apps()
    n = name.lower().strip()
    if n in _APPS:
        return n, _APPS[n]
    words = [w for w in n.split() if len(w) > 1]
    from . import jeux
    if jeux.norm(n) in jeux.SHORT:  # « cod » = Call of Duty, jamais Visual Studio Code
        k = jeux.match(n, list(_APPS))
        return (k, _APPS[k]) if k else (None, None)

    def has(w, k):  # au DÉBUT d'un mot : « ell » n'est pas dans « powershell »
        return re.search(rf"(?<!\w){re.escape(w)}", k)
    cands = [k for k in _APPS if has(n, k)] or ([k for k in _APPS if all(has(w, k) for w in words)] if words else [])
    if cands:
        best = min(cands, key=len)
        return best, _APPS[best]
    return None, None


def _sounds_app(n: str):
    """« dis corde » -> « discord » (installé). D'abord les sons proches parmi les applis installées (sans IA),
    puis les noms proposés par l'IA, gardés SEULEMENT s'ils sont installés. None si rien de sûr."""
    from . import sons
    names = list(_APPS)
    key, score = sons.closest(n, names, 0.8)
    if key:
        log.info("appli : « %s » sonne comme « %s » (%.2f)", n, key, score)
        return key

    # appli DÉCRITE (« le truc des appels vidéo » -> Teams) : là, l'IA a le droit de proposer un nom qui sonne autrement
    described = re.match(r"^(?:le |la |l'|mon |un )?(?:truc|machin|chose|logiciel|programme|appli\w*|outil|site)\b", n)
    if len(n.split()) > (8 if described else 4):
        return None  # une phrase entière n'est pas un nom d'appli mal entendu

    def installed(h):
        h = h.lower().strip()
        if len(h) < 3:
            return None
        key = h if h in _APPS else _find_app(h)[0] or sons.closest(h, names, 0.9)[0]
        # l'IA propose, mais ça doit RESSEMBLER à ce qui a été dit (Nico, 29/12 : une musique demandée ouvrait PowerShell)
        if key and not described and max(sons.sounds_like(n, h), sons.sounds_like(n, key)) < 0.5:
            log.info("hypothèse écartée (ne ressemble pas) : %s", key)
            return None
        return key
    return sons.verified(n, "appli", installed)[1]


def _sim(a: str, b: str) -> float:
    """Proportion des mots de « a » présents dans « b » (accents et ponctuation ignorés)."""
    wa = [w for w in _norm_txt(a).split() if len(w) > 1]
    wb = set(_norm_txt(b).split())
    if not wa:
        return 0.0
    hit = sum(1 for w in wa if w in wb or any(x.startswith(w[:5]) for x in wb if len(w) >= 5))
    return hit / len(wa)


def switch_window(name: str):
    """Passe sur une fenêtre déjà ouverte (barre des tâches) dont le titre correspond. None si aucune."""
    best, score = None, 0.0
    for hwnd, exe, title in _windows():
        if exe in ("jarvis.exe",) or not title:
            continue
        sc = _sim(name, title)
        if sc > score:
            best, score = (hwnd, title), sc
    if best and score >= 0.99:
        _force_front(best[0])
        return f"Fenêtre « {best[1][:60]} » affichée."
    return None


def _bookmarks():
    """[(nom, url)] des favoris Chrome, Edge et Brave (tous profils)."""
    import json
    out = []
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    for base in ("Google/Chrome", "Microsoft/Edge", "BraveSoftware/Brave-Browser"):
        for f in (local / base / "User Data").glob("*/Bookmarks"):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            stack = list(data.get("roots", {}).values())
            while stack:
                n = stack.pop()
                if isinstance(n, dict):
                    if n.get("type") == "url":
                        out.append((n.get("name", ""), n.get("url", "")))
                    stack.extend(n.get("children", []))
    return out


def open_bookmark(name: str):
    best, score = None, 0.0
    for title, url in _bookmarks():
        sc = _sim(name, title)
        if sc > score:
            best, score = (title, url), sc
    if best and score >= 0.99 and best[1].startswith(("http://", "https://")):
        open_url(best[1])
        return f"Favori « {best[0][:60]} » ouvert."
    return None


# Services web connus : ouverts directement, jamais confondus avec autre chose
WEB_APPS = {
    "youtube music": "https://music.youtube.com", "yt music": "https://music.youtube.com",
    "youtube musique": "https://music.youtube.com",
    "youtube": "https://www.youtube.com", "deezer": "https://www.deezer.com",
    "google": "https://www.google.com", "google images": "https://images.google.com", "google maps": "https://maps.google.com",
    "maps": "https://maps.google.com", "wikipedia": "https://fr.wikipedia.org",
    "spotify web": "https://open.spotify.com", "netflix": "https://www.netflix.com",
    "prime video": "https://www.primevideo.com", "disney": "https://www.disneyplus.com",
    "twitch": "https://www.twitch.tv", "gmail": "https://mail.google.com",
    "google drive": "https://drive.google.com", "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai", "instagram": "https://www.instagram.com",
    "whatsapp web": "https://web.whatsapp.com", "github": "https://github.com",
    "soundcloud": "https://soundcloud.com", "canva": "https://www.canva.com",
    "planning partage": "https://planning-partage-xi.vercel.app", "planning partagé": "https://planning-partage-xi.vercel.app",
}


def _launch(target: str):
    if str(target).startswith("shell:"):
        subprocess.Popen(["explorer.exe", target])
    else:
        os.startfile(target)


def _launch_app(key: str, target: str):
    """Lance l'appli ; si la cible est cassée (raccourci d'une ancienne version), essaie les autres."""
    last = None
    if key.startswith("roblox") and "studio" not in key:  # son raccourci pointe vers une version effacée
        from . import jeux
        if jeux.launch_roblox():
            return
    for t in [target] + [x for x in _ALTS.get(key, []) if x != target]:
        try:
            _launch(t)
            return
        except OSError as e:
            last = e
    raise last


BROWSER_SUFFIX = (" - google chrome", " - microsoft edge", " - brave", " - opera", " - mozilla firefox", " — mozilla firefox")
APP_ALIASES = [(r"\byoutube musique\b", "youtube music"), (r"\byt music\b", "youtube music"), (r"\byou tube\b", "youtube"),
               (r"^(l'application|l'appli|l'app|le logiciel|le programme|le jeu|application|appli) ", "")]


def app_windows(name: str):
    """Fenêtres d'APPLI (pas un onglet de navigateur) dont le titre contient « name », la plus récente d'abord."""
    want = name.lower()
    out = []
    try:
        wins = _windows()
    except Exception:
        return []
    for hwnd, exe, title in wins:
        t = title.lower()
        if not t or exe == "jarvis.exe" or t.endswith(BROWSER_SUFFIX):
            continue
        if want in t or t == want or _sim(name, title) >= 0.99:
            out.append(hwnd)
    return out


def focus_app(name: str):
    """Si l'appli est déjà ouverte : on l'affiche au lieu d'en ouvrir une 2e. Message, ou None."""
    wins = app_windows(name)
    if not wins:
        return None
    if user32.IsIconic(wins[0]):
        user32.ShowWindow(wins[0], 9)
    _force_front(wins[0])
    return f"{name} affiché."


GAME_LINKS = ("steam://rungameid", "steam://run", "com.epicgames")


def _launch_game(key: str, target: str) -> str:
    from . import jeux
    try:
        return jeux.launch(key, target)
    except OSError:
        return f"Impossible de lancer {key} : Steam ou Epic Games ne répond pas."


def open_app(name: str) -> str:
    import webbrowser
    n = name.lower().strip().removesuffix(".").strip()
    for a, b in APP_ALIASES:
        n = re.sub(a, b, n).strip()
    if n.count(",") >= 2:
        return "Donnez-moi une seule application à ouvrir."
    if not _APPS:
        scan_apps()
    if n in _APPS:                       # 1. appli installée, nom exact
        shown = focus_app(n)             #    déjà ouverte : on l'affiche, on n'en ouvre pas une 2e
        if shown:
            return shown
        if str(_APPS[n]).startswith(GAME_LINKS):
            return _launch_game(n, _APPS[n])
        before = _hwnds()
        try:
            _launch_app(n, _APPS[n])
        except OSError:
            return f"Impossible de lancer {n} : son raccourci semble cassé, réinstallez l'application."
        return f"{n} ouvert." if _verify_launch(n, before) else f"{n} se lance…"
    m = re.search(r"^(.+?) (?:sur|avec|dans|via) (youtube music|yt music|youtube|spotify|deezer)$", n)
    if m:  # « PNL sur YouTube » demandé comme appli par l'IA : c'est de la musique
        svc = {"yt music": "youtube_music", "youtube music": "youtube_music"}.get(m.group(2), m.group(2))
        from .musique import play_music
        return play_music(m.group(1), svc)
    site = re.sub(r"^(le site |le |la |l')", "", n)
    if site in WEB_APPS:                 # 2. service web connu, nom EXACT uniquement
        open_url(WEB_APPS[site]); return f"{site.title()} ouvert."
    key, target = _find_app(n)           # 3. appli installée, nom approché
    if not target:                       #    jeu dit autrement : « cod », « gta 5 », « colle of duty »
        from . import jeux
        key = jeux.match(n, [k for k, t in _APPS.items() if str(t).startswith(GAME_LINKS)] +
                         [k for k in _APPS if jeux.is_known(k)])
        target = _APPS.get(key) if key else None
    if target and focus_app(key):
        return f"{key} affiché."
    if not target:
        # 4. fenêtre déjà ouverte (onglet actif, document…), 5. favori du navigateur
        found = switch_window(n) or open_bookmark(n)
        if found:
            return found
        # 6. nom MAL ENTENDU (« dis corde ») : appli installée qui sonne pareil, sinon hypothèses de l'IA vérifiées
        if _rescan():
            return open_app(name)
        from . import jeux
        if jeux.is_known(n):
            return f"{name} n'est pas installé sur ce PC."
        heard = _sounds_app(n)
        if heard and heard != n:
            return open_app(heard)
        return f"Application « {name} » introuvable."
    if str(target).startswith(GAME_LINKS):
        return _launch_game(key, target)
    before = _hwnds()
    try:
        _launch_app(key, target)
    except OSError:
        return f"Impossible de lancer {key} : son raccourci semble cassé, réinstallez l'application."
    return f"{key} ouvert." if _verify_launch(key, before) else f"{key} se lance…"


PROTECTED = {"explorer.exe", "svchost.exe", "csrss.exe", "winlogon.exe", "lsass.exe", "services.exe", "dwm.exe",
             "system", "registry", "smss.exe", "wininit.exe", "jarvis.exe", "python.exe", "pythonw.exe",
             "searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe", "ctfmon.exe",
             "runtimebroker.exe", "sihost.exe", "taskhostw.exe", "fontdrvhost.exe", "conhost.exe", "msmpeng.exe"}


def _procs():
    r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, creationflags=0x08000000)
    return {line.split('","')[0].strip('"').lower() for line in r.stdout.splitlines() if line}


# nom dit -> programme, quand Windows l'appelle autrement (« ferme Opera GX » : « aucun programme ouvert », Nico 30/12)
EXES = {"opera gx": "opera", "opera": "opera", "edge": "msedge", "microsoft edge": "msedge", "google chrome": "chrome", "word": "winword",
        "excel": "excel", "powerpoint": "powerpnt", "outlook": "outlook", "bloc notes": "notepad", "bloc-notes": "notepad", "call of duty": "cod",
        "roblox": "robloxplayerbeta", "roblox player": "robloxplayerbeta", "minecraft": "javaw", "epic games": "epicgameslauncher",
        "epic games launcher": "epicgameslauncher", "ea": "eadesktop", "ubisoft connect": "upc", "visual studio code": "code", "obs": "obs64",
        "obs studio": "obs64", "steam": "steam", "whatsapp": "whatsapp.root", "teams": "ms-teams", "vlc": "vlc", "firefox": "firefox"}


def exe_of(name: str) -> str:
    n = name.lower().strip().removesuffix(".exe")
    return EXES.get(n, n.replace(" ", "")) + ".exe"


def open_programs() -> dict:
    """{programme: nom à dire} des applis qui ont une fenêtre (jamais Windows ni Jarvis)."""
    names = {v + ".exe": k for k, v in reversed(list(EXES.items()))}
    out = {}
    for _hwnd, exe, title in _windows():
        if exe and title and exe not in PROTECTED and exe not in ("applicationframehost.exe", "textinputhost.exe", "systemsettings.exe",
                                                                  "nvidia overlay.exe", "msedgewebview2.exe"):
            out.setdefault(exe, names.get(exe, exe.removesuffix(".exe")).capitalize())
    return out


def close_programs(exes: list) -> list:
    """Croix de chaque fenêtre (jamais forcé). Renvoie ceux qui sont encore ouverts."""
    for hwnd, exe, _title in _windows():
        if exe in exes and exe not in PROTECTED:
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
    for _ in range(10):
        time.sleep(0.5)
        left = {w[1] for w in _windows()} & set(exes)
        if not left:
            return []
    return [e for e in exes if e in left]


def close_app(name: str) -> str:
    """Ferme UN programme : nom d'exe exact (ou exact sans espaces), jamais un processus système.
    Fermeture douce d'abord (comme la croix), forcée seulement si le programme ne répond pas."""
    want = name.lower().strip().removesuffix(".exe")
    if len(want) < 3:
        return "Nom de programme trop court, précisez lequel fermer."
    procs = _procs()
    cands = [p for p in procs if p.removesuffix(".exe") in (want, want.replace(" ", ""))] or [p for p in procs if p == exe_of(want)]
    if not cands:  # nom de fenêtre (ex. « word » -> winword.exe)
        wins = [w for w in _windows() if want in w[2].lower() and w[1]]
        cands = sorted({w[1] for w in wins})
    cands = [c for c in cands if c not in PROTECTED]
    if not cands:
        return f"Aucun programme « {name} » ouvert (ou programme protégé)."
    if len(cands) > 1:
        return f"Plusieurs programmes correspondent ({', '.join(cands[:4])}) : lequel dois-je fermer ?"
    exe = cands[0]
    subprocess.run(["taskkill", "/IM", exe], capture_output=True, creationflags=0x08000000)  # douce
    time.sleep(2.5)
    nice = exe.removesuffix(".exe")
    if exe in _procs():
        if any(w[1] == exe for w in _windows()):  # fenêtre encore là : il demande sûrement d'enregistrer, on ne force JAMAIS
            return f"{nice} est encore ouvert : il attend sans doute que tu enregistres ton travail. Je n'ai pas forcé."
        subprocess.run(["taskkill", "/IM", exe, "/F"], capture_output=True, creationflags=0x08000000)
        time.sleep(0.6)
        if exe in _procs():
            return f"Je n'ai pas réussi à fermer {nice}."
    return f"{nice} fermé."


def list_apps(query: str = "") -> str:
    if not _APPS:
        scan_apps()
    q = query.lower().strip()
    if q in ("jeu", "jeux", "game", "games", "steam", "epic"):
        names = [k for k, _ in games("" if q in ("jeu", "jeux", "game", "games") else q)]
    else:
        names = sorted(k for k in _APPS if q in k)
    total = len(names)
    names = names[:25]
    return (", ".join(names) + (f" (et {total - 25} autres)" if total > 25 else "")) or "Aucune application trouvée."


NOT_GAMES = ("redistributable", "steamworks", "soundtrack", "dedicated server", "sdk", "benchmark", "editor",
             "wallpaper engine", "proton", "steam linux runtime", "tool", "demo", "server")


def games(store: str = "") -> list:
    """Jeux installés (Steam, Epic) : [(nom, cible)]."""
    if not _APPS:
        scan_apps()
    pref = {"steam": ("steam://",), "epic": ("com.epicgames",)}.get(store, ("steam://", "com.epicgames"))
    out = []
    for k, v in _APPS.items():
        if any(x in k for x in NOT_GAMES):
            continue
        url = str(v)
        if url.lower().endswith(".url"):  # raccourcis Steam/Epic du menu Démarrer : l'adresse est DANS le fichier
            url = _url_of(url)
        if url.startswith(pref):
            out.append((k, v))
    return sorted(out)


def _url_of(path):
    try:
        for line in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.lower().startswith("url="):
                return line[4:].strip()
    except OSError:
        pass
    return ""


def steam_library() -> str:
    os.startfile("steam://nav/games")
    return "Bibliothèque Steam ouverte."


def random_game(store: str = "") -> str:
    import random
    g = games(store)
    if not g:
        return "Je ne trouve aucun jeu installé" + (f" sur {store.title()}." if store else ".")
    name, target = random.choice(g)
    _launch(target)
    return f"Au hasard : je lance {name}."
# ---------- Texte ----------
def _norm_txt(t):
    import re, unicodedata
    t = unicodedata.normalize("NFD", t.lower())
    return re.sub(r"[^a-z0-9 ]", " ", "".join(c for c in t if unicodedata.category(c) != "Mn"))


# ---------- Captures d'écran ----------
def _kf(name):
    from . import config as _c
    return _c.known_folder(name)


def screenshot(mode: str = "screen") -> str:
    """Capture RÉELLE : écran entier (tous les écrans si « all ») ou fenêtre active, enregistrée dans
    Images\\Captures d'écran\\Jarvis et copiée dans le presse-papiers. « zone » = outil de sélection Windows."""
    import datetime
    if mode == "zone":
        subprocess.Popen(["explorer", "ms-screenclip:"])
        return "Sélectionnez la zone à capturer."
    from PIL import ImageGrab
    if mode == "window":
        from ctypes import wintypes
        r = wintypes.RECT()
        ctypes.windll.dwmapi.DwmGetWindowAttribute(user32.GetForegroundWindow(), 9, ctypes.byref(r), ctypes.sizeof(r))
        img = ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom), all_screens=True)
    else:
        img = ImageGrab.grab(all_screens=(mode == "all"))
    folder = Path(_kf("Pictures")) / "Captures d'écran" / "Jarvis"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"Capture {datetime.datetime.now():%Y-%m-%d %H-%M-%S}.png"
    img.save(path)
    if not path.exists() or path.stat().st_size < 1000:
        return "La capture a échoué : le fichier n'a pas été créé."
    try:  # copie dans le presse-papiers (Ctrl+V direct dans Discord, WhatsApp…)
        subprocess.run(["powershell", "-NoProfile", "-STA", "-Command",
                        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
                        f"[Windows.Forms.Clipboard]::SetImage([Drawing.Image]::FromFile('{path}'))"],
                       timeout=10, creationflags=0x08000000)
    except Exception:
        pass
    return "Capture enregistrée dans Images, Captures d'écran, Jarvis, et copiée : prête à coller."


def open_last_screenshot() -> str:
    folder = Path(_kf("Pictures")) / "Captures d'écran" / "Jarvis"
    shots = sorted(folder.glob("*.png"), key=lambda p: p.stat().st_mtime) if folder.exists() else []
    if not shots:
        return "Aucune capture pour l'instant."
    os.startfile(str(shots[-1]))
    return "Voici la dernière capture."


# ---------- Système ----------
def _shutdown(*args, code=False):
    r = subprocess.run(["shutdown", *args], capture_output=True, creationflags=0x08000000)
    return r.returncode if code else r.returncode == 0


def _span(s: int) -> str:
    return f"{s} secondes" if s < 120 else f"{round(s / 60)} minutes" if s < 5400 else f"{round(s / 3600, 1):g} heures".replace(".", ",")


def system(action: str, delay: int = 30) -> str:
    if action == "lock":
        if not user32.LockWorkStation():  # 0 = refusé par Windows
            return "Je n'ai pas réussi à verrouiller la session."
        return "Session verrouillée."
    if action == "screenshot":
        return screenshot("screen")
    if action == "shutdown":
        if not _shutdown("/s", "/t", str(delay)):
            return "Je n'ai pas réussi à programmer l'arrêt : Windows a refusé."
        return f"Arrêt dans {_span(delay)}. Dites « stop » ou « annule » pour l'empêcher."
    if action == "restart":
        if not _shutdown("/r", "/t", str(delay)):
            return "Je n'ai pas réussi à programmer le redémarrage : Windows a refusé."
        return f"Redémarrage dans {_span(delay)}. Dites « stop » pour l'empêcher."
    if action == "cancel_shutdown":
        code = _shutdown("/a", code=True)
        if code == 1116:  # Windows : aucun arrêt en cours
            return "Aucun arrêt n'était prévu."
        return "Arrêt annulé." if code == 0 else "Je n'ai pas réussi à annuler l'arrêt : enregistre vite ton travail."
    if action == "sleep":  # VRAIE veille (rundll32 SetSuspendState part en veille prolongée si elle est activée)
        def run():  # la réponse de Windows n'arrive qu'après la phrase : un refus est annoncé ensuite
            r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "Add-Type -AssemblyName System.Windows.Forms; Start-Sleep 2; "
                                "[System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)"],
                               capture_output=True, text=True, creationflags=0x08000000)
            if r.returncode or "False" in (r.stdout or ""):
                _problem("Windows a refusé la mise en veille.")
        import threading
        threading.Thread(target=run, daemon=True).start()
        return "Je mets l'ordinateur en veille."
    return "Action système inconnue."


def now() -> str:
    d = datetime.datetime.now()
    jours = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    return f"Nous sommes {jours[d.weekday()]} {d:%d/%m/%Y}, il est {d:%H:%M}."


def web_search(query: str) -> str:
    import urllib.parse
    open_url("https://www.google.com/search?q=" + urllib.parse.quote_plus(str(query)))
    return f"Recherche « {query} » ouverte."


def _browser_window(hint=""):
    """Fenêtre de navigateur la plus récente (ou celle dont le titre contient « hint »)."""
    wins = [w for w in _windows() if w[1] in BROWSERS]
    if hint:
        best = max(wins, key=lambda w: _sim(hint, w[2]), default=None)
        if best and _sim(hint, best[2]) >= 0.5:
            return best
        return None
    return wins[0] if wins else None


def _keys(*vks):
    for vk in vks:
        user32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vks):
        user32.keybd_event(vk, 0, 2, 0)


def close_tab(name: str = "") -> str:
    """Ferme l'onglet actif du navigateur (ou celui dont le titre correspond à « name »)."""
    w = _browser_window(name)
    if not w:
        return f"Je ne trouve pas d'onglet « {name} »." if name else "Aucun navigateur ouvert."
    _force_front(w[0]); time.sleep(0.3)
    if user32.GetForegroundWindow() != w[0]:
        return "Je n'ai pas pu mettre le navigateur au premier plan."
    _keys(0x11, 0x57)  # Ctrl+W
    return "Onglet fermé."


def close_window(name: str = "") -> str:
    """Ferme la fenêtre au premier plan (ou celle dont le titre correspond), comme la croix."""
    if name:
        best = max(_windows(), key=lambda w: _sim(name, w[2]), default=None)
        if not best or _sim(name, best[2]) < 0.5:
            return f"Je ne trouve pas de fenêtre « {name} »."
        hwnd, exe, title = best
    else:
        hwnd = user32.GetForegroundWindow()
        info = next((w for w in _windows() if w[0] == hwnd), (hwnd, "", ""))
        exe, title = info[1], info[2]
    if exe in PROTECTED:
        return "Je ne ferme pas cette fenêtre système."
    user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
    return f"Fenêtre « {title[:40]} » fermée." if title else "Fenêtre fermée."


def show_images(query: str) -> str:
    import urllib.parse
    open_url("https://www.google.com/search?udm=2&q=" + urllib.parse.quote(query))
    return f"Voici des images de {query}."


def open_website(url: str) -> str:
    if not url.startswith("http"):
        url = "https://" + url
    open_url(url)
    return f"{url} ouvert."


def type_text(text: str, submit: bool = False) -> str:
    """Tape du texte dans la fenêtre active (presse-papiers + Ctrl+V), puis Entrée si submit."""
    if text.strip() == "" and "\n" in text:
        _press(0x0D); return "Entrée."
    if not user32.GetForegroundWindow():
        return "Je n'ai pas pu écrire : aucune fenêtre n'est devant."
    r = subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $input"],
                       input=text, text=True, creationflags=0x08000000)
    if r.returncode:
        return "Je n'ai pas pu écrire : Windows a refusé le presse-papiers."
    time.sleep(0.15)
    user32.keybd_event(0x11, 0, 0, 0); user32.keybd_event(0x56, 0, 0, 0)
    user32.keybd_event(0x56, 0, 2, 0); user32.keybd_event(0x11, 0, 2, 0)
    if submit:
        time.sleep(0.2); _press(0x0D)
        return "Texte tapé et validé."
    return "Texte tapé."


# ---------- Faire défiler la page (idée reprise de Freefall : « encore », « un peu plus ») ----------
def scroll(direction: str, notches: int = 5) -> str:
    """Molette dans la fenêtre de devant (« descends », « remonte », « tout en bas »). Si la souris n'est pas sur cette
    fenêtre, elle y va le temps du défilement puis revient à sa place."""
    from ctypes import wintypes
    if direction in ("top", "bottom"):
        _press(0x24 if direction == "top" else 0x23)  # Début / Fin
        return "Tout en haut." if direction == "top" else "Tout en bas."
    sign = -1 if direction == "down" else 1
    here = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(here))
    hwnd = user32.GetForegroundWindow()
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    inside = r.left <= here.x < r.right and r.top <= here.y < r.bottom
    if not inside and r.right > r.left:
        user32.SetCursorPos((r.left + r.right) // 2, (r.top + r.bottom) // 2)
    try:
        for _ in range(max(1, min(int(notches), 40))):
            user32.mouse_event(0x0800, 0, 0, sign * 120, 0)  # MOUSEEVENTF_WHEEL
            time.sleep(0.01)
    finally:
        if not inside:
            time.sleep(0.05)
            user32.SetCursorPos(here.x, here.y)
    return "Je descends." if sign < 0 else "Je remonte."


# ---------- Modes d'alimentation ----------
POWER_MODES = {"economie": ("961cc777-2547-4f9d-8174-7d86181b8a7a", "Mode économie d'énergie activé."),
               "equilibre": ("00000000-0000-0000-0000-000000000000", "Mode équilibré activé."),
               "performance": ("ded574b5-45a0-4f42-8737-46345c09c238", "Mode performances maximales activé.")}


def power_mode(mode: str) -> str:
    """Mode d'alimentation Windows (le curseur « Mode de gestion de l'alimentation »)."""
    import unicodedata
    m = "".join(c for c in unicodedata.normalize("NFD", mode.lower()) if unicodedata.category(c) != "Mn")
    key = "economie" if any(k in m for k in ("eco", "batterie", "energie")) else \
          "performance" if any(k in m for k in ("perf", "max", "jeu", "puissan")) else "equilibre"
    guid, msg = POWER_MODES[key]
    import uuid as _uuid

    class GUID(ctypes.Structure):
        _fields_ = [("bytes", ctypes.c_ubyte * 16)]
    g = GUID(); g.bytes[:] = list(_uuid.UUID(guid).bytes_le)
    pp = ctypes.windll.powrprof
    ok = pp.PowerSetActiveOverlayScheme(ctypes.byref(g)) == 0  # API utilisée par le curseur de Windows
    cur = GUID()
    if ok and pp.PowerGetActualOverlayScheme(ctypes.byref(cur)) == 0:
        ok = bytes(cur.bytes) == bytes(g.bytes)  # vérifié : le mode est bien actif
    if not ok:
        r = subprocess.run(["powercfg", "/overlaysetactive", guid], capture_output=True, text=True,
                           creationflags=0x08000000)
        ok = r.returncode == 0
    log.info("mode d'alimentation %s : %s", key, "ok" if ok else "échec")
    if not ok:
        os.startfile("ms-settings:powersleep")
        return "Je n'ai pas pu changer le mode moi-même ; j'ai ouvert les réglages d'alimentation."
    return msg


# ---------- Disposition des fenêtres ----------
BROWSERS = {"chrome", "msedge", "brave", "opera", "vivaldi", "firefox"}
def _find_window(name: str, exclude=()):
    import unicodedata
    def n(t):
        return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")
    want = n(name).split()
    best, best_s = None, 0.0
    for w in _windows():
        if w[0] in exclude or not w[2]:
            continue
        title, exe = n(w[2]), n(w[1].removesuffix(".exe"))
        in_title = sum(1 for x in want if x in title.split() or x in title)
        in_exe = sum(1 for x in want if x not in title and (x in exe or exe in x))
        if exe in BROWSERS and in_exe and not in_title:
            continue  # « Chrome » : une vraie fenêtre Chrome finit par « - Google Chrome » ; sinon c'est une appli
            #           web installée (YouTube Music…), jamais « Chrome » (journal du 19/12)
        hit = in_title + 0.75 * in_exe  # le nom dans le titre compte plus que le nom du programme
        if not hit:
            continue
        sc = hit / len(want) - 0.02 * len(title.split())  # titre court = plus probable (« YouTube » ≠ « YouTube Music »)
        if sc > best_s:
            best, best_s = w, sc
    return best if best_s >= 0.5 else None


ZONES = {"gauche": (0, 0, .5, 1), "droite": (.5, 0, .5, 1), "haut": (0, 0, 1, .5), "bas": (0, .5, 1, .5),
         "haut gauche": (0, 0, .5, .5), "haut droite": (.5, 0, .5, .5), "bas gauche": (0, .5, .5, .5),
         "bas droite": (.5, .5, .5, .5)}


def arrange_window(name: str, position: str, exclude=()) -> str:
    """Place une fenêtre : gauche, droite, haut gauche…, plein écran, réduire, autre écran."""
    from ctypes import wintypes
    import unicodedata
    pos = "".join(c for c in unicodedata.normalize("NFD", position.lower()) if unicodedata.category(c) != "Mn")
    pos = " ".join(w for w in pos.replace("-", " ").split() if w in ("haut", "bas", "gauche", "droite")) or pos
    w = _find_window(name, exclude) if name else next(((h, "", "") for h in [user32.GetForegroundWindow()]), None)
    if not w:
        return f"Je ne trouve pas de fenêtre « {name} »."
    hwnd = w[0]
    if any(k in pos for k in ("plein", "agrandi", "maxim", "grand")):
        user32.ShowWindow(hwnd, 3); return f"{name or 'Fenêtre'} en plein écran."
    if any(k in pos for k in ("redui", "cache", "minim")):
        user32.ShowWindow(hwnd, 6); return f"{name or 'Fenêtre'} réduite."
    user32.ShowWindow(hwnd, 9)  # restaure si agrandie
    class MI(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]
    user32.MonitorFromWindow.restype = ctypes.c_void_p
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    mon = user32.MonitorFromWindow(hwnd, 2)
    if "autre" in pos or "ecran" in pos and "deux" in pos:
        mons = []
        cb = ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.LPARAM)(
            lambda h, *_: mons.append(h) or 1)
        user32.EnumDisplayMonitors(None, None, cb, 0)
        if len(mons) > 1:
            mon = next(m for m in mons if m != mon)
        pos = "plein"
    mi = MI(); mi.cbSize = ctypes.sizeof(MI)
    user32.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(mi))
    r = mi.rcWork
    x, y, ww, hh = ZONES.get(pos, (0, 0, 1, 1))
    W, H = r.right - r.left, r.bottom - r.top
    user32.SetWindowPos(hwnd, 0, int(r.left + x * W), int(r.top + y * H), int(ww * W), int(hh * H), 0x0040)
    if pos == "plein":
        user32.ShowWindow(hwnd, 3)
    _force_front(hwnd)
    return f"{name or 'Fenêtre'} placée {('à ' + pos) if pos in ZONES else ''}".strip() + "."


def arrange_two(a: str, pa: str, b: str, pb: str) -> str:
    # le nom le plus précis d'abord (« YouTube Music » avant « YouTube »), puis on l'exclut pour le second
    pairs = sorted([(a, pa), (b, pb)], key=lambda t: -len(t[0]))
    w1 = _find_window(pairs[0][0])
    r1 = arrange_window(pairs[0][0], pairs[0][1])
    r2 = arrange_window(pairs[1][0], pairs[1][1], exclude=(w1[0],) if w1 else ())
    return f"{r1} {r2}"


_timers = []


def set_timer(seconds: int, label: str, speak) -> str:
    import threading
    t = threading.Timer(int(seconds), lambda: speak(f"Minuteur terminé : {label}."))
    t.daemon = True
    t.start()
    _timers.append(t)
    m, s = divmod(int(seconds), 60)
    return f"Minuteur de {m} min {s} s lancé."


# Actions qui demandent une confirmation vocale
SENSITIVE = {("system", "shutdown"), ("system", "restart"), ("system", "sleep"), ("organize_downloads", None),
             ("close_app", None), ("open_website", None), ("open_path", None)}
# type_text : confirmé seulement pour un long texte (voir brain), un code ou un mot court se tape directement
# outils qui lisent du contenu extérieur (web, écran, presse-papiers) : après eux, plus d'action automatique dans le même tour
READERS = {"ask_web", "look_at_screen", "read_screen_text", "read_clipboard", "read_mail", "check_mail", "agenda", "briefing",
           "read_page"}  # contenu venu d'ailleurs


# ---------- Modules séparés (même usage qu'avant : actions.play_music, actions.open_folder…) ----------
_MOVED = {**{n: "musique" for n in ['SONG_ASK', 'UA', 'YT_COOKIES', '_autoplay', '_browser_proxy', '_deezer_track', '_is_playing', '_page_key', '_send_char', '_shortcut_info', '_youtube_id', '_ytm_play_in_window', 'correct_query', 'installed_app_launch', 'open_in_installed_app', 'pause_music', 'play_music', 'press_play_in_browser', 'resolve_song', 'resume', 'spotify_play', 'what_is_playing', 'random_music', 'video_front', 'is_music_phrase', 'watch', 'past_requests']}, **{n: "dossiers" for n in ['_allowed', '_key', '_search', 'find_files', 'is_shortcut', 'open_folder', 'open_path', 'organize_downloads']},
          **{n: "navigateur" for n in ['fill_field', 'read_page', 'page_text']}}


def __getattr__(name):
    mod = _MOVED.get(name)
    if mod:
        import importlib
        return getattr(importlib.import_module(f".{mod}", __package__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
