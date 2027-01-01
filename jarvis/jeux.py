"""Jeux du PC : trouvés, lancés POUR DE VRAI et vérifiés (journaux de Nico, 26-28/12/2026).

- Steam : tous les disques (libraryfolders.vdf), numéro du jeu lu dans son manifeste ; Steam écrit dans le registre si
  le jeu tourne, se lance ou se met à jour -> Jarvis sait si ça a marché, réessaie quand Steam venait de démarrer (la
  1re demande est alors perdue : la page du jeu s'affiche mais il ne se lance pas), appuie sur « Jouer » en dernier
  recours, et dit la vérité sinon.
- « Ouvre la page de Call of Duty » : page du jeu dans la bibliothèque Steam, ou sur le magasin s'il n'est pas installé.
- Roblox : son raccourci pointe vers une ancienne version après chaque mise à jour -> version la plus récente cherchée.
"""
import logging
import os
import re
import threading
import time
import unicodedata
from pathlib import Path

log = logging.getLogger("jarvis")

# jeux très connus : « lance Fortnite » n'est jamais une musique, même s'il n'est pas installé
KNOWN = {"call of duty", "fortnite", "roblox", "minecraft", "valorant", "league of legends", "gta", "grand theft auto",
         "fifa", "ea fc", "ea sports fc", "rocket league", "apex legends", "overwatch", "counter strike", "cs go", "cs2",
         "among us", "brawlhalla", "genshin impact", "the sims", "les sims", "rainbow six", "rust", "ark",
         "dead by daylight", "fall guys", "geometry dash", "terraria", "the witcher", "cyberpunk", "elden ring",
         "red dead redemption", "assassin's creed", "assassins creed", "far cry", "battlefield", "pubg", "warzone", "warframe",
         "world of warcraft", "diablo", "hearthstone", "clash royale", "clash of clans", "brawl stars", "trackmania",
         "forza horizon", "f1 manager", "hogwarts legacy", "palworld", "helldivers", "marvel rivals", "phasmophobia",
         "lethal company", "garry's mod", "euro truck simulator", "farming simulator", "nba 2k", "stardew valley",
         "hollow knight", "subnautica", "sea of thieves", "destiny", "dofus", "osu", "halo", "arc raiders"}
SHORT = {"cod": "call of duty", "warzone": "call of duty", "lol": "league of legends", "csgo": "counter strike",
         "cs go": "counter strike", "cs": "counter strike", "cs2": "counter strike", "r6": "rainbow six",
         "siege": "rainbow six", "gta 5": "grand theft auto v", "gta v": "grand theft auto v", "gta": "grand theft auto",
         "rl": "rocket league", "dbd": "dead by daylight", "wow": "world of warcraft", "tft": "teamfight tactics",
         "rdr2": "red dead redemption 2", "rdr 2": "red dead redemption 2", "valo": "valorant", "mc": "minecraft",
         "gmod": "garry's mod", "ets2": "euro truck simulator 2", "ow": "overwatch", "fut": "ea sports fc"}
ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9", "x": "10"}
NOT_GAMES = re.compile(r"steamworks|redistribut|proton|steam linux|soundtrack|dedicated server|wallpaper engine", re.I)


def norm(t: str) -> str:
    """Nom comparable : sans ®, ™, accents ni ponctuation, chiffres romains en chiffres (« Black Ops II » = « 2 »)."""
    t = unicodedata.normalize("NFKD", re.sub(r"[®™©]", "", str(t or "")).lower())
    t = "".join(c for c in t if not unicodedata.combining(c)).replace("’", "'")
    ws = re.sub(r"[^a-z0-9']+", " ", t).split()
    return " ".join(ROMAN.get(w, w) if i else w for i, w in enumerate(ws))


def is_known(name: str) -> bool:
    n = norm(name)
    return n in SHORT or n in {norm(k) for k in KNOWN} or any(n.startswith(norm(k) + " ") for k in KNOWN if len(k) > 4)


# ---------- Steam ----------
def _reg(path: str, value: str, default=None):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            return winreg.QueryValueEx(k, value)[0]
    except (ImportError, OSError):
        return default


def steam_root():
    p = _reg(r"Software\Valve\Steam", "SteamPath")
    for c in ([Path(p)] if p else []) + [Path(r"C:\Program Files (x86)\Steam"), Path(r"C:\Program Files\Steam")]:
        try:
            if (c / "steamapps").exists():
                return c
        except OSError:
            pass
    return None


