"""Arrêt brutal de Jarvis (le programme est tué d'un coup par une bibliothèque : aucune erreur Python, aucun message).

Nico, 31/12/2026 : Jarvis a disparu pendant l'entraînement à la voix, et rien n'était écrit nulle part. Désormais Python note l'endroit
exact dans `plantage.log` au moment où le programme meurt ; au démarrage suivant, c'est recopié dans le journal et signalé comme
n'importe quelle erreur (lignes de code seulement : aucune phrase, aucune donnée)."""
import faulthandler
import logging
import re

from . import config

log = logging.getLogger("jarvis")
FILE = config.APP_DIR / "plantage.log"
OPEN = config.APP_DIR / "en_cours"   # présent tant que Jarvis tourne : absent = fermé normalement
FATAL = re.compile(r"access violation|stack overflow|Segmentation fault|Fatal Python error|Aborted|Illegal instruction|Bus error", re.I)
_state = {"file": None, "last": ""}


def start() -> str:
    """Au lancement : lit la trace d'un arrêt brutal de la fois d'avant, puis surveille cette session. Renvoie la trace, ou « »."""
    last = ""
    try:
        if FILE.exists():
            text = FILE.read_text(encoding="utf-8", errors="replace")
            if FATAL.search(text) and OPEN.exists():
                last = summary(text)
        _state["last"] = last
        _state["file"] = open(FILE, "w", encoding="utf-8")  # reste ouvert : écrit par Python au moment où tout s'arrête
        faulthandler.enable(_state["file"], all_threads=True)
        OPEN.write_text("1", encoding="utf-8")  # contrôle ok : simple marqueur
    except Exception as e:
        log.warning("surveillance des arrêts brutaux impossible : %s", e)
    return last


def stop():
    """Fermeture normale."""
    try:
        OPEN.unlink(missing_ok=True)
    except OSError:
        pass


def summary(text: str) -> str:
    """La cause, puis les dernières lignes de code du fil fautif, puis où en étaient les autres fils de Jarvis."""
    dumps = re.split(r"(?m)^(?=Windows fatal exception|Fatal Python error)", text)
    text = next((d for d in reversed(dumps) if FATAL.search(d)), text)
    cause = text.strip().splitlines()[0][:120] if text.strip() else ""
    blocks = re.split(r"(?m)^(?=(?:Current )?[Tt]hread 0x)", text)
    line = lambda ln: re.sub(r'.*[\\/](\w+\.py)", line (\d+) in (\S+)', r"\1:\2 \3", ln.strip())
    out = [cause]
    for b in sorted(blocks[1:], key=lambda b: not b.startswith("Current")):
        ls = [line(x) for x in b.splitlines()[1:] if "File" in x]
        if b.startswith("Current"):
            out.append("fil en cause : " + " < ".join(ls[:8]))
        elif any("jarvis" in x.lower() for x in b.splitlines()) and ls:
            out.append("autre fil : " + " < ".join(ls[:3]))
    return "\n".join(out)[:2500]


def report(cfg):
    """Une fois Jarvis démarré : l'arrêt brutal de la fois d'avant est écrit dans le journal et signalé."""
    last, _state["last"] = _state["last"], ""
    if not last:
        return
    log.error("Jarvis s'était arrêté brutalement la dernière fois :\n%s", last)
    try:
        from . import feedback
        feedback.record(cfg, "exception", "", "arrêt brutal : " + last.replace("\n", " | "))
    except Exception:
        log.exception("signalement de l'arrêt brutal")
