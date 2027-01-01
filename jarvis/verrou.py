"""Données privées (audit du 28/12/2026) : qui a le droit de les entendre ?

- À LA VOIX : mails, agenda, souvenirs, presse-papiers, notifications, historique ne sont dits qu'à la voix apprise. Voix pas encore
  apprise : Jarvis explique comment faire (réglage « N'importe qui peut me les demander » pour ne pas s'en servir).
- AU TÉLÉPHONE (Discord) : code secret facultatif. S'il est mis, les demandes privées et l'arrêt du PC attendent ce code, valable un quart
  d'heure ; 5 mauvais codes = bloqué un quart d'heure. « Oublie mon téléphone » (à la voix, sur le PC) le délie en cas de vol."""
import hmac
import logging
import re
import threading
import time

log = logging.getLogger("jarvis")
OPEN_S, MAX_TRIES = 15 * 60, 5
_phone = {"until": 0.0, "tries": 0, "blocked": 0.0, "wanted": ""}
_lock = threading.Lock()

PRIVATE = re.compile(
    r"\b(?:(?:e ?)?mails?|courriels?|boite (?:mail|de reception)|presse papiers?|ce que j'ai copie|mes notifications|mon agenda|mon calendrier|mes rendez ?vous|"
    r"(?:mes|tes|les) souvenirs|(?:sais|connais|retenu|retiens|souviens)\b.{0,12}\b(?:sur|de) moi|qu'est ce que tu (?:as retenu|sais de moi)|"
    r"mon historique|qu'est ce que (?:tu as|t'as|j'ai) fait (?:aujourd'hui|hier)|mon adresse|ou (?:est ce que )?j'habite|"
    r"mots? de passe|mes messages|briefing|fais (?:moi )?le point)\b")
WRITE = re.compile(r"^(?:(?:tu peux |peux tu |aide moi a |je (?:veux|voudrais) )?(?:ecris|ecrire|redige|rediger|prepare|preparer|envoie|envoyer|compose|composer) (?:moi )?une? "
                   r"(?:\w+ ){0,2}(?:mail|e ?mail|message|courriel|lettre)\b|comment (?:ecrire|rediger|faire) )")
# à distance, un voleur ne doit pas non plus voir l'écran, prendre un fichier ni éteindre le PC
REMOTE = re.compile(r"\b(?:ecran|capture|screenshot|fichiers?|documents?|dossiers?|eteins|eteint|eteindre|redemarre|redemarrer|veille|tape|ecris|supprime|efface)\b")
TOOLS = {"check_mail", "read_mail", "agenda", "read_clipboard", "history", "briefing", "recall"}
REMOTE_TOOLS = {"look_at_screen", "read_screen_text", "screenshot", "find_files", "open_file", "open_path", "read_page", "type_text", "system", "move_file", "read_notes"}


def _flat(text):
    from .router import _norm
    return " ".join(_norm(text).split())


def is_private(text: str, remote=False) -> bool:
    t = _flat(text)
    if re.match(r"^(?:ajoute|retiens|note|rappelle|enregistre|ouvre (?:gmail|outlook))\b", t):
        return False  # ajouter n'apprend rien à personne
    if not remote and WRITE.match(t):
        return False  # « écris un mail à mon prof » : rien n'est lu
    if not remote and re.match(r"^(?:oublie|efface|supprime|vide)\b", t):
        return False  # effacer : une question est posée, et une autre voix ne peut pas y répondre
    return bool(PRIVATE.search(t) or remote and REMOTE.search(t))


# ---------- à la voix ----------
def voice_ok(cfg, voice) -> bool:
    """La personne qui vient de parler peut-elle entendre des données privées ?"""
    if (cfg or {}).get("private_to_all"):
        return True
    return getattr(voice, "owner", None) is True


