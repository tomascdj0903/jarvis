"""Mot de réveil au choix (Réglages → « Mot de réveil »).

- « Hey Jarvis », « Alexa », « Hey Mycroft » : modèles openWakeWord, les plus fiables (rien à télécharger de plus).
- N'importe quel autre nom (« Ordinateur », « Vendredi », « Ok maison »…) : reconnaissance Vosk hors ligne limitée
  à ce nom (petit modèle ~40 Mo téléchargé une fois, Windows x64 seulement). Le réveil est ensuite revérifié
  sur la transcription de la phrase : un faux réveil (télé, discussion) est ignoré.
Rien n'est envoyé sur internet tant que le mot de réveil n'a pas été entendu.
"""
import json
import logging
import re
import threading
import unicodedata
import zipfile
from pathlib import Path

from . import config

log = logging.getLogger("jarvis")

DEFAULT = "Hey Jarvis"
# nom normalisé -> modèle openWakeWord fourni avec Jarvis
# (« Jarvis » tout seul n'y est plus : le modèle attend « HEY Jarvis », donc dire « Jarvis » ne réveillait pas.
#  Il passe par Vosk, qui connaît le mot « jarvis ».)
BUILTIN = {"hey jarvis": "hey_jarvis", "alexa": "alexa", "hey mycroft": "hey_mycroft"}
CHOICES = ["Hey Jarvis", "Jarvis", "Alexa", "Hey Mycroft", "Ordinateur", "Vendredi", "Ok maison"]
# petits modèles Vosk officiels (alphacephei.com), par langue de Jarvis
VOSK = {"fr": "vosk-model-small-fr-0.22", "en": "vosk-model-small-en-us-0.15", "es": "vosk-model-small-es-0.42",
        "de": "vosk-model-small-de-0.15", "it": "vosk-model-small-it-0.22", "pt": "vosk-model-small-pt-0.3"}
VOSK_URL = "https://alphacephei.com/vosk/models/{}.zip"
MODELS = config.APP_DIR / "models"
MIN_CONF = 0.75  # certitude minimale de chaque mot du nom (mesurée : vrais noms 0,87-1,0 ; « come put it » 0,61)
_lock = threading.Lock()


