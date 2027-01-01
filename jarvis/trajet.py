"""Mes lieux (maison, travail, école, autres) et temps de trajet : à pied, à vélo, en voiture et en transports en
commun AVEC les lignes à prendre (« le tram L1 direction Hôpital Pasteur jusqu'à Masséna, puis le bus 15… »).

Services gratuits, sans clé :
- adresses -> coordonnées : Nominatim (OpenStreetMap), puis Photon (tolère les fautes), puis Transitous ;
- à pied / vélo / voiture : routing.openstreetmap.de (OSRM) ;
- transports en commun : Transitous (https://transitous.org/sources/ — données ouvertes, horaires réels).
Les adresses restent chiffrées sur le PC ; elles ne partent qu'à ces services de cartes, au moment du calcul."""
import datetime as dt
import json
import logging
import os
import re
import unicodedata
import urllib.parse

import requests

from . import __version__, config
from .config import APP_DIR

log = logging.getLogger("jarvis")
UA = {"User-Agent": f"Jarvis-assistant/{__version__} (+https://github.com/tomascdj0903/jarvis)",
      "Accept-Language": "fr"}
CACHE = APP_DIR / "lieux_cache.json"
TRANSITOUS = "https://api.transitous.org/api"
OSRM = "https://routing.openstreetmap.de/routed-{p}/route/v1/driving/{a};{b}?overview=false"
TIMEOUT = 10

KINDS = {  # lieu -> (clé des Réglages, façon de le dire)
    "maison": ("home_address", "chez vous"),
    "travail": ("work_address", "au travail"),
    "ecole": ("school_address", "à l'école"),
}
ALIASES = {
    "maison": {"moi", "maison", "la maison", "appart", "appartement", "domicile", "mon domicile", "ma maison",
               "mon appart", "chez moi", "home", "nous", "chez nous"},
    "travail": {"travail", "boulot", "bureau", "taf", "taff", "job", "entreprise", "mon travail", "mon boulot",
                "mon bureau", "le travail", "le boulot", "le bureau", "stage", "mon stage", "le stage"},
    "ecole": {"ecole", "l ecole", "lycee", "le lycee", "college", "le college", "fac", "la fac", "universite",
              "l universite", "cours", "campus", "le campus", "iut", "l iut", "prepa", "mon ecole", "mon lycee",
              "ma fac", "mon college", "mon universite", "mon iut", "ma prepa", "la prepa"},
}
MODES_FR = {"BUS": "bus", "TRAM": "tram", "SUBWAY": "métro", "METRO": "métro", "RAIL": "train", "REGIONAL_RAIL": "train",
            "REGIONAL_FAST_RAIL": "train", "LONG_DISTANCE": "train", "HIGHSPEED_RAIL": "TGV", "NIGHT_RAIL": "train de nuit",
            "SUBURBAN": "RER", "COACH": "car", "FERRY": "bateau", "FUNICULAR": "funiculaire", "AERIAL_LIFT": "téléphérique",
            "CABLE_CAR": "téléphérique", "ODM": "transport à la demande"}
WALKS = {"WALK", "FOOT"}
_plan_version = {"v": None}


# ---------- mots ----------
def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", str(s).lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[’'`]", " ", s)
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s-]", " ", s)).strip()


_DET = re.compile(r"^(?:(?:a la|a l|a|au|aux|chez|jusqu a|jusqu au|jusqu aux|vers|en|pour|dans|sur|le|la|l|les|mon|ma|mes|du|de la|de l|de|des|d)\s+)+")


def strip_det(s: str) -> str:
    n = norm(s)
    if n in ALIASES["maison"]:
        return n
    return _DET.sub("", n).strip()


def _dur(sec) -> str:
    m = max(1, round((sec or 0) / 60))
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60:02d}"


def _km(m) -> str:
    return f"{round(m)} m" if m < 1000 else f"{m / 1000:.1f} km".replace(".", ",")


def _hour(iso) -> str:
    try:
        t = dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone()
        return f"{t.hour} h {t.minute:02d}"
    except Exception:
        return ""


