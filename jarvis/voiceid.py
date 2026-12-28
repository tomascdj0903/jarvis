"""Reconnaissance de la voix du propriétaire : Jarvis n'obéit qu'à lui.

L'utilisateur lit trois phrases une seule fois (« apprends ma voix » ou Réglages) ; Jarvis garde une
empreinte vocale (moyenne de 256 nombres) dans %APPDATA%\\Jarvis\\voix.npy. Ensuite, chaque commande est
comparée à cette empreinte : la télé, une vidéo, un invité ou sa propre voix sont ignorés.
L'empreinte ne quitte jamais le PC ; chaque utilisateur de Jarvis a la sienne.

Modèle : WeSpeaker ResNet34 (VoxCeleb, licence CC BY 4.0), exécuté par onnxruntime, ~26 Mo téléchargés
une seule fois (adresse fixe, empreinte SHA256 vérifiée). Idée reprise d'OpenUltron (Apache 2.0).
Sans modèle ou sans empreinte, tout le monde est écouté (fonction désactivée). Un modèle cassé ne doit
JAMAIS rendre Jarvis sourd : en cas d'erreur, on laisse passer.
"""
import hashlib
import logging
import threading

import numpy as np

from . import config

log = logging.getLogger("jarvis")

URL = "https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM/resolve/main/voxceleb_resnet34_LM.onnx"
SHA256 = "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068"
DIR = config.APP_DIR / "models" / "voiceid"
MODEL = DIR / "voxceleb_resnet34_LM.onnx"
PRINT = config.APP_DIR / "voix.npy"
SR = 16000
# Seuil mesuré sur 30 voix réelles (VoxCeleb1, commandes de 2 à 3 s entourées de silence) : à 0,30, le
# propriétaire est refusé ~1,4 % du temps, une autre voix acceptée ~1 % (et il lui faut d'abord « Hey Jarvis »).
# Réglable dans config.json : « voice_id_threshold ».
THRESHOLD = 0.30
MIN_SECONDS = 0.8    # un « oui », un « stop » : trop court pour juger -> on laisse passer
ENROLL_SECONDS = 4.0
LINES = [
    "Jarvis, quel temps fera-t-il demain matin ?",
    "Jarvis, mets de la musique et monte un peu le son.",
    "Jarvis, rappelle-moi d'appeler le garage dans dix minutes.",
]
_lock = threading.Lock()
_cache = {}
LAST = {"score": None}  # ressemblance de la dernière phrase (None = pas de voix apprise)


# ------------------------------------------------------------------ modèle
def ready() -> bool:
    return MODEL.exists()


def download(progress=lambda p: None) -> None:
    """Télécharge le modèle une seule fois et vérifie son empreinte (rien n'est gardé s'il ne correspond pas)."""
    if MODEL.exists():
        progress(1.0)
        return
    import requests
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = MODEL.with_suffix(".part")
    h = hashlib.sha256()
    with requests.get(URL, stream=True, timeout=60) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0)) or 26_530_309
        done = 0
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                progress(min(0.99, done / total))
    if h.hexdigest() != SHA256:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("modèle de voix corrompu (empreinte SHA256 différente)")
    tmp.replace(MODEL)
    progress(1.0)


def _session():
    with _lock:
        if "sess" not in _cache:
            import onnxruntime as ort
            o = ort.SessionOptions()
            o.log_severity_level = 3
            _cache["sess"] = ort.InferenceSession(str(MODEL), o, providers=["CPUExecutionProvider"])
        return _cache["sess"]


# ------------------------------------------------------------------ audio -> caractéristiques (Kaldi / WeSpeaker)
def _mel_bank() -> np.ndarray:
    """80 filtres mel triangulaires de Kaldi sur 256 bandes FFT (20 Hz à 8 kHz)."""
    if "mel" not in _cache:
        def mel(f):
            return 1127.0 * np.log(1.0 + np.asarray(f, dtype=np.float64) / 700.0)
        edges = np.linspace(mel(20.0), mel(SR / 2), 82)
        bins = mel(np.arange(256) * SR / 512)
        lo, mid, hi = edges[:-2, None], edges[1:-1, None], edges[2:, None]
        _cache["mel"] = np.maximum(0.0, np.minimum((bins - lo) / (mid - lo), (hi - bins) / (hi - mid)))
    return _cache["mel"]


