"""HUD : petit réacteur animé en bas à droite, visible quand Jarvis écoute, analyse ou parle.
DA : nuit #03060C, cyan #29D8FF, or Stark #FFB547, plasma #E8FBFF."""
import math
import time
import queue
import tkinter as tk

BG = "#010203"  # rendue transparente
CYAN, GOLD, WHITE, DIM = "#29D8FF", "#FFB547", "#E8FBFF", "#12324A"
DISC, PANEL, GREY = "#050C16", "#06111D", "#8FA8B8"
LABELS = {"listening": "À L'ÉCOUTE", "thinking": "ANALYSE", "speaking": "J.A.R.V.I.S."}
HEADERS = {"thinking": "VOUS", "speaking": "JARVIS"}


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


class HUD:
    SIZE = 170

    def __init__(self, root: tk.Tk, on_click=None, show_idle=True):
        self.root = root
        self.on_click = on_click
        self.show_idle = show_idle
        self.idle_until = 0
        self.q = queue.Queue()
        self.state, self.level, self.t, self.text = "idle", 0.0, 0.0, ""
        self.smooth = 0.0  # niveau du micro lissé (évite que l'orbe tremble)
        w = tk.Toplevel(root)
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=BG)
        try:
            w.attributes("-transparentcolor", BG)
        except tk.TclError:
            pass
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        self.W, self.H = 440, self.SIZE + 40
        w.geometry(f"{self.W}x{self.H}+{sw - self.W - 24}+{sh - self.H - 70}")
        self.c = tk.Canvas(w, width=self.W, height=self.H, bg=BG, highlightthickness=0)
        self.c.pack()
        self.c.bind("<Button-1>", lambda e: self.on_click and self.on_click())
        self.c.configure(cursor="hand2")
        self.win = w
        w.withdraw()
        self._tick()

    note, note_until = "", 0.0

    def notify(self, text, seconds=6):
        self.note, self.note_until = text, time.time() + seconds

    def set(self, state, level=0.0, text=None):
        self.q.put((state, level, text))

    def _tick(self):
        while not self.q.empty():
            s, lvl, txt = self.q.get()
            self.state, self.level = s, lvl
            if txt is not None:
                self.text = txt
        self.smooth += (self.level - self.smooth) * 0.35
        noting = time.time() < self.note_until
        if self.state == "idle" and not self.show_idle and not noting:
            self.win.withdraw()
            self.text = ""
        elif self.state == "idle":
            self.text = ""
            self.win.deiconify()
            self._draw_idle(orb=self.show_idle)
        else:
            self.win.deiconify()
            self._draw()
        self.t += 0.06
        self.root.after(33, self._tick)

    # ---- dessin ----
    def _center(self):
        return self.W - 92, 93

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

    def _draw_idle(self, orb=True):
        """Petite orbe de veille : respire doucement, réagit au micro, clic = écouter."""
        c, t = self.c, self.t
        c.delete("all")
        cx, cy = self._center()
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
        R = 72
        c.create_oval(cx - R - 4, cy - R - 4, cx + R + 4, cy + R + 4, fill=DISC, outline=mix(DISC, CYAN, 0.35), width=1)
        speed = 120 if st == "thinking" else 25
        seg = GOLD if st == "thinking" else CYAN
        for i in range(12):
            c.create_arc(cx - R + 3, cy - R + 3, cx + R - 3, cy + R - 3, start=i * 30 + t * speed, extent=20,
                         style="arc", outline=seg if i % 3 else mix(seg, WHITE, 0.5), width=5)
        R2 = 58
        c.create_arc(cx - R2, cy - R2, cx + R2, cy + R2, start=-t * (200 if st == "thinking" else 40),
                     extent=290, style="arc", outline=CYAN if st == "thinking" else GOLD, width=2)

        # ondes qui partent du centre quand Jarvis parle
        if st == "speaking":
            for k in range(3):
                ph = (t * 0.9 + k / 3) % 1
                rr = 20 + 34 * ph
                c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, outline=mix(CYAN, DISC, ph), width=2)

        # cœur lumineux
        for k in range(6):
            r = (44 - k * 6.5) * (0.82 + 0.35 * pulse)
            c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=mix(DISC, CYAN, 0.18 + k * 0.15), outline="")
        rh = 9 * (0.8 + 0.5 * pulse)
        c.create_oval(cx - rh, cy - rh, cx + rh, cy + rh, fill=WHITE, outline="")

        # triangle du réacteur (comme le logo)
        pts = []
        for k in range(3):
            a = math.radians(-90 + k * 120)
            pts += [cx + 27 * math.cos(a), cy + 27 * math.sin(a)]
        c.create_polygon(pts, outline=WHITE, fill="", width=3, joinstyle="round")

        # libellé d'état sous l'orbe
        label = LABELS.get(st, "")
        if st == "thinking":
            label += "." * (int(t * 4) % 4)
        c.create_text(cx, cy + 101, text=label, fill=GOLD if st == "thinking" else CYAN,
                      font=("Segoe UI Black", 9))

        if self.text:
            txt = self.text if len(self.text) < 140 else self.text[:137] + "…"
            self._bubble(txt, cx - 100, cy, mix(DISC, CYAN, 0.45), HEADERS.get(st),
                         GOLD if st == "thinking" else CYAN)
