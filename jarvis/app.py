"""Point d'entrée : écran de démarrage, icône de la barre système, boucle « Hey Jarvis »."""
import logging
import os
import re
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog

from . import actions, config
from .brain import Brain
from .hud import HUD

from logging.handlers import RotatingFileHandler


class _LogFile(RotatingFileHandler):
    """Journal partagé avec les fenêtres (autres processus) : si Windows refuse de tourner la page parce que l'une d'elles tient le
    fichier, on continue d'écrire à la suite et on réessaie une minute plus tard (avant : les lignes étaient perdues)."""
    _again = 0.0

    def shouldRollover(self, record):
        return time.time() >= self._again and super().shouldRollover(record)

    def doRollover(self):
        try:
            super().doRollover()
        except OSError:
            self._again = time.time() + 60
            if self.stream is None:
                self.stream = self._open()


_h = _LogFile(config.LOG_FILE, maxBytes=1_000_000, backupCount=2, encoding="utf-8", delay=True)
_h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
logging.basicConfig(level=logging.INFO, handlers=[_h])
from . import feedback as _feedback  # noqa: E402
log = logging.getLogger("jarvis")
from . import privacy as _privacy_mod  # noqa: E402
if not any(isinstance(f, _privacy_mod.LogFilter) for f in log.filters):
    log.addFilter(_privacy_mod.LogFilter())  # clés jamais écrites ; mots de la personne seulement si « journal détaillé »
_feedback.install()  # mémorise les dernières actions, pour comprendre un « tu n'as pas cliqué dessus »

STARTUP_LNK = Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup\Jarvis.lnk"


def _norm_text(t):
    from .router import _norm, _unwake
    return _unwake(_norm(t))


from .util import GRAVE, after_wake, speaks_to_me, confirms, is_yes, is_no, has_wake_word, strip_wake_word, only_wake_word, _privacy, session_locked  # noqa


# ---------- Écran de démarrage ----------
class _SplashText:
    """Texte sous la barre de l'écran en verre ; .config(text=…) comme un Label Tk."""
    def __init__(self, text):
        self.text = text

    def config(self, text=None, **_):
        if text is not None:
            self.text = text
    configure = config


def splash(root, done, glass=True):
    """Écran de démarrage : en verre (vraie transparence) sous Windows, sinon l'ancien écran Tk."""
    if glass and sys.platform == "win32":
        try:
            return _glass_splash(root, done)
        except Exception:
            log.exception("écran de démarrage en verre : ancien écran")
    return _classic_splash(root, done)


def _glass_splash(root, done):
    from . import __version__, orbe
    from .layered import Layer
    s = tk.Toplevel(root)
    s.overrideredirect(True)
    s.configure(bg="#03060C")
    W, H = 460, 360
    s.geometry(f"{W}x{H}+{(s.winfo_screenwidth()-W)//2}+{(s.winfo_screenheight()-H)//2}")
    s.attributes("-topmost", True)
    msg = _SplashText("INITIALISATION DES SYSTÈMES…")
    try:
        layer = Layer(s)
        layer.show(orbe.splash_frame(W, H, 0, 0, __version__, msg.text))
    except Exception:
        s.destroy()  # pas de fenêtre vide qui traîne : l'appelant ouvre l'ancien écran
        raise
    state = {"p": 0.0, "t": 0.0}

    def step():
        state["p"] = min(1.0, state["p"] + 0.024)
        state["t"] += 0.05
        try:
            layer.show(orbe.splash_frame(W, H, state["t"], state["p"], __version__, msg.text))
        except Exception:
            log.exception("écran de démarrage en verre")
            layer.close()
            s.destroy()
            return
        if state["p"] < 1.0 or not done.is_set():
            s.after(30, step)
        else:
            layer.close()
            s.destroy()
    s.after(30, step)
    return msg


def _classic_splash(root, done):
    from . import __version__
    s = tk.Toplevel(root)
    s.overrideredirect(True)
    s.configure(bg="#03060C", highlightthickness=1, highlightbackground="#12324A")
    W, H = 460, 360
    s.geometry(f"{W}x{H}+{(s.winfo_screenwidth()-W)//2}+{(s.winfo_screenheight()-H)//2}")
    s.attributes("-topmost", True)
    try:
        img = tk.PhotoImage(file=str(config.resource("assets/logo.png"))).subsample(3, 3)
        lbl = tk.Label(s, image=img, bg="#03060C"); lbl.image = img; lbl.pack(pady=(28, 8))
    except Exception:
        pass
    tk.Label(s, text="J.A.R.V.I.S.", fg="#E8FBFF", bg="#03060C", font=("Segoe UI Black", 22)).pack()
    tk.Label(s, text=f"ASSISTANT VOCAL  ·  v{__version__}", fg="#29D8FF", bg="#03060C",
             font=("Segoe UI", 8)).pack()
    BW = 300
    bar = tk.Canvas(s, width=BW, height=6, bg="#03060C", highlightthickness=0); bar.pack(pady=(16, 10))
    msg = tk.Label(s, text="INITIALISATION DES SYSTÈMES…", fg="#8FA8B8", bg="#03060C", font=("Segoe UI", 9))
    msg.pack()
    state = {"p": 0}

    def step():
        state["p"] = min(BW, state["p"] + 7)
        p = state["p"]
        bar.delete("all")
        bar.create_rectangle(0, 2, BW, 4, fill="#12324A", width=0)
        bar.create_rectangle(0, 1, p, 5, fill="#1FA9CC", width=0)  # lueur
        bar.create_rectangle(0, 2, p, 4, fill="#29D8FF", width=0)
        bar.create_rectangle(max(0, p - 18), 2, p, 4, fill="#E8FBFF", width=0)  # tête lumineuse
        if p < BW or not done.is_set():
            s.after(30, step)
        else:
            s.destroy()
    step()
    return msg


# ---------- Startup Windows ----------
def set_autostart(enable: bool):
    if enable:
        target = sys.executable if getattr(sys, "frozen", False) else sys.executable.replace("python.exe", "pythonw.exe")
        args = "" if getattr(sys, "frozen", False) else "-m jarvis"
        cwd = str(Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent)
        from . import outils
        r = outils.powershell("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:JARVIS_LNK); $s.TargetPath=$env:JARVIS_CIBLE; "
                              "$s.Arguments=$env:JARVIS_ARGS; $s.WorkingDirectory=$env:JARVIS_DOSSIER; $s.Save()",
                              lnk=STARTUP_LNK, cible=target, args=args, dossier=cwd)
        if r.returncode:
            log.warning("démarrage automatique non réglé : %s", (r.stderr or "").strip()[:200])
    else:
        STARTUP_LNK.unlink(missing_ok=True)


def missing_methods(cls) -> list:
    """Noms lus sur « self » (self.x, self.f()) dans les méthodes de cls, qui n'existent nulle part : ni méthode,
    ni attribut posé (self.x = …). Garde-fou ajouté en 2.2.36 : en 2.2.35, « update_before_start » avait été
    effacé par erreur et Jarvis plantait au lancement. Lit le code compilé : marche aussi dans le .exe."""
    import dis
    import types as _types
    loaded, stored = set(), set()

    def walk(code):
        prev = None
        for ins in dis.get_instructions(code):
            if prev is not None and prev.argval == "self" and prev.opname in ("LOAD_FAST", "LOAD_DEREF", "LOAD_CLOSURE"):
                if ins.opname in ("LOAD_ATTR", "LOAD_METHOD"):
                    loaded.add(ins.argval)
            if ins.opname == "STORE_ATTR":
                stored.add(ins.argval)
            prev = ins
        for c in code.co_consts:
            if isinstance(c, _types.CodeType):
                walk(c)
    for k, v in vars(cls).items():
        fn = getattr(v, "__func__", v)
        if isinstance(fn, _types.FunctionType):
            walk(fn.__code__)
    return sorted(n for n in loaded - stored if not hasattr(cls, n))


def leave(code=0):
    """Fermeture voulue de Jarvis (sinon le prochain démarrage croirait à un arrêt brutal, voir plantage.py)."""
    from . import plantage
    plantage.stop()
    os._exit(code)


class SpeechStream:
    """Réponse de l'IA dite PENDANT qu'elle s'écrit : chaque phrase complète reçue (brain.on_sentence) part dans une
    file que la voix lit (voice.speak_parts) ; à la fin, seul ce qui n'a pas encore été dit est ajouté."""

    def __init__(self, app):
        import queue
        self.app, self.q, self.said, self.thread = app, queue.Queue(), "", None

    @property
    def started(self):
        return self.thread is not None

    def put(self, sentence):
        from .repliques import strip_filler
        from .util import adapt_address
        self.said = (self.said + " " + sentence).strip()
        text = adapt_address(strip_filler(sentence), self.app.cfg).strip()
        if not text:
            return
        if self.thread is None:
            self.app.hud.set("speaking", 0, text)
            self.thread = threading.Thread(target=self.app.voice.speak_parts, args=(iter(self.q.get, None),),
                                           daemon=True)
            self.thread.start()
        log.info("voix pendant que l'IA écrit : %s", _privacy(text, self.app.cfg))
        self.q.put(text)

    def rest(self, reply):
        """La fin de la réponse qui n'a pas encore été dite (toute la réponse si elle a changé entre-temps)."""
        r, s = " ".join(str(reply or "").split()), " ".join(self.said.split())
        if not s:
            return str(reply or "")
        if r.startswith(s):
            return r[len(s):].strip()
        return str(reply or "")

    def finish(self, rest):
        if self.thread is None:
            return
        from .util import adapt_address
        rest = adapt_address(rest, self.app.cfg).strip() if rest else ""
        if rest:
            self.q.put(rest)
        self.q.put(None)
        self.thread.join(timeout=180)


