"""Fenêtres modernes de Jarvis (Réglages, mise à jour…) : de petites pages web servies par Jarvis lui-même.

- Un serveur local écoute seulement sur 127.0.0.1 (port au hasard). Chaque page reçoit un jeton secret ;
  sans lui, l'API refuse tout. Rien n'est joignable depuis un autre PC.
- La page s'affiche dans une vraie fenêtre Windows (Edge WebView2, via pywebview) lancée dans un processus à part
  (`Jarvis.exe --fenetre …`), sinon dans une fenêtre d'appli Edge, sinon l'appelant garde l'ancienne fenêtre Tk.
- Toute la logique reste dans le processus principal de Jarvis (même config, même bot Discord, même micro)."""
import json
import logging
import os
import secrets
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

log = logging.getLogger("jarvis")
WEB = Path(__file__).resolve().parent / "web"
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".woff2": "font/woff2"}
ROUTES = {}  # nom -> fonction(corps: dict) -> dict ; ajoutées par les pages (reglages_web, maj…)
_server = None
_lock = threading.Lock()


def route(name):
    def deco(fn):
        ROUTES[name] = fn
        return fn
    return deco


class _Handler(BaseHTTPRequestHandler):
    server_version = "Jarvis"

    def log_message(self, *a):  # pas de bruit dans le journal
        pass

    def _host_ok(self):  # anti « DNS rebinding » : seulement 127.0.0.1:<notre port>
        return self.headers.get("Host", "") in (f"127.0.0.1:{self.server.server_port}",
                                                f"localhost:{self.server.server_port}")

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "host"})
        path, _, query = self.path.partition("?")
        if path.startswith("/p/"):  # une page : il faut le jeton dans l'adresse
            args = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
            if not secrets.compare_digest(args.get("t", ""), self.server.token):
                return self._send(403, {"error": "jeton"})
            f = WEB / (path[3:] + ".html")
        elif path == "/s/icone.png":  # l'icône de Jarvis (générée par assets/make_icons.py)
            from . import config
            try:
                return self._send(200, config.resource("assets/tray.png").read_bytes(), "image/png")
            except OSError:
                return self._send(404, {"error": "absent"})
        elif path.startswith("/s/"):  # styles, scripts, images (rien de secret)
            f = WEB / path[3:]
        else:
            return self._send(404, {"error": "absent"})
        try:
            f = f.resolve()
            if WEB.resolve() not in f.parents or not f.is_file():
                raise FileNotFoundError
            data = f.read_bytes()
        except OSError:
            return self._send(404, {"error": "absent"})
        if f.suffix == ".html":
            data = data.replace(b"{{TOKEN}}", self.server.token.encode())
        self._send(200, data, TYPES.get(f.suffix, "application/octet-stream"))

    def do_POST(self):
        if not self._host_ok() or not secrets.compare_digest(self.headers.get("X-Jarvis", ""), self.server.token):
            return self._send(403, {"error": "jeton"})
        name = self.path.partition("?")[0].removeprefix("/api/")
        fn = ROUTES.get(name)
        if not fn:
            return self._send(404, {"error": "inconnu"})
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 2_000_000)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            self._send(200, fn(body if isinstance(body, dict) else {}) or {})
        except ConnectionError:
            pass  # fenêtre fermée avant la réponse : rien à signaler
        except Exception as e:
            log.exception("page web : %s", name)
            self._send(500, {"error": str(e)[:200]})


def server():
    """Démarre (une fois) le serveur local et le renvoie : .port, .token, url(page)."""
    global _server
    with _lock:
        if _server is None:
            s = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            s.daemon_threads = True
            s.token = secrets.token_urlsafe(24)
            threading.Thread(target=s.serve_forever, daemon=True, name="webui").start()
            _server = s
        return _server


def url(page, **args):
    s = server()
    extra = "".join(f"&{k}={v}" for k, v in args.items())
    return f"http://127.0.0.1:{s.server_port}/p/{page}?t={s.token}{extra}"


# ---------- tâches longues (tests de clé, téléchargements…) suivies par la page ----------
_jobs = {}


