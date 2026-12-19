"""Musique sans API ni compte : YouTube, YouTube Music, Spotify, Deezer, lecture / pause (sorti de actions.py)."""
import logging
import re
import ctypes
import datetime
import os
import subprocess
import time
import webbrowser
from pathlib import Path

from . import actions as core
from . import config

log = logging.getLogger("jarvis")
user32 = ctypes.windll.user32 if os.name == "nt" else None




# ---------- Musique (sans API ni compte) ----------
YT_COOKIES = {"SOCS": "CAI", "CONSENT": "YES+"}  # évite la page de consentement européenne de YouTube
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 Safari/537.36",
      "Accept-Language": "fr-FR,fr;q=0.9"}


def correct_query(query: str) -> str:
    """Corrige l'orthographe comme la barre de recherche YouTube (« nahar pnl » -> « naha pnl »)."""
    import requests
    try:
        r = requests.get("https://suggestqueries.google.com/complete/search", timeout=5, headers=UA, cookies=YT_COOKIES,
                         params={"client": "firefox", "ds": "yt", "hl": "fr", "q": query}).json()
        sug = r[1] if len(r) > 1 else []
        n = len(query.split())
        for cand in sug:
            words = cand.split()[:n]  # même nombre de mots : on corrige, on n'ajoute rien (« slowed », « lyrics »…)
            if len(words) == n:
                return " ".join(words)
    except Exception:
        pass
    return query


FOUND = {"title": "", "owner": ""}  # titre de la dernière vidéo trouvée (dit à la personne : elle voit ce qui a été compris)
JUNK = re.compile(r"\s*[\(\[][^\)\]]*(clip|offici|video|vidéo|audio|lyric|parole|visuali|hd|4k|live)[^\)\]]*[\)\]]", re.I)


def clean_title(title: str) -> str:
    """« Angèle - Balance Ton Quoi [Clip Officiel] » -> « Angèle - Balance Ton Quoi »."""
    t = " ".join(JUNK.sub("", title or "").split()).strip(" -|")
    return t[:80]


def _youtube_id(query: str):
    """Meilleure vidéo pour la requête (id), et son titre dans FOUND."""
    vid, title, owner = _youtube_search(query)
    FOUND["title"], FOUND["owner"] = clean_title(title), owner
    return vid


def _youtube_search(query: str):
    """(id, titre, chaîne) de la meilleure vidéo : on compare les titres au lieu de prendre le 1er résultat (pub, mix…)."""
    import json, re, urllib.parse
    import requests
    html = requests.get("https://www.youtube.com/results?search_query=" + urllib.parse.quote(query),
                        headers=UA, cookies=YT_COOKIES, timeout=8).text
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html)
    cands = []
    if m:
        def walk(o):
            if isinstance(o, dict):
                if "videoRenderer" in o:
                    v = o["videoRenderer"]
                    title = "".join(r.get("text", "") for r in v.get("title", {}).get("runs", []))
                    owner = "".join(r.get("text", "") for r in v.get("ownerText", {}).get("runs", []))
                    if v.get("videoId"):
                        cands.append((v["videoId"], title, owner))
                for x in o.values():
                    walk(x)
            elif isinstance(o, list):
                for x in o:
                    walk(x)
        try:
            walk(json.loads(m.group(1)))
        except Exception:
            pass
    if not cands:
        f = re.search(r'"videoId":"([\w-]{11})"', html)
        return (f.group(1) if f else None), "", ""
    words = [w for w in core._norm_txt(query).split() if w not in ("audio", "clip", "officiel", "de", "la", "le")]

    def score(c):
        t = core._norm_txt(c[1] + " " + c[2]).split()
        hit = sum(1 for w in words if w in t)
        return (hit, -cands.index(c))
    best = max(cands[:12], key=score)
    return best[0], best[1], best[2]