class Jarvis:
    def __init__(self):
        self.cfg = config.LIVE["cfg"] = config.load()
        _privacy_mod.LOG_CFG = self.cfg
        self.root = tk.Tk()
        self.root.withdraw()
        try:
            # default= : toutes les fenêtres (réglages, mise à jour, messages) prennent le logo Jarvis
            self.root.iconbitmap(default=str(config.resource("assets/jarvis.ico")))
        except Exception:
            pass
        self.hud = HUD(self.root, on_click=self.listen_now, show_idle=self.cfg.get("show_idle_orb", True),
                       on_type=self.type_now, glass=not self.cfg.get("classic_orb"))
        self._proc_lock = threading.Lock()
        self._busy = False
        self._ctx = threading.local()
        self.ready = threading.Event()
        self.running = True

    # ----- traitement d'une phrase (dite ou écrite) -----
    def process(self, text, typed=False) -> bool:
        """Comprend et exécute une phrase. Renvoie True si Jarvis doit écouter la suite (mode conversation)."""
        with self._proc_lock:  # une phrase à la fois (voix et clavier peuvent arriver en même temps)
            self._busy = True
            try:
                return self._process(text, typed)
            finally:
                self._busy = False
                if typed:
                    self.hud.set("idle")

    def _process(self, text, typed):
        from . import annuler, arret
        arret.begin()  # nouvelle phrase : plus d'arrêt en cours, repère de la souris
        if not typed:  # « … la hauteur » puis « du mont Everest ? » : une pause a coupé la phrase en deux
            prev, prev_reply, at = getattr(self, "_last_voice", ("", "", 0.0))
            from .router import stitch
            joined = stitch(prev, prev_reply, time.time() - at, text)
            if joined != text:
                log.info("phrase recollée à la précédente : « %s »", joined)
                text = joined
        if getattr(self, "_suite", False) and self.OWN.match(text.strip()):  # mes propres phrases, reprises par le micro
            log.info("écho de ma propre voix : ignoré")
            return False
        self.hud.set("thinking", 0, text)
        from . import feedback
        feedback.check_complaint(self.cfg, text, *getattr(self, "_last_exchange", ("", "")))
        from .router import route, voice_command
        from . import verrou
        self._ctx.who = "phone" if getattr(self._ctx, "quiet", False) else "typed" if typed else "voice"
        self._ctx.known = self._ctx.who != "voice" or verrou.voice_ok(self.cfg, self.voice)  # retenu pour toute la demande
        if verrou.is_private(text) and not self._ctx.known:
            log.info("données privées : voix non reconnue")
            self.say(verrou.refusal(self.cfg))
            return False
        vc = voice_command(text)
        follow_up = False
        if vc:
            reply = {"learn": self.learn_voice, "train": self.train_voice}.get(vc, self.forget_voice)()
        else:
            from . import revision, urgence
            # urgence, ou « stop » pendant que le PC va s'éteindre : avant l'interro, la traduction et tout le reste
            first = urgence.check(text) or (annuler.pending() and annuler.refuse(_norm_text(text)))
            if not first and (revision.QUIZ.active() or revision.is_start(text) or revision.is_list(text)):
                reply = self.brain.ask(text)  # interro : TOUT ce qui est dit est une réponse (pas une commande)
                follow_up = not typed and self.cfg.get("conversation_mode", True) and revision.QUIZ.active()
                self._remember_action(text, reply, typed)
                self.say(reply)
                self._last_exchange = (text, reply)
                return follow_up
            from . import traduction  # mode traduction en direct : chaque phrase traduite et dite dans la langue
            tr = None if first else traduction.handle(text, lambda m: self.brain._call(m, tools=False))
            if tr is not None:
                out, lang_voice = tr
                self._say_in(out, lang_voice)
                self._last_exchange = (text, out)
                return not typed and traduction.active()
            reply = route(text)  # commandes courantes : instantané, 0 token
        stream = None
        if reply is None:
            from .repliques import strip_filler
            stream = self._speech_stream()  # la 1re phrase de l'IA est dite PENDANT qu'elle écrit la suite
            self.brain.on_sentence = stream.put if stream else None
            try:
                reply = strip_filler(self.brain.ask(text))  # jamais de « Que puis-je faire d'autre ? »
            except Exception:
                if stream:
                    stream.finish("")
                raise
            finally:
                self.brain.on_sentence = None
            try:  # « je n'ai pas compris » : 2 phrases proches que Jarvis sait faire
                from .capacites import with_suggestions
                reply = with_suggestions(text, reply)
            except Exception:
                pass
            # une question ou une discussion appelle souvent une suite : on réécoute brièvement
            follow_up = not typed and self.cfg.get("conversation_mode", True) and (
                reply.rstrip().endswith("?") or not any(k in reply.lower() for k in (
                    "lancé", "ouvert", "se lance", "fermé", "réglé", "lecture", "pause", "minuteur")))
            if getattr(self, "_suite", False) and not reply.rstrip().endswith("?"):
                # on écoutait la suite sans « Hey Jarvis » : c'est peut-être une discussion avec des amis (26/12 : Jarvis a
                # répondu à 12 phrases de Nico qui parlait à quelqu'un d'autre). Pas compris -> il se tait.
                follow_up = False
                if reply.startswith("Je n'ai rien pu faire"):
                    log.info("suite de conversation pas comprise : silence")
                    if stream:
                        stream.finish("")
                    self.hud.set("idle")
                    return False
        else:
            log.info("routeur local")
            # Jarvis a posé une question (« Pour quelle heure ? »), ou le PC va s'éteindre : on écoute la suite sans « Hey Jarvis »
            follow_up = not typed and self.cfg.get("conversation_mode", True) and ("?" in reply[-120:] or bool(annuler.pending()))
            try:  # l'IA voit aussi ce que le routeur a fait (« tu as oublié la luminosité » juste après)
                if not reply.startswith("C'est oublié"):
                    self.brain.note(text, reply)
            except Exception:
                pass
        self._remember_action(text, reply, typed)
        if stream and stream.started:
            log.info("JARVIS: %s", _privacy(reply, self.cfg))
            stream.finish(stream.rest(reply))  # seulement ce qui n'a pas déjà été dit
        else:
            if stream:
                stream.finish("")
            self.say(reply)
        feedback.check_reply(self.cfg, text, reply)
        self._last_exchange = (text, reply)
        if not typed:
            self._last_voice = (text, reply or "", time.time())
        return follow_up

    def _say_in(self, text, lang_voice=None):
        """Dit le texte avec une autre voix (mode traduction : voix anglaise, espagnole…), puis revient à la normale."""
        v = getattr(self, "voice", None)
        if v is not None and lang_voice:
            v.voice_override = lang_voice
        try:
            if lang_voice:
                log.info("JARVIS (traduction): %s", _privacy(text, self.cfg))
                if getattr(self._ctx, "quiet", False):
                    self._ctx.said.append(text)
                elif v is None:
                    self.hud.set("speaking", 0, text)
                else:
                    self.hud.set("speaking", 0, text)
                    v.speak(text)  # sans « tutoiement » : le texte est dans une autre langue
            else:
                self.say(text)
        finally:
            if v is not None:
                v.voice_override = None

    def _speech_stream(self):
        """File de phrases dites au fil de l'eau (voix seulement : pas pour le téléphone ni sans haut-parleur)."""
        if getattr(self._ctx, "quiet", False) or getattr(self, "voice", None) is None \
                or not self.cfg.get("speak_while_writing", True):
            return None
        return SpeechStream(self)

    def _remember_action(self, text, reply, typed):
        """Historique (« qu'est-ce que tu as fait aujourd'hui ? ») : tout sauf les questions sur l'historique."""
        try:
            from . import historique
            from .router import clean
            t = clean(text)
            if historique.QUERY.match(t) or historique.CLEAR.match(t):
                return
            if str(reply).startswith("C'est oublié"):  # ce qui est oublié ne doit pas rester ici
                text, reply = "oublie un souvenir", "C'est oublié."
            src = "téléphone" if getattr(self._ctx, "quiet", False) else "écrit" if typed else "voix"
            historique.add(text, reply, src, self.cfg)
        except Exception:
            log.exception("historique")

    def type_now(self):
        """Clic sur une bulle / « ✎ Écrire » / menu : écrire une commande au lieu de la dire."""
        v = getattr(self, "voice", None)
        if v and v.speaking.is_set():
            v.stop_speech.set()
        self.hud.ask_text(lambda t: threading.Thread(target=self.handle_typed, args=(t,), daemon=True).start())

    def handle_typed(self, text):
        if not getattr(self, "brain", None):
            self.hud.notify("Jarvis démarre encore, réessayez dans quelques secondes.", 5)
            return
        self._suite = False
        self._ctx.typed = True  # confirmations par boutons (pas par le micro)
        try:
            log.info("USER (écrit): %s", _privacy(text, self.cfg))
            self.process(text, typed=True)
        except Exception as e:
            log.exception("commande écrite")
            self.show_error(e)
        finally:
            self._ctx.typed = False

    def remote_command(self, text, ask) -> str:
        """Commande reçue du téléphone (Discord) : même traitement, réponse renvoyée au lieu d'être dite."""
        if not getattr(self, "brain", None):
            return "Jarvis démarre encore, réessayez dans quelques secondes."
        from . import verrou
        gate = verrou.phone_gate(self.cfg, text)
        if gate:
            log.info("téléphone : données privées, code demandé")
            if not gate[1]:
                return gate[0]
            text = gate[1]  # bon code : la demande en attente est faite
        ctx = self._ctx
        ctx.typed, ctx.ask, ctx.quiet, ctx.said = True, ask, True, []
        try:
            log.info("USER (téléphone): %s", _privacy(text, self.cfg))
            self.hud.notify(f"📱 Commande depuis le téléphone : {text[:70]}", 6)
            if self._asking and self._meanwhile(text):  # Jarvis attend un oui / non devant le PC : le téléphone n'attend pas
                return "\n".join(ctx.said) or "C'est fait."
            self.process(text, typed=True)
            return "\n".join(ctx.said) or "C'est fait."
        finally:
            ctx.typed, ctx.ask, ctx.quiet, ctx.said = False, None, False, []

    _asking, _refused = "", False  # question posée à voix haute en ce moment ; refusée depuis le téléphone

    def _meanwhile(self, text) -> bool:
        """Demande du téléphone pendant une question à voix haute : une commande simple est faite tout de suite (sans l'IA, qui est
        occupée). « Non » / « annule » répond à la question. False : il faut attendre son tour."""
        from . import annuler
        from .router import route
        if annuler.refuse(_norm_text(text)) or is_no(text) and len(text.split()) <= 4:
            self._refused = True
            log.info("question refusée depuis le téléphone")
            self.say("D'accord, je ne le fais pas.")
            return True
        reply = route(text)
        if reply is None:
            return False
        self._remember_action(text, reply, True)
        self.say(reply)
        return True

    def _announce(self, text):
        """Annonce venue d'un minuteur ou d'une vérification : dite à voix haute + bulle + téléphone."""
        self._notify_everywhere(text, 8)
        self._say_aloud(text)

    def _announce_auto(self, text):
        """Annonce que personne n'a demandée à cette heure-là (prix qui baisse, notification) : pas à voix haute la nuit si le PC
        est inoccupé. Elle est écrite et envoyée au téléphone, puis dite le matin. Rappels et minuteurs, eux, sonnent toujours."""
        self._notify_everywhere(text, 8)
        if self._quiet_now():
            log.info("nuit : annonce gardée pour le matin")
            with self._night_lock:
                self._night = (self._night + [text])[-5:]
                if len(self._night) == 1:
                    threading.Thread(target=self._morning, daemon=True, name="annonces du matin").start()
            return
        self._say_aloud(text)

    _night, _night_lock = [], threading.Lock()

    def _quiet_now(self, now=None, idle=None) -> bool:
        """« Ne pas parler tout seul la nuit » : de 22 h à 8 h, sauf si quelqu'un est devant le PC (souris ou clavier < 5 min)."""
        import datetime as _d
        if not self.cfg.get("quiet_night", True):
            return False
        hour = (now or _d.datetime.now()).hour
        if 8 <= hour < 22:
            return False
        try:
            from .usage import idle_seconds
            return (idle_seconds() if idle is None else idle) >= 300
        except Exception:
            return True

    def _morning(self):
        while self._quiet_now():
            time.sleep(60)
        with self._night_lock:
            texts, self._night = list(dict.fromkeys(self._night)), []
        if texts:
            self._say_aloud(("Cette nuit : " if len(texts) > 1 else "") + " ".join(texts))

    def _say_aloud(self, text):
        try:
            self.say(text)
        except Exception:
            log.exception("annonce")

    def show_help(self):
        from . import capacites

        def classic():
            try:
                capacites.show(self.root)
            except Exception:
                log.exception("ce que je sais faire")
        if self.cfg.get("classic_settings") or os.name != "nt":
            return classic()
        try:  # en verre ; un exemple cliqué puis « Essayer » = comme si on l'avait écrit
            capacites.open_window(on_try=lambda t: threading.Thread(target=self.handle_typed, args=(t,), daemon=True).start(),
                                  on_fail=lambda: self.root.after(0, classic), wake=self.cfg.get("wake_word"))
        except Exception:
            log.exception("ce que je sais faire en verre")
            classic()

    def _welcome(self) -> bool:
        """Fenêtre d'accueil animée (« systèmes en route », tout ce que je sais faire) : une seule fois, pour un
        Jarvis tout neuf ou ouvert depuis un cadeau ; jamais pour ceux qui mettent à jour."""
        gift = getattr(self, "_gift", None)
        if not (gift or (getattr(self, "_fresh", False) and not self.cfg.get("accueil_vu"))):
            return False
        self.cfg["accueil_vu"] = True
        try:
            config.save(self.cfg)
        except Exception:
            log.exception("accueil")
        if self.cfg.get("classic_settings") or os.name != "nt":
            self.root.after(0, self.show_help)
            return True

        def open_it():
            from . import accueil
            try:
                accueil.open_window(self.cfg, gift,
                                    on_try=lambda t: threading.Thread(target=self.handle_typed, args=(t,), daemon=True).start(),
                                    on_fail=lambda: self.root.after(0, self.show_help))
            except Exception:
                log.exception("fenêtre d'accueil")
                self.show_help()
        self.root.after(0, open_it)
        log.info("fenêtre d'accueil du premier démarrage%s", " (cadeau)" if gift else "")
        return True

    # ----- garde-fous (idées reprises de Freefall) -----
    def _is_busy(self) -> bool:
        v = getattr(self, "voice", None)
        return bool(self._busy or (v and v.speaking.is_set()) or getattr(self.hud, "countdown_win", None))

    def stop_all(self):
        """Échap deux fois : la voix se tait, la suite d'actions s'arrête, le compte à rebours est annulé."""
        v = getattr(self, "voice", None)
        if v:
            v.stop_speech.set()
        cw = getattr(self.hud, "countdown_win", None)
        if cw:
            self.root.after(0, cw[1], False)
        g = getattr(self, "_guide_win", None)
        if g is not None:
            self.root.after(0, lambda: g.winfo_exists() and g.destroy())
        self.hud.notify("Arrêté (Échap deux fois).", 3)

    def countdown(self, question, seconds=5) -> bool:
        """Avant un clic risqué : « Je clique sur « Envoyer » » avec 5 s pour annuler. Téléphone : boutons Oui / Non."""
        if getattr(self._ctx, "ask", None) or os.name != "nt":
            return self.confirm(question + " ?")
        done, ans = threading.Event(), {"ok": False}

        def result(ok):
            ans["ok"] = ok
            self.hud.countdown_win = None
            done.set()

        def show():
            try:
                self.hud.countdown(question, seconds, result)
            except Exception:
                log.exception("compte à rebours")
                self.hud.countdown_win = None
                ans["ok"] = None
                done.set()
        self.root.after(0, show)
        done.wait(seconds + 30)
        if ans["ok"] is None:  # bulle impossible : on demande comme avant
            return self.confirm(question + " ?")
        log.info("COMPTE À REBOURS: %s", "fait" if ans["ok"] else "annulé")
        return bool(ans["ok"])

    # ----- mode Guide : un élément entouré à l'écran, sans cliquer -----
    def show_target(self, rect, label) -> bool:
        if os.name != "nt" or getattr(self._ctx, "quiet", False):  # téléphone : rien à montrer sur le PC
            return False
        self.root.after(0, self._show_target, rect, label)
        return True

    def _show_target(self, rect, label):
        from . import montrer, orbe
        from .layered import Layer
        old = getattr(self, "_guide_win", None)
        try:
            if old is not None and old.winfo_exists():
                old.destroy()
        except Exception:
            pass
        l, t, r, b = (int(v) for v in rect)
        M, TOP = 60, 56
        W, H = (r - l) + 2 * M, (b - t) + 2 * M + TOP
        box = (M, M + TOP, M + (r - l), M + TOP + (b - t))
        s = self._guide_win = tk.Toplevel(self.root)
        s.overrideredirect(True)
        s.attributes("-topmost", True)
        s.geometry(f"{W}x{H}+{l - M}+{t - M - TOP}")
        try:
            layer = Layer(s, clickthrough=True)  # tous les clics passent au travers
            layer.show(orbe.guide_frame(W, H, box, label, 0.0))
        except Exception:
            log.exception("guide : anneau")
            s.destroy()
            self.hud.notify(f"C'est ici : {label}", 6)
            return
        st = {"t": 0.0}

        def step():
            if not s.winfo_exists():
                return
            st["t"] += 0.05
            try:
                if st["t"] >= montrer.SECONDS:
                    layer.close()
                    s.destroy()
                    return
                layer.show(orbe.guide_frame(W, H, box, label, st["t"]))
            except Exception:
                log.exception("guide : anneau")
                s.destroy()
                return
            s.after(50, step)
        s.after(50, step)

    def _notify_everywhere(self, text, seconds=6):
        """Bulle sur le PC + message sur le téléphone (rappels, tâches répétées), si un téléphone est relié."""
        self.hud.notify(text, seconds)
        try:
            from . import discordbot
            threading.Thread(target=discordbot.push, args=(text,), daemon=True).start()
        except Exception:
            log.exception("Discord")

    def _start_remote(self):
        """Bot Discord (contrôle depuis le téléphone), si une clé est réglée."""
        try:
            from . import discordbot
            discordbot.HANDLER = self.remote_command
            discordbot.ensure(self.cfg)
        except Exception:
            log.exception("Discord")

    def _ask_yes_no(self, question) -> bool:
        """Confirmation par boutons Oui / Non (commande écrite) : affichée par le fil de Tk, on attend la réponse."""
        done, ans = threading.Event(), {"ok": False}

        def ask():
            try:
                ans["ok"] = messagebox.askyesno("J.A.R.V.I.S.", question)
            finally:
                done.set()
        self.root.after(0, ask)
        done.wait()
        return ans["ok"]

    # ----- déclenchement manuel -----
    def listen_now(self):
        """Clic sur l'orbe / Ctrl+Alt+J : coupe Jarvis s'il parle, sinon l'écoute."""
        v = getattr(self, "voice", None)
        if not v:
            return
        if v.speaking.is_set():
            v.stop_speech.set()
        else:
            v.trigger.set()

    def hotkey_thread(self):
        """Raccourci global (Ctrl+Alt+J par défaut) via RegisterHotKey."""
        import ctypes
        from ctypes import wintypes
        mods = {"alt": 1, "ctrl": 2, "shift": 4, "win": 8}
        parts = self.cfg.get("hotkey", "ctrl+alt+j").lower().split("+")
        m = sum(mods.get(x, 0) for x in parts[:-1])
        key = ord(parts[-1].upper()) if len(parts[-1]) == 1 else 0x20
        if not ctypes.windll.user32.RegisterHotKey(None, 1, m | 0x4000, key):
            log.warning("raccourci %s indisponible", self.cfg.get("hotkey"))
            return
        msg = wintypes.MSG()
        while ctypes.windll.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:  # 0 = fin, -1 = erreur
            if msg.message == 0x0312:
                self.listen_now()

    # ----- configuration -----
    def report_problem(self):
        """Menu « Signaler un problème… » : un message facultatif, puis le journal masqué est envoyé."""
        from tkinter import simpledialog
        msg = simpledialog.askstring("Signaler un problème", "Qu'est-ce qui ne va pas ? (facultatif)\n"
                                     "Le journal de Jarvis sera envoyé, sans vos clés, mots de passe ni mails.",
                                     parent=self.root)
        if msg is None:
            return

        def run():
            ok, txt = _feedback.send_journal(self.cfg, msg)
            self.hud.notify(txt, 6)
        threading.Thread(target=run, daemon=True).start()

    def open_settings(self, first_run=False, then=None):
        def done(saved):
            if saved:
                set_autostart(self.cfg.get("_autostart", True))
                self.hud.show_idle = self.cfg.get("show_idle_orb", True)
                if getattr(self, "brain", None):
                    self._start_remote()  # clé Discord ajoutée / changée
            if then:
                then(saved)
        old = getattr(self, "_wizard", None)
        try:
            if old and old.w.winfo_exists():  # déjà ouverts (peut-être derrière une autre fenêtre) : on les remet devant
                old.w.deiconify()
                from .settings import front_then_normal
                front_then_normal(old.w, force=True)
                return
        except Exception:
            pass

        def classic():  # ancienne fenêtre Tk : pas de fenêtre web possible, ou choisie dans config.json
            from .settings import Wizard
            self._wizard = Wizard(self.root, self.cfg, first_run=first_run, on_done=done)
        if self.cfg.get("classic_settings") or os.name != "nt":
            return classic()
        try:  # nouvelle fenêtre en verre (page web dans une fenêtre WebView2)
            from . import reglages
            reglages.open_window(self.cfg, first_run=first_run,
                                 on_done=lambda saved: self.root.after(0, done, saved),
                                 on_fail=lambda: self.root.after(0, classic))
        except Exception:
            log.exception("réglages en verre")
            classic()

    def first_launch(self):
        """Premier lancement : 5 petites étapes au lieu de toute la page des Réglages (en verre, sinon Tk)."""
        def done(ok):
            if ok:
                self.start()
            else:
                self.root.destroy()
                leave()

        def classic():
            from .guide import Guide
            self._guide = Guide(self.root, self.cfg, on_done=done)
        if self.cfg.get("classic_settings") or os.name != "nt":
            return classic()
        try:
            from . import bienvenue
            bienvenue.open_window(self.cfg, on_done=lambda ok: self.root.after(0, done, ok),
                                  on_fail=lambda: self.root.after(0, classic))
        except Exception:
            log.exception("premier lancement en verre")
            classic()

    # ----- parole/écoute -----
    def on_state(self, state, level=0.0):
        if state == "idle" and self._busy:  # une phrase est en cours : le micro ne remet pas l'orbe en veille
            return
        if self.cfg.get("show_hud", True):
            self.hud.set(state, level)

    def on_brain_status(self, state, detail=None):
        """« réfléchit » (l'IA) / « action » (un outil tourne) : l'orbe montre ce que fait Jarvis."""
        if self.cfg.get("show_hud", True) and not getattr(self._ctx, "quiet", False):
            self.hud.set(state, 0, None, detail)

    def show_error(self, msg):
        """Orbe rouge + message quelques secondes, puis retour en veille."""
        self.hud.set("error", 0, f"Erreur : {_privacy_mod.redact(str(msg), getattr(self, 'cfg', None))[:100]}")  # jamais une clé à l'écran

    def say(self, text):
        from .util import adapt_address
        text = adapt_address(text, self.cfg)  # réglage « Tutoiement » : les phrases toutes faites passent au « tu »
        from . import router
        import time as _now
        router.SAID.update(text=text, t=_now.time())  # « lesquelles ? » -> « Spotify et Steam »
        if getattr(self._ctx, "quiet", False):  # commande venue du téléphone : la réponse part dans Discord
            log.info("JARVIS (téléphone): %s", _privacy(text, self.cfg))
            self._ctx.said.append(text)
            return
        log.info("JARVIS: %s", "C'est oublié." if text.startswith("C'est oublié") else _privacy(text, self.cfg))
        self.hud.set("speaking", 0, text)
        if getattr(self, "voice", None) is None:  # sans micro ni voix : la réponse reste affichée dans la bulle
            import time as _t
            _t.sleep(min(12, 2 + len(text) / 18))
            self.hud.set("idle")
            return
        self.voice.speak(text)

    def confirm(self, question) -> bool:
        ask = getattr(self._ctx, "ask", None)
        if ask:  # téléphone : boutons Oui / Non dans Discord
            ok = ask(question)
            log.info("CONFIRM (téléphone): %s", "oui" if ok else "non")
            return ok
        if getattr(self._ctx, "typed", False) or getattr(self, "voice", None) is None:
            ok = self._ask_yes_no(question)
            log.info("CONFIRM (bouton): %s", "oui" if ok else "non")
            return ok
        self._asking, self._refused = question, False
        try:
            return self._ask_aloud(question)
        finally:
            self._asking = ""

    def _ask_aloud(self, question) -> bool:
        self.say(question)
        self.voice.beep()
        ans = self.voice.listen(owner_only=True).lower()
        ok = confirms(question, ans) and not self.voice.rejected  # une autre voix ne peut pas confirmer
        if not ok and not self._refused and not self.voice.rejected and not is_no(ans):
            # rien entendu, ou réponse pas claire (« éteins le PC », 27/12 : deux « oui » perdus) : on redemande une fois
            log.info("CONFIRM: pas compris (%s), je redemande", _privacy(ans, self.cfg) or "silence")
            self.say("Je n'ai pas bien entendu. Dis juste « oui », ou « non »." if GRAVE.search(question) else "Je n'ai pas bien entendu : oui ou non ?")
            self.voice.beep()
            ans = self.voice.listen(owner_only=True).lower()
            ok = confirms(question, ans) and not self.voice.rejected
        ok = ok and not self._refused  # « non » envoyé du téléphone pendant la question
        log.info("CONFIRM: %s%s", "oui" if ok else "non", " (voix non reconnue)" if self.voice.rejected else "")
        return ok

    # ----- reconnaissance de la voix du propriétaire -----
    def learn_voice(self) -> str:
        """« Apprends ma voix » : l'utilisateur répète trois phrases, Jarvis garde son empreinte vocale (sur ce PC)."""
        import time as _t
        from . import voiceid
        if not voiceid.ready():
            self.say("Je télécharge d'abord le modèle de reconnaissance de voix, quelques secondes.")
            try:
                voiceid.download()
            except Exception as e:
                log.warning("modèle de voix : %s", e)
                return "Je n'ai pas pu télécharger le modèle de reconnaissance de voix. Vérifiez la connexion internet."
        self.say("Je vais apprendre votre voix. Répétez après moi chaque phrase, à voix normale.")
        clips = []
        for line in voiceid.LINES:
            self.say(line)
            self.voice.beep(); _t.sleep(0.25)
            self.hud.set("listening", 0, line)
            clips.append(self.voice.record_pcm())
        self.hud.set("thinking", 0, "")
        try:
            n = voiceid.enroll(clips)
        except ValueError as e:
            msg = str(e)
            return msg[:1].upper() + msg[1:] + ". Redites « apprends ma voix » pour recommencer."
        log.info("voix du propriétaire apprise (%d extraits)", n)
        return "C'est fait : désormais je n'obéis qu'à votre voix. Dites « oublie ma voix » pour revenir en arrière."

    def train_voice(self) -> str:
        """« Entraîne-toi à ma voix » : 5 « Hey Jarvis » et 10 phrases à répéter, rien à lire (voir entrainement.py)."""
        import time as _t
        from . import actions as _a, arret, entrainement, musique, stt_local, voiceid, wake
        if getattr(self, "voice", None) is None:
            return "Il me faut un micro pour cet entraînement."
        arret.begin()  # (bouton des Réglages) un ancien « Échap » ne doit pas arrêter l'entraînement tout de suite
        lang = self.cfg.get("language", "fr")

        def record():
            self.voice.beep()
            _t.sleep(0.2)
            self.hud.set("listening", 0, "")
            return self.voice.record_pcm(max_s=14.0, start_timeout=6.0)

        def write(pcm):
            try:
                return wake.write_down(pcm, lang)
            except Exception as e:
                log.warning("entraînement : %s", e)
                return ""

        def show(t):
            self.hud.set("speaking", 0, t)

        def learn_wake(clips):
            from . import reveil_perso
            w = self.voice.wake
            if getattr(w, "kind", "") != "oww" or "jarvis" not in w.name.lower():
                return 0
            return reveil_perso.learn(w.oww, clips)
        games = [k.title() for k, _ in (_a.games() or [])][:2]
        apps = (games + [a for a in type(self.voice).used_apps() if a.lower() not in (g.lower() for g in games)])[:3]
        voiced = voiceid.active() and voiceid.ready()
        msg = entrainement.run(self.say, record, self.voice.transcribe, write, apps, list(reversed(musique.past_requests()))[:2],
                               voiceid.enroll if voiced else None, arret.STOP.is_set, show, learn_wake)
        if getattr(self.voice.wake, "kind", "") == "oww":
            self.voice.wake.load_mine()
        pace = entrainement.PACE["speech_pause"]
        if pace and pace != self.cfg.get("speech_pause", "normal"):  # il fait des pauses en parlant : on attend plus longtemps
            self.cfg["speech_pause"] = pace
            config.save(self.cfg)
        self.voice.ear = wake.second_ear(self.cfg)  # les nouvelles formes servent tout de suite
        type(self.voice)._vocab_cache = (0.0, "")
        return msg

    def train_from_settings(self) -> str:
        """Bouton des Réglages : l'entraînement démarre dans la boucle d'écoute (le micro n'est ouvert qu'une fois)."""
        if getattr(self, "voice", None) is None:
            return "Micro indisponible : vérifie-le d'abord."
        self._train_asked = True
        self.voice.trigger.set()
        return "C'est parti : écoute Jarvis et répète après lui (3 minutes, rien à lire)."

    # phrases que seul Jarvis dit : « Volume réglé à 30 % » repris par le micro réglait de nouveau le volume
    OWN = re.compile(r"(?i)^(?:(?:le )?(?:volume|son) (?:réglé|remis|coupé)\b|(?:la )?luminosité (?:réglée|remise)\b|systèmes en ligne\b|arrêt (?:dans|annulé)\b|"
                     r"je (?:lance|n'ai pas réussi|ne trouve pas)\b.{3,}|c'est noté\b|d'accord, je ne\b|minuteur (?:lancé|de)\b.*\blancé\b|(?!.*\b(?:est|c'est|était|reste|trop|pas)\b)[\w ]{2,24} (?:ouvert|fermé|affiché)\.?$)")

    def _my_echo(self, text) -> bool:
        """En écoutant la suite, le micro a repris la fin de ma propre phrase (haut-parleurs forts)."""
        a, b = _norm_text(text), _norm_text(getattr(self, "_last_voice", ("", "", 0))[1])
        return len(a.split()) >= 2 and a in b

    RESCUE_NAMES = {"config.json": "tes réglages", "rappels.json": "tes rappels", "memoire.json": "tes souvenirs", "taches.json": "tes tâches",
                    "listes.json": "tes listes", "surveillances.json": "tes surveillances de prix"}

    def _tell_rescued(self):
        """Un fichier de données était abîmé (PC coupé pendant une écriture) : on le dit, au lieu de repartir de zéro en silence."""
        names = [n for n in dict.fromkeys(config.RESCUED) if n.lstrip("!") in self.RESCUE_NAMES]
        config.RESCUED.clear()
        ok = [self.RESCUE_NAMES[n] for n in names if not n.startswith("!")]
        lost = [self.RESCUE_NAMES[n[1:]] for n in names if n.startswith("!")]
        if ok:
            self.say(f"Un fichier était abîmé : j'ai repris {' et '.join(ok)} depuis ma copie de secours. Vérifie que rien ne manque.")
        if lost:
            self.say(f"Attention : {' et '.join(lost)} étaient abîmés et je n'ai pas pu les retrouver. Il faut les refaire.")

    @staticmethod
    def _owner_sure() -> bool:
        """La voix apprise du propriétaire vient d'être reconnue nettement (pas juste au-dessus du seuil)."""
        try:
            from . import voiceid
            return voiceid.active() and (voiceid.LAST["score"] or 0) >= 0.45
        except Exception:
            return False

    def _gift_code(self, who, error="") -> str:
        """Jarvis offert, protégé par un code : le proche le tape une fois. « » = plus tard."""
        try:
            return simpledialog.askstring("J.A.R.V.I.S.", (error + "\n\n" if error else "") + "Ce Jarvis t'est offert"
                                          + (f" par {who}" if who else "") + " !\nTape le code à 8 chiffres qu'on t'a donné :", parent=self.root) or ""
        except Exception:
            log.exception("code du cadeau")
            return ""

    def _private_ok(self, tool) -> bool:
        """L'IA veut lire une donnée privée : la personne qui parle en a-t-elle le droit ? (voir verrou.py)"""
        from . import verrou
        who = getattr(self._ctx, "who", "typed")
        if who == "phone":
            return verrou.phone_open(self.cfg)
        return tool not in verrou.TOOLS or getattr(self._ctx, "known", True)

    def forget_voice(self) -> str:
        from . import voiceid
        from . import reveil_perso
        profile = config.APP_DIR / "voix_profil.json"
        if not (voiceid.active() or profile.exists() or reveil_perso.FILE.exists()):
            return "Je n'avais pas encore appris votre voix."
        if not self.confirm("J'oublie ta voix ? N'importe qui pourra alors me commander."):
            return "D'accord, je la garde."
        mine = reveil_perso.forget()
        (config.APP_DIR / "voix_profil.json").unlink(missing_ok=True)
        if mine and getattr(getattr(self, "voice", None), "wake", None) is not None:
            self.voice.wake.mine = None
        if voiceid.forget() or mine:
            log.info("empreinte vocale supprimée")
            return "C'est oublié : j'écoute de nouveau tout le monde."
        return "Je n'avais pas encore appris votre voix."

    def loop(self):
        from .voice import Voice
        try:
            from . import wake
            from .util import set_wake
            set_wake(wake.current(self.cfg))  # « Ordinateur, ouvre Word » compris aussi à l'écrit et sur Discord
        except Exception:
            log.exception("mot de réveil")
        try:
            self.voice = Voice(self.cfg, self.on_state)
            self.voice.on_chunk = self.hud.follow  # la bulle défile en même temps que Jarvis parle
            self.voice.on_notice = lambda t: self.hud.notify(t, 10)
            if getattr(self.voice.wake, "error", ""):  # mot choisi impossible dès le démarrage : on le dit
                self.voice.on_notice(f"« {self.voice.wake_cfg} » impossible ({self.voice.wake.error}) : "
                                     "dites « Hey Jarvis ».")
        except Exception as e:
            log.exception("voice init")
            self.voice = None
            self.root.after(0, lambda e=e: messagebox.showerror("J.A.R.V.I.S.", f"Micro ou détecteur indisponible :\n{e}"))
        self.brain = Brain(self.cfg, self.say, self.confirm)
        self.brain.private_ok = self._private_ok
        self.brain.on_status = self.on_brain_status
        from . import router as _r
        _r.route.confirm = self.confirm  # « clique sur… » demande toujours confirmation
        _r.route.announce = self._announce  # Pomodoro : « pause de 5 minutes »
        _r.route.show_help = lambda: self.root.after(0, self.show_help)
        from . import montrer as _m, vision as _v
        _m.SHOW = self.show_target  # mode Guide : l'élément entouré à l'écran
        _v.COUNTDOWN = self.countdown  # clic risqué : bulle « Annuler / Maintenant »
        if os.name == "nt":  # Échap deux fois = tout arrêter (seulement quand Jarvis travaille ou parle)
            from . import arret as _ar
            threading.Thread(target=_ar.watch, args=(self._is_busy, self.stop_all), daemon=True).start()
        from . import actions as _a
        _a.on_problem = self._announce  # action vérifiée après coup qui a échoué : on le dit
        self._start_remote()
        try:  # temps passé sur les applis (noms d'applis seulement, reste sur le PC)
            from . import usage
            usage.start(self.cfg)
        except Exception:
            log.exception("temps d'écran")
        try:  # devoirs du jour envoyés sur Discord (17 h 30 par défaut)
            from . import devoirs
            devoirs.start(self.cfg)
        except Exception:
            log.exception("devoirs")
        try:  # nouvelles notifications Windows annoncées (option « read_notifications », coupée par défaut)
            from . import notifs
            notifs.start(self.cfg, self._announce_auto)
        except Exception:
            log.exception("notifications")
        try:  # prix surveillés (« préviens-moi si le prix baisse ») : relus toutes les 3 h, sans IA
            from . import surveille
            surveille.start(self._announce_auto)
        except Exception:
            log.exception("surveillance des prix")
        try:  # noms et emplacements des fichiers du PC (jamais leur contenu), pour les retrouver à la voix
            from . import fichiers
            fichiers.start(self.cfg)
        except Exception:
            log.exception("index des fichiers")
        if self.voice is None:  # pas de micro : on peut quand même écrire à Jarvis
            from . import assistant
            assistant.start_scheduler(self.say, self._notify_everywhere)
            self.ready.set()
            self.hud.notify("Micro indisponible : clic droit sur l'orbe (ou menu près de l'horloge) pour écrire à Jarvis", 30)
            self._welcome()
            return
        try:  # au démarrage : ne remplace le modèle que s'il n'existe plus
            model = self.brain.pick_model(keep=self.cfg.get("llm_model"))
            if model != self.cfg.get("llm_model"):
                log.info("modèle %s -> %s", self.cfg.get("llm_model"), model)
                self.cfg["llm_model"] = model
                config.save(self.cfg)
        except Exception as e:
            log.warning("pick_model: %s", e)
        threading.Thread(target=actions.scan_apps, daemon=True).start()
        from . import voiceid
        threading.Thread(target=voiceid.warmup, daemon=True).start()
        from . import assistant
        assistant.start_scheduler(self.say, self._notify_everywhere)
        self.ready.set()
        threading.Thread(target=self.hotkey_thread, daemon=True).start()
        hk = self.cfg.get("hotkey", "ctrl+alt+j").upper()
        ww = getattr(self.voice, "wake_name", "Hey Jarvis") if getattr(self, "voice", None) else "Hey Jarvis"
        gift = getattr(self, "_gift", None)
        try:  # une erreur dans le mot d'accueil ne doit jamais empêcher Jarvis d'écouter
            if self._welcome():  # tout premier démarrage : fenêtre d'accueil animée, lue à voix haute
                from .accueil import speech
                self.say(speech(self.cfg, gift, ww))
            elif gift:  # premier lancement d'un Jarvis offert : le message de Noël à la place du bonjour habituel
                from .cadeau import greeting
                self.say(greeting(gift).replace("{wake}", ww))
            else:
                self.say(f"Systèmes en ligne. À votre service, {self.cfg.get('user_name') or 'Monsieur'}.")
            self.hud.notify(f"Dites « {ww} », appuyez sur {hk} ou cliquez sur l'orbe. Cliquez sur cette bulle pour écrire.", 10)
            self._voice_tip()
            self._tell_rescued()
            self._maybe_briefing()
        except Exception:
            log.exception("accueil")
        fails, announced, follow_up = 0, False, False
        while self.running:
            try:
                if self.cfg.get("pause_when_locked", True) and session_locked():
                    import time as _t
                    while self.running and session_locked():
                        _t.sleep(2)  # personne ne doit commander un PC verrouillé
                    self._maybe_briefing()  # au déverrouillage du matin
                    continue
                if follow_up:  # mode conversation : on écoute la suite sans « Hey Jarvis »
                    how = "suite"
                    self.voice.preroll = []; self.voice.needs_verify = False
                else:
                    how = self.voice.wait_for_wake()
                score = self.voice.last_score
                log.info("réveil: %s (score %.2f%s)", how, score, ", deuxième oreille" if getattr(self.voice, "trusted", False) else "")
                if getattr(self, "_train_asked", False):
                    self._train_asked = False
                    try:
                        self.voice.stream.stop(); self.voice.stream.close()
                    except Exception:
                        pass
                    self.voice.stream = None
                    with self._proc_lock:  # une seule chose à la fois : ni téléphone ni clavier pendant l'entraînement
                        self._busy = True
                        try:
                            self.say(self.train_voice())
                        finally:
                            self._busy = False
                    continue
                follow_up = False
                ducked = self._duck() if self.cfg.get("duck_music", True) else False
                self.voice.beep()
                self.hud.set("listening", 0, "")
                try:
                    # clic sur l'orbe / raccourci : c'est forcément quelqu'un devant le PC -> pas de vérification
                    text = self.voice.listen(start_timeout=4.0 if how == "suite" else 5.0, owner_only=how != "manual")
                finally:
                    if ducked:
                        self._unduck()
                if self.voice.rejected:
                    log.info("voix non reconnue : phrase ignorée")
                    self.hud.set("idle")
                    self.hud.notify("Voix non reconnue : je n'obéis qu'à mon propriétaire.", 3)
                    continue
                if how == "suite" and len(text) < 2:
                    self.hud.set("idle")
                    continue
                fails, announced = 0, False
                if how == "wake" and self.voice.needs_verify:
                    from .router import looks_like_command
                    # rejeté seulement si RIEN ne confirme : ni la deuxième oreille, ni le mot, ni une commande, ni la voix
                    # du propriétaire bien reconnue après un réveil correct (28/12 : Nico était reconnu à 0,50-0,57 et ses
                    # phrases étaient quand même jetées)
                    if not (getattr(self.voice, "trusted", False) or has_wake_word(text) or looks_like_command(text)
                            or (score >= 0.3 and self._owner_sure() and speaks_to_me(text))):
                        log.info("réveil incertain rejeté (pas de « Jarvis » entendu) : %s", _privacy(text, self.cfg))
                        self.hud.set("idle")
                        continue
                if how == "wake" and getattr(self.voice, "trusted", False):
                    text = after_wake(text)
                if only_wake_word(text):  # juste « Hey Jarvis » : il répond et écoute la suite, sans l'IA
                    log.info("USER: %s (mot de réveil seul)", _privacy(text, self.cfg))
                    self.say("Oui ?")
                    follow_up = True
                    continue
                text = strip_wake_word(text)
                log.info("USER: %s", _privacy(text, self.cfg))
                if len(text) < 2:
                    self.hud.set("idle")
                    self.hud.notify("Je n'ai rien entendu.", 3)
                    continue
                self._suite = how == "suite"
                if self._suite and self._my_echo(text):
                    log.info("écho de ma propre voix : ignoré")
                    self.hud.set("idle")
                    continue
                follow_up = self.process(text)
            except Exception as e:
                import time as _t
                log.exception("loop")
                msg = str(e)
                try:
                    import traceback
                    from . import feedback
                    where = traceback.extract_tb(e.__traceback__)[-1]  # (toujours au moins une ligne : l'erreur vient d'être levée)
                    feedback.record(self.cfg, "exception", "",
                                    f"{type(e).__name__}: {msg[:380]} @ {where.filename.split(chr(92))[-1]}:{where.lineno}")
                except Exception:
                    pass
                fails += 1
                import requests
                net = isinstance(e, (requests.ConnectionError, requests.Timeout))
                audio = not net and any(k in f"{type(e).__name__} {msg}".lower() for k in ("portaudio", "device", "stream", "host error", "mme error"))
                follow_up = False
                try:  # (prévenir peut échouer aussi : la boucle d'écoute, elle, ne doit jamais s'arrêter)
                    if re.search(r"\b401\b", msg):
                        self.say("Ma clé API semble invalide. Vérifiez-la dans les réglages.")
                    elif re.search(r"\b429\b", msg):
                        self.say("Quota gratuit atteint pour le moment. Réessayez dans une minute.")
                    elif audio:
                        if not announced:  # une seule annonce, puis réessais silencieux
                            self.hud.notify("Micro indisponible — je réessaie automatiquement", 15)
                            announced = True
                    elif net and fails <= 2:
                        self.say("Je n'arrive pas à joindre internet : je n'ai pas pu comprendre ce que vous avez dit.")
                    elif fails <= 2:
                        self.say("Désolé, un problème est survenu.")
                    if audio:
                        self.hud.set("idle")
                        reset_audio(self.voice)  # « Invalid stream pointer » (veille, casque changé) : sinon chaque réessai échoue pareil
                    else:
                        self.show_error(msg)
                except Exception:
                    log.exception("loop : message d'erreur")
                _t.sleep(min(60, 2 ** min(fails, 6)))  # 2, 4, 8… 60 s : jamais de boucle folle

    def _rollback(self):
        from . import updater
        if not messagebox.askyesno("J.A.R.V.I.S.", "Revenir à la version précédente de Jarvis ?"):
            return
        if updater.rollback():
            skip_this_version(self.cfg)
            self.running = False; self.root.destroy(); leave()
        messagebox.showinfo("J.A.R.V.I.S.", "Aucune version précédente disponible.")

    def _uninstall(self):
        from . import updater
        if not messagebox.askyesno("J.A.R.V.I.S.", "Désinstaller Jarvis ?\n\nSeront supprimés : le programme, vos "
                                   "réglages (clés comprises), le journal, le démarrage automatique et les raccourcis."):
            return
        updater.uninstall()
        self.running = False; self.root.destroy(); leave()

    def _voice_tip(self):
        """Une seule fois : faire connaître la reconnaissance de voix (sans parler, juste une bulle)."""
        try:
            from . import voiceid
            if voiceid.active() or self.cfg.get("_voice_tip_shown"):
                return
            self.cfg["_voice_tip_shown"] = True
            config.save(self.cfg)
            def later():
                import time as _t
                _t.sleep(12)
                self.hud.notify("Nouveau : dites « Hey Jarvis, apprends ma voix » pour qu'il n'obéisse qu'à vous.", 12)
            threading.Thread(target=later, daemon=True).start()
        except Exception:
            log.exception("astuce voix")

    def _maybe_briefing(self):
        """Briefing automatique, une fois par jour, au premier démarrage/déverrouillage entre 6 h et 11 h."""
        import datetime as _d
        now = _d.datetime.now()
        if not self.cfg.get("morning_briefing", True) or not 6 <= now.hour < 11:
            return
        if self.cfg.get("_last_briefing") == now.date().isoformat():
            return
        self.cfg["_last_briefing"] = now.date().isoformat()
        config.save(self.cfg)
        from . import assistant
        try:
            self.say(assistant.briefing(self.cfg.get("user_name", "")))
        except Exception:
            log.exception("briefing")

    # ----- musique baissée pendant l'écoute -----
    def _duck(self) -> bool:
        try:
            from . import media
            return media.duck()
        except Exception:
            pass
        return False

    def _unduck(self):
        def run():
            import time as _t
            _t.sleep(0.3)
            try:
                from . import media
                media.unduck()
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()

    # ----- icône système -----
    def tray(self):
        import pystray
        from PIL import Image

        def pause(icon, item):
            v = getattr(self, "voice", None)
            if v is None:
                self.hud.notify("Micro indisponible pour l'instant.", 5)
            else:
                v.paused = not v.paused

        def settings(icon, item):
            self.root.after(0, self.open_settings)

        def logs(icon, item):
            os.startfile(str(config.LOG_FILE))

        def autostart(icon, item):
            set_autostart(not STARTUP_LNK.exists())

        def toggle_orb(icon, item):
            self.hud.show_idle = not self.hud.show_idle
            self.cfg["show_idle_orb"] = self.hud.show_idle
            config.save(self.cfg)

        def rescan(icon, item):
            threading.Thread(target=actions.scan_apps, daemon=True).start()

        def quit_(icon, item):
            self.running = False
            icon.stop()
            self.root.after(0, self.root.destroy)

        # menu court (demande de Tomas) : le reste est dans Réglages › PC › Outils
        from . import reglages
        reglages.TOOLS.update({
            "update": self.update_from_settings,  # réponse dans les Réglages, fenêtre en verre devant
            "rescan": lambda: rescan(None, None),
            "macros": lambda: (__import__("jarvis.macros", fromlist=["load"]).load(),
                               os.startfile(str(config.APP_DIR / "macros.json"))),
            "journal": lambda: logs(None, None),
            "train": self.train_from_settings,
            "rollback": lambda: self.root.after(0, self._rollback),
            "uninstall": lambda: self.root.after(0, self._uninstall),
        })
        menu = pystray.Menu(
            pystray.MenuItem(lambda it: f"J.A.R.V.I.S. — dites « {getattr(getattr(self, 'voice', None), 'wake_name', None) or self.cfg.get('wake_word') or 'Hey Jarvis'} »", None, enabled=False),
            pystray.MenuItem("Écouter maintenant", lambda i, it: self.listen_now(), default=True),
            pystray.MenuItem("Écrire à Jarvis…", lambda i, it: self.root.after(0, self.type_now)),
            pystray.MenuItem("Ce que je sais faire…", lambda i, it: self.root.after(0, self.show_help)),
            pystray.MenuItem("Réglages…", settings),
            pystray.MenuItem("Micro en pause", pause,
                             checked=lambda i: getattr(getattr(self, "voice", None), "paused", False)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quitter", quit_),
        )
        icon = pystray.Icon("jarvis", Image.open(config.resource("assets/tray.png")), "J.A.R.V.I.S.", menu)
        icon.run_detached()

    def update_from_settings(self) -> str:
        """Bouton « Rechercher une mise à jour » des Réglages : la réponse s'affiche DANS les Réglages (avant : boîte
        Windows ouverte derrière la fenêtre des Réglages, 18/12) ; s'il y en a une, la fenêtre en verre s'ouvre devant."""
        from . import updater, __version__
        info = updater.check()
        if not info:
            if getattr(updater.check, "failed", False):
                return "Impossible de vérifier : GitHub ne répond pas (pas d'internet ?)."
            return f"Jarvis est à jour (v{__version__})."
        tag, url, notes = info
        if not getattr(sys, "frozen", False):
            return f"Nouvelle version {tag} disponible : relancez l'installateur (mode script)."

        def run():
            res = None
            if not self.cfg.get("classic_settings"):
                try:
                    from . import maj
                    res = maj.propose(tag, notes, __version__, url, updater.install)
                except Exception:
                    log.exception("fenêtre de mise à jour")
            if res is None:  # pas de fenêtre web : l'ancienne boîte
                self.root.after(0, lambda: self._ask_install(tag, url, notes))
            elif res:
                self.running = False
                leave()
        threading.Thread(target=run, daemon=True).start()
        return f"Nouvelle version {tag} : la fenêtre de mise à jour s'ouvre."

    def check_update(self, manual=False):
        from . import updater, __version__
        info = updater.check()
        if not info:
            if manual:
                self.root.after(0, lambda: messagebox.showinfo("J.A.R.V.I.S.", f"Jarvis est à jour (v{__version__})."))
            return
        tag, url, notes = info
        self.root.after(0, lambda: self._ask_install(tag, url, notes))

    def _ask_install(self, tag, url, notes):
        from . import updater, __version__
        if messagebox.askyesno("J.A.R.V.I.S. — mise à jour",
                               f"Nouvelle version {tag} disponible (actuelle : v{__version__}).\n\n{notes}\n\nInstaller maintenant ?"):
            try:
                if updater.install(url):
                    self.running = False
                    self.root.destroy()
                    leave()
                else:
                    messagebox.showinfo("J.A.R.V.I.S.", "Mode script : relance INSTALLER JARVIS.bat après avoir téléchargé la nouvelle version.")
            except Exception as e:
                messagebox.showerror("J.A.R.V.I.S.", f"Échec de la mise à jour :\n{e}")

    def update_before_start(self) -> bool:
        """Vérifie les mises à jour avant de lancer quoi que ce soit. True = on quitte pour mettre à jour."""
        from . import updater, __version__
        info = updater.check()
        if not info or not getattr(sys, "frozen", False):
            return False
        tag, url, notes = info
        if tag == self.cfg.get("_skip_version"):  # version abandonnée (« revenir à la version précédente ») : pas reproposée au démarrage
            log.info("mise à jour %s ignorée : retour à la version précédente demandé", tag)
            return False
        if not self.cfg.get("classic_settings"):
            try:  # fenêtre en verre : proposition + anneau de progression ; None = pas de fenêtre web
                from . import maj
                res = maj.propose(tag, notes, __version__, url, updater.install)
                if res is not None:
                    return res
            except Exception:
                log.exception("fenêtre de mise à jour")
        if not messagebox.askyesno("J.A.R.V.I.S. — mise à jour",
                                   f"Nouvelle version {tag} disponible (actuelle : v{__version__}).\n\n{notes}\n\n"
                                   "Installer maintenant ? Jarvis redémarrera tout seul."):
            return False
        w = tk.Toplevel(self.root)
        w.title("J.A.R.V.I.S."); w.configure(bg="#03060C"); w.attributes("-topmost", True)
        w.geometry(f"360x110+{(w.winfo_screenwidth()-360)//2}+{(w.winfo_screenheight()-110)//2}")
        lbl = tk.Label(w, text="Téléchargement de la mise à jour…", fg="#E8FBFF", bg="#03060C",
                       font=("Segoe UI", 11)); lbl.pack(pady=(22, 10))
        bar = tk.Canvas(w, width=300, height=6, bg="#12324A", highlightthickness=0); bar.pack()

        def prog(p):
            bar.delete("all"); bar.create_rectangle(0, 0, int(300 * p), 6, fill="#29D8FF", width=0)
            lbl.config(text=f"Téléchargement de la mise à jour… {int(p*100)} %")
            w.update()
        try:
            ok = updater.install(url, prog)
            lbl.config(text="Installation… Jarvis va redémarrer."); w.update()
            return ok
        except Exception as e:
            log.exception("update")
            messagebox.showerror("J.A.R.V.I.S.", f"Échec du téléchargement de la mise à jour :\n{e}")
            return False

    def start(self):
        splash(self.root, self.ready, glass=not self.cfg.get("classic_orb"))
        threading.Thread(target=self.loop, daemon=True).start()
        threading.Thread(target=self._prefetch_updates, daemon=True).start()
        from . import plantage
        plantage.report(self.cfg)
        self.tray()

    def _prefetch_updates(self):
        """Mise à jour téléchargée EN AVANCE (3 min après le démarrage, puis toutes les 6 h) : au prochain démarrage,
        elle s'installe tout de suite (audit point 4)."""
        time.sleep(180)
        while True:
            try:
                from . import updater
                updater.prefetch()
            except Exception as e:
                log.info("téléchargement en avance de la mise à jour impossible : %s", e)
            time.sleep(6 * 3600)

    def run(self):
        try:
            from . import __version__
            from .updater import cleanup_temp, sync_installed_version
            threading.Thread(target=cleanup_temp, daemon=True).start()
            sync_installed_version(__version__)  # « Applications installées » : bonne version après une mise à jour
        except Exception:
            pass
        try:  # une panne de la mise à jour ne doit jamais empêcher Jarvis de démarrer
            if self.update_before_start():
                self.root.destroy()
                leave()
        except Exception:
            log.exception("vérification de mise à jour au démarrage")
        self._fresh = not config.has_brain(self.cfg)  # Jarvis tout neuf : fenêtre d'accueil au premier démarrage
        try:  # Jarvis offert (Réglages › PC › « Préparer un cadeau ») : déjà réglé, clés chiffrées ici
            from . import cadeau
            self._gift = cadeau.apply(self.cfg, ask=self._gift_code)
            if self._gift and os.name == "nt":  # pas de premier lancement guidé : « lancer au démarrage » réglé ici
                set_autostart(self.cfg.get("_autostart", True))
        except Exception:
            log.exception("cadeau")
        if self.cfg.get("private_to_all") is None:  # données privées à la voix apprise seulement : d'office sur un Jarvis neuf ; ceux qui
            try:                                    # s'en servaient déjà sans avoir appris leur voix gardent leurs habitudes (Réglages)
                from . import voiceid
                self.cfg["private_to_all"] = not self._fresh and not voiceid.active()
                config.save(self.cfg)
            except Exception:
                log.exception("données privées")
        if not config.has_brain(self.cfg):  # ni clé Groq / Gemini, ni IA locale : premier lancement guidé
            self.first_launch()
        else:
            self.start()
        self.root.mainloop()
        from . import plantage
        plantage.stop()


def single_instance() -> bool:
    """Empêche deux Jarvis en même temps (un seul en arrière-plan)."""
    import ctypes
    ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\JarvisAssistantMutex")
    return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def selftest() -> int:
    """Jarvis.exe --selftest : vérifie que tout est bien embarqué (utilisé par GitHub à chaque version)."""
    out, ok = [], True
    def step(name, fn):
        nonlocal ok
        try:
            r = fn(); out.append(f"OK   {name} {r or ''}")
        except Exception as e:
            ok = False; out.append(f"FAIL {name}: {e!r}")
    from . import __version__
    step("version", lambda: __version__)
    step("assets", lambda: all(config.resource(f"assets/{f}").exists() for f in ("jarvis.ico", "logo.png", "tray.png")) or 1/0)
    step("numpy+sounddevice", lambda: __import__("sounddevice").__version__)
    step("edge_tts", lambda: __import__("edge_tts").__name__)
    step("uiautomation", lambda: __import__("uiautomation").GetRootControl().ClassName or "ok")
    step("pystray", lambda: __import__("pystray").__name__)
    def oww():
        from openwakeword.model import Model
        m = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
        import numpy as np
        return f"score silence={max(m.predict(np.zeros(1280, dtype=np.int16)).values()):.3f}"
    step("openwakeword hey_jarvis", oww)
    def vosk_test():  # mot de réveil au choix : moteur présent dans l'exe x64 (pas de version ARM64)
        from . import wake
        if __import__("platform").machine().upper() == "ARM64":
            return "non disponible sur ARM64 (Hey Jarvis seulement)"
        import vosk
        vosk.SetLogLevel(-1)
        return f"Vosk prêt ; « Ordinateur » -> {wake.core_word('Ok ordinateur')}"
    step("mot de réveil personnalisé (Vosk)", vosk_test)
    def verre_test():  # fenêtres en verre : pages dans l'exe, serveur local protégé par jeton, moteur WebView2
        import urllib.error
        import urllib.request
        from . import bienvenue, capacites, maj, reglages, webui  # noqa: F401 (routes des pages)
        for f in ("reglages.html", "reglages.js", "maj.html", "bienvenue.html", "bienvenue.js", "capacites.html", "verre.css", "commun.js"):
            if not (webui.WEB / f).is_file():
                raise RuntimeError(f"page absente de l'exe : {f}")
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # jamais par un proxy : c'est ce PC
        page = op.open(webui.url("reglages"), timeout=5).read()
        if b"onglets" not in page or webui.server().token.encode() not in page:
            raise RuntimeError("page des Réglages incomplète")
        try:
            op.open(webui.url("reglages").split("?")[0], timeout=5)
            raise RuntimeError("page servie sans jeton")
        except urllib.error.HTTPError as e:
            if e.code != 403:
                raise
        if __import__("platform").machine().upper() == "ARM64":
            return "pages OK ; ARM64 : fenêtre Edge"
        from webview.platforms import winforms
        r = getattr(winforms, "renderer", "?")
        return f"pages OK ; moteur : {r}" + ("" if r == "edgechromium" else " (WebView2 absent : fenêtre Edge)")
    step("fenêtres en verre", verre_test)
    def methodes():  # garde-fou 2.2.36 : une méthode appelée mais effacée = plantage au lancement
        from .hud import HUD
        miss = {c.__name__: missing_methods(c) for c in (Jarvis, HUD)}
        miss = {k: v for k, v in miss.items() if v}
        if miss:
            raise RuntimeError(f"méthodes manquantes : {miss}")
        return "toutes présentes"
    step("méthodes de Jarvis", methodes)
    def orbe_test():  # orbe en verre : dessin + police Segoe UI trouvée (sinon texte illisible)
        from . import orbe
        img = orbe.render(440, 210, 348, 93, "speaking", 1.0, 0.3, text="Bonjour", header="JARVIS", label="J.A.R.V.I.S.")[0]
        if img.getchannel("A").getpixel((348, 93)) != 255:
            raise RuntimeError("orbe vide")
        f = orbe.font(14)
        return "dessin OK ; police " + (getattr(f, "path", "") or "par défaut").replace("\\", "/").split("/")[-1]
    step("orbe en verre", orbe_test)
    step("chiffrement de la clé (DPAPI)", lambda: config._unprotect(config._protect("test")) == "test" or 1/0)
    step("architecture", lambda: ("ARM64 natif" if __import__("platform").machine().upper() == "ARM64" else
                                  __import__("platform").machine()) + (" sur PC ARM64" if __import__("jarvis.updater", fromlist=["x"]).native_arm64() else ""))
    step("moteurs ONNX (accélération)", lambda: ", ".join(__import__("jarvis.stt_local", fromlist=["x"]).providers()))
    step("dossiers Windows réels", lambda: config.known_folder("Documents"))
    step("contrôle média Windows (winrt)", lambda: f"{len(__import__('jarvis.media', fromlist=['sessions']).sessions())} session(s)")
    step("modules", lambda: [__import__(f"jarvis.{m}") for m in ("actions", "brain", "router", "settings", "updater", "hud", "voice", "util", "media", "vision", "gemini", "uiclick", "feedback", "weather", "macros", "assistant", "stt_local", "voiceid", "systeme", "privacy", "taches", "discordbot", "memoire", "mail", "agenda", "tts", "usage", "historique", "fichiers", "trajet", "devoirs", "fenetres", "ocr", "listes", "repliques", "capacites", "cours", "revision", "wake", "guide", "musique", "dossiers", "webui", "reglages", "maj", "bienvenue", "orbe", "layered", "sons", "navigateur", "recherche", "surveille", "notifs", "traduction", "jeux", "spotify", "discord_app", "comprendre", "entrainement", "reveil_perso", "reveil_moyenne", "annuler", "dates", "urgence", "applis", "verrou", "plantage", "accueil", "arret", "cadeau", "cerveau", "config", "montrer", "outils")] and "ok")
    def ocr_test():  # les modules doivent être dans l'exe ; une langue manquante sur ce PC n'est pas une panne
        __import__("winrt.windows.graphics.imaging"); __import__("winrt.windows.storage")
        eng = __import__("jarvis.ocr", fromlist=["x"])._engine()
        return f"langue {eng.recognizer_language.language_tag}" if eng else "aucune langue installée sur ce PC"
    step("lecture d'écran (OCR Windows)", ocr_test)
    step("masquage des secrets", lambda: __import__("jarvis.privacy", fromlist=["x"]).redact("code : 482913") == "code : [masqué]" or 1/0)
    step("état du PC", lambda: __import__("jarvis.systeme", fromlist=["x"]).status()[:90])
    step("tâches répétées", lambda: (lambda t: f"{t['time']} {t['action']}" if t and t.get("action") == "shutdown" else 1/0)(
        __import__("jarvis.taches", fromlist=["x"]).parse("tous les soirs à 22h éteins l'ordi")))
    step("téléphone (Discord)", lambda: __import__("websocket") and __import__("jarvis.discordbot", fromlist=["x"]).invite_url("1")[:40])
    def agenda_test():
        import datetime as _dt
        from . import agenda
        ics = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:a\r\nSUMMARY:Cours\r\n"
               "DTSTART;TZID=Europe/Paris:20260105T090000\r\nDTEND;TZID=Europe/Paris:20260105T100000\r\n"
               "RRULE:FREQ=WEEKLY;BYDAY=MO\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n").encode()
        agenda._cache["selftest"] = (__import__("time").time(), __import__("icalendar").Calendar.from_ical(ics))
        try:
            evs = agenda.events({"agenda_url": "selftest"}, _dt.date(2026, 12, 14), 7)
        finally:
            agenda._cache.pop("selftest", None)
        return f"{len(evs)} cours le lundi {evs[0]['start']:%d/%m %H:%M}" if len(evs) == 1 else 1 / 0
    step("agenda (iCal, fuseaux horaires)", agenda_test)
    step("temps d'écran (appli au premier plan)", lambda: (lambda u: f"{u.pretty(u.foreground()[0]) or '(aucune)'}, "
                                                       f"inactif depuis {u.idle_seconds():.0f} s")(__import__("jarvis.usage", fromlist=["x"])))
    def files_test():  # index des fichiers (sqlite embarqué) sur un dossier temporaire, sans toucher au vrai index
        import tempfile
        from pathlib import Path as _P
        from . import fichiers as F
        d = _P(tempfile.mkdtemp())
        (d / "Cours").mkdir(); (d / "Cours" / "Rapport_Stage_v3_FINAL.docx").write_text("x")  # contrôle ok : dossier temporaire
        (d / "Photos ski 2025").mkdir(); (d / "liste courses.txt").write_text("x")  # contrôle ok
        old = F.DB
        F.DB = d / "test.db"
        try:
            n = F.scan(roots=[str(d)], pause=0)
            h = F.find("mon rapport de stade")
            return f"{n} noms, « rapport de stade » -> {h[0]['name']}" if h and h[0]["name"].startswith("Rapport_Stage") else 1 / 0
        finally:
            F.DB = old
    step("index des fichiers (recherche approximative)", files_test)
    step("applis au démarrage", lambda: f"{len(__import__('jarvis.systeme', fromlist=['x']).startup_entries())} entrée(s)")

    def voice_id():
        import numpy as np
        from . import voiceid
        feats = voiceid.fbank(np.zeros(16000, dtype=np.float32))
        if not voiceid.ready():
            return f"calcul audio ok {feats.shape}, modèle pas encore téléchargé"
        rng = np.random.default_rng(0)
        e = voiceid._embed_voiced((rng.normal(0, 0.1, 32000)).astype(np.float32))
        return f"modèle chargé, empreinte de {len(e)} nombres"
    step("reconnaissance de voix", voice_id)
    step("routeur", lambda: __import__("jarvis.router", fromlist=["route"]).route("raconte une blague") is None or 1/0)
    offline = "--offline" in sys.argv
    try:  # test réseau réel (informatif, ne bloque pas la publication)
        if offline:
            raise RuntimeError("hors ligne")
        from .weather import weather
        out.append("INFO météo Nice demain : " + weather("Nice", "demain"))
        out.append("INFO météo position auto : " + weather("", "aujourd'hui"))
    except Exception as e:
        out.append(f"WARN météo : {e!r}")
    try:
        if offline:
            raise RuntimeError("hors ligne")
        from . import actions
        for q in ("nahar pnl", "naha pnl", "au dd pnl", "alors on dance stromae"):
            cq = actions.correct_query(q)
            vid = actions._youtube_id(cq + " audio")
            out.append(f"INFO musique « {q} » -> « {cq} » -> https://youtu.be/{vid}")
    except Exception as e:
        out.append(f"WARN musique : {e!r}")
    report = Path(sys.executable).parent / "selftest.txt"
    report.write_text("\n".join(out) + f"\nRESULT {'OK' if ok else 'FAIL'}\n", encoding="utf-8")  # contrôle ok : rapport de l'auto-test
    return 0 if ok else 1


