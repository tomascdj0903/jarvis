"""Cadeau : un Jarvis prêt à l'emploi pour un proche (Réglages › PC › Outils › « Préparer un cadeau »).

Sur le PC de celui qui offre : UN SEUL fichier « Jarvis-<Prénom>.exe » sur le Bureau = l'installateur officiel, avec le
cadeau (réglages + clés DU PROCHE, CHIFFRÉS : `seal`) collé à la fin (`embed` : contenu + taille + MAGIC). Avec « Protéger par un code »
(conseillé), rien n'est lisible sans les 8 chiffres donnés à part ; sans code, les clés sont seulement brouillées.
Chez le proche : pendant l'installation, `Jarvis.exe --cadeau-setup <installateur>` (`extract`) en sort `cadeau.jarvis`
dans %APPDATA%\\Jarvis ; Jarvis le lit au premier lancement, chiffre aussitôt les clés (DPAPI, comme d'habitude) et
efface ce fichier. Rien ne passe par GitHub ni par Claude. Les anciens cadeaux (`cadeau.jarvis` à côté) marchent aussi.
"""
import json
import logging
import os
from pathlib import Path

from . import config

log = logging.getLogger("jarvis")

FILE_NAME = "cadeau.jarvis"
SETUP_URL = "https://github.com/tomascdj0903/jarvis/releases/latest/download/Jarvis-Setup.exe"
KEYS = ("groq_api_key", "gemini_api_key", "openrouter_api_key")
DRAFT_FILE = "cadeau_brouillon.json"  # mode cadeau des Réglages : le cadeau en cours, clés chiffrées (DPAPI)
# réglages conseillés pour quelqu'un qui découvre Jarvis (choix de Tomas : « seulement les importants activés »)
RECOMMENDED = {"language": "fr", "address": "auto", "personality": "complice", "voice": "fr-FR-HenriNeural",
               "music_service": "youtube", "stt_engine": "auto", "speech_pause": "normal", "wake_word": "Hey Jarvis", "wake_threshold": 0.35,
               "_autostart": True, "show_idle_orb": True, "conversation_mode": True, "duck_music": True,
               "morning_briefing": False, "calm_ui": False, "ollama_first": True, "discord_push": True,
               "devoirs_push": True, "devoirs_time": "17:30", "pause_when_locked": True, "send_reports": True,
               "send_journal_auto": True, "track_usage": False, "index_files": True, "log_utterances": False,
               "private_to_all": False, "quiet_night": True}
def _lists():
    from . import reglages
    return reglages.TEXT_KEYS, reglages.CHOICE_KEYS, reglages.BOOL_KEYS


def _clean(values: dict) -> dict:
    """Seulement les réglages qu'un cadeau peut faire, du bon type (tout l'écran Réglages sauf le micro de ce PC,
    le téléphone déjà relié et l'identifiant du PC)."""
    text, choices, bools = _lists()
    out = {}
    for k in text:
        v = values.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v.strip()
    for k, lst in choices.items():
        if values.get(k) in [c for c, _ in lst]:
            out[k] = values[k]
    for k in bools:
        if isinstance(values.get(k), bool):
            out[k] = values[k]
    t = values.get("wake_threshold")
    if isinstance(t, (int, float)) and not isinstance(t, bool) and 0.05 <= t <= 0.9:
        out["wake_threshold"] = float(t)
    return out


def make(values: dict, source: str = "") -> dict:
    """Contenu du fichier cadeau (vérifié) : réglages, message de Noël, qui l'offre."""
    import uuid
    return {"jarvis_cadeau": 1, "id": uuid.uuid4().hex, "values": _clean(values), "message": str(values.get("message") or "").strip()[:400],
            "de": str(values.get("de") or "").strip()[:40], "source": source}


def check(values: dict) -> str:
    """Message d'erreur, ou « » si le cadeau peut être préparé."""
    v = _clean(values)
    if not v.get("user_name"):
        return "Écris son prénom."
    if not any(v.get(k) for k in KEYS):
        return "Mets au moins une clé (Groq conseillée) : sans cerveau, Jarvis ne pourra pas lui répondre."
    if v.get("groq_api_key") and not v["groq_api_key"].startswith("gsk_"):
        return "La clé Groq commence par « gsk_ » : vérifie-la."
    return ""


