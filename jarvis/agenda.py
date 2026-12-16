"""Agenda (lecture seule) : « qu'est-ce que j'ai demain ? », « mon agenda de la semaine ».

Lit l'« adresse secrète au format iCal » de Google Agenda (Paramètres de l'agenda → Intégrer l'agenda) :
aucune connexion à un compte, rien n'est modifié. L'adresse est chiffrée sur le PC (DPAPI).
Marche aussi avec Outlook, iCloud ou tout agenda qui donne un lien .ics."""
import datetime as dt
import re
import time

import requests

NOT_SET = ("Votre agenda n'est pas encore relié. Dans les Réglages, carte « Mails et agenda », collez "
           "l'adresse secrète au format iCal de votre agenda Google.")
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]
_cache = {"url": None, "t": 0.0, "cal": None}


class AgendaError(Exception):
    pass


def _calendar(cfg, max_age=300):
    import icalendar
    url = (cfg.get("agenda_url") or "").strip()
    if not url:
        raise AgendaError(NOT_SET)
    url = re.sub(r"^webcal://", "https://", url)
    if _cache["url"] == url and time.time() - _cache["t"] < max_age:
        return _cache["cal"]
    try:
        r = requests.get(url, timeout=15)
    except Exception as e:
        raise AgendaError(f"Je n'arrive pas à joindre votre agenda ({e.__class__.__name__}).")
    if r.status_code in (401, 403, 404):
        raise AgendaError("L'adresse de l'agenda est refusée : recopiez l'adresse secrète au format iCal.")
    if not r.ok or b"BEGIN:VCALENDAR" not in r.content[:2000]:
        raise AgendaError("Ce lien n'est pas un agenda iCal (il doit finir par .ics).")
    cal = icalendar.Calendar.from_ical(r.content)
    _cache.update(url=url, t=time.time(), cal=cal)
    return cal


def _local(v):
    """date ou datetime (avec ou sans fuseau) -> datetime local naïf, et « toute la journée » ?"""
    if isinstance(v, dt.datetime):
        if v.tzinfo:
            v = v.astimezone().replace(tzinfo=None)
        return v, False
    return dt.datetime.combine(v, dt.time()), True


def events(cfg, start: dt.date, days=1):
    """Événements entre start et start+days, triés : [{"start", "end", "all_day", "title", "where"}]."""
    import recurring_ical_events
    cal = _calendar(cfg)
    a = dt.datetime.combine(start, dt.time())
    b = a + dt.timedelta(days=days)
    out = []
    for ev in recurring_ical_events.of(cal).between(a, b):
        if str(ev.get("STATUS", "")).upper() == "CANCELLED":
            continue
        s, all_day = _local(ev.decoded("DTSTART"))
        e = _local(ev.decoded("DTEND"))[0] if ev.get("DTEND") else s
        out.append({"start": s, "end": e, "all_day": all_day, "title": str(ev.get("SUMMARY", "(sans titre)")).strip(),
                    "where": str(ev.get("LOCATION", "") or "").strip()})
    return sorted(out, key=lambda x: (x["start"], x["title"]))


def parse_day(text: str, today=None):
    """« demain », « vendredi », « cette semaine », « le 24 »… -> (date de début, nombre de jours, libellé)."""
    today = today or dt.date.today()
    t = (text or "").lower()
    if "apres-demain" in t or "après-demain" in t or "apres demain" in t or "après demain" in t:
        return today + dt.timedelta(days=2), 1, "après-demain"
    if "demain" in t:
        return today + dt.timedelta(days=1), 1, "demain"
    if re.search(r"semaine prochaine", t):
        start = today + dt.timedelta(days=7 - today.weekday())
        return start, 7, "la semaine prochaine"
    if re.search(r"(cette |la )?semaine|7 (prochains )?jours", t):
        return today, 7, "ces 7 prochains jours"
    if "week-end" in t or "week end" in t or "weekend" in t:
        sat = today + dt.timedelta(days=(5 - today.weekday()) % 7)
        return sat, 2, "ce week-end"
    for i, j in enumerate(JOURS):
        if re.search(rf"\b{j}\b", t):
            d = (i - today.weekday()) % 7 or (7 if "prochain" in t else 0)
            return today + dt.timedelta(days=d), 1, j
    m = re.search(r"\ble (\d{1,2})(?:er)?(?: (" + "|".join(MOIS) + r"))?\b|\b(\d{1,2})(?:er)? (" + "|".join(MOIS) + r")\b", t)
    if m:
        num, month = int(m.group(1) or m.group(3)), m.group(2) or m.group(4)
        try:
            if month:
                k = MOIS.index(month) + 1
                d = dt.date(today.year, k, num)
                if d < today:
                    d = dt.date(today.year + 1, k, num)
            else:
                d = dt.date(today.year, today.month, num)
                if d < today:
                    d = dt.date(today.year + (today.month == 12), today.month % 12 + 1, num)
            return d, 1, f"le {num} {MOIS[d.month - 1]}"
        except ValueError:
            pass
    return today, 1, "aujourd'hui"


def _when(e, multi):
    day = f"{JOURS[e['start'].weekday()]} " if multi else ""
    if e["all_day"]:
        return f"{day}toute la journée" if multi else "toute la journée"
    h, mn = e["start"].hour, e["start"].minute
    return f"{day}à {h} h" + (f" {mn:02d}" if mn else "")


def summary(cfg, text="aujourd'hui", today=None) -> str:
    try:
        start, days, label = parse_day(text, today)
        evs = events(cfg, start, days)
    except AgendaError as e:
        return str(e)
    now = dt.datetime.now()
    if label == "aujourd'hui":
        evs = [e for e in evs if e["all_day"] or e["end"] > now]
    if not evs:
        return f"Rien de prévu {label}." if label != "aujourd'hui" else "Rien d'autre de prévu aujourd'hui."
    parts = [f"{e['title']} {_when(e, days > 1)}" + (f" ({e['where'][:40]})" if e["where"] else "") for e in evs[:8]]
    more = f", et {len(evs) - 8} autres" if len(evs) > 8 else ""
    head = label[:1].upper() + label[1:]
    return f"{head} : " + " ; ".join(parts) + more + "."


def check(cfg):
    try:
        evs = events(cfg, dt.date.today(), 7)
        return True, f"✓ Agenda relié : {len(evs)} événement{'s' if len(evs) > 1 else ''} ces 7 jours."
    except AgendaError as e:
        return False, "✗ " + str(e)
    except Exception as e:
        return False, f"✗ Agenda illisible ({e.__class__.__name__})."
