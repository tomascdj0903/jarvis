"""Plusieurs applis dans une phrase, dites n'importe comment (Nico, 31/12/2026 : « lance Discord et Steam » ouvrait Spotify).

La transcription écrit souvent « Discord EST Steam », « Discord Steam » ou « Discord, Steam » : la phrase partait alors dans la
règle des musiques et Spotify s'ouvrait avec une chanson « discord est steam ». Ici, la phrase est lue AVANT les musiques :
un verbe (lance / ouvre / mets / ferme…), puis des noms d'applis CONNUES (installées, sites et jeux connus), quels que soient
les petits mots entre eux. Un seul mot qui n'est pas une appli -> on ne devine pas, les autres règles décident."""
import logging
import re

log = logging.getLogger("jarvis")
OPEN = {"lance", "lances", "lancer", "lancez", "ouvre", "ouvres", "ouvrir", "ouvrez", "demarre", "demarres", "demarrer", "allume", "allumes",
        "allumer", "rallume", "relance", "relances", "relancer", "rouvre", "mets", "met", "mettre", "remets", "active", "start"}
CLOSE = {"ferme", "fermes", "fermer", "fermez", "quitte", "quittes", "quitter", "arrete", "arretes", "arreter", "eteins", "coupe", "tue"}
VERIFY = {"lance", "lances", "lancer", "lancez", "ouvre", "ouvres", "ouvrir", "ouvrez", "demarre", "demarres", "demarrer", "ferme", "fermes", "fermer",
          "fermez", "relance", "relances", "relancer"}  # verbes où un nom d'appli mal écrit est accepté (« mets » : nom exact)
JOIN = {"et", "est", "es", "e", "ai", "puis", "ensuite", "apres", "aussi", "avec", "plus", "egalement", "ainsi", "que", "hey"}
SKIP = {"l", "l'", "le", "la", "les", "mon", "ma", "mes", "un", "une", "moi", "app", "apps", "appli", "applis", "application", "applications", "jeu",
        "jeux", "logiciel", "logiciels", "programme", "programmes", "fenetre", "fenetres", "euh", "heu", "bah", "jarvis"}
INTRO = re.compile(r"^(?:(?:hey|he|bon|alors|allez|ok|oui|non|aie|vas y|va y|jarvis|du coup|est ce que|tu peux|tu pourrais|peux tu|pourrais tu|"
                   r"il faut que|faut que|je veux|je voudrais|j'aimerais|je veux que|je voudrais que|j'aimerais que|que tu|que|tu|me|nous) +|m')+(?=[a-z])")
TAIL = re.compile(r"\b(?:en meme temps|a la fois|pour moi|maintenant|tout de suite|vite(?: fait)?|s'il te plait|s'il vous plait|s'te plait|stp|svp|merci|"
                  r"tout ca|toutes? les deux|tous les deux|les deux|ensemble|direct(?:ement)?|d'un coup)\b")
MUSIC = ("spotify", "youtube", "youtube music", "yt music", "deezer")
ALL = re.compile(r"^(?:ferme|quitte)(?: moi)? (?:(?:absolument )?tout(?: ce qui est ouvert)?(?: (?:sauf|a part) (?P<k1>.+))?|"
                 r"(?:toutes |tous )?(?:les |mes |l'ensemble des )?(?:applis?|applications?|apps?|programmes?|logiciels?|fenetres?|pages? ouvertes?)"
                 r"(?: (?:ouvert\w* )?(?:et |ainsi que )?(?:toutes |tous )?(?:les |mes )?(?:applis?|applications?|apps?|programmes?|logiciels?|fenetres?))*"
                 r"(?: (?:qui sont )?(?:ouvert\w*|en cours|lance\w*))?(?: (?:sauf|a part) (?P<k2>.+))?)$")
LAST = {"apps": []}  # « ferme-les » / suite : ce que la dernière phrase a ouvert


def _known() -> dict:
    """{nom normalisé: nom à ouvrir} : applis installées, sites et jeux connus."""
    from . import actions, comprendre, jeux
    out = {}
    for k in list(getattr(actions, "_APPS", {}) or {}) + list(getattr(actions, "WEB_APPS", {})) + list(comprendre.SERVICES) + \
            list(jeux.KNOWN) + list(jeux.SHORT):
        n = " ".join(re.findall(r"[a-z0-9']+", _flat(k)))
        if len(n) >= 2:
            out.setdefault(n, k)
    return out


