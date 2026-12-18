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
# « Envoyer mon journal » : un vrai journal long (masqué) doit passer aussi
import tempfile, pathlib  # noqa: E402
tmp = pathlib.Path(tempfile.mkdtemp())
F.APP_DIR = tmp
import jarvis.config as C  # noqa: E402
C.LOG_FILE = tmp / "jarvis.log"
C.LOG_FILE.write_text("\n".join(f"2026-12-18 10:{i % 60:02d}:00,000 INFO USER: ouvre Word {i}" for i in range(400)) +
                      "\n2026-12-18 11:00:00,000 WARNING clé gsk_abcdefghijklmnopqrstuvwxyz0123456789 refusée\n",
                      encoding="utf-8")
cfg = {"install_id": "ci-check"}
ok, msg = F.send_journal(cfg, "test CI")
print("journal :", ok, msg, len(F.journal_text()), "caractères")
assert ok, msg
assert "gsk_abcdefghijklmnop" not in F.journal_text()
r = requests.get(F.URL + "?select=*&limit=1", headers=h, timeout=20)
print("lecture :", r.status_code, r.text[:200])
assert r.status_code in (401, 403) or r.json() == [], r.text  # jamais de données lisibles
print("RAPPORTS OK")
