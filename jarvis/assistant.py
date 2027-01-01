"""Fonctions d'assistant personnel : rappels et minuteurs persistants, notes vocales,
briefing du matin, batterie, réseau. Tout est stocké localement dans %APPDATA%\\Jarvis."""
import datetime as dt
import logging
import re
import threading
import time
import uuid

from . import annuler, config, dates, outils

log = logging.getLogger("jarvis")
REM_FILE = config.APP_DIR / "rappels.json"
_lock = threading.Lock()
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


# ---------------------------------------------------------------- rappels / minuteurs
def _load():
    return config.read_json(REM_FILE, list, list, _valid)


def _valid(i) -> bool:
    try:
        return bool(i["id"]) and isinstance(i["text"], str) and dt.datetime.fromisoformat(i["when"]).tzinfo is None \
            and isinstance(i.get("ts") or 0, (int, float))
    except (KeyError, TypeError, ValueError):
        return False


def _save(items):
    config.write_json(REM_FILE, items)


def parse_when(t: str, now=None):
    """« dans 10 minutes », « ce soir à 11 h », « jeudi 24 décembre à 10 h »… -> datetime, ou None (voir dates.py)."""
    return dates.read(t, now).get("when")


def _say_when(when: dt.datetime) -> str:
    return dates.say(when)


def add_reminder(text: str, when: dt.datetime, rel=False) -> str:
    """rel : demandé en durée (« dans 2 heures ») -> sonne après cette durée même si le PC change de fuseau horaire."""
    text = text.strip() or "ton rappel"
    item = {"id": uuid.uuid4().hex[:8], "when": when.isoformat(timespec="seconds"), "text": text}
    if rel:
        item["ts"] = round(when.timestamp())
    with _lock:
        items = _load()
        items.append(item)
        _save(items)
    LAST.update(id=item["id"], t=time.time())
    annuler.push(f"le rappel « {text} »", lambda: _drop([item["id"]]) and None)
    return f"C'est noté, je vous le rappelle {_say_when(when)}."


LAST = {"id": "", "t": 0.0}   # dernier rappel créé : « non, plutôt à 7 h 20 »
_ringing = {}                 # rappels en train d'être dits (id -> essais) : effacés du fichier seulement APRÈS


def _drop(ids) -> bool:
    with _lock:
        items = _load()
        keep = [i for i in items if i["id"] not in ids]
        if len(keep) == len(items):
            return False
        _save(keep)
    return True


def _live():
    return sorted((i for i in _load() if i["id"] not in _ringing), key=lambda x: x["when"])


def list_reminders() -> str:
    items = _live()
    if not items:
        return "Vous n'avez aucun rappel."
    parts = [f"{_say_when(dt.datetime.fromisoformat(i['when']))} : {i['text']}" for i in items[:5]]
    more = f" Et {len(items) - 5} autres." if len(items) > 5 else ""
    return "Vos rappels : " + " ; ".join(parts) + "." + more


def clear_reminders(confirm=None) -> str:
    items = _load()
    if not items:
        return "Vous n'avez aucun rappel."
    n = len(items)
    if confirm and not confirm(f"J'efface {'ton rappel' if n == 1 else f'tes {n} rappels'} ?"):
        return "D'accord, je les garde."
    with _lock:
        _save([])
    annuler.push("la suppression des rappels", lambda: _restore(items))
    return "Tous vos rappels sont supprimés."


def _restore(items):
    with _lock:
        now = _load()
        _save(now + [i for i in items if i["id"] not in {x["id"] for x in now}])


_STOP = {"le", "la", "les", "l", "de", "du", "des", "d", "mon", "ma", "mes", "ton", "un", "une", "pour", "a", "au", "rappel", "rappels", "minuteur", "je", "me",
         "que", "qu", "dernier", "prochain", "celui", "qui", "et", "avec", "chez", "ce", "cet", "cette"}


def _words(t):
    return {w for w in re.findall(r"[a-z0-9]+", dates.flat(t)) if w not in _STOP}


