"""Agenda (lecture seule) : « qu'est-ce que j'ai demain ? », « mon agenda de la semaine ».

Lit l'« adresse secrète au format iCal » de Google Agenda (Paramètres de l'agenda → Intégrer l'agenda) :
aucune connexion à un compte, rien n'est modifié. L'adresse est chiffrée sur le PC (DPAPI).
Marche aussi avec Outlook, iCloud ou tout agenda qui donne un lien .ics."""
import calendar
import datetime as dt
import re
import time

import requests

NOT_SET = ("Votre agenda n'est pas encore relié. Dans les Réglages, carte « Mails et agenda », collez "
           "l'adresse secrète au format iCal de votre agenda Google, ou le lien iCal de votre emploi du temps Pronote.")
SOURCES = (("agenda_url", "agenda"), ("pronote_url", "emploi du temps Pronote"))
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]
_cache = {}  # adresse -> (heure de lecture, agenda)


class AgendaError(Exception):
    pass


def _fetch(url, what="agenda", max_age=300):
    import icalendar
    url = re.sub(r"^webcal://", "https://", url.strip())
    hit = _cache.get(url)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    try:
        r = requests.get(url, timeout=15)
    except Exception as e:
        raise AgendaError(f"Je n'arrive pas à joindre votre {what} ({e.__class__.__name__}).")
    if r.status_code in (401, 403, 404):
        raise AgendaError(f"L'adresse de votre {what} est refusée : recopiez le lien au format iCal.")
    if not r.ok:
        raise AgendaError(f"Votre {what} ne répond pas pour le moment (erreur {r.status_code}). Réessayez plus tard.")
    if b"BEGIN:VCALENDAR" not in r.content[:2000]:
        raise AgendaError(f"Le lien de votre {what} n'a pas donné un agenda iCal : vérifiez qu'il finit par .ics, ou réessayez plus tard.")
    try:
        cal = icalendar.Calendar.from_ical(r.content)
    except Exception as e:  # fichier coupé en route
        raise AgendaError(f"Votre {what} est illisible pour le moment ({e.__class__.__name__}). Réessayez plus tard.")
    _cache[url] = (time.time(), cal)
    return cal


def _calendars(cfg):
    """[(nom, agenda)] : agenda Google ET emploi du temps Pronote, chacun facultatif."""
    out, errors = [], []
    for key, what in SOURCES:
        url = (cfg.get(key) or "").strip()
        if not url:
            continue
        try:
            out.append((what, _fetch(url, what)))
        except AgendaError as e:
            errors.append(str(e))
    if not out:
        raise AgendaError(errors[0] if errors else NOT_SET)
    return out


def _calendar(cfg, max_age=300):
    return _calendars(cfg)[0][1]


def _title(t):
    """Pronote écrit souvent en capitales : « MATHEMATIQUES » -> « Mathematiques »."""
    t = re.sub(r"\s+", " ", t).strip()
    return t[:1] + t[1:].lower() if len(t) > 3 and t.isupper() else t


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
    a = dt.datetime.combine(start, dt.time())
    b = a + dt.timedelta(days=days)
    out = []
    for what, cal in _calendars(cfg):
        for ev in recurring_ical_events.of(cal).between(a, b):
            if str(ev.get("STATUS", "")).upper() == "CANCELLED":
                continue
            s, all_day = _local(ev.decoded("DTSTART"))
            e = _local(ev.decoded("DTEND"))[0] if ev.get("DTEND") else s
            out.append({"start": s, "end": e, "all_day": all_day, "source": what,
                        "title": _title(str(ev.get("SUMMARY", "(sans titre)"))),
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
                y, k = today.year, today.month  # « le 31 » dit en février : le prochain mois qui a un 31
                while num > calendar.monthrange(y, k)[1] or dt.date(y, k, num) < today:
                    y, k = y + k // 12, k % 12 + 1
                    if y > today.year + 1 or not 1 <= num <= 31:
                        raise ValueError
                d = dt.date(y, k, num)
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


def _hm(d):
    return f"{d.hour} h" + (f" {d.minute:02d}" if d.minute else "")


def bounds(cfg, text="demain", which="start", today=None) -> str:
    """« À quelle heure je commence / je finis demain ? » (cours de l'emploi du temps, sinon tout l'agenda)."""
    try:
        start, days, label = parse_day(text, today)
        evs = [e for e in events(cfg, start, 1) if not e["all_day"]]
    except AgendaError as e:
        return str(e)
    cours = [e for e in evs if e.get("source", "").startswith("emploi")] or evs
    if not cours:
        return f"Rien de prévu {label}."
    if which == "start":
        e = min(cours, key=lambda x: x["start"])
        return f"{label[:1].upper() + label[1:]}, vous commencez à {_hm(e['start'])} avec {e['title']}."
    e = max(cours, key=lambda x: x["end"])
    return f"{label[:1].upper() + label[1:]}, vous finissez à {_hm(e['end'])}, après {e['title']}."


def check(cfg, only=None):
    """Test du bouton « Tester » : chaque lien rempli (ou seulement « only ») est lu pour de vrai."""
    msgs, ok_all = [], True
    for key, what in SOURCES:
        url = (cfg.get(key) or "").strip()
        if not url or (only and key != only):
            continue
        try:
            n = len(events({key: url}, dt.date.today(), 7))
            msgs.append(f"✓ {what[:1].upper() + what[1:]} relié : {n} événement{'s' if n > 1 else ''} ces 7 jours.")
        except AgendaError as e:
            ok_all = False; msgs.append("✗ " + str(e))
        except Exception as e:
            ok_all = False; msgs.append(f"✗ {what[:1].upper() + what[1:]} illisible ({e.__class__.__name__}).")
    if not msgs:
        return False, "✗ " + NOT_SET
    return ok_all, " ".join(msgs)