def _flat(t: str) -> str:
    from .router import _norm
    return _norm(t)


def plan(text: str, single=False):
    """("ouvre" | "ferme", [applis], [mots inconnus]) si la phrase demande d'ouvrir ou de fermer des applis, sinon None."""
    t = " ".join(_flat(text).split())
    t = TAIL.sub(" ", INTRO.sub("", t)).strip()
    ws = t.split()
    if len(ws) < 2 or len(ws) > 16 or ws[0] not in OPEN | CLOSE:
        return None
    verb, kind = ws[0], "ouvre" if ws[0] in OPEN else "ferme"
    known = _known()
    same = (OPEN if kind == "ouvre" else CLOSE) & (VERIFY | {"quitte", "quitter"})  # « ferme Discord et ÉTEINS l'ordi » : un autre ordre
    famous = _famous()
    apps, unknown, span, dropped = [], [], [], False

    def flush():
        nonlocal span
        if span:  # « Discord et LENCE Roblox » : le verbe répété, mal écrit
            from .comprendre import _near
            if _near(span[0], tuple(sorted(VERIFY))):
                span = span[1:]
        if span:
            name = _guess(" ".join(span)) if verb in VERIFY and len(span) <= 4 else None
            apps.append(name) if name else unknown.append(" ".join(span))
            span = []
    i = 1
    while i < len(ws):
        k = next((k for k in range(min(6, len(ws) - i), 0, -1) if " ".join(ws[i:i + k]) in known
                  and not (k == 1 and ws[i] in JOIN | SKIP)), 0)
        if k:
            flush()
            apps.append(known[" ".join(ws[i:i + k])])
            i += k
            continue
        w = ws[i]
        if w in JOIN or w in SKIP or w in same:
            flush()
            dropped = dropped or w in SKIP and w not in ("l", "l'", "le", "la")
        elif w.startswith("l'") and w[2:] in SKIP:
            flush()
            dropped = True
        else:
            span.append(w)
        i += 1
    flush()
    apps = list(dict.fromkeys(apps))
    if not apps:
        return None
    if unknown:
        # « lance Discord et Zorglub » : la partie connue est faite, l'autre est dite. Jamais si ça peut être une musique ou un autre ordre.
        from .comprendre import VERBS
        odd = [w for u in unknown for w in u.split()]
        if kind == "ouvre" and verb in VERIFY and len(apps) == 1 and apps[0] in MUSIC and len(unknown) == 1 and len(odd) <= 6 \
                and re.match(rf"^\w+ (?:l'appli )?{apps[0]} (?:et|avec|puis) ", t) and not any(w in VERBS for w in odd):
            return "musique", apps, unknown  # « lance Spotify et Damso »
        if verb not in VERIFY or len(unknown) > 1 or len(odd) > 2 or any(a in MUSIC for a in apps) or apps[0] not in famous \
                or any(w in VERBS or w in ("sur", "de", "du", "dans", "pour", "a", "au", "pas", "ne", "non", "dossier", "fichier") for w in odd) \
                or not re.search(rf"\b(?:et|est|puis|avec|plus)\b", t):
            return None
    if len(apps) + len(unknown) == 1 and not single:  # une seule appli : les règles habituelles suffisent, sauf « mets Discord » (cherché comme musique)
        if apps[0] in famous and apps[0] not in MUSIC and (verb in ("mets", "met", "remets") or dropped or t != " ".join(_flat(text).split())):
            return kind, apps, []
        return None
    if verb not in VERIFY and not any(a in famous for a in apps):
        return None  # « mets Rust et Control » : deux noms de jeux peuvent être deux chansons
    return kind, apps, unknown


def _famous() -> set:
    from . import actions, comprendre
    return set(comprendre.SERVICES) | set(getattr(actions, "WEB_APPS", {}))


def _guess(span: str):
    """Nom écrit de travers (« setam », « opera gnx ») : le vrai nom, seulement s'il est sûr."""
    from . import actions, comprendre
    try:
        hit = comprendre.name_like(span)
        if hit:
            return hit
        find = getattr(actions, "_find_app", None)
        if len(span) >= 3 and find and find(span)[1]:
            return find(span)[0]
    except Exception:
        pass
    return None