def libraries(root: Path) -> list:
    """Tous les dossiers de jeux Steam (« D:\\SteamLibrary »…)."""
    out = [root / "steamapps"]
    try:
        txt = (root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r'"(?:path|\d+)"\s+"([^"]+)"', txt):
            p = m.group(1).replace("\\\\", "\\")
            if re.match(r"^([A-Za-z]:|/)", p):
                out.append(Path(p) / "steamapps")
    except OSError:
        pass
    seen, uniq = set(), []
    for p in out:
        k = str(p).lower()
        if k not in seen and p.exists():
            seen.add(k)
            uniq.append(p)
    return uniq


def steam_games(root: Path = None) -> dict:
    """{nom du jeu: numéro} de tous les jeux Steam installés."""
    root = root or steam_root()
    out = {}
    for lib in libraries(root) if root else []:
        for acf in lib.glob("appmanifest_*.acf"):
            try:
                txt = acf.read_text(encoding="utf-8", errors="ignore")
                name = re.search(r'"name"\s+"([^"]+)"', txt).group(1)
                appid = re.search(r'"appid"\s+"(\d+)"', txt)
                if not NOT_GAMES.search(name):
                    out[name] = appid.group(1) if appid else acf.stem.split("_")[1]
            except (OSError, AttributeError):
                continue
    return out


