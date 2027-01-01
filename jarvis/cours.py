"""Cours particuliers sur Planning partagé (API de l'élève, clé personnelle `cours_key`, chiffrée DPAPI) :
« marque mon cours pour samedi 12h », « quels créneaux sont libres samedi ? », « quand est mon prochain cours ? »,
« annule mon cours ». Réserver ou annuler demande TOUJOURS une confirmation.

API (Bearer) : GET /api/nico/creneaux?du&au -> {duree_minutes, regles, creneaux:[{debut, fin, libre, reservation_id?}]}
POST /api/nico/reservations {"debut": ISO avec fuseau} -> 201 {id, debut, fin, deplace_de?} | 409 {message, proches}
DELETE /api/nico/reservations/<id> -> 200 | 404 ; GET /api/nico/onglets -> [{titre, matiere, notion, contenu, maj}]"""
import datetime as dt
import logging
import re

import requests

log = logging.getLogger("jarvis")
BASE = "https://planning-partage-xi.vercel.app"
TZ = "Europe/Paris"
NOT_SET = ("Le planning des cours n'est pas relié. Dans les Réglages, carte « Cours et révisions », colle la clé "
           "donnée par ton prof.")
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]


class CoursError(Exception):
    pass


def _paris():
    from zoneinfo import ZoneInfo
    return ZoneInfo(TZ)


def _base(cfg):
    return (cfg.get("planning_url") or BASE).rstrip("/")


def _call(cfg, method, path, **kw):
    key = (cfg.get("cours_key") or "").strip()
    if not key:
        raise CoursError(NOT_SET)
    try:
        r = requests.request(method, _base(cfg) + path, timeout=15,
                             headers={"Authorization": f"Bearer {key}", "Accept": "application/json"}, **kw)
    except Exception as e:
        raise CoursError(f"Je n'arrive pas à joindre Planning partagé ({e.__class__.__name__}).")
    if r.status_code == 401:
        raise CoursError("La clé du planning des cours est refusée : recopie-la dans les Réglages.")
    return r


def _json(r):
    try:
        return r.json()
    except Exception:
        return {}


# ---------------------------------------------------------------- dates et heures dites
def _dt(s):
    return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(_paris())


def _hm(d):
    return f"{d.hour} h" + (f" {d.minute:02d}" if d.minute else "")


def _day(d, today=None):
    today = today or dt.datetime.now(_paris()).date()
    if d.date() == today:
        return "aujourd'hui"
    if d.date() == today + dt.timedelta(days=1):
        return "demain"
    return f"{JOURS[d.weekday()]} {d.day}{'er' if d.day == 1 else ''} {MOIS[d.month - 1]}"


def say_slot(debut, fin=None, today=None):
    d = _dt(debut) if not isinstance(debut, dt.datetime) else debut
    s = f"{_day(d, today)} à {_hm(d)}"
    if fin:
        f = _dt(fin) if not isinstance(fin, dt.datetime) else fin
        s = f"{_day(d, today)} de {_hm(d)} à {_hm(f)}"
    return s


_ACC = {"fevrier": "février", "aout": "août", "decembre": "décembre"}


def parse_when(text, today=None):
    """« samedi 12h », « demain à 14h30 », « le 24 décembre à 10 h », « samedi midi » -> (date, heure|None).
    date = None si aucun jour n'est dit."""
    from .agenda import parse_day
    t = (text or "").lower()
    for a, b in _ACC.items():
        t = re.sub(rf"\b{a}\b", b, t)
    today = today or dt.datetime.now(_paris()).date()
    hour = None
    m = re.search(r"\b(\d{1,2})\s*(?:h|heures?|:)\s*(\d{2}|et demie?|et quart|moins le quart)?(?![\d])", t)
    if m:
        h, extra = int(m.group(1)), (m.group(2) or "")
        mn = {"et demi": 30, "et demie": 30, "et quart": 15, "moins le quart": -15}.get(extra.strip(), None)
        if mn is None:
            mn = int(extra) if extra.isdigit() else 0
        if mn < 0:
            h, mn = h - 1, 45
        if 1 <= h <= 11 and re.search(r"\b(?:du|ce) soir\b|\b(?:de l'|cet )apr[eè]s[- ]midi\b", t.replace("’", "'")):
            h += 12  # « 3 h de l'après-midi »
        if 0 <= h <= 23 and 0 <= mn <= 59:
            hour = (h, mn)
        t = t[:m.start()] + " " + t[m.end():]  # « le 24 à 10h » : 10 n'est pas un jour
    elif re.search(r"\bmidi et demie?\b", t):
        hour = (12, 30)
    elif re.search(r"(?<!apres )(?<!après )(?<!-)\bmidi\b", t):
        hour = (12, 0)
    start, _, label = parse_day(t, today)
    said_day = label != "aujourd'hui" or re.search(r"aujourd'hui|ce soir|cet apres|cet après|ce matin", t)
    return (start if said_day else None), hour


