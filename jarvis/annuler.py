"""« Annule ça » (audit du 28/12/2026 : rien n'était annulable, et « stop » n'empêchait pas le PC de s'éteindre).

- Chaque action annulable dépose ici COMMENT la défaire (push). « Annule » défait la dernière, puis celle d'avant…
- Extinction / redémarrage / veille en attente (plan) : tout « non, stop, attends, annule… » l'arrête, avant toute autre règle."""
import collections
import logging
import re
import threading
import time

log = logging.getLogger("jarvis")
KEEP_S = 15 * 60
_done = collections.deque(maxlen=30)   # (heure, quoi, fonction)
_lock = threading.Lock()
PENDING = {"what": "", "until": 0.0, "cancel": None}


def push(what: str, fn):
    """what : « le rappel « dentiste » » ; fn() défait l'action (renvoie une phrase, ou None)."""
    with _lock:
        _done.append((time.time(), what, fn))


def clear():
    with _lock:
        _done.clear()
    PENDING.update(what="", until=0.0, cancel=None)


def plan(what: str, seconds: float, cancel=None):
    PENDING.update(what=what, until=time.time() + float(seconds) + 5, cancel=cancel)


def unplan():
    PENDING.update(what="", until=0.0, cancel=None)


def pending() -> str:
    return PENDING["what"] if PENDING["what"] and time.time() < PENDING["until"] else ""


ASK = re.compile(r"^(?:non |nan |euh |ah |oula |mince |zut |merde |bon |ok |mais |stop |finalement |oups )*"
                 r"(?:annule(?:r|s|z)?(?: (?:ca|tout|tout ca|cela|la derniere action|ce que tu viens de faire|ton action|le dernier(?: truc| ordre)?|stp|vite))*|"
                 r"defais(?: ca)?|reviens en arriere|retour en arriere|remets comme (?:avant|c'etait)|laisse tomber|oublie ce que je viens de dire|"
                 r"finalement non|non finalement|j'ai change d'avis|undo|cancel)$")
# pendant que le PC est sur le point de s'éteindre : n'importe quel refus suffit
REFUSE = re.compile(r"\b(non|nan|nope|stop|annule\w*|attends?|attend|arrete|arreter|laisse|pas|finalement|cancel|oublie|minute|surtout|touche|halte|jamais|wait|no)\b")


_WITH = set("""l le la les un une ca c ce cela tout de d des du ne n me m te t se s je j tu toi moi il est etait en a au et ou que qu mais euh ah oh oula bon ok jarvis
 surtout pas plus maintenant tout suite encore attends attend seconde secondes minute minutes stp svp plait vite merde mince zut arret extinction veille redemarrage
 eteins eteint eteindre redemarre redemarrer arreter annuler ordi ordinateur pc machine allume allumer ouvert tranquille faire fais veux voulais peux besoin finalement
 change avis d'avis d'accord j'ai ai pardon trompe erreur l'arret l'extinction l'ordi l'ordinateur n'eteins t'arrete s'il l'eteins""".split())


def refuse(t: str) -> bool:
    """Phrase courte qui veut dire « n'éteins pas », pendant le compte à rebours. « Arrête le pomodoro » n'en est pas une."""
    ws = str(t or "").split()
    return bool(ws) and len(ws) <= 9 and bool(REFUSE.search(t)) and all(w in _WITH or REFUSE.fullmatch(w) for w in ws)


SOFT = re.compile(r"laisse tomber|finalement|change d'avis|^non")


def undo(asked="annule") -> str:
    """« Laisse tomber », « finalement non » : seulement si l'action vient d'avoir lieu (1 min) ; sinon Jarvis acquiesce."""
    if SOFT.search(asked) and "annule" not in asked and (not _done or time.time() - _done[-1][0] > 60):
        return "D'accord."
    while True:
        with _lock:
            if not _done:
                return "Je n'ai rien de récent à annuler."
            t, what, fn = _done.pop()
        if time.time() - t > KEEP_S:
            clear()
            return "Je n'ai rien de récent à annuler."
        try:
            msg = fn()
        except Exception:
            log.exception("annuler")
            return f"Je n'ai pas réussi à annuler {what}."
        if msg is False:
            continue  # déjà défait autrement : on passe à l'action d'avant
        return msg or f"C'est annulé : {what}."