# ---------- mes lieux ----------
def others(cfg) -> dict:
    """« salle de sport = 12 rue X, Nice » (une ligne par lieu) -> {nom normalisé: (nom, adresse)}"""
    out = {}
    for line in re.split(r"[\n;]+", cfg.get("other_places") or ""):
        if "=" in line or ":" in line:
            name, addr = re.split(r"\s*[=:]\s*", line.strip(), maxsplit=1)
            if name.strip() and addr.strip():
                out[strip_det(name)] = (name.strip(), addr.strip())
    return out


def resolve(name: str, cfg):
    """« le travail » -> ("travail", "au travail", adresse) ; lieu à moi pas encore rempli -> ("travail", label, "") ;
    autre chose (« la gare de Nice ») -> None : on le cherchera tel quel sur la carte."""
    n = strip_det(name)
    full = norm(name)
    for kind, words in ALIASES.items():
        if n in words or full in words:
            key, label = KINDS[kind]
            return kind, label, (cfg.get(key) or "").strip()
    for key, (nm, addr) in others(cfg).items():
        if n == key or (len(key) > 3 and (key in n or n in key)):
            return "autre", f"à {nm}" if not nm.lower().startswith(("chez", "au ", "à ")) else nm, addr
    return None


# ---------- carte ----------
def _cache():
    """Lieux déjà trouvés sur la carte. Chiffré sur ce PC comme les adresses elles-mêmes (il contient les mêmes)."""
    try:
        d = json.loads(config._unprotect(CACHE.read_text(encoding="utf-8")))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_cache(c):
    try:
        text = json.dumps(dict(list(c.items())[-300:]), ensure_ascii=False)
        config.write_text(CACHE, config._protect(text) if os.name == "nt" else text, backup=False)
    except OSError:
        pass


def _short(label: str) -> str:
    parts = [p.strip() for p in label.split(",") if p.strip()]
    if parts and parts[0].isdigit() and len(parts) > 1:  # « 104, Boulevard … » -> « 104 Boulevard … »
        parts = [parts[0] + " " + parts[1]] + parts[2:]
    keep = [p for p in parts if not re.fullmatch(r"\d{4,5}", p) and p not in ("France", "Portugal")]
    return ", ".join(keep[:3])


REGIONS = {"fr": "fr,be,ch,lu,mc", "pt": "pt"}  # langue de Jarvis -> pays où chercher les adresses
FAR_KM = 400  # un lieu « à moi » à plus de 400 km de chez moi = mauvaise adresse (« IAE Nice » -> Nice Avenue, USA)


def cc(cfg) -> str:
    return REGIONS.get((cfg or {}).get("language", "fr"), "")


def _km_between(a, b):
    import math
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def _nominatim(q, near, countries=""):
    p = {"q": q, "format": "jsonv2", "limit": 1, "accept-language": "fr"}
    if countries:
        p["countrycodes"] = countries
    if near:
        la, lo = near
        p["viewbox"] = f"{lo - 0.35},{la + 0.35},{lo + 0.35},{la - 0.35}"
    r = requests.get("https://nominatim.openstreetmap.org/search", params=p, headers=UA, timeout=TIMEOUT)
    r.raise_for_status()
    d = r.json()
    return (float(d[0]["lat"]), float(d[0]["lon"]), _short(d[0].get("display_name", q))) if d else None


def _photon(q, near, countries=""):
    p = {"q": q, "limit": 5, "lang": "fr"}
    if near:
        p.update(lat=near[0], lon=near[1])
    r = requests.get("https://photon.komoot.io/api/", params=p, headers=UA, timeout=TIMEOUT)
    r.raise_for_status()
    feats = r.json().get("features") or []
    if countries:
        feats = [f for f in feats if (f.get("properties", {}).get("countrycode") or "").lower() in countries.split(",")]
    f = (feats or [None])[0]
    if not f:
        return None
    pr = f.get("properties", {})
    street = " ".join(x for x in (pr.get("housenumber"), pr.get("street")) if x)
    label = ", ".join(x for x in (pr.get("name") if pr.get("name") != pr.get("street") else None, street,
                                  pr.get("city")) if x)
    lo, la = f["geometry"]["coordinates"][:2]
    return float(la), float(lo), label or q


