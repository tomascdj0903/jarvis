"""Recherche approfondie avec sources (idée d'OpenJarvis), gratuite : « fais une recherche approfondie sur … ».

Gemini + Google Search (clé gratuite) écrit un petit dossier ; les sources viennent des métadonnées de Google (vrais
sites consultés, jamais inventés). Jarvis dit le résumé et les noms des sites ; le dossier complet avec les liens est
enregistré dans Documents › Jarvis › Recherches. Sans Gemini : Groq avec sa recherche intégrée, puis Wikipédia.
"""
import datetime as dt
import logging
import re
from pathlib import Path

import requests

log = logging.getLogger("jarvis")

ASK = re.compile(r"^(?:fais(?: moi)?|lance|peux tu faire)(?: moi)? (?:une |des )?(?:recherches? )?(?:approfondies?|completes?|"
                 r"detaillees?|poussees?)(?: recherches?)? (?:sur |a propos de |au sujet de |concernant )(?P<q>.+)$"
                 r"|^(?:renseigne toi|documente toi|fais(?: moi)? un dossier|fais(?: moi)? un expose) "
                 r"(?:sur |a propos de |au sujet de |concernant )(?P<q2>.+)$")
SYS = ("Nous sommes le {date}. Fais une recherche sérieuse et à jour sur le sujet demandé, en croisant plusieurs "
       "sources. Écris en français un petit dossier : d'abord un résumé de 3 à 4 phrases simples (il sera lu à voix "
       "haute), puis une ligne vide, puis les points importants en 4 à 8 lignes commençant par « - ». Pas de markdown "
       "gras, pas de liens dans le texte.")


def topic(text: str):
    """« fais une recherche approfondie sur les voitures électriques » -> « les voitures électriques »."""
    from .router import clean
    m = ASK.match(clean(text))
    if not m:
        return None
    q = (m.group("q") or m.group("q2") or "").strip(" ?.")
    if not q:
        return None
    raw = re.findall(r"\S+", (text or "").strip(" ?.!"))
    for n in range(1, len(raw) + 1):  # le même sujet avec ses accents et majuscules (« la guerre de Cent Ans »)
        tail = " ".join(raw[-n:])
        if clean(tail).strip(" ?.") == q:
            return tail
    return q


def _site(uri: str, title: str = "") -> str:
    """Nom lisible d'une source : le titre Google (souvent le domaine), sinon le domaine du lien."""
    t = (title or "").strip()
    if t and " " not in t and "." in t:
        return re.sub(r"^www\.", "", t)
    m = re.match(r"https?://(?:www\.)?([^/]+)", uri or "")
    return (t or (m.group(1) if m else ""))[:60]


def _gemini(question: str, cfg):
    """(texte, [(nom, lien)]) avec Gemini + Google Search, ou None."""
    from . import gemini, weather
    sysmsg = SYS.format(date=f"{dt.date.today():%d/%m/%Y}")
    for k in gemini.keys(cfg.get("gemini_api_key")):
        chain = gemini.models(k)
        for model in [m for m in chain if "lite" not in m][:2] + [m for m in chain if "lite" in m][:2]:
            if weather._skipped(model):
                continue
            try:
                r = requests.post(f"{gemini.BASE}/models/{model}:generateContent", headers=gemini._h(k), timeout=60,
                                  json={"systemInstruction": {"parts": [{"text": sysmsg}]},
                                        "contents": [{"role": "user", "parts": [{"text": question}]}],
                                        "tools": [{"google_search": {}}],
                                        "generationConfig": {"maxOutputTokens": 3000, "temperature": 0.3,
                                                             "thinkingConfig": {"thinkingBudget": 512 if "pro" in model else 0}}})
                if not r.ok:
                    log.warning("recherche approfondie Gemini %s : %s %s", model, r.status_code, r.text[:150])
                    weather._set_aside(model, r.status_code, r.text[:300])
                    continue
                cand = (r.json().get("candidates") or [{}])[0]
                parts = cand.get("content", {}).get("parts") or []
                txt = "\n".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                chunks = (cand.get("groundingMetadata") or {}).get("groundingChunks") or []
                sources = []
                for c in chunks:
                    web = c.get("web") or {}
                    name = _site(web.get("uri", ""), web.get("title", ""))
                    if name and name not in [s[0] for s in sources]:
                        sources.append((name, web.get("uri", "")))
                if txt:
                    return txt, sources
            except Exception as e:
                log.warning("recherche approfondie Gemini %s : %s", model, e)
    return None


