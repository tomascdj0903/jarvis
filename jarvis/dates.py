"""Le SEUL lecteur de dates et d'heures des rappels et minuteurs (audit du 28/12/2026 : « ce soir à 11h » était noté pour le
lendemain matin, « après-demain » pour demain, « le 24 décembre » pour demain, et « demain… non, jeudi » gardait demain).

read(texte) -> {"when", "rel", "rest"} ; rest = la phrase sans les mots de date, avec ses accents et ses majuscules.
Rien n'est jamais inventé : heure ou date manquante, impossible ou déjà passée = {"error": …} et Jarvis demande."""
import datetime as dt
import re
import unicodedata

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
_M = [unicodedata.normalize("NFD", m).encode("ascii", "ignore").decode() for m in MOIS]
_U = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "onze": 11,
      "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16, "dix sept": 17, "dix huit": 18, "dix neuf": 19}
WORDS = dict(_U)
for _d, _n in (("vingt", 20), ("trente", 30), ("quarante", 40), ("cinquante", 50)):
    WORDS[_d] = _n
    for _w, _k in _U.items():
        if _k < 10:
            WORDS[f"{_d} et {_w}" if _k == 1 else f"{_d} {_w}"] = _n + _k
NUM = r"(?:\d{1,4}|" + "|".join(sorted(WORDS, key=len, reverse=True)) + ")"


def num(s) -> int:
    s = re.sub(r"\s+", " ", str(s).strip())
    return int(s) if s.isdigit() else WORDS[s]


def flat(text: str) -> str:
    """Minuscules, sans accents ni tirets, MÊME LONGUEUR que le texte (pour retrouver les mots d'origine)."""
    out = []
    for c in str(text):
        b = unicodedata.normalize("NFD", c)[0].lower()
        if c in "Tt" and len(out) > 1 and out[-1].isdigit() and out[-2].isdigit() and "".join(out[-10:-8]) == "20":
            b = " "  # « 2026-12-24T10:00 »
        out.append("'" if b in "’`‘" else " " if b in "-\u2010\u2011\u2013\u2014\u00a0\u202f\t\n" else b[0])
    return "".join(out)


