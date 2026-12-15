"""Test RÉEL de la reconnaissance de voix sur Windows (lancé par GitHub) : le modèle est téléchargé
(empreinte SHA256 vérifiée), la voix A apprend son empreinte avec 3 phrases, puis on vérifie que
la voix A est reconnue et que les autres voix installées sur la machine sont refusées."""
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import voiceid as V  # noqa: E402

TMP = tempfile.mkdtemp()
FMT = ("$f=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,"
       "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono);")


def voices():
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Add-Type -AssemblyName System.Speech;"
                          "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | "
                          "ForEach-Object { $_.VoiceInfo.Name + '|' + $_.VoiceInfo.Gender }"],
                         capture_output=True, text=True, check=True).stdout
    return [tuple(line.strip().split("|")) for line in out.splitlines() if "|" in line]


def say(voice, text, i):
    path = os.path.join(TMP, f"{abs(hash((voice, text)))}_{i}.wav")
    ps = ("Add-Type -AssemblyName System.Speech;$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
          f"$s.SelectVoice('{voice}');" + FMT + f"$s.SetOutputToWaveFile('{path}',$f);$s.Speak('{text}');$s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    with wave.open(path) as w:
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    silence = np.random.default_rng(i).normal(0, 40, 16000).astype(np.int16)  # micro : bruit avant/après
    return np.concatenate([silence, pcm, silence])


ENROLL = ["Jarvis, what will the weather be like tomorrow morning?",
          "Jarvis, play some music and turn the volume up a little.",
          "Jarvis, remind me to call the garage in ten minutes."]
TESTS = ["Jarvis, open my documents folder please.", "What time is it right now?"]

vs = voices()
print("voix installées :", vs)
assert len(vs) >= 2, "il faut au moins deux voix Windows pour ce test"
V.download(lambda p: None)
print("modèle :", V.MODEL, os.path.getsize(V.MODEL), "octets (SHA256 vérifiée)")
V.PRINT = __import__("pathlib").Path(TMP) / "voix.npy"
owner = vs[0][0]
n = V.enroll([say(owner, t, i) for i, t in enumerate(ENROLL)])
assert n == 3 and V.active(), n
results = []
for name, gender in vs:
    for i, t in enumerate(TESTS):
        s = V.score(say(name, t, 10 + i))
        results.append((name, gender, s))
        print(f"   {name:<35} {gender:<7} ressemblance {s:.2f} -> {'PROPRIÉTAIRE' if s >= V.THRESHOLD else 'refusé'}")
own = [s for nm, _, s in results if nm == owner]
others = [s for nm, _, s in results if nm != owner]
assert min(own) >= V.THRESHOLD, f"le propriétaire n'est pas reconnu : {own}"
assert max(others) < V.THRESHOLD, f"une autre voix est acceptée : {others}"
assert V.score(say(owner, "Yes.", 99)) is None  # « oui » trop court pour juger : jamais bloqué
assert V.forget() and not V.active() and V.is_owner(say(vs[1][0], TESTS[0], 7))
print(f"marge : propriétaire >= {min(own):.2f}, autres <= {max(others):.2f}, seuil {V.THRESHOLD}")
print("RECONNAISSANCE DE VOIX OK")