# ---------- vérification par le catalogue (idée de Tomas, 19/12) ----------
# Quand le titre trouvé ressemble mal à ce qui a été entendu (« mets en gel, balance tout quoi »), l'IA propose ce que
# la personne a pu vouloir dire, chaque hypothèse est cherchée sur YouTube EN MÊME TEMPS, et on garde celle qui
# correspond le mieux à un VRAI morceau. Le juge, c'est le catalogue, pas l'IA.
HYPOTHESES = {"fn": None}  # fonction(entendu) -> [hypothèses], fournie par brain.Brain
SURE = 0.6  # au moins 60 % des mots entendus dans le titre trouvé : pas de doute, rien de plus
_STOP = {"de", "du", "des", "la", "le", "les", "l", "d", "un", "une", "et", "feat", "ft", "audio", "clip", "officiel",
         "musique", "chanson", "son", "titre", "mets", "lance", "joue", "moi", "the"}


def _words(text: str):
    import unicodedata
    low = "".join(c for c in unicodedata.normalize("NFD", (text or "").lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", low).split()


def match_score(heard: str, title: str, owner: str = "") -> float:
    """Part des mots entendus qu'on retrouve dans le titre + la chaîne de la vidéo (0 à 1)."""
    words = [w for w in _words(heard) if w not in _STOP]
    found = set(_words(f"{title} {owner}"))
    return sum(1 for w in words if w in found) / len(words) if words else 1.0


def sounds_like(heard: str, title: str) -> float:
    """Ressemblance des sons entre ce qui a été entendu et un vrai titre (0 à 1), espaces et accents ignorés :
    « en gel balance tout quoi » ~ « Angèle - Balance Ton Quoi »."""
    import difflib
    a = "".join(w for w in _words(heard) if w not in ("mets", "lance", "joue", "moi"))
    b = "".join(_words(clean_title(title)))
    return difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def best_hypothesis(heard: str, score_now: float, search=None, propose=None):
    """La meilleure hypothèse vérifiée dans le catalogue : (requête, id, titre, chaîne, score) ou None."""
    import concurrent.futures as cf
    propose = propose or HYPOTHESES["fn"]
    if not propose:
        return None
    try:
        hyps = [h.strip() for h in propose(heard) if h and h.strip()][:4]
    except Exception as e:
        log.warning("hypothèses musique : %s", e)
        return None
    hyps = [h for h in dict.fromkeys(hyps) if h.lower() != heard.lower()]
    if not hyps:
        return None
    search = search or _youtube_search
    with cf.ThreadPoolExecutor(max_workers=len(hyps)) as ex:  # toutes cherchées en même temps (~1 s)
        found = list(ex.map(lambda h: (h, *_safe(search, h)), hyps))
    # un VRAI morceau trouvé pour l'hypothèse (le titre colle à l'hypothèse), et qui SONNE comme ce qui a été entendu
    scored = [(match_score(h, t, o), sounds_like(heard, t), h, v, t, o) for h, v, t, o in found if v]
    scored = [x for x in scored if x[0] >= SURE]
    if not scored:
        return None
    m, snd, h, v, t, o = max(scored, key=lambda x: (x[1], x[0]))
    log.info("musique : « %s » douteux (%.0f %%), hypothèses %s -> « %s » (ressemblance %.0f %%)", heard,
             score_now * 100, [x[2] for x in scored], h, snd * 100)
    return (h, v, t, o, m) if snd >= 0.5 else None


def _safe(search, h):
    try:
        return search(h)
    except Exception:
        return None, "", ""


def _deezer_track(query: str):
    import requests
    r = requests.get("https://api.deezer.com/search", params={"q": query, "limit": 1}, timeout=8).json()
    d = r.get("data") or []
    return d[0]["id"] if d else None


def _shortcut_info(lnk: str):
    """(cible, arguments) d'un raccourci .lnk."""
    # le chemin passe par une variable d'environnement : avec -Command, un argument en plus n'arrive PAS dans $args
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
                        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:JARVIS_LNK); $s.TargetPath; $s.Arguments"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
                       env={**os.environ, "JARVIS_LNK": str(lnk)}, creationflags=0x08000000)
    lines = r.stdout.splitlines() + ["", ""]
    return lines[0].strip(), lines[1].strip()


