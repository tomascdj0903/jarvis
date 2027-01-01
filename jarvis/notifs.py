"""Notifications Windows lues à voix haute (« lis mes notifications »), sans IA et sans rien installer.

Windows garde les notifications reçues (messages, mails, rappels…) dans une petite base SQLite du profil :
%LOCALAPPDATA%\\Microsoft\\Windows\\Notifications\\wpndatabase.db. Jarvis la lit en LECTURE SEULE (copie
temporaire, la base reste intacte). Les codes et mots de passe sont masqués avant d'être dits. Rien ne part à l'IA.
Option `read_notifications` (Réglages › Vie privée) : annoncer aussi les nouvelles notifications toutes seules.
"""
import html
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

log = logging.getLogger("jarvis")

ASK = re.compile(r"\b(lis|lit|lire|dis|quelles? sont|j'ai des?|j'ai recu des?|montre)( moi)? (mes |les |des |de )?"
                 r"(nouvelles? |dernieres? )?notifications?\b|\bnotifications? (recues?|du jour)\b")
SKIP_APPS = ("jarvis", "windows.systemtoast", "microsoft.windows.shellexperiencehost", "windows.defender")
_state = {"seen": 0.0}
_started = False


def db_path() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Notifications" / "wpndatabase.db"


def _app_name(primary: str) -> str:
    """« Microsoft.WindowsCommunicationsApps_8wekyb3d8bbwe!microsoft.windowslive.mail » -> « Mail » ;
    « Discord.Discord » / « C:\\…\\Discord.exe » -> « Discord »."""
    p = str(primary or "")
    known = {"windowslive.mail": "Mail", "outlook": "Outlook", "whatsapp": "WhatsApp", "discord": "Discord",
             "teams": "Teams", "chrome": "Chrome", "msedge": "Edge", "telegram": "Telegram", "spotify": "Spotify",
             "yourphone": "Téléphone", "phonelink": "Téléphone", "calendar": "Calendrier", "slack": "Slack"}
    low = p.lower()
    for k, v in known.items():
        if k in low:
            return v
    p = re.split(r"[!\\/]", p)[-1]
    p = re.sub(r"\.exe$", "", p, flags=re.I)
    p = p.split("_")[0].split(".")[-1]
    return p[:1].upper() + p[1:30] if p else "Une appli"


def _texts(payload) -> list:
    """Textes d'une notification (XML « toast ») : <text>…</text>, sans les balises."""
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8", "ignore")
    out = []
    for t in re.findall(r"<text[^>]*>(.*?)</text>", payload or "", flags=re.S | re.I):
        t = re.sub(r"<[^>]+>", "", t)
        t = html.unescape(t).strip()  # « l&#39;invitation » aussi
        if t and t not in out:
            out.append(t)
    return out


def _filetime(v) -> float:
    """Date Windows (centièmes de microseconde depuis 1601) -> secondes Unix."""
    try:
        return int(v) / 10_000_000 - 11_644_473_600
    except (TypeError, ValueError):
        return 0.0


def recent(since: float = 0.0, path: Path = None, limit: int = 8) -> list:
    """[(heure, appli, texte)] des notifications « toast » arrivées après `since`, les plus récentes d'abord."""
    path = path or db_path()
    if not path.exists():
        return []
    tmp = Path(tempfile.mkdtemp()) / "n.db"
    try:
        shutil.copy2(path, tmp)  # copie : la base de Windows n'est jamais touchée (ni verrouillée)
        if Path(str(path) + "-wal").exists():  # les plus récentes sont là ; (« -shm » est tenu par Windows et se refait tout seul)
            shutil.copy2(str(path) + "-wal", str(tmp) + "-wal")
        con = sqlite3.connect(str(tmp))
        try:
            rows = con.execute(
                "SELECT n.ArrivalTime, h.PrimaryId, n.Payload FROM Notification n "
                "LEFT JOIN NotificationHandler h ON h.RecordId = n.HandlerId "
                "WHERE n.Type = 'toast' ORDER BY n.ArrivalTime DESC LIMIT 60").fetchall()
        finally:
            con.close()
    except (OSError, sqlite3.Error) as e:
        if time.time() > _state.get("warned", 0):  # (regardé toutes les 20 s : pas une ligne de journal à chaque fois)
            _state["warned"] = time.time() + 3600
            log.warning("notifications : lecture impossible (%s)", e)
        return []
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)
    out = []
    for at, primary, payload in rows:
        when = _filetime(at)
        if when <= since:
            continue
        if any(s in str(primary or "").lower() for s in SKIP_APPS):
            continue
        texts = _texts(payload)
        if texts:
            out.append((when, _app_name(primary), " : ".join(texts[:2])[:200]))
        if len(out) >= limit:
            break
    return out


def say_list(items, cfg=None) -> str:
    from . import privacy
    if not items:
        return "Aucune nouvelle notification."
    parts = []
    for when, app, text in items[:5]:
        hh = time.strftime("%H h %M", time.localtime(when))
        parts.append(f"{app} à {hh} : {text}")
    msg = (f"{len(items)} notification{'s' if len(items) > 1 else ''}. " if len(items) > 1 else "") + " ; ".join(parts) + "."
    return privacy.redact(msg, cfg or {})  # codes reçus par SMS, mots de passe : jamais dits


def read(cfg=None, path=None) -> str:
    """« Lis mes notifications » : celles des 12 dernières heures pas encore lues par Jarvis."""
    since = max(_state["seen"], time.time() - 12 * 3600)
    items = recent(since, path)
    if items:
        _state["seen"] = max(i[0] for i in items)
    if not items and not (path or db_path()).exists():
        return "Je ne trouve pas les notifications de Windows sur ce PC."
    return say_list(items, cfg)


ON = re.compile(r"\b(annonce|lis|dis)( moi)?( mes| les)? (nouvelles )?notifications? (tout(es)? seules?|automatiquement|"
                r"quand (elles )?arrivent|a voix haute des qu)|\bactive (l'annonce|la lecture) des notifications\b")
OFF = re.compile(r"\b(n'annonce plus|ne lis plus|arrete d'annoncer|arrete de lire|coupe|desactive) "
                 r"(l'annonce des |la lecture des |les |mes )?notifications?\b")


def handle(text: str, cfg=None):
    from .router import clean
    from . import config
    t = clean(text)
    if OFF.search(t) or ON.search(t):
        on = not OFF.search(t)
        c = config.load()
        c["read_notifications"] = on
        config.save(c)
        return ("D'accord, j'annoncerai les nouvelles notifications dès qu'elles arrivent." if on else
                "D'accord, je n'annonce plus les notifications.")
    return read(cfg) if ASK.search(t) else None


def start(cfg, announce):
    """Option « read_notifications » : les nouvelles notifications sont annoncées toutes seules (toutes les 20 s)."""
    global _started
    if _started or os.name != "nt":
        return
    _started = True
    _state["seen"] = time.time()

    def run():
        while True:
            time.sleep(20)
            try:
                from . import config
                c = config.load()
                if not c.get("read_notifications"):
                    _state["seen"] = time.time()
                    continue
                items = recent(_state["seen"])
                if items:
                    _state["seen"] = max(i[0] for i in items)
                    announce(say_list(items, c))
            except Exception:
                log.exception("notifications")
    threading.Thread(target=run, daemon=True, name="notifications").start()