def _transitous_geo(q, near, countries=""):
    p = {"text": q, "language": "fr"}
    if near:
        p["place"] = f"{near[0]},{near[1]}"
    r = requests.get(f"{TRANSITOUS}/v1/geocode", params=p, headers=UA, timeout=TIMEOUT)
    r.raise_for_status()
    d = r.json()
    if not d:
        return None
    areas = [a.get("name") for a in d[0].get("areas", []) if a.get("name")]
    return float(d[0]["lat"]), float(d[0]["lon"]), ", ".join([d[0].get("name", q)] + areas[:1])


def variants(q: str) -> list:
    """« Lycée Masséna, 2 av. Félix Faure 06000 Nice » -> [tel quel, sans le nom, sans le code postal, la ville…]."""
    out = [q]
    parts = [p.strip() for p in re.split(r"[,\n]+", q) if p.strip()]
    if len(parts) > 1:
        out.append(", ".join(parts[1:]))       # sans le nom de l'établissement
        out.append(f"{parts[0]}, {parts[-1]}")  # nom + ville
    nozip = re.sub(r"\b\d{5}\b", " ", q)
    nozip = re.sub(r"\s+", " ", re.sub(r"\bav\.?\b", "avenue", re.sub(r"\bbd\.?\b", "boulevard", nozip, flags=re.I), flags=re.I)).strip(" ,")
    out.append(nozip)
    seen, res = set(), []
    for v in out:
        if v and norm(v) not in seen:
            seen.add(norm(v))
            res.append(v)
    return res


def geocode(q: str, near=None, countries="", far=False):
    """Adresse ou lieu -> (lat, lon, nom lisible) ; None si introuvable. Mémorisé (une adresse ne bouge pas).
    countries : pays où chercher (« fr,be,… ») ; far=True (MES lieux) : un résultat à plus de FAR_KM de near est écarté."""
    q = re.sub(r"\b([A-Z])[,.]?\s+(?=[A-Z]\b)", r"\1", (q or "").strip())  # « I, A, E, Nice » -> « IAE, Nice »
    if not q:
        return None
    key = norm(q) + (f"@{near[0]:.1f},{near[1]:.1f}" if near else "") + (f"#{countries}" if countries else "")
    c = _cache()
    if key in c:
        return tuple(c[key])
    hit = None
    for v in variants(q):
        for fn in (_nominatim, _photon, _transitous_geo):
            try:
                hit = fn(v, near, countries)
            except Exception:
                hit = None
            if hit and far and near and _km_between(near, hit) > FAR_KM:
                log.info("lieu écarté (trop loin de chez vous) : %s", hit[2])
                hit = None
            if hit:
                break
        if hit:
            if v != q:
                log.info("lieu trouvé avec « %s » au lieu de « %s »", v, q)
            c[key] = list(hit)
            _save_cache(c)
            return hit
    return None


def osrm(a, b, profile):
    """(secondes, mètres) à pied / vélo / voiture."""
    try:
        r = requests.get(OSRM.format(p={"walk": "foot", "bike": "bike", "car": "car"}[profile],
                                     a=f"{a[1]},{a[0]}", b=f"{b[1]},{b[0]}"), headers=UA, timeout=TIMEOUT)
        rt = r.json().get("routes") or []
        return (rt[0]["duration"], rt[0]["distance"]) if rt else None
    except Exception:
        return None


def _near_stop(pt, name):
    """Arrêt de bus/tram le plus proche d'un lieu (aéroport, campus…) quand la carte n'y relie aucun chemin à pied."""
    try:
        r = requests.get(f"{TRANSITOUS}/v1/geocode", params={"text": name, "type": "STOP", "place": f"{pt[0]},{pt[1]}",
                                                             "language": "fr"}, headers=UA, timeout=TIMEOUT)
        for s in (r.json() if r.ok else [])[:5]:
            if abs(s["lat"] - pt[0]) < 0.015 and abs(s["lon"] - pt[1]) < 0.02:  # moins d'environ 1,5 km
                return s.get("id")
    except Exception:
        pass
    return None