def file_for(name: str, desktop=None) -> Path:
    safe = "".join(c for c in name if c.isalnum() or c in " -_").strip() or "Cadeau"
    return Path(desktop or config.known_folder("Desktop")) / f"Jarvis-{safe}.exe".replace(" ", "-")


# ---------- le cadeau DANS l'installateur (un seul fichier à donner) ----------
MAGIC = b"JARVIS-CADEAU-01"  # tout à la fin du .exe ; juste avant : la taille du cadeau (8 chiffres), puis le cadeau
GIFT_MAX = 200_000


def _keys(code: str, salt: bytes):
    import hashlib
    k = hashlib.scrypt(code.encode(), salt=salt, n=2 ** 16, r=8, p=1, maxmem=160 * 1024 * 1024, dklen=64)  # lent exprès (~0,2 s) :
    return k[:32], k[32:]                                                                                   # essayer tous les codes prend des mois


def _mix(key: bytes, data: bytes) -> bytes:
    """Chiffrement de flux HMAC-SHA256 (compteur) : que la bibliothèque standard, rien à ajouter dans l'exe."""
    import hashlib
    import hmac
    out = bytearray()
    for i in range(0, len(data), 32):
        out += bytes(a ^ b for a, b in zip(data[i:i + 32], hmac.new(key, i.to_bytes(8, "big"), hashlib.sha256).digest()))
    return bytes(out)


def new_code() -> str:
    import secrets
    return "".join(secrets.choice("0123456789") for _ in range(8))


def seal(data, code: str = "") -> dict:
    """Cadeau chiffré. Sans code, la clé voyage avec lui : ça empêche seulement de lire les clés d'un coup d'œil."""
    import base64
    import hashlib
    import hmac
    import secrets
    salt = secrets.token_bytes(16)
    own = "" if code else secrets.token_hex(16)
    k1, k2 = _keys(code or own, salt)
    ct = _mix(k1, json.dumps(data, ensure_ascii=False).encode("utf-8"))
    b64 = lambda b: base64.b64encode(b).decode()
    d = data if isinstance(data, dict) else {}
    return {"jarvis_cadeau": 2, "source": d.get("source", ""), "de": d.get("de", ""), "sel": b64(salt), "donnees": b64(ct),
            "sceau": b64(hmac.new(k2, salt + ct, hashlib.sha256).digest()), **({"cle": own} if own else {})}


def unseal(box: dict, code: str = ""):
    """Le cadeau en clair, ou None (mauvais code, fichier abîmé)."""
    import base64
    import hashlib
    import hmac
    try:
        salt, ct, tag = (base64.b64decode(box[k]) for k in ("sel", "donnees", "sceau"))
        k1, k2 = _keys(box.get("cle") or "".join(c for c in str(code) if c.isdigit()), salt)
        if not hmac.compare_digest(tag, hmac.new(k2, salt + ct, hashlib.sha256).digest()):
            return None
        return json.loads(_mix(k1, ct).decode("utf-8"))
    except (KeyError, ValueError, TypeError):
        return None


def embed(setup: Path, data: dict, code: str = ""):
    """Colle le cadeau (chiffré) à la fin de l'installateur (Windows et Inno Setup ignorent ce qui suit le programme)."""
    raw = json.dumps(seal(data, code), ensure_ascii=False).encode("utf-8")
    if len(raw) > GIFT_MAX:
        raise ValueError("cadeau trop gros")
    with open(setup, "ab") as f:
        f.write(raw + b"%08d" % len(raw) + MAGIC)


def embedded(setup: Path) -> str:
    """Le cadeau collé à la fin d'un installateur (texte JSON), ou « » s'il n'y en a pas."""
    tail = 8 + len(MAGIC)
    try:
        with open(setup, "rb") as f:
            size = f.seek(0, os.SEEK_END)
            if size < tail:
                return ""
            f.seek(size - tail)
            end = f.read(tail)
            if end[8:] != MAGIC or not end[:8].isdigit():
                return ""
            n = int(end[:8])
            if not 0 < n <= min(GIFT_MAX, size - tail):
                return ""
            f.seek(size - tail - n)
            return f.read(n).decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def extract(setup, dest: Path = None) -> bool:
    """Pendant l'installation (`--cadeau-setup`) : sort le cadeau de l'installateur pour le 1er lancement de Jarvis."""
    text = embedded(Path(setup))
    if not text:
        return False
    dest = dest or config.APP_DIR / FILE_NAME
    config.write_text(dest, text, backup=False)  # (pas de copie : il contient des clés)
    log.info("cadeau trouvé dans l'installateur")
    return True


