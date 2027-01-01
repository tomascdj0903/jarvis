"""Masquage des secrets avant tout envoi à l'IA (et avant de lire un texte à voix haute).

Les résultats d'outils (presse-papiers, fichiers trouvés…) passent par redact() avant d'aller chez
Groq/Gemini/OpenRouter : clés API, jetons, clés privées, mots de passe, codes reçus par SMS, numéros de
carte bancaire et IBAN sont remplacés par « [masqué] ». Les clés de l'utilisateur lui-même (réglages)
sont aussi masquées mot pour mot. Idée reprise d'OpenUltron (Apache 2.0), adaptée au français.
Limite : la détection se fait par motifs, un format de secret inhabituel peut passer.
"""
import logging
import re

HIDDEN = "[masqué]"

_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S),
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),                             # Groq
    re.compile(r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}"),                  # OpenAI / OpenRouter / Stripe / Anthropic
    re.compile(r"\bsk_(?:live|test)_[A-Za-z0-9]{16,}"),                # Stripe
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),                          # Google / Gemini
    re.compile(r"\bAQ\.[A-Za-z0-9_-]{20,}"),                           # nouvelles clés Gemini
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}"),  # GitHub
    re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}"),                         # GitLab
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),                               # AWS
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),                     # Slack
    re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}"),                    # bot Telegram
    re.compile(r"\bsb_secret_[A-Za-z0-9_-]{16,}"),                     # Supabase (clé secrète)
    re.compile(r"\b[MNO][A-Za-z\d_-]{23,27}\.[A-Za-z\d_-]{6}\.[A-Za-z\d_-]{27,40}\b"),  # bot Discord
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),  # JWT
    re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}(?:[ ]?[A-Z0-9]{1,3})?\b"),  # IBAN
]
# « mot de passe : hunter2 », « mdp abc », « password is xyz », « code PIN 4821 »
_LABELLED = re.compile(
    r"(?i)\b(mot de passe|mots de passe|mdp|password|passwd|passcode|pwd|code pin|cvv|cvc|cryptogramme)"
    r"(\s*(?:est|is|:|=|-|vaut)?\s*)([^\s,;]{3,})")
# « mot de passe Gmail est hunter2 », « mdp du wifi : abc123 » (un ou deux mots entre le libellé et la valeur)
_LABELLED_QUAL = re.compile(
    r"(?i)\b(mot de passe|mots de passe|mdp|password|code pin|code secret)"
    r"((?:\s+(?:de |du |de la |d'|pour |sur |of |for )?[\w'-]{2,20}){1,2}\s*(?:\best\b|\bis\b|:|=|\bc'est\b)\s*)([^\s,;]{3,})")
# mots plus courants (« un pin », « un secret ») : masqués seulement avec un signe « : », « = » ou « est »
_LABELLED_WEAK = re.compile(
    r"(?i)\b(pin|secret|cl[ée] api|cl[ée] secr[èe]te|api[ _-]?key|access[ _-]?token|auth[ _-]?token|token|jeton)"
    r"(\s*(?::|=|\best\b|\bis\b)\s*)([^\s,;]{3,})")
# « Votre code de vérification est 482913 », « code : 5521 », « OTP 739201 » (pas « code postal 06000 »)
_OTP = re.compile(
    r"(?i)\b(otp|code(?! postal)|v[ée]rification|verification|s[ée]curit[ée]|connexion|confirmation|"
    r"one[- ]time|login|sign[- ]?in|authenti\w*|2fa|a2f)\b([^.\n\d]{0,30}?)\b(\d{4,8})\b")


def _otp(m):
    n = m.group(3)
    if len(n) == 4 and 1900 <= int(n) <= 2099:  # une année (« code de la route 2024 »), pas un code
        return m.group(0)
    return m.group(1) + m.group(2) + HIDDEN
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total, alt = total + d, not alt
    return total % 10 == 0


def _own_secrets(cfg) -> list:
    from .config import SECRETS
    vals = set()
    for k in SECRETS:
        raw = str((cfg or {}).get(k) or "").strip()
        if k.endswith("_address") or k == "other_places":  # l'adresse ENTIÈRE, pas ses mots : « 3 avenue de la République »
            parts = [line.partition("=")[2] or line for line in raw.splitlines()]   # masquait « République » partout
        elif k == "mail_password":  # « abcd efgh ijkl mnop » : avec et sans les espaces
            parts = [raw, re.sub(r"\s+", "", raw)]
        else:
            parts = re.split(r"[,;\s]+", raw)
        for v in parts:
            if len(v.strip()) >= 8:
                vals.add(v.strip())
    return sorted(vals, key=len, reverse=True)