def find_reminder(which: str):
    """Le rappel dont on parle : « de 14h », « pour le dentiste », « dernier ». (rappel, None) ou (None, phrase à dire)."""
    items = _live()
    if not items:
        return None, "Vous n'avez aucun rappel."
    t = dates.flat(which)
    if re.search(r"\bdernier\b", t) or not _words(which):
        last = next((i for i in items if i["id"] == LAST["id"]), None)
        if re.search(r"\bdernier\b", t):
            return last or items[-1], None
        return (items[0], None) if len(items) == 1 else (last, None) if last and time.time() - LAST["t"] < 300 else (None, _which(items))
    r = dates.read(which)
    subj = _words(r["rest"])
    hits = items
    if subj:
        hits = [i for i in items if any(len(w) > 2 and (w in x or x in w) for w in subj for x in _words(i["text"]) if len(x) > 2)]
    if r["found"]:
        w = r.get("when") or r.get("said")
        info = dates._scan(t, dt.date.today())[0]
        def ok(i):
            d = dt.datetime.fromisoformat(i["when"])
            return (not info.get("time") or bool(w) and (d.hour % 12, d.minute) == (w.hour % 12, w.minute)) and (not info.get("day") or d.date() == info["day"])
        hits = [i for i in hits if ok(i)]
    if not hits:
        return None, "Je ne trouve pas ce rappel. " + list_reminders()
    return (hits[0], None) if len(hits) == 1 else (None, _which(hits))


def _which(items):
    return "Lequel ? " + " ; ".join(f"{_say_when(dt.datetime.fromisoformat(i['when']))} : {i['text']}" for i in items[:4]) + "."


def cancel_reminder(which: str) -> str:
    item, msg = find_reminder(which)
    if not item:
        return msg
    _drop([item["id"]])
    annuler.push(f"la suppression du rappel « {item['text']} »", lambda: _restore([item]))
    return f"Rappel supprimé : {item['text']}, {_say_when(dt.datetime.fromisoformat(item['when']))}."


def move_reminder(which: str, when_text: str) -> str:
    """« Décale le rappel du garage à 11 h » : le jour ne change que s'il est dit."""
    item, msg = find_reminder(which)
    if not item:
        return msg
    old = dt.datetime.fromisoformat(item["when"])
    info = dates._scan(dates.flat(when_text), dt.date.today())[0]
    r = dates.read(when_text)
    when = r.get("when")
    if info.get("time") and not info.get("day") and not info.get("rel"):
        w = when or r.get("said")
        when = dt.datetime.combine(old.date(), w.time()) if w else None
    elif info.get("day") and not info.get("time"):
        when = dt.datetime.combine(info["day"], old.time())
    if not when:
        return dates.why(r)
    if when <= dt.datetime.now():
        return "Cette heure est déjà passée. Pour quand ?"
    with _lock:
        items = _load()
        for i in items:
            if i["id"] == item["id"]:
                i.pop("ts", None)
                i["when"] = when.isoformat(timespec="seconds")
        _save(items)
    LAST.update(id=item["id"], t=time.time())

    def back():
        _drop([item["id"]])
        _restore([item])
    annuler.push(f"le changement d'heure du rappel « {item['text']} »", back)
    return f"C'est changé : {item['text']}, {_say_when(when)}."


def just_created() -> bool:
    return bool(LAST["id"]) and time.time() - LAST["t"] < 180


def due():
    """Rappels arrivés à échéance, rattrapés si le PC était éteint. Ils restent dans le fichier jusqu'à done() : une voix en
    panne ou une coupure à cet instant ne les perd plus."""
    now = dt.datetime.now()
    with _lock:
        hit = [i for i in _load() if i["id"] not in _ringing and
               (i["ts"] <= now.timestamp() if i.get("ts") else dt.datetime.fromisoformat(i["when"]) <= now)]
        for i in hit:
            _ringing[i["id"]] = 0
    return hit


