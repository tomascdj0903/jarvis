"""Assistant de configuration (premier lancement) et fenêtre Réglages.
Vérifie aussi ce qui manque sur le PC et propose de le régler."""
import logging
import socket
import threading
import tkinter as tk
import webbrowser
from tkinter import ttk

import requests

from . import config

BG, CARD, CYAN, GOLD, WHITE, GREY, RED, GREEN = (
    "#03060C", "#07101C", "#29D8FF", "#FFB547", "#E8FBFF", "#8FA8B8", "#FF6B6B", "#4ADE80")
FIELD, LINE = "#0B1A2B", "#12324A"  # fond des champs, liserés
WRAP = 470  # largeur des textes dans les cartes


def front_then_normal(w, ms=800, force=False):
    """Fenêtre de Jarvis (Réglages, « Ce que je sais faire ») : devant à l'ouverture, puis fenêtre NORMALE,
    qui passe derrière quand on change d'appli, et reste dans la barre des tâches pour la retrouver."""
    try:
        import ctypes
        import os
        if os.name == "nt":
            w.update_idletasks()
            u = ctypes.windll.user32
            hwnd = u.GetParent(w.winfo_id())
            ex = u.GetWindowLongW(hwnd, -20)
            u.SetWindowLongW(hwnd, -20, (ex | 0x40000) & ~0x80)  # WS_EX_APPWINDOW, pas WS_EX_TOOLWINDOW
            if force:  # déjà ouverte, cachée derrière une autre appli : Windows doit accepter de la remettre devant
                from .actions import _force_front
                _force_front(hwnd)
    except Exception:
        pass
    w.attributes("-topmost", True)
    w.lift()
    try:
        w.focus_force()
    except Exception:
        pass
    w.after(ms, lambda: w.winfo_exists() and w.attributes("-topmost", False))


class Bulle:
    """Petite bulle d'aide qui s'ouvre au survol (ou au clic) d'un « ? » et se ferme quand la souris part."""

    def __init__(self, widget, text):
        self.widget, self.text, self.tip = widget, text, None
        widget.bind("<Enter>", lambda e: self.show())
        widget.bind("<Leave>", lambda e: self.hide())
        widget.bind("<Button-1>", lambda e: self.hide() if self.tip else self.show())

    def show(self):
        if self.tip or not self.text:
            return
        x = self.widget.winfo_rootx() + 18
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        t = self.tip = tk.Toplevel(self.widget)
        t.overrideredirect(True)
        t.attributes("-topmost", True)  # au-dessus des Réglages, seulement le temps du survol
        t.configure(bg=CYAN)
        tk.Label(t, text=self.text, justify="left", wraplength=340, bg=CARD, fg=WHITE, font=("Segoe UI", 9),
                 padx=10, pady=8).pack(padx=1, pady=1)
        t.update_idletasks()
        sw = t.winfo_screenwidth()
        t.geometry(f"+{min(x, sw - t.winfo_width() - 10)}+{y}")

    def hide(self):
        if self.tip:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None


# bulle « ? » de chaque réglage (clé = début du titre du réglage)
AIDE = {
    "CLÉ GROQ": "C'est le cerveau de Jarvis (gratuit). « Obtenir » → connectez-vous avec Google → « Create API Key » "
                "→ copiez la clé (gsk_…) ici, puis « Tester ». Chaque personne a SA clé : elle reste chiffrée sur ce PC.",
    "CLÉS DE SECOURS": "Facultatif. Si Groq est saturé (trop de questions dans la minute), Jarvis passe tout seul sur "
                       "Gemini (gratuit, compte Google). Recommandé : ça évite les « je n'arrive pas à réfléchir ».",
    "COMMENT DOIS-JE": "Le nom que Jarvis utilise pour vous parler : votre prénom, « Monsieur », « Boss »…",
    "VOTRE VILLE": "Pour la météo. Laissez vide : Jarvis devine la ville d'après la connexion internet.",
    "LANGUE": "La langue dans laquelle Jarvis vous répond.",
    "CARACTÈRE": "Le ton de Jarvis. « Cash » vanne et peut parler cru ; « Poli » vouvoie comme un majordome.",
    "MOT DE RÉVEIL": "Le mot qui réveille Jarvis. « Hey Jarvis » est le plus fiable. Vous pouvez taper un autre nom "
                     "(« Ordinateur », « Vendredi »…) puis « Tester » : petit modèle hors ligne téléchargé une fois. "
                     "« Jarvis » au début d'une phrase marche toujours.",
    "SIGNALER UN PROBLÈME": "Envoie les dernières lignes du journal de Jarvis (ce qu'il a entendu, fait, et les "
                            "erreurs), avec votre message. Clés, mots de passe, mails et numéros sont masqués avant "
                            "l'envoi. Vous pouvez aussi dire « Jarvis, signale un problème ».",
    "RECONNAÎTRE MA VOIX": "Jarvis apprend votre voix en 20 secondes et ignore ensuite la télé, les vidéos et les "
                           "autres personnes. L'empreinte reste sur ce PC, jamais envoyée.",
    "TRANSCRIPTION": "Comment Jarvis transforme votre voix en texte. « Auto » est le meilleur choix : en ligne quand "
                     "c'est possible, sur le PC sinon.",
    "VOIX DE JARVIS": "La voix avec laquelle Jarvis parle. « Écouter » pour l'essayer.",
    "OÙ LANCER": "Le site ou l'appli utilisé quand vous dites « mets du… » sans préciser où.",
    "DOMICILE": "Votre adresse, pour « combien de temps pour aller au lycée ? ». Chiffrée sur ce PC.",
    "TRAVAIL": "Adresse du travail, pour les temps de trajet. Facultatif.",
    "ÉCOLE": "Adresse du collège, lycée ou de la fac : « comment je vais à l'école en bus ? ».",
    "AUTRES LIEUX": "Un lieu par ligne, sous la forme « nom = adresse ». Ex. : « piscine = 3 rue du Port, Nice ».",
    "ADRESSE MAIL": "La boîte que Jarvis lit quand vous demandez « j'ai des nouveaux mails ? ». Lecture seule : il "
                    "n'envoie et n'efface jamais rien.",
    "MOT DE PASSE D'APPLICATION": "PAS votre mot de passe habituel : un code spécial de 16 lettres. Gmail : « Créer » → "
                                  "nom « Jarvis » → copiez le code. Il faut la validation en 2 étapes de Google.",
    "AGENDA": "Google Agenda : « Ouvrir » → votre agenda à gauche → ⋮ → « Paramètres et partage » → tout en bas, "
              "« Adresse secrète au format iCal » → copiez. Lecture seule.",
    "EMPLOI DU TEMPS PRONOTE": "Le lien iCal de votre emploi du temps. Pronote (site ou appli) → « Emploi du temps » → "
                               "icône iCal (calendrier) → « Copier le lien ». Si l'icône n'existe pas, votre "
                               "établissement ne l'a pas activée : demandez-la à la vie scolaire.",
    "CLÉ DU PLANNING DES COURS": "La clé personnelle donnée par votre professeur (elle commence par pp_). Elle sert "
                                 "seulement à voir vos créneaux, réserver ou annuler VOTRE cours et lire vos notions "
                                 "pour réviser. Chiffrée sur ce PC.",
    "ADRESSE DE LA PAGE DES DEVOIRS": "Le lien de la page « Mes devoirs » de Planning partagé. Jarvis l'envoie chaque "
                                      "jour sur Discord à l'heure choisie.",
}


