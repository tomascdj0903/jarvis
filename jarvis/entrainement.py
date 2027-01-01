"""« Entraîne-toi à ma voix » : Jarvis analyse la façon de parler d'une personne pour mieux la comprendre (demande de
Tomas pour Nico, dyslexique, 28/12/2026). Environ 3 minutes, RIEN À LIRE : Jarvis dit une phrase, la personne la répète.

1. « Hey Jarvis » cinq fois : l'empreinte sonore de SA façon de le dire est gardée (reveil_perso.py), et ce que la
   deuxième oreille écrit quand c'est elle (« édouard vii »…) devient un mot de réveil de plus (`voix_profil.json`).
2. Dix phrases avec SES applis, SES jeux et SES musiques : ce qui a été entendu est comparé à ce qui a été dit ; les
   erreurs qui se répètent ou qui sonnent pareil sont retenues (`corrections.json`, voir comprendre.py).
3. Si sa voix était déjà apprise, son empreinte est refaite avec ces extraits, plus nombreux.
Tout reste sur ce PC ; les enregistrements ne sont jamais écrits sur le disque."""
import datetime as dt
import difflib
import io
import logging
import re
import wave

import numpy as np

from . import config

log = logging.getLogger("jarvis")
WAKE_ROUNDS = ("Dis « Hey Jarvis », normalement.", "Encore une fois.", "Un peu plus vite.", "Plus doucement, comme le soir.",
               "Et une dernière, comme si tu étais loin du micro.")
MORE_ROUNDS = ("Il y avait du bruit, encore une fois.", "Encore une.", "Et la dernière, promis.")  # seulement si les 5 premières ne suffisent pas
BASE = ("Ouvre Spotify", "Lance Discord", "Mets le volume à cinquante", "Baisse un peu le son", "Musique suivante",
        "Quel temps fait-il demain ?", "Quels sont mes devoirs ?", "Rappelle-moi d'appeler maman dans dix minutes",
        "Fais une capture d'écran", "Ferme la fenêtre")


def _norm(t: str) -> str:
    from .router import _norm as n
    t = re.sub(r"\b50\b", "cinquante", re.sub(r"\b10\b", "dix", n(t)))
    return " ".join(t.replace("'", "' ").split())


def phrases(apps=(), music=()) -> list:
    """Les 10 phrases de cette personne : ses jeux / applis et ses musiques d'abord, complétées par les plus utiles."""
    own = [f"Lance {a}" for a in list(apps)[:3]] + [f"Mets {m}" for m in list(music)[:2]]
    out = []
    for p in own + list(BASE):
        if p.lower() not in (x.lower() for x in out):
            out.append(p)
    return out[:10]


def wake_form(text: str) -> str:
    """Ce que la deuxième oreille a écrit pour « Hey Jarvis » -> forme à retenir, ou « » (déjà comprise, ou trop banale :
    « du service » réveillerait Jarvis en pleine discussion)."""
    from . import wake
    from .comprendre import SMALL
    ws = str(text or "").split()[:3]
    if not ws or wake.ear_hears(" ".join(ws)):
        return ""
    while ws and ws[0] in wake.CALLS and len(ws) > 1:
        ws = ws[1:]
    form = " ".join(ws)
    common = {"service", "avis", "vie", "vis", "arrive", "chaque", "jamais", "parvis", "devis", "chez", "gens", "jours", "jour", "temps",
              "bien", "merci", "attends", "regarde", "voilà", "parce", "quand", "comme", "faire", "c'est", "j'arrive", "j'avais"}
    if len(form) < 6 or all(w in SMALL or w in common or w in wake.CALLS for w in ws):
        return ""
    return form


def mistakes(said: str, heard: str) -> list:
    """[(entendu, voulu)] : les morceaux mal entendus, au plus 3 mots, qui se ressemblent à l'oreille."""
    from . import sons
    a, b = _norm(heard).split(), _norm(said).split()
    out = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op != "replace" or i2 - i1 > 3 or j2 - j1 > 3:
            continue
        h, m = " ".join(a[i1:i2]).replace("' ", "'"), " ".join(b[j1:j2]).replace("' ", "'")
        if sons.sounds_like(h, m) >= 0.4 or sons.key(h)[:2] == sons.key(m)[:2]:
            out.append((h, m))
    return out


def score(said: str, heard: str) -> float:
    a, b = _norm(said).split(), _norm(heard).split()
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def understood(said: str, heard: str) -> bool:
    """Même commande : phrase identique, ou corrigée toute seule par comprendre.py."""
    from . import comprendre
    from .router import clean
    if score(said, heard) >= 0.95:
        return True
    want = clean(said)
    t = comprendre.apply_learned(clean(heard))
    return t == want or want in comprendre.repair(t)


def to_wav(pcm) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(np.asarray(pcm, dtype=np.int16).tobytes())
    return buf.getvalue()


PACE = {"speech_pause": ""}   # rythme mesuré au dernier entraînement (app.py le met dans les réglages)