def done(items):
    """Rappels vraiment annoncés : retirés pour de bon."""
    ids = [i["id"] for i in ([items] if isinstance(items, dict) else items)]
    _drop(ids)
    for i in ids:
        _ringing.pop(i, None)


def _hist(text, source):
    try:
        from . import historique
        historique.add("", text, source)
    except Exception:
        pass


def announce(hits, say, notify):
    """Annonce les rappels. Plus de 3 en retard (retour de vacances) : un seul résumé au lieu d'un quart d'heure de voix."""
    now = dt.datetime.now()
    late = [r for r in hits if (now - dt.datetime.fromisoformat(r["when"])).total_seconds() > 300]
    groups = [[r] for r in hits]
    if len(late) > 3:
        groups = [[r] for r in hits if r not in late] + [late]
    for g in groups:
        if len(g) > 1:
            names = [f"{r['text']} ({dates.JOURS[dt.datetime.fromisoformat(r['when']).weekday()]} {dt.datetime.fromisoformat(r['when']).day})" for r in g]
            msg = f"Pendant ton absence, tu as manqué {len(g)} rappels. Les derniers : " + ", ".join(names[-4:]) + "."
        else:
            msg = f"Rappel{' (en retard)' if g[0] in late else ''} : {g[0]['text']}"
        shown = False
        try:
            notify(msg, 20)
            shown = True
        except Exception:
            log.exception("rappel : affichage")
        try:
            _hist(msg, "rappel")
            say(msg)
        except Exception:
            log.exception("rappel : voix")
            tries = max(_ringing.get(r["id"], 0) for r in g) + 1
            if not shown or tries < 3:  # ni vu ni entendu : on réessaie, et il reste dans le fichier
                for r in g:
                    _ringing[r["id"]] = tries
                threading.Timer(30, lambda ids=[r["id"] for r in g]: [_ringing.pop(i, None) for i in ids]).start()
                continue
        done(g)


def start_scheduler(say, notify):
    def run():
        while True:
            try:
                hits = due()
                if hits:
                    announce(hits, say, notify)
            except Exception:
                log.exception("rappels")
            try:  # tâches répétées (« tous les soirs à 22h, éteins l'ordi »)
                from . import taches
                for task in taches.due():
                    try:
                        _hist(taches.describe(task), "tâche")
                        taches.run(task, say, notify)
                    except Exception:  # une tâche ratée n'empêche pas les autres
                        log.exception("tâche répétée")
            except Exception:
                log.exception("tâche répétée")
            time.sleep(10)
    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- notes vocales
def notes_file():
    p = config.known_folder("Documents")
    from pathlib import Path
    f = Path(p) / "Notes Jarvis.md"
    return f


def add_note(text: str) -> str:
    f = notes_file()
    if not f.exists():
        config.write_text(f, "# Notes Jarvis\n\n", backup=False)
    line = f"- {dt.datetime.now():%d/%m/%Y %H:%M} — {' '.join(text.split())}\n"
    glued = not f.read_bytes().endswith(b"\n")  # fichier retouché à la main, sans retour à la ligne à la fin
    with open(f, "a", encoding="utf-8") as h:
        h.write("\n" if glued else "")
        h.write(line)

    def back():
        all_ = f.read_text(encoding="utf-8")
        i = all_.rfind(line)
        if i < 0:
            return False
        config.write_text(f, all_[:i] + all_[i + len(line):], backup=False)
    annuler.push("la note", back)
    return "Note enregistrée."


def read_notes(n=3) -> str:
    f = notes_file()
    if not f.exists():
        return "Vous n'avez aucune note."
    lines = [l[2:] for l in f.read_text(encoding="utf-8").splitlines() if l.startswith("- ")]
    if not lines:
        return "Vous n'avez aucune note."
    return "Vos dernières notes : " + " ; ".join(l.split("— ", 1)[-1] for l in lines[-n:]) + "."


