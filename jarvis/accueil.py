"""Accueil au tout premier lancement (demande de Tomas, Noël 2026) : fenêtre en verre animée.

1. Démarrage façon film : l'orbe s'allume, « J.A.R.V.I.S. » s'écrit, les systèmes s'allument un par un
   (cerveau, voix, mot de réveil…) puis « SYSTÈMES EN LIGNE ». Jarvis le dit à voix haute en même temps.
2. Avec un cadeau : « Joyeux Noël, <prénom> ! », le message et qui l'offre.
3. Tout ce qu'il peut demander (`capacites.DOMAINES`), chaque phrase avec « Essayer » qui la fait pour de vrai.
Seulement pour un Jarvis tout neuf (ou ouvert depuis un cadeau) : jamais pour ceux qui mettent à jour.
"""
from . import capacites, webui
from .util import adapt_address


class _Ctx:
    window = None
    cfg = None
    gift = None
    on_try = None  # fonction(phrase) : comme si la phrase avait été écrite à Jarvis


ctx = _Ctx()

VOICE_NAMES = {"fr-FR-HenriNeural": "Henri", "fr-FR-RemyMultilingualNeural": "Rémy", "fr-FR-DeniseNeural": "Denise",
               "fr-FR-VivienneMultilingualNeural": "Vivienne", "en-GB-RyanNeural": "Ryan"}


def brain_name(cfg) -> str:
    if (cfg.get("groq_api_key") or "").strip():
        return "Groq"
    if (cfg.get("gemini_api_key") or "").strip():
        return "Gemini"
    if (cfg.get("openrouter_api_key") or "").strip():
        return "OpenRouter"
    return "Ollama (sur ce PC)" if cfg.get("ollama_ready") else "à régler"


def boot_lines(cfg, wake) -> list:
    """Les systèmes qui s'allument un par un (vrais réglages de ce PC)."""
    voice = cfg.get("voice", "")
    return [("Noyau vocal", "prêt"), ("Cerveau", brain_name(cfg)),
            ("Voix", VOICE_NAMES.get(voice, voice.split("-")[-1].replace("Neural", "") or "Henri")),
            ("Mot de réveil", f"« {wake} »"), ("Mémoire", "active"),
            ("Vie privée", "clés chiffrées sur ce PC"), ("Interface", "en verre")]


def speech(cfg, gift, wake) -> str:
    """Ce que Jarvis dit pendant l'animation (mêmes étapes que l'écran)."""
    name = (gift or {}).get("name") or cfg.get("user_name") or ""
    head = f"Joyeux Noël, {name} !" if gift else f"Bienvenue, {name}."
    if gift and gift.get("message"):
        head += " " + gift["message"]
    if gift and gift.get("de"):
        head += f" De la part de {gift['de']}."
    text = (f"{head} Démarrage de tous mes systèmes… Tous les systèmes sont en ligne. Je suis Jarvis, à votre service. "
            f"Voici tout ce que je sais faire : cliquez sur une phrase pour l'essayer, ou dites « {wake} » puis "
            "votre demande. Et si je parle trop, dites simplement « stop ».")
    return adapt_address(text, cfg)


def state(cfg, gift, wake) -> dict:
    name = (gift or {}).get("name") or cfg.get("user_name") or ""
    return {"name": name, "wake": wake, "lines": [list(x) for x in boot_lines(cfg, wake)],
            "gift": {"message": gift.get("message", ""), "de": gift.get("de", "")} if gift else None,
            "domaines": [{"titre": t, "exemples": ex} for t, ex in capacites.DOMAINES],
            "aide": adapt_address(f"Cliquez sur une phrase pour l'essayer, ou dites « {wake} » puis votre demande.", cfg),
            "stop": adapt_address("Pour me couper pendant que je parle : dites « stop ».", cfg),
            "essai": ctx.on_try is not None}


@webui.route("accueil/state")
def _state(body):
    cfg = ctx.cfg or {}
    return state(cfg, ctx.gift, cfg.get("wake_word") or "Hey Jarvis")


@webui.route("accueil/essayer")
def _essayer(body):
    phrase = str(body.get("phrase") or "").strip()[:200]
    if not phrase or ctx.on_try is None:
        return {"ok": False}
    ctx.on_try(phrase)
    return {"ok": True}


@webui.route("accueil/fermer")
def _fermer(body):
    if ctx.window:
        ctx.window.close()
    return {"ok": True}


def open_window(cfg, gift=None, on_try=None, on_fail=None):
    ctx.cfg, ctx.gift, ctx.on_try = cfg, gift, on_try
    ctx.window = webui.open_window("accueil", "Bienvenue — J.A.R.V.I.S.", 1040, 800, on_fail=on_fail)
    return ctx.window