def reset_audio(voice=None):
    """Relance PortAudio : la liste des micros est relue (après une mise en veille ou un casque branché / débranché,
    l'ancien flux devient invalide : « Invalid stream pointer [PaErrorCode -9988] », journal du 18/12)."""
    try:
        import sounddevice as sd
        from . import reglages, voice as _v
        if not _v._barge_lock.acquire(timeout=3):  # quelqu'un écoute encore : couper le son sous ses pieds tuerait le programme
            return False
        try:
            if voice is not None and getattr(voice, "stream", None) is not None:
                try:
                    voice.stream.close()
                except Exception:
                    pass
                voice.stream = None
            if getattr(reglages.ctx, "stream", None) is not None:  # vu-mètre des Réglages
                reglages.stop_meter()
            sd._terminate()
            sd._initialize()
        finally:
            _v._barge_lock.release()
        log.info("micro : son relancé (PortAudio)")
        return True
    except Exception as e:
        log.warning("micro : relance du son impossible (%s)", e)
        return False


def main():
    if len(sys.argv) >= 4 and sys.argv[1] == "--uiclick":  # clic précis, isolé dans son propre processus
        from .uiclick import cli
        cli(sys.argv[2], " ".join(sys.argv[3:]))
        return
    if len(sys.argv) >= 4 and sys.argv[1] == "--uilocate":  # mode Guide : où est l'élément (sans cliquer)
        from .uiclick import locate_cli
        locate_cli(sys.argv[2], " ".join(sys.argv[3:]))
        return
    if len(sys.argv) >= 4 and sys.argv[1] == "--uimod":  # Spotify (bouton Lire), appli Discord (vocal, micro)
        from .uiclick import mod_cli
        mod_cli(sys.argv[2], " ".join(sys.argv[3:]))
        return
    if len(sys.argv) >= 4 and sys.argv[1] in ("--uiread", "--uifill"):  # navigateur : lire la page / remplir un champ
        from . import navigateur
        (navigateur.read_cli if sys.argv[1] == "--uiread" else navigateur.fill_cli)(sys.argv[2], " ".join(sys.argv[3:]))
        return
    if len(sys.argv) >= 6 and sys.argv[1] == "--fenetre":  # fenêtre en verre (Réglages, mise à jour), processus à part
        from .webui import fenetre
        sys.exit(fenetre(*sys.argv[2:7]))  # 7e argument facultatif : « max » = plein écran
    if len(sys.argv) >= 3 and sys.argv[1] == "--cadeau-setup":  # pendant l'installation : cadeau collé dans le setup
        try:
            from . import cadeau
            cadeau.extract(" ".join(sys.argv[2:]))
        except Exception:  # jamais de boîte d'erreur pendant l'installation
            log.exception("cadeau dans l'installateur")
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "--selftest":
        sys.exit(selftest())
    if len(sys.argv) >= 5 and sys.argv[1] == "--apply-update":
        from .updater import apply_update
        apply_update(*sys.argv[2:5])
        return
    try:  # icône Jarvis dans la barre des tâches (au lieu de celle de Python)
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Jarvis.Assistant")
    except Exception:
        pass
    from .updater import updating
    if updating():  # une mise à jour s'installe : ne surtout pas bloquer ses fichiers
        r = tk.Tk(); r.withdraw()
        messagebox.showinfo("J.A.R.V.I.S.", "Une mise à jour est en cours d'installation.\n"
                            "Jarvis redémarrera tout seul dans quelques secondes.")
        return
    if os.name == "nt":  # jamais de copie figée « ne répond pas » de l'orbe (carré noir autour, 18/12)
        try:
            import ctypes
            ctypes.windll.user32.DisableProcessWindowsGhosting()
        except Exception:
            pass
    if not single_instance():
        r = tk.Tk(); r.withdraw()
        try:
            r.iconbitmap(default=str(config.resource("assets/jarvis.ico")))
        except Exception:
            pass
        messagebox.showinfo("J.A.R.V.I.S.", "Jarvis tourne déjà en arrière-plan.\n"
                            "Dites le mot de réveil, Ctrl+Alt+J, ou clic droit sur l'icône près de l'horloge.")
        return
    from . import plantage
    plantage.start()  # une bibliothèque qui tue le programme laisse enfin une trace
    try:
        Jarvis().run()
    except Exception as e:
        log.exception("plantage au démarrage")
        if not rescue(e):
            raise


