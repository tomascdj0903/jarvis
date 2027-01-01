"""HUD : petit réacteur animé en bas à droite, visible quand Jarvis écoute, analyse ou parle.
DA : nuit #03060C, cyan #29D8FF, or Stark #FFB547, plasma #E8FBFF."""
import logging
import math
import sys
import time
import queue
import tkinter as tk

log = logging.getLogger("jarvis")

BG = "#010203"  # rendue transparente
CYAN, GOLD, WHITE, DIM = "#29D8FF", "#FFB547", "#E8FBFF", "#12324A"
DISC, PANEL, GREY, RED = "#050C16", "#06111D", "#8FA8B8", "#FF4D5E"
# états : veille, écoute, analyse (règles locales), réfléchit (l'IA), action (un outil tourne), parle, erreur
LABELS = {"listening": "À L'ÉCOUTE", "thinking": "ANALYSE", "ai": "RÉFLÉCHIT", "tool": "ACTION",
          "speaking": "J.A.R.V.I.S.", "error": "ERREUR"}
HEADERS = {"thinking": "VOUS", "ai": "VOUS", "tool": "VOUS", "speaking": "JARVIS", "error": "PROBLÈME"}
BUSY = ("thinking", "ai", "tool")   # l'orbe tourne en or : Jarvis travaille
ERROR_SECONDS = 4                    # l'erreur reste affichée puis l'orbe revient en veille


def mix(a, b, t):
    """Mélange deux couleurs #RRGGBB (t=0 → a, t=1 → b)."""
    t = max(0.0, min(1.0, t))
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ca, cb))


