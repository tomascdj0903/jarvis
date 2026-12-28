"""Historique : « qu'est-ce que tu as fait aujourd'hui ? », « ton historique d'hier », « efface ton historique ».

Chaque commande traitée (voix, écrite, téléphone) et chaque rappel / tâche répétée est noté avec sa réponse,
secrets masqués, dans %APPDATA%\\Jarvis\\historique.jsonl (14 jours, jamais envoyé)."""
import datetime as dt
import json
import re
import threading

from . import config

FILE = config.APP_DIR / "historique.jsonl"
KEEP_DAYS = 14
_lock = threading.Lock()
GENERIC = re.compile(r"^(c'est fait|ok|d'accord|voila|voilà|entendu|bien re[çc]u|tr[èe]s bien|c'est parti)\W*$", re.I)
QUERY = re.compile(r"^(qu'?est ce que |qu'?est ce qu'|dis moi ce que |raconte moi ce que )?(tu as|t'?as|as tu) fait( quoi)?"
                   r"( (?P<w>aujourd'hui|hier|ce matin|depuis ce matin|de ta journee))?$|"
                   r"^(qu'?est ce que |qu'?est ce qu')?(j'?ai|ai je) (fait faire|demande)( a jarvis)?( (?P<w2>aujourd'hui|hier|ce matin))?$|"
                   r"^(montre |lis |dis moi )?(ton|mon|l') ?historique( (?P<w3>d'aujourd'hui|du jour|d'hier|hier|de ce matin))?$")
CLEAR = re.compile(r"^(efface|supprime|vide|oublie) (ton|mon|l'|tout l') ?historique$")
SOURCES = {"voix": "", "écrit": " (écrit)", "téléphone": " (téléphone)", "tâche": " (tâche répétée)", "rappel": ""}


def add(request: str, reply: str, source="voix", cfg=None, when=None):
    from . import privacy
    if not (reply or request):
        return
    item = {"t": (when or dt.datetime.now()).isoformat(timespec="seconds"), "src": source,
            "req": privacy.redact(str(request or "")[:120], cfg), "rep": privacy.redact(str(reply or "")[:200], cfg)}
    with _lock:  # ajouté à la fin (une coupure n'abîme que cette ligne) ; vieux échanges retirés une fois par jour
        FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
        if _purged["day"] != (str(FILE), dt.date.today()):
            _purged["day"] = (str(FILE), dt.date.today())
            cut = (dt.datetime.now() - dt.timedelta(days=KEEP_DAYS)).isoformat()
            _write([l for l in _read_lines() if l.get("t", "") >= cut])


_purged = {"day": None}


def _write(lines):
    config.write_text(FILE, "".join(json.dumps(l, ensure_ascii=False) + "\n" for l in lines), backup=False)


def purge(words) -> int:
    """« Oublie que… » : retire les échanges qui contiennent TOUS ces mots. Renvoie le nombre retiré."""
    from .dates import flat
    words = [flat(w) for w in words if w]
    if not words:
        return 0
    with _lock:
        lines = _read_lines()
        keep = [l for l in lines if not all(w in flat(f"{l.get('req', '')} {l.get('rep', '')}") for w in words)]
        if len(keep) < len(lines):
            _write(keep)
        return len(lines) - len(keep)


def _read_lines():
    try:
        out = []
        for line in FILE.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
        return out
    except OSError:
        return []


def last_exchanges(n=5) -> str:
    """Les n derniers échanges « Vous : … / Jarvis : … » (secrets déjà masqués à l'enregistrement)."""
    out = []
    for it in _read_lines()[-n:]:
        out.append(f"{it.get('t', '')[11:16]} Vous{SOURCES.get(it.get('src'), '')} : {it.get('req', '')}")
        out.append(f"      Jarvis : {it.get('rep', '')}")
    return "\n".join(out)


def clear(confirm=None) -> str:
    if confirm and FILE.exists() and not confirm("J'efface tout ton historique ?"):
        return "D'accord, je le garde."
    with _lock:
        try:
            FILE.unlink()
        except OSError:
            pass
    return "Historique effacé."


def _short(item):
    rep = re.split(r"(?<=[.!?])\s", item.get("rep", "").strip(), maxsplit=1)[0].strip()
    req = item.get("req", "").strip()
    if (not rep or GENERIC.match(rep) or len(rep) < 12) and req:
        return f"« {req[:60]} »" + (f" : {rep}" if rep and not GENERIC.match(rep) else "")
    return rep[:90]


def summary(when="aujourd'hui", today=None) -> str:
    t = (when or "").lower()
    today = today or dt.date.today()
    day, label = (today - dt.timedelta(days=1), "hier") if "hier" in t else (today, "aujourd'hui")
    items = [i for i in _read_lines() if i.get("t", "").startswith(day.isoformat())]
    if "matin" in t:
        items = [i for i in items if i["t"][11:13] < "12"]
        label = "ce matin"
    if not items:
        return f"Je n'ai rien fait {label}."
    n = len(items)
    last = items[-6:]
    parts = []
    for i in last:
        h, mn = int(i["t"][11:13]), int(i["t"][14:16])
        parts.append(f"à {h} h {mn:02d}{SOURCES.get(i.get('src'), '')}, {_short(i).rstrip(' .')}")
    head = f"{label[:1].upper() + label[1:]}, {n} commande{'s' if n > 1 else ''}"
    return head + (". Les dernières : " if n > 6 else " : ") + " ; ".join(parts) + "."
