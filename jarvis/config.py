"""Configuration de Jarvis : stockée dans %APPDATA%\\Jarvis\\config.json."""
import json
import os
import sys
import threading
import time
from pathlib import Path

APP_DIR = Path(os.environ.get("APPDATA", Path.home())) / "Jarvis"
APP_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_FILE = APP_DIR / "config.json"
LOG_FILE = APP_DIR / "jarvis.log"


def resource(rel: str) -> Path:
    """Chemin d'une ressource, en dev comme dans le .exe PyInstaller."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / rel


def known_folder(name: str) -> str:
    """Vrai chemin des dossiers Windows (gère OneDrive qui déplace Bureau/Documents/Images)."""
    guids = {"Desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "Documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
             "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "Music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
             "Pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}", "Videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}"}
    if os.name == "nt" and name in guids:
        try:
            import ctypes
            import uuid
            from ctypes import wintypes
            g = uuid.UUID(guids[name])
            guid = (ctypes.c_byte * 16).from_buffer_copy(g.bytes_le)
            p = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(p)) == 0:
                path = p.value
                ctypes.windll.ole32.CoTaskMemFree(p)
                return path
        except Exception:
            pass
    return str(Path.home() / name)


DEFAULTS = {
    "groq_api_key": "",
    "llm_model": "openai/gpt-oss-120b",
    "read_notifications": False,  # annoncer les nouvelles notifications Windows (« annonce mes notifications »)
    "stt_model": "whisper-large-v3",
    "voice": "fr-FR-HenriNeural",
    "language": "fr",
    "personality": "cash",
    "send_reports": True,    # erreurs récurrentes anonymes -> aident à corriger Jarvis
    "send_journal_auto": True,  # à chaque erreur, le journal masqué part aussi (au plus 1 par quart d'heure)
    "ollama_first": True,  # IA locale Ollama en premier quand elle tourne sur ce PC (sinon : Groq, Gemini…)
    "ollama_ready": False,  # IA locale Ollama choisie au premier lancement (Jarvis peut démarrer sans aucune clé)
    "accueil_vu": False,  # fenêtre d'accueil animée du tout premier démarrage déjà montrée
    "barge_stop": True,  # « stop / arrête / tais-toi / chut » pendant que Jarvis parle le fait taire (Vosk, hors ligne)
    "barge_in": True,  # dire le mot de réveil pendant que Jarvis parle le coupe (seuil plus strict)
    "address": "auto",  # « tu » / « vous » / « auto » (selon le caractère de Jarvis)
    "install_id": "",   # poli | complice | cash
    "user_name": "Monsieur",
    "wake_threshold": 0.35,
    "wake_word": "Hey Jarvis",
    "show_idle_orb": True,
    "input_device": None,
    "music_service": "youtube",
    "home_city": "",
    "my_words": "",  # noms propres à reconnaître (amis, serveurs Discord, artistes, jeux), séparés par des virgules
    "devoirs_url": "",          # page « Mes devoirs » (Planning partagé), envoyée chaque jour sur Discord
    "devoirs_time": "17:30",
    "devoirs_push": True,
    "home_address": "",        # Mes lieux (chiffrés) : « combien de temps pour aller au travail ? »
    "work_address": "",
    "school_address": "",
    "other_places": "",        # une ligne par lieu : « salle de sport = 12 rue X, Nice »
    "hotkey": "ctrl+alt+j",
    "allowed_folders": [known_folder(n) for n in ("Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos")],
    "gemini_api_key": "",
    "openrouter_api_key": "",
    "conversation_mode": True,
    "duck_music": True,
    "morning_briefing": True,
    "stt_engine": "auto",
    "speech_pause": "normal",  # normal | slow | very_slow : temps laissé quand la personne fait une pause en parlant
    "planning_url": "https://planning-partage-xi.vercel.app",
    "discord_token": "",        # bot Discord personnel (contrôle depuis le téléphone), chiffré comme les autres clés
    "discord_owner_id": "",     # le seul compte Discord auquel Jarvis obéit (relié par un code)
    "discord_owner_name": "",
    "private_to_all": None,    # mails, agenda, souvenirs dits à n'importe quelle voix ? (None = décidé au 1er lancement : non sur un Jarvis neuf)
    "phone_code": "",          # code secret facultatif demandé au téléphone avant les données privées (chiffré)
    "quiet_night": True,       # pas d'annonce automatique à voix haute de 22 h à 8 h (rappels et minuteurs : toujours)
    "discord_push": True,       # rappels et tâches répétées envoyés aussi sur le téléphone
    "mail_address": "",         # boîte mail lue par « j'ai des nouveaux mails ? » (IMAP, lecture seule)
    "mail_password": "",        # mot de passe d'application (chiffré)
    "agenda_url": "",
    "pronote_url": "",
    "cours_key": "",            # clé Planning partagé de l'élève (chiffrée) : réserver un cours, réviser ses notions          # lien iCal de l'emploi du temps Pronote (chiffré) : « à quelle heure je commence demain ? »           # adresse secrète iCal de l'agenda Google (chiffrée)
    "index_files": True,        # noms et emplacements des fichiers du PC (jamais le contenu, jamais envoyé)
    "track_usage": True,        # temps passé sur les applis (noms d'applis seulement, jamais envoyé)
    "show_hud": True,
    "log_utterances": False,
    "pause_when_locked": True,
    "classic_settings": False,     # anciennes fenêtres (secours)
    "classic_orb": False,
    "speak_while_writing": True,   # la 1re phrase de l'IA est dite pendant qu'elle écrit la suite
    "auto_model": True,            # petite question = petit modèle rapide
    "fix_mistakes": True,          # phrase pas comprise : relue par le son (comprendre.py)
    "second_ear": True,            # deuxième oreille du réveil (Vosk, wake.py)
    "voice_id_threshold": None,    # None = seuil mesuré dans voiceid.py
    "ollama_model": "",
    "ollama_url": "",              # vide = http://127.0.0.1:11434
    "cadeau_id": "", "cadeau_sel": "", "cadeau_passe": "",  # cadeau déjà ouvert sur ce PC (cadeau.py)
}
# valeurs dont le défaut (None) ne dit pas le type
_TYPES = {"input_device": (int, str), "private_to_all": (bool,), "voice_id_threshold": (int, float)}


def fits(key: str, v):
    """La valeur, ramenée au type prévu (« 1 » pour une case, « 0.4 » pour un seuil), ou None si elle est inutilisable."""
    d = DEFAULTS[key]
    want = _TYPES.get(key) or ((int, float) if isinstance(d, (int, float)) and not isinstance(d, bool) else (type(d),))
    if want == (bool,):
        return v if isinstance(v, bool) else bool(v) if v in (0, 1) else None
    if isinstance(v, bool):
        return None
    if isinstance(v, want):
        return [x for x in v if isinstance(x, str)] if isinstance(v, list) else v
    if float in want and isinstance(v, str):
        try:
            return float(v.replace(",", "."))
        except ValueError:
            return None
    return None


# ---------- chiffrement de la clé (DPAPI Windows : lisible seulement par ce compte sur ce PC) ----------
def _dpapi(data: bytes, encrypt: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    inp, out = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), BLOB()
    fn = ctypes.windll.crypt32.CryptProtectData if encrypt else ctypes.windll.crypt32.CryptUnprotectData
    ok = (fn(ctypes.byref(inp), "Jarvis" if encrypt else None, None, None, None, 0, ctypes.byref(out)) if encrypt
          else fn(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)))
    if not ok:
        raise OSError("DPAPI")
    res = ctypes.string_at(out.pbData, out.cbData)
    ctypes.windll.kernel32.LocalFree(out.pbData)
    return res


SECRETS = ("groq_api_key", "gemini_api_key", "openrouter_api_key", "planning_key", "discord_token",
           "mail_password", "agenda_url", "pronote_url", "cours_key", "phone_code",
           "home_address", "work_address", "school_address", "other_places")


def _protect(v: str) -> str:
    import base64
    return "dpapi:" + base64.b64encode(_dpapi(v.encode(), True)).decode()


def _unprotect(v: str) -> str:
    import base64
    if not v.startswith("dpapi:"):
        return v
    return _dpapi(base64.b64decode(v[6:]), False).decode()


_unreadable = {}  # clés chiffrées que ce compte Windows ne peut pas lire : gardées telles quelles, jamais effacées par une sauvegarde
LIVE = {"cfg": None}  # les réglages du Jarvis en marche (app.py) : tenus à jour quand un module en enregistre


def _read_file() -> dict:
    """Le fichier des réglages. Occupé (antivirus, sauvegarde) : on insiste, puis la copie de secours ; sans ça, la sauvegarde
    suivante remplaçait toutes les clés par des réglages vides."""
    for i in range(8):
        try:
            return read_json(CONFIG_FILE, {}, dict)
        except OSError:
            time.sleep(0.1 * (i + 1))
    try:
        d = json.loads(CONFIG_FILE.with_name(CONFIG_FILE.name + ".bak").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def load() -> dict:
    cfg = dict(DEFAULTS, allowed_folders=list(DEFAULTS["allowed_folders"]))
    for k, v in _read_file().items():
        if k in DEFAULTS and not (v is None and DEFAULTS[k] is None):
            v = fits(k, v)  # fichier modifié à la main ou abîmé : une valeur impossible ne fait jamais planter Jarvis
            if v is None:
                continue
        cfg[k] = v
    if cfg.get("wake_threshold") == 0.5:  # migration v1.0 -> plus sensible
        cfg["wake_threshold"] = 0.35
    for n in ("Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos"):
        real = known_folder(n)
        if real not in cfg["allowed_folders"]:
            cfg["allowed_folders"].append(real)
    plain_on_disk = False
    for k in SECRETS:
        v = str(cfg.get(k) or "")
        if v and not v.startswith("dpapi:"):
            plain_on_disk = True
        try:
            cfg[k] = _unprotect(v)
            _unreadable.pop(k, None)
        except Exception:
            cfg[k] = ""  # clé d'un autre compte/PC : illisible, on la redemandera
            if os.name == "nt":
                _unreadable[k] = v
    if plain_on_disk and os.name == "nt":
        save(cfg)  # migration : la clé en clair est chiffrée tout de suite
    return cfg


# ---------- données : jamais un fichier à moitié écrit (audit du 28/12 : PC coupé pendant une écriture = tout perdu) ----------
_file_lock = threading.RLock()
RESCUED = []   # fichiers retrouvés grâce à la copie de secours : dit à l'utilisateur au démarrage (app.py)


def write_text(path, text: str, backup=True) -> None:
    """Écrit à côté, force le disque, puis échange d'un coup. L'ancien contenu (s'il est lisible) reste dans « .bak »."""
    path = Path(path)
    with _file_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            if backup and path.exists() and path.stat().st_size > 2:
                try:
                    bak = path.with_name(path.name + ".bak")
                    old = path.with_name(path.name + ".bak.tmp")
                    old.write_bytes(path.read_bytes())
                    os.replace(old, bak)
                except OSError:
                    pass
            for i in range(6):  # l'antivirus garde parfois le fichier ouvert une fraction de seconde
                try:
                    os.replace(tmp, path)
                    return
                except PermissionError:
                    if i == 5:
                        raise
                    time.sleep(0.05 * (i + 1))
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise


def write_json(path, data, indent=1, backup=True) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False, indent=indent), backup)


