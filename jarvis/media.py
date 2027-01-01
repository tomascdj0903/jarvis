"""Contrôle des lecteurs média via Windows (le même système que les touches média et le panneau
de volume) : sait ce qui joue et peut lancer la lecture, sans clé API, pour YouTube, YouTube Music,
Spotify, Deezer… dans le navigateur ou dans leur appli."""
import asyncio
import threading
import time


def _manager():
    from winrt.windows.media.control import \
        GlobalSystemMediaTransportControlsSessionManager as M
    return asyncio.run(_await(M.request_async()))


async def _await(op):
    return await op


def sessions():
    """[(appli, titre, artiste, en_lecture, session)]"""
    out = []
    mgr = _manager()
    for s in mgr.get_sessions():
        try:
            info = asyncio.run(_await(s.try_get_media_properties_async()))
            title, artist = info.title, info.artist
        except Exception:
            title, artist = "", ""
        status = s.get_playback_info().playback_status  # 4 = Playing
        out.append((s.source_app_user_model_id or "", title, artist, int(status) == 4, s))
    return out


# ---------- musique coupée le temps d'écouter la personne ----------
# Elle repart 0,3 s plus tard. « Mets la musique en pause » était donc défait aussitôt, et « c'est quoi cette musique ? » répondait
# « rien ne joue » (1er janvier 2027) : pendant ce court moment, la musique compte comme « en lecture », et toute pause demandée
# annule la reprise.
_ducked = {"on": False, "title": "", "artist": "", "session": None}


def duck() -> bool:
    """Coupe la musique pendant que la personne parle. True si quelque chose jouait."""
    for _, title, artist, playing, s in sessions():
        if playing:
            if not asyncio.run(_await(s.try_pause_async())):
                return False
            _ducked.update(on=True, title=title, artist=artist, session=s)
            return True
    return False


def unduck():
    """La phrase est entendue : la musique repart, sauf si une pause a été demandée entre-temps."""
    if _ducked["on"]:
        _ducked["on"] = False
        try:
            asyncio.run(_await(_ducked["session"].try_play_async()))  # le même lecteur, même s'il y en a plusieurs
        except Exception:
            play()


def is_playing() -> bool:
    return bool(_ducked["on"]) or any(p for _, _, _, p, _ in sessions())


def now_playing() -> str:
    try:
        title, artist = next(((t, a) for _, t, a, playing, _ in sessions() if playing and t),
                             (_ducked["title"], _ducked["artist"]) if _ducked["on"] else ("", ""))
        if title:
            return f"{title}" + (f" de {artist}" if artist else "")
    except Exception:
        pass
    return ""


def pause_all() -> set:
    """Met en pause TOUT ce qui joue (onglets YouTube du navigateur compris). Renvoie les titres mis en pause."""
    paused = {_ducked["title"]} if _ducked["on"] and _ducked["title"] else set()
    _ducked["on"] = False  # une autre musique arrive : l'ancienne ne repart pas
    try:
        for app, title, _, playing, s in sessions():
            if playing:
                asyncio.run(_await(s.try_pause_async()))
                paused.add(title)
    except Exception:
        pass
    return paused


def ensure_playing(keywords=("chrome", "msedge", "firefox", "opera", "brave", "spotify", "deezer"),
                   timeout=12.0, after: float = 0.0, skip=()):
    """Attend qu'un lecteur apparaisse puis lance la lecture s'il est en pause (en arrière-plan).
    skip : titres à ne JAMAIS relancer (l'ancienne musique mise en pause pour la nouvelle)."""
    def run():
        t0 = time.time()
        time.sleep(after)
        while time.time() - t0 < timeout:
            try:
                for app, title, _, playing, s in sessions():
                    if any(k in app.lower() for k in keywords) and title and title not in skip:
                        if not playing:
                            asyncio.run(_await(s.try_play_async()))
                        return
            except Exception:
                return
            time.sleep(0.8)
    threading.Thread(target=run, daemon=True).start()


def play() -> bool:
    """Lance la lecture du lecteur actif (au lieu de basculer pause/lecture à l'aveugle)."""
    try:
        mgr = _manager()
        s = mgr.get_current_session()
        if s:
            asyncio.run(_await(s.try_play_async()))
            return True
    except Exception:
        pass
    return False


def pause() -> bool:
    """Pause demandée par la personne. True si c'est fait (ou si la musique était déjà coupée pour l'écouter)."""
    if _ducked["on"]:
        _ducked["on"] = False
        return True
    return _pause_current()


def _pause_current() -> bool:
    try:
        s = _manager().get_current_session()
        if s:
            asyncio.run(_await(s.try_pause_async()))
            return True
    except Exception:
        pass
    return False
