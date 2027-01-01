"""Rapports d'erreurs récurrentes, pour aider à corriger Jarvis.

Sur CHAQUE PC (même sans compte Claude) : quand une même erreur revient (outil qui échoue, phrase non
comprise, plantage), Jarvis la note dans %APPDATA%\\Jarvis\\a_corriger.jsonl puis envoie un rapport court et
anonyme (version, type d'erreur, phrase masquée) vers une table « boîte aux lettres » en écriture seule.
Les corrections sont faites à la main (plus de correction automatique), puis publiées : tous les PC les reçoivent
ensuite par la mise à jour automatique habituelle.
Désactivable dans Réglages → Vie privée.
"""
import datetime
import json
import re
import threading
import uuid

import requests

from . import __version__
from .config import APP_DIR

# Boîte aux lettres : la clé publique ne permet QUE d'ajouter un rapport (ni lire, ni modifier, ni effacer).
URL = "https://hbrxznveswjaegnlmwab.supabase.co/rest/v1/jarvis_reports"
KEY = "sb_publishable_TaQZo4uVgaq_eEZkHc2BJg_6aexgAP0"

LOCAL = APP_DIR / "a_corriger.jsonl"
FAIL = re.compile(r"introuvable|je ne trouve pas|impossible|je n'arrive pas|je n'ai rien pu|n'existe pas|"
                  r"aucun(e)? .*trouv|refus|erreur|échec|n'ai pas pu|ne sais pas faire|je ne peux pas", re.I)
_lock = threading.Lock()

# Ce que Jarvis a fait pendant l'échange précédent (outils, clics…), pour comprendre une plainte.
COMPLAINT = re.compile(
    r"\b(tu (n'?as|as) pas|t'?as pas|tu n'?as rien|t'?as rien) (clique|lance|ouvert|ferme|fait|compris|mis|trouve|joue|cherche|"
    r"affiche|tape|selectionne)|\b(c'?est|ce n'?est) pas (ca|ce que|la bonne|le bon|celle|celui)|\brien a voir\b|"
    r"\btu t'?es trompe|\bmauvais(e)? (musique|video|fenetre|page|appli|application|endroit|bouton|titre|chanson)|"
    r"\bca (n'?a pas|a pas) marche|\bca (ne )?marche pas\b|\bnon,? (pas ca|c'?est pas|tu as|t'as)|\bt'?as (clique|lance|ouvert) (a cote|n'importe)")


class _Recent:
    """Garde les lignes du journal de l'échange en cours et du précédent."""
    def __init__(self):
        self.current, self.previous = [], []

    def add(self, msg):
        if msg.startswith("USER:"):
            self.previous, self.current = self.current, []
        elif not msg.startswith(("JARVIS:", "réveil", "voix prête", "Imported", "Using writeable", "Creating",
                                 "Could not import", "# Generating")):
            self.current = (self.current + [msg])[-8:]


RECENT = _Recent()


class _Handler(__import__("logging").Handler):
    def emit(self, record):
        try:
            RECENT.add(record.getMessage())
        except Exception:
            pass


def install():
    import logging
    logging.getLogger("jarvis").addHandler(_Handler())


