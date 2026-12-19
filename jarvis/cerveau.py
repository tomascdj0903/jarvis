"""Les 3 « cerveaux » de Jarvis et leurs guides pas à pas (premier lancement et Réglages › IA).

- Groq : clé gratuite gsk_…, très rapide, comprend aussi la voix.
- Gemini : clé gratuite Google AIza… / AQ.…, cherche sur internet, comprend aussi la voix.
- Ollama : IA installée SUR CE PC, sans clé ni internet. Jarvis vérifie l'installation, la lance et télécharge
  lui-même un modèle adapté à la mémoire du PC (/api/pull, avec l'avancement).
Au moins un des trois suffit pour démarrer (config.has_brain).
"""
import json
import logging
import os
import subprocess
import time
from pathlib import Path

import requests

log = logging.getLogger("jarvis")

GUIDES = {
    "groq": {
        "name": "Groq", "badge": "Recommandé", "key": "groq_api_key", "prefix": "gsk_",
        "url": "https://console.groq.com/keys",
        "why": "Le plus rapide. Gratuit, il comprend aussi votre voix.",
        "steps": ["Cliquez sur « Ouvrir le site » : la page des clés Groq s'ouvre.",
                  "Connectez-vous avec Google (ou votre e-mail) : c'est gratuit, sans carte bancaire.",
                  "Cliquez sur « Create API Key », donnez-lui un nom (par exemple « Jarvis »), puis « Submit ».",
                  "Cliquez sur « Copy » à côté de la clé (elle commence par gsk_). Elle n'est montrée qu'une fois.",
                  "Collez-la ci-dessous et cliquez sur « Vérifier »."],
    },
    "gemini": {
        "name": "Gemini", "badge": "Google", "key": "gemini_api_key", "prefix": "AIza",
        "url": "https://aistudio.google.com/apikey",
        "why": "Gratuit avec un compte Google. Cherche sur internet et comprend aussi votre voix.",
        "steps": ["Cliquez sur « Ouvrir le site » : Google AI Studio s'ouvre.",
                  "Connectez-vous avec votre compte Google, acceptez les conditions si on vous le demande.",
                  "Cliquez sur « Create API key » (ou « Créer une clé API »), puis choisissez un projet ou "
                  "« Create API key in new project ».",
                  "Copiez la clé (elle commence par AIza ou AQ.).",
                  "Collez-la ci-dessous et cliquez sur « Vérifier ». Astuce : une 2e clé (autre compte Google), "
                  "séparée par une virgule, double le quota gratuit."],
    },
    "ollama": {
        "name": "Ollama", "badge": "Sur ce PC", "key": None, "prefix": "",
        "url": "https://ollama.com/download/windows",
        "why": "L'IA tourne sur votre PC : sans clé, sans internet, rien ne sort. Plus lent sans carte graphique.",
        "steps": ["Cliquez sur « Vérifier » : Jarvis regarde si Ollama est déjà installé.",
                  "S'il manque, cliquez sur « Télécharger Ollama », lancez le fichier OllamaSetup.exe et suivez "
                  "l'installation (Suivant, Installer).",
                  "Revenez ici et cliquez de nouveau sur « Vérifier ».",
                  "Cliquez sur « Installer le modèle » : Jarvis télécharge lui-même une IA adaptée à votre PC "
                  "(1 à 5 Go, une seule fois)."],
    },
}

# modèle conseillé selon la mémoire du PC (tous savent appeler les outils de Jarvis)
MODELS = [(6, "qwen2.5:1.5b", "1 Go"), (12, "qwen2.5:3b", "2 Go"), (999, "qwen2.5:7b", "4,7 Go")]


def guides():
    return [dict(g, id=k) for k, g in GUIDES.items()]


def ram_gb() -> float:
    try:
        import ctypes

        class M(ctypes.Structure):
            _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                        ("avail", ctypes.c_ulonglong), ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong),
                        ("c", ctypes.c_ulonglong), ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong)]
        m = M()
        m.l = ctypes.sizeof(M)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.total / 2 ** 30
    except Exception:
        try:
            return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30
        except Exception:
            return 8.0


def recommended(ram=None):
    ram = ram_gb() if ram is None else ram
    return next((name, size) for limit, name, size in MODELS if ram < limit)


