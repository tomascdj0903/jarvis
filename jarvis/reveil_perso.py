"""« Hey Jarvis » dit par CETTE personne (demande de Tomas : analyser la voix de Nico, 28/12/2026).

Pendant l'entraînement, elle dit « Hey Jarvis » 5 fois. On garde la suite des empreintes sonores (celles qu'openWakeWord
calcule déjà toutes les 80 ms : aucun calcul de plus pour le micro) et, ensuite, on compare ce qui vient d'être dit à ces
exemples, en acceptant de parler plus vite ou plus lentement (alignement élastique, « DTW »).
Mesuré le 28/12 (4 voix françaises, 192 appels, 240 phrases pièges, vraies voix) : 84 à 100 % entendus selon la voix,
aucune fausse alerte, contre 33 % pour le détecteur seul.
Fichier %APPDATA%\\Jarvis\\voix_reveil.npz : des nombres, pas un enregistrement ; il ne quitte pas le PC."""
import logging

import numpy as np

from . import config

log = logging.getLogger("jarvis")
FILE = config.APP_DIR / "voix_reveil.npz"
STEP = 0.08            # une empreinte toutes les 80 ms, qui résume les 775 ms précédentes
WINDOW = 26            # ~2 s regardées à chaque fois
LIMIT = 0.32           # distance maximale (mesuré : vrais appels 0,17-0,24, phrases pièges >= 0,32, 28 min de vraies voix >= 0,42)


def _unit(e, mean):
    x = np.asarray(e, dtype=np.float32) - mean
    return x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-6)


def distance(tpl, x) -> float:
    """Distance entre un exemple et la fin de ce qui vient d'être dit (0 = identique), vitesse de parole ignorée."""
    if len(x) == 0 or len(tpl) == 0:
        return 9.0
    c = 1 - tpl @ x.T
    n, m = c.shape
    d, l = c[0].copy(), np.ones(m)
    for i in range(1, n):
        nd, nl = np.empty(m), np.empty(m)
        for j in range(m):
            b, bl = d[j], l[j]
            if j:
                if d[j - 1] < b:
                    b, bl = d[j - 1], l[j - 1]
                if nd[j - 1] < b:
                    b, bl = nd[j - 1], nl[j - 1]
            nd[j], nl[j] = b + c[i, j], bl + 1
        d, l = nd, nl
    return float((d / l).min())


def speech_bounds(pcm, rate=16000):
    """(début, fin) de la parole en secondes, ou None."""
    x = np.asarray(pcm, dtype=np.float32)
    n = 320
    if len(x) < n * 10:
        return None
    lv = np.sqrt((x[:len(x) // n * n].reshape(-1, n) ** 2).mean(1))
    on = np.where(lv > max(120.0, np.percentile(lv, 20) * 3, lv.max() * 0.08))[0]
    # passages séparés par plus de 0,35 s : le bip de départ ou un clic de souris ne font pas partie de « Hey Jarvis »
    parts = [p for p in np.split(on, np.where(np.diff(on) > 17)[0] + 1) if len(p)]
    parts = [p for p in parts if p[-1] - p[0] >= 12] or parts  # (un passage de moins de 0,25 s n'est pas une parole)
    if not parts:
        return None
    best = max(parts, key=lambda p: float(lv[p[0]:p[-1] + 1].sum()))
    return (best[0] * n / rate, (best[-1] + 1) * n / rate) if len(best) >= 8 else None


def embeddings(oww, pcm):
    """Suite des empreintes d'un enregistrement, calculées comme en direct. (numéro 0 = fin des 80 premières ms)"""
    oww.reset()
    out = []
    for i in range(0, len(pcm) - 1279, 1280):
        oww.predict(pcm[i:i + 1280])
        out.append(np.asarray(oww.preprocessor.get_features(1)).reshape(-1)[-96:])
    oww.reset()
    return np.array(out, dtype=np.float32)


def template(emb, start: float, end: float):
    """Empreintes du seul « Hey Jarvis » : de 0,35 s après le début de la parole à 0,15 s après sa fin."""
    a, b = int((start + 0.35) / STEP), int((end + 0.15) / STEP) + 1
    return emb[max(0, a):b]


def learn(oww, clips) -> int:
    """clips : enregistrements de « Hey Jarvis » (16 kHz). Garde ceux qui se ressemblent. Renvoie le nombre gardé (0 = raté)."""
    from .reveil_moyenne import MEAN
    mean, tpls = np.array(MEAN, dtype=np.float32), []
    for pcm in clips:
        pad = np.concatenate([np.zeros(24000, np.int16), np.asarray(pcm, np.int16), np.zeros(12800, np.int16)])
        b = speech_bounds(pcm)
        if not b or not 0.3 <= b[1] - b[0] <= 2.2:
            continue
        t = _unit(template(embeddings(oww, pad), b[0] + 1.5, b[1] + 1.5), mean)
        if len(t) >= 4:
            tpls.append(t)
    if len(tpls) < 3:
        return 0
    # un essai raté (toux, autre phrase) est loin de TOUS les autres : écarté. Une autre façon de le dire est gardée.
    near = [min(distance(a, b) for j, b in enumerate(tpls) if j != i) for i, a in enumerate(tpls)]
    good = [t for t, d in zip(tpls, near) if d <= 0.42]
    if len(good) < 3:
        return 0
    import os
    tmp = FILE.with_name("voix_reveil.tmp.npz")  # écrit à côté puis échangé : jamais un fichier à moitié écrit
    np.savez(tmp, **{f"t{i}": t for i, t in enumerate(good[-8:])})
    os.replace(tmp, FILE)
    log.info("« Hey Jarvis » appris : %d exemples (écarts %s)", len(good), ", ".join(f"{d:.2f}" for d in near))
    return len(good)


def forget():
    try:
        FILE.unlink()
        return True
    except OSError:
        return False


class MyWake:
    """Compare en direct les 2 dernières secondes aux exemples de cette personne."""

    def __init__(self):
        from .reveil_moyenne import MEAN
        self.mean = np.array(MEAN, dtype=np.float32)
        with np.load(FILE) as f:
            self.tpls = [f[k] for k in f.files if f[k].ndim == 2 and f[k].shape[1] == len(MEAN)]
        if not self.tpls:
            raise ValueError("aucun exemple utilisable")
        self.buf, self.last = [], 9.0

    def reset(self):
        self.buf, self.last = [], 9.0

    def feed(self, emb, loud=True) -> bool:
        """emb : dernière empreinte (96 nombres). True quand « Hey Jarvis » vient d'être dit par cette personne."""
        self.buf = (self.buf + [_unit(np.asarray(emb).reshape(1, -1), self.mean)[0]])[-WINDOW:]
        if not loud or len(self.buf) < 5:
            self.last = 9.0
            return False
        x = np.array(self.buf)
        ds = sorted(distance(t, x) for t in self.tpls)
        d = float(np.mean(ds[:2]))
        self.last = d
        return d <= LIMIT


def load():
    try:
        return MyWake() if FILE.exists() else None
    except Exception as e:
        log.warning("réveil personnel illisible : %s", e)
        return None