def _plan(params):
    versions = [_plan_version["v"]] if _plan_version["v"] else ["v6", "v5", "v4", "v3", "v2", "v1"]
    for v in versions:
        try:
            r = requests.get(f"{TRANSITOUS}/{v}/plan", params=params, headers=UA, timeout=20)
        except Exception:
            return None
        if r.status_code == 404 and len(versions) > 1 and "plan" not in r.text[:200].lower():
            continue  # cette version de l'API n'existe plus / pas encore
        if not r.ok:
            return None
        _plan_version["v"] = v
        return r.json()
    return None


def transit(a, b, when=None, names=None):
    """Meilleur trajet en transports (arrivée au plus tôt) + trajet direct à pied, d'après Transitous.
    names = (nom du départ, nom de l'arrivée) : sert à se caler sur l'arrêt le plus proche si besoin."""
    params = {"fromPlace": f"{a[0]},{a[1]}", "toPlace": f"{b[0]},{b[1]}", "detailedTransfers": "false"}
    if when:
        params["time"] = when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    d = _plan(params)
    if d is None:
        return None

    def pick(d):
        its = [i for i in d.get("itineraries") or [] if any(l.get("mode") not in WALKS for l in i.get("legs", []))]
        return min(its, key=lambda i: str(i.get("endTime", ""))) if its else None
    best = pick(d)
    walk = next((i for i in d.get("direct") or [] if all(l.get("mode") in WALKS for l in i.get("legs", []))), None)
    dbg = d.get("debugOutput") or {}
    if not best and names:  # lieu sans chemin piéton vers un arrêt (ex. l'aéroport de Nice) : on part de l'arrêt voisin
        p2 = dict(params)
        for key, pt, nm, off in (("fromPlace", a, names[0], "n_start_offsets"), ("toPlace", b, names[1], "n_dest_offsets")):
            if nm and not dbg.get(off):
                sid = _near_stop(pt, nm)
                if sid:
                    p2[key] = sid
        if p2 != params:
            d2 = _plan(p2)
            best = pick(d2) if d2 else None
    return {"best": best, "walk": walk}


def describe(it) -> str:
    """Itinéraire Transitous -> phrase à dire."""
    legs = it.get("legs") or []
    steps = []
    for i, leg in enumerate(legs):
        mode = leg.get("mode", "")
        to = (leg.get("to") or {}).get("name", "")
        if mode in WALKS:
            mins = round((leg.get("duration") or 0) / 60)
            if i == 0 and mins >= 2 and to:
                steps.append(f"{mins} min à pied jusqu'à {to}")
            continue
        kind = MODES_FR.get(mode, "transport")
        line = (leg.get("routeShortName") or leg.get("displayName") or "").strip()
        if line.lower().startswith(kind.lower()):
            line = line[len(kind):].strip()
        head = (leg.get("headsign") or "").strip()
        s = f"le {kind} {line}".strip() + (f" direction {head}" if head else "")
        frm = (leg.get("from") or {}).get("name", "")
        if frm and (not steps or "à pied" in steps[-1] and frm.lower() not in steps[-1].lower()):
            s += f" à {frm}"
        if to:
            s += f" jusqu'à {to}"
        steps.append(s)
    txt = ", puis ".join(steps)
    dep, arr = _hour(it.get("startTime")), _hour(it.get("endTime"))
    when = f" Départ à {dep}, arrivée à {arr}." if dep and arr else ""
    return f"{_dur(it.get('duration'))} : {txt}.{when}"


# ---------- réponses ----------
def _need(kind):
    what = {"maison": "votre adresse", "travail": "l'adresse de votre travail", "ecole": "l'adresse de votre école"}.get(
        kind, "cette adresse")
    example = {"maison": "« j'habite au 12 rue de la Paix à Nice »", "travail": "« mon travail c'est 5 avenue Jean Médecin, Nice »",
               "ecole": "« mon école c'est le lycée Masséna à Nice »"}.get(kind, "")
    return (f"Je ne connais pas encore {what}. Dites par exemple {example}, ou remplissez « Mes lieux » dans les Réglages."
            if example else f"Je ne connais pas encore {what} : ajoutez-la dans « Mes lieux » des Réglages.")


