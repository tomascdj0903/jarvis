"""Compréhension malgré les fautes (dyslexie) et les mots mal entendus : tests/data/phrases_fautes.txt.
Chaque phrase déformée doit faire EXACTEMENT la même chose que la phrase juste, sur le PC, sans IA.
Puis des milliers de fautes fabriquées (lettres inversées, doublées, oubliées, confondues p/b, d/t, f/v, mots collés) :
taux de réussite mesuré, et surtout JAMAIS une autre action que celle voulue (hors « envoyé à l'IA »).

  python tests/fautes_check.py [nombre de fautes par phrase]"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def setup():
    import phrases_check
    phrases_check.setup()
    from jarvis import actions, router
    from jarvis import jeux
    apps = {"spotify": "S.lnk", "discord": "D.lnk", "steam": "St.lnk", "roblox": "R.lnk", "brawlhalla": "steam://rungameid/1",
            "call of duty": "steam://rungameid/1938090", "chrome": "C.lnk", "word": "W.lnk"}
    actions._APPS = apps
    actions._find_app = lambda n: (n, apps[n]) if n in apps else (None, None)
    from jarvis import comprendre, weather  # le vrai open_app rapproche aussi les noms par le son
    actions.open_app = lambda n: "open:" + (jeux.match(n, apps) or comprendre.name_like(n) or n)
    weather.weather = lambda city="", day="aujourd'hui": f"METEO:{city}:{day}"
    actions.close_app = lambda n: "close:" + n
    actions.system = lambda a, *k: "SYS:" + a
    router.route.confirm = lambda q: True
    return router.route


def pairs():
    with open(os.path.join(HERE, "data", "phrases_fautes.txt"), encoding="utf-8") as f:
        return [tuple(x.strip() for x in ln.split("|")) for ln in f if "|" in ln and not ln.startswith("#")]


SWAP = [("p", "b"), ("d", "t"), ("f", "v"), ("g", "k"), ("s", "z"), ("ch", "j"), ("qu", "k"), ("c", "k"), ("ph", "f"), ("an", "en"),
        ("en", "an"), ("ai", "é"), ("eau", "o"), ("au", "o"), ("ss", "s"), ("e", ""), ("t", ""), ("s", "")]


def break_it(p: str, rnd) -> str:
    """Une faute typique : lettres inversées, oubliées, doublées, sons confondus, mots collés, accents perdus."""
    k = rnd.randrange(6)
    ws = p.split()
    long = [i for i, w in enumerate(ws) if len(w) >= 4]
    if not long:
        return p
    i = rnd.choice(long)
    w = ws[i]
    j = rnd.randrange(1, len(w) - 1)
    if k == 0:
        w = w[:j] + w[j + 1] + w[j] + w[j + 2:]
    elif k == 1:
        w = w[:j] + w[j + 1:]
    elif k == 2:
        w = w[:j] + w[j] + w[j:]
    elif k in (3, 4):
        c = [(a, b) for a, b in SWAP if a in w[1:]]
        if c:
            a, b = rnd.choice(c)
            w = w[0] + w[1:].replace(a, b, 1)
    elif i + 1 < len(ws):
        ws[i:i + 2] = [w + ws[i + 1]]
        return " ".join(ws)
    ws[i] = w
    return " ".join(ws)


def same(got, want):
    """Même action. Pour une musique, un titre qui SONNE pareil suffit : le catalogue retrouve le vrai (spotify.resolve)."""
    if got == want or not got or not want:
        return got == want
    from jarvis import sons
    a, b = got.split(":", 1), want.split(":", 1)
    return a[0] == b[0] and a[0].startswith("play[") and sons.sounds_like(a[1], b[1]) >= 0.7


# discussions entre amis (journal de Nico : il parlait à quelqu'un d'autre) : la correction ne doit RIEN déclencher
CHAT = ["C'est beau la technologie, regardez.", "Je vais faire, non, c'est rigolo.", "Pourquoi là ça marche pas ? J'ai tiré une balle !",
        "J'ai reçu un peu de l'emba, et j'ai reçu un peu de l'emba.", "Là c'est bon, t'as vu ?", "Mais non c'est pas ça", "Mais attends deux secondes",
        "Là c'est à toi de jouer", "Ouf j'ai eu chaud", "Mes parents arrivent", "Lente la connexion ce soir", "Je descends manger",
        "On se retrouve sur le serveur", "Passe-moi le sel", "Viens on va à la mine", "Mais il est trop fort lui", "J'arrête pas de perdre",
        "Donne-moi une arme", "Va à gauche", "Prends la voiture", "Change de place avec moi", "Arrête de crier"]


def run(n=12, verbose=True):
    route = setup()
    for p in CHAT:
        assert route(p) is None, f"une discussion a déclenché une action : « {p} » -> {route(p)}"
    ps = pairs()
    bad = [(a, b, route(a), route(b)) for a, b in ps if route(a) != route(b) or route(b) is None]
    good = sorted({b for _, b in ps})
    rnd = random.Random(28)
    ok = ai = wrong = 0
    wrongs = []
    for g in good:
        want = route(g)
        for _ in range(n):
            f = break_it(g, rnd)
            got = route(f)
            if same(got, want):
                ok += 1
            elif got is None:
                ai += 1
            else:
                wrong += 1
                wrongs.append((f, g, got, want))
    tot = ok + ai + wrong
    if verbose:
        print(f"phrases réelles et phonétiques : {len(ps) - len(bad)}/{len(ps)} comprises sans IA")
        for x in bad:
            print("   ✗", x)
        print(f"fautes fabriquées : {tot} -> {ok / tot:.0%} comprises sans IA, {ai / tot:.0%} laissées à l'IA, "
              f"{wrong / tot:.1%} autre action")
        for x in wrongs[:int(os.environ.get('MONTRE', 25))]:
            print("   !", x)
    return bad, ok / tot, wrong / tot, wrongs


if __name__ == "__main__":
    b, okr, wr, _ = run(int(sys.argv[1]) if len(sys.argv) > 1 else 12)
    print("FAUTES OK" if not b and wr <= 0.05 else "FAUTES : À AMÉLIORER")
    sys.exit(0 if not b and wr <= 0.05 else 1)
