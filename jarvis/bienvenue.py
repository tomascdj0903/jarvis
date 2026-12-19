"""Premier lancement guidé en verre (même 5 étapes que guide.py, qui reste en secours si aucune fenêtre web ne s'ouvre).

La page web/bienvenue.html appelle les routes « bienvenue/* » ; le vu-mètre, l'essai de la voix et « apprendre ma voix »
réutilisent ceux des Réglages (routes « reglages/mic », « reglages/level », « reglages/action »)."""
import logging
import threading

from . import config, reglages, webui
from .reglages import EXEMPLES, STEPS, VOICES, check_key

log = logging.getLogger("jarvis")


class _Ctx:
    cfg = None
    on_done = None
    window = None
    finished = False


ctx = _Ctx()


def values(cfg, body):
    """Ce que le guide enregistre (mêmes règles que guide.Guide.values). Clé vide = on garde celle déjà là."""
    key = str(body.get("groq_api_key") or "").strip() or str(cfg.get("groq_api_key") or "")
    gem = str(body.get("gemini_api_key") or "").strip() or str(cfg.get("gemini_api_key") or "")
    dev = body.get("input_device")
    voice = str(body.get("voice") or "")
    return {"user_name": str(body.get("user_name") or "").strip() or "Monsieur", "groq_api_key": key,
            "gemini_api_key": gem, "ollama_ready": bool(body.get("ollama_ready") or cfg.get("ollama_ready")),
            "input_device": None if dev in (None, "", -1, "-1") else int(dev),
            "wake_word": str(body.get("wake_word") or "").strip() or "Hey Jarvis",
            "voice": voice if voice in [v for v, _ in VOICES] else VOICES[0][0]}


@webui.route("bienvenue/state")
def _state(body):
    from . import wake
    cfg = ctx.cfg
    if cfg is None:
        return {"error": "fermé"}
    dev = cfg.get("input_device")
    reglages.start_meter(dev)
    try:
        mics = [{"i": i, "n": n} for i, n in reglages.list_mics()]
    except Exception:  # pas de pilote audio
        mics = []
    return {"steps": STEPS, "exemples": EXEMPLES, "voices": [{"v": v, "n": n} for v, n in VOICES],
            "wakes": wake.CHOICES, "mics": mics,
            "values": {"user_name": cfg.get("user_name") or "", "key_set": bool(cfg.get("groq_api_key")),
                       "input_device": dev, "wake_word": cfg.get("wake_word") or "Hey Jarvis",
                       "voice": cfg.get("voice") or VOICES[0][0]}}


@webui.route("bienvenue/key")
def _key(body):
    key = str(body.get("key") or "")

    def run(up):
        ok, msg, reachable = check_key(key)
        return ok, {"msg": msg, "reachable": reachable}
    return {"job": webui.job(run)}


def try_wake(cfg, name, dev, up, seconds=8):
    """Écoute quelques secondes avec le vrai détecteur : (entendu, message)."""
    import sounddevice as sd
    from . import wake
    name = (name or "").strip() or "Hey Jarvis"
    up(f"Préparation de « {name} »…")
    if not wake.builtin(name):
        ok, m = wake.check(cfg, name)
        if not ok:
            return False, "✗ " + m.lstrip("✗ ")
    det = wake.Detector(dict(cfg, wake_word=name))
    if det.name != name and not wake.builtin(name):
        return False, "✗ " + str(getattr(det, "error", "mot impossible"))
    reglages.stop_meter()
    try:
        up(f"● Dites « {name} » maintenant…")
        thr = cfg.get("wake_threshold", 0.35)
        with sd.InputStream(device=dev, samplerate=16000, channels=1, dtype="int16", blocksize=1280) as st:
            for _ in range(int(seconds * 12.5)):
                data, _ = st.read(1280)
                if det.feed(data[:, 0]) >= thr:
                    return True, f"✓ « {name} » bien entendu !"
        return False, "Pas entendu. Rapprochez-vous du micro et réessayez, ou gardez « Hey Jarvis »."
    finally:
        reglages.start_meter(dev)


@webui.route("bienvenue/wake")
def _wake(body):
    cfg = ctx.cfg or {}
    dev = body.get("input_device")
    dev = None if dev in (None, "", -1, "-1") else int(dev)
    return {"job": webui.job(lambda up: try_wake(cfg, body.get("wake_word"), dev, up))}


def _finish(saved):
    if ctx.finished:
        return
    ctx.finished = True
    reglages.stop_meter()
    reglages.ctx.cfg = None
    w, cb = ctx.window, ctx.on_done
    if w:
        w.close()
    if cb:
        cb(saved)


@webui.route("bienvenue/finish")
def _finish_route(body):
    cfg = ctx.cfg
    if cfg is None:
        return {"ok": False}
    v = values(cfg, body.get("values") or {})
    if not config.has_brain(v):
        return {"ok": False, "msg": "Il faut au moins un cerveau (étape 2) : Groq, Gemini ou Ollama."}
    cfg.update(v)
    config.save(cfg)
    if not v["groq_api_key"]:  # sans Groq : la transcription sur ce PC (Whisper, ~75 Mo) se télécharge tout de suite
        def dl():
            try:
                from . import stt_local
                if not stt_local.ready():
                    stt_local.download()
                    log.info("transcription locale téléchargée (pas de clé Groq)")
            except Exception:
                log.exception("téléchargement de la transcription locale")
        threading.Thread(target=dl, daemon=True).start()
    done = body.get("done") or {}
    log.info("premier lancement guidé terminé (%s)", ", ".join(k for k, x in done.items() if x) or "rien d'essayé")
    threading.Timer(0.5, _finish, args=(True,)).start()
    return {"ok": True}


@webui.route("bienvenue/cancel")
def _cancel(body):
    _finish(False)
    return {"ok": True}


def open_window(cfg, on_done=None, on_fail=None):
    """Ouvre le guide en verre. on_done(True/False) une seule fois ; on_fail : pas de fenêtre web (garder guide.Guide)."""
    ctx.cfg, ctx.on_done, ctx.finished = cfg, on_done, False
    reglages.ctx.cfg = cfg  # les boutons « Écouter » / « Apprendre ma voix » passent par les actions des Réglages

    def failed():
        ctx.finished = True
        reglages.stop_meter()
        reglages.ctx.cfg = None
        if on_fail:
            on_fail()
    ctx.window = webui.open_window("bienvenue", "J.A.R.V.I.S. — Bienvenue", 600, 720,
                                   on_close=lambda: _finish(False), on_fail=failed)
    return ctx.window
