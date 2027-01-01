"""Test des phrases réelles (tests/data/phrases_reelles.txt) : ce que Jarvis en fait ne doit pas changer sans qu'on le veuille.

- Chaque phrase : traitée sur le PC (règle locale, 0 token) ou envoyée à l'IA (« IA »). Le résultat est comparé à
  tests/data/phrases_reelles_attendu.json. Une différence = soit une régression, soit un changement voulu
  (on relance alors avec --maj pour enregistrer le nouveau comportement).
- Variantes de transcription : sans ponctuation, en minuscules, avec « Jarvis, » devant : même décision (PC ou IA).
- Aucune vraie action ni internet : les actions Windows sont simulées, le réseau est coupé.

  python tests/phrases_check.py            vérifier
  python tests/phrases_check.py --maj      enregistrer le comportement actuel
  python tests/phrases_check.py --journal jarvis.log   ajouter les phrases d'un vrai journal (journal détaillé)
"""
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data", "phrases_reelles.txt")
WANT = os.path.join(HERE, "data", "phrases_reelles_attendu.json")


def phrases():
    with open(DATA, encoding="utf-8") as f:
        return [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]


def add_from_journal(path):
    """Ajoute les phrases « USER: … » d'un journal (seulement si le journal détaillé était coché)."""
    have = set(phrases())
    new = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for ln in f:
            m = re.search(r"\bUSER(?: \([^)]*\))?: (.+)$", ln.rstrip())
            if not m:
                continue
            p = m.group(1).strip()
            if p.startswith("<") and p.endswith("caractères>") or len(p) < 3 or p in have:
                continue
            have.add(p)
            new.append(p)
    if new:
        with open(DATA, "a", encoding="utf-8") as f:
            f.write("\n".join(new) + "\n")
    print(f"{len(new)} phrase(s) ajoutée(s). Lancez ensuite : python tests/phrases_check.py --maj")


def setup():
    os.environ["APPDATA"] = tempfile.mkdtemp(prefix="jarvis_phrases_")  # état neuf : listes, tâches, mémoire vides
    sys.path.insert(0, HERE)
    sys.path.insert(0, os.path.dirname(HERE))
    import requests

    def offline(*a, **k):
        raise requests.ConnectionError("hors ligne (test)")
    requests.get = requests.post = requests.request = offline
    import random
    random.seed(7)  # répliques tirées au hasard : toujours les mêmes d'un passage à l'autre
    import test_core  # noqa: F401  (actions Windows simulées, config par défaut)
    # ce qui dépend du vrai PC (fenêtres, sorties audio, écran) : simulé, pour un résultat identique partout
    from jarvis import fenetres, ocr, vision
    fenetres.previous_window = lambda *a, **k: "FENÊTRE D'AVANT"
    fenetres.list_windows = lambda *a, **k: "LISTE DES FENÊTRES"
    fenetres.set_output = lambda *a, **k: "SORTIE AUDIO"
    fenetres.list_outputs = lambda *a, **k: "LISTE DES SORTIES"
    ocr.read_screen = lambda *a, **k: "TEXTE DE L'ÉCRAN"
    vision.click_on = lambda *a, **k: "CLIC"
    from jarvis import montrer  # mode Guide : l'élément est « trouvé » au même endroit partout, rien n'est affiché
    montrer.locate = lambda t, c: ((10, 10, 50, 30), "ÉLÉMENT", "test")
    montrer.SHOW = None
    montrer.where_words = lambda *a, **k: "à l'écran"
    from jarvis import router as R
    R.route.confirm = lambda q: False      # toute confirmation refusée : rien n'est vraiment fait
    R.route.announce = lambda *a, **k: None
    R.route.show_help = lambda *a, **k: None
    return R.route


def outcome(route, p):
    try:
        from jarvis.util import strip_wake_word
        r = route(strip_wake_word(p))  # comme Jarvis : « J'ai Jarvis, … » (réveil mal transcrit) est retiré avant
    except Exception as e:  # une phrase ne doit jamais faire planter le routeur
        return f"PLANTAGE {e.__class__.__name__}: {e}"
    if r is None:
        return "IA"
    r = re.sub(r"\b1er\b", "##", str(r))  # « le 1er janvier » : le résultat attendu ne doit pas dépendre du jour du test
    r = re.sub(r"\d", "#", r)
    r = re.sub(r"\b(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\b", "<jour>", r)
    r = re.sub(r"\b(janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre)\b", "<mois>", r)
    r = re.sub(r"#{1,2} (?=<mois>)", "## ", r)  # « 2 janvier » / « 12 janvier » : pareil, quel que soit le jour du test
    r = re.sub(r"^(Bonjour|Bonsoir)\b", "Bonjour", r)
    # briefing : la suite (« Vous avez 1 rappel aujourd'hui… ») dépend de l'heure du test (un rappel créé plus haut
    # tombe aujourd'hui ou demain) : la release du 18/12 à 0 h 55 avait échoué pour ça
    r = re.sub(r"(Nous sommes <jour> ##/##, il est ##:##\.).*", r"\1", r)
    return re.sub(r"\s+", " ", r).strip()[:70]  # le début suffit à savoir ce qui a été fait


def variants(p):
    base = p.rstrip(" .!?…")
    out = {base, p.lower()}
    if not re.match(r"(?i)\s*(hey )?jarvis", p):
        out.add("Jarvis, " + p[:1].lower() + p[1:])
    out.discard(p)
    return out


def main():
    if "--journal" in sys.argv:
        return add_from_journal(sys.argv[sys.argv.index("--journal") + 1])
    route = setup()
    got = {p: outcome(route, p) for p in phrases()}
    crash = {p: r for p, r in got.items() if r.startswith("PLANTAGE")}
    if "--maj" in sys.argv:
        old = json.load(open(WANT, encoding="utf-8")) if os.path.exists(WANT) else {}
        changed = [p for p in got if p in old and old[p] != got[p]]
        json.dump(got, open(WANT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        local = sum(r != "IA" for r in got.values())
        print(f"{len(got)} phrases enregistrées ({local} sur le PC, {len(got) - local} pour l'IA), "
              f"{len(changed)} changée(s), {len(crash)} plantage(s).")
        for p in changed:
            print(f"  {p!r} : {old[p]!r} -> {got[p]!r}")
        return 1 if crash else 0
    want = json.load(open(WANT, encoding="utf-8"))
    bad = [(p, want.get(p, "(pas encore enregistrée)"), r) for p, r in got.items() if want.get(p) != r]
    route_again = setup()  # variantes dans un état neuf
    shaky = []
    for p in phrases():
        ia = want.get(p, got[p]) == "IA"
        for v in variants(p):
            if (outcome(route_again, v) == "IA") != ia:
                shaky.append((p, v))
    for p, w, r in bad:
        print(f"CHANGÉ  {p!r}\n   avant : {w!r}\n   now   : {r!r}")
    for p, v in shaky:
        print(f"VARIANTE  {v!r} n'est pas traitée comme {p!r}")
    for p, r in crash.items():
        print(f"PLANTAGE  {p!r} : {r}")
    local = sum(r != "IA" for r in got.values())
    print(f"{len(got)} phrases réelles : {local} traitées sur le PC (0 token), {len(got) - local} pour l'IA ; "
          f"{len(bad)} changement(s), {len(shaky)} variante(s) instable(s), {len(crash)} plantage(s)")
    if bad or shaky or crash:
        print("Si le changement est voulu : python tests/phrases_check.py --maj")
        return 1
    print("PHRASES RÉELLES OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
