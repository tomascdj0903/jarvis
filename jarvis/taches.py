"""Tâches répétées : « tous les soirs à 22h, éteins l'ordi », « en semaine à 7h30, mets de la musique »,
« chaque lundi à 18h, rappelle-moi de sortir les poubelles ».
Stockées sur ce PC (%APPDATA%\\Jarvis\\taches.json), exécutées par le planificateur de Jarvis.
Sécurité : seules des actions connues sont acceptées (jamais une action improvisée par l'IA au moment voulu),
l'arrêt et le redémarrage laissent 2 minutes pour dire « annule l'arrêt », et une tâche manquée (PC éteint)
n'est PAS rattrapée plus tard (le PC ne s'éteint jamais à l'allumage)."""
import datetime as dt
import json
import logging
import re
import threading
import unicodedata
import uuid

from . import annuler, config

log = logging.getLogger("jarvis")
FILE = config.APP_DIR / "taches.json"
_lock = threading.Lock()
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
WINDOW_MIN = 10        # une tâche s'exécute au plus 10 min après son heure (sinon : sautée)
SHUTDOWN_DELAY = 120   # secondes laissées pour dire « annule l'arrêt »
SLEEP_DELAY = 60
NUM = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9,
       "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16, "vingt": 20,
       "trente": 30, "quarante": 40, "quarante cinq": 45, "cinquante": 50}

LABELS = {"shutdown": "éteindre l'ordinateur", "restart": "redémarrer l'ordinateur",
          "sleep": "mettre l'ordinateur en veille", "lock": "verrouiller la session"}
# commandes qu'une tâche ne lance jamais seule (elles demandent une confirmation ou touchent aux fichiers/à l'écran)
BLOCKED = re.compile(r"\b(clique|clic|appuie|tape|ecris|ecrit|dicte|supprime|efface|nettoie|libere|vide|empeche|"
                     r"desactive|deplace|range|ferme|desinstalle|organise)\b")
PC = r"(l'ordi|l'ordinateur|le pc|mon pc|mon ordi|mon ordinateur|la machine|l'ordi portable|tout)"


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFD", t.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^\w\s':]", " ", t).replace("-", " ")
    return re.sub(r"\s+", " ", t).strip()


# ---------------------------------------------------------------- stockage
def load():
    return config.read_json(FILE, list, list, lambda i: isinstance(i, dict) and {"id", "days", "time", "action"} <= set(i)
                            and isinstance(i["days"], list) and bool(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(i["time"]))))


def _save(items):
    config.write_json(FILE, items)


# ---------------------------------------------------------------- compréhension
_RECUR = re.compile(
    r"\b(tous les (jours|soirs|matins|midis|apres midis|nuits|week ends?|weekends?|"
    r"(?:(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)s?(?:,? (?:et )?)?)+)|"
    r"toutes les (nuits|soirees|matinees|journees)|"
    r"chaque (jour|soir|matin|midi|nuit|semaine|week end|weekend|(?:(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)(?:,? (?:et )?)?)+)|"
    r"en semaine|les jours de semaine|du lundi au vendredi|le week end|le weekend|les week ends?|"
    r"quotidiennement|chaque jour de la semaine)\b")
_TIME = re.compile(
    r"\b(?:a|vers|pour|des|dès)\s+(?P<h>\d{1,2})\s*(?:h|heures?|:)\s*(?P<m>\d{1,2})?(?:\s*(?:min|minutes?))?"
    r"(?P<pm>\s+du soir|\s+de l'apres midi|\s+du matin)?\b|\b(?:a|vers)\s+(?P<word>minuit|midi)\b")


def _days(rec: str):
    if re.search(r"week ?ends?", rec):
        return [5, 6]
    if re.search(r"semaine|du lundi au vendredi", rec) and "chaque semaine" not in rec:
        return [0, 1, 2, 3, 4]
    named = [i for i, j in enumerate(JOURS) if re.search(rf"\b{j}s?\b", rec)]
    return named or list(range(7))


