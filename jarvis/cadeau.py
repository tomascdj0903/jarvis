"""Cadeau : un Jarvis prêt à l'emploi pour un proche (Réglages › PC › Outils › « Préparer un cadeau »).

Sur le PC de celui qui offre : un dossier « Jarvis-<Prénom> » sur le Bureau, avec l'installateur, le fichier
`cadeau.jarvis` (réglages + clés DU PROCHE, en clair le temps du trajet sur la clé USB) et un mode d'emploi.
Chez le proche : l'installateur recopie `cadeau.jarvis` dans %APPDATA%\\Jarvis, Jarvis le lit au premier lancement,
chiffre aussitôt les clés (DPAPI, comme d'habitude) et efface le fichier. Rien ne passe par GitHub ni par Claude.
"""
import json
import logging
import os
from pathlib import Path

from . import config

log = logging.getLogger("jarvis")

FILE_NAME = "cadeau.jarvis"
SETUP_URL = "https://github.com/tomascdj0903/jarvis/releases/latest/download/Jarvis-Setup.exe"
# ce qu'un cadeau peut régler (rien d'autre n'est accepté à l'ouverture)
FIELDS = ("user_name", "wake_word", "voice", "personality", "address", "home_city",
          "groq_api_key", "gemini_api_key", "openrouter_api_key")
KEYS = ("groq_api_key", "gemini_api_key", "openrouter_api_key")
LISEZ_MOI = """Jarvis — cadeau pour {name}
=============================

1. Copie ce dossier sur une clé USB (en passant par une clé, Windows n'affiche pas d'avertissement).
2. Sur le PC de {name}, branche la clé et double-clique sur « Jarvis-Setup.exe ».
3. Jarvis se lance tout seul, déjà réglé : il n'y a rien à remplir.

Le fichier « cadeau.jarvis » contient les clés de {name} : il est effacé tout seul après l'installation.
Pense à l'effacer aussi de la clé USB et de ce PC une fois le cadeau donné.
"""


def _clean(values: dict) -> dict:
    out = {}
    for k in FIELDS:
        v = values.get(k)
        if isinstance(v, str) and v.strip():
            out[k] = v.strip()
    return out


def make(values: dict, source: str = "") -> dict:
    """Contenu du fichier cadeau (vérifié) : réglages, message de Noël, qui l'offre."""
    return {"jarvis_cadeau": 1, "values": _clean(values), "message": str(values.get("message") or "").strip()[:400],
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


def folder_for(name: str, desktop=None) -> Path:
    safe = "".join(c for c in name if c.isalnum() or c in " -_").strip() or "Jarvis"
    return Path(desktop or config.known_folder("Desktop")) / f"Jarvis-{safe}".replace(" ", "-")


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
    """Crée le dossier cadeau sur le Bureau. Renvoie (ok, message)."""
    err = check(values)
    if err:
        return False, err
    data = make(values, source=str((cfg or {}).get("install_id") or ""))
    name = data["values"]["user_name"]
    dest = folder_for(name, desktop)
    dest.mkdir(parents=True, exist_ok=True)
    setup = dest / "Jarvis-Setup.exe"
    try:
        if up:
            up("Téléchargement de l'installateur…")
        download(SETUP_URL, setup, up)
    except Exception as e:
        log.warning("cadeau : installateur non téléchargé : %s", e)
        return False, f"Impossible de télécharger l'installateur ({e}). Vérifie internet et réessaie."
    (dest / FILE_NAME).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    (dest / "LISEZ-MOI.txt").write_text(LISEZ_MOI.format(name=name), encoding="utf-8")
    log.info("cadeau préparé pour %s (%d réglages)", name, len(data["values"]))
    if os.name == "nt":
        try:
            os.startfile(str(dest))  # noqa: S606 (Windows)
        except OSError:
            pass
    return True, f"Cadeau prêt sur le Bureau, dans « {dest.name} ». Copie ce dossier sur une clé USB."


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


def candidates(fresh: bool):
    """Où chercher un cadeau : la copie faite par l'installateur ; sur un Jarvis tout neuf, aussi la clé USB,
    le Bureau et les Téléchargements (dossier « Jarvis-… » compris)."""
    yield config.APP_DIR / FILE_NAME
    if not fresh:
        return
    places = _removable_roots() + [Path(config.known_folder("Desktop")), Path(config.known_folder("Downloads"))]
    for p in places:
        yield p / FILE_NAME
        try:
            for sub in p.iterdir():
                if sub.is_dir() and sub.name.lower().startswith(("jarvis-", "cadeau")):
                    yield sub / FILE_NAME
        except OSError:
            continue


def _read(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("jarvis_cadeau") != 1 or not isinstance(data.get("values"), dict):
        return None
    return data


def apply(cfg: dict, paths=None, save=None):
    """Lit le cadeau s'il y en a un, règle Jarvis (clés chiffrées par config.save) et efface le fichier.
    Renvoie {"name", "message", "de"} ou None. Jamais le cadeau préparé sur CE PC (même install_id)."""
    fresh = not config.has_brain(cfg)
    for path in (paths if paths is not None else candidates(fresh)):
        if not path.exists():
            continue
        data = _read(path)
        if not data:
            continue
        if data.get("source") and data["source"] == cfg.get("install_id"):
            if path == config.APP_DIR / FILE_NAME:  # installateur essayé sur le PC qui l'a préparé : copie inutile
                try:
                    path.unlink()
                except OSError:
                    pass
            continue  # celui qui a préparé le cadeau relance son propre Jarvis : on n'y touche pas
        vals = _clean(data["values"])
        cfg.update(vals)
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


def _register():
    from . import reglages, webui

    @webui.route("cadeau/preparer")
    def _r_preparer(body):
        v = body.get("values") or {}
        err = check(v)
        if err:
            return {"ok": False, "msg": err}

        cfg = reglages.ctx.cfg if reglages.ctx.cfg is not None else config.load()
        if not cfg.get("install_id"):  # marque « préparé ici » : ce PC n'ouvrira jamais son propre cadeau
            from .feedback import _install_id
            _install_id(cfg)
            config.save(cfg)
        return {"job": webui.job(lambda up: prepare(v, up, cfg=cfg))}


try:
    _register()
except Exception:  # tests sans serveur local
    pass