# ---------------------------------------------------------------- lecture
def slots(cfg, du, au):
    r = _call(cfg, "GET", "/api/nico/creneaux", params={"du": du.isoformat(), "au": au.isoformat()})
    if not r.ok:
        raise CoursError(f"Planning partagé ne répond pas correctement ({r.status_code}).")
    d = _json(r)
    if not isinstance(d, dict) or "creneaux" not in d:  # page cassée : « aucun créneau libre » serait faux
        raise CoursError("Planning partagé a répondu n'importe quoi : réessaie dans quelques minutes.")
    return d.get("creneaux") or [], d.get("duree_minutes") or 90, d.get("regles") or []


def _ranges(free):
    """Débuts libres toutes les 15 min -> « de 10 h à 12 h 30 » (heures de DÉBUT possibles)."""
    out, run = [], []
    for s in free:
        d = _dt(s["debut"])
        if run and (d - run[-1]) > dt.timedelta(minutes=15):
            out.append(run); run = []
        run.append(d)
    if run:
        out.append(run)
    return [(r[0], r[-1]) for r in out]


def free(cfg, text="", today=None):
    """« Quels créneaux sont libres samedi ? » -> heures de début possibles, par jour."""
    today = today or dt.datetime.now(_paris()).date()
    day, _ = parse_when(text, today)
    try:
        if day:
            creneaux, duree, _r = slots(cfg, day, day)
        else:
            creneaux, duree, _r = slots(cfg, today, today + dt.timedelta(days=13))
    except CoursError as e:
        return str(e)
    libres = [c for c in creneaux if c.get("libre")]
    if day:
        libres = [c for c in libres if _dt(c["debut"]).date() == day]
    if not libres:
        return f"Aucun créneau libre {_day(dt.datetime.combine(day, dt.time()), today) if day else 'ces deux semaines'}."
    by_day = {}
    for c in libres:
        by_day.setdefault(_dt(c["debut"]).date(), []).append(c)
    parts = []
    for d, cs in list(by_day.items())[:4]:
        rs = _ranges(cs)
        txt = ", ".join(_hm(a) if a == b else f"de {_hm(a)} à {_hm(b)}" for a, b in rs[:3])
        parts.append(f"{_day(dt.datetime.combine(d, dt.time()), today)} : {txt}")
    head = f"Cours de {duree} minutes. Tu peux commencer "
    return head + " ; ".join(parts) + "."


def booked(cfg, today=None):
    today = today or dt.datetime.now(_paris()).date()
    creneaux, duree, _r = slots(cfg, today, today + dt.timedelta(days=30))
    mine, seen = [], set()  # un cours occupe plusieurs créneaux de 15 min : on garde le premier (son vrai début)
    for c in sorted((c for c in creneaux if not c.get("libre") and c.get("reservation_id")), key=lambda c: _dt(c["debut"])):
        if c["reservation_id"] not in seen:
            seen.add(c["reservation_id"]); mine.append(c)
    now = dt.datetime.now(_paris())
    return [c for c in mine if _dt(c.get("fin") or c["debut"]) > now], duree


def next_course(cfg, today=None):
    try:
        mine, _ = booked(cfg, today)
    except CoursError as e:
        return str(e)
    if not mine:
        return "Aucun cours réservé pour le moment. Dis par exemple « marque mon cours pour samedi 12 h »."
    c = mine[0]
    return f"Ton prochain cours : {say_slot(c['debut'], c.get('fin'), today)}."