def _hhmm(text: str, rec: str):
    """Heure de la tâche (h, min) ; « 10h » le soir = 22h."""
    words = "|".join(sorted(NUM, key=len, reverse=True))
    # nombres en lettres convertis seulement dans l'heure (« à dix heures trente »), pas dans le reste
    t = re.sub(rf"\b(a|vers|pour|des) ({words})\b", lambda m: f"{m.group(1)} {NUM[m.group(2)]}", text)
    t = re.sub(rf"\b(\d{{1,2}} ?(?:h|heures?)) ({words})\b", lambda m: f"{m.group(1)} {NUM[m.group(2)]}", t)
    m = _TIME.search(t)
    if not m:
        return None, t
    m_end = m.end()
    if m.group("word"):
        h, mi = (0, 0) if m.group("word") == "minuit" else (12, 0)
    else:
        h, mi = int(m.group("h")), int(m.group("m") or 0)
        after = t[m.end():m.end() + 14]
        if not m.group("m") and re.match(r"\s*et (demie?|quart)\b", after):  # « 22h et demie », « 7h et quart »
            q = re.match(r"\s*et (demie?|quart)\b", after)
            mi = 30 if q.group(1).startswith("demi") else 15
            m_end = m.end() + q.end()
        elif not m.group("m") and re.match(r"\s*moins le quart\b", after):
            q = re.match(r"\s*moins le quart\b", after)
            h, mi, m_end = (h - 1) % 24, 45, m.end() + q.end()
        pm = (m.group("pm") or "").strip()
        evening = bool(re.search(r"soir", rec)) or pm.startswith(("du soir", "de l'apres"))
        if 0 < h < 12 and evening and not pm.startswith("du matin"):
            h += 12
        if pm.startswith("du matin") and h == 12:
            h = 0
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return None, t
    return (h, mi), t[:m.start()] + " " + t[m_end:]


def _action(rest: str):
    """Ce qu'il faut faire, parmi les actions autorisées. Renvoie (type, détail) ou (None, raison)."""
    r = re.sub(r"^(et |puis |alors |,|:)+", "", rest).strip()
    r = re.sub(r"^(programme|planifie|prevois|organise moi|je veux que tu|il faut que tu|tu dois|tu peux|peux tu)\s+", "", r).strip()
    r = re.sub(r"\s+(s'il te plait|s'il vous plait|stp|svp|merci)$", "", r).strip()
    if re.search(rf"\b(eteins|eteint|eteindre|eteigne|extinction|arret|arrete|arreter|coupe|couper)\b.*{PC}|"
                 rf"^(eteins|eteindre|eteint)( tout)?$|\b(eteins|eteindre) {PC}", r):
        return "shutdown", None
    if re.search(rf"\b(redemarre|redemarrer|redemarrage|relance|relancer)\b.*{PC}", r):
        return "restart", None
    if re.search(rf"\b(mets|met|mettre|passe|passer)\b.*{PC}.*\bveille\b|\bmise en veille\b|^veille$", r):
        return "sleep", None
    if re.search(r"\b(verrouille|verrouiller|verrouillage)\b", r):
        return "lock", None
    m = re.search(r"\b(rappelle(?: moi)?|fais moi penser|dis moi)\s+(?:de |d'|que |qu'|a |qu |)?(?P<w>.+)$", r)
    if m:
        what = m.group("w").strip(" ,.")
        return ("remind", what) if what else (None, "rappel vide")
    if not r:
        return None, "rien à faire"
    if BLOCKED.search(r):
        return None, "action non autorisée"
    from . import router
    if router.looks_like_command(r):
        return "command", r
    return None, "inconnue"


def parse(text: str, now=None):
    """Phrase -> tâche (dict) ou None si ce n'est pas une tâche répétée ; {"error": …} si incomplète."""
    t = _norm(text)
    t = re.sub(r"^((hey|he|ok|dis|salut) )*jarvis\b[ ,]*", "", t)
    rec = _RECUR.search(t)
    if not rec:
        return None
    hm, rest = _hhmm(t, rec.group(0))
    if not hm:
        return {"error": "heure"}
    rest = _RECUR.sub(" ", rest)
    rest = re.sub(r"\s+", " ", rest).strip(" ,")
    kind, detail = _action(rest)
    if not kind:
        return {"error": detail, "phrase": rest}
    return {"days": _days(rec.group(0)), "time": f"{hm[0]:02d}:{hm[1]:02d}", "action": kind, "detail": detail}


# ---------------------------------------------------------------- en français
def say_days(days) -> str:
    days = sorted(set(days))
    if days == list(range(7)):
        return "tous les jours"
    if days == [0, 1, 2, 3, 4]:
        return "en semaine"
    if days == [5, 6]:
        return "le week-end"
    names = [JOURS[d] for d in days]
    return "le " + (names[0] if len(names) == 1 else ", le ".join(names[:-1]) + " et le " + names[-1])