# ---------------------------------------------------------------- système
def battery() -> str:
    import ctypes

    class SPS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_byte), ("BatteryFlag", ctypes.c_byte),
                    ("BatteryLifePercent", ctypes.c_byte), ("SystemStatusFlag", ctypes.c_byte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
    s = SPS()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s))
    pct = s.BatteryLifePercent & 0xFF
    if pct == 255:
        return "Je ne trouve pas de batterie sur cet ordinateur."
    txt = f"Batterie à {pct} %"
    if s.ACLineStatus == 1:
        txt += ", en charge" if s.BatteryFlag & 8 else ", branché sur secteur"
    elif s.BatteryLifeTime not in (0xFFFFFFFF, -1) and s.BatteryLifeTime > 0:
        h, m = divmod(s.BatteryLifeTime // 60, 60)
        txt += f", environ {h} h {m:02d} restantes"
    return txt + "."


SETTINGS_PAGES = {"wifi": "ms-settings:network-wifi", "bluetooth": "ms-settings:bluetooth",
                  "mode avion": "ms-settings:network-airplanemode", "batterie": "ms-settings:batterysaver",
                  "economie d'energie": "ms-settings:batterysaver", "son": "ms-settings:sound",
                  "affichage": "ms-settings:display", "mise a jour": "ms-settings:windowsupdate",
                  "notifications": "ms-settings:notifications", "ne pas deranger": "ms-settings:notifications"}


def wifi(on: bool) -> str:
    if not on:
        r = outils.run(["netsh", "wlan", "disconnect"])
        return "Wi-Fi déconnecté." if r.returncode == 0 else "Je n'ai pas pu couper le Wi-Fi."
    import os
    os.startfile("ms-settings:network-wifi")
    return "J'ouvre les réglages Wi-Fi pour vous reconnecter."


def open_settings_page(name: str) -> str:
    import os
    for k, uri in SETTINGS_PAGES.items():
        if k in name:
            os.startfile(uri)
            return f"Réglages {k} ouverts."
    os.startfile("ms-settings:")
    return "Paramètres Windows ouverts."


# ---------------------------------------------------------------- briefing
def briefing(user_name: str = "") -> str:
    now = dt.datetime.now()
    h = now.hour
    hello = "Bonjour" if h < 18 else "Bonsoir"
    parts = [f"{hello}{' ' + user_name if user_name else ''}. Nous sommes {JOURS[now.weekday()]} {now:%d/%m}, "
             f"il est {now:%H:%M}."]
    try:
        from .weather import weather
        parts.append(weather("", "aujourd'hui"))
    except Exception:
        pass
    today = [i for i in _load() if dt.datetime.fromisoformat(i["when"]).date() == now.date()]
    if today:
        parts.append(f"Vous avez {len(today)} rappel{'s' if len(today) > 1 else ''} aujourd'hui : "
                     + ", ".join(f"{i['text']} à {dt.datetime.fromisoformat(i['when']):%H:%M}" for i in today[:3]) + ".")
    cfg = config.load()
    if cfg.get("agenda_url") or cfg.get("pronote_url"):
        try:
            from . import agenda
            agenda._calendars(cfg)  # illisible : erreur ici, le reste du point du jour est dit quand même
            a = agenda.summary(cfg, "aujourd'hui")
            if not a.startswith("Rien"):
                parts.append("Au programme. " + a.split(" : ", 1)[-1])
        except Exception:
            pass
    if cfg.get("mail_address") and cfg.get("mail_password"):
        try:
            from . import mail
            count, last = mail.unread(cfg, 2)
            if count:
                parts.append(f"Vous avez {count} nouveau{'x' if count > 1 else ''} mail{'s' if count > 1 else ''}"
                             + (f", dont un de {last[0]['from']}." if last else "."))
        except Exception:
            pass
    try:
        b = battery()
        if "charge" not in b and "secteur" not in b and any(f"à {x} %" in b for x in range(0, 31)):
            parts.append(b)
    except Exception:
        pass
    return " ".join(parts)