def _browser_proxy(edge=False):
    """Chemin de chrome_proxy.exe / msedge_proxy.exe."""
    roots = [os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
             os.environ.get("LOCALAPPDATA", "")]
    rel = r"Microsoft\Edge\Application\msedge_proxy.exe" if edge else r"Google\Chrome\Application\chrome_proxy.exe"
    return next((str(Path(r) / rel) for r in roots if r and (Path(r) / rel).exists()), None)


def installed_app_launch(name: str):
    """(programme, arguments) pour lancer l'appli web installée « name » (Chrome/Edge), ou None."""
    if not core._APPS:
        core.scan_apps()
    for t in [core._APPS.get(name, "")] + core._ALTS.get(name, []):
        t = str(t)
        if t.lower().endswith(".lnk"):
            try:
                target, args = _shortcut_info(t)
            except Exception:
                continue
            if "--app-id=" in args and target.lower().endswith(("_proxy.exe", "chrome.exe", "msedge.exe")):
                return target, args
        m = re.search(r"(chrome|msedge)\._crx_([a-p]{32})", t, re.I)
        if m:
            proxy = _browser_proxy(edge=m.group(1).lower() == "msedge")
            if proxy:
                return proxy, f"--app-id={m.group(2)}"
    return None


def open_in_installed_app(name: str, url: str) -> bool:
    """Ouvre l'URL DANS l'appli web installée (« Installer YouTube Music » de Chrome/Edge), pas dans un onglet."""
    try:
        found = installed_app_launch(name)
        log.info("appli installée %s : %s", name, found or f"aucune ({core._ALTS.get(name)})")
        if not found:
            return False
        target, args = found
        before = set(core.app_windows(name))
        subprocess.Popen(f'"{target}" {args} --app-launch-url-for-shortcuts-menu-item="{url}"',
                         creationflags=0x08000000)
        new = None
        for _ in range(20):  # jusqu'à 6 s pour que la fenêtre apparaisse
            time.sleep(0.3)
            fresh = [h for h in core.app_windows(name) if h not in before]
            if fresh:
                new = fresh[0]
                break
        if new:
            if before:         # la nouvelle prend EXACTEMENT la place et la taille de l'ancienne, puis l'ancienne se ferme
                try:
                    old = next(iter(before))
                    buf = ctypes.create_string_buffer(44)   # WINDOWPLACEMENT
                    ctypes.memmove(buf, ctypes.byref(ctypes.c_uint(44)), 4)
                    if user32.GetWindowPlacement(old, buf):
                        user32.SetWindowPlacement(new, buf)
                except Exception as e:
                    log.warning("position de la fenêtre : %s", e)
            for h in before:   # une seule fenêtre YouTube Music : l'ancienne est fermée
                user32.PostMessageW(h, 0x0010, 0, 0)
            core._force_front(new)
        elif before:          # l'appli a réutilisé sa fenêtre : on l'affiche
            core._force_front(next(iter(before)))
        log.info("appli installée %s : fenêtre %s (avant : %d)", name, "nouvelle" if new else "réutilisée", len(before))
        return True
    except Exception as e:
        log.warning("appli installée %s : %s", name, e)
        return False


SONG_ASK = re.compile(r"^(?:le |la |un |une )?(?:(?P<kind>dernier|derniere|nouveau|nouvelle|plus recent|plus ecoute|plus connu|plus populaire|"
                      r"meilleur|meilleure|plus gros|plus streame|tube|hit)\s*)(?:titre|son|morceau|single|chanson|clip|album|tube|hit)?s?"
                      r"\s*(?:de |d'|du |des )(?P<artist>.+)$", re.I)


