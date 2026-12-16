"""Vrais services (Windows CI) : voix edge-tts + cache, serveur mail Gmail (mauvais mot de passe -> refus propre),
vrai agenda iCal public de Google (jours fériés), découpe des longues réponses."""
import datetime as dt
import os
import sys
import time

sys.path.insert(0, ".")
from jarvis import agenda, mail, tts  # noqa: E402
from jarvis.util import split_for_speech  # noqa: E402

# 1. voix : 1re fois synthèse en ligne, 2e fois depuis le cache (instantané)
for f in tts._cache_dir().glob("*.mp3"):
    f.unlink()
t0 = time.time()
p1, c1 = tts.tts_file("Test de la voix de Jarvis.", "fr-FR-HenriNeural")
d1 = time.time() - t0
assert p1 and os.path.getsize(p1) > 2000, p1
t0 = time.time()
p2, c2 = tts.tts_file("Test de la voix de Jarvis.", "fr-FR-HenriNeural")
d2 = time.time() - t0
assert c2 and p2 == p1 and d2 < 0.2, (c2, d2)
print(f"voix : synthèse {d1:.2f} s, puis cache {d2 * 1000:.0f} ms")
long = ("Bonjour Tomas. Nous sommes mardi, il est huit heures. À Nice, quatorze degrés et ciel dégagé. "
        "Vous avez deux rappels aujourd'hui : dentiste à dix heures, appeler maman à dix-huit heures.")
parts = split_for_speech(long)
t0 = time.time()
pf, _ = tts.tts_file(parts[0], "fr-FR-HenriNeural")
first = time.time() - t0
t0 = time.time()
pw, _ = tts.tts_file(long, "fr-FR-HenriNeural")
whole = time.time() - t0
print(f"voix : 1re phrase prête en {first:.2f} s au lieu de {whole:.2f} s pour tout le texte ({len(parts)} morceaux)")
for p in (pf, pw):
    if p and not p.startswith(str(tts._cache_dir())):
        os.remove(p)

# 2. mail : vrai serveur Gmail, mot de passe faux -> refus expliqué, pas de plantage
ok, msg = mail.check({"mail_address": "jarvis.test.ci@gmail.com", "mail_password": "faux faux faux faux"})
print("mail :", msg)
assert not ok and "refuse" in msg, msg

# 3. agenda : vrai fichier iCal public de Google (jours fériés en France)
url = "https://calendar.google.com/calendar/ical/fr.french%23holiday%40group.v.calendar.google.com/public/basic.ics"
evs = agenda.events({"agenda_url": url}, dt.date.today(), 366)
print(f"agenda : {len(evs)} jours fériés dans l'année, ex. {evs[0]['title']} le {evs[0]['start']:%d/%m}")
assert len(evs) >= 8 and all(e["all_day"] for e in evs), evs[:3]
print(agenda.summary({"agenda_url": url}, "le 25 décembre"))
print("SERVICES OK")