def job(fn):
    """Lance fn(update) dans un fil ; update(texte) donne l'avancement. Renvoie l'identifiant suivi par la page."""
    jid = uuid.uuid4().hex[:12]
    st = _jobs[jid] = {"done": False, "ok": None, "msg": "", "t": time.time()}

    def run():
        try:
            res = fn(lambda m: st.update(msg=str(m)))
            ok, msg = (res if isinstance(res, tuple) else (True, res))[:2]
            if isinstance(msg, dict):  # résultat riche (code Discord, liste du diagnostic…)
                st.update(ok=bool(ok), msg=str(msg.get("msg", "")), data=msg)
            else:
                st.update(ok=bool(ok), msg=str(msg or ""))
        except Exception as e:
            log.exception("tâche de page")
            st.update(ok=False, msg=f"Erreur : {e}")
        st["done"] = True
    threading.Thread(target=run, daemon=True).start()
    for k in [k for k, v in _jobs.items() if time.time() - v["t"] > 1800]:  # ménage
        _jobs.pop(k, None)
    return jid


@route("job")
def _job_state(body):
    return dict(_jobs.get(str(body.get("id")), {"done": True, "ok": False, "msg": "Tâche inconnue"}), t=None)


# ---------- la fenêtre ----------
def _edge():
    for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""),
                 os.environ.get("LOCALAPPDATA", "")):
        p = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if base and p.exists():
            return str(p)
    return None


def _cmd(page_url, title, w, h, maximized=False):
    extra = ["max"] if maximized else []
    if getattr(sys, "frozen", False):
        return [sys.executable, "--fenetre", page_url, title, str(w), str(h)] + extra
    return [sys.executable, "-m", "jarvis", "--fenetre", page_url, title, str(w), str(h)] + extra


class Window:
    """Une fenêtre ouverte. .closed est posé quand elle se ferme ; .failed si aucune fenêtre web n'a pu s'ouvrir."""

    def __init__(self, page_url, title, w, h, on_close=None, on_fail=None, maximized=False):
        self.url, self.title, self.size, self.maximized = page_url, title, (w, h), maximized
        self.on_close, self.on_fail = on_close, on_fail
        self.proc, self.kind = None, None
        self.closed, self.failed = threading.Event(), threading.Event()
        self._closing = False
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        try:  # 1) vraie fenêtre WebView2 (pywebview) ; code 3 = WebView2 absent
            t0 = time.time()
            self.kind, self.proc = "webview", subprocess.Popen(_cmd(self.url, self.title, *self.size, self.maximized),
                                                         creationflags=flags)
            code = self.proc.wait()
            crashed = code not in (0, 3) and time.time() - t0 < 8  # plantée à l'ouverture : on essaie Edge au lieu de ne rien montrer
            if self._closing or code != 3 and not crashed:
                log.info("fenêtre « %s » fermée (%.0f s)", self.title, time.time() - t0)
                return self._end()
            log.warning("fenêtre web : WebView2 %s, essai avec Edge", f"planté (code {code})" if crashed else "indisponible")
        except OSError:
            log.exception("fenêtre web")
        edge = _edge()
        if edge and os.name == "nt":  # 2) fenêtre d'appli Edge (profil à part, dans le dossier de Jarvis)
            try:
                from . import config
                w, h = self.size
                self.kind = "edge"
                pos = []
                try:  # au milieu de l'écran (zone utile, en pixels « mis à l'échelle » comme --window-size)
                    import ctypes
                    from ctypes import wintypes
                    wa = wintypes.RECT()
                    ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(wa), 0)  # SPI_GETWORKAREA
                    x, y, w, h = centered((0, 0, w, h), (wa.left, wa.top, wa.right, wa.bottom))
                    pos = [f"--window-position={x},{y}"]
                except Exception:
                    pass
                self.proc = subprocess.Popen([edge, f"--app={self.url}", f"--window-size={w},{h}", *pos,
                                              f"--user-data-dir={config.APP_DIR / 'fenetres'}", "--no-first-run",
                                              "--no-default-browser-check", "--disable-features=Translate"]
                                             + (["--start-maximized"] if self.maximized else []),
                                             creationflags=flags)
                self.proc.wait()
                return self._end()
            except OSError:
                log.exception("fenêtre Edge")
        self.failed.set()  # 3) l'appelant garde l'ancienne fenêtre
        self.closed.set()
        if self.on_fail:
            self.on_fail()

    def _end(self):
        if self.on_close:  # Jarvis prévenu AVANT de dire « fermée » (sinon on peut lire l'état entre les deux)
            try:
                self.on_close()
            except Exception:
                log.exception("fermeture de fenêtre")
        self.closed.set()

    def alive(self):
        return not self.closed.is_set()

    def close(self):
        """Ferme la fenêtre (après « Enregistrer », fin de mise à jour…)."""
        self._closing = True
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except OSError:
                pass

    def front(self):
        """Déjà ouverte, peut-être derrière une autre appli : on la remet devant."""
        if os.name != "nt" or not self.proc:
            return False
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            found = []

            @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
            def cb(hwnd, _):
                pid = wintypes.DWORD()
                u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value == self.proc.pid and u.IsWindowVisible(hwnd) and u.GetWindowTextLengthW(hwnd):
                    found.append(hwnd)
                return True
            u.EnumWindows(cb, 0)
            if found:
                from .actions import _force_front
                _force_front(found[0])
                return True
        except Exception:
            log.exception("fenêtre devant")
        return False