def _aide(title):
    t = title.upper()
    return next((v for k, v in AIDE.items() if t.startswith(k)), None)


def list_mics():
    """[(index, nom)] des micros d'entrée, sans doublons d'API audio."""
    import sounddevice as sd
    out, seen = [], set()
    try:
        apis = sd.query_hostapis()
        pref = next((i for i, a in enumerate(apis) if "MME" in a["name"]), None)
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0 and (pref is None or d["hostapi"] == pref):
                name = d["name"].strip()
                if name not in seen and "mappeur" not in name.lower() and "mapper" not in name.lower():
                    seen.add(name)
                    out.append((i, name))
    except Exception:
        pass
    return out


def checks(cfg):
    """Diagnostic : [(ok, libellé, action_texte, action_fn)]."""
    res = []
    try:
        socket.create_connection(("api.groq.com", 443), timeout=4).close()
        res.append((True, "Connexion internet", None, None))
    except OSError:
        res.append((False, "Pas d'accès internet (l'IA et la voix en ont besoin)", None, None))
    mics = list_mics()
    res.append((bool(mics), f"Micros détectés : {len(mics)}" if mics else "Aucun micro détecté",
                "Réglages micro Windows", lambda: webbrowser.open("ms-settings:privacy-microphone")))
    from . import actions
    if not actions._APPS:
        actions.scan_apps()
    has_spotify = any("spotify" in k for k in actions._APPS)
    res.append((has_spotify, "Spotify installé" if has_spotify else "Spotify non installé (facultatif)",
                None if has_spotify else "Installer Spotify",
                None if has_spotify else (lambda: webbrowser.open("ms-windows-store://pdp/?productid=9NCBCSZSJRSB"))))
    try:  # IA locale de secours (sans internet), facultative
        tags = requests.get("http://127.0.0.1:11434/api/tags", timeout=1).json().get("models", [])
        names = [m["name"] for m in tags if "embed" not in m.get("name", "")]
        res.append((bool(names), f"IA locale Ollama prête ({names[0]}) : secours sans internet" if names
                    else "Ollama installé mais sans modèle (ex. : ollama pull qwen2.5:3b)", None, None))
    except Exception:
        res.append((False, "IA locale Ollama non installée (facultatif : secours sans internet)", "Installer Ollama",
                    lambda: webbrowser.open("https://ollama.com/download")))
    return res


