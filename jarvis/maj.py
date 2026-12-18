"""Fenêtre « mise à jour disponible » en verre : proposition, anneau de progression, redémarrage.
Appelée au démarrage, avant tout le reste. Renvoie None si aucune fenêtre web ne peut s'ouvrir (l'appelant garde
l'ancienne boîte de dialogue)."""
import logging
import threading
import time

from . import webui

log = logging.getLogger("jarvis")


class _Etat:
    def __init__(self, tag, notes, current, url, install):
        self.tag, self.notes, self.current, self.url, self.install = tag, notes, current, url, install
        self.phase, self.p, self.msg = "ask", 0.0, ""
        self.fini = threading.Event()
        self.ok = False
        self.window = None


_etat = None


@webui.route("maj/state")
def _state(body):
    e = _etat
    if not e:
        return {"phase": "closed"}
    return {"phase": e.phase, "p": round(e.p, 3), "msg": e.msg, "tag": e.tag, "notes": e.notes, "current": e.current}


@webui.route("maj/go")
def _go(body):
    e = _etat
    if not e or e.phase != "ask":
        return {"ok": False}
    e.phase = "dl"

    def run():
        try:
            def prog(p):
                e.p = max(0.0, min(1.0, float(p)))
                if e.p >= 1.0:
                    e.phase = "check"  # somme SHA-256, décompression, contrôle du processeur
            ok = e.install(e.url, prog)
            e.phase, e.ok = ("restart", True) if ok else ("error", False)
            if not ok:
                e.msg = "La mise à jour n'a pas pu être préparée."
        except Exception as ex:
            log.exception("mise à jour")
            e.phase, e.msg = "error", str(ex)[:240]
        if e.phase == "restart":
            time.sleep(1.6)  # le temps de voir « Jarvis redémarre »
            e.fini.set()
        elif e.window is None or not e.window.alive():  # erreur, fenêtre déjà fermée : personne pour répondre
            e.fini.set()
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True}


@webui.route("maj/later")
def _later(body):
    e = _etat
    if e and e.phase in ("ask", "error"):
        e.phase = "later"
        e.fini.set()
    return {"ok": True}


def wait_alive(ev, step=0.05):
    """Attend l'événement en laissant vivre Tk (orbe, écran de démarrage). Avant, l'attente bloquait tout : au bout de
    5 s Windows remplaçait l'orbe par une copie figée « ne répond pas », avec un grand carré noir (vu le 18/12)."""
    import threading
    try:
        import tkinter
    except ImportError:
        tkinter = None
    if tkinter is None or threading.current_thread() is not threading.main_thread():
        ev.wait()  # Tk ne se manipule que depuis le fil principal (bouton des Réglages : autre fil)
        return
    while not ev.wait(step):
        root = getattr(tkinter, "_default_root", None)
        if root is None:
            continue
        try:
            root.update()
        except Exception:  # Tk fermé : on attend simplement
            ev.wait()
            return


def propose(tag, notes, current, url, install):
    """Montre la fenêtre et attend la décision. True = mise à jour lancée (Jarvis doit quitter), False = plus tard,
    None = pas de fenêtre web (garder l'ancienne boîte)."""
    global _etat
    e = _etat = _Etat(tag, notes, current, url, install)

    def closed():  # croix : « plus tard », sauf si le téléchargement tourne déjà (on le laisse finir)
        if e.phase in ("ask", "error"):
            e.phase = "later"
            e.fini.set()
    w = e.window = webui.open_window("maj", "J.A.R.V.I.S. — mise à jour", 560, 640, on_close=closed,
                                     on_fail=e.fini.set)
    wait_alive(e.fini)
    if w.failed.is_set() and e.phase == "ask":
        _etat = None
        return None
    w.close()
    w.closed.wait(5)  # la fenêtre doit être fermée avant que la mise à jour remplace les fichiers
    _etat = None
    return e.ok
