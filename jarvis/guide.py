"""Premier lancement guidé : 5 petites étapes au lieu de la grande page des Réglages.

1. Prénom  2. Clé Groq (gratuite, vérifiée)  3. Micro (la barre doit bouger)
4. Mot de réveil (on l'essaie pour de vrai)  5. Voix de Jarvis (+ apprendre ma voix, facultatif)
Puis un récapitulatif avec des exemples. Tout le reste (mails, agenda, Discord…) reste dans les Réglages.
"""
import logging
import threading
import tkinter as tk
import webbrowser
from tkinter import ttk

import requests

from . import config
from .settings import BG, CARD, CYAN, FIELD, GOLD, GREEN, GREY, LINE, RED, WHITE, front_then_normal, list_mics

log = logging.getLogger("jarvis")

VOICES = [("fr-FR-HenriNeural", "Henri (homme, défaut)"), ("fr-FR-RemyMultilingualNeural", "Rémy (homme)"),
          ("fr-FR-DeniseNeural", "Denise (femme)"), ("fr-FR-VivienneMultilingualNeural", "Vivienne (femme)"),
          ("en-GB-RyanNeural", "Ryan (anglais britannique, façon film)")]
STEPS = ["Bienvenue", "Clé gratuite", "Micro", "Mot de réveil", "Voix"]
EXEMPLES = ["« Hey Jarvis, ouvre Discord »", "« Mets du Stromae »", "« Rappelle-moi dans 20 minutes de sortir le linge »",
            "« Quel temps fait-il demain ? »", "« Qu'est-ce que tu sais faire ? »"]


def check_key(key: str):
    """(ok, message, joignable) : la clé Groq est-elle acceptée ?"""
    key = (key or "").strip()
    if not key:
        return False, "Collez votre clé (elle commence par gsk_).", True
    try:
        r = requests.get("https://api.groq.com/openai/v1/models", timeout=10, headers={"Authorization": f"Bearer {key}"})
    except Exception as e:
        return False, f"Pas d'internet ? ({e.__class__.__name__})", False
    if r.ok:
        return True, "✓ Clé valide.", True
    return False, f"✗ Clé refusée ({r.status_code}) : recopiez-la en entier.", True