def norm(name: str) -> str:
    t = unicodedata.normalize("NFD", str(name or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^a-z' ]", " ", t.replace("-", " "))
    return re.sub(r"\s+", " ", t).strip()


def current(cfg) -> str:
    return (cfg.get("wake_word") or DEFAULT).strip() or DEFAULT


def builtin(cfg_or_name) -> str | None:
    name = current(cfg_or_name) if isinstance(cfg_or_name, dict) else cfg_or_name
    return BUILTIN.get(norm(name))


def core_word(name: str) -> str:
    """Le mot qui compte pour la vérification (« Hey Jarvis » -> « jarvis », « Ok maison » -> « maison »)."""
    words = [w for w in norm(name).split() if w not in ("hey", "he", "ok", "okay", "dis", "salut", "eh")]
    return words[-1] if words else norm(name)


def vosk_available() -> bool:
    try:
        import vosk  # noqa: F401  (pas de version ARM64 Windows)
        return True
    except Exception:
        return False


def model_dir(lang: str) -> Path:
    return MODELS / VOSK.get(lang, VOSK["fr"])


def model_ready(lang: str) -> bool:
    d = model_dir(lang)
    return (d / "am").exists() and (d / "conf").exists()


def download(lang: str, progress=lambda p: None) -> Path:
    """Télécharge et décompresse le petit modèle Vosk de la langue (une seule fois)."""
    import requests
    with _lock:
        d = model_dir(lang)
        if model_ready(lang):
            return d
        MODELS.mkdir(parents=True, exist_ok=True)
        tmp = MODELS / (d.name + ".zip.part")
        with requests.get(VOSK_URL.format(d.name), stream=True, timeout=60) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or 0)
            got = 0
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
                    got += len(chunk)
                    if total:
                        progress(got / total)
        with zipfile.ZipFile(tmp) as z:
            for m in z.namelist():  # pas de chemin qui sorte du dossier des modèles
                if m.startswith("/") or ".." in Path(m).parts or not m.startswith(d.name + "/"):
                    raise ValueError(f"archive de modèle inattendue : {m}")
            z.extractall(MODELS)
        tmp.unlink(missing_ok=True)
        if not model_ready(lang):
            raise RuntimeError("modèle de reconnaissance incomplet")
        log.info("mot de réveil : modèle %s installé", d.name)
        return d


class _Vosk:
    """Repère un seul nom dans le flux micro (grammaire limitée à ce nom + « [unk] » pour tout le reste)."""

    def __init__(self, name: str, lang: str):
        from vosk import KaldiRecognizer, Model, SetLogLevel
        SetLogLevel(-1)
        self.phrase = norm(name)
        self.model = Model(str(download(lang)))
        missing = [w for w in self.phrase.split() if self.model.vosk_model_find_word(w) < 0]
        if missing:
            raise ValueError(f"« {' '.join(missing)} » n'est pas dans le dictionnaire de cette langue")
        self.rec = KaldiRecognizer(self.model, 16000, json.dumps([self.phrase, "[unk]"]))
        self.rec.SetWords(True)  # certitude mot par mot : un mot proche (« commuter » pour « computer ») est écarté
        self.conf = 0.0
        self.words = self.phrase.split()
        self.tail = False

    def feed(self, pcm16) -> float:
        """Seulement les résultats DÉFINITIFS (fin de phrase ou petite pause) : les résultats provisoires
        donnent beaucoup de faux réveils (mesuré : 9 phrases sur 9 sans le nom réveillaient)."""
        self.tail = False
        if not self.rec.AcceptWaveform(pcm16.tobytes()):
            return 0.0
        items = json.loads(self.rec.Result()).get("result") or []
        ws = [w.get("word", "") for w in items]
        n = len(self.words)
        # le nom doit OUVRIR la phrase (on appelle avant de demander) : « mon ordinateur est cassé » ne réveille pas
        for i in range(1 if len(ws) >= n else 0):
            if ws[i:i + n] == self.words:
                self.conf = min(float(w.get("conf", 0)) for w in items[i:i + n])
                if self.conf < MIN_CONF:
                    log.info("mot de réveil : « %s » trop incertain (%.2f), ignoré", self.phrase, self.conf)
                    return 0.0
                self.tail = i + n < len(ws)  # la commande a déjà été dite dans la foulée (« Ordinateur ouvre Word »)
                return 1.0
        return 0.0

    def reset(self):
        self.rec.Reset()


# « stop » pendant que Jarvis parle (demande de Tomas, 19/12) : sans redire le mot de réveil
STOP_WORDS = {"fr": ["stop", "arrête", "arrête toi", "tais toi", "chut", "silence", "ça suffit", "stop jarvis"],
              "en": ["stop", "quiet", "shut up", "enough", "stop jarvis"],
              "es": ["stop", "para", "basta", "silencio"], "de": ["stop", "stopp", "ruhe"],
              "it": ["stop", "basta", "silenzio"], "pt": ["stop", "para", "chega", "silêncio"]}
STOP_CONF = 0.7  # certitude minimale de chaque mot (la voix de Jarvis dans les haut-parleurs ne doit pas le couper)
_models = {}


def _model(lang: str):
    from vosk import Model, SetLogLevel
    SetLogLevel(-1)
    lang = lang if lang in VOSK else "fr"
    if lang not in _models:
        _models[lang] = Model(str(download(lang)))
    return _models[lang]


def _low(t: str) -> str:
    """Minuscules, accents GARDÉS (le dictionnaire Vosk les a : « arrête »)."""
    t = re.sub(r"[^\w' ]", " ", str(t or "").lower().replace("-", " ").replace("’", "'"))
    return re.sub(r"\s+", " ", t).strip()


class StopWords:
    """Repère « stop / arrête / tais-toi / chut » dans le micro pendant que Jarvis parle (Vosk hors ligne,
    grammaire limitée à ces mots). Seulement une phrase faite UNIQUEMENT de ces mots, bien sûre, et que Jarvis
    n'est pas lui-même en train de dire (écho des haut-parleurs)."""

    def __init__(self, lang: str, model=None):
        from vosk import KaldiRecognizer
        m = model or _model(lang)
        ok = [_low(p) for p in STOP_WORDS.get(lang, ["stop"])]
        self.phrases = sorted({p for p in ok if all(m.vosk_model_find_word(w) >= 0 for w in p.split())})
        if not self.phrases:
            raise ValueError("aucun mot d'arrêt dans le dictionnaire")
        self.rec = KaldiRecognizer(m, 16000, json.dumps(self.phrases + ["[unk]"], ensure_ascii=False))  # accents tels quels
        self.rec.SetWords(True)
        self.heard = ""

    def judge(self, items, spoken: str = "") -> bool:
        words = [w.get("word", "") for w in items]
        text = " ".join(words)
        if not words or text not in self.phrases:
            return False
        if min(float(w.get("conf", 0)) for w in items) < STOP_CONF:
            log.info("« %s » trop incertain pendant la parole, ignoré", text)
            return False
        if re.search(rf"(^| ){re.escape(text)}( |$)", _low(spoken)):
            log.info("« %s » entendu mais Jarvis le disait lui-même : ignoré", text)
            return False
        self.heard = text
        return True

    def feed(self, pcm16, spoken: str = "") -> bool:
        if not self.rec.AcceptWaveform(pcm16.tobytes()):
            return False
        return self.judge(json.loads(self.rec.Result()).get("result") or [], spoken)

    def reset(self):
        self.rec.Reset()


def stop_words(cfg):
    """Détecteur « stop » ou None (pas de Vosk sur ARM64, option `barge_stop` décochée, modèle impossible)."""
    if not cfg.get("barge_in", True) or not cfg.get("barge_stop", True) or not vosk_available():
        return None
    try:
        d = StopWords(cfg.get("language", "fr"))
        log.info("« stop » pendant la parole : prêt (%s)", ", ".join(d.phrases))
        return d
    except Exception as e:
        log.info("« stop » pendant la parole indisponible : %s", e)
        return None


class Detector:
    """Même usage pour tous les mots : feed(80 ms de son) -> score 0..1, reset().
    `verify` : vrai si le réveil doit être revérifié sur la transcription (mot personnalisé)."""

    def __init__(self, cfg):
        self.name = current(cfg)
        self.kind = "oww"
        self.verify = False
        oww = builtin(self.name)
        if not oww:
            try:
                if not vosk_available():
                    raise RuntimeError("le mot personnalisé n'est pas disponible sur ce PC (ARM)")
                self.vosk = _Vosk(self.name, cfg.get("language", "fr"))
                self.kind, self.verify = "vosk", True
                log.info("mot de réveil : « %s » (Vosk, hors ligne)", self.name)
                return
            except Exception as e:  # on ne laisse jamais Jarvis sourd : retour à « Hey Jarvis »
                log.warning("mot de réveil « %s » impossible (%s) : « Hey Jarvis » utilisé", self.name, e)
                self.error = str(e)
                self.name, oww = DEFAULT, "hey_jarvis"
        from openwakeword.model import Model
        import openwakeword.utils
        try:
            openwakeword.utils.download_models([oww])
        except Exception:
            pass
        self.oww = Model(wakeword_models=[oww], inference_framework="onnx")
        log.info("mot de réveil : « %s » (openWakeWord)", self.name)

    def feed(self, pcm16) -> float:
        if self.kind == "vosk":
            return self.vosk.feed(pcm16)
        return max(self.oww.predict(pcm16).values())

    def reset(self):
        (self.vosk if self.kind == "vosk" else self.oww).reset()

    @property
    def command_said(self) -> bool:
        """Le nom a été entendu à la fin d'une phrase qui contenait déjà la commande."""
        return self.kind == "vosk" and bool(self.vosk.tail)

    @property
    def preroll_s(self) -> float:
        """Son gardé avant le réveil : le nom personnalisé est confirmé en fin de phrase, il faut garder la phrase."""
        return 6.0 if self.kind == "vosk" else 1.5


def check(cfg, name: str):
    """Bouton « Tester » des Réglages : (ok, message)."""
    name = (name or "").strip() or DEFAULT
    if builtin(name):
        return True, f"✓ « {name} » : détecté directement sur le PC, le plus fiable."
    if len(core_word(name)) < 3:
        return False, "✗ Choisis un nom d'au moins 3 lettres."
    if not vosk_available():
        return False, "✗ Les noms personnalisés ne marchent pas encore sur les PC ARM : garde « Hey Jarvis »."
    try:
        _Vosk(name, cfg.get("language", "fr"))
    except ValueError as e:
        return False, f"✗ {e} : choisis un mot courant (ex. « Ordinateur », « Vendredi »)."
    except Exception as e:
        return False, f"✗ Téléchargement du modèle impossible ({e.__class__.__name__}) : vérifie internet."
    return True, (f"✓ « {name} » prêt. Les noms de 2-3 syllabes marchent le mieux ; "
                  "« Hey Jarvis » reste le plus fiable.")