def read_json(path, default, kind=None, item=None):
    """Lit un fichier de données. Abîmé (coupure, disque plein) : il est mis de côté (« .abime ») et la copie « .bak »
    est reprise. kind = type attendu (list, dict) ; item(x) = élément d'une liste utilisable (les autres sont ignorés)."""
    path = Path(path)

    def load(p):
        d = json.loads(p.read_text(encoding="utf-8"))
        if kind and not isinstance(d, kind):
            raise ValueError(f"{type(d).__name__} au lieu de {kind.__name__}")
        return [x for x in d if item(x)] if item and isinstance(d, list) else d
    with _file_lock:
        bak = path.with_name(path.name + ".bak")
        try:
            return load(path)
        except FileNotFoundError:
            return default() if callable(default) else default
        except OSError:
            raise
        except ValueError as e:
            import logging
            log = logging.getLogger("jarvis")
            log.error("fichier de données abîmé : %s (%s)", path.name, type(e).__name__)
            try:
                os.replace(path, path.with_name(path.name + ".abime"))  # gardé, au cas où
            except OSError:
                pass
            try:
                d = load(bak)
                path.write_bytes(bak.read_bytes())
                RESCUED.append(path.name)
                log.warning("données reprises de la copie de secours : %s", path.name)
                return d
            except (OSError, ValueError):
                RESCUED.append("!" + path.name)
                return default() if callable(default) else default


def save(cfg: dict) -> None:
    data = dict(cfg)
    if os.name == "nt":
        for k in SECRETS:
            if data.get(k):
                data[k] = _protect(data[k])
                _unreadable.pop(k, None)
            elif k in _unreadable:
                data[k] = _unreadable[k]
    write_json(CONFIG_FILE, data, indent=2)
    live = LIVE["cfg"]
    if live is not None and live is not cfg:  # un module a enregistré sa copie : le Jarvis en marche suit (et ne l'écrasera pas)
        for k, v in cfg.items():
            if live.get(k) != v:
                live[k] = v


def has_brain(cfg: dict) -> bool:
    """Jarvis a de quoi réfléchir : une clé Groq, Gemini ou OpenRouter, ou une IA locale Ollama choisie au guide."""
    return any(str(cfg.get(k) or "").strip() for k in ("groq_api_key", "gemini_api_key", "openrouter_api_key")) \
        or bool(cfg.get("ollama_ready"))
