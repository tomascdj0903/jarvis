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
# 4. trajets : vraies cartes (OpenStreetMap) et vrais horaires (Transitous), à Nice
import json as _json
import requests
from jarvis import trajet
trajet.CACHE = trajet.APP_DIR / "lieux_cache_test.json"
trajet.CACHE.unlink(missing_ok=True)
t0 = time.time()
a = trajet.geocode("Place Masséna, Nice")
b = trajet.geocode("Aéroport Nice Côte d'Azur")
print(f"trajet : adresses trouvées en {time.time() - t0:.1f} s : {a} / {b}")
assert a and 43.6 < a[0] < 43.8 and 7.1 < a[1] < 7.4, a
assert b and 43.6 < b[0] < 43.7 and 7.1 < b[1] < 7.3, b
w = trajet.osrm(a, b, "walk")
c = trajet.osrm(a, b, "car")
print(f"trajet : à pied {w}, en voiture {c}")
assert w and c and w[0] > c[0] > 60, (w, c)
raw = requests.get(f"{trajet.TRANSITOUS}/v6/plan", params={"fromPlace": f"{a[0]},{a[1]}", "toPlace": f"{b[0]},{b[1]}",
                   "detailedTransfers": "false"}, headers=trajet.UA, timeout=25)
print("transitous :", raw.status_code, list(raw.json())[:12] if raw.ok else raw.text[:300])
if raw.ok and raw.json().get("itineraries"):
    leg = next((l for l in raw.json()["itineraries"][0]["legs"] if l.get("mode") != "WALK"), {})
    print("transitous, étape :", _json.dumps({k: leg.get(k) for k in ("mode", "routeShortName", "displayName", "headsign",
                                                                     "from", "to", "duration", "startTime")}, ensure_ascii=False)[:500])
for extra in ({}, {"fromPlace": f"{a[0]},{a[1]},0", "toPlace": f"{b[0]},{b[1]},0"},
              {"time": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
              {"timetableView": "false", "maxPreTransitTime": "1800", "maxDirectTime": "7200"}):
    q = {"fromPlace": f"{a[0]},{a[1]}", "toPlace": f"{b[0]},{b[1]}", "detailedTransfers": "false", **extra}
    rr = requests.get(f"{trajet.TRANSITOUS}/v6/plan", params=q, headers=trajet.UA, timeout=25)
    j = rr.json() if rr.ok else {}
    print("transitous essai", extra, "->", rr.status_code, "itin", len(j.get("itineraries") or []), "direct",
          len(j.get("direct") or []), "| from", _json.dumps(j.get("from"), ensure_ascii=False)[:200],
          "| debug", _json.dumps(j.get("debugOutput"), ensure_ascii=False)[:400], "| params",
          _json.dumps(j.get("requestParameters"), ensure_ascii=False)[:300], rr.text[:200] if not rr.ok else "")
gs = requests.get(f"{trajet.TRANSITOUS}/v1/geocode", params={"text": "Masséna", "type": "STOP", "place": f"{a[0]},{a[1]}"},
                  headers=trajet.UA, timeout=25)
print("transitous, arrêts « Masséna » :", gs.status_code, _json.dumps(gs.json()[:3] if gs.ok else gs.text[:200], ensure_ascii=False)[:600])
cfg = {"home_address": "Place Masséna, Nice", "work_address": "Aéroport Nice Côte d'Azur", "school_address": "",
       "other_places": "plage = Promenade des Anglais, Nice"}
print("trajet (Nice, transports) :", trajet.answer(cfg, "travail", mode="transit"))
for o_, d_ in (("Place Masséna, Nice", "Gare de Nice-Ville"), ("Place Garibaldi, Nice", "Hôpital Pasteur, Nice"),
               ("Gare de Nice-Ville", "Port de Nice"), ("Place Masséna, Nice", "Aéroport Nice Côte d'Azur Terminal 2")):
    go, gd = trajet.geocode(o_), trajet.geocode(d_)
    for when in ("", "2026-12-17T08:00:00Z"):
        q = {"fromPlace": f"{go[0]},{go[1]}", "toPlace": f"{gd[0]},{gd[1]}", "detailedTransfers": "false"}
        if when:
            q["time"] = when
        j = requests.get(f"{trajet.TRANSITOUS}/v6/plan", params=q, headers=trajet.UA, timeout=25).json()
        its = j.get("itineraries") or []
        dbg = j.get("debugOutput") or {}
        print(f"NICE {o_} -> {d_} {when or 'maintenant'} : {len(its)} trajets, direct {len(j.get('direct') or [])}, "
              f"dest_offsets {dbg.get('n_dest_offsets')}, start_offsets {dbg.get('n_start_offsets')}",
              [(l.get("mode"), l.get("routeShortName")) for l in (its[0]["legs"] if its else []) if l.get("mode") != "WALK"])
ids = [x["id"] for x in requests.get(f"{trajet.TRANSITOUS}/v1/geocode", params={"text": t_, "type": "STOP", "place": "43.70,7.26"},
                                     headers=trajet.UA, timeout=25).json()[:1] for t_ in ("Masséna", "Gare Thiers")]
j = requests.get(f"{trajet.TRANSITOUS}/v6/plan", params={"fromPlace": ids[0], "toPlace": ids[1]}, headers=trajet.UA, timeout=25)
print("NICE arrêt à arrêt", ids, j.status_code, len((j.json() if j.ok else {}).get("itineraries") or []), j.text[:300] if not j.ok else "")
# transports : Paris, très bien couvert par Transitous -> les lignes doivent être données
pa, pb = trajet.geocode("Gare du Nord, Paris"), trajet.geocode("Tour Eiffel, Paris")
t = trajet.transit(pa, pb)
print("trajet (Paris) :", {k: (len(v.get("legs", [])) if v else None) for k, v in (t or {}).items()})
assert t and t.get("best"), t
pcfg = {"home_address": "Gare du Nord, Paris", "work_address": "Tour Eiffel, Paris", "other_places": ""}
rep = trajet.answer(pcfg, "travail", mode="transit")
print("trajet (Paris, transports) :", rep)
assert "Pour aller au travail en transports" in rep and any(m in rep for m in ("métro", "RER", "bus", "train", "tram")), rep
print("trajet :", trajet.answer(cfg, "travail"))
print("trajet :", trajet.answer(cfg, "plage", mode="walk"))
from jarvis.router import clean
rr = trajet.from_text(clean("combien de temps pour aller à la plage à pied"), cfg)
print("trajet (phrase) :", rr)
assert rr and "à pied" in rr, rr
trajet.CACHE.unlink(missing_ok=True)
# 5. devoirs : la vraie page « Mes devoirs » lue comme le fera Jarvis à 17 h 30
from jarvis import devoirs
items = devoirs.fetch("https://planning-partage-xi.vercel.app/devoirs")
print(f"devoirs : {len(items)} cartes lues, {len(devoirs._todo(items))} à faire")
assert items and all(i["titre"] for i in items), items[:3]
print(devoirs.discord_text(items, "https://planning-partage-xi.vercel.app/devoirs")[:700])
print("devoirs (voix) :", devoirs.spoken(items)[:300])
print("SERVICES OK")