class Wizard:
    """Fenêtre en 1 page : clé, nom, micro (avec vu-mètre), options, diagnostic."""

    def __init__(self, root, cfg, first_run=True, on_done=None):
        self.cfg, self.on_done, self.first_run = cfg, on_done, first_run
        w = self.w = tk.Toplevel(root)
        w.title("J.A.R.V.I.S. — " + ("Bienvenue" if first_run else "Réglages"))
        w.configure(bg=BG)
        w.resizable(True, True)
        w.minsize(520, 420)
        try:
            w.iconbitmap(str(config.resource("assets/jarvis.ico")))
        except Exception:
            pass
        W = 600
        H = min(900, w.winfo_screenheight() - 100)  # jamais plus haut que l'écran
        w.geometry(f"{W}x{H}+{(w.winfo_screenwidth()-W)//2}+{max(10, (w.winfo_screenheight()-H)//2 - 30)}")
        front_then_normal(w)  # devant à l'ouverture, puis fenêtre normale : passe derrière quand on change d'appli
        style = ttk.Style(w)
        style.theme_use("clam")
        style.configure("J.TCombobox", fieldbackground=FIELD, background=FIELD, foreground=WHITE,
                        arrowcolor=CYAN, bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD, padding=4)
        style.map("J.TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", WHITE)],
                  selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", WHITE)],
                  bordercolor=[("focus", CYAN)])
        w.option_add("*TCombobox*Listbox.background", FIELD)
        w.option_add("*TCombobox*Listbox.foreground", WHITE)
        w.option_add("*TCombobox*Listbox.selectBackground", CYAN)
        w.option_add("*TCombobox*Listbox.selectForeground", BG)
        style.configure("J.Vertical.TScrollbar", background=LINE, troughcolor=BG, bordercolor=BG,
                        arrowcolor=CYAN, lightcolor=LINE, darkcolor=LINE, gripcount=0)
        style.map("J.Vertical.TScrollbar", background=[("active", CYAN)])
        self.level = 0.0
        self.stream = None

        # ---- en-tête : logo + titre + version ----
        head = tk.Frame(w, bg=BG); head.pack(fill="x", padx=28, pady=(16, 10))
        try:
            self._logo = tk.PhotoImage(file=str(config.resource("assets/logo.png"))).subsample(8, 8)
            tk.Label(head, image=self._logo, bg=BG).pack(side="left", padx=(0, 12))
        except Exception:
            pass
        ttl = tk.Frame(head, bg=BG); ttl.pack(side="left", fill="x")
        tk.Label(ttl, text="J.A.R.V.I.S.", fg=WHITE, bg=BG, font=("Segoe UI Black", 20), anchor="w").pack(fill="x")
        from . import __version__
        tk.Label(ttl, text=("Configurons votre assistant — 1 minute" if first_run else "Réglages")
                 + f"  ·  v{__version__}", fg=CYAN, bg=BG, font=("Segoe UI", 10), anchor="w").pack(fill="x")
        tk.Frame(w, bg=LINE, height=1).pack(fill="x")

        # barre du bas fixe : le bouton reste toujours visible
        bar = tk.Frame(w, bg=CARD, highlightthickness=1, highlightbackground=LINE)
        bar.pack(side="bottom", fill="x")
        self._btn(bar, "Terminer" if first_run else "Enregistrer", self.save, CYAN, big=True).pack(side="right", padx=16, pady=10)
        self._btn(bar, "Annuler", self.close, GREY).pack(side="right", pady=10)
        tk.Label(bar, text="Faites défiler pour tout voir", fg=GREY, bg=CARD,
                 font=("Segoe UI", 9)).pack(side="left", padx=16)
        # zone de réglages défilante
        holder = tk.Frame(w, bg=BG); holder.pack(fill="both", expand=True)
        cv = tk.Canvas(holder, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(holder, orient="vertical", command=cv.yview, style="J.Vertical.TScrollbar")
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); cv.pack(side="left", fill="both", expand=True)
        page = tk.Frame(cv, bg=BG)
        win = cv.create_window((20, 0), window=page, anchor="nw")
        page.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width - 40))
        self._cv, self._page = cv, page
        w.bind_all("<MouseWheel>", lambda e: cv.yview_scroll(int(-e.delta / 120), "units") if self.w.winfo_exists() else None)
        # une liste déroulante survolée ne doit JAMAIS changer de valeur à la molette (bug du réglage musique)
        w.bind_class("TCombobox", "<MouseWheel>", lambda e: (cv.yview_scroll(int(-e.delta / 120), "units"), "break")[1])

        C = CARD  # fond des cartes
        f = page

        def section(title, sub=None):
            """Carte d'un thème : liseré cyan, titre, sous-titre ; renvoie le cadre où placer les réglages."""
            nonlocal f
            card = tk.Frame(page, bg=C, highlightthickness=1, highlightbackground=LINE)
            card.pack(fill="x", pady=(12, 0))
            tk.Frame(card, bg=CYAN, width=3).pack(side="left", fill="y")
            body = tk.Frame(card, bg=C); body.pack(side="left", fill="both", expand=True, padx=16, pady=(12, 14))
            tk.Label(body, text=title, fg=WHITE, bg=C, font=("Segoe UI Semibold", 12), anchor="w").pack(fill="x")
            if sub:
                tk.Label(body, text=sub, fg=GREY, bg=C, font=("Segoe UI", 9), anchor="w", justify="left",
                         wraplength=WRAP).pack(fill="x")
            f = body
            return body

        def label(t):
            row = tk.Frame(f, bg=C); row.pack(fill="x", pady=(10, 3))
            tk.Label(row, text=t, fg=CYAN, bg=C, font=("Segoe UI Semibold", 8), anchor="w").pack(side="left")
            tip = _aide(t)
            if tip:  # bulle d'aide au survol du « ? »
                q = tk.Label(row, text=" ? ", fg=BG, bg=GOLD, font=("Segoe UI Black", 7), cursor="question_arrow")
                q.pack(side="left", padx=(6, 0))
                Bulle(q, tip)

        def field(parent, val="", show=None, size=11):
            e = tk.Entry(parent, bg=FIELD, fg=WHITE, insertbackground=CYAN, relief="flat", font=("Segoe UI", size),
                         highlightthickness=1, highlightbackground=LINE, highlightcolor=CYAN, show=show)
            e.insert(0, val)
            return e

        def entry(val, show=None):
            e = field(f, val, show); e.pack(fill="x", ipady=6)
            return e

        def combo(values, parent=None):
            return ttk.Combobox(parent or f, values=values, state="readonly", style="J.TCombobox", font=("Segoe UI", 10))

        def hint(t):
            tk.Label(f, text=t, fg=GREY, bg=C, font=("Segoe UI", 9), anchor="w", justify="left",
                     wraplength=WRAP).pack(fill="x", pady=(0, 4))

        def status(**kw):
            lb = tk.Label(f, text="", fg=GREY, bg=C, font=("Segoe UI", 9), anchor="w", justify="left", wraplength=WRAP, **kw)
            lb.pack(fill="x", pady=(3, 0))
            return lb

        def checks_(items):
            for var, txt in items:
                tk.Checkbutton(f, text=txt, variable=var, bg=C, fg=WHITE, selectcolor=FIELD, activebackground=C,
                               activeforeground=WHITE, font=("Segoe UI", 10), anchor="w", justify="left",
                               wraplength=WRAP, cursor="hand2", highlightthickness=0, bd=0).pack(fill="x", pady=1)

        # ---- 1. intelligence artificielle ----
        section("Intelligence artificielle", "Les clés restent chiffrées sur ce PC.")
        label("CLÉ GROQ (GRATUITE, OBLIGATOIRE)")
        row = tk.Frame(f, bg=C); row.pack(fill="x")
        self.key = field(row, cfg.get("groq_api_key", ""), "•")
        self.key.pack(side="left", fill="x", expand=True, ipady=6)
        self._btn(row, "Obtenir", lambda: webbrowser.open("https://console.groq.com/keys"), GOLD).pack(side="left", padx=(6, 0))
        self._btn(row, "Tester", self.test_key).pack(side="left", padx=(6, 0))
        self.key_status = status()

        label("CLÉS DE SECOURS (FACULTATIF) — SI GROQ EST SATURÉ")
        self.extra = {}
        for k, nm, link in (("gemini_api_key", "Gemini", "https://aistudio.google.com/apikey"),
                            ("openrouter_api_key", "OpenRouter", "https://openrouter.ai/settings/keys")):
            r = tk.Frame(f, bg=C); r.pack(fill="x", pady=(2, 2))
            tk.Label(r, text=nm, width=11, anchor="w", fg=WHITE, bg=C, font=("Segoe UI", 10)).pack(side="left")
            e = field(r, cfg.get(k, ""), "•", 10)
            e.pack(side="left", fill="x", expand=True, ipady=4)
            self._btn(r, "Obtenir", (lambda u=link: webbrowser.open(u)), GOLD).pack(side="left", padx=(6, 0))
            if k == "gemini_api_key":
                self._btn(r, "Tester", self.test_gemini).pack(side="left", padx=(6, 0))
            self.extra[k] = e
        tk.Label(f, text="Gemini : clé « AIza… » ou « AQ.… » ; plusieurs clés possibles, séparées par une virgule",
                 fg=GREY, bg=C, font=("Segoe UI", 8), anchor="w").pack(fill="x")
        self.gem_status = status()

        # ---- 2. vous ----
        section("Vous", "Comment Jarvis vous parle.")
        label("COMMENT DOIS-JE VOUS APPELER ?")
        self.name = entry(cfg.get("user_name", "Monsieur"))
        label("VOTRE VILLE (MÉTÉO) — VIDE = POSITION AUTOMATIQUE")
        self.city = entry(cfg.get("home_city", ""))
        label("LANGUE")
        self.langs = [("fr", "Français"), ("pt", "Português"), ("en", "English")]
        self.lang = combo([n for _, n in self.langs])
        self.lang.current(next((i for i, (c, _) in enumerate(self.langs) if c == cfg.get("language", "fr")), 0))
        self.lang.pack(fill="x", ipady=4)
        label("CARACTÈRE DE JARVIS")
        self.persos = [("poli", "Poli — majordome classique, vouvoiement"),
                       ("complice", "Complice — humour, taquin, tutoie si vous tutoyez"),
                       ("cash", "Cash — du répondant, parle cru, vannes et gros mots s'il le faut")]
        self.perso = combo([n for _, n in self.persos])
        self.perso.current(next((i for i, (c, _) in enumerate(self.persos) if c == cfg.get("personality", "cash")), 2))
        self.perso.pack(fill="x", ipady=4)

        # ---- 3. micro ----
        section("Micro", "Parlez : la barre doit bouger.")
        self.mics = list_mics()
        names = ["Micro par défaut de Windows"] + [n for _, n in self.mics]
        self.mic = combo(names)
        cur = cfg.get("input_device")
        idx = next((k + 1 for k, (i, _) in enumerate(self.mics) if i == cur), 0)
        self.mic.current(idx)
        self.mic.pack(fill="x", ipady=4, pady=(8, 0))
        self.mic.bind("<<ComboboxSelected>>", lambda e: self.start_meter())
        self.meter = tk.Canvas(f, height=8, bg=FIELD, highlightthickness=0); self.meter.pack(fill="x", pady=(8, 0))
        trow = tk.Frame(f, bg=C); trow.pack(fill="x", pady=(8, 0))
        self._btn(trow, "Tester ce micro", self.test_mic).pack(side="left")
        self.mic_status = tk.Label(trow, text="Enregistre 3 s puis te fait réécouter ta voix",
                                   fg=GREY, bg=C, font=("Segoe UI", 9))
        self.mic_status.pack(side="left", padx=8)

        # ---- 4. votre voix ----
        section("Votre voix", "Jarvis peut n'obéir qu'à vous, et comprendre sans internet.")
        label("MOT DE RÉVEIL")
        from . import wake as _wake
        wrow = tk.Frame(f, bg=C); wrow.pack(fill="x")
        self.wakew = ttk.Combobox(wrow, values=_wake.CHOICES, style="J.TCombobox", font=("Segoe UI", 10))
        self.wakew.set(_wake.current(cfg))
        self.wakew.pack(side="left", fill="x", expand=True, ipady=4)
        self._btn(wrow, "Tester", self.test_wake).pack(side="left", padx=(6, 0))
        self.wstatus = status()
        self.wstatus.config(text="Choisissez dans la liste ou tapez le nom de votre choix. « Jarvis » marche toujours en plus.")
        label("RECONNAÎTRE MA VOIX — TÉLÉ, VIDÉOS ET INVITÉS IGNORÉS")
        vrow0 = tk.Frame(f, bg=C); vrow0.pack(fill="x")
        self._btn(vrow0, "Apprendre ma voix", self.learn_voice).pack(side="left")
        self._btn(vrow0, "Oublier ma voix", self.forget_voice, GREY).pack(side="left", padx=(6, 0))
        self.vid_status = status()
        try:
            from . import voiceid
            self.vid_status.config(**({"text": "✓ Voix apprise : Jarvis n'obéit qu'à vous.", "fg": GREEN} if voiceid.active()
                                      else {"text": "Pas encore apprise : tout le monde peut commander Jarvis. "
                                                    "Ou dites « Hey Jarvis, apprends ma voix ».", "fg": GREY}))
        except Exception:
            pass
        label("TRANSCRIPTION DE LA VOIX")
        self.stts = [("auto", "Auto : Groq, et locale si pas d'internet ou quota épuisé"),
                     ("local", "Locale uniquement (rien n'est envoyé, puce IA ou processeur)"),
                     ("groq", "Groq uniquement (en ligne)")]
        self.stt = combo([n for _, n in self.stts])
        self.stt.current(next((i for i, (c, _) in enumerate(self.stts) if c == cfg.get("stt_engine", "auto")), 0))
        self.stt.pack(fill="x", ipady=4)
        srow2 = tk.Frame(f, bg=C); srow2.pack(fill="x", pady=(6, 0))
        self._btn(srow2, "Installer / tester la transcription locale", self.setup_local_stt).pack(side="left")
        self.stt_status = status()
        try:
            from . import stt_local
            if stt_local.ready():
                self.stt_status.config(text="Modèle local installé.", fg=GREEN)
        except Exception:
            pass

        # ---- 5. voix de jarvis et musique ----
        section("Voix de Jarvis et musique")
        label("VOIX DE JARVIS")
        self.voices = [("fr-FR-HenriNeural", "Henri (homme, défaut)"), ("fr-FR-RemyMultilingualNeural", "Rémy (homme)"),
                       ("fr-FR-DeniseNeural", "Denise (femme)"), ("fr-FR-VivienneMultilingualNeural", "Vivienne (femme)"),
                       ("en-GB-RyanNeural", "Ryan (anglais britannique, façon film)")]
        vrow = tk.Frame(f, bg=C); vrow.pack(fill="x")
        self.voice = combo([n for _, n in self.voices], vrow)
        self.voice.current(next((k for k, (v, _) in enumerate(self.voices) if v == cfg.get("voice")), 0))
        self.voice.pack(side="left", fill="x", expand=True, ipady=4)
        self._btn(vrow, "Écouter", self.test_voice).pack(side="left", padx=(6, 0))
        label("OÙ LANCER « METS DU DUA LIPA »")
        self.services = [("youtube", "YouTube"), ("youtube_music", "YouTube Music"),
                         ("spotify", "Spotify (appli)"), ("deezer", "Deezer")]
        self.music = combo([n for _, n in self.services])
        self.music.current(next((k for k, (v, _) in enumerate(self.services)
                                 if v == cfg.get("music_service", "youtube")), 0))
        self.music.pack(fill="x", ipady=4)

        # ---- 6 quater. mes lieux ----
        section("Mes lieux", "« Combien de temps pour aller au travail ? », « comment je vais à l'école en bus ? », "
                             "« montre-moi le trajet ». Vous pouvez aussi dire « j'habite au 12 rue… ».")
        self.places = {}
        for k, nm in (("home_address", "DOMICILE"), ("work_address", "TRAVAIL"), ("school_address", "ÉCOLE / ÉTUDES")):
            label(nm)
            e = field(f, cfg.get(k, ""))
            e.pack(fill="x", ipady=4)
            self.places[k] = e
        label("AUTRES LIEUX — UN PAR LIGNE : NOM = ADRESSE")
        self.oplaces = tk.Text(f, height=3, bg=FIELD, fg=WHITE, insertbackground=CYAN, relief="flat",
                               font=("Segoe UI", 10), highlightthickness=1, highlightbackground=LINE,
                               highlightcolor=CYAN, wrap="word")
        self.oplaces.insert("1.0", cfg.get("other_places", "") or "")
        self.oplaces.pack(fill="x")
        hint("Exemple : « salle de sport = 12 avenue de la Paix, Nice ». Adresses chiffrées sur ce PC, envoyées "
             "seulement aux cartes OpenStreetMap et Transitous au moment du calcul.")
        prow = tk.Frame(f, bg=C); prow.pack(fill="x", pady=(6, 0))
        self._btn(prow, "Vérifier les adresses", self.test_places).pack(side="left")
        self._btn(prow, "Sources des horaires", lambda: webbrowser.open("https://transitous.org/sources/"),
                  GREY).pack(side="left", padx=(6, 0))
        self.plstatus = status()

        # ---- 6 ter. mails et agenda ----
        section("Mails et agenda", "« J'ai des nouveaux mails ? », « lis le dernier mail de Léa », « qu'est-ce que j'ai "
                                   "demain ? ». Lecture seule : Jarvis n'envoie, n'efface et ne modifie rien.")
        label("ADRESSE MAIL")
        self.maddr = field(f, cfg.get("mail_address", ""))
        self.maddr.pack(fill="x", ipady=4)
        label("MOT DE PASSE D'APPLICATION")
        hint("Gmail : « Créer » → donnez un nom (Jarvis) → copiez les 16 lettres ici. Il faut la validation en 2 étapes "
             "de Google. Outlook, iCloud, Yahoo, Orange, Free… marchent aussi.")
        mrow = tk.Frame(f, bg=C); mrow.pack(fill="x")
        self.mpass = field(mrow, cfg.get("mail_password", ""), "•", 10)
        self.mpass.pack(side="left", fill="x", expand=True, ipady=4)
        self._btn(mrow, "Créer", lambda: webbrowser.open("https://myaccount.google.com/apppasswords"),
                  GOLD).pack(side="left", padx=(6, 0))
        self._btn(mrow, "Tester", self.test_mail).pack(side="left", padx=(6, 0))
        self.mstatus = status()
        label("AGENDA : ADRESSE SECRÈTE AU FORMAT ICAL")
        hint("Google Agenda : « Ouvrir » → cliquez sur votre agenda à gauche → « Intégrer l'agenda » → "
             "« Adresse secrète au format iCal » → copiez-la ici.")
        arow = tk.Frame(f, bg=C); arow.pack(fill="x")
        self.aurl = field(arow, cfg.get("agenda_url", ""), "•", 10)
        self.aurl.pack(side="left", fill="x", expand=True, ipady=4)
        self._btn(arow, "Ouvrir", lambda: webbrowser.open("https://calendar.google.com/calendar/r/settings"),
                  GOLD).pack(side="left", padx=(6, 0))
        self._btn(arow, "Tester", self.test_agenda).pack(side="left", padx=(6, 0))
        self.astatus = status()

        # ---- 6 ter bis. emploi du temps Pronote ----
        section("Emploi du temps (Pronote)", "« Qu'est-ce que j'ai demain ? », « à quelle heure je commence lundi ? », "
                                             "« je finis à quelle heure ? ». Lecture seule, rien n'est modifié.")
        tk.Label(f, justify="left", wraplength=WRAP, fg=GREY, bg=C, font=("Segoe UI", 9), anchor="w", text=(
            "1. Ouvrez Pronote sur le site (plutôt que l'appli) avec votre compte élève.\n"
            "2. « Emploi du temps » → cliquez sur le bouton d'export iCal (petit calendrier).\n"
            "3. « Copier le lien », collez-le ici, puis « Tester ».\n"
            "Pas d'icône iCal ? Votre établissement ne l'a pas activée : demandez-la à la vie scolaire.")
        ).pack(fill="x", pady=(8, 0))
        label("EMPLOI DU TEMPS PRONOTE : LIEN ICAL")
        prow2 = tk.Frame(f, bg=C); prow2.pack(fill="x")
        self.purl = field(prow2, cfg.get("pronote_url", ""), "•", 10)
        self.purl.pack(side="left", fill="x", expand=True, ipady=4)
        self._btn(prow2, "Tester", self.test_pronote).pack(side="left", padx=(6, 0))
        self.pstatus = status()

        # ---- 6 bis. téléphone (Discord) ----
        section("Téléphone (Discord)", "Commandez Jarvis depuis votre téléphone, de n'importe où, en message privé "
                                        "à votre propre bot Discord (texte ou vocal).")
        tk.Label(f, justify="left", wraplength=WRAP, fg=GREY, bg=C, font=("Segoe UI", 9), anchor="w", text=(
            "1. « Créer mon bot » → New Application → onglet Bot → Reset Token → copiez la clé ici, puis « Tester ».\n"
            "2. « Inviter le bot » sur un de vos serveurs (ou créez-en un : + dans Discord, « Créer le mien »).\n"
            "3. « Relier mon téléphone » : dans Discord, cliquez sur le bot → Message → envoyez le code affiché.")
        ).pack(fill="x", pady=(8, 0))
        drow = tk.Frame(f, bg=C); drow.pack(fill="x", pady=(8, 0))
        self.dtoken = field(drow, cfg.get("discord_token", ""), "•", 10)
        self.dtoken.pack(side="left", fill="x", expand=True, ipady=4)
        self._btn(drow, "Créer mon bot", lambda: webbrowser.open("https://discord.com/developers/applications"),
                  GOLD).pack(side="left", padx=(6, 0))
        self._btn(drow, "Tester", self.test_discord).pack(side="left", padx=(6, 0))
        drow2 = tk.Frame(f, bg=C); drow2.pack(fill="x", pady=(6, 0))
        self.dinvite = self._btn(drow2, "Inviter le bot", self.invite_discord)
        self.dinvite.pack(side="left")
        self._btn(drow2, "Relier mon téléphone", self.pair_discord).pack(side="left", padx=(6, 0))
        self._btn(drow2, "Délier", self.unlink_discord, GREY).pack(side="left", padx=(6, 0))
        self.dcode = tk.Label(f, text="", fg=GOLD, bg=C, font=("Segoe UI Black", 18), anchor="w")
        self.dcode.pack(fill="x")
        self.dstatus = status()
        self._discord_app = None
        self._discord_status()

        # ---- 6 quinquies. devoirs ----
        section("Devoirs sur Discord", "Chaque jour, Jarvis envoie sur le Discord relié la liste des devoirs à faire "
                                        "(en retard d'abord). Aussi : « quels sont mes devoirs ? ».")
        label("ADRESSE DE LA PAGE DES DEVOIRS")
        self.hwurl = field(f, cfg.get("devoirs_url", ""))
        self.hwurl.pack(fill="x", ipady=4)
        hrow = tk.Frame(f, bg=C); hrow.pack(fill="x", pady=(6, 0))
        tk.Label(hrow, text="Heure d'envoi", fg=WHITE, bg=C, font=("Segoe UI", 10)).pack(side="left")
        self.hwtime = field(hrow, cfg.get("devoirs_time", "17:30"))
        self.hwtime.config(width=6)
        self.hwtime.pack(side="left", padx=(8, 0), ipady=3)
        self._btn(hrow, "Envoyer maintenant", self.test_devoirs).pack(side="left", padx=(8, 0))
        self.hwpush = tk.BooleanVar(value=cfg.get("devoirs_push", True))
        checks_(((self.hwpush, "Envoyer les devoirs tous les jours (PC éteint à l'heure dite : dès l'allumage, jusqu'à 21 h)"),))
        self.hwstatus = status()

        # ---- 6 sexies. cours particuliers et révisions (Planning partagé) ----
        section("Cours et révisions", "« Marque mon cours pour samedi 12 h », « quels créneaux sont libres samedi ? », "
                                      "« annule mon cours », « interroge-moi sur la pression ». Jarvis demande toujours "
                                      "avant de réserver ou d'annuler.")
        label("CLÉ DU PLANNING DES COURS")
        crow = tk.Frame(f, bg=C); crow.pack(fill="x")
        self.ckey = field(crow, cfg.get("cours_key", ""), "•", 10)
        self.ckey.pack(side="left", fill="x", expand=True, ipady=4)
        self._btn(crow, "Tester", self.test_cours).pack(side="left", padx=(6, 0))
        self.cstatus = status()

        # ---- 7. options ----
        section("Options")
        self.autostart = tk.BooleanVar(value=cfg.get("_autostart", True))
        self.orb = tk.BooleanVar(value=cfg.get("show_idle_orb", True))
        self.conv = tk.BooleanVar(value=cfg.get("conversation_mode", True))
        self.duck = tk.BooleanVar(value=cfg.get("duck_music", True))
        self.brief = tk.BooleanVar(value=cfg.get("morning_briefing", True))
        self.dpush = tk.BooleanVar(value=cfg.get("discord_push", True))
        tk.Frame(f, bg=C, height=6).pack()
        checks_(((self.autostart, "Lancer Jarvis au démarrage de Windows (en arrière-plan)"),
                 (self.orb, "Afficher l'orbe de veille en bas à droite"),
                 (self.conv, "Mode conversation : après une réponse, écouter la suite sans redire le mot de réveil"),
                 (self.duck, "Mettre la musique en pause pendant que Jarvis m'écoute"),
                 (self.brief, "Briefing du matin (météo, agenda, mails, rappels) au premier allumage entre 6 h et 11 h"),
                 (self.dpush, "Envoyer aussi les rappels et tâches répétées sur mon téléphone (Discord)")))
        srow = tk.Frame(f, bg=C); srow.pack(fill="x", pady=(8, 0))
        tk.Label(srow, text="Sensibilité du mot de réveil", fg=WHITE, bg=C, font=("Segoe UI", 10)).pack(side="left")
        tk.Label(srow, text="plus", fg=GREY, bg=C, font=("Segoe UI", 8)).pack(side="right")
        self.sens = tk.Scale(srow, from_=1, to=10, orient="horizontal", bg=CYAN, fg=WHITE, troughcolor=FIELD,
                             activebackground=WHITE, highlightthickness=0, length=180, showvalue=False,
                             sliderrelief="flat", bd=0, width=10, sliderlength=22, cursor="hand2")
        self.sens.set(round((0.75 - cfg.get("wake_threshold", 0.35)) / 0.06))
        self.sens.pack(side="right", padx=4)
        tk.Label(srow, text="moins", fg=GREY, bg=C, font=("Segoe UI", 8)).pack(side="right")

        # ---- 8. vie privée ----
        section("Vie privée")
        self.logu = tk.BooleanVar(value=cfg.get("log_utterances", False))
        self.lockp = tk.BooleanVar(value=cfg.get("pause_when_locked", True))
        self.reports = tk.BooleanVar(value=cfg.get("send_reports", True))
        self.usage = tk.BooleanVar(value=cfg.get("track_usage", True))
        self.findex = tk.BooleanVar(value=cfg.get("index_files", True))
        tk.Frame(f, bg=C, height=6).pack()
        checks_(((self.lockp, "Ne pas écouter quand la session Windows est verrouillée"),
                 (self.reports, "Envoyer les erreurs qui reviennent (anonymes) pour aider à corriger Jarvis"),
                 (self.usage, "Compter le temps passé sur mes applis (noms d'applis seulement, reste sur ce PC)"),
                 (self.findex, "Apprendre les noms de mes fichiers pour les retrouver à la voix (jamais leur contenu, reste sur ce PC)"),
                 (self.logu, "Journal détaillé : enregistrer mes phrases (pour le débogage)")))
        tk.Label(f, justify="left", wraplength=WRAP, fg=GREY, bg=C, font=("Segoe UI", 9), anchor="w", text=(
            "• Le mot de réveil est détecté sur ce PC : rien n'est envoyé tant que Jarvis ne s'est pas réveillé.\n"
            "• Après le réveil, la phrase (audio) est envoyée à Groq pour être transcrite et comprise.\n"
            "• « Regarde mon écran » envoie une capture à Groq, seulement quand vous le demandez.\n"
            "• Votre clé est chiffrée par Windows (lisible seulement par votre compte sur ce PC).\n"
            "• Votre empreinte vocale (si vous l'apprenez) reste sur ce PC, elle n'est jamais envoyée.\n"
            "• Clés, mots de passe, codes SMS et numéros de carte sont masqués avant d'aller à l'IA.\n"
            "• Le journal est limité à 3 Mo et ne contient pas vos phrases, sauf si vous cochez la case.")
        ).pack(fill="x", pady=(8, 0))
        prow = tk.Frame(f, bg=C); prow.pack(fill="x", pady=(10, 0))
        self._btn(prow, "Effacer le journal", self.clear_log, GREY).pack(side="left")
        self._btn(prow, "Ouvrir le dossier Jarvis", lambda: __import__("os").startfile(str(config.APP_DIR)), GREY
                  ).pack(side="left", padx=6)
        label("SIGNALER UN PROBLÈME")
        jrow = tk.Frame(f, bg=C); jrow.pack(fill="x")
        self.jmsg = field(jrow, "")
        self.jmsg.pack(side="left", fill="x", expand=True, ipady=6)
        self._btn(jrow, "Envoyer mon journal", self.send_journal, GOLD).pack(side="left", padx=(6, 0))
        self.jstatus = status()
        self.jstatus.config(text="Écrivez ce qui ne va pas (facultatif), puis « Envoyer mon journal ». "
                                 "Les erreurs qui reviennent restent aussi envoyées toutes seules (case ci-dessus).")

        # ---- 9. vérification ----
        section("Vérification du PC", "Ce qui manque est signalé en or, avec un bouton pour le régler.")
        self.diag = tk.Frame(f, bg=C); self.diag.pack(fill="x", pady=(6, 0))
        tk.Label(self.diag, text="Vérification en cours…", fg=GREY, bg=C, font=("Segoe UI", 9), anchor="w").pack(fill="x")
        threading.Thread(target=self.run_checks, daemon=True).start()

        tk.Frame(page, bg=BG, height=20).pack()
        w.protocol("WM_DELETE_WINDOW", self.close)
        self.start_meter()
        self.draw_meter()

    def _btn(self, parent, text, cmd, color=CYAN, big=False):
        b = tk.Button(parent, text=text, command=cmd, bg=color, fg=BG, activebackground=WHITE, activeforeground=BG,
                      relief="flat", bd=0, highlightthickness=0, font=("Segoe UI Black" if big else "Segoe UI Semibold", 11 if big else 9),
                      padx=26 if big else 12, pady=8 if big else 4, cursor="hand2")
        b.bind("<Enter>", lambda e: b.config(bg=WHITE))  # survol : le bouton s'éclaire
        b.bind("<Leave>", lambda e: b.config(bg=color))
        return b

    # ---- micro ----
    def device(self):
        k = self.mic.current()
        return None if k <= 0 else self.mics[k - 1][0]

    def start_meter(self):
        import numpy as np
        import sounddevice as sd
        if self.stream:
            try: self.stream.close()
            except Exception: pass
        def cb(data, frames, t, status):
            self.level = min(1.0, float(np.sqrt(np.mean(data.astype(np.float32) ** 2))) / 3000)
        try:
            self.stream = sd.InputStream(device=self.device(), samplerate=16000, channels=1, dtype="int16", callback=cb)
            self.stream.start()
        except Exception:
            self.stream, self.level = None, -1

    def test_mic(self):
        """Enregistre 3 secondes avec le micro choisi puis les rejoue."""
        import numpy as np
        import sounddevice as sd
        dev = self.device()
        if self.stream:
            try: self.stream.close()
            except Exception: pass
            self.stream = None
        self.mic_status.config(text="● Parlez maintenant… (3 s)", fg=RED)

        def run():
            try:
                rec = sd.rec(int(3 * 16000), samplerate=16000, channels=1, dtype="int16", device=dev)
                sd.wait()
                peak = int(np.abs(rec).max())
                self.w.after(0, lambda: self.mic_status.config(text="▶ Réécoute…", fg=CYAN))
                sd.play(rec, 16000); sd.wait()
                if peak < 300:
                    msg, col = "✗ Presque rien capté : essayez un autre micro", RED
                else:
                    msg, col = "✓ Ce micro fonctionne", GREEN
            except Exception as e:
                msg, col = f"✗ Micro inutilisable ({e.__class__.__name__})", RED
            self.w.after(0, lambda: (self.mic_status.config(text=msg, fg=col), self.start_meter()))
        threading.Thread(target=run, daemon=True).start()

    def test_voice(self):
        v = self.voices[max(0, self.voice.current())][0]
        name = self.name.get().strip() or "Monsieur"
        def run():
            from .voice import Voice
            fake = type("V", (), {})()
            fake.cfg = dict(self.cfg, voice=v); fake.speaking = threading.Event(); fake.on_state = lambda *a: None
            fake.stop_speech = threading.Event()  # sans lui, « Tester la voix » plantait
            try:
                Voice.speak(fake, f"Bonjour {name}. Je suis Jarvis, à votre service.")
            except Exception as e:
                self.w.after(0, lambda: self.mic_status.config(text=f"Voix indisponible : {e}", fg=RED))
        threading.Thread(target=run, daemon=True).start()

    def setup_local_stt(self):
        def run():
            from . import stt_local
            try:
                if not stt_local.ready():
                    stt_local.download(lambda p: self.w.after(0, lambda: self.stt_status.config(
                        text=f"Téléchargement du modèle Whisper (~75 Mo)… {int(p * 100)} %", fg=GREY)))
                eng = stt_local.engine_name()
                import time
                import numpy as np
                t0 = time.time()
                stt_local.transcribe_pcm(np.zeros(16000, dtype=np.int16))
                ms = int((time.time() - t0) * 1000)
                msg, col = f"✓ Transcription locale prête — moteur : {eng} — {ms} ms pour 1 s d'audio.", GREEN
            except Exception as e:
                msg, col = f"✗ Transcription locale indisponible : {e}", RED
            self.w.after(0, lambda: self.stt_status.config(text=msg, fg=col))
        threading.Thread(target=run, daemon=True).start()

    def learn_voice(self):
        """Lit trois phrases au micro choisi et garde l'empreinte vocale (sur ce PC uniquement)."""
        import numpy as np
        import sounddevice as sd
        if getattr(self, "_learning", False):
            return
        self._learning = True
        dev = self.device()
        if self.stream:
            try: self.stream.close()
            except Exception: pass
            self.stream = None
        ui = lambda txt, col=GREY: self.w.after(0, lambda: self.vid_status.config(text=txt, fg=col))  # noqa: E731

        def run():
            import time
            from . import voiceid
            try:
                if not voiceid.ready():
                    voiceid.download(lambda p: ui(f"Téléchargement du modèle de voix (~26 Mo)… {int(p * 100)} %"))
                clips = []
                for i, line in enumerate(voiceid.LINES, 1):
                    ui(f"Phrase {i}/3 — préparez-vous à lire :\n« {line} »", GOLD)
                    time.sleep(1.5)
                    ui(f"● Phrase {i}/3 — LISEZ À VOIX HAUTE :\n« {line} »", RED)
                    rec = sd.rec(int(5 * 16000), samplerate=16000, channels=1, dtype="int16", device=dev)
                    sd.wait()
                    clips.append(np.asarray(rec).ravel())
                ui("Analyse de votre voix…")
                voiceid.enroll(clips)
                msg, col = "✓ Voix apprise : Jarvis n'obéit plus qu'à vous (un clic sur l'orbe marche toujours).", GREEN
            except Exception as e:
                msg, col = f"✗ {str(e)[:1].upper() + str(e)[1:]}. Réessayez.", RED
            self._learning = False
            self.w.after(0, lambda: (self.vid_status.config(text=msg, fg=col), self.start_meter()))
        threading.Thread(target=run, daemon=True).start()

    def forget_voice(self):
        from . import voiceid
        had = voiceid.forget()
        self.vid_status.config(text="Voix oubliée : tout le monde peut de nouveau commander Jarvis." if had
                               else "Aucune voix n'était apprise.", fg=GREEN if had else GREY)

    # ---- téléphone (Discord) ----
    def _discord_status(self):
        from . import discordbot
        owner = self.cfg.get("discord_owner_name") or self.cfg.get("discord_owner_id")
        if not (self.dtoken.get().strip() or self.cfg.get("discord_token")):
            txt, col = "Pas encore configuré.", GREY
        elif owner:
            txt, col = f"✓ Relié au compte Discord « {owner} » · bot : {discordbot.status()}", GREEN
        else:
            txt, col = f"Bot : {discordbot.status()} · aucun téléphone relié.", GREY
        self.dstatus.config(text=txt, fg=col)

    def test_discord(self, then=None):
        self.dstatus.config(text="Test en cours…", fg=GREY)
        tok = self.dtoken.get().strip()

        def run():
            from . import discordbot
            ok, msg, info = discordbot.check_token(tok)
            self._discord_app = info["id"] if ok else None
            self.w.after(0, lambda: (self.dstatus.config(text=msg + (" Étape suivante : « Inviter le bot »." if ok else ""),
                                                         fg=GREEN if ok else RED), then and ok and then()))
        threading.Thread(target=run, daemon=True).start()

    def invite_discord(self):
        from . import discordbot
        if self._discord_app:
            webbrowser.open(discordbot.invite_url(self._discord_app))
        else:
            self.test_discord(then=lambda: webbrowser.open(discordbot.invite_url(self._discord_app)))

    def pair_discord(self):
        from . import discordbot
        tok = self.dtoken.get().strip()
        if not tok:
            self.dstatus.config(text="Collez d'abord la clé du bot, puis « Tester ».", fg=RED)
            return
        self.cfg.update(discord_token=tok, discord_owner_id="", discord_owner_name="")  # relier = remplacer l'ancien compte
        discordbot.ensure(self.cfg, tok)  # le bot se connecte tout de suite pour recevoir le code
        code = discordbot.new_code(self.cfg)
        self.dcode.config(text=f"{code[:3]} {code[3:]}")
        self.dstatus.config(text=f"Dans Discord : cliquez sur votre bot → Message → envoyez ce code "
                                 f"(valable {discordbot.CODE_MINUTES} min).", fg=GOLD)
        self._watch_pairing(code)

    def _watch_pairing(self, code, n=0):
        if not self.w.winfo_exists():
            return
        if self.cfg.get("discord_owner_id") and not self.cfg.get("_discord_code"):
            self.dcode.config(text="")
            self._discord_status()
            return
        if n < 600:
            self.w.after(1000, lambda: self._watch_pairing(code, n + 1))

    def unlink_discord(self):
        from . import discordbot
        discordbot.unlink(self.cfg)
        self.dcode.config(text="")
        self.dstatus.config(text="Téléphone délié : le bot n'obéit plus à personne.", fg=GREEN)

    def _mail_cfg(self):
        import re as _re
        return dict(self.cfg, mail_address=self.maddr.get().strip(),
                    mail_password=_re.sub(r"\s+", "", self.mpass.get()), agenda_url=self.aurl.get().strip())

    def test_mail(self):
        self.mstatus.config(text="Connexion à la boîte mail…", fg=GREY)
        cfg = self._mail_cfg()

        def run():
            from . import mail
            ok, msg = mail.check(cfg)
            self.w.after(0, lambda: self.mstatus.config(text=msg[:140], fg=GREEN if ok else RED))
        threading.Thread(target=run, daemon=True).start()

    def _places_cfg(self):
        return dict(self.cfg, **{k: e.get().strip() for k, e in self.places.items()},
                    other_places=self.oplaces.get("1.0", "end").strip())

    def test_places(self):
        self.plstatus.config(text="Recherche des adresses sur la carte…", fg=GREY)
        cfg = self._places_cfg()

        def run():
            from . import trajet
            try:
                ok, msg = trajet.check(cfg)
            except Exception as e:
                ok, msg = False, f"Erreur : {e}"
            self.w.after(0, lambda: self.plstatus.config(text=msg[:200], fg=GREEN if ok else RED))
        threading.Thread(target=run, daemon=True).start()

    def test_devoirs(self):
        self.hwstatus.config(text="Lecture des devoirs et envoi sur Discord…", fg=GREY)
        cfg = dict(self.cfg, devoirs_url=self.hwurl.get().strip())

        def run():
            from . import devoirs
            try:
                ok, msg = devoirs.send_now(cfg)
            except Exception as e:
                ok, msg = False, f"Erreur : {e}"
            self.w.after(0, lambda: self.hwstatus.config(text=msg[:200], fg=GREEN if ok else RED))
        threading.Thread(target=run, daemon=True).start()

    def test_agenda(self):
        self.astatus.config(text="Lecture de l'agenda…", fg=GREY)
        cfg = self._mail_cfg()

        def run():
            from . import agenda
            ok, msg = agenda.check(cfg, only="agenda_url")
            self.w.after(0, lambda: self.astatus.config(text=msg[:140], fg=GREEN if ok else RED))
        threading.Thread(target=run, daemon=True).start()

    def send_journal(self):
        msg = self.jmsg.get().strip()
        self.jstatus.config(text="Envoi du journal…", fg=GREY)

        def run():
            from . import feedback
            ok, txt = feedback.send_journal(self.cfg, msg)
            self.w.after(0, lambda: (self.jstatus.config(text=txt, fg=GREEN if ok else RED),
                                     ok and self.jmsg.delete(0, "end")))
        threading.Thread(target=run, daemon=True).start()

    def test_wake(self):
        name = self.wakew.get().strip()
        self.wstatus.config(text=f"Préparation de « {name} »… (1re fois : téléchargement d'environ 40 Mo)", fg=GREY)

        def run():
            from . import wake
            try:
                ok, msg = wake.check(self.cfg, name)
            except Exception as e:
                ok, msg = False, f"Erreur : {e}"
            self.w.after(0, lambda: self.wstatus.config(text=msg[:200], fg=GREEN if ok else RED))
        threading.Thread(target=run, daemon=True).start()

    def test_cours(self):
        self.cstatus.config(text="Lecture du planning des cours…", fg=GREY)
        cfg = dict(self.cfg, cours_key=self.ckey.get().strip())

        def run():
            from . import cours
            try:
                ok, msg = cours.check(cfg)
            except Exception as e:
                ok, msg = False, f"Erreur : {e}"
            self.w.after(0, lambda: self.cstatus.config(text=msg[:180], fg=GREEN if ok else RED))
        threading.Thread(target=run, daemon=True).start()

    def test_pronote(self):
        self.pstatus.config(text="Lecture de l'emploi du temps…", fg=GREY)
        cfg = dict(self.cfg, pronote_url=self.purl.get().strip())

        def run():
            from . import agenda
            try:
                ok, msg = agenda.check(cfg, only="pronote_url")
            except Exception as e:
                ok, msg = False, f"Erreur : {e}"
            self.w.after(0, lambda: self.pstatus.config(text=msg[:160], fg=GREEN if ok else RED))
        threading.Thread(target=run, daemon=True).start()

    def clear_log(self):
        import logging
        for h in logging.getLogger().handlers:
            try:
                h.flush(); h.stream.seek(0); h.stream.truncate()
            except Exception:
                pass
        for f in config.APP_DIR.glob("jarvis.log*"):
            try:
                if f.name != "jarvis.log":
                    f.unlink()
            except OSError:
                pass
        self.mic_status.config(text="Journal effacé.", fg=GREEN)

    def draw_meter(self):
        c = self.meter; c.delete("all")
        wdt = c.winfo_width() or 500
        if self.level < 0:
            c.create_text(wdt / 2, 5, text="micro inutilisable — choisissez-en un autre", fill=RED, font=("Segoe UI", 7))
        else:
            c.create_rectangle(0, 0, int(wdt * self.level), 10, fill=GREEN if self.level > .08 else CYAN, width=0)
        if self.w.winfo_exists():
            self.w.after(60, self.draw_meter)

    # ---- clé ----
    def test_key(self):
        self.key_status.config(text="Test en cours…", fg=GREY)
        def run():
            try:
                r = requests.get("https://api.groq.com/openai/v1/models", timeout=10,
                                 headers={"Authorization": f"Bearer {self.key.get().strip()}"})
                ok, msg = r.ok, ("✓ Clé valide" if r.ok else f"✗ Clé refusée ({r.status_code})")
            except Exception as e:
                ok, msg = False, f"✗ {e.__class__.__name__}"
            self.w.after(0, lambda: self.key_status.config(text=msg, fg=GREEN if ok else RED))
        threading.Thread(target=run, daemon=True).start()

    def test_gemini(self):
        self.gem_status.config(text="Test Gemini en cours…", fg=GREY)
        raw = self.extra["gemini_api_key"].get()
        def run():
            from . import gemini
            from .brain import TOOLS  # le test envoie les mêmes outils qu'une vraie demande
            try:
                ok, msg = gemini.check(raw, TOOLS)
            except Exception as e:
                ok, msg = False, f"✗ {e}"
            self.w.after(0, lambda: self.gem_status.config(text=msg, fg=GREEN if ok else RED))
        threading.Thread(target=run, daemon=True).start()

    # ---- diagnostic ----
    def run_checks(self):
        res = checks(self.cfg)
        def show():
            for old in self.diag.winfo_children():  # retire « Vérification en cours… »
                old.destroy()
            for ok, txt, act, fn in res:
                r = tk.Frame(self.diag, bg=CARD); r.pack(fill="x", pady=2)
                tk.Label(r, text="✓" if ok else "!", fg=GREEN if ok else GOLD, bg=CARD,
                         font=("Segoe UI Black", 10), width=2).pack(side="left")
                tk.Label(r, text=txt, fg=WHITE, bg=CARD, font=("Segoe UI", 9), anchor="w").pack(side="left")
                if act and fn:
                    tk.Button(r, text=act, command=fn, bg=CARD, fg=CYAN, activebackground=CARD, activeforeground=WHITE,
                              relief="flat", bd=0, highlightthickness=0, cursor="hand2",
                              font=("Segoe UI Semibold", 8)).pack(side="right")
        if self.w.winfo_exists():
            self.w.after(0, show)

    def close(self):
        if self.stream:
            try: self.stream.close()
            except Exception: pass
        self.w.destroy()
        if self.on_done:
            self.on_done(False)

    def save(self):
        if not self.key.get().strip():
            self.key_status.config(text="La clé Groq est nécessaire (elle sert aussi à comprendre votre voix).", fg=RED)
            return
        self.cfg.update(groq_api_key=self.key.get().strip(), user_name=self.name.get().strip() or "Monsieur",
                        input_device=self.device(), show_idle_orb=self.orb.get(),
                        music_service=self.services[max(0, self.music.current())][0],
                        voice=self.voices[max(0, self.voice.current())][0],
                        home_city=self.city.get().strip(),
                        log_utterances=self.logu.get(), pause_when_locked=self.lockp.get(), track_usage=self.usage.get(), index_files=self.findex.get(),
                        conversation_mode=self.conv.get(), duck_music=self.duck.get(),
                        morning_briefing=self.brief.get(), discord_push=self.dpush.get(), send_reports=self.reports.get(), discord_token=self.dtoken.get().strip(),
                        mail_address=self.maddr.get().strip(), mail_password="".join(self.mpass.get().split()),
                        agenda_url=self.aurl.get().strip(), pronote_url=self.purl.get().strip(),
                        **{k: e.get().strip() for k, e in self.places.items()},
                        other_places=self.oplaces.get("1.0", "end").strip(),
                        devoirs_url=self.hwurl.get().strip(), devoirs_time=self.hwtime.get().strip() or "17:30",
                        devoirs_push=self.hwpush.get(), cours_key=self.ckey.get().strip(),
                        wake_word=self.wakew.get().strip() or "Hey Jarvis",
                        stt_engine=self.stts[max(0, self.stt.current())][0],
                        language=self.langs[max(0, self.lang.current())][0],
                        personality=self.persos[max(0, self.perso.current())][0],
                        **{k: e.get().strip() for k, e in self.extra.items()},
                        wake_threshold=round(0.75 - self.sens.get() * 0.06, 2), _autostart=self.autostart.get())
        config.save(self.cfg)
        try:  # index des fichiers : décoché -> tout ce qui a été appris est effacé ; coché -> analyse lancée
            from . import fichiers
            fichiers.start(self.cfg) if self.cfg.get("index_files", True) else fichiers.forget_all()
        except Exception:
            logging.getLogger("jarvis").exception("index des fichiers")
        if self.stream:
            try: self.stream.close()
            except Exception: pass
        self.w.destroy()
        if self.on_done:
            self.on_done(True)
