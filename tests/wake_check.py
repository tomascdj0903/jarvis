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