def refusal(cfg) -> str:
    from . import voiceid
    if voiceid.active():
        return "C'est privé, et je n'ai pas reconnu ta voix. Redis-le un peu plus fort, ou écris-le-moi."
    return ("C'est privé : je ne le dis qu'à la voix que je connais. Dis « apprends ma voix », ça prend vingt secondes. "
            "Tu peux aussi me l'écrire, ou l'autoriser pour tout le monde dans les Réglages, Vie privée.")


# ---------- au téléphone ----------
def _digits(s) -> str:
    return re.sub(r"\s+", "", str(s or ""))


def phone_gate(cfg, text: str, now=None):
    """None : la demande passe. Sinon (réponse, demande à reprendre ou « »)."""
    code = _digits((cfg or {}).get("phone_code"))
    if not code:
        return None
    now = time.time() if now is None else now
    with _lock:
        if _digits(text) == code or hmac.compare_digest(_digits(text).encode(), code.encode()):
            if now < _phone["blocked"]:
                return "🔒 Trop de mauvais codes : réessaie dans un quart d'heure.", ""
            want, _phone["wanted"] = _phone["wanted"], ""
            _phone.update(until=now + OPEN_S, tries=0)
            log.info("téléphone : code bon")
            if re.search(r"\b(?:ecran|capture|screenshot)\b", _flat(want)) and len(want.split()) <= 5:  # envoyé par discordbot, pas par le routeur
                return "🔓 Code bon, valable un quart d'heure. Redemande-moi l'écran.", ""
            return "🔓 Code bon, valable un quart d'heure.", want
        if now < _phone["blocked"] and re.fullmatch(r"\d{3,12}", _digits(text)):
            return "🔒 Trop de mauvais codes : réessaie dans un quart d'heure.", ""
        if now < _phone["until"] or not (is_private(text, remote=True) or _phone["wanted"] and re.fullmatch(r"\S{3,12}", _digits(text))):
            return None
        if now < _phone["blocked"]:
            return "🔒 Trop de mauvais codes : réessaie dans un quart d'heure.", ""
        if _phone["wanted"] and not is_private(text, remote=True) and re.search(r"\d", text):  # une réponse qui ressemble à un code
            _phone["tries"] += 1
            if _phone["tries"] >= MAX_TRIES:
                _phone.update(tries=0, blocked=now + OPEN_S, wanted="")
                log.warning("téléphone : %d mauvais codes, demandes privées bloquées un quart d'heure", MAX_TRIES)
                return "🔒 Trop de mauvais codes : réessaie dans un quart d'heure.", ""
            return "🔒 Ce n'est pas le bon code.", ""
        if not is_private(text, remote=True):
            return None
        _phone["wanted"] = text
    return "🔒 C'est privé. Envoie-moi d'abord ton code secret.", ""


def phone_open(cfg, now=None) -> bool:
    return not _digits((cfg or {}).get("phone_code")) or (time.time() if now is None else now) < _phone["until"]


def reset():
    _phone.update(until=0.0, tries=0, blocked=0.0, wanted="")


LOST = re.compile(r"^(?:oublie|delie|deconnecte|bloque|coupe|supprime|retire|enleve)(?: vite)? (?:mon |le |l'acces (?:du |de mon |au )?)(?:telephone|portable|tel|discord du telephone)$|"
                  r"^(?:on m'a vole|j'ai perdu|je me suis fait voler) (?:mon |le )?(?:telephone|portable|tel)$")


def handle(text: str):
    """« Oublie mon téléphone » / « on m'a volé mon téléphone » : le téléphone ne commande plus le PC. None si ce n'est pas ça."""
    if not LOST.match(_flat(text)):
        return None
    from . import config, discordbot
    cfg = discordbot.BOT.cfg if getattr(discordbot, "BOT", None) else config.load()
    if not cfg.get("discord_owner_id"):
        return "Aucun téléphone n'est relié."
    discordbot.unlink(cfg)
    reset()
    return "C'est fait : ton téléphone ne peut plus rien demander à ce PC. Pour le relier de nouveau : Réglages, Téléphone."