# ---------------------------------------------------------------- réserver / annuler
def _nearest(libres, want, n=2):
    """Les plages libres les plus proches de l'heure voulue (« samedi 19 décembre de 8 h à 18 h »),
    pas trois créneaux collés de 15 min."""
    by_day = {}
    for c in libres:
        by_day.setdefault(_dt(c["debut"]).date(), []).append(c)
    plages = [ab for cs in by_day.values() for ab in _ranges(cs)]

    def dist(ab):
        a, b = ab
        return 0 if a <= want <= b else min(abs((a - want).total_seconds()), abs((b - want).total_seconds()))
    return sorted(plages, key=dist)[:n]


def _say_ranges(plages, today=None):
    return " ; ".join(f"{_day(a, today)} à {_hm(a)}" if a == b else f"{_day(a, today)} de {_hm(a)} à {_hm(b)}"
                      for a, b in plages)


def _why(want, regles, today, duree):
    """La règle qui bloque, dite simplement (les règles viennent du planning)."""
    if (want.date() - today).days < 2 and any("avance" in r for r in regles):
        return "Il faut réserver au moins 2 jours à l'avance."
    for r in regles:
        m = re.search(r"entre (\d{1,2})[:h](\d{2}) et (\d{1,2})[:h](\d{2})", r)
        if m:
            a = dt.time(int(m[1]), int(m[2]))
            fin = (want + dt.timedelta(minutes=duree)).time()
            b = dt.time(int(m[3]), int(m[4]))
            if want.time() < a or fin > b or (want + dt.timedelta(minutes=duree)).date() != want.date():
                return f"Les cours sont entre {_hm(dt.datetime.combine(want.date(), a))} et {_hm(dt.datetime.combine(want.date(), b))}."
    return "Ce créneau est déjà pris."


def _proposals(items, today=None):
    return ", ".join(say_slot(c["debut"], None, today) for c in items)


def book(cfg, text, confirm, today=None):
    """« Marque mon cours pour samedi 12h » : vérifie le créneau, demande confirmation, réserve.
    Pris ou impossible : dit les créneaux libres les plus proches."""
    today = today or dt.datetime.now(_paris()).date()
    day, hour = parse_when(text, today)
    if not day:
        return "Pour quel jour ? Dis par exemple « marque mon cours pour samedi 12 h »."
    if not hour:
        return free(cfg, JOURS[day.weekday()] if (day - today).days < 7 else f"le {day.day} {MOIS[day.month - 1]}", today)
    want = dt.datetime(day.year, day.month, day.day, hour[0], hour[1], tzinfo=_paris())
    try:
        creneaux, duree, regles = slots(cfg, day - dt.timedelta(days=3), day + dt.timedelta(days=3))
    except CoursError as e:
        return str(e)
    libres = [c for c in creneaux if c.get("libre")]
    hit = next((c for c in libres if _dt(c["debut"]) == want), None)
    if not hit:
        mine = next((c for c in creneaux if not c.get("libre") and _dt(c["debut"]) == want), None)
        if mine:
            return f"C'est déjà ton cours : {say_slot(mine['debut'], mine.get('fin'), today)}."
        quand = say_slot(want, None, today)
        quand = quand[:1].upper() + quand[1:]
        why = _why(want, regles, today, duree)
        if why == "Ce créneau est déjà pris." and not any(_dt(c["debut"]).date() == day for c in creneaux):
            why = f"pas de cours le {JOURS[day.weekday()]}."  # aucun créneau ce jour-là (le dimanche par exemple)
        if not libres:  # rien autour : on regarde les deux semaines suivantes
            try:
                plus, _d, _r = slots(cfg, day + dt.timedelta(days=4), day + dt.timedelta(days=17))
            except CoursError:
                plus = []
            libres = [c for c in plus if c.get("libre")]
        near = _nearest(libres, want)
        if not near:
            return f"{quand}, ce n'est pas possible : {why[:1].lower()}{why[1:]} Je ne vois aucun créneau libre autour."
        return f"{quand}, ce n'est pas possible : {why[:1].lower()}{why[1:]} Le plus proche : {_say_ranges(near, today)}."
    # un cours déjà pris la même semaine sera DÉPLACÉ : on le dit avant de demander
    week = want.isocalendar()[:2]
    taken = sorted((c for c in creneaux if not c.get("libre") and c.get("reservation_id")), key=lambda c: _dt(c["debut"]))
    other = next((c for c in taken if _dt(c["debut"]).isocalendar()[:2] == week), None)
    q = f"Je réserve ton cours {say_slot(hit['debut'], hit.get('fin'), today)} ?"
    if other:
        q = (f"Tu as déjà un cours cette semaine ({say_slot(other['debut'], None, today)}) : je le déplace "
             f"{say_slot(hit['debut'], hit.get('fin'), today)} ?")
    if not confirm(q):
        return "D'accord, je ne réserve rien."
    try:
        r = _call(cfg, "POST", "/api/nico/reservations", json={"debut": want.isoformat()})
    except CoursError as e:
        if "refusée" in str(e):
            return str(e)
        try:  # la réponse s'est perdue : la demande est peut-être passée quand même, on regarde avant de parler
            now, _d, _r = slots(cfg, day, day)
            if any(not c.get("libre") and c.get("reservation_id") and _dt(c["debut"]) == want for c in now):
                return f"C'est réservé : {say_slot(hit['debut'], hit.get('fin'), today)}. (La réponse avait tardé, j'ai vérifié.)"
            return "La réservation n'est pas passée : Planning partagé n'a pas répondu. Redemande-moi dans une minute."
        except CoursError:
            return ("Je ne sais pas si la réservation est passée : Planning partagé ne répond plus. Vérifie plus tard avec "
                    "« quand est mon prochain cours ? » avant de redemander.")
    d = _json(r)
    if r.status_code in (200, 201):
        msg = f"C'est réservé : {say_slot(d.get('debut') or hit['debut'], d.get('fin') or hit.get('fin'), today)}."
        if d.get("deplace_de"):
            msg += " L'ancien cours de la semaine est annulé."
        log.info("cours réservé %s (déplacé de %s)", d.get("id"), d.get("deplace_de"))
        return msg
    if r.status_code == 409:
        near = d.get("proches") or []
        why = (d.get("message") or "Ce créneau n'est plus possible").rstrip(".")
        return f"{why}." + (f" Les plus proches : {_proposals(near[:3], today)}." if near else "")
    if r.status_code == 400:
        return f"Planning partagé refuse la demande : {(d.get('message') or d.get('erreur') or 'heure invalide')}."
    return f"La réservation a échoué ({r.status_code})."


