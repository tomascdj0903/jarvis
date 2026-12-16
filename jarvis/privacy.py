"""Masquage des secrets avant tout envoi à l'IA (et avant de lire un texte à voix haute).

Les résultats d'outils (presse-papiers, fichiers trouvés…) passent par redact() avant d'aller chez
Groq/Gemini/OpenRouter : clés API, jetons, clés privées, mots de passe, codes reçus par SMS, numéros de
carte bancaire et IBAN sont remplacés par « [masqué] ». Les clés de l'utilisateur lui-même (réglages)
sont aussi masquées mot pour mot. Idée reprise d'OpenUltron (Apache 2.0), adaptée au français.
Limite : la détection se fait par motifs, un format de secret inhabituel peut passer.
"""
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
        for v in re.split(r"[,;\s]+", str((cfg or {}).get(k) or "")):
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
