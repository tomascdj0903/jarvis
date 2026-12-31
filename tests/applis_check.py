"""Plusieurs applis dans une phrase (Nico, 31/12/2026 : « lance Discord et Steam » ouvrait Spotify) : 3 234 façons de le dire, avec ce que
la transcription écrit vraiment (« Discord EST Steam », « Discord Steam »…). Jamais une musique, toujours les deux applis.
Puis les autres phrases ratées de son journal (volume « sur Spotify », « ferme Discord, Opera GX et Steam », playlist, « ferme tout »).

  python tests/applis_check.py"""
import ast
import itertools
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
VERBS = ["lance", "ouvre", "démarre", "lance moi", "ouvre moi", "mets", "tu peux lancer", "tu peux ouvrir", "est-ce que tu peux lancer", "peux-tu ouvrir",
         "je veux que tu lances", "lances", "lancer", "allume", "relance", "mets moi", "démarre moi", "j'aimerais que tu lances", "vas-y lance",
         "Jarvis lance", "lance, "]
PAIRS = [("discord", "steam"), ("steam", "discord"), ("discord", "roblox"), ("discord", "spotify"), ("chrome", "discord"), ("discord", "brawlhalla"),
         ("discord", "call of duty")]
SHAPES = ["{0} et {1}", "{0}, et {1}", "{0} et {1} s'il te plaît", "{0} et aussi {1}", "{0} puis {1}", "{0} et ensuite {1}", "l'app {0} et {1}",
          "{0} et le jeu {1}", "{0} {1}", "{0}, {1}", "{0} avec {1}", "{0} plus {1}", "{0} et {1} en même temps", "l'appli {0} et l'appli {1}",
          "{0} et lance {1}", "{0} et {1} stp", "{0} é {1}", "{0} est {1}", "{0} et {1}.", "{0} et {1} pour moi", "les applis {0} et {1}",
          "les applications {0} et {1}"]
APPS = ("spotify,discord,steam,roblox player,opera gx,google chrome,word,windows powershell,windows powershell ise,paint,photos,visual studio code,"
        "call of duty,brawlhalla,outlook,xbox").split(",")
# phrase, ce qui doit être fait
REAL = [
    ("Lance, Discord et Roblox.", [("app", "discord"), ("app", "roblox")]),
    ("Lance l'app Discord et le jeu Roblox.", [("app", "discord"), ("app", "roblox")]),
    ("Lance pas Discord sur Spotify, lance, Discord, tout ça.", [("app", "discord")]),
    ("Mets Discord", [("app", "discord")]),
    ("lance cod", [("app", "cod")]),
    ("lance Spotify et Damso", [("musique", "Damso", "spotify")]),
    ("lance PNL sur Spotify", [("musique", "pnl", "spotify")]),
    ("Lance, toutier de Oboi, la mano et Josie sur la playlist Rap 2N.", [("musique", "toutier de oboi la mano et josie", None)]),
    ("Sur la playlist rap zen, lance, poutier de Oboi, la mano et Josie.", [("musique", "poutier de oboi la mano et josie", None)]),
    ("augmente un peu le son sur spotify", [("volume", "up")]),
    ("baisse un peu le son sur Spotify", [("volume", "down")]),
    ("mets le son de Spotify à 30", [("régler", 30)]),
    ("lance la musique qui est actuellement en écoute", [("reprendre",)]),
    ("hey, tu peux fermer discord aussi s'il te plaît, et Opera GX, et Steam ?", [("ferme", "discord"), ("ferme", "opera gx"), ("ferme", "steam")]),
    ("Aïe aïe aïe Jarvis, tu peux fermer OPERA GX et Steam s'il te plaît ?", [("ferme", "opera gx"), ("ferme", "steam")]),
    ("ferme, Opera Gnx.", [("ferme", "opera gx")]),
    ("ferme toutes les poches d'ouvertes et toutes les applications.", [("ferme tout", ["spotify.exe", "opera.exe"])]),
    ("ferme toutes les applis sauf Spotify", [("ferme tout", ["opera.exe"])]),
    ("ferme Discord et éteins l'ordi", [("ferme", "discord"), ("système", "shutdown")]),
    ("ouvre Spotify et mets PNL", [("musique", "pnl", "spotify")]),
    ("mets Imagine Dragons et Coldplay", [("musique", "imagine dragons et coldplay", None)]),
    ("lance Discord et Zorglub", [("app", "discord"), ("app", "zorglub")]),
]