def _place(name, cfg, near=None):
    """-> (coordonnées, comment le dire, texte pour la carte) ou une phrase d'erreur (str)."""
    r = resolve(name, cfg)
    if r:
        kind, label, addr = r
        if not addr:
            return _need(kind)
        g = geocode(addr, near, cc(cfg), far=True)
        return (g, label, addr) if g else f"Je ne trouve pas l'adresse « {addr} » sur la carte. Corrigez-la dans « Mes lieux »."
    g = geocode(name, near, cc(cfg)) or (geocode(name, near) if cc(cfg) else None)  # d'abord dans le pays, puis partout
    if not g:
        return f"Je ne trouve pas « {name} » sur la carte."
    return g, f"à {g[2].split(',')[0]}", g[2]


def _from(label: str) -> str:
    """« au travail » -> « depuis le travail », « à l'école » -> « depuis l'école », « chez vous » -> « depuis chez vous »."""
    for a, b in (("au ", "le "), ("aux ", "les "), ("à la ", "la "), ("à l'", "l'"), ("à ", "")):
        if label.startswith(a):
            return "depuis " + b + label[len(a):]
    return "depuis " + label


def _home(cfg):
    a = (cfg.get("home_address") or "").strip()
    return geocode(a, None, cc(cfg)) if a else None


def answer(cfg, destination, origin=None, mode=None, when=None) -> str:
    """« Combien de temps pour aller au travail (en bus) ? »"""
    destination = (destination or "").strip()
    if not destination:
        return "Où voulez-vous aller ?"
    home = _home(cfg)
    near = home[:2] if home else None
    d = _place(destination, cfg, near)
    if isinstance(d, str):
        return d
    dest_is_home = (resolve(destination, cfg) or ("",))[0] == "maison"
    if origin:
        o = _place(origin, cfg, near)
    elif dest_is_home:
        return ("D'où partez-vous ? Dites par exemple « combien de temps pour rentrer chez moi depuis le travail ».")
    else:
        o = _place("maison", cfg)
    if isinstance(o, str):
        return o
    (a, _, _), (b, dlabel, _) = o, d
    if abs(a[0] - b[0]) < 0.0006 and abs(a[1] - b[1]) < 0.0006:
        return "Vous y êtes déjà."
    head = f"Pour aller {dlabel}" + (f" {_from(o[1])}" if origin else "")
    if mode in ("walk", "bike", "car"):
        r = None
        if mode == "walk":
            t = transit(a, b, when, (o[2], d[2]))
            w = (t or {}).get("walk")
            r = (w.get("duration"), sum(l.get("distance") or 0 for l in w.get("legs", []))) if w else None
        r = r or osrm(a, b, mode)
        if not r:
            return "Je n'arrive pas à joindre le service de trajets. Réessayez dans un instant."
        how = {"walk": "à pied", "bike": "à vélo", "car": "en voiture"}[mode]
        dist = f" ({_km(r[1])})" if r[1] else ""
        return f"{head} {how} : {_dur(r[0])}{dist}."
    t = transit(a, b, when, (o[2], d[2]))
    if mode == "transit":
        if not t:
            return "Je n'arrive pas à joindre le service des transports en commun. Réessayez dans un instant."
        if not t.get("best"):
            walk = osrm(a, b, "walk")
            return (f"{head}, je n'ai pas les horaires des transports de ce secteur." +
                    (f" À pied : {_dur(walk[0])}." if walk else "") +
                    " Dites « montre-moi le trajet » pour voir les bus et trams sur la carte.")
        return f"{head} en transports, {describe(t['best'])}"
    # tous les moyens : court -> à pied seulement ; sinon à pied, transports et voiture
    w = (t or {}).get("walk")
    walk = (w.get("duration"), sum(l.get("distance") or 0 for l in w.get("legs", []))) if w else osrm(a, b, "walk")
    if walk and walk[0] <= 15 * 60:
        return f"{head} : {_dur(walk[0])} à pied" + (f" ({_km(walk[1])})." if walk[1] else ".")
    parts = []
    if walk and walk[0] <= 3 * 3600:
        parts.append(f"à pied {_dur(walk[0])}")
    car = osrm(a, b, "car")
    if car:
        parts.append(f"en voiture {_dur(car[0])}")
    s = f"{head} : " + (", ".join(parts) + "." if parts else "")
    if t and t.get("best"):
        s += f" En transports, {describe(t['best'])}"
    elif t is not None:
        s += " Pas d'horaires de transports ici : dites « montre-moi le trajet » pour les voir sur la carte."
    if not parts and not (t and t.get("best")):
        return "Je n'arrive pas à joindre le service de trajets. Réessayez dans un instant."
    return s.strip()