_UNIT = r"(?:secondes?|s|minutes?|min|mn|heures?|h|jours?|j|semaines?|mois)"
REL = [
    (re.compile(rf"\b(?:dans|d'ici) (?:une? )?demi heure\b"), lambda m: dict(minutes=30)),
    (re.compile(rf"\b(?:dans|d'ici) (?:un )?quart d'heure\b"), lambda m: dict(minutes=15)),
    (re.compile(rf"\b(?:dans|d'ici) trois quarts d'heure\b"), lambda m: dict(minutes=45)),
    (re.compile(rf"\b(?:dans|d'ici) (?P<n>{NUM}) ?(?:heures?|h) ?(?:et )?(?P<x>demie?|quart|trois quarts)\b"),
     lambda m: dict(hours=num(m["n"]), minutes={"q": 15, "t": 45}.get(m["x"][0], 30))),
    (re.compile(rf"\b(?:dans|d'ici) (?P<n>{NUM}) ?minutes? et demie\b"), lambda m: dict(minutes=num(m["n"]), seconds=30)),
    (re.compile(rf"\b(?:dans|d'ici) (?P<n>{NUM}) ?(?:heures?|h) ?(?:et )?(?P<m>{NUM})(?: ?(?:minutes?|min|mn))?(?! ?(?:h|heures?|:)\b)\b"),
     lambda m: dict(hours=num(m["n"]), minutes=num(m["m"]))),
    (re.compile(rf"\b(?:dans|d'ici) (?P<n>{NUM}) ?(?P<u>{_UNIT})\b"), None),
]
DAY = [
    (re.compile(r"\b(?:l')?apres ?demain\b"), lambda m, t: t + dt.timedelta(days=2)),
    (re.compile(r"\bdemain\b"), lambda m, t: t + dt.timedelta(days=1)),
    (re.compile(r"\baujourd'hui\b|\b(?=(?:ce|cet|cette) (?:soir|matin|midi|apres midi|aprem|nuit)\b)|\btout a l'heure\b"), lambda m, t: t),
    (re.compile(r"\b(?P<y>20\d\d) (?P<m>\d\d) (?P<d>\d\d)(?:t|\b)"), lambda m, t: dt.date(int(m["y"]), int(m["m"]), int(m["d"]))),
    (re.compile(r"\b(?:le )?(?P<d>\d{1,2})/(?P<m>\d{1,2})(?:/(?P<y>\d{2,4}))?\b"), lambda m, t: _ymd(t, m["d"], int(m["m"]), m["y"])),
    (re.compile(rf"\b(?:(?:{'|'.join(JOURS)}) )?(?:le )?(?P<d>{NUM}|1er|premier) (?P<m>{'|'.join(_M)})(?: (?P<y>20\d\d))?\b"),
     lambda m, t: _ymd(t, m["d"], _M.index(m["m"]) + 1, m["y"])),
    (re.compile(rf"\b(?P<w>{'|'.join(JOURS)}) en huit\b"), lambda m, t: _week(t, m["w"], 1)),
    (re.compile(rf"\b(?:(?:ce|le) )?(?P<w>{'|'.join(JOURS)})(?P<p> prochain)?\b"), lambda m, t: _week(t, m["w"], 0, bool(m["p"]))),
    (re.compile(r"\ble (?P<d>\d{1,2}|1er|premier)\b(?! ?(?:h|heures?)\b)"), lambda m, t: _dom(t, m["d"])),
    (re.compile(r"\bla semaine prochaine\b"), lambda m, t: t + dt.timedelta(days=7)),
]
_PART = r"(?: ?(?:du|de l'|le|cet?|cette|au)? ?(?P<p>matin|soir|soiree|apres midi|aprem|nuit)\b)?"
TIME = [
    (re.compile(r"(?:\b(?:a|vers|pour|des) )?(?<!apres )\bmidi(?: et (?P<x>demie?|quart))?\b"), lambda m: (12, {"d": 30, "q": 15}.get((m["x"] or " ")[0], 0), "x")),
    (re.compile(r"(?:\b(?:a|vers|pour|des) )?\bminuit(?: et (?P<x>demie?|quart))?\b"), lambda m: (0, {"d": 30, "q": 15}.get((m["x"] or " ")[0], 0), "minuit")),
    (re.compile(rf"(?:\b(?:a|vers|pour|des) )?(?<![\w/:])(?P<h>{NUM}) ?(?:h(?:eures?)?|:)(?![a-z]) ?(?:(?P<q>et demie?|et quart|moins le quart|moins quart)|moins (?P<l>{NUM})|(?P<m>{NUM})(?! ?(?:h|heures?)\b))?"
                rf"(?::\d\d)?(?: ?(?:minutes?|min))?{_PART}"), None),
]
PARTS = re.compile(r"\b(?:(?:ce|cet|cette|en|le|au|du|de l') )?(?P<p>matin|soir|soiree|apres midi|aprem|nuit)\b")
FIX = re.compile(r"\b(?:euh+ |heu+ |ah |enfin |oula )*(?:non pas|non|nan|pardon|plutot|je veux dire|enfin non|ou plutot|finalement|correction|je me trompe|mais non)\b")


def _ymd(today, d, m, y):
    d = 1 if d in ("1er", "premier") else num(d)
    if y:
        return dt.date(int(y) + (2000 if int(y) < 100 else 0), m, d)
    x = dt.date(today.year, m, d)
    return x if x >= today else dt.date(today.year + 1, m, d)


def _dom(today, d):
    d = 1 if d in ("1er", "premier") else int(d)
    y, m = today.year, today.month
    for _ in range(12):
        try:
            if dt.date(y, m, d) >= today:
                return dt.date(y, m, d)
        except ValueError:
            pass
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    raise ValueError(d)