def say_time(hhmm: str) -> str:
    h, m = (int(x) for x in hhmm.split(":"))
    if (h, m) == (0, 0):
        return "minuit"
    if (h, m) == (12, 0):
        return "midi"
    return f"{h} h" + (f" {m:02d}" if m else "")


def describe(task) -> str:
    what = LABELS.get(task["action"])
    if task["action"] == "remind":
        what = f"vous rappeler : {task['detail']}"
    elif task["action"] == "command":
        what = f"« {task['detail']} »"
    return f"{say_days(task['days'])} à {say_time(task['time'])}, {what}"


# ---------------------------------------------------------------- gestion
def add(task, now=None) -> str:
    now = now or dt.datetime.now()
    h, m = (int(x) for x in task["time"].split(":"))
    item = {"id": uuid.uuid4().hex[:8], "days": task["days"], "time": task["time"], "action": task["action"],
            "detail": task.get("detail"), "last_run": None}
    # créée après l'heure du jour : elle ne part pas tout de suite, elle commence au prochain jour prévu
    if now.time() >= dt.time(h, m):
        item["last_run"] = now.date().isoformat()
    with _lock:
        items = [i for i in load() if not (i["time"] == item["time"] and i["action"] == item["action"]
                                           and i.get("detail") == item["detail"])]  # pas de doublon
        items.append(item)
        _save(items)
    annuler.push(f"la tâche « {describe(item)} »", lambda: _save([i for i in load() if i["id"] != item["id"]]))
    extra = " Je préviens deux minutes avant : dites « annule l'arrêt » pour l'empêcher." if item["action"] in (
        "shutdown", "restart") else (" Je préviens une minute avant." if item["action"] == "sleep" else "")
    return f"C'est programmé : {describe(item)}.{extra}"


def list_text() -> str:
    items = sorted(load(), key=lambda i: i["time"])
    if not items:
        return "Vous n'avez aucune tâche programmée. Exemple : « tous les soirs à 22 heures, éteins l'ordi »."
    return "Vos tâches : " + " ; ".join(describe(i) for i in items[:6]) + "."


def remove(text: str, confirm=None) -> str:
    """« supprime la tâche de 22h », « annule la tâche éteindre », « supprime toutes mes tâches »."""
    t = re.sub(r"\b(de|d'|d) (\d)", r"a \2", _norm(text))  # « la tâche de 22h » -> « à 22h »
    items = load()
    if not items:
        return "Vous n'avez aucune tâche programmée."
    if re.search(r"\b(toutes|tout)\b", t):
        keep = []
    else:
        hm, _ = _hhmm(t, t)
        kind, _d = _action(re.sub(r"^(supprime|efface|annule|arrete|enleve|retire)( la| les| ma| mes)? (taches?|programmations?)( de| d'| qui| pour)?\s*", "", t))
        def hit(i):
            if hm and i["time"] != f"{hm[0]:02d}:{hm[1]:02d}":
                return False
            if kind in LABELS and i["action"] != kind:
                return False
            if not hm and kind not in LABELS:
                words = [w for w in re.findall(r"\w{4,}", t) if w not in ("supprime", "efface", "annule", "tache",
                                                                           "taches", "arrete", "enleve", "retire")]
                return bool(words) and any(w in _norm(describe(i)) for w in words)
            return True
        gone = [i for i in items if hit(i)]
        if not gone:
            return "Je n'ai pas trouvé cette tâche. " + list_text()
        if len(gone) > 1 and not hm and kind not in LABELS:
            return "Plusieurs tâches correspondent, précisez l'heure. " + list_text()
        keep = [i for i in items if i not in gone]
    if not keep and items and (len(items) > 1 or re.search(r"\b(toutes|tout|(?:mes|les) taches)\b", _norm(text))) and confirm and not confirm(f"Je supprime {'tes ' + str(len(items)) + ' tâches' if len(items) > 1 else 'ta tâche'} ?"):
        return "D'accord, je les garde."
    with _lock:
        _save(keep)
    annuler.push("la suppression de tâches", lambda: _save(items))
    n = len(items) - len(keep)
    return "Toutes vos tâches sont supprimées." if not keep and n > 1 else (
        f"Tâche supprimée." if n == 1 else f"{n} tâches supprimées.")


def looks_like_task(text: str) -> bool:
    """Vrai si la phrase parle d'une tâche répétée ou de la liste des tâches (sans rien exécuter)."""
    t = _norm(text)
    return bool((_RECUR.search(t) and _TIME.search(t)) or re.search(r"\btaches?\b", t))