def map_url(cfg, destination, origin=None, mode=None) -> str:
    def addr(name):
        r = resolve(name, cfg)
        return (r[2] if r and r[2] else name) if name else ""
    o = addr(origin) if origin else (cfg.get("home_address") or "")
    p = {"api": "1", "destination": addr(destination),
         "travelmode": {"walk": "walking", "bike": "bicycling", "car": "driving", "transit": "transit"}.get(mode or "", "transit")}
    if o:
        p["origin"] = o
    return "https://www.google.com/maps/dir/?" + urllib.parse.urlencode(p)


def show_map(cfg, destination, origin=None, mode=None) -> str:
    import webbrowser
    for name in (destination, origin):
        r = resolve(name, cfg) if name else None
        if r and r[0] in KINDS and not r[2]:
            return _need(r[0])  # « mon école » pas remplie : ne pas chercher « mon école » sur la carte
    webbrowser.open(map_url(cfg, destination, origin, mode))
    return "Itinéraire ouvert dans le navigateur."


# ---------- enregistrer un lieu (Réglages ou « j'habite au… ») ----------
def set_place(kind: str, address: str, cfg) -> str:
    address = re.sub(r"[\s.!]+$", "", (address or "").strip())
    if len(address) < 3:
        return "Je n'ai pas compris l'adresse."
    k = strip_det(kind)
    kind = next((x for x, w in ALIASES.items() if k in w or k == x), None) or kind
    if kind in KINDS:
        cfg[KINDS[kind][0]] = address
        what = {"maison": "votre adresse", "travail": "l'adresse de votre travail", "ecole": "l'adresse de votre école"}[kind]
    else:  # lieu perso : « la salle de sport »
        lines = [l for l in re.split(r"\n+", cfg.get("other_places") or "")
                 if l.strip() and strip_det(re.split(r"\s*[=:]\s*", l, maxsplit=1)[0]) != strip_det(kind)]
        cfg["other_places"] = "\n".join(lines + [f"{kind.strip()} = {address}"])
        what = f"l'adresse de « {kind.strip()} »"
    config.save(cfg)
    home = _home(cfg) if kind != "maison" else None
    g = geocode(address, home[:2] if home else None, cc(cfg), far=True)
    if g:
        return f"C'est noté, {what} : {g[2]}. Si ce n'est pas ça, corrigez dans Réglages, « Mes lieux »."
    return f"C'est noté, {what} : {address}. Je n'ai pas pu la vérifier sur la carte pour l'instant."