class Guide:
    def __init__(self, root, cfg, on_done=None):
        self.cfg, self.on_done = cfg, on_done
        self.step, self.done = 0, {}
        self.level, self.peak, self.stream = 0.0, 0.0, None
        self.key_ok = bool(cfg.get("groq_api_key"))
        self.offline_ok = False
        w = self.w = tk.Toplevel(root)
        w.title("J.A.R.V.I.S. — Bienvenue")
        w.configure(bg=BG)
        w.resizable(False, False)
        try:
            w.iconbitmap(str(config.resource("assets/jarvis.ico")))
        except Exception:
            pass
        W, H = 560, 560
        w.geometry(f"{W}x{H}+{(w.winfo_screenwidth() - W) // 2}+{max(10, (w.winfo_screenheight() - H) // 2 - 30)}")
        front_then_normal(w)
        w.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style(w)
        style.theme_use("clam")
        style.configure("J.TCombobox", fieldbackground=FIELD, background=FIELD, foreground=WHITE,
                        arrowcolor=CYAN, bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD, padding=4)
        style.map("J.TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", WHITE)])
        w.option_add("*TCombobox*Listbox.background", FIELD)
        w.option_add("*TCombobox*Listbox.foreground", WHITE)
        # en-tête : titre + points d'étapes
        head = tk.Frame(w, bg=BG); head.pack(fill="x", padx=28, pady=(18, 6))
        tk.Label(head, text="J.A.R.V.I.S.", fg=WHITE, bg=BG, font=("Segoe UI Black", 18)).pack(side="left")
        self.dots = tk.Frame(head, bg=BG); self.dots.pack(side="right")
        tk.Frame(w, bg=LINE, height=1).pack(fill="x")
        # bas : boutons
        bar = tk.Frame(w, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        bar.pack(side="bottom", fill="x")
        self.next_b = self._btn(bar, "Suivant", self.next, CYAN, big=True)
        self.next_b.pack(side="right", padx=16, pady=10)
        self.skip_b = self._btn(bar, "Passer", self.skip, GREY)
        self.back_b = self._btn(bar, "Retour", self.back, GREY)
        self.back_b.pack(side="left", padx=16, pady=10)
        self.body = tk.Frame(w, bg=BG); self.body.pack(fill="both", expand=True, padx=28, pady=14)
        # valeurs gardées d'une étape à l'autre
        self.v_name = tk.StringVar(value=cfg.get("user_name") or "")
        self.v_key = tk.StringVar(value=cfg.get("groq_api_key") or "")
        self.v_wake = tk.StringVar(value=cfg.get("wake_word") or "Hey Jarvis")
        self.mics = list_mics()
        self.mic_names = ["Micro par défaut de Windows"] + [n for _, n in self.mics]
        cur = cfg.get("input_device")
        self.mic_idx = next((k + 1 for k, (i, _) in enumerate(self.mics) if i == cur), 0)
        self.voice_idx = next((k for k, (v, _) in enumerate(VOICES) if v == cfg.get("voice")), 0)
        self.show()

    # ------------------------------------------------------------ outils d'affichage
    def _btn(self, parent, text, cmd, color=CYAN, big=False):
        b = tk.Button(parent, text=text, command=cmd, bg=color, fg=BG, activebackground=WHITE, activeforeground=BG,
                      relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                      font=("Segoe UI Black" if big else "Segoe UI Semibold", 11 if big else 9),
                      padx=26 if big else 12, pady=8 if big else 4)
        b.bind("<Enter>", lambda e: b.config(bg=WHITE))
        b.bind("<Leave>", lambda e: b.config(bg=b._color))
        b._color = color
        return b

    def _title(self, big, small=""):
        tk.Label(self.body, text=big, fg=WHITE, bg=BG, font=("Segoe UI Black", 15), anchor="w",
                 justify="left", wraplength=500).pack(fill="x")
        if small:
            tk.Label(self.body, text=small, fg=GREY, bg=BG, font=("Segoe UI", 10), anchor="w", justify="left",
                     wraplength=500).pack(fill="x", pady=(4, 12))

    def _field(self, var, show=None):
        e = tk.Entry(self.body, textvariable=var, bg=FIELD, fg=WHITE, insertbackground=CYAN, relief="flat",
                     font=("Segoe UI", 12), highlightthickness=1, highlightbackground=LINE, highlightcolor=CYAN, show=show)
        e.pack(fill="x", ipady=7)
        return e

    def _status(self, text="", fg=GREY):
        lb = tk.Label(self.body, text=text, fg=fg, bg=BG, font=("Segoe UI", 10), anchor="w", justify="left",
                      wraplength=500)
        lb.pack(fill="x", pady=(8, 0))
        return lb

    def _ui(self, fn):
        try:
            if self.w.winfo_exists():
                self.w.after(0, fn)
        except Exception:
            pass

    # ------------------------------------------------------------ navigation
    def show(self):
        self._stop_mic()
        for c in self.body.winfo_children():
            c.destroy()
        for c in self.dots.winfo_children():
            c.destroy()
        for i, name in enumerate(STEPS + ["Prêt"]):
            col = CYAN if i == self.step else (GREEN if i < self.step else LINE)
            tk.Label(self.dots, text="●", fg=col, bg=BG, font=("Segoe UI", 12)).pack(side="left", padx=2)
        self.skip_b.pack_forget()
        self.back_b.config(state="normal" if self.step else "disabled")
        self.next_b.config(text="Terminer" if self.step == len(STEPS) else "Suivant")
        [self.s_welcome, self.s_key, self.s_mic, self.s_wake, self.s_voice, self.s_end][self.step]()

    def next(self):
        if self.step == 1 and not self.key_ok and not self.offline_ok:
            return self.verify_key(then_next=True)
        if self.step == 0:
            self.done["name"] = bool(self.v_name.get().strip())
        if self.step == len(STEPS):
            return self.finish()
        self.step += 1
        self.show()

    def skip(self):
        self.step += 1
        self.show()

    def back(self):
        if self.step:
            self.step -= 1
            self.show()

    # ------------------------------------------------------------ étapes
    def s_welcome(self):
        self._title("Bonjour ! Configurons Jarvis en 1 minute.",
                    "5 petites étapes. Tout le reste (mails, agenda, téléphone…) pourra se régler plus tard.")
        tk.Label(self.body, text="COMMENT DOIS-JE VOUS APPELER ?", fg=CYAN, bg=BG,
                 font=("Segoe UI Semibold", 8), anchor="w").pack(fill="x", pady=(10, 3))
        e = self._field(self.v_name)
        e.focus_set()
        self._status("Votre prénom, « Monsieur », « Boss »… Laissez vide pour « Monsieur ».")

    def s_key(self):
        self._title("Votre clé gratuite (le cerveau de Jarvis)",
                    "1. Cliquez sur « Obtenir ma clé » et connectez-vous avec Google.\n"
                    "2. Cliquez sur « Create API Key », puis copiez la clé (gsk_…).\n"
                    "3. Collez-la ci-dessous. Elle reste chiffrée sur ce PC.")
        row = tk.Frame(self.body, bg=BG); row.pack(fill="x", pady=(0, 8))
        self._btn(row, "Obtenir ma clé", lambda: webbrowser.open("https://console.groq.com/keys"), GOLD).pack(side="left")
        self._btn(row, "Vérifier", lambda: self.verify_key(False)).pack(side="left", padx=8)
        self.key_e = self._field(self.v_key, "•")
        self.key_e.focus_set()
        self.key_st = self._status("✓ Clé déjà enregistrée." if self.key_ok else "", GREEN)
        self.v_key.trace_add("write", lambda *a: setattr(self, "key_ok", False))

    def verify_key(self, then_next=False):
        self.key_st.config(text="Vérification…", fg=GREY)
        key = self.v_key.get()

        def run():
            ok, msg, reachable = check_key(key)
            self.key_ok = ok

            def show():
                if not self.w.winfo_exists():
                    return
                self.key_st.config(text=msg if reachable else msg + " Vous pouvez continuer, elle sera vérifiée plus tard.",
                                   fg=GREEN if ok else (GOLD if not reachable else RED))
                if not reachable and key.strip():
                    self.offline_ok = True
                if then_next and (ok or self.offline_ok) and self.step == 1:
                    self.step += 1
                    self.show()
            self._ui(show)
        threading.Thread(target=run, daemon=True).start()

    def s_mic(self):
        self._title("Votre micro", "Parlez normalement : la barre doit bouger et devenir verte.")
        self.mic_cb = ttk.Combobox(self.body, values=self.mic_names, state="readonly", style="J.TCombobox",
                                   font=("Segoe UI", 10))
        self.mic_cb.current(self.mic_idx)
        self.mic_cb.pack(fill="x", ipady=4)
        self.mic_cb.bind("<<ComboboxSelected>>", lambda e: (setattr(self, "mic_idx", self.mic_cb.current()),
                                                           setattr(self, "peak", 0.0), self._start_mic()))
        self.meter = tk.Canvas(self.body, height=14, bg=FIELD, highlightthickness=0)
        self.meter.pack(fill="x", pady=(14, 0))
        self.mic_st = self._status("En attente de votre voix…")
        self.skip_b.pack(side="right", pady=10)
        self.peak = 0.0
        self._start_mic()
        self._draw()

    def device(self):
        return None if self.mic_idx <= 0 else self.mics[self.mic_idx - 1][0]

    def _start_mic(self):
        self._stop_mic()
        try:
            import numpy as np
            import sounddevice as sd

            def cb(data, frames, t, status):
                self.level = min(1.0, float(np.sqrt(np.mean(data.astype(np.float32) ** 2))) / 3000)
                self.peak = max(self.peak, self.level)
            self.stream = sd.InputStream(device=self.device(), samplerate=16000, channels=1, dtype="int16", callback=cb)
            self.stream.start()
        except Exception as e:
            self.stream, self.level = None, -1
            log.info("guide : micro %s", e)

    def _stop_mic(self):
        if self.stream:
            try:
                self.stream.close()
            except Exception:
                pass
        self.stream = None

    def _draw(self):
        if self.step != 2 or not self.w.winfo_exists() or not self.meter.winfo_exists():
            return
        c = self.meter
        c.delete("all")
        wd = c.winfo_width() or 500
        if self.level < 0:
            self.mic_st.config(text="✗ Ce micro ne marche pas : choisissez-en un autre dans la liste.", fg=RED)
        else:
            c.create_rectangle(0, 0, int(wd * self.level), 14, fill=GREEN if self.level > .08 else CYAN, width=0)
            if self.peak > .08:
                self.done["mic"] = True
                self.mic_st.config(text="✓ Je vous entends bien.", fg=GREEN)
        self.w.after(60, self._draw)

    def s_wake(self):
        from . import wake
        self._title("Le mot pour me réveiller",
                    "« Hey Jarvis » est le plus fiable. Vous pouvez en taper un autre (« Ordinateur », « Vendredi »…).")
        row = tk.Frame(self.body, bg=BG); row.pack(fill="x")
        cb = ttk.Combobox(row, textvariable=self.v_wake, values=wake.CHOICES, style="J.TCombobox", font=("Segoe UI", 10))
        cb.pack(side="left", fill="x", expand=True, ipady=4)
        self.try_b = self._btn(row, "Essayer", self.try_wake)
        self.try_b.pack(side="left", padx=(8, 0))
        self.wake_st = self._status("Cliquez sur « Essayer » puis dites le mot (8 secondes).")
        self.skip_b.pack(side="right", pady=10)

    def try_wake(self):
        """Écoute 8 s avec le vrai détecteur : on sait tout de suite si le mot est bien entendu."""
        name = self.v_wake.get().strip() or "Hey Jarvis"
        self.wake_st.config(text=f"Préparation de « {name} »…", fg=GREY)
        self.try_b.config(state="disabled")
        dev = self.device()

        def run():
            msg, col = "", GREY
            try:
                import sounddevice as sd
                from . import wake
                if not wake.builtin(name):
                    ok, m = wake.check(self.cfg, name)
                    if not ok:
                        raise ValueError(m.lstrip("✗ "))
                det = wake.Detector(dict(self.cfg, wake_word=name))
                if det.name != name and not wake.builtin(name):
                    raise ValueError(getattr(det, "error", "mot impossible"))
                self._ui(lambda: self.wake_st.config(text=f"● Dites « {name} » maintenant…", fg=RED))
                thr = self.cfg.get("wake_threshold", 0.35)
                heard = False
                with sd.InputStream(device=dev, samplerate=16000, channels=1, dtype="int16", blocksize=1280) as st:
                    for _ in range(100):  # 8 s
                        data, _ = st.read(1280)
                        if det.feed(data[:, 0]) >= thr:
                            heard = True
                            break
                if heard:
                    self.done["wake"] = True
                    msg, col = f"✓ « {name} » bien entendu !", GREEN
                else:
                    msg, col = "Pas entendu. Rapprochez-vous du micro et réessayez, ou gardez « Hey Jarvis ».", GOLD
            except Exception as e:
                msg, col = f"✗ {e}", RED
            self._ui(lambda: (self.wake_st.config(text=msg, fg=col), self.try_b.config(state="normal")))
        threading.Thread(target=run, daemon=True).start()

    def s_voice(self):
        self._title("Ma voix", "Choisissez comment je vous parle.")
        row = tk.Frame(self.body, bg=BG); row.pack(fill="x")
        self.voice_cb = ttk.Combobox(row, values=[n for _, n in VOICES], state="readonly", style="J.TCombobox",
                                     font=("Segoe UI", 10))
        self.voice_cb.current(self.voice_idx)
        self.voice_cb.pack(side="left", fill="x", expand=True, ipady=4)
        self.voice_cb.bind("<<ComboboxSelected>>", lambda e: setattr(self, "voice_idx", self.voice_cb.current()))
        self._btn(row, "Écouter", self.listen).pack(side="left", padx=(8, 0))
        tk.Label(self.body, text="N'OBÉIR QU'À MOI (FACULTATIF)", fg=CYAN, bg=BG, font=("Segoe UI Semibold", 8),
                 anchor="w").pack(fill="x", pady=(22, 3))
        tk.Label(self.body, text="Jarvis apprend votre voix (3 phrases à lire) et ignore la télé et les autres. "
                                 "L'empreinte reste sur ce PC.", fg=GREY, bg=BG, font=("Segoe UI", 10), anchor="w",
                 justify="left", wraplength=500).pack(fill="x")
        self._btn(self.body, "Apprendre ma voix", self.learn).pack(anchor="w", pady=(8, 0))
        self.voice_st = self._status()
        self.skip_b.pack(side="right", pady=10)

    def listen(self):
        v = VOICES[self.voice_idx][0]
        name = self.v_name.get().strip() or "Monsieur"

        def run():
            from .voice import Voice
            fake = type("V", (), {})()
            fake.cfg = dict(self.cfg, voice=v)
            fake.speaking, fake.stop_speech = threading.Event(), threading.Event()
            fake.on_state = lambda *a: None
            try:
                Voice.speak(fake, f"Bonjour {name}. Je suis Jarvis, à votre service.")
            except Exception as e:
                self._ui(lambda: self.voice_st.config(text=f"Voix indisponible : {e}", fg=RED))
        threading.Thread(target=run, daemon=True).start()

    def learn(self):
        if getattr(self, "_learning", False):
            return
        self._learning = True
        dev = self.device()
        ui = lambda t, c=GREY: self._ui(lambda: self.voice_st.config(text=t, fg=c))  # noqa: E731

        def run():
            import time
            import numpy as np
            import sounddevice as sd
            from . import voiceid
            try:
                if not voiceid.ready():
                    voiceid.download(lambda p: ui(f"Téléchargement (~26 Mo)… {int(p * 100)} %"))
                clips = []
                for i, line in enumerate(voiceid.LINES, 1):
                    ui(f"Phrase {i}/3 — préparez-vous :\n« {line} »", GOLD)
                    time.sleep(1.5)
                    ui(f"● Phrase {i}/3 — LISEZ À VOIX HAUTE :\n« {line} »", RED)
                    rec = sd.rec(int(5 * 16000), samplerate=16000, channels=1, dtype="int16", device=dev)
                    sd.wait()
                    clips.append(np.asarray(rec).ravel())
                voiceid.enroll(clips)
                self.done["voiceid"] = True
                ui("✓ Voix apprise : je n'obéis plus qu'à vous.", GREEN)
            except Exception as e:
                ui(f"✗ {e}. Vous pourrez réessayer dans les Réglages.", RED)
            self._learning = False
        threading.Thread(target=run, daemon=True).start()

    def s_end(self):
        name = self.v_name.get().strip() or "Monsieur"
        wake_name = self.v_wake.get().strip() or "Hey Jarvis"
        self._title(f"C'est prêt, {name} !")
        rows = [(self.key_ok or self.offline_ok, "Clé gratuite enregistrée"),
                (self.done.get("mic"), "Micro vérifié"),
                (self.done.get("wake"), f"Mot de réveil : « {wake_name} »" + ("" if self.done.get("wake") else " (pas essayé)")),
                (self.done.get("voiceid"), "Voix apprise" if self.done.get("voiceid") else "Voix pas apprise (facultatif)")]
        for ok, txt in rows:
            r = tk.Frame(self.body, bg=BG); r.pack(fill="x", pady=1)
            tk.Label(r, text="✓" if ok else "○", fg=GREEN if ok else GREY, bg=BG, font=("Segoe UI Black", 11),
                     width=2).pack(side="left")
            tk.Label(r, text=txt, fg=WHITE, bg=BG, font=("Segoe UI", 10), anchor="w").pack(side="left")
        tk.Label(self.body, text="ESSAYEZ :", fg=CYAN, bg=BG, font=("Segoe UI Semibold", 8), anchor="w"
                 ).pack(fill="x", pady=(16, 3))
        ex = [e.replace("Hey Jarvis", wake_name) for e in EXEMPLES]
        tk.Label(self.body, text="\n".join(ex), fg=WHITE, bg=BG, font=("Segoe UI", 10), anchor="w",
                 justify="left").pack(fill="x")
        tk.Label(self.body, text="Mails, agenda, téléphone, trajets… : clic droit sur l'icône près de l'horloge → "
                                 "Réglages. Vous pouvez aussi cliquer sur l'orbe pour écrire au lieu de parler.",
                 fg=GREY, bg=BG, font=("Segoe UI", 9), anchor="w", justify="left", wraplength=500
                 ).pack(fill="x", pady=(14, 0))

    # ------------------------------------------------------------ fin
    def values(self) -> dict:
        return {"user_name": self.v_name.get().strip() or "Monsieur", "groq_api_key": self.v_key.get().strip(),
                "input_device": self.device(), "wake_word": self.v_wake.get().strip() or "Hey Jarvis",
                "voice": VOICES[self.voice_idx][0]}

    def finish(self):
        self._stop_mic()
        self.cfg.update(self.values())
        config.save(self.cfg)
        log.info("premier lancement guidé terminé (%s)", ", ".join(k for k, v in self.done.items() if v) or "rien d'essayé")
        self.w.destroy()
        if self.on_done:
            self.on_done(True)

    def close(self):
        self._stop_mic()
        self.w.destroy()
        if self.on_done:
            self.on_done(False)
