"""Garde-fous (idées reprises de Freefall, licence MIT) :
- Échap deux fois en moins d'une seconde = Jarvis arrête TOUT (voix, suite d'actions, compte à rebours) ;
- l'utilisateur reprend la souris pendant une suite d'actions = Jarvis s'arrête là (« vous avez repris la main »).

STOP est vérifié entre deux actions (outils de l'IA, étapes d'une macro). Remis à zéro à chaque nouvelle phrase."""
import logging
import threading
import time

log = logging.getLogger("jarvis")
STOP = threading.Event()
TAKEOVER_PX = 120          # la souris a bougé de plus de 120 px depuis la dernière action de Jarvis
DOUBLE_ESC_S = 1.0
_base = {"pos": None}
_esc = {"last": 0.0, "down": False}


def _cursor():
    try:
        import ctypes
        from ctypes import wintypes
        p = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
        return p.x, p.y
    except Exception:
        return None


def begin():
    """Nouvelle phrase : on repart de zéro, et la position de la souris sert de repère."""
    STOP.clear()
    mark()


def mark():
    """Après une action de Jarvis (qui a pu bouger la souris puis la remettre) : nouveau repère."""
    _base["pos"] = _cursor()


def took_over() -> bool:
    a, b = _base["pos"], _cursor()
    return bool(a and b and abs(a[0] - b[0]) + abs(a[1] - b[1]) > TAKEOVER_PX)


def should_stop() -> str:
    """'' si on peut continuer, sinon la phrase à dire."""
    if STOP.is_set():
        return "Arrêté."
    if took_over():
        log.info("garde-fou : la souris a bougé, suite d'actions arrêtée")
        return "Vous avez repris la main : j'arrête là."
    return ""


def esc_pressed(now=None) -> bool:
    """Un appui sur Échap (front montant). True si c'est le 2e en moins d'une seconde -> tout arrêter."""
    now = time.time() if now is None else now
    double = now - _esc["last"] <= DOUBLE_ESC_S
    _esc["last"] = 0.0 if double else now
    return double


def watch(is_busy, on_stop, period=0.05):
    """Fil de surveillance d'Échap (GetAsyncKeyState : ne vole la touche à aucune appli). Seulement quand Jarvis
    travaille ou parle (is_busy()), sinon on dort."""
    import ctypes
    get = ctypes.windll.user32.GetAsyncKeyState
    while True:
        if not is_busy():
            _esc["down"] = False
            time.sleep(0.2)
            continue
        down = bool(get(0x1B) & 0x8000)
        if down and not _esc["down"] and esc_pressed():
            STOP.set()
            log.info("garde-fou : Échap deux fois, tout est arrêté")
            try:
                on_stop()
            except Exception:
                log.exception("arrêt")
        _esc["down"] = down
        time.sleep(period)