def _download(url: str, dest: Path, up=None):
    import requests
    part = dest.with_suffix(".part")
    with requests.get(url, stream=True, timeout=30) as r:
        r.raise_for_status()
        total, done, last = int(r.headers.get("content-length") or 0), 0, -1
        with open(part, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
                done += len(chunk)
                pct = int(done * 100 / total) if total else 0
                if up and pct != last:
                    last = pct
                    up(f"Téléchargement de l'installateur… {pct} %")
    os.replace(part, dest)


def prepare(values: dict, up=None, desktop=None, download=_download, cfg=None):
    """Crée « Jarvis-<Prénom>.exe » sur le Bureau : le seul fichier à donner. Renvoie (ok, message)."""
    import shutil
    import tempfile
    err = check(values)
    if err:
        return False, err
    data = make(values, source=str((cfg or {}).get("install_id") or ""))
    name = data["values"]["user_name"]
    dest = file_for(name, desktop)
    code = new_code() if values.get("code") is True else ""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:  # sur le Bureau seulement une fois complet
        setup = Path(tmp) / "Jarvis-Setup.exe"
        try:
            if up:
                up("Téléchargement de l'installateur…")
            download(SETUP_URL, setup, up)
        except Exception as e:
            log.warning("cadeau : installateur non téléchargé : %s", e)
            return False, f"Impossible de télécharger l'installateur ({e}). Vérifie internet et réessaie."
        try:
            embed(setup, data, code)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(setup, dest)
            if embedded(dest) != embedded(setup) or not embedded(dest):
                raise OSError("fichier incomplet")
        except (OSError, ValueError) as e:
            log.warning("cadeau : fichier non créé : %s", e)
            return False, f"Impossible de créer « {dest.name} » sur le Bureau ({e}). Ferme-le s'il est ouvert et réessaie."
    log.info("cadeau préparé pour %s (%d réglages)", name, len(data["values"]))
    if os.name == "nt" and desktop is None:
        try:
            import subprocess
            subprocess.Popen(f'explorer /select,"{dest}"')  # montre le fichier dans son dossier
        except OSError:
            pass
    return True, (f"Cadeau prêt sur le Bureau : « {dest.name} ». C'est le SEUL fichier à donner : un double-clic sur "
                  + (f"son PC, il tape le code {code[:4]} {code[4:]}, et tout est réglé. Note ce code et donne-le-lui À PART (pas dans le "
                     f"même message) : sans lui, le fichier est illisible. Ensuite, avec lui, " if code else
                     f"son PC et tout est réglé. Il contient ses clés : donne-le seulement à {name}. Ensuite, avec lui, ") +
                  f"dans les Réglages : « Apprendre ma voix »"
                  + (" et « Relier mon téléphone »." if data["values"].get("discord_token") else "."))


# ---------- chez le proche : premier lancement ----------
def _removable_roots():
    if os.name != "nt":
        return []
    import ctypes
    import string
    mask, out = ctypes.windll.kernel32.GetLogicalDrives(), []
    for i, letter in enumerate(string.ascii_uppercase):
        root = f"{letter}:\\"
        if mask >> i & 1 and ctypes.windll.kernel32.GetDriveTypeW(root) == 2:  # DRIVE_REMOVABLE (clé USB)
            out.append(Path(root))
    return out


class _InZip:
    """Un cadeau.jarvis resté DANS un zip (WeTransfer, mail…) : setup lancé depuis le zip sans le dézipper."""
    def __init__(self, zip_path: Path, member: str):
        self.zip_path, self.member = Path(zip_path), member

    def exists(self):
        return self.zip_path.exists()

    def read_text(self, encoding="utf-8"):
        import zipfile
        with zipfile.ZipFile(self.zip_path) as z:
            return z.read(self.member).decode(encoding)

    def unlink(self):  # on ne réécrit pas le zip de la personne (dit dans le journal)
        log.info("cadeau lu dans %s : pense à effacer ce zip (il contient les clés)", self.zip_path.name)

    def __eq__(self, other):
        return isinstance(other, _InZip) and (self.zip_path, self.member) == (other.zip_path, other.member)

    def __hash__(self):
        return hash((self.zip_path, self.member))


class _InSetup:
    """Un cadeau DANS un installateur « Jarvis-<Prénom>.exe » (secours si l'installation n'a pas pu l'en sortir)."""
    def __init__(self, path: Path):
        self.path = Path(path)

    def exists(self):
        return self.path.exists()

    def read_text(self, encoding="utf-8"):
        return embedded(self.path)

    def unlink(self):  # l'installateur reste : il peut resservir (réinstallation), dit dans le journal
        log.info("cadeau lu dans %s : ce fichier contient les clés, ne pas le partager", self.path.name)

    def __eq__(self, other):
        return isinstance(other, _InSetup) and self.path == other.path

    def __hash__(self):
        return hash(("setup", self.path))


SKIP_DIRS = {"node_modules", "$recycle.bin", "appdata", "windows", "program files", "program files (x86)"}
MAX_DIRS = 4000  # recherche rapide : on s'arrête là
ZIP_MAX = 600 * 1024 * 1024  # un zip de cadeau fait ~95 Mo (l'installateur) : rien de plus gros n'est ouvert
ZIP_DAYS = 60


def _walk(root: Path, depth: int, budget: list):
    """Dossiers sous root jusqu'à `depth` niveaux (cachés et système ignorés), au plus MAX_DIRS en tout."""
    stack = [(root, 0)]
    while stack and budget[0] > 0:
        d, lvl = stack.pop()
        budget[0] -= 1
        yield d
        if lvl >= depth:
            continue
        try:
            subs = [x for x in d.iterdir() if x.is_dir() and not x.name.startswith((".", "$"))
                    and x.name.lower() not in SKIP_DIRS]
        except OSError:
            continue
        stack.extend((x, lvl + 1) for x in subs)


def _zip_members(zip_path: Path):
    import time
    import zipfile
    try:
        st = zip_path.stat()
        if st.st_size > ZIP_MAX or time.time() - st.st_mtime > ZIP_DAYS * 86400:
            return []
        with zipfile.ZipFile(zip_path) as z:  # lit seulement la table des fichiers, pas tout le zip
            return [n for n in z.namelist() if n.replace("\\", "/").rsplit("/", 1)[-1].lower() == FILE_NAME]
    except (OSError, zipfile.BadZipFile, ValueError):
        return []


def candidates(fresh: bool, places=None):
    """Où chercher un cadeau : la copie faite par l'installateur ; sur un Jarvis tout neuf, aussi la clé USB, le Bureau,
    les Téléchargements et les Documents (sous-dossiers compris, ex. « wetransfer_… » dézippé), les installateurs
    « Jarvis-<Prénom>.exe » et les zips récents
    qui contiennent un cadeau.jarvis (setup lancé directement depuis le zip)."""
    yield config.APP_DIR / FILE_NAME
    if not fresh:
        return
    if places is None:
        places = _removable_roots() + [Path(config.known_folder(n)) for n in ("Desktop", "Downloads", "Documents")]
    budget, seen, zips = [MAX_DIRS], set(), []
    for root in places:
        for d in _walk(Path(root), 3, budget):
            try:
                files = list(d.iterdir())
            except OSError:
                continue
            for f in files:
                low = f.name.lower()
                if low == FILE_NAME and f not in seen:
                    seen.add(f)
                    yield f
                elif low.endswith(".exe") and "jarvis" in low and embedded(f):
                    yield _InSetup(f)
                elif low.endswith(".zip"):
                    zips.append(f)
    for z in sorted(zips, key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True):
        for m in _zip_members(z):
            yield _InZip(z, m)


def _read(path: Path, own=""):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # illisible, zip abîmé ou protégé : on passe au suivant
        return None
    if isinstance(data, dict) and data.get("jarvis_cadeau") == 2 and data.get("donnees"):
        if data.get("source") and data["source"] == own or not data.get("cle"):
            return data  # préparé ici, ou protégé par un code : ouvert plus loin
        data = unseal(data)
    if not isinstance(data, dict) or data.get("jarvis_cadeau") != 1 or not isinstance(data.get("values"), dict):
        return None
    return data


def _open_sealed(box: dict, cfg: dict, ask, path) -> dict | None:
    """Demande le code (5 essais). « Passer » : on ne le redemande pas à chaque démarrage, seulement si le fichier est réinstallé."""
    try:
        mark = f"{box.get('sel')}:{int(path.stat().st_mtime)}"
    except (OSError, AttributeError):
        mark = str(box.get("sel"))
    if not ask or cfg.get("cadeau_passe") == mark:
        return None
    error = ""
    for _ in range(5):
        code = ask(box.get("de") or "", error)
        if not code:
            break
        data = unseal(box, code)
        if data and isinstance(data.get("values"), dict):
            return data
        error = "Ce n'est pas le bon code."
    cfg["cadeau_passe"] = mark
    return None


def apply(cfg: dict, paths=None, save=None, ask=None):
    """Lit le cadeau s'il y en a un, règle Jarvis (clés chiffrées par config.save) et efface le fichier.
    `ask(de, erreur)` -> code tapé (« » = passer) si le cadeau est protégé. Renvoie {"name", "message", "de"} ou None. Jamais le cadeau préparé sur CE PC (même install_id)."""
    fresh, asked = not config.has_brain(cfg), set()
    for path in (paths if paths is not None else candidates(fresh)):
        if not path.exists():
            continue
        data = _read(path, cfg.get("install_id"))
        if not data:
            continue
        if data.get("source") and data["source"] == cfg.get("install_id"):
            if path == config.APP_DIR / FILE_NAME:  # installateur essayé sur le PC qui l'a préparé : copie inutile
                try:
                    path.unlink()
                except OSError:
                    pass
            continue  # celui qui a préparé le cadeau relance son propre Jarvis : on n'y touche pas
        sel = ""
        if data.get("jarvis_cadeau") == 2:
            sel = str(data.get("sel"))
            if sel in asked:
                continue  # le même cadeau, trouvé à deux endroits : le code n'est demandé qu'une fois
            asked.add(sel)
            if sel == cfg.get("cadeau_sel") and not fresh:  # déjà ouvert ici : réinstallation avec le même fichier
                if path == config.APP_DIR / FILE_NAME:
                    path.unlink(missing_ok=True)
                continue
            before = cfg.get("cadeau_passe")
            data = _open_sealed(data, cfg, ask, path)
            if not data:
                if cfg.get("cadeau_passe") != before:
                    (save or config.save)(cfg)  # « plus tard » : pas redemandé à chaque démarrage
                continue
        if data.get("id") and data["id"] == cfg.get("cadeau_id") and not fresh:
            # déjà ouvert ici (réinstallation avec le même fichier) : les réglages changés depuis sont gardés
            if path == config.APP_DIR / FILE_NAME:
                try:
                    path.unlink()
                except OSError:
                    pass
            continue
        vals = _clean(data["values"])
        cfg.update(vals)
        if data.get("id"):
            cfg["cadeau_id"] = str(data["id"])[:64]
        if sel:
            cfg["cadeau_sel"] = sel
        (save or config.save)(cfg)
        for p in {path, config.APP_DIR / FILE_NAME}:
            try:
                p.unlink()
            except OSError:
                pass
        log.info("cadeau ouvert : %d réglages appliqués", len(vals))
        return {"name": vals.get("user_name") or cfg.get("user_name", ""), "message": data.get("message", ""),
                "de": data.get("de", "")}
    return None


def greeting(gift: dict) -> str:
    text = f"Joyeux Noël, {gift['name']} !"
    if gift.get("message"):
        text += " " + gift["message"]
    if gift.get("de"):
        text += f" De la part de {gift['de']}."
    return text + " Je suis Jarvis, à ton service. Dis « " + "{wake}" + " » quand tu as besoin de moi."


# ---------- mode cadeau des Réglages : brouillon gardé sur CE PC (clés chiffrées) ----------
def _draft_path() -> Path:
    return config.APP_DIR / DRAFT_FILE


def load_draft(cfg=None) -> dict:
    """Le cadeau en cours : {"values", "message", "de", "saved"}. Sans brouillon : les réglages conseillés."""
    me = str((cfg or {}).get("user_name") or "").strip()
    draft = {"values": dict(RECOMMENDED), "message": "", "de": "" if me in ("", "Monsieur") else me, "saved": False}
    try:
        data = json.loads(_draft_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return draft
    if not isinstance(data, dict) or not isinstance(data.get("values"), dict):
        return draft
    vals = dict(data["values"])
    for k in config.SECRETS:
        if isinstance(vals.get(k), str) and vals[k]:
            try:
                vals[k] = config._unprotect(vals[k])
            except Exception:  # brouillon d'un autre compte / PC : illisible
                vals[k] = ""
    draft["values"].update(_clean(vals))
    draft["message"] = str(data.get("message") or "")[:400]
    draft["de"] = str(data.get("de") or "")[:40]
    draft["saved"] = True
    return draft


def save_draft(values: dict, message: str = "", de: str = ""):
    vals = _clean(values)
    if os.name == "nt":
        for k in config.SECRETS:
            if vals.get(k):
                vals[k] = config._protect(vals[k])
    data = {"jarvis_brouillon": 1, "values": vals, "message": str(message or "")[:400], "de": str(de or "")[:40]}
    config.write_json(_draft_path(), data)


def forget_draft():
    try:
        _draft_path().unlink()
    except OSError:
        pass


def from_page(v: dict) -> dict:
    """Valeurs de la page Réglages (mode cadeau) -> réglages du cadeau (jamais le micro de ce PC)."""
    from . import reglages
    new = reglages.parse_values(v)
    new["user_name"] = str(v.get("user_name") or "").strip()  # pas de « Monsieur » : son prénom est obligatoire
    new.pop("input_device", None)
    return _clean(new)


def gift_state(cfg=None) -> dict:
    """Ce que la page Réglages affiche en mode cadeau : le brouillon, et rien de ce PC (micro, voix apprise, Discord)."""
    from . import reglages
    d = load_draft(cfg)
    tmp = dict(config.DEFAULTS)
    for k in ("allowed_folders", "install_id"):
        tmp.pop(k, None)
    tmp.update(d["values"])
    tmp["user_name"] = d["values"].get("user_name", "")  # pas le « Monsieur » par défaut : son prénom à lui
    st = reglages.state(tmp)
    st["values"]["input_device"] = None
    st.update(mics=[], voice_learned=False, stt_ready=False, ollama_ready=False, first_run=False,
              discord={"msg": "Sur son PC, il reliera son téléphone avec un code (Réglages › Téléphone).", "tone": "info"},
              gift={"message": d["message"], "de": d["de"], "saved": d["saved"]})
    return st


def draft_summary(cfg=None) -> str:
    """Une ligne pour la carte « Préparer un cadeau » (onglet PC)."""
    if not _draft_path().exists():
        return ""
    d = load_draft(cfg)
    name = d["values"].get("user_name") or "un proche"
    return f"Brouillon en cours : le Jarvis de {name}."


def _register():
    from . import reglages, webui

    def _real_cfg():
        return reglages.ctx.cfg if reglages.ctx.cfg is not None else config.load()

    @webui.route("cadeau/state")
    def _r_state(body):
        reglages.ctx.discord_app = None  # jamais le bot de celui qui offre pour « Inviter le bot »
        return gift_state(_real_cfg())

    @webui.route("cadeau/resume")
    def _r_resume(body):
        return {"msg": draft_summary(_real_cfg())}

    @webui.route("cadeau/sauver")
    def _r_sauver(body):
        save_draft(from_page(body.get("values") or {}), body.get("message", ""), body.get("de", ""))
        log.info("cadeau : brouillon enregistré")
        return {"ok": True, "msg": "Brouillon enregistré ✓ (chiffré sur ce PC)."}

    @webui.route("cadeau/effacer")
    def _r_effacer(body):
        forget_draft()
        reglages.ctx.discord_app = None
        return {"ok": True}

    @webui.route("cadeau/quitter")
    def _r_quitter(body):
        reglages.ctx.discord_app = None
        return {"ok": True}

    @webui.route("cadeau/preparer")
    def _r_preparer(body):
        vals = from_page(body.get("values") or {})
        save_draft(vals, body.get("message", ""), body.get("de", ""))  # rien n'est perdu, même si c'est incomplet
        v = dict(vals, message=body.get("message", ""), de=body.get("de", ""), code=body.get("code") is not False)
        err = check(v)
        if err:
            return {"ok": False, "msg": err}
        cfg = _real_cfg()
        if not cfg.get("install_id"):  # marque « préparé ici » : ce PC n'ouvrira jamais son propre cadeau
            from .feedback import _install_id
            _install_id(cfg)
            config.save(cfg)
        return {"job": webui.job(lambda up: prepare(v, up, cfg=cfg))}


try:
    _register()
except Exception:  # tests sans serveur local
    pass
