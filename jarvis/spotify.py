"""Spotify : la musique demandée DÉMARRE, sans clé ni compte Premium (journaux de Nico, 27/12/2026 : « Je lance Béné de
PNL sur Spotify » affichait la recherche sans rien lancer).

1. Le vrai titre est cherché dans le catalogue public de Deezer (« la musique baignée de PNL » -> Béné, PNL).
2. La recherche s'ouvre dans Spotify, même fermé (appli classique, appli du Microsoft Store ou appli web installée).
3. Jarvis appuie sur le bouton « Lire Béné de PNL » de la page (accessibilité de Windows), sinon double-clic sur la ligne.
4. Windows dit ce qui joue vraiment : Jarvis n'annonce la musique que si elle a démarré.
"""
import json
import logging
import os
import re
import time
from urllib.parse import quote

log = logging.getLogger("jarvis")

PLAY = re.compile(r"^(?:lire|lecture(?: de)?|ecouter|lancer|play|reproducir|reproduzir|tocar|riproduci|abspielen)\s+(?P<what>.+)$")
FILLER = re.compile(r"^(?:(?:la|le|les|une?|des?|du|cette|ma|mon)\s+)*(?:musiques?|chansons?|sons?|titres?|morceaux?|morceau|clips?)\s+"
                    r"(?:de |d'|du |qui s'appelle |appelee? )?", re.I)
LIKED = re.compile(r"\b(titres? (que j'ai )?likes?|mes likes|titres aimes|coups? de coeur|playlist (des )?likes?)\b")


def _words(t):
    from .musique import _words as w
    return w(t)


# ---------- le vrai titre ----------
def _catalog(q: str) -> list:
    """[(numéro, titre, artiste)] du catalogue public Deezer (gratuit, sans clé)."""
    import requests
    r = requests.get("https://api.deezer.com/search", params={"q": q, "limit": 8}, timeout=6)
    return [(d["id"], d.get("title_short") or d["title"], d["artist"]["name"]) for d in (r.json().get("data") or [])]


def resolve(query: str, catalog=_catalog, propose=None):
    """(titre, artiste, sûr) pour une demande approximative ; (« », artiste, True) pour un artiste seul ; None si rien."""
    from . import musique as M
    q = FILLER.sub("", query.strip()).strip(" .!?") or query.strip()

    def best(text):
        hits = catalog(text)
        top = None
        for i, (tid, title, artist) in enumerate(hits):
            cover = M.match_score(text, title, artist)
            snd = max(M.sounds_like(text, f"{title} {artist}"), M.sounds_like(text, f"{artist} {title}"))
            s = cover + 0.5 * snd - 0.03 * i
            if top is None or s > top[0]:
                top = (s, tid, title, artist, cover, snd)
        return top
    try:
        got = best(q)
        if got is None and " " in q:  # sans les petits mots (« béné de pnl » -> « béné pnl »)
            got = best(" ".join(w for w in q.split() if w.lower() not in ("de", "du", "des", "la", "le", "les", "par")))
    except Exception as e:
        log.warning("catalogue musique : %s", e)
        return None
    if got:
        _, _, title, artist, cover, snd = got
        if _words(q) == _words(artist):
            return "", artist, True  # « mets PNL » : l'artiste
        if cover >= M.SURE or snd >= 0.75:
            return title, artist, True

    def search(h):
        t = best(h)
        return (t[1], t[2], t[3]) if t else (None, "", "")
    better = M.best_hypothesis(q, got[4] if got else 0.0, search=search, propose=propose)
    if better:
        return better[2], better[3], True
    return (got[2], got[3], False) if got else None


# ---------- le bouton « Lire … » ----------
def pick(names, title: str, artist: str):
    """Numéro du bouton « Lire <titre> de <artiste> » dans la liste des noms de boutons, ou None. Le bouton « Lecture »
    de la barre du bas (sans nom de titre) est ignoré : il relancerait l'ANCIENNE musique."""
    tw, aw = _words(title), _words(artist)
    best, best_s = None, 0.0
    for i, n in enumerate(names):
        m = PLAY.match(" ".join(_words(n)))
        if not m:
            continue
        have = set(m.group("what").split())
        ts = sum(w in have for w in tw) / len(tw) if tw else 0.0
        as_ = sum(w in have for w in aw) / len(aw) if aw else 0.0
        if (tw and ts < 0.6) or (not tw and as_ < 0.6):
            continue
        extra = max(0, len(have) - len(tw) - len(aw) - 3) * 0.05  # « Lire Béné (Remix) par DJ… » passe après
        s = 2 * ts + as_ - extra - 0.001 * i
        if s > best_s:
            best, best_s = i, s
    return best