def resolve_song(query: str) -> str:
    """« le dernier titre de Jossman » -> « <vrai titre> Jossman » (recherche web). Sinon la requête telle quelle."""
    import unicodedata
    q = "".join(c for c in unicodedata.normalize("NFD", query.lower()) if unicodedata.category(c) != "Mn").strip()
    m = SONG_ASK.match(q)
    if not m:
        return query
    artist = m.group("artist").strip()
    kind = m.group("kind")
    newest = kind.startswith(("dernier", "derniere", "nouveau", "nouvelle", "plus recent"))
    try:
        from . import config as _c, weather
        ans = weather.ask_web(("Quel est le titre le plus récent (dernière sortie) de l'artiste " if newest else
                               "Quel est le titre le plus écouté de l'artiste ") + artist +
                              " ? Réponds UNIQUEMENT par le titre exact, sans guillemets ni autre mot.", _c.load())
        title = ans.strip().strip("«»\"'. ").split("\n")[0]
        if title and "pas pu" not in title.lower() and len(title) < 80:
            log.info("titre trouvé pour « %s » : %s", query, title)
            return f"{title} {artist}"
    except Exception as e:
        log.warning("recherche du titre : %s", e)
    return artist  # à défaut : l'artiste seul (le 1er résultat est en général son titre le plus écouté)


def _send_char(ch: str):
    """Tape UN caractère quelle que soit la disposition du clavier (AZERTY : « / » n'a pas de touche simple)."""
    from ctypes import wintypes

    class KI(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class INP(ctypes.Structure):
        class _U(ctypes.Union):
            _fields_ = [("ki", KI), ("pad", ctypes.c_byte * 32)]
        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]
    seq = (INP * 2)()
    for i, flags in enumerate((0x0004, 0x0004 | 0x0002)):  # KEYEVENTF_UNICODE, puis relâché
        seq[i].type = 1
        seq[i].ki = KI(0, ord(ch), flags, 0, 0)
    user32.SendInput(2, ctypes.byref(seq), ctypes.sizeof(INP))