_ADDR_WORDS = r"\b(rue|avenue|av|boulevard|bd|place|chemin|route|allee|impasse|quai|cours|square|zone|za|zi|parc|lotissement|residence|\d)"
_SET = [  # (regex sur le texte brut, type de lieu, adresse obligatoirement « qui ressemble à une adresse » ?)
    (re.compile(r"^\W*(?:(?:hey|hé|he|ok|dis|et)\W+)?(?:jarvis\W+)?(?:j'habite|j’habite|je vis|je loge|mon adresse(?: perso| personnelle)?(?: c'est| est|\s*:))\s*(?:au|à|a|en|dans|sur|:)?\s+(?P<a>.{3,})$", re.I), "maison", False),
    (re.compile(r"^\W*(?:(?:hey|hé|he|ok|dis|et)\W+)?(?:jarvis\W+)?(?:mon|l')\s*(?:adresse (?:de|du) )?(?:travail|boulot|bureau|entreprise)(?: c'est| est| se trouve|\s*:)\s*(?:au|à|a|le|la)?\s*(?P<a>.{3,})$", re.I), "travail", False),
    (re.compile(r"^\W*(?:(?:hey|hé|he|ok|dis|et)\W+)?(?:jarvis\W+)?(?:je travaille|je bosse)\s+(?:au|à|a|chez|dans|sur)\s+(?P<a>.{3,})$", re.I), "travail", True),
    (re.compile(r"^\W*(?:(?:hey|hé|he|ok|dis|et)\W+)?(?:jarvis\W+)?(?:mon|ma|l')\s*(?:adresse (?:de|du) )?(?:école|ecole|lycée|lycee|collège|college|fac|université|universite|campus|iut|prépa|prepa)(?: c'est| est| se trouve|\s*:)\s*(?:au|à|a|le|la)?\s*(?P<a>.{3,})$", re.I), "ecole", False),
]


def handle_setting(text: str, cfg):
    """« J'habite au 12 rue X à Nice » -> enregistre l'adresse (et non une recherche internet). None sinon."""
    for rx, kind, strict in _SET:
        m = rx.match((text or "").strip())
        if m:
            addr = m.group("a").strip()
            if strict and not re.search(_ADDR_WORDS, norm(addr)):
                return None  # « je travaille sur mon projet » : pas une adresse
            return set_place(kind, addr, cfg)
    return None


def looks_like_setting(text: str) -> bool:
    for rx, _, strict in _SET:
        m = rx.match((text or "").strip())
        if m and (not strict or re.search(_ADDR_WORDS, norm(m.group("a")))):
            return True
    return False


# ---------- comprendre une demande de trajet (texte nettoyé par le routeur) ----------
QUERY = (r"^(?:(?:en )?combien de temps|cb de temps|il (?:me )?faut combien de temps|je mets combien de temps|"
         r"ca (?:me )?prend combien de temps|j'ai combien de temps(?: de trajet)?|j ai combien de temps(?: de trajet)?|"
         r"(?:quel|quelle|quels) (?:bus|tram|tramway|metro|train|ligne|transport)s? (?:je (?:dois )?prends?|prendre|il faut prendre|faut il prendre|pour|je dois prendre)|"
         r"(?:a )?quelle distance|c'est loin|c est loin|(?:quel est le |c'est quoi le |c est quoi le )?temps de trajet|"
         r"comment (?:je fais pour |faire pour |je peux |on fait pour )?(?:aller|me rendre|rentrer|je vais|je me rends|on va|y aller)|"
         r"par ou (?:je passe |passer )?pour aller|(?:montre|ouvre|affiche|donne)(?: moi)? (?:le trajet|l'itineraire|l itineraire|la route|le chemin)|"
         r"itineraire|trajet|je pars (?:quand|a quelle heure) pour)\b(?P<rest>.*)$")
_TRAVEL = re.compile(r"\b(distance|loin|aller|rendre|rends|je vais|on va|rentrer|retourner|venir|trajet|itineraire|chemin|route|a pied|a velo|en velo|"
                     r"en (?:bus|tram|tramway|metro|train|rer|voiture|transports?|commun|taxi|scooter|moto)|jusqu|chez moi|depuis)\b")
_MODE = [("walk", r"\b(a pied|en marchant|a pattes)\b"), ("bike", r"\b(a velo|en velo|a bicyclette|en trottinette)\b"),
         ("car", r"\b(en voiture|en caisse|en taxi|en uber|en scooter|en moto)\b"),
         ("transit", r"\b(en transports?(?: en commun)?|en commun|en bus|en tram(?:way)?|en metro|en train|en rer)\b")]
_FILL = re.compile(r"^(?:(?:est|c'est|c est|se trouve|il (?:me )?faut|faut il|est ce que|je mets|ca prend|ca me prend|de trajet|d ici|d'ici|pour|"
                   r"aller|me rendre|y aller|rentrer|retourner|venir|je vais|on va|je me rends|partir|me faut|il)\s+)+")