def fbank(audio: np.ndarray) -> np.ndarray:
    """(trames, 80) log-mel normalisés par la moyenne, comme Kaldi/WeSpeaker. audio : float [-1, 1], 16 kHz."""
    x = np.asarray(audio, dtype=np.float64) * 32768.0
    if len(x) < 400:
        x = np.pad(x, (0, 400 - len(x)))
    n = 1 + (len(x) - 400) // 160
    frames = x[np.arange(400)[None, :] + 160 * np.arange(n)[:, None]]
    frames -= frames.mean(axis=1, keepdims=True)
    frames[:, 1:] -= 0.97 * frames[:, :-1].copy()
    frames[:, 0] *= 0.03
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85
    power = np.abs(np.fft.rfft(frames * window, 512)) ** 2
    feats = np.log(np.maximum(power[:, :256] @ _mel_bank().T, 1.19e-7))
    return (feats - feats.mean(axis=0)).astype(np.float32)


def _to_float(pcm) -> np.ndarray:
    a = np.asarray(pcm)
    if a.dtype == np.int16:
        return a.astype(np.float32) / 32768.0
    return a.astype(np.float32)


def voiced(pcm) -> np.ndarray:
    """Ne garde que les passages parlés (le silence avant/après la commande fausserait la comparaison)."""
    a = _to_float(pcm).ravel()
    fl = SR // 50  # trames de 20 ms
    n = len(a) // fl
    if n == 0:
        return a[:0]
    fr = a[:n * fl].reshape(n, fl)
    rms = np.sqrt(np.mean(fr ** 2, axis=1))
    thr = max(np.percentile(rms, 10) * 2.0, rms.max() * 0.03, 0.003)
    keep = rms > thr
    if not keep.any():  # niveau parfaitement constant : rien à retirer
        return fr.ravel()
    # garde aussi 40 ms de part et d'autre de chaque passage parlé (début et fin des mots)
    keep = keep | np.roll(keep, 1) | np.roll(keep, -1) | np.roll(keep, 2) | np.roll(keep, -2)
    return fr[keep].ravel()


def _embed_voiced(a: np.ndarray) -> np.ndarray:
    sess = _session()
    out = sess.run(None, {sess.get_inputs()[0].name: fbank(a)[None]})[0][0]
    return out / (np.linalg.norm(out) + 1e-9)


def embed(pcm) -> np.ndarray:
    """Empreinte (256 nombres, longueur 1) d'un extrait de voix (le silence est retiré d'abord)."""
    return _embed_voiced(voiced(pcm))


# ------------------------------------------------------------------ empreinte du propriétaire
def enroll(clips) -> int:
    """Enregistre l'empreinte du propriétaire (moyenne de quelques extraits). Renvoie le nombre d'extraits gardés."""
    good = [v for v in (voiced(c) for c in clips) if len(v) >= 1.5 * SR]
    if len(good) < 2:
        raise ValueError("pas assez de voix entendue : parlez plus fort ou plus près du micro")
    mean = np.mean([_embed_voiced(v) for v in good], axis=0)
    PRINT.parent.mkdir(parents=True, exist_ok=True)
    with open(PRINT, "wb") as f:
        np.save(f, (mean / np.linalg.norm(mean)).astype(np.float32))
    _cache.pop("owner", None)
    return len(good)


def forget() -> bool:
    """Supprime l'empreinte (tout le monde est de nouveau écouté). True s'il y en avait une."""
    had = PRINT.exists()
    PRINT.unlink(missing_ok=True)
    _cache.pop("owner", None)
    return had


def _owner():
    if "owner" not in _cache:
        try:
            _cache["owner"] = np.load(PRINT) if PRINT.exists() else None
        except Exception:
            log.warning("empreinte vocale illisible : reconnaissance de voix désactivée")
            _cache["owner"] = None
    return _cache["owner"]


def warmup() -> None:
    """Charge le modèle à l'avance (au démarrage) : la première vérification est alors immédiate."""
    try:
        if active():
            _embed_voiced(np.zeros(SR, dtype=np.float32) + 1e-3)
    except Exception as e:
        log.warning("reconnaissance de voix indisponible : %s", e)


def active() -> bool:
    return MODEL.exists() and PRINT.exists() and _owner() is not None


def score(pcm):
    """Ressemblance avec le propriétaire (environ -1 à 1), ou None si on ne peut pas juger."""
    if not active():
        return None
    a = voiced(pcm)
    if len(a) < MIN_SECONDS * SR:
        return None
    return float(_embed_voiced(a) @ _owner())


def is_owner(pcm, threshold=None) -> bool:
    """Vrai, sauf si la reconnaissance est active ET que ce n'est clairement pas le propriétaire."""
    thr = THRESHOLD if threshold is None else float(threshold)
    try:
        s = score(pcm)
        LAST["score"] = s
    except Exception as e:  # un modèle cassé ne doit jamais rendre Jarvis sourd
        log.warning("reconnaissance de voix en erreur : %s", e)
        return True
    if s is not None:
        log.info("voix : ressemblance %.2f (seuil %.2f)", s, thr)
    return s is None or s >= thr
