"""Synthèse vocale edge-tts en fichier mp3, avec un cache des phrases courtes (« C'est fait. », « Volume à 50 %. »)
pour les dire sans attendre. Utilisée par la voix du PC et par les réponses vocales du bot Discord."""
import asyncio
import logging
import os
import tempfile
import threading
import time

log = logging.getLogger("jarvis")

CACHE_MAX_CHARS = 90   # « C'est fait. », « Volume à 50 %. »… : gardées pour être dites sans attendre
CACHE_FILES = 300


def _cache_dir():
    from .config import APP_DIR
    d = APP_DIR / "voix_cache"
    d.mkdir(exist_ok=True)
    return d


def in_cache(path) -> bool:
    """Le fichier est-il dans le cache des phrases (à garder, jamais effacé après lecture) ?"""
    try:
        return os.path.dirname(os.path.abspath(path)) == os.path.abspath(str(_cache_dir()))
    except Exception:
        return False


def tts_file(text: str, voice: str, rate="+5%"):
    """Fichier mp3 de la phrase -> (chemin ou None si la voix en ligne échoue, vient_du_cache)."""
    import hashlib
    import edge_tts
    cache = None
    if len(text) <= CACHE_MAX_CHARS:
        try:
            cache = _cache_dir() / (hashlib.sha1(f"{voice}|{rate}|{text}".encode()).hexdigest()[:20] + ".mp3")
            if cache.exists() and cache.stat().st_size > 0:
                os.utime(cache)  # récemment utilisée : gardée
                return str(cache), True
        except OSError:
            cache = None
    path = os.path.join(tempfile.gettempdir(), f"jarvis_{threading.get_ident()}_{int(time.time()*1000)}.mp3")
    for attempt in range(2):  # 2 essais avant de passer à la voix Windows (qui change le timbre)
        try:
            asyncio.run(asyncio.wait_for(edge_tts.Communicate(text, voice, rate=rate).save(path), timeout=8))
            if os.path.exists(path) and os.path.getsize(path) > 0:
                break
        except Exception as e:
            log.warning("voix edge-tts (essai %d) : %s", attempt + 1, str(e)[:120])
    else:
        return None, False
    if cache is not None:
        try:
            os.replace(path, cache)
            files = sorted(cache.parent.glob("*.mp3"), key=lambda p: p.stat().st_mtime)
            for old in files[:-CACHE_FILES]:
                old.unlink()
            return str(cache), False  # fabriquée à l'instant (le journal ne dit « cache » que si elle y était déjà)
        except OSError:
            pass
    return path, False