def redact(text, cfg=None) -> str:
    """Texte sans secrets (clés, mots de passe, codes SMS, cartes, IBAN)."""
    if not text:
        return text
    t = str(text)
    for v in _own_secrets(cfg):
        t = t.replace(v, HIDDEN)
    for pat in _PATTERNS:
        t = pat.sub(HIDDEN, t)
    # sans « : » ni « est », seule une valeur qui ressemble à un mot de passe est masquée (pas « mot de passe oublié »)
    t = _LABELLED.sub(lambda m: m.group(1) + m.group(2) + HIDDEN
                      if m.group(2).strip() or re.search(r"[\d@#$%&*!?_.+=/-]", m.group(3)) else m.group(0), t)
    t = _LABELLED_QUAL.sub(lambda m: m.group(1) + m.group(2) + HIDDEN, t)
    t = _LABELLED_WEAK.sub(lambda m: m.group(1) + m.group(2) + HIDDEN, t)
    t = _OTP.sub(_otp, t)

    def card(m):
        digits = re.sub(r"\D", "", m.group(0))
        return HIDDEN if 13 <= len(digits) <= 19 and _luhn(digits) else m.group(0)
    return _CARD.sub(card, t)


def looks_secret(text, cfg=None) -> bool:
    return bool(text) and redact(text, cfg) != str(text)


# ---------------------------------------------------------------- journal : jamais les mots de la personne
# Audit du 28/12/2026 : « journal détaillé » décoché, les recherches, textes dictés et noms y étaient quand même (lignes
# « outil … », « spotify « … » », « hypothèse… »), et ce journal part tout seul quand une erreur arrive.
LOG_CFG = None      # réglages en cours (posés par app.py) ; inconnus = on masque
_QUOTED = re.compile(r"«[^»]*»?|\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\\n]{3,})'")
_TOOL_LINE = re.compile(r"^outil (\S+) .*? -> (.*)$", re.S)
_BAD = re.compile(r"(?i)introuvable|je ne trouve|impossible|n'arrive|erreur|refus|annul|pas r[ée]ussi|n'ai pas")
_TITLES = re.compile(r"^(page lue|surveillance ajoutée|titre trouvé pour .*?|recherche dans [^:]+|transcription ignorée.*?|hypothèses? .*?|jeu|spotify .*?|"
                     r"discord : rejoindre.*?|phrase recollée.*?|infos du jour.*?|deuxième oreille|appli) ?:? .*$", re.S)
_KEEP_QUOTES = ("mot de réveil", "« Hey Jarvis »", "« stop »", "fenêtre «", "clé", "modèle")


def scrub_log(msg: str) -> str:
    """Ligne du journal sans rien de ce que la personne a dit, écrit ou lu."""
    m = _TOOL_LINE.match(msg)
    if m:
        return f"outil {m.group(1)} -> {'échec' if _BAD.search(m.group(2)) else 'ok'} (<{len(m.group(2))} caractères>)"
    if msg.startswith(_KEEP_QUOTES):
        return msg
    m = _TITLES.match(msg)
    if m:
        return m.group(1).split(" «")[0] + " : …"
    return _QUOTED.sub(lambda q: "« … »" if q.group(0)[0] == "«" else '"…"', msg)


class LogFilter(logging.Filter):
    """Posé sur le journal de Jarvis : clés toujours masquées ; mots de la personne masqués sauf « journal détaillé »."""

    def filter(self, record):
        try:
            cfg = LOG_CFG
            if cfg is None:
                from . import config
                cfg = config.load()
            msg = redact(record.getMessage(), cfg)
            if not cfg.get("log_utterances") and not getattr(record, "public", False):
                msg = scrub_log(msg)
            record.msg, record.args = msg, ()
            if record.exc_info and record.exc_info[1] is not None:  # une erreur peut contenir une clé ou une adresse
                e = record.exc_info[1]
                clean = redact(str(e), cfg)
                if clean != str(e) or not cfg.get("log_utterances"):
                    import traceback
                    tb = "".join(traceback.format_tb(record.exc_info[2])[-6:])
                    record.msg += f"\n{tb}{type(e).__name__}: {clean if cfg.get('log_utterances') else _QUOTED.sub('…', clean)[:300]}"
                    record.exc_info = record.exc_text = None
        except Exception:
            record.msg, record.args, record.exc_info = "(ligne du journal illisible)", (), None
        return True


def purge_log(words) -> int:
    """Retire du journal (et de ses anciennes copies) les lignes qui contiennent TOUS ces mots."""
    from . import config
    from .dates import flat
    words = [flat(w) for w in words if w]
    if not words:
        return 0
    n = 0
    handlers = [h for h in logging.getLogger().handlers + logging.getLogger("jarvis").handlers
                if str(getattr(h, "baseFilename", "")) == str(config.LOG_FILE)]
    for h in handlers:
        h.acquire()
    try:
        for h in handlers:
            if getattr(h, "stream", None):
                h.stream.close()
                h.stream = None  # rouvert tout seul à la prochaine ligne
        for p in [config.LOG_FILE] + [config.LOG_FILE.with_name(config.LOG_FILE.name + f".{i}") for i in (1, 2)]:
            try:
                lines = p.read_text(encoding="utf-8", errors="replace").splitlines(True)
            except OSError:
                continue
            keep = [x for x in lines if not all(w in flat(x) for w in words)]
            if len(keep) < len(lines):
                n += len(lines) - len(keep)
                config.write_text(p, "".join(keep), backup=False)
    finally:
        for h in handlers:
            if getattr(h, "stream", None) is None:
                h.stream = h._open()
            h.release()
    return n
