"""Listes (« ajoute du lait à la liste de courses », « lis ma liste ») et Pomodoro (« lance un pomodoro »,
« 25 minutes de travail »). Les listes restent sur le PC (listes.json)."""
import json
import re
import threading
import time
import unicodedata

from . import annuler, config
from .config import APP_DIR

FILE = APP_DIR / "listes.json"
DEFAULT = "courses"


def _n(s):
    s = unicodedata.normalize("NFD", str(s).lower().replace("œ", "oe"))  # « œufs » écrit ou « oeufs » transcrit
    return re.sub(r"\s+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).strip()


def _load() -> dict:
    d = config.read_json(FILE, dict, dict)
    return {str(k): [str(x) for x in v] for k, v in d.items() if isinstance(v, list)}


def _save(d):
    config.write_json(FILE, d)


def _list_name(name):
    n = _n(name or DEFAULT)
    n = re.sub(r"^(la |ma |mes |les |une |de |des )+", "", n)
    n = re.sub(r"^liste (des |de |d'|du |a )?", "", n).strip()
    n = {"achat": DEFAULT, "achats": DEFAULT, "course": DEFAULT, "commissions": DEFAULT, "supermarche": DEFAULT}.get(n, n)
    n = re.sub(r"\ba faire$", "à faire", n)  # le routeur a enlevé l'accent
    return n or DEFAULT


def _items(text):
    """« du lait, des œufs et du pain » -> ["lait", "œufs", "pain"]"""
    # le routeur enlève les virgules : « du pain du beurre » se coupe aussi devant chaque article
    parts = re.split(r"\s*,\s*|\s+et\s+|\s+puis\s+|\s+(?=(?:du|des|de la|de l')\s)", text.strip(" .!"))
    out = []
    for p in parts:
        p = re.sub(r"^(?:(?:du|de la|des|un|une|le|la|les)\s+|(?:de l|l|d)['’]\s*)", "", p.strip(), flags=re.I).strip()
        if p:
            out.append(p)
    return out


def add(items: str, name=None) -> str:
    d = _load()
    ln = _list_name(name)
    cur = d.setdefault(ln, [])
    new = list({_n(i): i for i in _items(items) if _n(i) not in {_n(x) for x in cur}}.values())
    if not new:
        return f"C'est déjà sur la liste {ln}." if _items(items) else "Qu'est-ce que j'ajoute ?"
    cur.extend(new)
    _save(d)
    annuler.push(f"l'ajout de {', '.join(new)}", lambda: _undo(ln, lambda l: [x for x in l if x not in new]))
    return f"Ajouté à la liste {ln} : {', '.join(new)}."


def remove(items: str, name=None) -> str:
    d = _load()
    ln = _list_name(name)
    cur = d.get(ln, [])
    gone = []
    for it in _items(items):
        hit = next((x for x in cur if _n(x) == _n(it)), None) or \
            next((x for x in cur if re.search(rf"\b{re.escape(_n(it))}", _n(x))), None)  # « eau » n'est pas « gâteau »
        if hit:
            cur.remove(hit)
            gone.append(hit)
    if not gone:
        return f"Je ne trouve pas ça sur la liste {ln}."
    _save(d)
    annuler.push(f"le retrait de {', '.join(gone)}", lambda: _undo(ln, lambda l: l + [x for x in gone if x not in l]))
    return f"Retiré de la liste {ln} : {', '.join(gone)}."


def read(name=None) -> str:
    d = _load()
    ln = _list_name(name)
    cur = d.get(ln, [])
    if not cur:
        return f"La liste {ln} est vide."
    return f"Liste {ln}, {len(cur)} élément{'s' if len(cur) > 1 else ''} : {', '.join(cur)}."


def _undo(ln, fn):
    d = _load()
    d[ln] = fn(d.get(ln, []))
    _save(d)


def clear(name=None, confirm=None) -> str:
    d = _load()
    ln = _list_name(name)
    if not d.get(ln):
        return f"La liste {ln} est déjà vide."
    old = d[ln]
    if confirm and not confirm(f"Je vide la liste {ln} ({len(old)} élément{'s' if len(old) > 1 else ''}) ?"):
        return "D'accord, je la garde."
    d[ln] = []
    _save(d)
    annuler.push(f"la liste {ln} vidée", lambda: _undo(ln, lambda l: old + [x for x in l if x not in old]))
    return f"Liste {ln} vidée."


def all_lists() -> str:
    d = {k: v for k, v in _load().items() if v}
    if not d:
        return "Aucune liste pour l'instant. Dites par exemple « ajoute du lait à la liste de courses »."
    return "Vos listes : " + ", ".join(f"{k} ({len(v)})" for k, v in d.items()) + "."


_L = r"(?:(?:a |dans |sur )?(?:la |ma |mes |une )?liste(?: des(?= )| de(?= )| d'| du(?= )| a(?= ))? ?(?P<l>[\w' -]+?))"


_DRY = re.compile(r"^(?:ajoute|rajoute|mets|met|note|enleve|retire|supprime|barre|efface|raye|vide|reinitialise|lis|dis|donne|montre|rappelle)"
                  r"\b.*\bliste\b|^(?:la |ma )?liste (?:de|des|d'|du)\b|^(?:quelles sont |c'est quoi )?mes listes$"
                  r"|pomodoro|^\d+ minutes de (?:travail|boulot|revisions?|concentration)$")


def handle_dry(t: str) -> bool:
    """Vrai si la phrase parle d'une liste ou d'un Pomodoro (sans rien modifier)."""
    return bool(_DRY.search(t or ""))


def handle(t: str, confirm=None, raw=None):
    """Phrase nettoyée par le routeur -> réponse, ou None. raw(morceau) rend les mots d'origine (accents, virgules)."""
    raw = raw or (lambda s: s)
    m = re.match(r"^(?:ajoute|rajoute|mets|met|note)( moi)? (?P<i>.+?) (?:a|dans|sur) (?:la |ma |une )?liste(?: des(?= )| de(?= )| d'| du(?= )| a(?= ))? ?(?P<l>[\w' -]*)$", t)
    if m:
        return add(raw(m.group("i")), raw(m.group("l")) if m.group("l") else None)
    m = re.match(r"^(?:ajoute|rajoute|note)( moi)? (?P<i>.+?) (?:aux|dans les|sur les|a mes|dans mes) courses$", t)
    if m:
        return add(raw(m.group("i")))
    m = re.match(r"^(?:enleve|retire|supprime|barre|efface|raye)( moi)? (?P<i>.+?) (?:de|des|du) (?:la |ma )?liste(?: des(?= )| de(?= )| d'| du(?= )| a(?= ))? ?(?P<l>[\w' -]*)$", t)
    if m:
        return remove(raw(m.group("i")), m.group("l") or None)
    m = re.match(r"^(?:vide|efface|reinitialise)( moi)? (?:la |ma )?liste(?: des(?= )| de(?= )| d'| du(?= )| a(?= ))? ?(?P<l>[\w' -]*)$", t)
    if m:
        return clear(m.group("l") or None, confirm)
    m = re.match(r"^(?:lis|dis|donne|montre|rappelle)?( moi)? ?(?:qu'est ce qu'il y a (?:sur|dans) |c'?est quoi |c est quoi |quelle est )?(?:la |ma )?liste(?: des(?= )| de(?= )| d'| du(?= )| a(?= ))? ?(?P<l>[\w' -]*)$", t)
    if m and (t.startswith(("lis", "dis", "donne", "montre", "rappelle", "qu'est", "ma liste", "la liste", "c'est quoi",
                            "cest quoi", "c est quoi", "quelle est"))):
        return read(m.group("l") or None)
    if re.match(r"^(?:quelles sont |c'est quoi )?mes listes$", t):
        return all_lists()
    return None


# ---------------------------------------------------------------- Pomodoro
class Pomodoro:
    """25 min de travail / 5 min de pause, 4 fois, puis une longue pause de 15 min. Annonces à voix haute."""

    def __init__(self):
        self.timer, self.phase, self.count, self.ends, self.say = None, None, 0, 0, None
        self.work, self.short, self.long = 25 * 60, 5 * 60, 15 * 60

    def _go(self, phase, seconds, msg):
        if self.timer:
            self.timer.cancel()
        self.phase, self.ends = phase, time.time() + seconds
        self.timer = threading.Timer(seconds, self._next)
        self.timer.daemon = True
        self.timer.start()
        return msg

    def _next(self):
        say = self.say or (lambda t: None)
        if self.phase is None:
            return  # arrêté pile à cet instant
        if self.phase == "travail":
            self.count += 1
            if self.count % 4 == 0:
                say(self._go("pause", self.long, f"Bravo, {self.count} sessions ! Longue pause de 15 minutes."))
            else:
                say(self._go("pause", self.short, f"Session {self.count} terminée. Pause de 5 minutes."))
        else:
            say(self._go("travail", self.work, f"Fin de la pause. Session {self.count + 1} : {self.work // 60} minutes de travail."))

    def start(self, say, minutes=None):
        self.say = say
        self.work = min(180, max(1, int(minutes))) * 60 if minutes else 25 * 60
        self.count = 0
        return self._go("travail", self.work, f"Pomodoro lancé : {self.work // 60} minutes de travail, je vous préviens à la pause.")

    def stop(self):
        if not self.timer:
            return "Aucun Pomodoro en cours."
        self.timer.cancel()
        self.timer, self.phase = None, None
        return f"Pomodoro arrêté après {self.count} session{'s' if self.count > 1 else ''}."

    def status(self):
        if not self.timer:
            return "Aucun Pomodoro en cours."
        left = max(0, int(self.ends - time.time()))
        return f"{'Travail' if self.phase == 'travail' else 'Pause'} : encore {left // 60} min {left % 60:02d} s. " \
               f"{self.count} session{'s' if self.count > 1 else ''} terminée{'s' if self.count > 1 else ''}."


POMO = Pomodoro()


def pomodoro(t: str, say):
    if re.match(r"^(arrete|stoppe|stop|coupe|annule|termine)( le| mon)? (pomodoro|minuteur de travail|session de travail)$", t):
        return POMO.stop()
    if re.match(r"^(ou j'en suis|il reste combien|combien de temps reste)( dans| du| au)? (le |mon )?pomodoro|^pomodoro( ou j'en suis| status)$", t):
        return POMO.status()
    m = re.match(r"^(lance|demarre|commence|mets)( moi)?( un| le| mon)? pomodoro( de (?P<m>\d+) ?(min|minutes)?)?$", t) or \
        re.match(r"^(?P<m>\d+) minutes de (travail|boulot|revisions?|concentration)$", t) or \
        re.match(r"^(mode )?(travail|concentration|revisions?)( pendant)? (?P<m>\d+) minutes$", t)
    if m:
        mins = m.groupdict().get("m")
        return POMO.start(say, int(mins) if mins and 5 <= int(mins) <= 120 else None)
    return None