def _groq(question: str, cfg):
    """(texte, [(nom, "")]) avec la recherche intégrée de Groq (gpt-oss + browser_search), ou None."""
    from . import weather
    key = (cfg.get("groq_api_key") or "").strip()
    if not key:
        return None
    sysmsg = SYS.format(date=f"{dt.date.today():%d/%m/%Y}") + \
        " Termine par une ligne « Sources : » avec les noms des sites consultés, séparés par des virgules."
    for model in ("openai/gpt-oss-120b", "openai/gpt-oss-20b"):
        if weather._skipped(model):
            continue
        for choice in ("required", "auto"):
            try:
                r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=60,
                                  headers={"Authorization": f"Bearer {key}"},
                                  json={"model": model, "max_tokens": 3000, "tools": [{"type": "browser_search"}],
                                        "tool_choice": choice, "messages": [{"role": "system", "content": sysmsg},
                                                                            {"role": "user", "content": question}]})
                if r.ok:
                    txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                    if txt:
                        m = re.search(r"(?im)^\W*sources?\s*:\s*(.+)$", txt)
                        names = [s.strip(" .") for s in m.group(1).split(",") if s.strip(" .")] if m else []
                        if m:
                            txt = txt[:m.start()].strip()
                        return txt, [(n[:60], "") for n in names[:6]]
                log.warning("recherche approfondie Groq %s : %s %s", model, r.status_code, r.text[:150])
                weather._set_aside(model, r.status_code, r.text[:300])
                if not (r.status_code == 400 and "did not call a tool" in r.text):
                    break
            except Exception as e:
                log.warning("recherche approfondie Groq %s : %s", model, e)
                break
    return None


def summary(txt: str) -> str:
    """Le résumé à dire : le 1er paragraphe (sans les « - » des points), au plus ~4 phrases."""
    first = re.split(r"\n\s*\n|\n\s*[-•*]", txt.strip(), maxsplit=1)[0]
    first = re.sub(r"[*#_`]+", "", first).strip()
    sentences = re.split(r"(?<=[.!?])\s+", first)
    return " ".join(sentences[:4]).strip()


def folder() -> Path:
    from . import config
    return Path(config.known_folder("Documents") or Path.home()) / "Jarvis" / "Recherches"


def save(question: str, txt: str, sources, where: Path = None) -> Path:
    """Le dossier complet, avec les liens, dans Documents › Jarvis › Recherches (un fichier texte par recherche)."""
    where = where or folder()
    where.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^\w\- ]+", "", question)[:60].strip() or "recherche"
    path = where / f"{dt.date.today():%Y-%m-%d} {name}.txt"
    lines = [f"Recherche : {question}", f"Faite le {dt.datetime.now():%d/%m/%Y à %H:%M}", "", txt.strip(), ""]
    if sources:
        lines.append("Sources :")
        lines += [f"- {n}" + (f" : {u}" if u else "") for n, u in sources]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def deep(question: str, cfg, announce=None) -> str:
    """Recherche approfondie : résumé dit à voix haute + noms des sources ; dossier complet enregistré."""
    question = (question or "").strip()
    if not question:
        return "Sur quel sujet dois-je faire la recherche ?"
    if announce:
        try:
            announce(f"Je fais une recherche approfondie sur {question}, ça prend quelques secondes.")
        except Exception:
            pass
    got = _gemini(question, cfg) or _groq(question, cfg)
    if not got:
        from . import weather
        ans = weather.wiki_answer(question, cfg, SYS.format(date=f"{dt.date.today():%d/%m/%Y}"))
        if not ans:
            return "Je n'ai pas pu faire la recherche : vérifiez la connexion internet ou la clé Gemini."
        got = (ans, [("Wikipédia", "")])
    txt, sources = got
    from . import privacy
    txt = privacy.redact(txt, cfg)
    spoken = summary(txt)
    try:
        path = save(question, txt, sources)
        where = f" Le dossier complet est dans Documents, Jarvis, Recherches, « {path.stem} »."
    except OSError as e:
        log.warning("recherche approfondie : enregistrement impossible (%s)", e)
        where = ""
    names = [n for n, _ in sources][:3]
    src = (" Sources : " + ", ".join(names) + ".") if names else ""
    log.info("recherche approfondie « %s » : %d sources", question, len(sources))
    return f"{spoken}{src}{where}"