def base(cfg) -> str:
    return (cfg.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/")


def exe() -> Path | None:
    for p in (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
              Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Ollama" / "ollama.exe"):
        if p.exists():
            return p
    return None


def models(cfg) -> list | None:
    """Modèles installés, ou None si Ollama ne répond pas."""
    try:
        r = requests.get(base(cfg) + "/api/tags", timeout=2)
        return [m["name"] for m in r.json().get("models", []) if "embed" not in m.get("name", "")]
    except Exception:
        return None


def start(cfg, wait=20) -> bool:
    """Lance Ollama s'il est installé mais arrêté (sans fenêtre). True s'il répond."""
    if models(cfg) is not None:
        return True
    p = exe()
    if not p:
        return False
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen([str(p), "serve"], creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    for _ in range(wait * 2):
        if models(cfg) is not None:
            return True
        time.sleep(0.5)
    return False


def status(cfg, up=lambda m: None):
    """(ok, {msg, installed, running, models, model, size}) pour le bouton « Vérifier » du guide Ollama."""
    up("Je regarde si Ollama est là…")
    have = models(cfg)
    if have is None and exe():
        up("Ollama est installé, je le lance…")
        start(cfg)
        have = models(cfg)
    want, size = recommended()
    info = {"installed": have is not None or bool(exe()), "running": have is not None, "models": have or [],
            "model": want, "size": size}
    if have is None:
        info["msg"] = ("Ollama est installé mais ne démarre pas : redémarrez le PC puis réessayez." if info["installed"]
                       else "Ollama n'est pas encore installé : cliquez sur « Télécharger Ollama ».")
        return False, info
    if have:
        info["msg"] = f"✓ Ollama prêt avec {have[0]}." + ("" if len(have) == 1 else f" (+{len(have) - 1} autre(s))")
        return True, info
    info["msg"] = f"Ollama est prêt. Il manque une IA : cliquez sur « Installer le modèle » ({want}, {size})."
    return False, info


def pull(cfg, model=None, up=lambda m: None):
    """Télécharge un modèle par Ollama lui-même, avec l'avancement en %. (ok, message)."""
    model = model or recommended()[0]
    if not start(cfg):
        return False, "Ollama ne répond pas : installez-le d'abord (bouton « Télécharger Ollama »)."
    up(f"Téléchargement de {model}…")
    try:
        with requests.post(base(cfg) + "/api/pull", json={"model": model, "stream": True}, stream=True,
                           timeout=(10, 600)) as r:
            if r.status_code >= 400:
                return False, f"Ollama refuse ({r.status_code}) : {r.text[:120]}"
            last = 0.0
            for line in r.iter_lines():
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get("error"):
                    return False, f"Erreur d'Ollama : {ev['error'][:150]}"
                if ev.get("total") and ev.get("completed") and time.time() - last > 0.4:
                    last = time.time()
                    pct = 100 * ev["completed"] / ev["total"]
                    up(f"Téléchargement de {model} : {pct:.0f} % ({ev['completed'] / 2 ** 30:.1f} / "
                       f"{ev['total'] / 2 ** 30:.1f} Go)")
                elif ev.get("status") and not ev.get("total"):
                    up({"verifying sha256 digest": "Vérification…", "writing manifest": "Presque fini…",
                        "success": "Terminé."}.get(ev["status"], f"{model} : {ev['status']}"))
    except requests.RequestException as e:
        return False, f"Téléchargement coupé ({e.__class__.__name__}) : cliquez de nouveau, il reprendra où il en était."
    if model not in (models(cfg) or []) and not any(m.startswith(model) for m in models(cfg) or []):
        return False, "Le modèle n'apparaît pas dans Ollama : réessayez."
    cfg["ollama_model"] = model
    log.info("Ollama : modèle %s installé par le guide", model)
    return True, f"✓ {model} installé. Jarvis peut réfléchir sur ce PC, sans internet."


def check_gemini(key):
    from . import gemini
    from .brain import TOOLS
    return gemini.check(key, TOOLS)


# ---- routes de la page (premier lancement ET Réglages › IA) ----
def _cfg():
    from . import bienvenue, config, reglages
    return reglages.ctx.cfg if reglages.ctx.cfg is not None else bienvenue.ctx.cfg if bienvenue.ctx.cfg is not None \
        else config.load()


def _ollama_ok(cfg, have):
    """Ollama prêt avec un modèle : Jarvis peut démarrer sans aucune clé."""
    from . import config
    cfg["ollama_ready"] = True
    if have and not cfg.get("ollama_model"):
        cfg["ollama_model"] = have[0]
    try:
        disk = config.load()
        disk.update(ollama_ready=True, ollama_model=cfg.get("ollama_model", ""))
        config.save(disk)
    except Exception:
        log.exception("enregistrement d'Ollama")


def _register():
    from . import webui
    from .reglages import check_key

    @webui.route("cerveau/guides")
    def _guides(body):
        name, size = recommended()
        cfg = _cfg()
        return {"guides": guides(), "model": name, "size": size, "ram": round(ram_gb()),
                "set": {"groq": bool(cfg.get("groq_api_key")), "gemini": bool(cfg.get("gemini_api_key")),
                        "ollama": bool(cfg.get("ollama_ready"))}}

    @webui.route("cerveau/check")
    def _check(body):
        which, key = str(body.get("id") or ""), str(body.get("key") or "").strip()

        def run(up):
            if which == "gemini":
                ok, msg = check_gemini(key)
                return ok, {"msg": msg, "reachable": True}
            ok, msg, reachable = check_key(key)
            return ok, {"msg": msg, "reachable": reachable}
        return {"job": webui.job(run)}

    @webui.route("cerveau/ollama")
    def _ollama(body):
        cfg = _cfg()

        def run(up):
            if body.get("action") == "pull":
                ok, msg = pull(cfg, body.get("model") or None, up)
                if ok:
                    _ollama_ok(cfg, models(cfg))
                return ok, {"msg": msg, "ready": ok}
            ok, info = status(cfg, up)
            if ok:
                _ollama_ok(cfg, info["models"])
            return ok, dict(info, ready=ok)
        return {"job": webui.job(run)}


_register()