def _week(today, w, extra=0, nxt=False):
    n = (JOURS.index(w) - today.weekday()) % 7
    return today + dt.timedelta(days=(n or (7 if nxt else 0)) + 7 * extra)


def _scan(t: str, today):
    """Morceaux de date d'un bout de phrase : {"rel", "day", "time", "part", "weekday"} + les zones lues."""
    got, zones, bad = {}, [], None

    def free(m):
        return m.end() > m.start() and not any(a < m.end() and m.start() < b for a, b in zones)
    for rx, fn in REL:
        m = rx.search(t)
        if m and "rel" not in got:
            if fn:
                got["rel"] = fn(m)
            else:
                n, u = num(m["n"]), m["u"][0]
                if m["u"].startswith("mo"):
                    got["rel"] = dict(days=30 * n)
                else:
                    got["rel"] = {"s": dict(weeks=n) if m["u"].startswith("sem") else dict(seconds=n), "m": dict(minutes=n), "h": dict(hours=n),
                                  "j": dict(days=n)}[u]
            zones.append(m.span())
    if "rel" in got and not any(k in got["rel"] for k in ("days", "weeks")):
        return got, zones  # « dans 2 heures » suffit : « le train de 8 h » qui suit est le sujet
    for rx, fn in DAY:
        m = rx.search(t)
        if m and "day" not in got and (free(m) or m.end() == m.start()):
            try:
                got["day"] = fn(m, today)
            except (ValueError, OverflowError):
                bad = "date"
            got["weekday"] = (m.groupdict().get("w") or "") if not m.groupdict().get("p") else ""
            if m.end() > m.start():
                zones.append(m.span())
    for rx, fn in TIME:
        for m in rx.finditer(t):
            if not free(m) or "time" in got:
                continue
            if fn:
                got["time"] = fn(m)
            else:
                h, mn, q = num(m["h"]), 0, m["q"] or ""
                if q:
                    mn = 30 if "demi" in q else 15
                    if q.startswith("moins"):
                        h, mn = h - 1, 45
                elif m["l"]:
                    h, mn = h - 1, 60 - num(m["l"])
                elif m["m"]:
                    mn = num(m["m"])
                if not (0 <= h <= 24 and 0 <= mn <= 59):
                    bad = "heure"
                    continue
                got["time"] = (h % 24, mn, m["p"] or "")
            zones.append(m.span())
    for m in PARTS.finditer(t):
        if free(m) and "part" not in got:
            got["part"] = m["p"]
            zones.append(m.span())
    if bad:
        got["bad"] = bad
    return got, zones


def _scan_all(text: str):
    """Zones [début, fin[ de TOUTES les dates d'un texte (« de 14h à 15h » : deux)."""
    t, out, today = flat(text), [], dt.date.today()
    while True:
        zs = _scan(t, today)[1]
        if not zs:
            break
        out += zs
        for a, b in zs:
            t = t[:a] + "\x00" * (b - a) + t[b:]
    out.sort()
    merged = []
    for a, b in out:  # « samedi à 14 h » = une seule zone
        if merged and re.fullmatch(r"[\s,]*", text[merged[-1][1]:a]):
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return merged


def read(text: str, now=None) -> dict:
    now = now or dt.datetime.now()
    t, today = flat(text), now.date()
    cuts, info, zones = [0], {}, []
    marks = list(FIX.finditer(t))
    # « demain à 9h… non, jeudi » : ce qui est dit APRÈS remplace ; « rappelle-moi de dire non à Léo à 18h » n'est pas une reprise
    segs, start = [], 0
    for m in marks:
        if _scan(t[start:m.start()], today)[0] and _scan(t[m.end():], today)[0]:
            segs.append((start, m.start()))
            zones.append(m.span())
            start = m.end()
    segs.append((start, len(t)))
    for a, b in segs:
        got, zs = _scan(t[a:b], today)
        if got:
            if "rel" in got:
                info = {}
            elif "day" in got or "time" in got:
                info.pop("rel", None)
            if "time" in got or "part" in got:
                info.pop("part", None)
            info.update(got)
        zones += [(x + a, y + a) for x, y in zs]
    rest = "".join(c for i, c in enumerate(str(text)) if not any(a <= i < b for a, b in zones))
    out = {"rest": re.sub(r"\s+([,.])", r"\1", re.sub(r"\s{2,}", " ", rest)).strip(), "rel": False, "found": bool(info)}
    if info.get("bad"):
        return dict(out, error=info["bad"])
    if not info:
        return dict(out, error="rien")
    try:
        return dict(out, **_moment(info, now))
    except (ValueError, OverflowError):
        return dict(out, error="date")


