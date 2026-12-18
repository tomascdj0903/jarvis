"""Mode Guide (idée reprise de Freefall, licence MIT) : « montre-moi où… », « où est le bouton… »,
« comment je fais pour… » -> Jarvis ENTOURE l'élément à l'écran avec une étiquette, et ne clique jamais.

Où est l'élément : d'abord l'arbre d'accessibilité de Windows (uiclick.locate, gratuit, au pixel près), sinon la
capture d'écran + IA de vision (vision.locate). L'affichage est fait par app.py (SHOW), sur le fil de Tk."""
import logging

log = logging.getLogger("jarvis")
SHOW = None      # fonction(rect, étiquette) -> True si l'anneau est affiché (posée par app.py)
SECONDS = 7      # temps pendant lequel l'élément reste entouré


def where_words(rect, screen=None) -> str:
    """(g, h, d, b) -> « en haut à droite » (dit à voix haute, et pour le téléphone)."""
    try:
        if screen is None:
            import ctypes
            u = ctypes.windll.user32
            screen = (u.GetSystemMetrics(0), u.GetSystemMetrics(1))
        sw, sh = screen
    except Exception:
        return ""
    cx, cy = (rect[0] + rect[2]) / 2 / sw, (rect[1] + rect[3]) / 2 / sh
    v = "en haut" if cy < 0.33 else "en bas" if cy > 0.67 else "au milieu"
    h = "à gauche" if cx < 0.33 else "à droite" if cx > 0.67 else ""
    if v == "au milieu" and not h:
        return "au centre de l'écran"
    return f"{v} {h}".strip() + " de l'écran"


def locate(target: str, cfg):
    """-> (rect, nom, comment) ou une phrase d'erreur."""
    target = (target or "").strip(" ?.!")
    if not target:
        return "Que voulez-vous que je vous montre ?"
    try:
        from . import uiclick
        d = uiclick.locate(target)
        if d.get("rect"):
            return tuple(d["rect"]), d.get("name") or target, "accessibilité"
        want, kind, where = uiclick.clean_target(uiclick.window_for(target)[1])
        if want or kind:
            target = " ".join(x for x in (kind, want) if x) + (f", situé {where}" if where else "")
    except Exception:
        log.exception("guide : accessibilité")
    try:
        from . import vision
        pos = vision.locate(target, cfg)
    except Exception as e:
        pos = str(e)
    if isinstance(pos, str):
        return f"Je n'arrive pas à analyser l'écran : {pos}."
    if not pos:
        return f"Je ne trouve pas « {target} » à l'écran."
    x, y = pos
    return (x - 46, y - 20, x + 46, y + 20), target, "vision"


def point(target: str, cfg, explanation: str = "") -> str:
    """Montre l'élément (sans cliquer) et dit où il est."""
    lead = (explanation or "").strip()
    lead = lead + (" " if lead and lead[-1] in ".!?" else ". " if lead else "")
    r = locate(target, cfg)
    if isinstance(r, str):
        return lead + r
    rect, name, how = r
    shown = False
    if SHOW:
        try:
            shown = bool(SHOW(rect, name))
        except Exception:
            log.exception("guide : affichage")
    log.info("guide : « %s » montré (%s) %s", name, how, rect)
    where = where_words(rect)
    if shown:
        return f"{lead}C'est ici, « {name} », {where} : je l'entoure. À vous de cliquer.".replace(" , ", ", ")
    return f"{lead}C'est « {name} », {where}."