def url_target(path: Path) -> str:
    """Raccourci .url du Bureau : « steam://rungameid/1938090 » ou « com.epicgames… », sinon « »."""
    try:
        txt = Path(path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    m = re.search(r"(?im)^URL=((?:steam|com\.epicgames\.launcher)://\S+)", txt)
    return m.group(1).strip() if m else ""


def app_id(target: str) -> str:
    m = re.match(r"steam://(?:rungameid|run|launch)/(\d+)", str(target or ""))
    return m.group(1) if m else ""


def match(name: str, catalog) -> str | None:
    """Le jeu du catalogue qui correspond : exact, abréviation (« cod », « gta 5 »), début, mots, initiales, sons proches."""
    from . import sons
    n = norm(name)
    if len(n) < 2:
        return None
    by = {}
    for k in catalog:
        by.setdefault(norm(k), k)
    wants = list(dict.fromkeys([n, norm(SHORT.get(n, n))]))
    for w in wants:
        if w in by:
            return by[w]
    for w in wants:
        ws = w.split()
        cands = [k for k in by if k.startswith(w + " ")] or \
                ([k for k in by if all(x in k.split() for x in ws)] if len(w) >= 3 else [])
        if cands:
            return by[min(cands, key=len)]
    if 2 <= len(n) <= 5 and " " not in n:  # initiales : « tlou » = The Last of Us
        cands = [k for k in by if len(k.split()) >= 2 and "".join(x[0] for x in k.split()).startswith(n)]
        if cands:
            return by[min(cands, key=len)]
    key, _ = sons.closest(n, list(by), 0.8)  # « colle of duty », « fort naïte »
    return by[key] if key else None


def _state(appid: str) -> dict:
    base = rf"Software\Valve\Steam\Apps\{appid}"
    return {"running": bool(_reg(base, "Running", 0)) or str(_reg(r"Software\Valve\Steam", "RunningAppID", 0)) == appid,
            "launching": bool(_reg(base, "Launching", 0)), "updating": bool(_reg(base, "Updating", 0)),
            "installed": bool(_reg(base, "Installed", 0)),
            "steam": bool(_reg(r"Software\Valve\Steam\ActiveProcess", "pid", 0)),
            "user": bool(_reg(r"Software\Valve\Steam\ActiveProcess", "ActiveUser", 0))}


def _press_play() -> bool:
    """Le jeu affiche sa page sans se lancer : on appuie sur « Jouer » dans la fenêtre de Steam."""
    from . import uiclick
    for label in ("Jouer", "Play", "Lancer"):
        if uiclick.click(f"{label} dans Steam"):
            return True
    return False


def follow(appid: str, name: str, start, tell, state=_state, press=_press_play, sleep=time.sleep, clock=time.time) -> str:
    """Suit le lancement (en arrière-plan) et recommence si besoin. Renvoie ce qui s'est passé :
    « lancé », « mise à jour », « échec »."""
    cold = not state(appid)["user"]  # Steam pas encore ouvert ou pas connecté
    t0, resent, pressed, told = clock(), 0, False, False
    while clock() - t0 < (150 if cold else 75):
        sleep(1.0)
        s = state(appid)
        if s["running"]:
            log.info("jeu %s : lancé (%.0f s)", name, clock() - t0)
            return "lancé"
        if s["updating"]:
            if not told:
                tell(f"Steam met {name} à jour : il se lancera quand ce sera fini.")
                told = True
            if clock() - t0 > 20:
                return "mise à jour"
            continue
        if s["launching"]:
            continue
        if cold and s["user"] and not resent:  # Steam vient de se connecter : la 1re demande a été perdue
            sleep(4.0)
            if not state(appid)["running"]:
                log.info("jeu %s : Steam est prêt, demande renvoyée", name)
                start()
            resent, t0, cold = 1, clock(), False
            continue
        waited = clock() - t0
        if not cold and waited > 12 and resent < 2:
            resent += 1
            start()
            sleep(3.0)
        elif not cold and waited > 28 and not pressed:
            pressed = True
            log.info("jeu %s : toujours pas lancé, clic sur « Jouer » : %s", name, press())
    log.info("jeu %s : pas lancé, état %s", name, state(appid))
    tell(f"{name} ne se lance pas. Regarde dans Steam : il demande peut-être une mise à jour ou un clic de ta part.")
    return "échec"


def launch(name: str, target: str) -> str:
    """Lance un jeu Steam / Epic et vérifie. Phrase à dire."""
    from . import actions
    name = re.sub(r"[®™©]", "", name).strip()
    appid = app_id(target)

    def start():
        os.startfile(f"steam://rungameid/{appid}" if appid else target)
    if appid and _state(appid)["running"]:
        return f"{name} est déjà lancé."
    start()
    if appid:
        def watch():
            try:
                follow(appid, name, start, actions._problem)
            except Exception:  # Steam désinstallé ou refusé entre-temps : on le dit au lieu de se taire
                log.exception("jeu %s", name)
                actions._problem(f"Je n'ai pas réussi à lancer {name}.")
        threading.Thread(target=watch, daemon=True).start()
    return f"Je lance {name}."


# ---------- page d'un jeu ----------
def _store_search(name: str):
    """(numéro, nom) du jeu sur le magasin Steam (recherche officielle, sans clé), ou None."""
    import requests
    r = requests.get("https://store.steampowered.com/api/storesearch/", timeout=8,
                     params={"term": name, "l": "french", "cc": "FR"})
    items = (r.json().get("items") or []) if r.ok else []
    if not items:
        return None
    best = match(name, [i["name"] for i in items]) or items[0]["name"]
    it = next(i for i in items if i["name"] == best)
    return str(it["id"]), it["name"]


def page(name: str, games=None, search=_store_search, opener=None):
    """« Ouvre la page de Call of Duty » : bibliothèque Steam si le jeu est installé, sinon le magasin.
    None si ce n'est pas un jeu connu (le routeur continue)."""
    open_ = opener or (lambda u: os.startfile(u))
    name = re.sub(r"^(?:du |de la |de l'|de |d'|le |la |l'|jeu |mon jeu )+", "", name.strip())
    games = steam_games() if games is None else games
    key = match(name, games)
    if key:
        open_(f"steam://nav/games/details/{games[key]}")
        return f"Page de {re.sub(r'[®™©]', '', key).strip()} ouverte dans Steam."
    if not is_known(name):
        return None
    try:
        hit = search(SHORT.get(norm(name), name))
    except Exception as e:
        log.warning("magasin Steam : %s", e)
        hit = None
    if not hit:
        return None
    try:
        open_(f"steam://store/{hit[0]}")
    except OSError:  # Steam n'est pas installé
        open_(f"https://store.steampowered.com/app/{hit[0]}")
    return f"Page de {re.sub(r'[®™©]', '', hit[1]).strip()} ouverte sur le magasin Steam (il n'est pas installé)."


# ---------- Roblox ----------
def roblox_exe(roots=None):
    """RobloxPlayerBeta.exe de la version la plus récente (le raccourci garde souvent l'adresse d'une ancienne)."""
    roots = roots or [Path(os.environ.get("LOCALAPPDATA", "")) / "Roblox" / "Versions",
                      Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Roblox" / "Versions"]
    found = []
    for r in roots:
        try:
            found += list(r.glob("*/RobloxPlayerBeta.exe"))
        except OSError:
            pass
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def launch_roblox() -> bool:
    import subprocess
    exe = roblox_exe()
    if exe:
        try:
            subprocess.Popen([str(exe), "--app"], cwd=str(exe.parent))
            return True
        except OSError as e:
            log.warning("roblox : %s", e)
    try:
        os.startfile("roblox://navigation/home")
        return True
    except OSError:
        return False
