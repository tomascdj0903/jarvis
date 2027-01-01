"""Surveillance de prix (idée d'OpenJarvis), gratuite et sans IA : « préviens-moi si le prix de cette page baisse ».

Le prix et l'adresse sont pris sur la page ouverte dans le navigateur (lue comme une personne la voit, voir
navigateur.py). Ensuite, toutes les 3 heures, la page est relue sur internet ; si le prix baisse (ou passe sous le
prix voulu : « préviens-moi s'il passe sous 50 euros »), Jarvis le dit à voix haute et sur le téléphone (Discord).
Fichier %APPDATA%\\Jarvis\\surveillances.json. Rien n'est envoyé à une IA.
"""
import json
import logging
import re
import threading
import time

import requests

from . import config
from .config import APP_DIR

log = logging.getLogger("jarvis")
FILE = APP_DIR / "surveillances.json"
EVERY_S = 3 * 3600
MAX_ITEMS = 15
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36")
_lock = threading.Lock()
_started = False

ASK = re.compile(r"\b(previens|averti[st]?|alerte|dis)(?: moi)? (si|quand|des que|lorsque) (le |son |ce )?prix\b|"
                 r"\bsurveille (le prix|ce prix|cette page|ce produit|cet article)\b")
UNDER = re.compile(r"(?:sous|en dessous de|moins de|inferieur a)\s+(\d+(?:[.,]\d{1,2})?)\s*(?:euros?|€|e\b)?")
LIST = re.compile(r"\b(quels? (prix|produits?|pages?) (tu )?surveilles?|qu'est ce que tu surveilles|"
                  r"mes surveillances|liste des surveillances)\b")
STOP = re.compile(r"\b(arrete|stop)\w* (de )?surveiller\b|\bne surveille plus\b|\boublie (la|les) surveillances?\b")


def load() -> list:
    return config.read_json(FILE, list, list, lambda i: isinstance(i, dict) and "url" in i and "price" in i)


def _save(items):
    config.write_json(FILE, items[-MAX_ITEMS:])


def _num(s: str):
    """« 1 299,99 » / « 1.299,99 » / « 1299.99 » / « 49 » -> 1299.99 / 49.0"""
    s = re.sub(r"[\s\u00a0\u202f]", "", str(s or ""))
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".") if len(s.split(",")[-1]) <= 2 else s.replace(",", "")
    elif s.count(".") == 1 and len(s.split(".")[-1]) == 3:
        s = s.replace(".", "")  # 1.299 = mille deux cent quatre-vingt-dix-neuf
    try:
        v = float(s)
    except ValueError:
        return None
    return v if 0 < v < 1_000_000 else None


PRICE_TEXT = re.compile(r"(?:(\d{1,3}(?:[\s\u00a0\u202f.]\d{3})*(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)\s*(?:€|euros?\b|EUR\b))"
                        r"|(?:€\s*(\d{1,3}(?:[\s\u00a0\u202f.,]\d{3})*(?:[.,]\d{1,2})?))")


NOT_PRICE = re.compile(r"(?:livraison|frais de port|port|ancien(?: prix)?|prix (?:barré|conseillé|initial|de base|public)|au lieu de|avant|était|[ée]conomis\w*|"
                       r"remise|réduction|dès|bon de|bon d'achat|cagnotte|éco-?part\w*|garantie|reprise|\d\s?x|\d\s?fois)\W*(?:de |à |d'|:)?\s*$|-\s?$")


def price_in_text(text: str):
    """LE prix écrit dans un texte de page (« 249,99 € », « 19€99 »), ou None : ni la livraison, ni l'ancien prix barré, ni « 3 x 33 € »."""
    text = re.sub(r"(\d)€(\d{2})(?![\d.,])", r"\1,\2 €", text or "")  # 19€99 -> 19,99 €
    first = None
    for m in PRICE_TEXT.finditer(text):
        v = _num(m.group(1) or m.group(2))
        if not v:
            continue
        near = text[max(0, m.start() - 32):m.start()].lower()
        near = re.split(r"€|euros?\b|\beur\b", near)[-1]  # seulement ce qui est écrit entre le prix d'avant et celui-ci
        if NOT_PRICE.search(near) or re.match(r"\s*(?:/|par) ?mois|\s*x\s?\d", text[m.end():m.end() + 10].lower()):
            first = first or v
            continue
        return v
    return first


def price_in_html(html: str):
    """Prix d'une page produit : données structurées (JSON-LD, itemprop, og:price) d'abord, sinon le texte."""
    html = html or ""
    for rx in (r'"price"\s*:\s*"?(\d+(?:[.,]\d{1,2})?)"?',
               r'itemprop=["\']price["\'][^>]*content=["\']([\d.,]+)',
               r'content=["\']([\d.,]+)["\'][^>]*itemprop=["\']price',
               r'property=["\'](?:og|product):price:amount["\'][^>]*content=["\']([\d.,]+)',
               r'content=["\']([\d.,]+)["\'][^>]*property=["\'](?:og|product):price:amount'):
        m = re.search(rx, html, re.I)
        if m and _num(m.group(1)):
            return _num(m.group(1))
    text = re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", html, flags=re.S | re.I)
    return price_in_text(text)