def rounded(c, x0, y0, x1, y1, r, **kw):
    """Rectangle aux coins arrondis sur un Canvas Tk."""
    r = max(2, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
           x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return c.create_polygon(pts, smooth=True, **kw)


class _Tag:
    """Un dessin du canevas qui se clique comme un bouton (bind sur l'élément)."""

    def __init__(self, canvas, item):
        self.canvas, self.item = canvas, item

    def bind(self, seq, fn):
        self.canvas.tag_bind(self.item, seq, fn)


class HUD:
    SIZE = 170

    def __init__(self, root: tk.Tk, on_click=None, show_idle=True, on_type=None, glass=True):
        self.root = root
        self.on_click = on_click
        self.on_type = on_type        # clic sur une bulle / « ✎ Écrire » / clic droit : écrire au lieu de parler
        self.bubble_box = None        # zone de la bulle affichée (pour savoir où l'on clique)
        self.pen_box = None           # zone du bouton « ✎ Écrire »
        self.hover_until = 0.0
        self.box = None               # fenêtre de saisie ouverte
        self.countdown_win = None     # bulle « Annuler / Maintenant » ouverte : (fenêtre, finish)
        self.show_idle = show_idle
        self.idle_until = 0
        self.q = queue.Queue()
        self.state, self.level, self.t, self.text = "idle", 0.0, 0.0, ""
        self.spoken = None  # (morceau dit en ce moment, début) : la bulle défile avec la voix
        self.detail, self.error_until = "", 0.0  # nom de l'action en cours ; fin de l'affichage d'erreur
        self.smooth = 0.0  # niveau du micro lissé (évite que l'orbe tremble)
        w = tk.Toplevel(root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=BG)
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        self.W, self.H = 440, self.SIZE + 40
        w.geometry(f"{self.W}x{self.H}+{sw - self.W - 24}+{sh - self.H - 70}")
        self.layer = None  # orbe en verre (vraie transparence) ; sinon ancien dessin Tk
        self.glass_box = glass  # case Écrire en verre (False = ancienne, option classic_orb)
        self.glass_error = ""  # pourquoi l'orbe en verre n'a pas pu servir (journal, tests)
        if glass and sys.platform == "win32":
            try:
                from .layered import Layer
                self.layer = Layer(w)
            except Exception as e:
                self.glass_error = f"{e.__class__.__name__}: {e}"
                log.exception("orbe en verre indisponible : ancien dessin")
        if self.layer is None:
            self._classic_window(w)
        self.c = tk.Canvas(w, width=self.W, height=self.H, bg=BG, highlightthickness=0)
        self.c.pack()
        self.c.bind("<Button-1>", self._clicked)
        self.c.bind("<Button-3>", lambda e: self.on_type and self.on_type())  # clic droit : écrire
        self.c.bind("<Motion>", lambda e: setattr(self, "hover_until", time.time() + 2.5))
        self.c.configure(cursor="hand2")
        self.win = w
        w.withdraw()
        self._tick()

    note, note_until = "", 0.0

    @staticmethod
    def _classic_window(w):
        try:
            w.attributes("-transparentcolor", BG)
        except tk.TclError:
            pass

    def _glass(self, idle):
        """Une image de l'orbe en verre, affichée avec sa vraie transparence. False = repasser à l'ancien dessin."""
        from . import orbe
        cx, cy = self._center()
        st, t = self.state, self.t
        try:
            if idle:
                note = self.note if time.time() < self.note_until else ""
                pen = bool(self.show_idle and self.on_type and time.time() < self.hover_until)
                img, bb, pb = orbe.render(self.W, self.H, cx, cy, "idle", t, self.smooth, note=note,
                                          show_orb=self.show_idle, pen=pen)
            else:
                busy, err = st in BUSY, st == "error"
                label = (self.detail.upper()[:30] if st == "tool" and self.detail else LABELS.get(st, ""))
                if busy:
                    label += "." * (int(t * 4) % 4)
                shake = 0.0
                if err:
                    left = self.error_until - time.time()
                    shake = 4 * math.sin(t * 40) * max(0.0, left - (ERROR_SECONDS - 0.6)) / 0.6
                img, bb, pb = orbe.render(self.W, self.H, cx, cy, st, t, self.smooth, text=self.text,
                                          header=HEADERS.get(st), label=label, typed=bool(self.on_type), shake=shake,
                                          progress=self.progress() if st == "speaking" else None)
            self.layer.show(img)
            self.bubble_box, self.pen_box = bb, pb
            return True
        except Exception as e:
            import traceback
            self.glass_error = traceback.format_exc()[-700:]
            log.exception("orbe en verre : retour à l'ancien dessin (%s)", e)
            try:
                self.layer.close()
            except Exception:
                pass
            self.layer = None
            self._classic_window(self.win)
            return False

    @staticmethod
    def _inside(box, x, y):
        return bool(box) and box[0] <= x <= box[2] and box[1] <= y <= box[3]

    def _clicked(self, e):
        """Clic sur une bulle ou sur « ✎ Écrire » : saisie au clavier ; ailleurs (l'orbe) : écoute."""
        if self.on_type and (self._inside(self.bubble_box, e.x, e.y) or self._inside(self.pen_box, e.x, e.y)):
            self.on_type()
        elif self.on_click:
            self.on_click()

    def ask_text(self, on_submit, x=None, y=None):
        """Petite fenêtre « Écrire à Jarvis » posée à la place de la bulle. Entrée = envoyer, Échap = fermer."""
        if self.box is not None and self.box.winfo_exists():
            self.box.deiconify(); self.box.lift(); self.box.focus_force(); self.entry.focus_set()
            return self.box
        W, H = 380, 108
        if x is None:
            self.win.update_idletasks()
            cx, cy = self._center()
            x = self.win.winfo_rootx() + max(6, cx - 100 - W)
            y = self.win.winfo_rooty() + cy - H // 2
            if not self.win.winfo_viewable():  # orbe cachée : en bas à droite de l'écran
                x, y = self.root.winfo_screenwidth() - W - 140, self.root.winfo_screenheight() - H - 150
        try:
            if not self.glass_box:
                raise RuntimeError("classic_orb")
            b, e, send, x_btn = self._glass_box(W, H, x, y)
        except Exception as err:  # dessin en verre impossible : ancienne case
            if self.glass_box:
                log.exception("case Écrire en verre impossible")
                self.glass_error = self.glass_error or f"case Écrire : {err}"
            if self.box is not None:
                self.box.destroy()
            b, e, send, x_btn = self._classic_box(W, H, x, y)

        def close(_=None):
            if self.box is not None:
                self.box.destroy()
                self.box = None

        def submit(_=None):
            text = e.get().strip()
            close()
            if text:
                on_submit(text)

        e.bind("<Return>", submit)
        e.bind("<KP_Enter>", submit)
        e.bind("<Escape>", close)
        send.bind("<Button-1>", submit)
        x_btn.bind("<Button-1>", close)
        b.after(30, lambda: (b.focus_force(), e.focus_set()))  # le clavier va directement dans la case
        return b

    def _classic_box(self, W, H, x, y):
        b = self.box = tk.Toplevel(self.root)
        b.overrideredirect(True)
        b.attributes("-topmost", True)
        b.configure(bg=CYAN)  # liseré de 1 px
        b.geometry(f"{W}x{H}+{int(x)}+{int(y)}")
        inner = tk.Frame(b, bg=PANEL); inner.pack(fill="both", expand=True, padx=1, pady=1)
        top = tk.Frame(inner, bg=PANEL); top.pack(fill="x", padx=12, pady=(8, 4))
        tk.Label(top, text="ÉCRIRE À JARVIS", fg=GOLD, bg=PANEL, font=("Segoe UI Black", 8)).pack(side="left")
        x_btn = tk.Label(top, text="✕", fg=GREY, bg=PANEL, font=("Segoe UI", 9), cursor="hand2")
        x_btn.pack(side="right")
        row = tk.Frame(inner, bg=PANEL); row.pack(fill="x", padx=12)
        e = self.entry = tk.Entry(row, bg="#0B1A2B", fg=WHITE, insertbackground=CYAN, relief="flat",
                                  font=("Segoe UI", 11), highlightthickness=1, highlightbackground=DIM,
                                  highlightcolor=CYAN)
        e.pack(side="left", fill="x", expand=True, ipady=4)
        send = tk.Label(row, text="➤", fg=BG, bg=CYAN, font=("Segoe UI Black", 11), width=3, cursor="hand2")
        send.pack(side="left", padx=(6, 0), fill="y")
        tk.Label(inner, text="Entrée pour envoyer · Échap pour fermer", fg=GREY, bg=PANEL,
                 font=("Segoe UI", 8), anchor="w").pack(fill="x", padx=12, pady=(4, 0))
        return b, e, send, x_btn

    def _glass_box(self, W, H, x, y):
        """Case « Écrire à Jarvis » dans la DA verre : fond dessiné par orbe.write_panel, coins arrondis Windows 11."""
        from PIL import ImageTk
        from . import orbe
        field = (16, 40, W - 62, 76)
        bgimg = orbe.write_panel(W, H, field)
        fill = "#%02x%02x%02x" % bgimg.getpixel(((field[0] + field[2]) // 2, (field[1] + field[3]) // 2))
        sx, sy = W - 36, (field[1] + field[3]) // 2
        btn = orbe.send_button(36, bgimg.getpixel((sx, sy)))
        b = self.box = tk.Toplevel(self.root)
        b.overrideredirect(True)
        b.attributes("-topmost", True)
        b.geometry(f"{W}x{H}+{int(x)}+{int(y)}")
        c = tk.Canvas(b, width=W, height=H, highlightthickness=0, bd=0)
        c.pack(fill="both", expand=True)
        b._imgs = (ImageTk.PhotoImage(bgimg), ImageTk.PhotoImage(btn))  # garder une référence
        c.create_image(0, 0, image=b._imgs[0], anchor="nw")
        c.create_text(18, 21, text="Écrire à Jarvis", fill=WHITE, anchor="w", font=("Segoe UI Semibold", 11))
        x_id = c.create_text(W - 18, 21, text="✕", fill="#7F93A6", font=("Segoe UI", 10))
        c.create_text(18, H - 15, text="Entrée pour envoyer · Échap pour fermer", fill="#7F93A6", anchor="w",
                      font=("Segoe UI", 8))
        e = self.entry = tk.Entry(c, bg=fill, fg=WHITE, insertbackground=CYAN, relief="flat", bd=0,
                                  highlightthickness=0, font=("Segoe UI", 11), selectbackground="#1F6F87")
        c.create_window(field[0] + 12, (field[1] + field[3]) // 2, window=e, anchor="w",
                        width=field[2] - field[0] - 24, height=field[3] - field[1] - 10)
        s_id = c.create_image(sx, sy, image=b._imgs[1])
        for i in (x_id, s_id):
            c.tag_bind(i, "<Enter>", lambda _e: c.configure(cursor="hand2"))
            c.tag_bind(i, "<Leave>", lambda _e: c.configure(cursor=""))
        if sys.platform == "win32":
            try:  # coins arrondis (Windows 11 ; ignoré ailleurs)
                import ctypes
                b.update_idletasks()
                hwnd = ctypes.windll.user32.GetAncestor(b.winfo_id(), 2)
                pref = ctypes.c_int(2)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4)
            except Exception:
                pass
        return b, e, _Tag(c, s_id), _Tag(c, x_id)

    def countdown(self, text, seconds, on_done):
        """Bulle « verre » avec compte à rebours (idée reprise de Freefall) : « Je clique sur Envoyer dans 5 s ».
        Annuler / Échap -> on_done(False) ; Maintenant ou fin du compte -> on_done(True). Sur le fil de Tk."""
        from PIL import ImageTk
        from . import orbe
        W, H = 400, 112
        self.win.update_idletasks()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        b = tk.Toplevel(self.root)
        b.overrideredirect(True)
        b.attributes("-topmost", True)
        b.geometry(f"{W}x{H}+{(sw - W) // 2}+{sh - H - 120}")
        c = tk.Canvas(b, width=W, height=H, highlightthickness=0, bd=0)
        c.pack(fill="both", expand=True)
        bg = orbe.write_panel(W, H, None)
        px = bg.getpixel((W - 120, H - 28))
        b._imgs = (ImageTk.PhotoImage(bg), ImageTk.PhotoImage(orbe.pill(96, 30, "Annuler", False, px)),
                   ImageTk.PhotoImage(orbe.pill(110, 30, "Maintenant", True, px)))
        c.create_image(0, 0, image=b._imgs[0], anchor="nw")
        c.create_text(18, 26, text=text[:70], fill=WHITE, anchor="w", font=("Segoe UI Semibold", 11))
        left = c.create_text(18, 52, text="", fill="#A9BBCC", anchor="w", font=("Segoe UI", 9))
        bar = c.create_rectangle(18, 66, W - 18, 68, fill=CYAN, width=0)
        cancel = c.create_image(W - 228, H - 26, image=b._imgs[1], anchor="w")
        now = c.create_image(W - 128, H - 26, image=b._imgs[2], anchor="w")
        st = {"left": float(seconds), "done": False}

        def finish(ok):
            if st["done"]:
                return
            st["done"] = True
            try:
                b.destroy()
            except Exception:
                pass
            on_done(ok)

        def tick():
            if st["done"]:
                return
            st["left"] -= 0.1
            if st["left"] <= 0:
                return finish(True)
            c.itemconfigure(left, text=f"Dans {st['left']:.0f} s · Échap pour annuler")
            c.coords(bar, 18, 66, 18 + (W - 36) * st["left"] / seconds, 68)
            b.after(100, tick)
        for item, ok in ((cancel, False), (now, True)):
            c.tag_bind(item, "<Button-1>", lambda _e, ok=ok: finish(ok))
            c.tag_bind(item, "<Enter>", lambda _e: c.configure(cursor="hand2"))
            c.tag_bind(item, "<Leave>", lambda _e: c.configure(cursor=""))
        b.bind("<Escape>", lambda _e: finish(False))
        b.after(50, lambda: (b.focus_force(),))
        tick()
        self.countdown_win = (b, finish)
        return b

    def notify(self, text, seconds=6):
        self.note, self.note_until = text, time.time() + seconds

    CPS = 15.0  # caractères dits par seconde par la voix (edge-tts, vitesse normale), pour faire défiler la bulle

    def follow(self, chunk):
        """La voix commence ce morceau de la réponse : la bulle le montre et le fait défiler en même temps."""
        self.q.put(("_follow", 0, chunk, None))

    def progress(self, now=None):
        from . import orbe
        return orbe.speech_progress(self.spoken, self.CPS, now)

    def spoken_text(self, now=None):
        from . import orbe
        return orbe.spoken_window(self.text, self.progress(now))

    def set(self, state, level=0.0, text=None, detail=None):
        """detail : ce que Jarvis fait (« ouvre une appli ») pour l'état « tool »."""
        self.q.put((state, level, text, detail))

    def _tick(self):
        """Une image, puis la suivante : une erreur de dessin ne fige jamais l'orbe (elle restait bloquée jusqu'au redémarrage)."""
        calm = True
        try:
            self._frame()
            calm = self.state == "idle" and time.time() > max(self.note_until, self.hover_until)
        except Exception:
            if time.time() > self._tick_log:  # au plus une fois par minute dans le journal
                self._tick_log = time.time() + 60
                log.exception("orbe")
        self.t += 0.09 if calm else 0.06
        self.root.after(50 if calm else 33, self._tick)  # au repos : moins d'images, moins de processeur (jeux)

    _tick_log, _screen, _screen_at = 0.0, None, 0.0

    def _follow_screen(self):
        """Écran branché, débranché ou définition changée (jeu, téléviseur) : l'orbe revient dans le coin au lieu d'être hors écran."""
        if time.time() < self._screen_at:
            return
        self._screen_at = time.time() + 2
        size = (self.win.winfo_screenwidth(), self.win.winfo_screenheight())
        if self._screen and size != self._screen:
            self.win.geometry(f"{self.W}x{self.H}+{size[0] - self.W - 24}+{size[1] - self.H - 70}")
        self._screen = size

    def _frame(self):
        self._follow_screen()
        while not self.q.empty():
            s, lvl, txt, det = self.q.get()
            if s == "_follow":  # nouveau morceau dit par la voix
                if self.state == "speaking":
                    self.text, self.spoken = txt, (txt, time.time())
                continue
            if txt is not None or s != "speaking":
                self.spoken = None
            if s == "idle" and self.state == "error" and time.time() < self.error_until:
                continue  # le micro ne cache pas un message d'erreur qu'on n'a pas eu le temps de lire
            self.state, self.level = s, lvl
            self.detail = det or ""
            if s == "error":
                self.error_until = time.time() + ERROR_SECONDS
            if txt is not None:
                self.text = txt
        if self.state == "error" and time.time() >= self.error_until:
            self.state, self.text = "idle", ""
        self.smooth += (self.level - self.smooth) * 0.35
        noting = time.time() < self.note_until
        if self.state == "idle" and not self.show_idle and not noting:
            self.win.withdraw()
            self.text = ""
        elif self.state == "idle":
            self.text = ""
            self.win.deiconify()
            if not (self.layer and self._glass(idle=True)):
                self._draw_idle(orb=self.show_idle)
        else:
            self.win.deiconify()
            if not (self.layer and self._glass(idle=False)):
                self._draw()

    # ---- dessin ----
    def _center(self):
        return self.W - 92, 93

    def _pen(self, cx, y):
        """Petit bouton « ✎ Écrire » sous l'orbe (au survol) : pour commander sans parler."""
        c = self.c
        tid = c.create_text(cx, y, text="✎ Écrire", fill=CYAN, font=("Segoe UI Semibold", 8))
        x0, y0, x1, y1 = c.bbox(tid)
        box = (x0 - 9, y0 - 4, x1 + 9, y1 + 4)
        rid = rounded(c, *box, 9, fill=PANEL, outline=mix(DISC, CYAN, 0.6), width=1)
        c.tag_lower(rid, tid)
        self.pen_box = box

    def _bubble(self, text, right, cy, border, header=None, header_col=CYAN):
        """Bulle de texte arrondie, avec une pointe vers l'orbe ; sa hauteur suit le texte."""
        c = self.c
        left, pad = 6, 14
        width = right - left - 2 * pad
        y_text = cy
        if header:
            hid = c.create_text(left + pad, 0, text=header, fill=header_col, font=("Segoe UI Black", 8), anchor="nw")
        tid = c.create_text((left + right) / 2, y_text, text=text, fill=WHITE, font=("Segoe UI", 10),
                            width=width, justify="center")
        x0, y0, x1, y1 = c.bbox(tid)
        top = y0 - pad - (14 if header else 0)
        bottom = y1 + pad
        top, bottom = max(2, top), min(self.H - 2, bottom)
        if header:
            c.coords(hid, left + pad, top + 9)
        body = rounded(c, left, top, right, bottom, 14, fill=PANEL, outline=border, width=1)
        tail = c.create_polygon(right - 1, cy - 7, right + 9, cy, right - 1, cy + 7, fill=PANEL, outline="")
        c.create_line(right - 1, cy - 7, right + 9, cy, right - 1, cy + 7, fill=border)
        c.tag_lower(tail)
        c.tag_lower(body)
        self.bubble_box = (left, top, right + 9, bottom)
        if self.on_type:  # cliquer sur la bulle = écrire
            c.create_text(right - 10, bottom - 7, text="✎", fill=mix(PANEL, CYAN, 0.7), font=("Segoe UI", 8),
                          anchor="e")

    def _draw_idle(self, orb=True):
        """Petite orbe de veille : respire doucement, réagit au micro, clic = écouter."""
        c, t = self.c, self.t
        c.delete("all")
        self.bubble_box = self.pen_box = None
        cx, cy = self._center()
        if orb and self.on_type and time.time() < self.hover_until:
            self._pen(cx, cy + 52)
        if orb:
            b = 0.5 + 0.5 * math.sin(t * 1.5)
            r = 15 + 3 * b + 12 * self.smooth
            c.create_oval(cx - r - 9, cy - r - 9, cx + r + 9, cy + r + 9, outline=mix(DISC, CYAN, 0.25 + 0.2 * b), width=1)
            c.create_oval(cx - r - 4, cy - r - 4, cx + r + 4, cy + r + 4, fill=DISC, outline=CYAN, width=2)
            for k in range(4):  # cœur en dégradé
                rk = r * (1 - k * 0.22)
                c.create_oval(cx - rk, cy - rk, cx + rk, cy + rk, fill=mix(DISC, CYAN, 0.25 + k * 0.2 + 0.1 * b),
                              outline="")
            c.create_oval(cx - r * .28, cy - r * .28, cx + r * .28, cy + r * .28, fill=WHITE, outline="")
        if time.time() < self.note_until:  # message d'état / erreur temporaire
            self._bubble(self.note, cx - (44 if orb else -60), cy, GOLD)

    def _draw(self):
        c, t = self.c, self.t
        c.delete("all")
        self.bubble_box = self.pen_box = None
        cx, cy = self._center()
        st = self.state
        lvl = self.smooth
        if st == "listening":
            pulse = lvl
        elif st == "speaking":
            pulse = (0.5 + 0.5 * math.sin(t * 6)) * 0.6
        else:
            pulse = 0.25

        # barres du micro autour de l'orbe (seulement à l'écoute)
        if st == "listening":
            for i in range(48):
                a = math.radians(i * 7.5 - 90)
                wob = 0.55 + 0.45 * math.sin(t * 9 + i * 1.7) * math.sin(t * 4.3 + i * 0.6)
                ln = 2 + 10 * lvl * wob
                r0 = 77
                c.create_line(cx + r0 * math.cos(a), cy + r0 * math.sin(a),
                              cx + (r0 + ln) * math.cos(a), cy + (r0 + ln) * math.sin(a),
                              fill=mix(DIM, CYAN, 0.35 + 0.65 * min(1, lvl * 1.5)), width=2)

        # disque de fond et anneau segmenté
        busy, err = st in BUSY, st == "error"
        core = RED if err else CYAN
        if err:  # petite secousse au début de l'erreur
            left = self.error_until - time.time()
            cx += 4 * math.sin(t * 40) * max(0.0, left - (ERROR_SECONDS - 0.6)) / 0.6
        R = 72
        c.create_oval(cx - R - 4, cy - R - 4, cx + R + 4, cy + R + 4, fill=DISC, outline=mix(DISC, core, 0.35), width=1)
        speed = {"thinking": 120, "ai": 70, "tool": 160, "error": 0}.get(st, 25)
        seg = RED if err else GOLD if busy else CYAN
        for i in range(12):
            lit = seg
            if st == "ai":  # l'IA réfléchit : une lumière fait le tour des segments
                lit = mix(seg, DISC, 0.55) if (i - int(t * 8)) % 12 > 2 else mix(seg, WHITE, 0.45)
            c.create_arc(cx - R + 3, cy - R + 3, cx + R - 3, cy + R - 3, start=i * 30 + t * speed, extent=20,
                         style="arc", outline=lit if i % 3 else mix(lit, WHITE, 0.5), width=5)
        R2 = 58
        if st == "tool":  # une action tourne : deux anneaux en sens inverse, comme un engrenage
            c.create_arc(cx - R2, cy - R2, cx + R2, cy + R2, start=-t * 260, extent=120, style="arc",
                         outline=CYAN, width=3)
            c.create_arc(cx - R2, cy - R2, cx + R2, cy + R2, start=-t * 260 + 180, extent=120, style="arc",
                         outline=CYAN, width=3)
            for k in range(8):
                a = math.radians(k * 45 + t * 90)
                c.create_line(cx + 50 * math.cos(a), cy + 50 * math.sin(a), cx + 55 * math.cos(a),
                              cy + 55 * math.sin(a), fill=GOLD, width=3)
        elif st == "ai":  # trois points qui orbitent
            c.create_arc(cx - R2, cy - R2, cx + R2, cy + R2, start=-t * 40, extent=290, style="arc",
                         outline=mix(DISC, CYAN, 0.6), width=2)
            for k in range(3):
                a = t * 2.2 + k * 2.094
                px, py = cx + R2 * math.cos(a), cy + R2 * math.sin(a)
                c.create_oval(px - 4, py - 4, px + 4, py + 4, fill=WHITE if k == 0 else GOLD, outline="")
        else:
            c.create_arc(cx - R2, cy - R2, cx + R2, cy + R2, start=-t * (200 if busy else 0 if err else 40),
                         extent=290, style="arc", outline=RED if err else CYAN if busy else GOLD, width=2)

        # ondes qui partent du centre quand Jarvis parle
        if st == "speaking":
            for k in range(3):
                ph = (t * 0.9 + k / 3) % 1
                rr = 20 + 34 * ph
                c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, outline=mix(CYAN, DISC, ph), width=2)

        # cœur lumineux
        for k in range(6):
            r = (44 - k * 6.5) * (0.82 + 0.35 * pulse)
            c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=mix(DISC, core, 0.18 + k * 0.15), outline="")
        rh = 9 * (0.8 + 0.5 * pulse)
        c.create_oval(cx - rh, cy - rh, cx + rh, cy + rh, fill=WHITE, outline="")

        if err:  # un « ! » à la place du triangle
            c.create_line(cx, cy - 24, cx, cy + 6, fill=WHITE, width=6, capstyle="round")
            c.create_oval(cx - 4, cy + 14, cx + 4, cy + 22, fill=WHITE, outline="")
        else:  # triangle du réacteur (comme le logo)
            pts = []
            for k in range(3):
                a = math.radians(-90 + k * 120)
                pts += [cx + 27 * math.cos(a), cy + 27 * math.sin(a)]
            c.create_polygon(pts, outline=WHITE, fill="", width=3, joinstyle="round")

        # libellé d'état sous l'orbe
        label = (self.detail.upper()[:30] if st == "tool" and self.detail else LABELS.get(st, ""))
        if busy:
            label += "." * (int(t * 4) % 4)
        accent = RED if err else GOLD if busy else CYAN
        c.create_text(cx, cy + 101, text=label, fill=accent, font=("Segoe UI Black", 9))

        if self.text:
            txt = self.spoken_text() if st == "speaking" else (self.text if len(self.text) < 140 else self.text[:137] + "…")
            self._bubble(txt, cx - 100, cy, mix(DISC, RED if err else CYAN, 0.45), HEADERS.get(st), accent)
