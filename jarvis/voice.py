"""Oreilles et voix : mot d'activation (local : openWakeWord, ou Vosk pour un nom choisi — wake.py),
enregistrement de la commande, transcription (Whisper via Groq), synthèse (edge-tts)."""
import asyncio
import ctypes
import io
import logging
import os
import re
import tempfile
import threading
import time
import wave

import numpy as np
import requests
import sounddevice as sd

from .tts import in_cache, tts_file  # noqa: E402  (synthèse edge-tts + cache, partagée avec le bot Discord)

RATE = 16000
CHUNK = 1280  # 80 ms, format attendu par openWakeWord


log = logging.getLogger("jarvis")


class Voice:
    def __init__(self, cfg, on_state=lambda s, lvl=0: None):
        self.cfg = cfg
        self.on_state = on_state
        self.on_chunk = None  # prévenu à chaque morceau commencé (la bulle défile en même temps que la voix)
        self.paused = False
        self.speaking = threading.Event()
        self.trigger = threading.Event()  # écoute forcée (raccourci / clic sur l'orbe)
        self.last_score = 0.0
        self.needs_verify = False
        self.rejected = False       # dernière phrase : voix d'une autre personne (reconnaissance de voix)
        self.noise = 150.0          # bruit de fond mesuré en continu (calibrage automatique)
        self.stop_speech = threading.Event()
        self.load_wake()
        self.stop_words = None  # « stop » pendant la parole : prêt quelques secondes après le démarrage
        self.follow = None  # écrit la phrase pendant qu'elle est dite, pour ne pas la couper au milieu
        self.ear = None  # deuxième oreille pour « Hey Jarvis » : prête en même temps
        self.trusted = False  # le dernier réveil est sûr : la phrase n'est jamais rejetée
        threading.Thread(target=self._load_stop_words, daemon=True).start()

    on_notice = None  # fonction(texte) : prévenir à l'écran (mot de réveil impossible…)

    def load_wake(self):
        """Mot de réveil choisi dans les Réglages (rechargé quand il change)."""
        from . import wake
        from .util import set_wake
        self.wake_cfg = wake.current(self.cfg)
        self.wake = wake.Detector(self.cfg)
        self.wake_name = self.wake.name
        set_wake(self.wake.name)
        err = getattr(self.wake, "error", "")
        if err and self.on_notice:  # avant, on retombait sur « Hey Jarvis » sans rien dire
            self.on_notice(f"« {self.wake_cfg} » impossible ({err}) : dites « Hey Jarvis ».")

    # ---------- écoute ----------
    def _open(self):
        return sd.InputStream(device=self.cfg.get("input_device"), samplerate=RATE, channels=1,
                              dtype="int16", blocksize=CHUNK)

    def wait_for_wake(self):
        """Bloque jusqu'au mot de réveil (« Hey Jarvis » ou celui des Réglages) ou un déclenchement manuel.
        Garde le flux ouvert et les 1,5 dernières secondes : la commande dite d'une traite n'est pas perdue."""
        import collections
        from . import wake
        if getattr(self, "wake_cfg", None) != wake.current(self.cfg):
            try:
                self.load_wake()  # changé dans les Réglages
            except Exception:
                log.exception("mot de réveil")
        self.wake.reset()
        self.trigger.clear()
        self.stream = self._open(); self.stream.start()
        ring = collections.deque(maxlen=int(max(self.wake.preroll_s, 3.0) * RATE / CHUNK))
        n, hot, k = 0, 0, 0
        self.trusted = False
        thr = self.cfg["wake_threshold"]
        if getattr(self.wake, "mine", None):  # réglé sur sa voix : plus besoin d'un détecteur général trop sensible
            thr = max(thr, 0.35)
        ear = getattr(self, "ear", None) if getattr(self.wake, "kind", "") == "oww" and "jarvis" in self.wake.name.lower() else None
        if ear:
            ear.reset()
        while True:
            data, _ = self.stream.read(CHUNK)
            ring.append(data.copy())
            k += 1
            if k % 12 == 0 and self.wake_cfg != wake.current(self.cfg):
                # changé dans les Réglages PENDANT l'écoute : avant, l'ancien mot restait actif jusqu'au réveil suivant
                try:
                    self.load_wake()
                    self.wake.reset()
                    ring = collections.deque(ring, maxlen=int(max(self.wake.preroll_s, 3.0) * RATE / CHUNK))
                    ear = None
                    log.info("mot de réveil changé : « %s »", self.wake.name)
                except Exception:
                    log.exception("mot de réveil")
                    self.wake_cfg = wake.current(self.cfg)  # pas d'essai à chaque trame
            if self.trigger.is_set():
                self.trigger.clear(); self.preroll = []; self.needs_verify = False
                return "manual"
            if self.paused or self.speaking.is_set():
                continue
            score = self.wake.feed(data[:, 0])
            self.last_score = max(self.last_score * 0.9, score)
            n += 1
            lvl = float(np.sqrt(np.mean(data.astype(np.float32) ** 2)))
            self.noise = 0.995 * self.noise + 0.005 * min(lvl, 3000)  # moyenne lente du bruit ambiant
            if n % 3 == 0:
                self.on_state("idle", min(1.0, lvl / 3000))
            # déclenche sur un pic franc OU sur deux trames moyennement sûres d'affilée
            hot = hot + 1 if score >= thr * 0.6 else 0
            heard = ear.feed(data[:, 0], lvl, self.noise) if ear else ""
            if getattr(self.wake, "mine_hit", False):
                heard = "sure"
                log.info("« Hey Jarvis » reconnu : c'est ta façon de le dire")
            if heard:
                # « Hey Jarvis » écrit par la deuxième oreille : réveil sûr, même si la 1re note est basse (accent français)
                self.last_score = max(self.last_score, 0.99 if heard == "sure" else 0.6)
                self.trusted, self.needs_verify = True, True  # (needs_verify : la phrase déjà commencée est gardée)
                self.preroll = list(ring)
                self.preroll_command = False
                return "wake"
            if score >= thr or hot >= 2:
                peak = max(score, self.last_score)
                # réveil incertain : on garde le mot de réveil dans l'audio pour le vérifier à la transcription
                self.needs_verify = self.wake.verify or peak < max(0.5, thr * 2)
                self.preroll = list(ring)[-int(self.wake.preroll_s * RATE / CHUNK):] if self.needs_verify else []
                self.preroll_command = self.wake.command_said  # phrase déjà dite : on n'attend que le silence
                return "wake"

    _recording = False
    PAUSES = {"normal": 1.1, "slow": 2.2, "very_slow": 3.2}   # silence qui termine une phrase (Réglages › Voix)
    LONG_S, HARD_S = 14.0, 30.0

    def record_command(self, max_s=None, silence_s=None, start_timeout=5.0) -> bytes:
        """Continue sur le MÊME flux micro (aucune coupure après le réveil), s'arrête au silence. Une pause au milieu d'une
        phrase pas finie (« rappelle-moi de… ») est attendue jusqu'à 3,5 s, et une longue phrase n'est plus coupée à 9 s."""
        cfg = getattr(self, "cfg", None) or {}
        silence_s = silence_s or self.PAUSES.get(cfg.get("speech_pause", "normal"), 1.1)
        follow, words, grew = getattr(self, "follow", None), "", 0.0
        st = getattr(self, "stream", None)
        own = st is None
        self._recording = True  # une question posée pendant que l'IA écrit encore : le guetteur rend le micro
        if own:
            if _barge_lock.acquire(timeout=1.0):
                _barge_lock.release()
            try:
                st = self._open(); st.start()
            except Exception:
                self._recording = False
                raise
        frames = list(getattr(self, "preroll", []))
        self._early, guess = None, None  # sans Vosk (PC ARM) : la phrase est transcrite pendant le silence, pour savoir si elle est finie
        hanging = ""  # phrase restée en suspens au début du silence (« rappelle-moi demain DE »)
        silent, started = 0.0, bool(getattr(self, "preroll_command", False) and frames)
        if frames and not started and getattr(getattr(self, "wake", None), "kind", "") == "vosk":
            start_timeout = min(start_timeout, 3.0)  # la phrase est déjà dans le son gardé : pas 5 s d'attente
        self.preroll_command = False
        try:
            if follow:
                follow.reset()
                for f in frames:
                    follow.feed(f[:, 0])
        except Exception:
            log.exception("suivi de la phrase")
            follow = None
        t0 = self._rec_t0 = time.time()
        try:
            while time.time() - t0 < (max_s or self.HARD_S):
                data, _ = st.read(CHUNK)
                frames.append(data.copy())
                if follow:
                    try:
                        follow.feed(data[:, 0])
                    except Exception:
                        follow = None
                if not max_s and time.time() - t0 > self.LONG_S:
                    # au-delà de 14 s : seulement si la personne parle encore vraiment (pas la télé ou un ventilateur)
                    if not follow:
                        break
                    now_words = follow.text()
                    if now_words != words:
                        words, grew = now_words, time.time()
                    elif time.time() - max(grew, t0 + self.LONG_S) > 3:
                        break
                lvl = float(np.sqrt(np.mean(data.astype(np.float32) ** 2)))
                self.on_state("listening", min(1.0, lvl / 3000))
                speech = max(250.0, self.noise * 3.0)   # seuil adapté au micro et à la pièce
                if lvl > speech and not (not started and time.time() - getattr(self, "_beeped", 0.0) < self.BEEP_S):
                    started, silent, hanging, guess = True, 0.0, "", None
                else:
                    silent += CHUNK / RATE
                    # le petit mot final est parfois EFFACÉ par Vosk pendant le silence (« de » disparaît) : on s'en souvient
                    if follow and started and 0.5 <= silent < silence_s and self._not_finished(follow):
                        hanging = follow.text()
                if started and silent >= silence_s and not follow and not max_s:
                    if guess is None:
                        guess = self._peek(frames)
                    if guess["done"] and guess["text"] is not None and not self._unfinished(guess["text"]):
                        self._early = guess["text"]  # déjà transcrite : pas de 2e envoi, pas d'attente en plus
                        break
                    if silent >= 3.5:
                        break
                elif started and silent >= silence_s:
                    if not (follow and silent < 3.5 and (self._not_finished(follow) or hanging and len(follow.text()) <= len(hanging) + 1)):
                        break
                if not started and time.time() - t0 > start_timeout:
                    break
        finally:
            try: st.stop(); st.close()
            except Exception: pass
            self.stream = None
            self._recording = False
        return self._wav(frames)

    @staticmethod
    def _wav(frames) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
            w.writeframes(np.concatenate(frames).tobytes())
        return buf.getvalue()

    def _peek(self, frames) -> dict:
        """Transcrit en arrière-plan ce qui est déjà dit, pendant que le micro continue. Une autre voix que celle du propriétaire
        n'est jamais envoyée. text = None : on ne sait pas (hors ligne…), on laisse alors 3,5 s."""
        got = {"done": False, "text": None}
        frames = list(frames)

        def run():
            try:
                from . import voiceid
                pcm = np.concatenate(frames)[:, 0]
                if not (getattr(self, "_owner_only", False) and voiceid.active() and not voiceid.is_owner(pcm, self.cfg.get("voice_id_threshold"))):
                    got["text"] = self.transcribe(self._wav(frames))
            except Exception as e:
                log.info("phrase finie ? transcription en avance impossible : %s", e)
            got["done"] = True
        threading.Thread(target=run, daemon=True, name="phrase finie ?").start()
        return got

    @staticmethod
    def _unfinished(text) -> bool:
        from . import wake
        return wake.unfinished(re.sub(r"[.…!?,;:]+\s*$", "", str(text or "")))

    @staticmethod
    def _not_finished(follow) -> bool:
        from . import wake
        try:
            return wake.unfinished(follow.text())
        except Exception:
            return False

    def transcribe(self, wav: bytes) -> str:
        """Moteur choisi dans les Réglages : « auto » = Groq, puis local si Groq échoue (hors ligne, quota)."""
        mode = self.cfg.get("stt_engine", "auto")
        from . import stt_local
        lang = self.cfg.get("language", "fr")
        if mode == "local" and stt_local.ready():
            return stt_local.transcribe_wav(wav, lang)
        if not (self.cfg.get("groq_api_key") or "").strip():
            # pas de clé Groq (Gemini seul ou Ollama seul) : Whisper sur ce PC s'il est là, sinon Gemini
            if stt_local.ready():
                return stt_local.transcribe_wav(wav, lang)
            if (self.cfg.get("gemini_api_key") or "").strip():
                from . import gemini
                return gemini.transcribe(self.cfg["gemini_api_key"], wav, lang)
            raise RuntimeError("Transcription : téléchargez la transcription sur ce PC (Réglages › Voix) ou ajoutez une clé")
        try:
            return self._transcribe_groq(wav)
        except Exception:
            if stt_local.ready():
                return stt_local.transcribe_wav(wav, lang)
            if (self.cfg.get("gemini_api_key") or "").strip():
                from . import gemini
                return gemini.transcribe(self.cfg["gemini_api_key"], wav, lang)
            raise

    STT_MODELS = ("whisper-large-v3", "whisper-large-v3-turbo")
    _stt_cool = {}  # modèle -> heure jusqu'à laquelle il est à court

    def _wake_hint(self) -> str:
        name = getattr(self, "wake_name", "Hey Jarvis")
        return "" if "jarvis" in name.lower() else f"{name}, "

    def _transcribe_groq(self, wav: bytes) -> str:
        def post(model):
            return requests.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=30,
                                 headers={"Authorization": f"Bearer {self.cfg['groq_api_key'].strip()}"},
                                 files={"file": ("cmd.wav", wav, "audio/wav")},
                                 data={"model": model, "language": self.cfg["language"], "temperature": "0",
                                       # vocabulaire attendu : aide Whisper sur les noms d'applis. PAS de noms d'artistes :
                                       # un nom inconnu (« Danyl ») devenait « Dua Lipa », et un son flou recopiait la liste
                                       # + les musiques que CETTE personne a déjà demandées (« Josman » chez qui l'écoute)
                                       "prompt": f"{self._wake_hint()}{self.vocabulary()}"})
        # le plus PRÉCIS d'abord (large-v3), puis turbo : chacun a son quota gratuit (100 phrases / jour, 28/12/2026)
        now = time.time()
        order = [m for m in self.STT_MODELS if Voice._stt_cool.get(m, 0) <= now] or list(self.STT_MODELS)
        for m in order:
            r = post(m)
            if r.ok:
                break
            if r.status_code == 429:
                day = any(w in r.text.lower() for w in ("per day", "rpd", "asd", "daily"))
                Voice._stt_cool[m] = now + (3600 if day else 60)
                log.warning("transcription %s à court : modèle suivant", m)
            elif not (r.status_code in (400, 404) and "model" in r.text.lower()):
                break
        if r.status_code >= 400:
            raise RuntimeError(f"Transcription {r.status_code} : {r.text[:150]}")
        return r.json().get("text", "").strip()

    PROMPT = ("Jarvis, lance, mets, joue, ouvre, ferme, YouTube, YouTube Music, Spotify, Deezer, Discord, Chrome, "
              "musique suivante, volume.")

    VOCAB_MAX, VOCAB_CHARS = 26, 380  # SES mots ajoutés au vocabulaire (Whisper : ~224 tokens), voir personal_words
    _vocab_cache = (0.0, "")

    @classmethod
    def personal_words(cls, past=None, cfg=None, apps=None) -> str:
        """SES mots, pour que la transcription les reconnaisse : les dernières musiques demandées sur ce PC (ses
        artistes), ses applis les plus utilisées, les noms de ses lieux (« chez Mamie », jamais l'adresse), son prénom.
        Les musiques passent d'abord (10), puis le reste, puis encore des musiques s'il reste de la place."""
        if past is None:
            try:
                from .musique import past_requests
                past = past_requests()
            except Exception:
                past = []
        if apps is None:
            apps = cls.used_apps() if cfg is not None else []
        own = list(apps)[:5]
        mine = [w.strip() for w in re.split(r"[,;\n]+", str((cfg or {}).get("my_words") or "")) if w.strip()][:12]
        if cfg:
            try:
                from . import actions
                own += [k for k, _ in (actions.games() or [])][:4]  # ses jeux installés
            except Exception:
                pass
            try:
                from . import trajet
                own += [name for name, _addr in trajet.others(cfg).values()][:4]
            except Exception:
                pass
            name = str(cfg.get("user_name") or "").strip()
            if name and name.lower() not in ("monsieur", "madame"):
                own.append(name)
        music = list(reversed(past))  # les plus récentes d'abord
        out = []
        for item in mine + music[:10] + own + music[10:]:
            item = " ".join(re.sub(r"[,;]+", " ", str(item)).split())[:40]
            if not item or item.lower() in (x.lower() for x in out):
                continue
            if len(", ".join(out + [item])) <= cls.VOCAB_CHARS:
                out.append(item)
            if len(out) >= cls.VOCAB_MAX:
                break
        return ", ".join(out)

    COMMON_APPS = {"chrome", "explorer", "jarvis", "edge", "msedge", "firefox", "discord", "spotify", "youtube",
                   "youtube music", "deezer", "explorateur", "explorateur de fichiers", "windows"}

    @classmethod
    def used_apps(cls) -> list:
        """Les applis les plus utilisées ces 14 jours (temps d'écran), sauf celles déjà dans PROMPT ou très connues."""
        try:
            import datetime as dt
            from . import usage
            today = dt.date.today()
            tot = usage.totals([today - dt.timedelta(days=i) for i in range(14)])
            return [a for a, sec in tot.items() if sec >= 600 and a.lower() not in cls.COMMON_APPS][:5]
        except Exception:
            return []

    def vocabulary(self) -> str:
        t, words = Voice._vocab_cache
        if time.time() - t > 300:  # relu au plus toutes les 5 min
            words = self.personal_words(cfg=getattr(self, "cfg", None))
            Voice._vocab_cache = (time.time(), words)
        return self.PROMPT + (f" {words}." if words else "")

    @classmethod
    def echo(cls, text: str, vocab: str = "") -> bool:
        """Transcription inventée : aucune lettre (« ... ») ou morceaux de la liste de vocabulaire recopiés."""
        if not re.search(r"[^\W\d_]", text or ""):
            return True
        parts = [re.sub(r"\W+", " ", x).strip().lower() for x in re.split(r"[,;]", text)]
        known = {re.sub(r"\W+", " ", x).strip().lower() for x in (cls.PROMPT + "," + vocab).split(",")}
        parts = [x for x in parts if x]
        return len(parts) >= 3 and sum(x in known for x in parts) >= len(parts) - 1

    HALLU = ("sous-titrage", "sous titrage", "radio-canada", "radio canada", "amara.org", "merci d'avoir regardé",
             "sous-titres réalisés", "abonnez-vous", "st' 501", "sous-titres par", "♪")

    # phrases que Whisper invente sur un silence, une respiration ou de la musique (elles viennent de sous-titres de vidéos)
    PHANTOM = re.compile(r"^(?:merci(?: beaucoup| bien)?(?: à tous| à vous| d'avance)?(?: et (?:à bientôt|au revoir))?|au revoir|à bientôt|à la prochaine|musique(?: douce| de fin)?|"
                         r"thank you(?: very much| for watching)?|thanks|bye(?: bye)?|you|générique(?: de fin)?|applaudissements|rires?|"
                         r"c'est la fin de la vidéo|fin(?: de la vidéo)?|hum+|euh+)$", re.I)

    def phantom(self, text: str, voiced=None, written=None) -> bool:
        """Phrase inventée ? `voiced` : secondes de voix dans l'enregistrement ; `written` : ce que l'autre oreille (Vosk) a écrit.
        Un vrai « merci » dure plus de 0,35 s et l'autre oreille l'entend aussi : il est gardé."""
        t = re.sub(r"^[\W_]+|[\W_]+$", "", str(text or "")).strip()
        if not self.PHANTOM.match(re.sub(r"\s+", " ", t)):
            return False
        if written is not None:
            from .sons import sounds_like
            return not written.strip() or sounds_like(t, written) < 0.5
        return voiced is None or voiced < 0.35

    def listen(self, start_timeout=5.0, owner_only=False) -> str:
        """owner_only : si la voix du propriétaire a été apprise, une autre voix est ignorée (self.rejected)."""
        self.rejected, self.owner = False, None
        self._owner_only = owner_only
        wav = self.record_command(start_timeout=start_timeout)
        pcm = np.frombuffer(wav[44:], dtype=np.int16)
        if pcm.size == 0 or float(np.sqrt(np.mean(pcm.astype(np.float32) ** 2))) < max(120.0, self.noise * 1.3):
            return ""  # silence : on n'envoie rien (évite les phrases inventées par Whisper)
        from . import voiceid
        if voiceid.active():
            self.owner = bool(voiceid.is_owner(pcm, self.cfg.get("voice_id_threshold")))  # sert aussi aux données privées (verrou.py)
            if owner_only and not self.owner:
                self.rejected = True  # télé, vidéo, invité… : rien n'est transcrit ni envoyé
                return ""
        early, self._early = getattr(self, "_early", None), None
        text = early if early is not None else self.transcribe(wav)
        lv = np.sqrt(np.mean(pcm[:pcm.size // 1280 * 1280].reshape(-1, 1280).astype(np.float32) ** 2, axis=1)) if pcm.size >= 1280 else np.zeros(1)
        voiced = float(np.sum(lv > max(250.0, self.noise * 3.0))) * 0.08
        written = None
        try:
            written = self.follow.text() if getattr(self, "follow", None) else None
        except Exception:
            pass
        if any(h in text.lower() for h in self.HALLU) or self.echo(text, Voice._vocab_cache[1]) or self.phantom(text, voiced, written):
            log.info("transcription ignorée (bruit ou phrase inventée) : %s", text[:60])
            return ""
        return text

    def record_pcm(self, max_s=12.0, start_timeout=6.0) -> np.ndarray:
        """Enregistre une phrase (jusqu'au silence) et renvoie l'audio brut 16 kHz (apprentissage de la voix)."""
        self.preroll = []
        wav = self.record_command(max_s=max_s, silence_s=2.4, start_timeout=start_timeout)
        pcm = np.frombuffer(wav[44:], dtype=np.int16).copy()
        heard = int((getattr(self, "_beeped", 0) + self.BEEP_S - getattr(self, "_rec_t0", 0)) * 16000)  # le bip de départ, entendu par le micro : effacé
        if 0 < heard < min(len(pcm), 16000):
            pcm[:heard] = 0
        return pcm

    # ---------- parole ----------
    def speak(self, text: str):
        """Dit le texte. Une longue réponse est dite phrase par phrase : la 1re part pendant que la suite se
        prépare ; les phrases courtes déjà dites sont gardées en cache (réponse instantanée la fois suivante)."""
        Voice.speak_parts(self, [text])  # (appel direct : les tests passent une fausse voix)

    def speak_parts(self, parts):
        """Comme speak, mais les morceaux arrivent au fil de l'eau (`parts` = liste ou générateur) : la réponse de
        l'IA est dite PENDANT qu'elle s'écrit (la 1re phrase part dès qu'elle est complète)."""
        import queue
        from .util import speakable, split_for_speech
        with _talk_lock:  # deux phrases peuvent se croiser (un rappel pendant une réponse) : « speaking » reste vrai jusqu'à la dernière
            self._talks = getattr(self, "_talks", 0) + 1
            self.speaking.set()
        self.on_state("speaking")
        self.stop_speech.clear()
        t0 = time.time()
        ready = queue.Queue()

        def produce():
            try:
                for part in parts:
                    if self.stop_speech.is_set():
                        break
                    text = speakable(part) or part
                    for chunk in split_for_speech(text) or [text]:
                        if self.stop_speech.is_set():
                            break
                        if not chunk.strip():
                            continue
                        try:
                            ready.put((chunk,) + tts_file(chunk, getattr(self, "voice_override", None) or self.cfg["voice"]))
                        except Exception:
                            log.exception("voix")
                            ready.put((chunk, None, False))
            finally:
                ready.put(None)
        threading.Thread(target=produce, daemon=True).start()
        barge = getattr(self, "_barge_in", None)  # absent des fausses voix de « Tester la voix »
        guard = None
        if barge and self.cfg.get("barge_in", True):
            guard = threading.Thread(target=barge, daemon=True, name="écoute pendant la parole")
            guard.start()
        try:
            first = True
            while True:
                item = ready.get()
                if item is None:
                    break
                chunk, path, cached = item
                if first:
                    log.info("voix prête en %.1f s%s", time.time() - t0, " (cache)" if cached else "")
                    first = False
                self.spoken = chunk  # « stop » que Jarvis dit lui-même (écho) n'est pas un ordre
                if getattr(self, "on_chunk", None) and not self.stop_speech.is_set():
                    try:
                        self.on_chunk(chunk)
                    except Exception:
                        pass
                if self.stop_speech.is_set():
                    pass
                elif path and _play_mp3(path, self.stop_speech) is not False:
                    pass
                else:
                    log.warning("voix de secours Windows utilisée")
                    _speak_windows(chunk)  # voix Windows hors ligne
                if path and not cached and not in_cache(path):  # jamais un fichier du cache
                    try:
                        os.remove(path)
                    except OSError:
                        pass
        finally:
            with _talk_lock:
                self._talks -= 1
                last = self._talks <= 0
                if last:
                    self.speaking.clear()
            if last and guard:
                guard.join(1.0)  # le micro est rendu avant que la suite ne l'ouvre (~0,1 s)
            self.on_state("idle")

    def barge_threshold(self):
        """Seuil plus strict que le réveil normal : la voix de Jarvis dans les haut-parleurs ne doit pas le couper."""
        return max(0.6, float(self.cfg.get("wake_threshold", 0.35)) * 1.6)

    def _load_stop_words(self):
        """« stop » pendant la parole : détecteur Vosk chargé en arrière-plan (petit modèle téléchargé une fois)."""
        from . import wake
        self.stop_words = wake.stop_words(self.cfg)
        self.ear = wake.second_ear(self.cfg)
        self.follow = wake.follow(self.cfg)
        if self.ear:
            log.info("deuxième oreille : prête%s", " (réglée sur ta voix)" if self.ear.forms else "")

    def _barge_in(self):
        """Pendant que Jarvis parle : le mot de réveil (« Hey Jarvis », openWakeWord) le coupe et il écoute la suite ;
        « stop / arrête / tais-toi / chut » (Vosk hors ligne) le coupe tout court. Au moindre souci : rien."""
        w = getattr(self, "wake", None)
        oww = w is not None and getattr(w, "kind", "") == "oww"
        stop = getattr(self, "stop_words", None)
        if (not oww and stop is None) or getattr(self, "stream", None) is not None:
            return
        # UN SEUL guetteur à la fois : deux phrases enchaînées en lançaient deux sur le même moteur Vosk, et le programme
        # mourait net, sans message (Nico, entraînement à la voix, 31/12/2026). S'il tourne encore, il surveille aussi cette phrase.
        if not _barge_lock.acquire(timeout=1.5):
            return
        try:
            if not self.speaking.is_set():
                return
            if oww:
                w.reset()
            if stop is not None:
                stop.reset()
            thr = self.barge_threshold()
            with self._open() as st:
                time.sleep(0.4)  # le tout début de la voix (souvent le plus fort) n'est pas écouté
                while self.speaking.is_set() and not self.stop_speech.is_set() and not self._recording:
                    data, _ = st.read(CHUNK)
                    pcm = data[:, 0]
                    if oww and w.feed(pcm) >= thr:
                        log.info("voix coupée par le mot de réveil")
                        self.stop_speech.set()
                        self.trigger.set()  # la boucle d'écoute repart tout de suite, sans redire le mot
                        break
                    if stop is not None and stop.feed(pcm, getattr(self, "spoken", "")):
                        log.info("voix coupée par « %s »", stop.heard)
                        self.stop_speech.set()  # il se tait, sans écouter la suite
                        break
        except Exception as e:
            log.info("écoute pendant la parole impossible : %s", e)
        finally:
            for d in ((w,) if oww else ()) + ((stop,) if stop is not None else ()):
                try:
                    d.reset()
                except Exception:
                    pass
            _barge_lock.release()

    BEEP_S = 0.45       # le micro entend aussi le bip : pris pour le début d'une phrase, il coupait l'écoute 1 s plus tard
    _beeped = 0.0

    def beep(self):
        """Bip en arrière-plan : on n'attend pas la fin du son pour écouter."""
        self._beeped = time.time()

        def run():
            try:
                import winsound
                winsound.Beep(1320, 60); winsound.Beep(1760, 80)
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()


_mci_lock = threading.Lock()
_talk_lock = threading.Lock()   # compteur des phrases en cours
_barge_lock = threading.Lock()  # écoute pendant la parole : un seul guetteur


def _play_mp3(path, stop=None):
    """Lecture via l'API MCI de Windows ; s'arrête dès que « stop » est levé (clic, Ctrl+Alt+J). False : Windows n'a pas pu la lire."""
    mci = ctypes.windll.winmm.mciSendStringW
    with _mci_lock:  # une seule voix à la fois (minuteur + réponse ne se chevauchent plus)
        alias = f"jv{threading.get_ident()}"
        if mci(f'open "{path}" type mpegvideo alias {alias}', None, 0, None):
            return False
        if mci(f"play {alias}", None, 0, None):
            mci(f"close {alias}", None, 0, None)
            return False
        buf = ctypes.create_unicode_buffer(64)
        end = time.time() + 180  # (un casque débranché en pleine phrase peut laisser « playing » pour toujours)
        while time.time() < end:
            time.sleep(0.1)
            mci(f"status {alias} mode", buf, 64, None)
            if buf.value != "playing" or (stop is not None and stop.is_set()):
                break
        mci(f"stop {alias}", None, 0, None)
        mci(f"close {alias}", None, 0, None)
        return True


_sapi_lock = threading.Lock()


def _speak_windows(text):
    from . import outils
    with _sapi_lock:
        outils.powershell("Add-Type -AssemblyName System.Speech; "
                          "(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak($env:JARVIS_TEXTE)", timeout=90, texte=text[:3000])