def open_window(page, title, w=1180, h=780, on_close=None, on_fail=None, maximized=False, **args):
    return Window(url(page, **args), title, w, h, on_close, on_fail, maximized)


# ---------- côté sous-processus : `Jarvis.exe --fenetre <url> <titre> <l> <h>` ----------
def _dark_title(hwnd):
    try:
        import ctypes
        v = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (Windows 11 / anciens Windows 10)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), 4) == 0:
                break
        c = ctypes.c_int(0x000C0603)  # DWMWA_CAPTION_COLOR = nuit #03060C (format 0x00BBGGRR), Windows 11
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(c), 4)
    except Exception:
        pass


def center_window(hwnd):
    """Met la fenêtre au milieu de la zone utile de SON écran (sans la barre des tâches) et la raccourcit si elle est
    plus haute que l'écran. pywebview la plaçait mal avec un affichage à 125/150 % (vu le 18/12 : en haut à gauche,
    le bouton « Installer maintenant » caché sous la barre des tâches)."""
    import ctypes
    from ctypes import wintypes

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]
    u = ctypes.windll.user32
    r = wintypes.RECT()
    if not u.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    u.MonitorFromWindow.restype = ctypes.c_void_p
    mon = u.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
    if not mon or not u.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(mi)):
        return None
    pos = centered((r.left, r.top, r.right, r.bottom), (mi.rcWork.left, mi.rcWork.top, mi.rcWork.right, mi.rcWork.bottom))
    u.SetWindowPos(hwnd, None, *pos, 0x0004 | 0x0010)  # SWP_NOZORDER | SWP_NOACTIVATE
    return pos


def bring_front(hwnd):
    """Passe la fenêtre DEVANT : ouverte par Jarvis (qui n'est pas au premier plan), Windows la laissait derrière la
    fenêtre active, par exemple les Réglages (18/12). Brièvement « toujours au-dessus », puis fenêtre normale."""
    import ctypes
    u = ctypes.windll.user32
    flags = 0x0001 | 0x0002 | 0x0040  # SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW
    u.SetWindowPos(hwnd, -1, 0, 0, 0, 0, flags)  # HWND_TOPMOST
    u.SetWindowPos(hwnd, -2, 0, 0, 0, 0, flags)  # HWND_NOTOPMOST : reste devant, sans bloquer les autres
    u.SetForegroundWindow(hwnd)


def centered(win, work, margin=8):
    """(g, h, d, b) de la fenêtre et de la zone utile -> (x, y, largeur, hauteur) centrés, jamais plus grands que l'écran."""
    w = min(win[2] - win[0], work[2] - work[0] - 2 * margin)
    h = min(win[3] - win[1], work[3] - work[1] - 2 * margin)
    return (work[0] + (work[2] - work[0] - w) // 2, work[1] + (work[3] - work[1] - h) // 2, w, h)


def fenetre(page_url, title, w, h, mode=""):
    """Ouvre la page dans une fenêtre WebView2. Code de sortie 3 = WebView2 absent (l'appelant essaie Edge)."""
    try:
        import webview
        from webview.platforms import winforms
        if getattr(winforms, "renderer", "") != "edgechromium":
            return 3  # sinon pywebview prendrait le vieux moteur d'Internet Explorer
    except Exception:
        return 3
    w, h = int(w), int(h)
    win = webview.create_window(title, page_url, width=w, height=h, min_size=(min(900, w), min(620, h)),
                                background_color="#03060C", text_select=True, maximized=mode == "max")

    def shown():
        try:
            hwnd = int(win.native.Handle.ToInt64())
            _dark_title(hwnd)
            if mode != "max":
                center_window(hwnd)
            bring_front(hwnd)
        except Exception:
            pass
    win.events.shown += shown
    webview.start(private_mode=True)
    return 0
