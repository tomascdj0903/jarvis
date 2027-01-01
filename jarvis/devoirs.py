"""Devoirs : lit la page « Mes devoirs » (Planning partagé) et les envoie chaque jour sur Discord (17 h 30 par défaut).

La page est publique : aucune clé. On lit les cartes <li data-testid="devoir-…"> (titre, matière et consigne, échéance,
lien de fichier). PC éteint à l'heure dite : envoyé dès qu'il est allumé, jusqu'à 21 h, une seule fois par jour."""
import datetime as dt
import json
import logging
import re
import threading
import time
from html.parser import HTMLParser

import requests

from . import __version__
from . import config
from .config import APP_DIR

log = logging.getLogger("jarvis")
STATE = APP_DIR / "devoirs_envoyes.json"
LATEST = dt.time(21, 0)  # au-delà, plus d'envoi de rattrapage ce jour-là
UA = {"User-Agent": f"Jarvis-assistant/{__version__} (+https://github.com/tomascdj0903/jarvis)"}


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items, self.cur, self.depth, self.field, self.fdepth = [], None, 0, None, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "li" and (a.get("data-testid") or "").startswith("devoir"):
            self.cur = {"etat": a["data-testid"][7:] or "a-faire", "titre": "", "detail": "", "echeance": "", "lien": ""}
            self.depth = 0
            return
        if self.cur is None:
            return
        if tag == "span":
            self.depth += 1
            cls = a.get("class") or ""
            if self.field is None and self.depth == 2:
                self.field = ("titre" if "text-[15px]" in cls or not self.cur["titre"] else
                              "echeance" if "mt-1.5" in cls else "detail")
                self.fdepth = self.depth
        elif tag == "a" and a.get("href"):
            self.cur["lien"] = a["href"]
            self._in_a = True

    def handle_endtag(self, tag):
        if self.cur is None:
            return
        if tag == "a":
            self._in_a = False
        elif tag == "span":
            if self.field and self.depth == self.fdepth:
                self.field = None
            self.depth -= 1
        elif tag == "li":
            c = {k: re.sub(r"\s+", " ", v).strip(" ·") for k, v in self.cur.items()}
            if c["titre"]:
                self.items.append(c)
            self.cur, self.field = None, None

    def handle_data(self, data):
        if self.cur is not None and self.field and not getattr(self, "_in_a", False):
            self.cur[self.field] += data


def parse(page: str) -> list:
    p = _Parser()
    p.feed(page)
    return p.items


def fetch(url: str) -> list:
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    items = parse(r.text)
    if not items and "devoir" not in r.text.lower():
        raise ValueError("cette page ne ressemble pas à une liste de devoirs")
    return items


def _todo(items):
    return [i for i in items if i["etat"] != "fait" and i["echeance"].lower() != "fait"]


def discord_text(items, url="") -> str:
    """Message Discord (Markdown) : en retard d'abord, puis le reste."""
    todo = _todo(items)
    if not todo:
        return "📚 **Devoirs** : rien à faire, tout est fait. Bravo ! 🎉"
    late = [i for i in todo if i["etat"] == "en-retard" or "retard" in i["echeance"].lower()]
    rest = [i for i in todo if i not in late]
    lines = [f"📚 **Devoirs du {dt.date.today():%d/%m}** : {len(todo)} à faire"]

    def line(i):
        s = f"• **{i['titre']}**"
        if i["echeance"]:
            s += f" — _{i['echeance']}_"
        if i["detail"]:
            s += f"\n  {i['detail'][:220]}"
        if i["lien"]:
            s += f"\n  📎 <{i['lien']}>"
        return s
    if late:
        lines.append(f"\n⚠️ **En retard ({len(late)})**")
        lines += [line(i) for i in late]
    if rest:
        lines.append("\n🗓️ **À faire**")
        lines += [line(i) for i in rest]
    if url:
        lines.append(f"\nTout cocher ici : <{url}>")
    out = "\n".join(lines)
    if len(out) > 1900:  # limite d'un message Discord : on raccourcit les consignes
        lines = [ln.split("\n")[0] if ln.startswith("•") else ln for ln in lines]
        out = "\n".join(lines)[:1900]
    return out