def handle(text: str, confirm=None):
    """Point d'entrée (routeur et IA) : crée, liste ou supprime. None si la phrase ne concerne pas les tâches."""
    t = _norm(text)
    t = re.sub(r"^((hey|he|ok|dis|salut) )*jarvis\b[ ,]*", "", t)
    if re.search(r"^(quelles sont |liste |dis moi |lis |montre )?(mes|les) taches( programmees| repetees| recurrentes)?$|"
                 r"^qu'est ce qui est programme$|^j'ai des taches( programmees)?$", t):
        return list_text()
    if re.search(r"^(supprime|efface|annule|enleve|retire)( la| les| ma| mes| toutes mes| toutes les)? (taches?|programmations?)\b", t):
        return remove(t, confirm)
    if _RECUR.search(t) and re.search(r"^(arrete|cesse|ne|n')\b|\bplus\b", t):  # « n'éteins plus l'ordi le soir »
        return remove(re.sub(r"^(arrete|cesse) (de |d')|^(ne |n')|\bplus\b", " ", t))
    task = parse(t)
    if task is None:
        return None
    if "error" in task:
        if task["error"] == "heure":
            return "À quelle heure ? Par exemple : « tous les soirs à 22 heures, éteins l'ordi »."
        return ("Je ne sais pas répéter ça. Je peux programmer : éteindre, redémarrer, mettre en veille ou "
                "verrouiller l'ordinateur, un rappel, ou une commande simple comme « mets de la musique ».")
    if task["action"] in ("shutdown", "restart", "sleep") and confirm is not None:
        if not confirm(f"{describe(task)[0].upper() + describe(task)[1:]}. Je programme ?"):
            return "D'accord, je ne programme rien."
    return add(task)


# ---------------------------------------------------------------- exécution
_pending = {"sleep": None}


def due(now=None):
    """Tâches à lancer maintenant (au plus WINDOW_MIN après l'heure, une fois par jour)."""
    now = now or dt.datetime.now()
    out = []
    with _lock:
        items = load()
        changed = False
        for i in items:
            h, m = (int(x) for x in i["time"].split(":"))
            # le jour où elle devait partir : à 0 h 02, une tâche de 23 h 55 est celle d'HIER
            day = (now - dt.timedelta(minutes=WINDOW_MIN)).date()
            if dt.datetime.combine(now.date(), dt.time(h, m)) <= now:
                day = now.date()
            if day.weekday() not in i["days"] or i.get("last_run") == day.isoformat():
                continue
            start = dt.datetime.combine(day, dt.time(h, m))
            if start <= now < start + dt.timedelta(minutes=WINDOW_MIN):
                i["last_run"] = day.isoformat()
                out.append(dict(i))
                changed = True
        if changed:
            _save(items)
    return out


def cancel_pending() -> bool:
    t = _pending.get("sleep")
    if t:
        t.cancel()
        _pending["sleep"] = None
        return True
    return False


def run(task, say, notify):
    """Exécute une tâche arrivée à son heure."""
    from . import actions
    a = task["action"]
    log.info("tâche programmée : %s", describe(task))
    if a in ("shutdown", "restart"):
        res = str(actions.system(a, delay=SHUTDOWN_DELAY))  # d'abord l'action Windows (annulable), puis la parole
        if res.startswith("Je n'ai pas"):
            say(res)
            return
        annuler.plan(a, SHUTDOWN_DELAY)
        msg = (f"Il est {say_time(task['time'])} : j'{'éteins' if a == 'shutdown' else 'redémarre'} l'ordinateur "
               "dans deux minutes. Dites « annule l'arrêt » pour l'empêcher.")
        notify(msg, SHUTDOWN_DELAY)
        say(msg)
    elif a == "sleep":
        cancel_pending()
        tm = threading.Timer(SLEEP_DELAY, lambda: (_pending.update(sleep=None), actions.system("sleep")))
        tm.daemon = True
        _pending["sleep"] = tm
        tm.start()
        annuler.plan(a, SLEEP_DELAY)
        msg = "Je mets l'ordinateur en veille dans une minute. Dites « annule l'arrêt » pour l'empêcher."
        notify(msg, SLEEP_DELAY)
        say(msg)
    elif a == "lock":
        say("Je verrouille la session.")
        actions.system("lock")
    elif a == "remind":
        msg = f"Rappel : {task['detail']}"
        notify(msg, 20)
        say(msg)
    elif a == "command":
        from . import router
        res = router.route(task["detail"])
        if res:
            say(str(res))
