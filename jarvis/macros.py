"""Macros vocales : des commandes perso en plusieurs étapes, sans coder.
Fichier %APPDATA%\\Jarvis\\macros.json, par exemple :
{
  "mode jeu":   ["open:discord", "open:steam", "volume:60"],
  "mode cours": ["open:teams", "open:notion", "volume:20"],
  "bonne nuit": ["pause", "brightness:10", "lock"]
}
Étapes : open:<appli>, music:<recherche>, volume:<0-100>, brightness:<0-100>, url:<adresse>, pause, play, lock, say:<texte>
"""
import json
import logging
import re
import time

from . import actions, config

log = logging.getLogger("jarvis")
FILE = config.APP_DIR / "macros.json"
NAMES = {"open": "ouvrir", "music": "la musique", "volume": "le volume", "brightness": "la luminosité", "url": "le site", "lock": "verrouiller"}
EXAMPLE = {"mode jeu": ["open:discord", "open:steam", "volume:60"],
           "bonne nuit": ["pause", "brightness:10", "say:Bonne nuit."]}


def load() -> dict:
    if not FILE.exists():
        try:
            config.write_json(FILE, EXAMPLE, indent=2, backup=False)
        except OSError:
            pass
    try:
        return {k.lower().strip(): v if isinstance(v, list) else [v] for k, v in json.loads(FILE.read_text(encoding="utf-8-sig")).items()}
    except Exception as e:  # fichier modifié à la main : une virgule de trop, et aucune macro ne marchait sans qu'on sache pourquoi
        log.warning("macros.json illisible : %s", e)
        return {}


def run(steps) -> str:
    from . import arret
    said, failed = [], []
    for i, st in enumerate(steps):
        stop = arret.should_stop() if i else ("Arrêté." if arret.STOP.is_set() else "")
        if stop:  # Échap deux fois, ou souris reprise entre deux étapes
            return stop
        arret.mark()
        kind, _, arg = str(st).partition(":")
        kind, arg = kind.strip().lower(), arg.strip()
        try:
            res = ""
            if kind == "open":
                res = actions.open_app(arg)
            elif kind == "music":
                res = actions.play_music(arg, config.load().get("music_service", "youtube"))
            elif kind == "volume":
                res = actions.set_volume(int(arg))
            elif kind == "brightness":
                res = actions.set_brightness(int(arg))
            elif kind == "url":
                actions.open_url(arg if arg.startswith("http") else "https://" + arg)
            elif kind == "pause":
                actions.pause_music()
            elif kind == "play":
                actions.resume()
            elif kind == "lock":
                res = actions.system("lock")
            elif kind == "say":
                said.append(arg)
            else:
                failed.append(f"« {st} » (étape inconnue)")
            if re.search(r"(?i)introuvable|impossible|n'ai pas|pas install", str(res or "")):
                failed.append(NAMES.get(kind, kind) + (f" {arg}" if arg else ""))
            time.sleep(0.4)
        except Exception:
            log.exception("macro : étape %d", i + 1)
            failed.append(NAMES.get(kind, kind) + (f" {arg}" if arg else ""))
    if failed:  # le reste est fait, et la partie ratée est dite
        n = len(steps) - len(failed)
        return " ".join(said + [f"{n} étape{'s' if n > 1 else ''} sur {len(steps)} faite{'s' if n > 1 else ''}. Je n'ai pas réussi : {', '.join(failed)}."])
    return " ".join(said) or "C'est parti."


def match(t: str):
    """t = phrase nettoyée. Renvoie les étapes si elle correspond à une macro."""
    m = load()
    t2 = re.sub(r"^(lance|active|mets|passe en|passe|demarre|go)( le| la| en)? ", "", t).strip()
    for name, steps in m.items():
        from .router import _norm
        n = _norm(name)
        if t == n or t2 == n:
            return steps
    return None
