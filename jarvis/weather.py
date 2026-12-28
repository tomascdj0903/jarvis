"""Météo et localisation, sans clé API et sans ouvrir de navigateur.
Localisation : ville dans la phrase > ville des Réglages > localisation Windows > adresse IP."""
import datetime
import json
import re
import subprocess

import requests

from . import config

CODES = {0: "ciel dégagé", 1: "plutôt dégagé", 2: "partiellement nuageux", 3: "couvert", 45: "brouillard",
         48: "brouillard givrant", 51: "bruine légère", 53: "bruine", 55: "forte bruine", 61: "pluie faible",
         63: "pluie", 65: "forte pluie", 66: "pluie verglaçante", 67: "forte pluie verglaçante", 71: "neige faible",
         73: "neige", 75: "forte neige", 77: "grésil", 80: "averses", 81: "averses", 82: "violentes averses",
         85: "averses de neige", 86: "fortes averses de neige", 95: "orages", 96: "orages avec grêle",
         99: "violents orages avec grêle"}
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
_cache = {}


def _windows_location():
    """Coordonnées via le service de localisation Windows (s'il est activé)."""
    ps = ("Add-Type -AssemblyName System.Device;"
          "$w=New-Object System.Device.Location.GeoCoordinateWatcher('High');$w.Start();"
          "$t=0;while(($w.Status -ne 'Ready') -and ($t -lt 60)){Start-Sleep -Milliseconds 100;$t++};"
          "$c=$w.Position.Location;if(-not $c.IsUnknown){\"$($c.Latitude);$($c.Longitude)\"}")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                             timeout=10, creationflags=0x08000000).stdout.strip()
        if ";" in out:
            lat, lon = (float(x.replace(",", ".")) for x in out.split(";"))
            return lat, lon
    except Exception:
        pass
    return None


def _reverse(lat, lon):
    try:
        r = requests.get("https://nominatim.openstreetmap.org/reverse", timeout=6,
                         params={"lat": lat, "lon": lon, "format": "json", "zoom": 10, "accept-language": "fr"},
                         headers={"User-Agent": "Jarvis-assistant/1.0"}).json()
        a = r.get("address", {})
        return a.get("city") or a.get("town") or a.get("village") or a.get("municipality") or ""
    except Exception:
        return ""


def _geocode(city):
    r = requests.get("https://geocoding-api.open-meteo.com/v1/search", timeout=6,
                     params={"name": city, "count": 1, "language": "fr"}).json()
    res = (r.get("results") or [None])[0]
    if not res:
        return None
    return res["latitude"], res["longitude"], res["name"]


def locate(city: str = ""):
    """(lat, lon, nom_ville, source)"""
    cfg = config.load()
    city = (city or "").strip() or cfg.get("home_city", "").strip()
    if city:
        g = _geocode(city)
        if g:
            return (*g, "ville")
    if "here" in _cache and (datetime.datetime.now() - _cache["here_t"]).seconds < 1800:
        return _cache["here"]
    w = _windows_location()
    if w:
        res = (w[0], w[1], _reverse(*w) or "votre position", "windows")
    else:
        ip = requests.get("https://ipwho.is/", timeout=6, params={"lang": "fr"}).json()
        res = (ip["latitude"], ip["longitude"], ip.get("city", "votre ville"), "ip")
    _cache["here"], _cache["here_t"] = res, datetime.datetime.now()
    return res