def _norm(t):
    import unicodedata
    t = "".join(c for c in unicodedata.normalize("NFD", str(t).lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[’`]", "'", t)


def check_complaint(cfg, text, prev_text, prev_reply):
    """L'utilisateur dit que Jarvis s'est trompé : on envoie TOUT DE SUITE un rapport « correction »
    (demande d'avant, réponse de Jarvis, ce qu'il a fait, la plainte). Renvoie True si c'en est une."""
    if not prev_text or not COMPLAINT.search(_norm(text)):
        return False
    actions = " ; ".join(RECENT.previous)[-220:]
    detail = f"Jarvis a répondu : {prev_reply} | Plainte : {text} | Actions : {actions}"
    record(cfg, "correction", prev_text, detail)
    return True


_STREET = re.compile(r"(?i)\b\d{1,4}(?: ?(?:bis|ter))?,? (?:rue|avenue|av\.?|boulevard|bd|place|chemin|impasse|all[ée]e|route|quai|cours|square|r[ée]sidence)\b"
                     r"(?: (?:de|du|des|la|le|les|d'|l')*[\w'’-]+){1,5}")
_HEALTH = re.compile(r"(?i)\b(d[ée]pression|cancer|sida|vih|grossesse|enceinte|avortement|antid[ée]presseurs?|psychiatre|psychologue|psy|anxi[ée]t[ée]|"
                     r"m[ée]dicaments?|traitement|maladie|allergique|dyslexi\w+|handicap\w*|suicid\w+|h[ôo]pital|docteur [\w-]+|dr\.? [\w-]+)\b")
_CODE = re.compile(r"(?i)\b(code|digicode|mot de passe|mdp|pin|num[ée]ro)\b([^.,;]{0,25}?)\b(?=[\w-]*\d)([\w-]{3,})")


def mask(text: str) -> str:
    """Retire ce qui pourrait identifier quelqu'un ou le gêner : secrets, e-mails, numéros, adresses, santé, liens, chemins."""
    from .privacy import redact
    t = redact(str(text or ""))[:200]
    t = _STREET.sub("<adresse>", t)
    t = _CODE.sub(lambda m: m.group(1) + m.group(2) + "<code>", t)
    t = _HEALTH.sub("<santé>", t)
    t = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<email>", t)
    t = re.sub(r"https?://\S+", "<lien>", t)
    t = re.sub(r"[A-Za-z]:\\Users\\[^\\\s]+", r"C:\\Users\\<moi>", t)
    t = re.sub(r"\d[\d .-]{3,}\d", "<nombre>", t)
    return t


def _signature(kind, detail):
    if kind == "correction":  # même genre d'erreur = même début de réponse de Jarvis
        detail = str(detail).split(" | ")[0]
    d = re.sub(r"« [^»]* »|\"[^\"]*\"|\d+", "…", str(detail).lower())
    return f"{kind}:{d[:100]}"


def _install_id(cfg):
    if not cfg.get("install_id"):
        cfg["install_id"] = uuid.uuid4().hex[:16]
        try:
            from . import config
            config.save(cfg)
        except Exception:
            pass
    return cfg["install_id"]


def record(cfg, kind, phrase, detail):
    """Note l'erreur ; l'envoie si elle revient (2e fois en 7 jours), une seule fois par jour et par erreur."""
    try:
        if not cfg.get("log_utterances"):
            # rapport envoyé tout seul : aucun mot de la personne sans « journal détaillé » (audit du 28/12/2026)
            detail = "« … »" if kind == "correction" else re.sub(r"«[^»]*»|\"[^\"]*\"", "« … »", str(detail))
            for w in {w for w in re.findall(r"[\wà-ÿ'-]{4,}", str(phrase or "").lower())}:
                detail = re.sub(rf"(?i)\b{re.escape(w)}\b", "…", detail)
            phrase = f"<{len(str(phrase or '').split())} mots>" if phrase else ""
        sig = _signature(kind, detail)
        now = datetime.datetime.now()
        with _lock:
            rows = []
            if LOCAL.exists():
                for line in LOCAL.read_text(encoding="utf-8").splitlines()[-500:]:
                    try:
                        r = json.loads(line)
                        datetime.datetime.fromisoformat(r["t"])
                        rows.append(r)
                    except (ValueError, TypeError, KeyError):
                        pass
            week = [r for r in rows if r.get("sig") == sig and
                    now - datetime.datetime.fromisoformat(r["t"]) < datetime.timedelta(days=7)]
            sent_today = any(r.get("sent") and r["t"][:10] == now.isoformat()[:10] for r in week)
            send = (len(week) + 1 >= 2 or kind in ("exception", "correction")) and not sent_today \
                and cfg.get("send_reports", True)
            rows.append({"t": now.isoformat(timespec="seconds"), "kind": kind, "sig": sig,
                         "phrase": mask(phrase), "detail": mask(detail)[:400], "sent": send})
            from . import config
            config.write_text(LOCAL, "\n".join(json.dumps(r, ensure_ascii=False) for r in rows[-500:]) + "\n", backup=False)
        if send:
            body = {"install_id": _install_id(cfg), "version": __version__, "kind": kind, "signature": sig[:120],
                    "phrase": mask(phrase), "detail": mask(detail)[:400], "occurrences": len(week) + 1}
            threading.Thread(target=_post, args=(body,), daemon=True).start()
        _auto_journal(cfg, kind, phrase)
    except Exception:
        pass


AUTO_JOURNAL_GAP = 15 * 60  # au plus un journal envoyé tout seul par quart d'heure
_last_auto = {"t": 0.0}


def _auto_journal(cfg, kind, phrase):
    """Choix de Tomas (18/12) : à chaque erreur, le journal masqué part aussi, pour être lu sans rien demander.
    Coupé par « send_journal_auto » ou « send_reports » (Réglages › Vie privée)."""
    import os, time
    if not (cfg.get("send_reports", True) and cfg.get("send_journal_auto", True)):
        return False
    if os.environ.get("GITHUB_ACTIONS") and not cfg.get("_test_auto_journal"):
        return False  # les tests sur GitHub ne remplissent pas la boîte avec des journaux de test
    now = time.time()
    with _lock:
        if now - _last_auto["t"] < AUTO_JOURNAL_GAP:
            return False
        _last_auto["t"] = now
    body = {"install_id": _install_id(cfg), "version": __version__, "kind": "journal",
            "signature": "journal-auto:" + datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "phrase": f"auto ({kind}) : {mask(phrase) if cfg.get('log_utterances') else '…'}"[:300], "detail": journal_text(), "occurrences": 1}
    threading.Thread(target=_post, args=(body,), daemon=True).start()
    return True


def _post(body):
    try:
        requests.post(URL, json=body, timeout=10,
                      headers={"apikey": KEY, "Authorization": f"Bearer {KEY}", "Prefer": "return=minimal"})
    except Exception:
        pass


def check_reply(cfg, phrase, reply):
    """Appelé après chaque réponse : une réponse d'échec devient un rapport (si elle se répète)."""
    if not reply:
        return
    if "rien pu faire" in reply or "pas certain de votre intention" in reply or "préciser" in reply.lower():
        record(cfg, "incompris", phrase, reply)
    elif FAIL.search(reply):
        record(cfg, "echec_outil", phrase, reply)


# ------------------------------------------------------------------ « Envoyer mon journal » (bouton, menu ou voix)
KEEP = re.compile(r"USER|JARVIS|outil|clic|réveil|voix|IA :|réponse directe|WARNING|ERROR|Traceback|Error|"
                  r"mise à jour|version|scan_apps|introuvable|échec|CONFIRM", re.I)


def _clean_line(line: str) -> str:
    """Une ligne du journal sans rien de personnel : l'heure est gardée, le reste masqué comme les rapports."""
    from .privacy import redact
    head, _, msg = line.partition(" ")
    t = redact(msg[:400])
    t = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<email>", t)
    t = re.sub(r"https?://\S+", "<lien>", t)
    t = re.sub(r"[A-Za-z]:\\Users\\[^\\\s]+", r"C:\\Users\\<moi>", t)
    t = re.sub(r"(?:\+33 ?|\b0)[1-9](?:[ .-]?\d{2}){4}\b", "<téléphone>", t)
    t = re.sub(r"(?<![\d:,.])\d{5,}(?![\d:]|,\d)", "<nombre>", t)  # numéros, codes (pas les heures ni les versions)
    return f"{head} {t}".strip()


def recent_problems(hours=24) -> str:
    """« Regarde ton journal d'erreurs » : ce qui n'a pas marché ces dernières heures, dit simplement (rien d'envoyé)."""
    from .config import LOG_FILE
    try:
        lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-4000:]
    except OSError:
        lines = []
    since = (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M")
    bad = [x for x in lines if x[:16] >= since and re.search(r" (ERROR|WARNING) |introuvable|échec", x)]
    if not bad:
        return "Mon journal ne montre aucune erreur ces dernières 24 heures."
    def short(x):
        msg = re.sub(r"^\S+ \S+ (?:ERROR|WARNING|INFO) ", "", _clean_line(x).partition(" ")[2] or x)
        return msg.strip()[:110]
    last = []
    for x in reversed(bad):
        m = short(x)
        if m and m not in last:
            last.append(m)
        if len(last) == 3:
            break
    n = len(bad)
    return (f"Mon journal contient {n} erreur{'s' if n > 1 else ''} ces dernières 24 heures. "
            f"Les plus récentes : " + " ; ".join(last) + ".")


def journal_text(limit=11000) -> str:
    """Les dernières lignes utiles de jarvis.log (+ update.log), masquées, les plus récentes gardées."""
    from .config import LOG_FILE
    parts = []
    for path, n in ((APP_DIR / "update.log", 15), (LOG_FILE, 160)):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        keep = [_clean_line(x) for x in lines[-3000:] if KEEP.search(x)][-n:]
        if keep:
            parts.append(f"== {path.name} ==\n" + "\n".join(keep))
    text = "\n".join(parts) or "(journal vide)"
    return text[-limit:]


def send_journal(cfg, message="", conversation="") -> tuple[bool, str]:
    """Envoie le journal masqué tout de suite (demandé par l'utilisateur, donc même si l'envoi automatique est coupé).
    conversation : nos derniers échanges, mis EN TÊTE (lisibles même si « journal détaillé » est décoché)."""
    conv = mask(conversation or "")[:3000]
    detail = (f"== nos derniers échanges ==\n{conv}\n" if conv else "") + journal_text(11000 - len(conv) - 40)
    body = {"install_id": _install_id(cfg), "version": __version__, "kind": "journal",
            "signature": "journal:" + datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "phrase": mask(message)[:300] or "(pas de message)", "detail": detail, "occurrences": 1}
    try:
        r = requests.post(URL, json=body, timeout=15,
                          headers={"apikey": KEY, "Authorization": f"Bearer {KEY}", "Prefer": "return=minimal"})
    except Exception as e:
        return False, f"Envoi impossible ({e.__class__.__name__}) : vérifiez internet."
    if r.status_code in (200, 201, 204):
        return True, "Journal envoyé, merci ! Il sera lu pour corriger Jarvis."
    return False, f"Envoi refusé ({r.status_code})."