def _ytm_play_in_window(query: str) -> bool:
    """YouTube Music déjà ouvert : on cherche ET on lance DANS cette fenêtre (« / » = barre de recherche),
    puis on clique le titre trouvé. Aucune nouvelle fenêtre. False si ça n'a pas marché."""
    wins = core.app_windows("youtube music")
    if not wins:
        return False
    hwnd = wins[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    core._force_front(hwnd); time.sleep(0.5)
    if user32.GetForegroundWindow() != hwnd:
        return False
    core._press(0x1B); time.sleep(0.2)      # Échap : quitte un champ éventuel
    _send_char("/"); time.sleep(0.4)  # raccourci YouTube Music : barre de recherche
    user32.keybd_event(0x11, 0, 0, 0); user32.keybd_event(0x41, 0, 0, 0)  # Ctrl+A : remplace l'ancienne recherche
    user32.keybd_event(0x41, 0, 2, 0); user32.keybd_event(0x11, 0, 2, 0)
    core.type_text(query, submit=True)
    time.sleep(3.0)                   # résultats
    try:
        from . import uiclick
        done = uiclick.click(query)
    except Exception:
        done = None
    log.info("YouTube Music dans la fenêtre ouverte : %s", done or "titre non cliqué")
    return bool(done)


def play_music(query: str, service: str = "youtube") -> str:
    """Lance un titre/artiste sur le service choisi, sans clé API ni compte Premium.
    youtube / youtube_music : lecture automatique de la 1re vidéo trouvée.
    deezer : ouvre directement le titre trouvé. spotify : ouvre la recherche puis lance la lecture."""
    import webbrowser
    service = (service or "youtube").lower()
    if re.search(r"\b(titres? (que j'ai )?likes?|playlist (des )?likes?|mes likes|j'aime|titres aimes|coups? de coeur)\b",
                 query.lower()) and service in ("youtube", "youtube_music"):
        url = "https://music.youtube.com/watch?list=LM" if service == "youtube_music" else "https://www.youtube.com/playlist?list=LL"
        old = _silence_others()
        if not open_in_installed_app("youtube music" if service == "youtube_music" else "youtube", url):
            core.open_url(url)
        _autoplay(after=3, skip=old)
        return "Je lance vos titres likés."
    query = resolve_song(query)
    try:
        if service in ("youtube", "youtube_music"):
            import re as _re
            base = _re.sub(r"\b(de|du|des|la|le|les|d')\b", " ", query)
            base = " ".join(base.split()) or query
            fixed = correct_query(query)
            suffix = " audio" if service == "youtube_music" else ""
            vid = None
            FOUND["title"] = ""
            for q in dict.fromkeys((fixed, query, base)):  # corrigé, puis tel que dit, puis sans les petits mots
                vid = _youtube_id(q + suffix)
                if vid:
                    query = q
                    break
            if FOUND["title"]:  # le titre trouvé ressemble mal à ce qui a été entendu : on vérifie d'autres hypothèses
                now = match_score(query, FOUND["title"], FOUND.get("owner", ""))
                if now < SURE:
                    better = best_hypothesis(query, now)
                    if better:
                        query, vid, title, owner, _ = better
                        FOUND["title"], FOUND["owner"] = clean_title(title), owner
            if not vid:
                return f"Rien trouvé pour « {query} »."
            said = FOUND["title"] or query  # le VRAI titre trouvé : « en gel balance tout quoi » -> « Angèle - Balance Ton Quoi »
            if service == "youtube_music" and _ytm_play_in_window(query):  # reste dans la fenêtre déjà ouverte
                _autoplay(after=2)
                return f"Je lance « {said} »."
            old = _silence_others()  # nouvel onglet : l'ancienne musique s'arrête
            host = "music.youtube.com" if service == "youtube_music" else "www.youtube.com"
            url = f"https://{host}/watch?v={vid}"
            # appli installée (YouTube Music / YouTube installés depuis Chrome ou Edge) : on reste dedans
            if not open_in_installed_app("youtube music" if service == "youtube_music" else "youtube", url):
                core.open_url(url)
            _autoplay(after=3, skip=old)
            return f"Je lance « {said} »."
        if service == "deezer":
            tid = _deezer_track(query)
            if not tid:
                return f"Rien trouvé pour « {query} » sur Deezer."
            old = _silence_others()
            try:
                os.startfile(f"deezer://www.deezer.com/track/{tid}")
            except OSError:
                core.open_url(f"https://www.deezer.com/track/{tid}")
            _autoplay(after=4, skip=old)
            return f"Je lance « {query} » sur Deezer."
        # Spotify : recherche dans l'appli, puis Entrée sur le meilleur résultat
        os.startfile(f"spotify:search:{query}")
        sp = None
        for _ in range(10):  # attend la fenêtre Spotify (5 s max)
            time.sleep(0.5)
            sp = next((w for w in core._windows() if w[1] == "spotify.exe"), None)
            if sp:
                break
        if not sp:
            return f"Recherche « {query} » ouverte dans Spotify."
        core._force_front(sp[0]); time.sleep(1.5)
        if user32.GetForegroundWindow() != sp[0]:
            return f"Recherche « {query} » ouverte dans Spotify."  # jamais de frappe dans une autre fenêtre
        for vk in (0x09, 0x0D):  # Tab puis Entrée (lecture du meilleur résultat)
            if user32.GetForegroundWindow() != sp[0]:
                break
            user32.keybd_event(vk, 0, 0, 0); user32.keybd_event(vk, 0, 2, 0); time.sleep(0.4)
        _autoplay(after=1, keywords=("spotify",))
        return f"Je lance « {query} » sur Spotify."
    except Exception as e:
        return f"Impossible de lancer la musique : {e}"


# ---------- séries et films : « lance les Simpsons » sur Disney+ n'est pas une musique ----------
VIDEO_SERVICES = (("disney+", "Disney+"), ("disney plus", "Disney+"), ("netflix", "Netflix"), ("prime video", "Prime Video"),
                  ("crunchyroll", "Crunchyroll"), ("mycanal", "Canal+"), ("canal+", "Canal+"), ("paramount+", "Paramount+"),
                  ("france.tv", "france.tv"), ("molotov", "Molotov"), ("apple tv", "Apple TV"))
MUSIC_WORDS = re.compile(r"\b(musiques?|chansons?|sons?|titres?|morceaux?|morceau|albums?|clips?|playlists?|"
                         r"ecouter|artistes?|rap|singles?|feat|featuring|ft)\b")


def video_front(windows=None):
    """(nom, hwnd) du service de séries / films ouvert DEVANT (1re fenêtre qui n'est pas Jarvis), sinon None."""
    try:
        wins = windows if windows is not None else core._windows()
    except Exception:
        return None
    for hwnd, exe, title in wins:
        if exe in ("jarvis.exe", "python.exe", "pythonw.exe") or not title or title in ("Program Manager",):
            continue
        low = title.lower()
        return next(((name, hwnd) for key, name in VIDEO_SERVICES if key in low), None)
    return None


def is_music_phrase(text: str) -> bool:
    import unicodedata
    low = "".join(c for c in unicodedata.normalize("NFD", (text or "").lower()) if unicodedata.category(c) != "Mn")
    return bool(MUSIC_WORDS.search(low))


def _bring_front(hwnd) -> bool:
    if os.name != "nt":
        return True
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    core._force_front(hwnd)
    time.sleep(0.5)
    return user32.GetForegroundWindow() == hwnd


def _is_front(hwnd) -> bool:
    return os.name != "nt" or user32.GetForegroundWindow() == hwnd


def watch(query: str, front=None, click=None, typer=None, opener=None, focus=None, is_front=None):
    """Cherche une série / un film DANS le service ouvert (Netflix : adresse de recherche ; les autres : bouton
    « Recherche » de la page, puis le titre tapé). Renvoie la phrase à dire, ou None si aucun service n'est devant."""
    import urllib.parse
    front = front or video_front()
    if not front:
        return None
    name, hwnd = front
    q = re.sub(r"(?i)^(?:(?:le|la|les|l'|un|une) )?(?:films?|séries?|series?|épisodes?|episodes?|dessins? animés?|"
               r"animés?|documentaires?|saisons?)\s+(?:(?:de|du|des)\s+|d')?", "", query.strip()) or query.strip()
    if name == "Netflix":
        (opener or core.open_url)("https://www.netflix.com/search?q=" + urllib.parse.quote(q))
        return f"Je cherche « {q} » sur Netflix."
    (focus or _bring_front)(hwnd)
    if click is None:
        from . import uiclick
        click = uiclick.click
    done = None
    for label in ("Recherche", "Rechercher", "Search"):
        try:
            done = click(label)
        except Exception:
            done = None
        if done:
            break
    if not done:
        return f"Je n'ai pas trouvé la recherche de {name} : clique sur la loupe, puis redis-moi « {q} »."
    time.sleep(1.5)  # le champ de recherche s'ouvre
    if not (is_front or _is_front)(hwnd):
        return f"Recherche de {name} ouverte : tape « {q} »."  # jamais de frappe dans une autre fenêtre
    (typer or core.type_text)(q, submit=True)
    log.info("recherche dans %s : %s", name, q)
    return f"Je cherche « {q} » sur {name}."


# « une musique au hasard » : d'abord ce que Jarvis a déjà lancé (vos goûts), sinon un style au hasard
RANDOM_STYLES = ["rap français", "hits du moment", "pop", "chill", "lofi", "rnb", "afro", "rock", "électro", "années 2000"]


def past_requests(history=None) -> list:
    """Les musiques déjà lancées sur CE PC (historique : « Je lance « X » »), sans doublon, de la plus ancienne
    à la plus récente."""
    if history is None:
        try:
            from . import historique
            history = [l.get("rep", "") for l in historique._read_lines()]
        except Exception:
            history = []
    past = []
    for rep in history:
        m = re.search(r"Je lance « (.+?) »", rep or "")
        if m:
            name = m.group(1).strip()
            past = [p for p in past if p.lower() != name.lower()] + [name]  # redemandé = remonte en récent
    return past


def random_music(service: str = "youtube", history=None, pick=None) -> str:
    import random
    pick = pick or random.choice
    past = past_requests(history)
    choices = past[-30:] if len(past) >= 3 else RANDOM_STYLES
    res = play_music(pick(choices), service)
    return ("Au hasard : " + res[0].lower() + res[1:]) if res.startswith("Je lance") else res


def _is_playing() -> bool:
    try:
        from . import media
        return any(p for _, _, _, p, _ in media.sessions())
    except Exception:
        return False


def _page_key(title_low: str):
    """Touche lecture/pause propre au site affiché dans le navigateur."""
    if "youtube music" in title_low:
        return 0x20  # Espace
    if "youtube" in title_low:
        return 0x4B  # K
    if "deezer" in title_low:
        return 0x20
    return None


def press_play_in_browser() -> bool:
    """Chrome bloque la lecture auto : une vraie frappe clavier dans la page compte comme un geste de
    l'utilisateur et débloque la lecture. Uniquement si la fenêtre au premier plan est le bon site."""
    hwnd = user32.GetForegroundWindow()
    t = ctypes.create_unicode_buffer(512); user32.GetWindowTextW(hwnd, t, 512)
    key = _page_key(t.value.lower())
    if key is None:
        return False
    user32.keybd_event(key, 0, 0, 0); user32.keybd_event(key, 0, 2, 0)
    return True


def _silence_others() -> set:
    """Avant une NOUVELLE musique : pause de celle qui joue (sinon, dans le navigateur, un 2e onglet s'ouvre et les
    deux jouent en même temps). Renvoie les titres mis en pause, à ne pas relancer ensuite."""
    try:
        from . import media
        return media.pause_all()
    except Exception:
        return set()


def _autoplay(after=3, keywords=None, skip=()):
    """Après ouverture : premier plan, puis lecture si rien ne joue (vérifie ensuite que ça joue).
    skip : titres de l'ancienne musique, jamais relancés."""
    import threading

    def run():
        time.sleep(after)
        for _ in range(6):
            if _is_playing():
                return
            try:
                from . import media
                media.ensure_playing(timeout=1.5, skip=skip) if keywords is None else \
                    media.ensure_playing(keywords=keywords, timeout=1.5, skip=skip)
            except Exception:
                pass
            time.sleep(1.6)
            if _is_playing():
                return
            wins = [w for w in core._windows() if w[1] in core.BROWSERS]
            if wins:
                core._force_front(wins[0][0]); time.sleep(0.4)
                press_play_in_browser()
            time.sleep(1.5)
        if not _is_playing():  # vérifié : rien ne joue toujours -> on le dit au lieu de laisser croire que c'est fait
            core._problem("La musique ne démarre pas : appuyez sur lecture dans la fenêtre, ou dites « lecture ».")
    threading.Thread(target=run, daemon=True).start()


def resume() -> str:
    if _is_playing():
        return "C'est déjà en lecture."
    try:
        from . import media
        if media.play():
            time.sleep(0.8)
            if _is_playing():
                return "Lecture lancée."
    except Exception:
        pass
    # pas de session média (page bloquée par la lecture auto) : frappe dans l'onglet du navigateur
    wins = [w for w in core._windows() if w[1] in core.BROWSERS and _page_key(w[2].lower())]
    if wins:
        core._force_front(wins[0][0]); time.sleep(0.4)
        press_play_in_browser()
        return "Lecture lancée."
    core._press(core.VK["play_pause"])
    return "Lecture lancée."


def pause_music() -> str:
    try:
        from . import media
        if media.pause():
            return "Pause."
    except Exception:
        pass
    core._press(core.VK["play_pause"])
    return "Pause."


def what_is_playing() -> str:
    try:
        from . import media
        t = media.now_playing()
        return f"C'est {t}." if t else "Rien ne joue en ce moment."
    except Exception:
        return "Je ne peux pas voir ce qui joue."


def spotify_play(query: str) -> str:  # compatibilité
    return play_music(query, "spotify")