def fetch_price(url: str, get=None):
    """Prix actuel de la page, relue sur internet. None si la page est bloquée ou sans prix."""
    get = get or requests.get
    try:
        r = get(url, timeout=20, headers={"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9"})
        if getattr(r, "status_code", 200) >= 400:
            return None
        return price_in_html(r.text)
    except Exception as e:
        log.warning("surveillance %s : %s", url[:60], e)
        return None


def euros(v: float) -> str:
    return (f"{v:.2f}".replace(".", ",").replace(",00", "")) + " euros"


def add_from_page(text: str, page=None) -> str:
    """« préviens-moi si le prix de cette page baisse » : prix et adresse pris sur la page ouverte."""
    from .router import clean
    if page is None:
        from . import navigateur
        page = navigateur.read_page()
    url, title = (page.get("url") or "").strip(), (page.get("title") or "").strip()
    title = re.sub(r"\s*[-–—]\s*(Google Chrome|Microsoft\u200b? Edge|Mozilla Firefox|Brave|Opera)$", "", title)[:80]
    if page.get("error") or not url:
        return "Ouvrez la page du produit dans Chrome ou Edge, puis redemandez-moi de surveiller son prix."
    price = price_in_text(page.get("text") or "")
    if not price:
        return "Je ne vois pas de prix en euros sur cette page."
    m = UNDER.search(clean(text))
    target = _num(m.group(1)) if m else None
    with _lock:
        items = [i for i in load() if i.get("url") != url]
        items.append({"url": url, "title": title or url, "price": price, "target": target, "last": price,
                      "added": time.time(), "checked": 0, "base": False, "fails": 0})
        _save(items)
    log.info("surveillance ajoutée : %s (%s €, seuil %s)", title[:60], price, target)
    goal = f"s'il passe sous {euros(target)}" if target else "dès qu'il baisse"
    return f"D'accord, je surveille « {title or 'cette page'} » : {euros(price)} aujourd'hui. Je vous préviens {goal}."


def list_text() -> str:
    items = load()
    if not items:
        return "Je ne surveille aucun prix."
    parts = [f"« {i['title'][:50]} » à {euros(i.get('last') or i['price'])}" for i in items[:5]]
    return f"Je surveille {len(items)} prix : " + " ; ".join(parts) + "."


def stop(text: str) -> str:
    from .router import clean
    t = clean(text)
    with _lock:
        items = load()
        if not items:
            return "Je ne surveille aucun prix."
        said = [w for w in t.split() if len(w) > 3 and w not in ("arrete", "arreter", "surveiller", "surveille", "surveillance", "surveillances", "plus",
                                                                 "prix", "page", "cette", "produit", "article", "oublie", "stop", "maintenant")]
        every = not said or bool(re.search(r"\btout|\btoutes|\bles surveillances|\bles prix", t))
        keep = [] if every else [i for i in items if not any(w in clean(i["title"]) for w in said)]
        if len(keep) == len(items):  # « arrête de surveiller la télé » alors qu'elle n'y est pas : surtout ne pas tout effacer
            return "Je ne surveille pas ça. " + list_text()
        _save(keep)
    n = len(items) - len(keep)
    return f"J'arrête de surveiller {n} prix." if n > 1 else "J'arrête cette surveillance."


def handle(text: str):
    """Règle du routeur : None si la phrase ne parle pas de surveillance de prix."""
    from .router import clean
    t = clean(text)
    if LIST.search(t):
        return list_text()
    if STOP.search(t) and ("surveill" in t):
        return stop(text)
    if ASK.search(t):
        return add_from_page(text)
    return None


def check(alert, get=None, now=None) -> int:
    """Relit les pages dont la dernière vérification date de plus de 3 h. Renvoie le nombre d'alertes."""
    now = now or time.time()
    sent = 0
    # les sites sont relus SANS bloquer le fichier (20 s par page), et les alertes sont dites à la fin
    todo = [i["url"] for i in load() if now - i.get("checked", 0) >= EVERY_S]
    prices, said = {u: fetch_price(u, get) for u in todo}, []
    alert, tell = said.append, alert
    with _lock:
        items = load()
        for i in items:
            if i["url"] not in prices:
                continue
            i["checked"] = now
            p = prices[i["url"]]
            if p is None:
                i["fails"] = i.get("fails", 0) + 1
                if i["fails"] == 4:  # environ 12 h sans réussir : on le dit une fois
                    alert(f"Je n'arrive plus à lire le prix de « {i['title'][:50]} » : le site bloque peut-être "
                          f"les vérifications automatiques.")
                continue
            i["fails"] = 0
            if not i.get("base", True):  # 1re relecture : le prix vu par internet sert de point de départ (il peut différer de
                i.update(base=True, last=p)  # celui de la page ouverte, et annonçait une fausse baisse)
                continue
            before = i.get("last") or i["price"]
            i["last"] = p
            if i.get("target"):
                hit = p <= i["target"] and before > i["target"]
            else:
                hit = p < before
            if hit:
                sent += 1
                alert(f"Bonne nouvelle : « {i['title'][:60]} » est passé de {euros(before)} à {euros(p)}.")
        _save(items)
    for msg in said:
        tell(msg)
    return sent


def start(alert):
    """Vérifie toutes les 3 heures (le PC allumé), sans IA."""
    global _started
    if _started:
        return
    _started = True

    def run():
        time.sleep(120)
        while True:
            try:
                if load():
                    check(alert)
            except Exception:
                log.exception("surveillance des prix")
            time.sleep(600)
    threading.Thread(target=run, daemon=True, name="surveillance").start()