def skip_this_version(cfg):
    """Après un retour en arrière, cette version n'est plus reproposée au démarrage (la suivante, si)."""
    from . import __version__
    cfg["_skip_version"] = f"v{__version__}"
    try:
        config.save(cfg)
    except OSError:
        log.exception("version à ignorer")


def rescue(err) -> bool:
    """Jarvis plante avant même de démarrer (ex. : 2.2.35) : on propose de revenir à la version précédente,
    qui se remettra ensuite à jour toute seule vers une version corrigée."""
    try:
        from . import __version__, updater
        if not getattr(sys, "frozen", False):
            return False
        r = tk.Tk(); r.withdraw()
        if messagebox.askyesno("J.A.R.V.I.S.", f"Jarvis v{__version__} n'arrive pas à démarrer :\n{err!r}\n\n"
                               "Revenir à la version précédente ? (Elle se remettra à jour toute seule "
                               "dès qu'une version corrigée sera publiée.)"):
            if updater.rollback():
                skip_this_version(config.load())
                leave()
            messagebox.showinfo("J.A.R.V.I.S.", "Aucune version précédente sur ce PC. Réinstallez Jarvis avec "
                                "Jarvis-Setup.exe (page des versions sur GitHub).")
        return True
    except Exception:
        return False


if __name__ == "__main__":
    main()