def setup():
    import fautes_check
    route = fautes_check.setup()
    from jarvis import actions, router
    src = open(os.path.join(HERE, "..", "jarvis", "actions.py"), encoding="utf-8").read()
    node = next(x for x in ast.parse(src).body if isinstance(x, ast.FunctionDef) and x.name == "_find_app")
    apps, calls = {a: a + ".lnk" for a in APPS}, []

    def find(name):  # le VRAI rapprochement de noms, sur une liste d'applis connue
        ns = {"__name__": "jarvis.actions", "__package__": "jarvis", "_APPS": actions._APPS, "re": re, "scan_apps": lambda: None}
        exec(ast.get_source_segment(src, node), ns)
        return ns["_find_app"](name)

    def note(*a, say="fait"):
        calls.append(a)
        return say
    actions._APPS, actions._find_app = apps, find
    actions.WEB_APPS = {"youtube": "u", "google": "u", "netflix": "u", "instagram": "u"}
    actions.open_app = lambda n: note("app", n, say=f"{n} ouvert." if n != "zorglub" else f"Application « {n} » introuvable.")
    actions.close_app = lambda n: note("ferme", n, say=f"{n} fermé.")
    actions.play_music = lambda q, svc=None: note("musique", q, svc, say=f"Je lance « {q} ».")
    actions.volume = lambda d, *k: note("volume", d)
    actions.set_volume = lambda v: note("régler", v)
    actions.resume = lambda: note("reprendre")
    actions.system = lambda a, *k: note("système", a)
    actions.open_programs = lambda: {"spotify.exe": "Spotify", "opera.exe": "Opera GX"}
    actions.exe_of = lambda n: {"opera gx": "opera"}.get(n, n) + ".exe"
    actions.close_programs = lambda exes: note("ferme tout", exes, say=[]) or []
    router.route.confirm = lambda q: True
    return route, calls


def main():
    route, calls = setup()
    from jarvis import actions, router
    default = "youtube"
    bad, n = [], 0
    full = dict(actions._APPS)
    for apps in (full, {k: v for k, v in full.items() if k != "discord"}, {}):  # même si la liste des applis est incomplète
        actions._APPS = apps
        for v, p, s in itertools.product(VERBS, PAIRS, SHAPES):
            if apps is not full and VERBS.index(v) % 3:
                continue
            calls.clear()
            n += 1
            t = f"{v} {s.format(*p)}"
            route(t)
            if sorted(c[1] for c in calls if c[0] == "app") != sorted(p) or len(calls) != 2:
                bad.append((t, list(calls)))
    actions._APPS = full
    for t, want in REAL:
        calls.clear()
        r = str(route(t))
        got = [tuple(c[:2]) + ((None if c[2] == default else c[2]),) if c[0] == "musique" else c for c in calls]
        if got != want:
            bad.append((t, got, r))
        if "Zorglub" in t and "je ne trouve pas « Zorglub »" not in r:
            bad.append((t, r))
    router.SAID.update(text="Dis-moi quelles applications tu veux fermer, et je m'en charge.", t=time.time())
    calls.clear()
    route("Spotify, Steam, Opera GX.")
    if [c[1] for c in calls] != ["spotify", "steam", "opera gx"]:
        bad.append(("suite", list(calls)))
    router.route.confirm = lambda q: False
    calls.clear()
    if "ne ferme rien" not in str(route("ferme toutes les applications")) or calls:
        bad.append(("ferme tout refusé", list(calls)))
    for b in bad[:15]:
        print("   !", b)
    print(f"plusieurs applis : {n} phrases, {len(REAL) + 2} phrases du journal de Nico, {len(bad)} ratée(s)")
    if bad:
        sys.exit(1)
    print("APPLIS OK")


if __name__ == "__main__":
    main()