def weather(city: str = "", day: str = "aujourd'hui") -> str:
    """Résumé parlé de la météo. day : aujourd'hui, demain, après-demain, ou un jour de la semaine."""
    lat, lon, name, _ = locate(city)
    d = requests.get("https://api.open-meteo.com/v1/forecast", timeout=15, params={
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 7,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"}).json()
    day = (day or "aujourd'hui").lower()
    today = datetime.date.today()
    if day in ("demain",):
        idx = 1
    elif day in ("apres-demain", "après-demain"):
        idx = 2
    elif day in JOURS:
        idx = (JOURS.index(day) - today.weekday()) % 7 or 7
        idx = min(idx, 6)
    else:
        idx = 0
    dl = d["daily"]
    tmin, tmax = round(dl["temperature_2m_min"][idx]), round(dl["temperature_2m_max"][idx])
    desc = CODES.get(dl["weather_code"][idx], "temps variable")
    pluie = dl["precipitation_probability_max"][idx]
    if idx == 0:
        c = d["current"]
        txt = (f"À {name}, il fait actuellement {round(c['temperature_2m'])} degrés, {CODES.get(c['weather_code'], '')}, "
               f"ressenti {round(c['apparent_temperature'])}. Aujourd'hui entre {tmin} et {tmax} degrés")
    else:
        label = "Demain" if idx == 1 else ("Après-demain" if idx == 2 else JOURS[(today.weekday() + idx) % 7].capitalize())
        txt = f"{label} à {name} : {desc}, entre {tmin} et {tmax} degrés"
    if pluie is not None and pluie >= 30:
        txt += f", avec {pluie} % de risque de pluie"
    return txt + "."


# Modèles mis de côté (journal du 18/12 : groq/compound refusé au compte essayé à CHAQUE question, Gemini à court de
# quota) : « n'existe pas / pas d'accès / plus disponible » = 24 h (gardé dans un fichier), quota 429 = 10 min.
SKIP_404_S, SKIP_429_S = 24 * 3600, 600
_skip = {}


def _skip_file():
    from . import config
    return config.APP_DIR / "modeles_indispo.json"


def _skipped(model, now=None):
    import time
    now = now or time.time()
    if not _skip:
        try:
            import json
            _skip.update(json.loads(_skip_file().read_text(encoding="utf-8")))
        except Exception:
            _skip["_"] = 0
    return _skip.get(model, 0) > now


def _set_aside(model, status, text="", now=None):
    """Note un modèle indisponible d'après la réponse (404 ou « no longer available » / 429)."""
    import time
    now = now or time.time()
    t = (text or "").lower()
    if status == 404 or "does not exist" in t or "no longer available" in t or "do not have access" in t:
        _skip[model] = now + SKIP_404_S
        try:
            import json
            keep = {k: v for k, v in _skip.items() if v > now and v - now > SKIP_429_S}
            from . import config
            config.write_json(_skip_file(), keep, backup=False)
        except Exception:
            pass
    elif status == 429:
        _skip[model] = now + SKIP_429_S


# Réponses déjà trouvées : la même question dans la demi-heure = 0 appel (quota Gemini épuisé le 18/12)
WEB_CACHE_S = 1800
_web_cache = {}


def _cache_key(q):
    import unicodedata
    t = "".join(c for c in unicodedata.normalize("NFD", q.lower()) if unicodedata.category(c) != "Mn")
    return " ".join(re.findall(r"\w+", t))


def ask_web(question: str, cfg) -> str:
    import time
    key = _cache_key(question)
    hit = _web_cache.get(key)
    if hit and time.time() - hit[0] < WEB_CACHE_S:
        import logging
        logging.getLogger("jarvis").info("recherche web : réponse gardée en mémoire (0 appel)")
        return hit[1]
    ans = _ask_web(question, cfg)
    if ans and not ans.startswith("Je n'ai pas pu"):
        _web_cache[key] = (time.time(), ans)
        if len(_web_cache) > 200:
            _web_cache.pop(next(iter(_web_cache)))
    return ans


def _ask_web(question: str, cfg) -> str:
    """Réponse à jour (actualité, sorties, prix…) : Gemini + Google Search d'abord, sinon Groq (recherche intégrée), sinon Wikipédia."""
    import logging
    log = logging.getLogger("jarvis")
    import datetime as _dt
    sysmsg = (f"Nous sommes le {_dt.date.today():%d/%m/%Y} : cherche l'information la plus récente. "
              "Réponds en français, en 1 à 3 phrases courtes, sans liens ni markdown : le texte sera lu à voix haute. "
              "Si on te demande un titre seul, donne uniquement le titre.")
    def _groq():
        """Groq : recherche intégrée (compound) ou gpt-oss + browser_search."""
        key = (cfg.get("groq_api_key") or "").strip()
        # Groq : modèles « compound » (recherche intégrée), puis gpt-oss avec l'outil browser_search
        # (compound peut être refusé à un compte : « does not exist or you do not have access to it »)
        attempts = [("groq/compound-mini", None), ("groq/compound", None),
                    ("openai/gpt-oss-120b", [{"type": "browser_search"}]), ("openai/gpt-oss-20b", [{"type": "browser_search"}])]
        for model, tools in attempts if key else ():
            if _skipped(model):
                continue
            # « required » force la recherche ; si le modèle refuse (« did not call a tool »), il choisit lui-même
            for choice in (("required", "auto") if tools else (None,)):
                try:
                    body = {"model": model, "max_tokens": 1500, "messages": [
                        {"role": "system", "content": sysmsg}, {"role": "user", "content": question}]}
                    if tools:
                        body.update(tools=tools, tool_choice=choice)
                    r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=40,
                                      headers={"Authorization": f"Bearer {key}"}, json=body)
                    if r.ok:
                        txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                        if txt:
                            return txt
                    log.warning("recherche web Groq %s : %s %s", model, r.status_code, r.text[:150])
                    _set_aside(model, r.status_code, r.text[:300])
                    if not (r.status_code == 400 and "did not call a tool" in r.text):
                        break
                except Exception as e:
                    log.warning("recherche web Groq %s : %s", model, e)
                    break
        return ""

    def _gemini():
        """Gemini + Google Search : le plus fiable pour l'actualité (choix de Tomas, 18/12)."""
        # Gemini avec l'outil Google Search (API native, clés AIza… et AQ.…)
        from . import gemini
        for k in gemini.keys(cfg.get("gemini_api_key")):
            # les « lite » ont un quota à part : utiles quand les autres répondent 429
            chain = gemini.models(k)
            for model in ([m for m in chain if "lite" not in m][:2] + [m for m in chain if "lite" in m][:2]):
                if _skipped(model):
                    continue
                try:
                    r = requests.post(f"{gemini.BASE}/models/{model}:generateContent", headers=gemini._h(k), timeout=40,
                                      json={"systemInstruction": {"parts": [{"text": sysmsg}]},
                                            "contents": [{"role": "user", "parts": [{"text": question}]}],
                                            "tools": [{"google_search": {}}],
                                            # la « réflexion » des Gemini 2.5+ compte dans maxOutputTokens : avec 300,
                                            # elle prenait toute la place et la réponse revenait VIDE
                                            "generationConfig": {"maxOutputTokens": 2048, "temperature": 0.2,
                                                                 "thinkingConfig": {"thinkingBudget": 128 if "pro" in model else 0}}})
                    if r.ok:
                        parts = (r.json().get("candidates") or [{}])[0].get("content", {}).get("parts") or []
                        txt = " ".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                        if txt:
                            return txt
                    log.warning("recherche web Gemini %s : %s %s", model, r.status_code, r.text[:150])
                    _set_aside(model, r.status_code, r.text[:300])
                except Exception as e:
                    log.warning("recherche web Gemini %s : %s", model, e)
        return ""

    for search in (_gemini, _groq):  # Gemini d'abord ; à court de quota, il est mis de côté 10 min
        txt = search()
        if txt:
            return txt
    # dernier secours : Wikipédia (gratuit, sans clé), résumé par l'IA si possible
    ans = wiki_answer(question, cfg, sysmsg)
    if ans:
        log.info("recherche web : réponse tirée de Wikipédia")
        return ans
    return "Je n'ai pas pu trouver la réponse en ligne."


def wiki_context(question: str, n=2, limit=3500, lang="fr") -> str:
    """Débuts des articles Wikipédia (français, sinon anglais) les plus proches de la question."""
    api = f"https://{lang}.wikipedia.org/w/api.php"
    h = {"User-Agent": "Jarvis-assistant (+https://github.com/tomascdj0903/jarvis)"}
    r = requests.get(api, params={"action": "query", "list": "search", "srsearch": question, "srlimit": n,
                                  "format": "json"}, headers=h, timeout=10)
    titles = [x["title"] for x in r.json().get("query", {}).get("search", [])]
    if not titles:
        return ""
    r = requests.get(api, params={"action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1,
                                  "titles": "|".join(titles), "format": "json"}, headers=h, timeout=10)
    pages = r.json().get("query", {}).get("pages", {}).values()
    text = "\n\n".join(f"{p.get('title')} : {p.get('extract', '').strip()}" for p in pages if p.get("extract"))
    return text[:limit]


def wiki_answer(question: str, cfg, sysmsg: str) -> str:
    import logging
    log = logging.getLogger("jarvis")
    try:
        ctx = wiki_context(question) or wiki_context(question, lang="en")  # question en anglais (« who won… »)
    except Exception as e:
        log.warning("recherche Wikipédia : %s", e)
        return ""
    if not ctx:
        return ""
    prompt = (f"Question : {question}\n\nExtraits de Wikipédia :\n{ctx}\n\n"
              "Réponds à la question avec ces extraits seulement. S'ils ne contiennent pas la réponse, réponds exactement : RIEN")
    key = (cfg.get("groq_api_key") or "").strip()
    for model in ("openai/gpt-oss-120b", "openai/gpt-oss-20b") if key else ():
        try:
            r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=30,
                              headers={"Authorization": f"Bearer {key}"},
                              json={"model": model, "max_tokens": 1500, "reasoning_effort": "low", "messages": [
                                  {"role": "system", "content": sysmsg}, {"role": "user", "content": prompt}]})
            if r.ok:
                txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                if txt and "RIEN" not in txt[:10]:
                    return txt
                if txt:
                    return ""
            log.warning("résumé Wikipédia Groq %s : %s", model, r.status_code)
        except Exception as e:
            log.warning("résumé Wikipédia Groq %s : %s", model, e)
    if not key and not (cfg.get("gemini_api_key") or "").strip():
        first = re.split(r"(?<=[.!?])\s", ctx.split(" : ", 1)[-1], maxsplit=2)
        return " ".join(first[:2]).strip()  # sans IA : le début de l'article le plus proche
    return ""