def parse(t: str):
    """-> (destination, origine, mode, montrer la carte) ou None si ce n'est pas une demande de trajet."""
    m = re.match(QUERY, t)
    if not m or not _TRAVEL.search(t):
        return None
    show = bool(re.match(r"^(montre|ouvre|affiche)", t))
    rest = " " + m.group("rest").strip() + " "
    mode = None
    for k, rx in _MODE:
        if re.search(rx, rest):
            mode = k
            rest = re.sub(rx, " ", rest)
    origin = None
    mo = re.search(r"\s(?:depuis|en partant d[eu]?|en partant de l'|a partir d[eu]?)\s+(?P<o>.+?)\s*$", rest)
    if mo:
        origin, rest = mo.group("o").strip(), rest[:mo.start()]
    rest = _FILL.sub("", re.sub(r"\s+", " ", rest).strip() + " ").strip()
    if not origin:
        md = re.match(r"^(?:de|du|des|d')\s*(?P<o>.+?)\s+(?:a|au|aux|jusqu'a|jusqu'au|jusqu a|vers|chez)\s+(?P<d>.+)$", rest)
        if md:
            origin, rest = md.group("o"), md.group("d")
    dest = re.sub(r"\s+(?:stp|svp|s'il te plait|maintenant|ce soir|demain|aujourd'hui)$", "", rest.strip())
    dest = re.sub(r"^(?:(?:jusqu ?'? ?(?:a|au|aux)|a|au|aux|vers|chez|pour|en)\s+)+", "", dest)
    origin = re.sub(r"^(?:(?:a partir|de|du|des|d')\s*)+", "", origin).strip() if origin else origin
    if not dest and re.search(r"\b(rentrer|retourner)\b", t):
        dest = "maison"
    if re.fullmatch(r"(?:a la|a)?\s*(?:maison|chez moi)", dest or ""):
        dest = "maison"
    if not dest:
        return None
    return dest, origin, mode, show


WHERE = re.compile(r"^(?:c'est ou|c est ou|ou est|ou se trouve|ou c'est|ou c est|(?:quelle est |c'est quoi |c est quoi |donne moi |rappelle moi )?l'?\s?adresse (?:de|du|d'|d))\s*(?P<p>.+?)\s*$")


def where(t: str, cfg):
    """« c'est où mon école ? » -> l'adresse enregistrée (rien sur internet)."""
    m = WHERE.match(t)
    if not m:
        return None
    r = resolve(m.group("p"), cfg)
    if not r:
        return None
    kind, label, addr = r
    if not addr:
        return _need(kind)
    name = {"maison": "Votre adresse", "travail": "Votre travail", "ecole": "Votre école"}.get(kind, label.capitalize())
    return f"{name} : {addr}."


def from_text(t: str, cfg=None):
    if WHERE.match(t):
        w = where(t, cfg or config.load())
        if w:
            return w
    p = parse(t)
    if not p:
        return None
    cfg = cfg or config.load()
    dest, origin, mode, show = p
    if show:
        return show_map(cfg, dest, origin, mode)
    return answer(cfg, dest, origin, mode)


def check(cfg) -> tuple:
    """Bouton « Vérifier » des Réglages : chaque adresse remplie est-elle trouvée sur la carte ?"""
    out, ok = [], True
    home = _home(cfg)
    near = home[:2] if home else None
    for kind, (key, _) in KINDS.items():
        a = (cfg.get(key) or "").strip()
        if a:
            g = geocode(a, near if kind != "maison" else None, cc(cfg), far=True)
            ok &= bool(g)
            out.append(f"{kind} ✓ {g[2][:40]}" if g else f"{kind} ✗ introuvable")
    for _, (nm, a) in others(cfg).items():
        g = geocode(a, near, cc(cfg), far=True)
        ok &= bool(g)
        out.append(f"{nm} ✓" if g else f"{nm} ✗ introuvable")
    if not out:
        return False, "Aucune adresse remplie."
    return ok, " · ".join(out)
