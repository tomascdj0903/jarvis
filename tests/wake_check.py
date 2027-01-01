"""Test réel du mot de réveil personnalisé (GitHub, Windows x64) : vrai modèle Vosk téléchargé, vraie voix Windows.

La voix anglaise de Windows dit « Computer, open the notepad » : le nom « Computer » doit réveiller Jarvis.
Puis une phrase sans le nom : aucun réveil. Le modèle français est aussi téléchargé et ses mots vérifiés.
"""
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import wake  # noqa: E402
from jarvis.util import set_wake, strip_wake_word, has_wake_word  # noqa: E402


def say(text):
    wav = os.path.join(tempfile.gettempdir(), "wake_test.wav")
    ps = ("Add-Type -AssemblyName System.Speech;"
          "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
          "$f=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono);"
          f"$s.SetOutputToWaveFile('{wav}',$f);$s.Speak('{text}');$s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    with wave.open(wav) as w:
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    silence = np.zeros(16000, dtype=np.int16)
    return np.concatenate([silence, pcm, silence])


def run(det, pcm):
    hits = 0
    for i in range(0, len(pcm) - 1280, 1280):
        if det.feed(pcm[i:i + 1280]) >= 0.35:
            hits += 1
    return hits


ok, msg = wake.check({"language": "en"}, "Computer")
print("Tester « Computer » :", msg)
assert ok, msg
det = wake.Detector({"wake_word": "Computer", "language": "en"})
assert det.kind == "vosk" and det.verify, det.kind
h1 = run(det, say("Computer, open the notepad."))
det.reset()
h2 = 0
for neg in ("The weather is nice today, open the notepad.", "I bought a new commuter bike for my office.", "My computer is broken.",
            "Did you watch the movie on television last night?", "Please play some music in the living room."):
    det.reset()
    h = run(det, say(neg))
    print(f"  sans le nom : {neg!r} -> {h} réveil(s) (certitude {det.vosk.conf:.2f})")
    h2 += h
print(f"réveils : avec le nom = {h1}, sans le nom (5 phrases) = {h2}")
assert h1 >= 1, "le nom « Computer » n'a pas réveillé Jarvis"
assert h2 == 0, "réveil sans le nom (faux réveil)"

ok, msg = wake.check({"language": "en"}, "Friday zorglub")
print("Tester un mot inconnu :", msg)
assert not ok and "dictionnaire" in msg

# français : le modèle se télécharge et connaît les noms proposés dans les Réglages
for name in ("Ordinateur", "Vendredi", "Ok maison"):
    ok, msg = wake.check({"language": "fr"}, name)
    print(f"Tester « {name} » (fr) :", msg)
    assert ok, msg
set_wake("Ordinateur")
assert strip_wake_word("Ordinateur, ouvre Word") == "ouvre Word" and has_wake_word("ordinateur ouvre word")
print("MOT DE RÉVEIL OK")

# « stop » pendant que Jarvis parle (2.2.50) : vrai modèle Vosk, vraie voix Windows (anglaise sur GitHub)
sw = wake.StopWords("en")
print("mots d'arrêt (en) :", sw.phrases)


def stops(pcm, spoken=""):
    sw.reset()
    return [sw.heard for i in range(0, len(pcm) - 1280, 1280) if sw.feed(pcm[i:i + 1280], spoken)]


s1 = stops(say("Stop."))
s2 = [x for neg in ("The weather is nice today.", "I bought a new commuter bike.", "Please play some music.")
      for x in stops(say(neg))]
s3 = stops(say("Stop."), spoken="The stop sign is red.")
print(f"« stop » : dit = {s1}, phrases normales = {s2}, écho de Jarvis = {s3}")
assert s1 and not s2 and not s3
assert wake.StopWords("fr").phrases  # le modèle français connaît aussi ses mots d'arrêt
print("STOP PENDANT LA PAROLE OK")

# ---------- « Hey Jarvis » avec un accent FRANÇAIS (journaux de Nico, 28/12/2026) : la vraie boucle d'écoute de Jarvis ----------
# Voix de synthèse française (Piper « siwis », CC BY 4.0) dans tests/data/voix_fr.npz ; micro simulé, tout le reste est vrai.
from jarvis import config, reveil_perso, voice  # noqa: E402

set_wake("")
clips = np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "voix_fr.npz"))
YES, NO, SAMPLES = ("oui1", "oui2", "oui3"), ("non1", "non2", "non3", "non4"), ("a1", "a2", "a3", "a4", "a5")


class Fin(Exception):
    pass


class Micro:
    """Micro simulé : 1,5 s de pièce calme, la phrase, 1,5 s de calme, puis fin."""
    def __init__(self, pcm):
        room = (np.random.RandomState(1).randn(24000) * 20).astype(np.int16)
        self.x, self.i = np.concatenate([room, pcm, room]), 0

    def start(self): pass
    def stop(self): pass
    def close(self): pass

    def read(self, n):
        if self.i + n > len(self.x):
            raise Fin()
        self.i += n
        return self.x[self.i - n:self.i].reshape(-1, 1), False


