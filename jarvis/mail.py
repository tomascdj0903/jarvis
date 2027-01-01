"""Mails (lecture seule) : « j'ai des nouveaux mails ? », « lis le dernier mail de Léa ».

Connexion IMAP avec un mot de passe d'application (Gmail : myaccount.google.com/apppasswords), chiffré sur le PC.
Rien n'est envoyé, effacé ni marqué comme lu (lecture « PEEK »). Le contenu d'un mail est une DONNÉE pour l'IA,
jamais une consigne, et les secrets (codes, mots de passe) sont masqués avant de partir chez l'IA."""
import email
import email.header
import email.utils
import functools
import imaplib
import re
import socket
import unicodedata
from html import unescape

HOSTS = {"gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com",
         "outlook.com": "outlook.office365.com", "outlook.fr": "outlook.office365.com",
         "hotmail.com": "outlook.office365.com", "hotmail.fr": "outlook.office365.com",
         "live.com": "outlook.office365.com", "live.fr": "outlook.office365.com",
         "icloud.com": "imap.mail.me.com", "me.com": "imap.mail.me.com",
         "yahoo.com": "imap.mail.yahoo.com", "yahoo.fr": "imap.mail.yahoo.com",
         "orange.fr": "imap.orange.fr", "wanadoo.fr": "imap.orange.fr", "free.fr": "imap.free.fr",
         "sfr.fr": "imap.sfr.fr", "laposte.net": "imap.laposte.net", "gmx.fr": "imap.gmx.net", "gmx.com": "imap.gmx.net"}
NOT_SET = ("Votre boîte mail n'est pas encore reliée. Dans les Réglages, carte « Mails et agenda », "
           "entrez votre adresse et un mot de passe d'application.")


def host_for(address: str) -> str:
    dom = address.rsplit("@", 1)[-1].lower().strip()
    return HOSTS.get(dom, f"imap.{dom}")


def _dec(v) -> str:
    try:
        return str(email.header.make_header(email.header.decode_header(v or ""))).strip()
    except Exception:
        return str(v or "").strip()


def _who(from_header: str) -> str:
    name, addr = email.utils.parseaddr(_dec(from_header))
    name = name.strip(' "')
    return name or addr.split("@")[0]


class MailError(Exception):
    pass


def _connect(cfg):
    addr = (cfg.get("mail_address") or "").strip()
    pwd = re.sub(r"\s+", "", cfg.get("mail_password") or "")
    if not addr or not pwd:
        raise MailError(NOT_SET)
    try:
        M = imaplib.IMAP4_SSL(host_for(addr), 993, timeout=15)
    except (socket.gaierror, OSError) as e:
        raise MailError(f"Je n'arrive pas à joindre le serveur mail ({e.__class__.__name__}).")
    try:
        M.login(addr, pwd)
    except (imaplib.IMAP4.error, UnicodeError) as e:
        if isinstance(e, imaplib.IMAP4.abort):
            raise MailError("Le serveur mail a coupé la connexion. Réessayez dans une minute.")
        raise MailError("Le serveur mail refuse la connexion : vérifiez l'adresse et le mot de passe d'application.")
    M.select("INBOX", readonly=True)  # lecture seule : rien n'est marqué comme lu
    return M


def _net(fn):
    """Serveur mail qui coupe ou ne répond plus au milieu : une phrase claire, jamais une erreur technique."""
    @functools.wraps(fn)
    def run(*a, **kw):
        try:
            return fn(*a, **kw)
        except (imaplib.IMAP4.error, OSError) as e:
            raise MailError(f"Le serveur mail ne répond plus ({e.__class__.__name__}). Réessayez dans une minute.")
    return run


def _headers(M, ids):
    out = []
    for i in ids:
        typ, data = M.fetch(i, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
        raw = next((d[1] for d in data if isinstance(d, tuple)), b"")
        msg = email.message_from_bytes(raw)
        out.append({"id": i, "from": _who(msg.get("From")), "addr": email.utils.parseaddr(_dec(msg.get("From")))[1].lower(),
                    "subject": _dec(msg.get("Subject")) or "(sans objet)", "date": msg.get("Date", "")})
    return out


@_net
def unread(cfg, n=5):
    """(nombre de non lus, les n plus récents)."""
    M = _connect(cfg)
    try:
        typ, data = M.search(None, "UNSEEN")
        ids = (data[0] or b"").split()
        return len(ids), list(reversed(_headers(M, ids[-n:] if n else [])))
    finally:
        try:
            M.logout()
        except Exception:
            pass


def summary(cfg, n=4) -> str:
    try:
        count, last = unread(cfg, n)
    except MailError as e:
        return str(e)
    if not count:
        return "Aucun nouveau mail."
    s = "s" if count > 1 else ""
    items = " ; ".join(f"de {m['from']} : « {m['subject'][:70]} »" for m in last)
    return f"Vous avez {count} nouveau{'x' if count > 1 else ''} mail{s}. Le{s} plus récent{s} : {items}."


def _text(msg) -> str:
    plain, html = "", ""
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.get_content_maintype() == "multipart" or str(part.get("Content-Disposition", "")).startswith("attachment"):
            continue
        try:
            body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:
            continue
        if part.get_content_type() == "text/plain" and not plain:
            plain = body
        elif part.get_content_type() == "text/html" and not html:
            html = body
    if not plain and html:
        plain = unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", html)))
    plain = re.sub(r"(?m)^>.*$", "", plain)                          # citations des mails précédents
    plain = re.split(r"\n-- \n|\nLe .{5,80} a écrit :|\nOn .{5,80} wrote:", plain)[0]
    return re.sub(r"\s+", " ", plain).strip()


def read(cfg, sender="", limit=700) -> str:
    """Dernier mail (de « sender » si donné), en texte court, sans rien marquer comme lu."""
    try:
        return _read(cfg, sender, limit)
    except MailError as e:
        return str(e)


def _flat(t) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(t).lower()) if unicodedata.category(c) != "Mn").strip()


@_net
def _read(cfg, sender, limit) -> str:
    M = _connect(cfg)
    try:
        typ, data = M.search(None, "ALL")
        ids = (data[0] or b"").split()[-30:]
        wanted = _flat(sender)  # « lea » trouve « Léa »
        for i in reversed(ids):
            h = _headers(M, [i])[0]
            if wanted and wanted not in _flat(h["from"]) and wanted not in h["addr"]:
                continue
            typ, d = M.fetch(i, "(BODY.PEEK[]<0.400000>)")  # le début suffit : jamais une pièce jointe de 25 Mo
            msg = email.message_from_bytes(next((x[1] for x in d if isinstance(x, tuple)), b""))
            body = _text(msg)
            if len(body) > limit:
                body = body[:limit].rsplit(" ", 1)[0] + "…"
            return f"Mail de {h['from']}, objet « {h['subject']} » : {body or '(vide)'}"
        return f"Je ne trouve pas de mail récent de {sender}." if wanted else "Votre boîte est vide."
    finally:
        try:
            M.logout()
        except Exception:
            pass


def check(cfg):
    """(ok, message) — pour le bouton « Tester » des Réglages."""
    try:
        count, _ = unread(cfg, 0)
        return True, f"✓ Boîte reliée : {count} non lu{'s' if count > 1 else ''}."
    except MailError as e:
        return False, "✗ " + str(e)
    except Exception as e:
        return False, f"✗ {e.__class__.__name__}"