def spoken(items) -> str:
    todo = _todo(items)
    if not todo:
        return "Aucun devoir à faire, tout est fait."
    late = sum(1 for i in todo if "retard" in (i["etat"] + i["echeance"]).lower())
    names = ", ".join(i["titre"] for i in todo[:5]) + (f", et {len(todo) - 5} autres" if len(todo) > 5 else "")
    return (f"{len(todo)} devoir{'s' if len(todo) > 1 else ''} à faire" +
            (f", dont {late} en retard" if late else "") + f" : {names}.")


def say(cfg) -> str:
    url = (cfg.get("devoirs_url") or "").strip()
    if not url:
        return "Ajoutez d'abord l'adresse de la page des devoirs dans les Réglages, carte « Devoirs »."
    try:
        return spoken(fetch(url))
    except Exception as e:
        log.warning("devoirs : %s", e)
        return "Je n'arrive pas à lire la page des devoirs."


def send_now(cfg) -> tuple:
    """Envoie la liste sur Discord tout de suite -> (ok, message pour l'utilisateur)."""
    url = (cfg.get("devoirs_url") or "").strip()
    if not url:
        return False, "Ajoutez d'abord l'adresse de la page des devoirs dans les Réglages."
    try:
        items = fetch(url)
    except Exception as e:
        log.warning("devoirs : %s", e)
        return False, "Je n'arrive pas à lire la page des devoirs."
    from . import discordbot
    if not discordbot.send_owner(discord_text(items, url)):
        return False, "Discord n'est pas prêt : reliez votre téléphone dans les Réglages, carte « Téléphone »."
    log.info("devoirs envoyés sur Discord (%d à faire)", len(_todo(items)))
    return True, f"Devoirs envoyés sur Discord : {len(_todo(items))} à faire."


_sent = {"last": ""}  # aussi en mémoire : fichier impossible à écrire = le message repartait chaque minute


def _sent_today() -> bool:
    if _sent["last"] == dt.date.today().isoformat():
        return True
    try:
        return json.loads(STATE.read_text(encoding="utf-8")).get("last") == dt.date.today().isoformat()
    except Exception:
        return False


def _mark_sent():
    _sent["last"] = dt.date.today().isoformat()
    try:
        config.write_json(STATE, {"last": dt.date.today().isoformat()}, backup=False)
    except OSError:
        pass


def _when(cfg):
    m = re.match(r"^\s*(\d{1,2})\s*[:hH]\s*(\d{0,2})\s*$", str(cfg.get("devoirs_time") or "17:30"))
    return dt.time(int(m.group(1)) % 24, min(59, int(m.group(2) or 0))) if m else dt.time(17, 30)


def due(cfg, now=None) -> bool:
    now = now or dt.datetime.now()
    start = dt.datetime.combine(now.date(), _when(cfg))
    end = max(dt.datetime.combine(now.date(), LATEST), start + dt.timedelta(minutes=30))  # (23 h 45 compris : jamais envoyé avant)
    return (bool(cfg.get("devoirs_push")) and bool((cfg.get("devoirs_url") or "").strip())
            and start <= now < end
            and not _sent_today())


_started = False


def start(cfg):
    """Vérifie chaque minute s'il est l'heure d'envoyer les devoirs (une fois par jour)."""
    global _started
    if _started:
        return
    _started = True

    def run():
        tries = 0
        while True:
            try:
                from . import config
                c = config.load()
                if due(c):
                    ok, msg = send_now(c)
                    if ok:
                        _mark_sent(); tries = 0
                    else:
                        tries += 1
                        if tries in (1, 10):
                            log.warning("devoirs : envoi de %s raté (%s)", c.get("devoirs_time"), msg)
            except Exception:
                log.exception("devoirs")
            time.sleep(60)
    threading.Thread(target=run, daemon=True, name="devoirs").start()
