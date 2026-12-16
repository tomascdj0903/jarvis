"""Vrai envoi d'un rapport vers la boîte aux lettres Supabase (Windows CI) : l'ajout doit passer,
la lecture doit être refusée (la clé publique ne permet que d'ajouter)."""
import sys

import requests

sys.path.insert(0, ".")
from jarvis import __version__, feedback as F  # noqa: E402

h = {"apikey": F.KEY, "Authorization": f"Bearer {F.KEY}", "Prefer": "return=minimal"}
body = {"install_id": "ci-check", "version": __version__, "kind": "incompris", "signature": "test CI",
        "phrase": "test automatique", "detail": "vérification de la boîte aux lettres", "occurrences": 1}
r = requests.post(F.URL, json=body, headers=h, timeout=20)
print("ajout :", r.status_code, r.text[:200])
assert r.status_code == 201, r.text
r = requests.get(F.URL + "?select=*&limit=1", headers=h, timeout=20)
print("lecture :", r.status_code, r.text[:200])
assert r.status_code in (401, 403) or r.json() == [], r.text  # jamais de données lisibles
print("RAPPORTS OK")