def handle(text: str, before: str = "", confirm=None):
    """Phrase à dire, ou None si ce n'est pas une demande d'applis. `before` : dernière phrase de Jarvis (« quelles applications
    veux-tu fermer ? » -> « Spotify, Steam, Opera GX »)."""
    t = " ".join(_flat(text).split())
    t = TAIL.sub(" ", INTRO.sub("", t)).strip()
    everything = ALL.match(re.sub(r"\b(?:poches?|pages?) d'?(?=ouvert)", "fenetres ", t))
    if everything:
        return close_all(everything.group("k1") or everything.group("k2") or "", confirm)
    p = plan(text)
    if p is None and before:
        q = _flat(before)
        if len(t.split()) <= 10 and re.search(r"\b(quel|quels|quelle|quelles|lequel|lesquel\w*|dis moi|laquelle)\b", q):
            verb = "ferme" if re.search(r"\bferm\w+", q) else "ouvre" if re.search(r"\b(ouvr|lanc|demarr)\w+", q) else ""
            p = plan(f"{verb} {t}", single=True) if verb and t.split() and t.split()[0] not in OPEN | CLOSE else None
    if p is None:
        return None
    kind, apps, unknown = p
    from . import router
    if kind == "musique":
        from . import actions
        return actions.play_music(router.original(unknown[0]), router.SERVICES[apps[0]])
    said = []

    def act(name):  # une appli qui plante n'empêche pas la suivante
        try:
            return router._open(name) if kind == "ouvre" else router._close(name)
        except Exception:
            log.exception("applis : %s", name)
            return f"Je n'ai pas réussi à {'ouvrir' if kind == 'ouvre' else 'fermer'} « {name} »."
    for a in apps:
        r = act(a)
        said.append(str(r) if r else f"Par contre, je ne trouve pas « {a} ».")
    for u in unknown:
        r = act(u)
        said.append(str(r) if r else f"Par contre, je ne trouve pas « {router.original(u)} ».")
    if all(s.startswith("Par contre") for s in said):  # dit franchement : surtout pas une chanson « discord et steam »
        names = " ni ".join(f"« {a} »" for a in apps + unknown)
        return f"Je ne trouve pas {names} sur ce PC." if len(said) == 1 else f"Je ne trouve ni {names} sur ce PC."
    if len(said) > 1 and said[0].startswith("Par contre"):  # la bonne nouvelle d'abord
        said.sort(key=lambda s: s.startswith("Par contre"))
    LAST["apps"] = apps if kind == "ouvre" else []
    return " ".join(said)


def close_all(keep: str, confirm):
    """« Ferme toutes les applis » : comme si on cliquait sur chaque croix, après un oui. Jamais forcé : un travail pas
    enregistré garde sa fenêtre ouverte et c'est dit."""
    from . import actions
    names = actions.open_programs()
    kept = plan("ferme " + keep, single=True) if keep else None
    if keep and not kept:
        return f"Je n'ai pas compris quelle appli garder ouverte (« {keep} »)."
    if kept and kept[2]:
        return f"Je ne trouve pas « {kept[2][0]} » : je ne ferme rien, pour ne pas fermer la mauvaise appli."
    if kept:
        exes = {actions.exe_of(a) for a in kept[1]}
        names = {e: n for e, n in names.items() if e not in exes}
    if not names:
        return "Aucune appli n'est ouverte."
    shown = ", ".join(list(names.values())[:6]) + (f" et {len(names) - 6} autres" if len(names) > 6 else "")
    if not (confirm and confirm(f"Je ferme {shown} ?")):
        return "D'accord, je ne ferme rien."
    left = actions.close_programs(list(names))
    from . import annuler
    shut = [n.lower() for e, n in names.items() if e not in left]
    if shut:
        annuler.push("la fermeture des applis", lambda: " ".join(actions.open_app(n) for n in shut))
    if left:
        return f"C'est fait, sauf {', '.join(names[e] for e in left)} : il attend sans doute que vous enregistriez votre travail."
    return "C'est fait, tout est fermé."