def play_cli(a: dict) -> dict:
    """(Processus à part, voir uiclick) appuie sur le bouton de lecture du titre dans la fenêtre Spotify."""
    import uiautomation as auto
    from . import uiclick
    hwnd, title, artist = a["hwnd"], a.get("title", ""), a.get("artist", "")
    try:
        if uiclick.wake_chrome(hwnd):
            time.sleep(0.6)
    except Exception:
        pass
    root = auto.ControlFromHandle(hwnd)
    end, seen, last_error = time.time() + a.get("wait", 9), 0, ""
    while time.time() < end:
        buttons, rows = [], []
        try:
            for c, _d in auto.WalkControl(root, includeTop=False, maxDepth=60):
                if time.time() > end:
                    break
                try:
                    name = c.Name
                    if not name or len(name) > 200:
                        continue
                    if c.ControlType == auto.ControlType.ButtonControl:
                        buttons.append((c, name))
                    elif title and _words(name) == _words(title):
                        rows.append(c)
                except Exception:
                    continue
        except Exception as e:  # la page se recharge pendant la lecture (« COMError … aucun des abonnés », Nico 29/12) : on relit
            last_error = f"{type(e).__name__}: {str(e)[:80]}"
            time.sleep(0.4)
            try:
                root = auto.ControlFromHandle(hwnd)
            except Exception:
                pass
        seen = max(seen, len(buttons))
        i = pick([n for _, n in buttons], title, artist)
        if i is not None:
            c, name = buttons[i]
            try:
                c.GetInvokePattern().Invoke()
            except Exception:
                try:
                    c.Click(simulateMove=False, waitTime=0)
                except Exception as e:  # bouton remplacé entre-temps : on le recherche
                    last_error = f"{type(e).__name__}: {str(e)[:80]}"
                    time.sleep(0.3)
                    continue
            return {"result": name[:80], "how": "bouton"}
        if rows and time.time() > end - 4:  # pas de bouton : double-clic sur la ligne du titre
            c = rows[0]
            auto.SetForegroundWindow(hwnd) if hasattr(auto, "SetForegroundWindow") else None
            c.DoubleClick(simulateMove=False, waitTime=0)
            return {"result": c.Name[:80], "how": "ligne"}
        time.sleep(0.5)
    return {"result": None, "buttons": seen, **({"raté": last_error} if last_error else {})}


# ---------- lancer ----------
def _window():
    from . import actions as core
    w = next((x[0] for x in core._windows() if x[1] == "spotify.exe" and x[2]), None)
    if w:
        return w
    wins = core.app_windows("spotify")
    return wins[0] if wins else None


def _open(uri: str, web: str) -> bool:
    """Ouvre une page dans Spotify : appli (« spotify: »), sinon appli web installée, sinon le site."""
    from . import actions as core, musique
    try:
        os.startfile(uri)
        return True
    except OSError:
        pass
    if not musique.open_in_installed_app("spotify", web):
        core.open_url(web)
    return True


def _playing():
    """(titre, artiste) que Spotify joue en ce moment, ou None."""
    from . import media
    try:
        for app, title, artist, playing, _ in media.sessions():
            low = app.lower()
            if playing and title and ("spotify" in low or "chrome" in low or "msedge" in low or "crx" in low):
                return title, artist
    except Exception:
        pass
    return None


def play(query: str, resolver=resolve, opener=_open, window=_window, press=None, playing=_playing,
         sleep=time.sleep) -> str:
    """Joue un titre / un artiste sur Spotify et dit la vérité sur le résultat."""
    from . import uiclick
    press = press or (lambda a: uiclick._run("uimod", json.dumps({"m": "spotify", "f": "play_cli", "a": a}), timeout=20))
    if LIKED.search(" ".join(_words(query))):
        title, artist, text = "", "titres likes", "tes titres likés"
        opener("spotify:collection:tracks", "https://open.spotify.com/collection/tracks")
    else:
        got = resolver(query)
        title, artist = (got[0], got[1]) if got else (FILLER.sub("", query).strip(), "")
        text = f"{title} {artist}".strip() or query
        opener(f"spotify:search:{quote(text)}", f"https://open.spotify.com/search/{quote(text)}")
    said = f"« {title} » de {artist}" if title and artist and artist != "titres likes" else \
        "tes titres likés" if artist == "titres likes" else f"« {title or artist} »"
    before, hwnd = playing(), None
    for _ in range(30):  # Spotify fermé : il lui faut quelques secondes pour s'ouvrir
        hwnd = window()
        if hwnd:
            break
        sleep(0.5)
    if not hwnd:
        return f"J'ouvre Spotify sur {said}, mais sa fenêtre n'apparaît pas."
    try:
        res = press({"hwnd": hwnd, "title": title, "artist": "" if artist == "titres likes" else artist}
                    if artist != "titres likes" else {"hwnd": hwnd, "title": "titres likés", "artist": ""})
    except Exception as e:
        log.warning("spotify : %s", e)
        res = {}
    log.info("spotify « %s » -> %s : %s", query, said, res)
    if not res.get("result") and artist != "titres likes" and not artist:  # rien dans le catalogue : on ne dit pas « j'ai trouvé »
        return f"Je ne trouve pas {said} : j'ai peut-être mal entendu. Redis-moi le titre et l'artiste."
    if not res.get("result"):
        return f"J'ai trouvé {said} sur Spotify, mais je n'arrive pas à appuyer sur lecture. Clique sur le bouton vert."
    for _ in range(14):
        now = playing()
        if now and (now != before or set(_words(title)) & set(_words(now[0]))):
            return f"Je lance « {now[0]} » de {now[1]}." if now[1] else f"Je lance « {now[0]} »."
        sleep(0.5)
    return f"J'ai appuyé sur lecture pour {said}, mais Spotify ne joue pas."