v = voice.Voice(dict(config.DEFAULTS, wake_word="Hey Jarvis", wake_threshold=0.35, language="fr"))
v.beep = lambda: None


def wakes(pcm):
    v._open = lambda: Micro(pcm)
    v.noise = 20.0
    try:
        v.wait_for_wake()
        return "sûr" if v.trusted else "à vérifier"
    except Fin:
        return ""


v.ear = None
before = [wakes(clips[k]) for k in YES]
v.ear = wake.second_ear(v.cfg)
assert v.ear, "la deuxième oreille doit être prête sur Windows x64"
ear = [wakes(clips[k]) for k in YES]
false1 = [k for k in NO if wakes(clips[k])]
n = reveil_perso.learn(v.wake.oww, [clips[k] for k in SAMPLES])
v.wake.load_mine()
assert n >= 3 and v.wake.mine, n
v.ear = None
mine = [wakes(clips[k]) for k in YES]
v.ear = wake.second_ear(v.cfg)
both = [wakes(clips[k]) for k in YES]
false2 = [k for k in NO if wakes(clips[k])]
reveil_perso.forget()
print(f"« Hey Jarvis », voix française : avant {before} | deuxième oreille {ear} | appris sur 5 exemples {mine} | les deux {both}")
print(f"phrases pièges (« j'arrive », « j'arrête », « hé Charles », « le service ») : {false1 + false2 or 'aucun faux réveil'}")
assert all(x == "sûr" for x in both) and sum(x == "sûr" for x in mine) >= 2 and not false1 and not false2
print("HEY JARVIS AVEC ACCENT FRANÇAIS OK")

# ---------- une pause au milieu de la phrase ne la coupe plus (audit du 28/12) : vraie boucle d'enregistrement, vrai Vosk ----------
import types  # noqa: E402


def enregistre(first, pause, second=None, bruit=2):
    room = lambda s: (np.random.RandomState(bruit).randn(int(16000 * s)) * 20).astype(np.int16)
    x = np.concatenate([room(.3), clips[first], room(pause)] + ([clips[second]] if second else []) + [room(8)])
    t = [0.0]

    class M:
        i = 0
        def start(self): pass
        def stop(self): pass
        def close(self): pass
        def read(self, n):
            self.i += n; t[0] += n / 16000
            return x[self.i - n:self.i].reshape(-1, 1), False
    v._open, v.stream, v.preroll, v.noise = M, None, [], 30.0
    real, voice.time = voice.time, types.SimpleNamespace(time=lambda: t[0], sleep=lambda s: None)
    try:
        got = (len(v.record_command()) - 44) / 32000
    finally:
        voice.time = real
    end = .3 + len(clips[first]) / 16000 + (pause + len(clips[second]) / 16000 if second else 0)
    return got, end


v.follow = wake.follow(v.cfg)
assert v.follow, "le suivi de la phrase doit être prêt sur Windows x64"
got, end = enregistre("pause1", 2.0, "pause2")
print(f"« Rappelle-moi demain de… (2 s) …rappeler ma grand-mère » : parole finie à {end:.1f} s, enregistré {got:.1f} s | {v.follow.text()}")
assert got >= end, "phrase coupée au milieu"
for b in range(3, 11):  # d'autres bruits de fond : Vosk efface parfois le « de » pendant le silence (31/12)
    got, end = enregistre("pause1", 2.0, "pause2", b)
    assert got >= end, f"phrase coupée au milieu (bruit {b}) : {v.follow.text()}"
got, end = enregistre("fini", 0)
print(f"« Ouvre Spotify » : fini à {end:.1f} s, enregistré {got:.1f} s (pas d'attente en plus)")
assert got - end < 1.6
print("PAUSE AU MILIEU D'UNE PHRASE OK")

# ---------- deux fils sur le même moteur Vosk : Jarvis s'arrêtait net pendant l'entraînement à la voix (Nico, 31/12) ----------
CODE = """
import sys, threading, numpy as np
sys.path.insert(0, sys.argv[1])
from jarvis import wake
c = np.load(sys.argv[2]); x = np.concatenate([c[k] for k in c.files])[:16000 * 25]
sw = wake.stop_words({"language": "fr", "barge_stop": True})
assert sw, "détecteur absent"
def ecoute():
    for _ in range(2):
        sw.reset()
        for j in range(0, len(x) - 1280, 1280):
            sw.feed(x[j:j + 1280])
ts = [threading.Thread(target=ecoute) for _ in range(3)]
[t.start() for t in ts]; [t.join() for t in ts]
print("FINI SANS ARRÊT BRUTAL")
"""
here = os.path.dirname(os.path.abspath(__file__))
r = subprocess.run([sys.executable, "-c", CODE, os.path.dirname(here), os.path.join(here, "data", "voix_fr.npz")], capture_output=True, text=True,
                   encoding="utf-8", errors="replace", timeout=300, env=dict(os.environ, PYTHONIOENCODING="utf-8"))
print("trois fils sur le même moteur :", r.returncode, r.stdout.strip()[-60:], r.stderr.strip()[-300:])
assert r.returncode == 0 and "FINI" in r.stdout
print("PLUS D'ARRÊT BRUTAL PENDANT LA PAROLE OK")