def longest_pause(pcm, rate=16000) -> float:
    """La plus longue pause AU MILIEU de la phrase, en secondes."""
    x = np.asarray(pcm, dtype=np.float32)
    n = rate // 20
    if len(x) < n * 6:
        return 0.0
    lv = np.sqrt((x[:len(x) // n * n].reshape(-1, n) ** 2).mean(1))
    on = np.where(lv > max(150.0, np.percentile(lv, 20) * 3, lv.max() * 0.1))[0]
    return float(np.diff(on).max() - 1) * 0.05 if len(on) > 1 else 0.0


def pace(clips) -> str:
    """« normal », « slow » ou « very_slow », d'après ses vraies pauses (la 3e plus longue : une hésitation isolée ne compte pas)."""
    p = sorted((longest_pause(c) for c in clips), reverse=True)
    ref = p[min(2, len(p) - 1)] if p else 0.0
    return "very_slow" if ref >= 1.6 else "slow" if ref >= 0.75 else "normal"


def run(say, record, transcribe, write, apps=(), music=(), enroll=None, stop=lambda: False, show=lambda t: None,
        learn_wake=None) -> str:
    """say(texte) parle ; record() -> son de la phrase répétée ; transcribe(wav) -> texte ; write(pcm) -> ce que la
    deuxième oreille écrit ; learn_wake(sons) -> nombre d'exemples de « Hey Jarvis » gardés. Renvoie le bilan à dire."""
    from . import comprendre
    say("On s'entraîne trois minutes pour que je te comprenne mieux. Tu n'as rien à lire : je dis une phrase, et tu la "
        "répètes à ta façon. Parle comme d'habitude, sans te forcer.")
    forms, heard_ok, clips, wakes, mine = [], 0, [], [], 0

    def learn_mine():
        if not learn_wake:
            return 0
        try:
            return learn_wake(wakes)
        except Exception:
            log.exception("entraînement du réveil")
            return 0
    rounds = list(WAKE_ROUNDS) + list(MORE_ROUNDS if learn_wake else ())
    for n, q in enumerate(rounds):
        if n >= len(WAKE_ROUNDS):
            mine = learn_mine()
            if mine:  # les 5 premiers suffisent
                break
        if stop():
            return "D'accord, on arrête là."
        say(q)
        show("Dis « Hey Jarvis »")
        pcm = record()
        text = write(pcm)
        wakes.append(pcm)
        from . import wake
        if wake.ear_hears(text):
            heard_ok += 1
        else:
            f = wake_form(text)
            if f:
                forms.append(f)
        log.info("entraînement : « Hey Jarvis » entendu « %s »", text)
    else:
        mine = learn_mine()
    first, learned, done, deaf = 0, [], 0, 0

    def hear(pcm):
        """Le texte entendu ; None : la transcription ne marche pas (quota, internet), la personne n'y est pour rien."""
        if not len(pcm):
            return ""
        try:
            return transcribe(to_wav(pcm)) or ""
        except Exception as e:
            log.warning("entraînement : transcription impossible (%s)", e)
            return None
    say("Très bien. Maintenant, répète après moi.")
    for p in phrases(apps, music):
        if stop():
            break
        say(f"Répète : {p}")
        show(p)
        pcm = record()
        clips.append(pcm)
        got = hear(pcm)
        if got is None:
            deaf += 1
            if deaf >= 2:  # pas la peine de tout faire répéter pour rien
                break
            continue
        done += 1
        if understood(p, got):
            first += 1
            continue
        err = mistakes(p, got)
        log.info("entraînement : « %s » entendu « %s »", p, got)
        say(f"Encore une fois : {p}")
        pcm = record()
        clips.append(pcm)
        err2 = mistakes(p, hear(pcm) or "")
        from . import sons
        for h, m in dict.fromkeys(err + err2):
            sure = (h, m) in err and (h, m) in err2 or sons.sounds_like(h, m) >= 0.6
            if sure and comprendre.learn(h, m):
                learned.append((h, m))
    if enroll:
        try:
            enroll([c for c in clips if len(c) >= 16000])
        except Exception as e:
            log.warning("entraînement : empreinte de voix gardée telle quelle (%s)", e)
    from . import wake
    old = wake.profile()
    PACE["speech_pause"] = pace(clips) if len(clips) >= 4 else ""
    keep = list(dict.fromkeys(list(old.get("forms") or []) + forms))[-8:]
    config.write_json(config.APP_DIR / "voix_profil.json", {"forms": keep, "date": dt.date.today().isoformat(), "reveil": f"{heard_ok}/5",
                                                            "phrases": f"{first}/{done}", "appris": len(learned)})
    log.info("entraînement fini : réveil %d/5, %d/%d phrases du premier coup, %d corrections, formes %s", heard_ok, first, done,
             len(learned), keep)
    msg = "C'est fini, merci !" + (f" J'ai compris {first} phrase{'s' if first > 1 else ''} sur {done} du premier coup." if done else "")
    n = len(learned) + len(set(forms))
    if n:
        msg += f" J'ai appris {n} chose{'s' if n > 1 else ''} sur ta façon de parler, je m'en servirai tout de suite."
    # jamais « refais tout » (Nico, 31/12) : ce qui a marché est gardé, et Jarvis se réveille de toute façon avec ses deux autres oreilles
    msg += " Maintenant, je reconnais ta façon de dire « Hey Jarvis »." if mine else \
        " Il y avait trop de bruit pour apprendre ta façon de dire « Hey Jarvis », mais ce n'est pas grave : je t'entends quand même." if learn_wake else ""
    if deaf:
        msg += " Je n'ai pas pu tout écouter : la transcription est indisponible pour l'instant. Ce qu'on a fait est gardé."
    if PACE["speech_pause"] in ("slow", "very_slow"):
        msg += " J'ai remarqué que tu fais des pauses en parlant : je te laisserai plus de temps."
    if done and first < done * 0.6:
        msg += " Ton micro est peut-être un peu loin : rapproche-le, je t'entendrai mieux."
    return msg