def _moment(info, now) -> dict:
    rel, day, tm = info.get("rel"), info.get("day"), info.get("time")
    part = (tm[2] if tm else "") or info.get("part", "")
    if rel and not any(k in rel for k in ("days", "weeks")):
        # temps écoulé pour de vrai, même la nuit du changement d'heure
        s = dt.timedelta(**rel).total_seconds()
        if s <= 0 or s > 366 * 86400:
            return {"error": "date"}
        return {"when": dt.datetime.fromtimestamp(now.timestamp() + s).replace(tzinfo=None), "rel": True}
    if rel:
        day = now.date() + dt.timedelta(**rel)
        if not tm:
            return {"when": now + dt.timedelta(**rel)}
    if not tm:
        return {"error": "heure"}
    h, mn, _ = tm
    if part in ("soir", "soiree", "apres midi", "aprem") and 0 < h < 12:
        h += 12
    if part == "nuit" and 9 <= h < 12:
        h += 12
    if part == "matin" and h == 12:
        h = 0
    when = dt.datetime.combine(day or now.date(), dt.time(h, mn))
    if tm[2] == "minuit" and (info.get("part") in ("soir", "nuit") or not day or day == now.date()):
        when = dt.datetime.combine((day or now.date()) + dt.timedelta(days=1), dt.time(0, mn))  # « ce soir à minuit »
    if part == "nuit" and h < 9 and day == now.date() and when <= now:
        when += dt.timedelta(days=1)  # « cette nuit à 3h »
    if when <= now:
        if not day:
            when += dt.timedelta(days=1)
        elif info.get("weekday"):
            when += dt.timedelta(days=7)  # « mercredi à 9h » dit un mercredi à 20 h : le suivant
        else:
            return {"error": "passé", "when": None, "said": when}
    return {"when": when}


def hm(d) -> str:
    if not d.minute and d.hour in (0, 12):
        return "minuit" if d.hour == 0 else "midi"
    return f"{d.hour} h" + (f" {d.minute:02d}" if d.minute else "")


def say(when, now=None) -> str:
    """Toujours la date COMPLÈTE dès que ce n'est pas aujourd'hui : une erreur s'entend tout de suite."""
    now = now or dt.datetime.now()
    s = (when - now).total_seconds()
    if 0 <= s < 3600:
        if s < 90 and round(s) % 60:
            return f"dans {round(s)} secondes"
        m = max(1, round(s / 60))
        return f"dans {m} minute{'s' if m > 1 else ''}"
    full = f"{JOURS[when.weekday()]} {when.day}{'er' if when.day == 1 else ''} {MOIS[when.month - 1]}"
    if when.year != now.year and s > 60 * 86400:
        full += f" {when.year}"
    n = (when.date() - now.date()).days
    if n == 0:
        return f"aujourd'hui à {hm(when)}"
    return (f"demain, {full}, à {hm(when)}" if n == 1 else f"{full} à {hm(when)}")


def why(res: dict) -> str:
    """Ce que Jarvis demande quand la date n'est pas utilisable."""
    e = res.get("error")
    if e == "passé":
        return f"{hm(res['said'])} aujourd'hui, c'est déjà passé. Pour quand ?"
    if e == "heure" or e == "rien":
        return "Pour quelle heure ? Par exemple : « demain à 9 heures »."
    return "Je n'ai pas compris la date. Redis-la en entier, par exemple « jeudi 24 décembre à 10 heures »."
