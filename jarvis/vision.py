"""« Regarde mon écran » : capture l'écran et le fait analyser par un modèle de vision Groq (même clé)."""
import base64
import io

import re

import requests

PREFERRED = ["qwen/qwen3.8-27b"]  # seul modèle Groq gratuit qui voit les images (28/12/2026)


def _model(key):
    """Un modèle Groq qui voit les images, ou None s'il n'y en a plus."""
    try:
        data = requests.get("https://api.groq.com/openai/v1/models", timeout=10,
                            headers={"Authorization": f"Bearer {key}"}).json().get("data", [])
        ids = {m["id"] for m in data if m.get("active", True)}
        for m in PREFERRED:
            if m in ids:
                return m
        vis = [i for i in ids if any(k in i.lower() for k in ("qwen3.", "llama-4", "vision", "-vl", "scout", "maverick", "llava"))]
        if vis:
            return sorted(vis)[0]
    except Exception:
        pass
    return None


def _ask_image(cfg, prompt, b64, max_tokens=300):
    """Envoie image + question : Groq si un modèle de vision existe, sinon Gemini (clé de secours)."""
    msg = [{"role": "user", "content": [{"type": "text", "text": prompt},
                                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]
    errors = []
    gk = (cfg.get("groq_api_key") or "").strip()
    gm = _model(gk) if gk else None
    if gm:
        try:
            r = requests.post("https://api.groq.com/openai/v1/chat/completions", timeout=40,
                              headers={"Authorization": f"Bearer {gk}"},
                              json={"model": gm, "max_tokens": max(max_tokens, 400), "temperature": 0, "messages": msg,
                                    **({"reasoning_effort": "none"} if "qwen3" in gm else {})})
            txt = (r.json()["choices"][0]["message"].get("content") or "").strip() if r.ok else ""
            if txt:
                return txt
            errors.append(f"Groq {r.status_code if not r.ok else 'réponse vide'}")
        except (requests.RequestException, ValueError, KeyError, IndexError) as e:  # Gemini prend le relais
            errors.append(f"Groq {e.__class__.__name__}")
    ge = (cfg.get("gemini_api_key") or "").strip()
    if ge:
        from . import gemini
        try:
            return gemini.chat(ge, msg, temperature=0, max_tokens=max_tokens, timeout=40)["content"]
        except Exception as e:
            errors.append(f"Gemini {e}")
    if not errors:
        raise RuntimeError("aucun modèle de vision disponible : ajoutez une clé Gemini (gratuite) dans les Réglages")
    raise RuntimeError("analyse d'image refusée (" + " ; ".join(errors) + ")")


def capture_jpeg(max_w=1280, size_out=None) -> bytes:
    from PIL import ImageGrab
    img = ImageGrab.grab(all_screens=False).convert("RGB")
    if size_out is not None:
        size_out.extend(img.size)
    if img.width > max_w:
        img = img.resize((max_w, int(img.height * max_w / img.width)))
    buf = io.BytesIO(); img.save(buf, "JPEG", quality=70)
    return buf.getvalue()


def look(question: str, cfg) -> str:
    b64 = base64.b64encode(capture_jpeg()).decode()
    try:
        return _ask_image(cfg, "Voici une capture de l'écran de l'utilisateur. Réponds en français, en 1 à 3 phrases "
                          "courtes, sans markdown (ce sera lu à voix haute). Question : " + question, b64)
    except Exception as e:
        return f"Je n'arrive pas à analyser l'écran : {e}."


def _screen():
    """Taille de l'écran principal, dans l'unité du fil en cours (« mise à l'échelle » pour Jarvis, vrais pixels dans click_on)."""
    import ctypes
    u = ctypes.windll.user32
    return u.GetSystemMetrics(0), u.GetSystemMetrics(1)


def locate(target: str, cfg, screen=None):
    """Demande au modèle de vision où se trouve « target » à l'écran. Renvoie (x, y) en pixels écran ou None."""
    pos = _find(target, cfg)
    if not isinstance(pos, tuple):
        return pos
    sw, sh = screen or _screen()
    return int(pos[0] * sw), int(pos[1] * sh)


def _find(target: str, cfg):
    """(0 à 1, 0 à 1) : position dans l'image ; None si l'élément n'y est pas ; une phrase si l'analyse a échoué."""
    import json
    b64 = base64.b64encode(capture_jpeg()).decode()
    try:
        txt = _ask_image(cfg, "Trouve l'élément cliquable suivant sur cette capture d'écran : « " + target +
                         " ». Le nom peut être approximatif (transcription vocale) : choisis l'élément le plus "
                         "probable s'il y en a un clairement correspondant. Réponds UNIQUEMENT en JSON : {\"found\": true/false, \"x\": 0-1000, \"y\": 0-1000} où x et y "
                         "sont le centre de l'élément en millièmes de la largeur/hauteur.", b64, 80)
    except Exception as e:
        return str(e)
    m = re.search(r"\{.*\}", txt, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
        if not d.get("found"):
            return None
        x, y = float(d["x"]) / 1000, float(d["y"]) / 1000
    except (ValueError, TypeError, KeyError, AttributeError):  # réponse bancale de l'IA : surtout pas un clic au hasard
        return None
    return (x, y) if 0 <= x <= 1 and 0 <= y <= 1 else None


COUNTDOWN = None  # fonction(question) -> bool : bulle « Annuler / Maintenant » (posée par app.py)
RISKY = re.compile(r"supprim|effac|delete|payer|paie|achet|command|envoy|send|valid|desinstall|désinstall|vider|formater|"
                   r"publi|poster|mot de passe|password|virement|confirmer", re.I)


def click_on(target: str, cfg, confirm) -> str:
    """Clique sur un élément décrit à voix haute. Envoyer / supprimer / payer / mot de passe : compte à rebours avec
    « Annuler » d'abord (idée reprise de Freefall), même pour le clic précis."""
    import ctypes
    import time
    if RISKY.search(target):
        ask = COUNTDOWN or confirm
        if not ask(f"Je clique sur « {target} »"):
            return "Clic annulé."
    try:  # 1. précis et gratuit : l'arbre d'accessibilité de la fenêtre (liens, boutons, titres…)
        from . import uiclick
        done = uiclick.click(target)
        if done:
            return done
        want, kind, where = uiclick.clean_target(target)
        if want or kind:
            target = " ".join(x for x in (kind, want) if x) + (f", situé {where}" if where else "")
    except Exception:
        pass
    spot = _find(target, cfg)  # 2. secours : capture d'écran + IA de vision
    if isinstance(spot, str):
        return f"Je n'arrive pas à analyser l'écran : {spot}."
    if not spot:
        return f"Je ne trouve pas « {target} » à l'écran."
    u = ctypes.windll.user32
    # Jarvis tourne en pixels « mis à l'échelle » (125 %, 150 %…) : la taille de l'écran ET le clic sont pris dans le MÊME mode, en vrais
    # pixels. Avant, la taille venait de l'un et le clic de l'autre : à 150 %, il tombait à côté (aux 2/3 de la bonne distance).
    try:
        u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        old_ctx = u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2, ce fil seulement
    except Exception:
        old_ctx = None
    from ctypes import wintypes
    try:
        here = wintypes.POINT()
        u.GetCursorPos(ctypes.byref(here))
        sw, sh = _screen()
        pos = int(spot[0] * sw), int(spot[1] * sh)
        u.SetCursorPos(*pos); time.sleep(0.05)
        u.mouse_event(0x0002, 0, 0, 0, 0); u.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(0.15)
        u.SetCursorPos(here.x, here.y)  # la souris revient où elle était (comme le clic « arrière-plan »)
    finally:
        if old_ctx:
            u.SetThreadDpiAwarenessContext(ctypes.c_void_p(old_ctx))
    return f"J'ai cliqué là où je vois {target}. Dites-moi si ce n'est pas le bon endroit."
