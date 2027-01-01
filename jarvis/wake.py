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
from .sons import phon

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
        from vosk import Model, SetLogLevel
        SetLogLevel(-1)
        self.phrase = norm(name)
        self.model = Model(str(download(lang)))
        missing = [w for w in self.phrase.split() if self.model.vosk_model_find_word(w) < 0]
        if missing:
            raise ValueError(f"« {' '.join(missing)} » n'est pas dans le dictionnaire de cette langue")
        self.rec = _Rec(self.model, 16000, json.dumps([self.phrase, "[unk]"]))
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


class _Rec:
    """Moteur Vosk protégé : chaque appel est fait seul. Deux fils en même temps sur le même moteur TUENT le programme, sans
    erreur Python (« Segmentation fault », reproduit le 1er janvier 2027)."""

    def __init__(self, *args):
        from vosk import KaldiRecognizer
        self._rec, self._lock = KaldiRecognizer(*args), threading.RLock()

    def _do(self, name, *args):
        with self._lock:
            return getattr(self._rec, name)(*args)

    def SetWords(self, on):
        return self._do("SetWords", on)

    def AcceptWaveform(self, data):
        return self._do("AcceptWaveform", data)

    def Result(self):
        return self._do("Result")

    def PartialResult(self):
        return self._do("PartialResult")

    def FinalResult(self):
        return self._do("FinalResult")

    def Reset(self):
        return self._do("Reset")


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
        m = model or _model(lang)
        ok = [_low(p) for p in STOP_WORDS.get(lang, ["stop"])]
        self.phrases = sorted({p for p in ok if all(m.vosk_model_find_word(w) >= 0 for w in p.split())})
        if not self.phrases:
            raise ValueError("aucun mot d'arrêt dans le dictionnaire")
        self.rec = _Rec(m, 16000, json.dumps(self.phrases + ["[unk]"], ensure_ascii=False))  # accents tels quels
        self.rec.SetWords(True)
        self.heard, self.conf = "", 0.0
        self.free = _Rec(m, 16000)  # tous les mots du français : il relit, sans être obligé de choisir un mot d'arrêt
        self.last = []

    def sure(self, spoken: str = "") -> bool:
        """Le même son relu avec TOUT le vocabulaire : est-ce bien ce mot, tout seul ? (31/12/2026 : la grammaire réduite entendait
        « chut » ou « arrête » dans une discussion, 19 fois par heure de voix, et coupait Jarvis chez Nico.)"""
        self.free.Reset()
        self.free.AcceptWaveform(b"".join(self.last))
        said = set(_low(spoken).split())
        ws = [w for w in _low(json.loads(self.free.FinalResult()).get("text") or "").split() if w not in said and w not in CALLS]
        key = lambda t: phon(re.sub(r"[^a-zà-ÿ]", "", t))
        # confirmé par le son, ou mot très sûr dit SEUL (« chut » est si court que le français libre écrit « tu », et le bruit ajoute un mot)
        ok = len(ws) <= len(self.heard.split()) + 1 and bool(ws) and key(_low(self.heard)) in key("".join(ws)) \
            or len(ws) <= len(self.heard.split()) + 1 and self.conf >= 0.95
        if not ok:
            log.info("« %s » pendant la parole : pas confirmé, ignoré", self.heard)
        return ok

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
        self.heard, self.conf = text, min(float(w.get("conf", 0)) for w in items)
        return True

    def feed(self, pcm16, spoken: str = "") -> bool:
        self.last = (self.last + [pcm16.tobytes()])[-max(1, 40000 // max(1, len(pcm16))):]  # les 2,5 dernières secondes
        if not self.rec.AcceptWaveform(pcm16.tobytes()):
            return False
        return self.judge(json.loads(self.rec.Result()).get("result") or [], spoken) and self.sure(spoken)

    def reset(self):
        self.last = []
        self.rec.Reset()


# ---------- deuxième oreille pour « Hey Jarvis » (28/12/2026, journaux de Nico) ----------
# openWakeWord a été entraîné sur des voix ANGLAISES : une voix française qui dit « Hey Jarvis » obtient souvent 0,05 à
# 0,4. Vosk écrit ce qu'il entend en français (« et jarvis ») : 0 faux réveil sur 60 min de 25 vraies voix (MLS).
CALLS = {"et", "hé", "hey", "eh", "ok", "okay", "dis", "ah", "oh", "m", "hum", "un", "est", "a", "allez", "salut", "hein", "bon",
         "euh", "non", "alors", "oui", "ouais", "e"}
EAR_FORMS = {"jarvis", "djarvis", "gervais"}


def profile() -> dict:
    """Ce que l'entraînement a appris de la voix de cette personne (jamais envoyé) : {"forms": ["édouard vii"], …}."""
    try:
        d = json.loads((config.APP_DIR / "voix_profil.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def ear_hears(text: str, forms=()) -> str:
    """« sure » si la phrase commence par Jarvis (« et jarvis lance… »), « learned » si elle commence par ce que Vosk
    entend quand CETTE personne dit « Hey Jarvis », sinon « »."""
    ws = str(text or "").split()
    for i, w in enumerate(ws[:3]):
        if w == "jarvis" or (w in EAR_FORMS and i <= 1 and w != "gervais"):
            return "sure" if all(x in CALLS for x in ws[:i]) else ""
        if w not in CALLS:
            break
    t = " ".join(ws)
    for f in forms:
        if len(f) >= 5 and (t == f or t.startswith(f + " ")):
            return "learned"
    return ""


class Ear:
    """Écrit en continu ce qui est dit (Vosk hors ligne, rien n'est enregistré) et repère « Jarvis » en début de phrase.
    Ne travaille que quand quelqu'un parle : le silence ne coûte rien au processeur."""
    PAUSE_S = 0.6  # silence qui termine une phrase

    def __init__(self, lang: str, model=None):
        self.rec = _Rec(model or _model(lang), 16000)
        self.forms = tuple(profile().get("forms") or ())
        self.quiet, self.active, self.n, self.text, self.kind = 9.0, False, 0, "", ""

    def reset(self):
        self.rec.Reset()
        self.quiet, self.active, self.n = 9.0, False, 0

    def feed(self, pcm16, level: float, noise: float) -> str:
        """« sure » / « learned » quand Jarvis vient d'être appelé, sinon « »."""
        loud = level > max(90.0, noise * 1.8)
        self.quiet = 0.0 if loud else self.quiet + len(pcm16) / 16000
        if not self.active:
            if not loud:
                return ""
            self.active, self.n = True, 0
        self.n += 1
        done = self.rec.AcceptWaveform(pcm16.tobytes())
        if done:
            text = json.loads(self.rec.Result()).get("text", "")
        elif self.quiet >= self.PAUSE_S:
            text = json.loads(self.rec.FinalResult()).get("text", "")
            self.active = False
        elif self.n % 3 == 0:
            text = json.loads(self.rec.PartialResult()).get("partial", "")
        else:
            return ""
        if text:
            self.text = text
        kind = ear_hears(text, self.forms)
        # un résultat provisoire peut encore changer : « jarvis » doit y être deux fois de suite
        ok = kind and (done or not self.active or kind == self.kind)
        self.kind = kind
        if ok:
            log.info("deuxième oreille : « %s »", " ".join(text.split()[:3]))
            self.kind = ""
            self.reset()
            return kind
        return ""


# ---------- phrase finie, ou la personne cherche ses mots ? (audit du 28/12 : une pause de 1,5 s coupait la phrase) ----------
_OPEN_END = re.compile(r"(?:^|\s)(?:de|d'|du|des|le|la|les|l'|un|une|à|a|au|aux|et|ou|pour|dans|sur|avec|sans|chez|vers|que|qu'|qui|mon|ma|mes|ton|ta|tes|"
                       r"son|sa|ses|ce|cet|cette|en|par|mais|donc|alors|comme|si|je|tu|il|on|me|te|se|est|sont|c'est|euh|heu|hum|ben|bah|très|plus|entre|"
                       r"numéro|vingt|deux|trois|cent|quatre)$")
_BARE = re.compile(r"^(?:(?:et|hé|hey|ok|dis|bon|alors)\s)*(?:jarvis\s)?(?:s'il te plaît\s)?(?:(?:est-ce que\s)?(?:tu peux|tu pourrais|peux-tu|je veux|je voudrais|j'aimerais)\s)?"
                   r"(?:rappelle(?:-| )?(?:moi)?|lance|ouvre|ferme|mets|met|ajoute|cherche|écris|envoie|dis(?:-| )?moi|montre(?:-| )?moi|joue|note|retiens|"
                   r"rejoins|prends|fais|va|clique|explique(?:-| )?moi|tu peux|est-ce que|quel|quelle|comment|pourquoi|combien)?$")


def unfinished(text: str) -> bool:
    """« rappelle-moi de… », « mets le volume à… », « lance… » : la phrase n'est pas finie, on attend la suite."""
    t = " ".join(str(text or "").lower().split())
    return bool(t) and bool(_OPEN_END.search(t) or _BARE.match(t)) and not re.fullmatch(r"(?:et |hé |hey |ok |dis )?jarvis", t)


class Follow:
    """Écrit la phrase PENDANT qu'elle est dite (Vosk, hors ligne) : seulement pour savoir si elle est finie."""

    def __init__(self, lang: str, model=None):
        self.rec = _Rec(model or _model(lang), 16000)
        self.reset()

    def reset(self):
        self.rec.Reset()
        self.done, self.part = "", ""

    def feed(self, pcm16):
        if self.rec.AcceptWaveform(pcm16.tobytes()):
            self.done = (self.done + " " + json.loads(self.rec.Result()).get("text", "")).strip()
            self.part = ""

    def text(self) -> str:
        self.part = json.loads(self.rec.PartialResult()).get("partial", "")
        return (self.done + " " + self.part).strip()


def follow(cfg):
    if not vosk_available() or cfg.get("language", "fr") not in VOSK:
        return None
    try:
        return Follow(cfg.get("language", "fr"))
    except Exception as e:
        log.info("suivi de la phrase indisponible : %s", e)
        return None


def write_down(pcm, lang: str = "fr") -> str:
    """Ce que Vosk écrit pour un petit enregistrement (entraînement à la voix), sans internet."""
    rec = _Rec(_model(lang), 16000)
    rec.AcceptWaveform(pcm.tobytes())
    return json.loads(rec.FinalResult()).get("text", "")


def second_ear(cfg):
    """La deuxième oreille, ou None (pas de Vosk sur ARM64, option `second_ear` décochée, modèle impossible)."""
    if not cfg.get("second_ear", True) or not vosk_available() or cfg.get("language", "fr") not in VOSK:
        return None
    try:
        return Ear(cfg.get("language", "fr"))
    except Exception as e:
        log.info("deuxième oreille indisponible : %s", e)
        return None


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
        self.load_mine()
        log.info("mot de réveil : « %s » (openWakeWord%s)", self.name, ", réglé sur ta voix" if self.mine else "")

    mine, mine_hit, loud_n = None, False, 0

    def load_mine(self):
        """Exemples de « Hey Jarvis » dits par cette personne (entraînement), s'il y en a."""
        from . import reveil_perso
        self.mine = reveil_perso.load() if "jarvis" in norm(self.name) and self.kind == "oww" else None

    def feed(self, pcm16) -> float:
        if self.kind == "vosk":
            return self.vosk.feed(pcm16)
        score = max(self.oww.predict(pcm16).values())
        self.mine_hit = False
        if self.mine:
            import numpy as np
            self.loud_n = 12 if float(np.sqrt(np.mean(pcm16.astype(np.float32) ** 2))) > 90 else self.loud_n - 1
            try:  # l'empreinte des 80 dernières ms vient d'être calculée par openWakeWord : presque gratuit
                self.mine_hit = self.mine.feed(self.oww.preprocessor.get_features(1), loud=self.loud_n > 0)
            except Exception:
                log.exception("réveil personnel")
                self.mine = None
        return score

    def reset(self):
        (self.vosk if self.kind == "vosk" else self.oww).reset()
        if self.mine:
            self.mine.reset()
        self.mine_hit = False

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