def cancel(cfg, confirm, today=None):
    try:
        mine, _ = booked(cfg, today)
    except CoursError as e:
        return str(e)
    if not mine:
        return "Tu n'as aucun cours réservé à annuler."
    c = mine[0]
    if not confirm(f"J'annule ton cours {say_slot(c['debut'], c.get('fin'), today)} ?"):
        return "D'accord, ton cours est gardé."
    try:
        r = _call(cfg, "DELETE", f"/api/nico/reservations/{c['reservation_id']}")
    except CoursError as e:
        return f"{e} Je ne sais pas si le cours est annulé : redemande « quand est mon prochain cours ? » dans une minute."
    if r.ok:
        return f"Cours {say_slot(c['debut'], None, today)} annulé."
    if r.status_code == 404:
        return "Ce cours n'existe plus : il a déjà été annulé."
    return f"L'annulation a échoué ({r.status_code})."


def check(cfg):
    """Bouton « Tester » des Réglages : la clé est essayée pour de vrai (lecture seule)."""
    today = dt.datetime.now(_paris()).date()
    try:
        creneaux, duree, _r = slots(cfg, today, today + dt.timedelta(days=13))
        n = sum(1 for c in creneaux if c.get("libre"))
        tabs = onglets(cfg)
    except CoursError as e:
        return False, "✗ " + str(e)
    except Exception as e:
        return False, f"✗ Réponse illisible ({e.__class__.__name__})."
    return True, (f"✓ Planning relié : cours de {duree} min, {n} créneaux libres ces 2 semaines, "
                  f"{len(tabs)} notion{'s' if len(tabs) > 1 else ''} à réviser.")


# ---------------------------------------------------------------- notions (révisions)
def onglets(cfg):
    r = _call(cfg, "GET", "/api/nico/onglets")
    if not r.ok:
        raise CoursError(f"Planning partagé ne donne pas les notions ({r.status_code}).")
    d = _json(r)
    return d if isinstance(d, list) else (d.get("onglets") or [])
