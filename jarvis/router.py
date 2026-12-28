"""Routeur local : traite les commandes courantes SANS appeler l'IA.
→ réponse instantanée, zéro token consommé, fonctionne même quota épuisé.
Renvoie (texte_a_dire) ou None si la phrase doit partir au LLM."""
import re
import unicodedata

from . import actions, config
from .util import wake_regex


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFD", t.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^\w\s']", " ", t).strip()


WAKE = r"^((hey|he|hey|eh|et|ok|okay|dis|salut|ah|oh|bon|a|e|allez|j'ai|ai) )*jarvis\b[ ,]*"
POLITE = [
    r"^(est ce que |est-ce que )?(tu peux|tu pourrais|peux tu|pourrais tu|tu veux bien|veux tu) ",
    r"^(?:j'ai envie d'|j'aimerais qu'on |tu peux m'|peux tu m')", r"^(je veux|je voudrais|j'aimerais|j'ai envie de|on va|on peut|vas y) ",
    r"\b(s'il te plait|s'il vous plait|stp|svp|merci)\b",
]
INFINITIVES = {"mettre": "mets", "lancer": "lance", "jouer": "joue", "ecouter": "ecoute", "ouvrir": "ouvre",
               "demarrer": "demarre", "fermer": "ferme", "monter": "monte", "baisser": "baisse", "couper": "coupe",
               "passer": "passe", "chercher": "cherche", "mettre en pause": "pause"}
ALIASES = [(r"\bcloud ?code\b", "claude code"), (r"\b(cloud|clode|clod|klode) (ia|ai)\b", "claude"),
           (r"\b(sur|avec|dans|ouvre|lance) (cloud|clode|clod|klode)$", r"\1 claude"),(r"\byoutube musique\b", "youtube music"), (r"\bstopp+\b", "stop"), (r"\byou tube\b", "youtube"), (r"\bdeezeur\b", "deezer"),
           (r"\bspotifaille\b", "spotify"), (r"\bytb\b", "youtube")]
FILLER = r"^(une |un |la |le |les |des |du |de la |de l'|l'|de )?(musique|chanson|son|sons|titre|morceau|clip|video|album|playlist)s? (de |d'|du |des )?"


def _unwake(t: str) -> str:
    t = re.sub(WAKE, "", t).strip()
    custom = wake_regex()  # mot de réveil choisi dans les Réglages (« Ordinateur, ouvre Word »)
    return re.sub(custom, "", t).strip() if custom else t


FILLERS = (r"^((euh+|heu+|hum+|bah|ben|bon|du coup|ouais|eh bien|alors euh|bon ben|oula pardon|pardon|"
           r"(?:non|nan|allez|ok|oui)(?= +(?:lance|ouvre|ferme|mets|met|joue|rejoins|cherche|ecoute|monte|baisse|coupe|eteins|"
           r"arrete|change|passe|va|appuie|clique)))\b[ ,]*)+")


def clean(text: str) -> str:
    t = _norm(text)
    t = _unwake(t)
    t = re.sub(FILLERS, "", t).strip()  # « Euh, ouvre YouTube » : les hésitations ne comptent pas
    for a, b in ALIASES:
        t = re.sub(a, b, t)
    for p in POLITE:
        t = re.sub(p, "", t).strip()
    t = _unwake(t)
    t = re.sub(FILLERS, "", t).strip()
    t = re.sub(r"^(met|mettez|mettre) ", "mets ", t)  # la transcription écrit souvent « met du Jul »
    w = t.split(" ", 1)
    if w and w[0] in INFINITIVES:
        t = INFINITIVES[w[0]] + (" " + w[1] if len(w) > 1 else "")
    t = re.sub(r"^(\w+) moi ", r"\1 ", t)  # « lance-moi » -> « lance »
    return re.sub(r"\s+", " ", t).strip()

def _remind(t):
    from . import assistant
    when = assistant.parse_when(t)
    if not when:
        return None
    m = re.search(r"\b(?:de |d'|que |qu'|pour )(.+)$", re.sub(r"^rappelle(?: moi)?\s*", "", t))
    what = m.group(1) if m else "votre rappel"
    what = re.sub(r"\s*(dans \d+.*|dans une? demi.*|(?:demain |apres-demain |lundi |mardi |mercredi |jeudi |vendredi |samedi |dimanche )?(?:a|vers) \d{1,2}\s*(?:h|heures?).*)$", "", what).strip() or "votre rappel"
    return assistant.add_reminder(what, when)


def _click(target):
    import threading
    from . import vision
    st = {}
    # confirmation vocale fournie par l'appli (voir app.py) ; sans elle, pas de clic
    conf = getattr(route, "confirm", None)
    if conf is None:
        return None
    return vision.click_on(target, config.load(), conf)


def _timer(t):
    from . import assistant
    when = assistant.parse_when("dans " + re.sub(r"^.*?minuteur (de |d'|pour )?", "", t, count=1))
    if not when:
        return None
    return assistant.add_reminder("minuteur terminé", when).replace("je vous le rappelle", "minuteur lancé, je vous préviens")


AI_CHATS = {"claude": "https://claude.ai/new", "claude code": "https://claude.ai/code",
            "chatgpt": "https://chatgpt.com/", "chat gpt": "https://chatgpt.com/", "gemini": "https://gemini.google.com/app",
            "perplexity": "https://www.perplexity.ai/", "mistral": "https://chat.mistral.ai/chat", "le chat": "https://chat.mistral.ai/chat"}


def _new_chat(m):
    svc = m.group("ai").strip()
    url = AI_CHATS.get(svc)
    if not url:
        return None
    actions.open_url(url)
    return f"Nouvelle conversation ouverte sur {svc.title()}."


from . import historique as _hist  # noqa: E402

_FILE_WORDS = r"(?P<k>fichier|document|doc|photo|image|video|film|pdf|presentation|powerpoint|diapo|tableau|excel|word|texte)s?"
_KIND = {"fichier": None, "document": None, "doc": None}


def _files():
    from . import fichiers
    return fichiers


def _open_file(m):
    if m.group(1) == "lance" and m.group("k") in ("video", "film"):
        return None  # « lance la vidéo de Squeezie » : c'est YouTube, pas un fichier
    return _files().open_best(m.group("q"), _KIND.get(m.group("k"), m.group("k")), getattr(route, "confirm", None),
                              config.load(), miss=False)


def _mod(name):
    import importlib
    return importlib.import_module(f"jarvis.{name}")



def _journal(m):
    """« Envoie mon journal » / « signale un problème » : journal masqué envoyé après confirmation."""
    from . import feedback
    ask = getattr(route, "confirm", None) or (lambda q: False)
    if not ask("J'envoie les dernières lignes de mon journal, sans tes secrets, pour signaler le problème ?"):
        return "D'accord, je n'envoie rien."
    return feedback.send_journal(config.load(), "signalé à la voix", conversation=_mod("historique").last_exchanges(5))[1]


# journal d'erreurs : « écris dans le journal d'erreurs que… », « regarde ton journal », « signale un bug »
JOURNAL_ANY = re.compile(
    r"\b(journal|logs?|rapports?)( d'| des | de | d )?(erreurs?|bugs?|beugs?|problemes?)\b|"
    r"\b(envoie|envoies|envoyer|envoi|mets|mettre|ecris|ecrire|ajoute|note|transmets)\b.*\b(dans|au|a) (le |les |ton |mon |tes )?(rapports?|journal|journaux)\b|"
    r"\b(envoie|envoies|envoyer|transmets|partage)\b.*\bnotre (discussion|conversation|echange)\b|"
    r"\b(signale|signaler|rapporte|remonte)( moi)? (un |une |le |la |ce |cette |l'|les |des )?(probleme|bug|beug|souci|erreur)s?\b|"
    r"^(il y a|j'ai|t'as|tu as) (un |une |encore un |encore une )?(bug|beug|probleme|erreur) avec (toi|jarvis)$|"
    r"^(envoie|envoi|transmets|partage)( moi)? (ton |mon |le )?(journal|log|logs|rapport)$|"
    r"^(regarde|lis|ouvre|montre|consulte|verifie)( moi)? (ton |mon |le |les |tes )?(journal|log|logs)$")
JOURNAL_LOOK = re.compile(r"^(regarde|lis|lire|ouvre|montre|consulte|verifie|check|qu'est ce qu'il y a|quoi de neuf|"
                          r"tu as quoi|t'as quoi|il y a quoi|y a quoi|est ce qu'il y a)\b(?!.*\b(envoie|ecris|note|mets|ajoute)\b)")


def _journal_cmd(text: str, t: str):
    from . import feedback
    if JOURNAL_LOOK.search(t):
        return feedback.recent_problems() + " Dites « envoie mon journal » pour qu'il soit lu et corrigé."
    m = re.search(r"(?:\bque\b|\bqu'|:)\s*(.+)$", text)
    msg = (m.group(1) if m else text).strip()
    ask = getattr(route, "confirm", None) or (lambda q: False)
    if not ask("J'envoie mon journal et nos derniers échanges, sans tes secrets, pour signaler le problème ?"):
        return "D'accord, je n'envoie rien."
    # nos 5 derniers échanges (déjà masqués par l'historique) : demandé par Tomas le 19/12, même sans « journal détaillé »
    return feedback.send_journal(config.load(), msg, conversation=_mod("historique").last_exchanges(5))[1]


# « encore » / « un peu plus » : refait le dernier défilement (idée reprise de Freefall), dans les 20 secondes
REPEAT_S = 20
_last = {"fn": None, "t": 0.0}
AGAIN = re.compile(r"^(?:encore|encore une fois|encore un coup|encore un peu|un peu plus|continue|plus|recommence|"
                   r"une autre page|encore une page|page suivante)$")


def _confirmed(what, fn):
    ask = getattr(route, "confirm", None)
    if ask and not ask(f"Je dois {what}. Vous confirmez ?"):
        return "Action annulée."
    return fn()


def _calc(expr):
    """« Combien font 12 fois 13 » -> 156, sans IA. Seulement + - × ÷ et parenthèses (jamais de code exécuté)."""
    import ast
    import operator as op
    e = f" {expr} "
    for a, b in ((" fois ", "*"), (" x ", "*"), (" multiplie par ", "*"), (" plus ", "+"), (" moins ", "-"),
                 (" divise par ", "/"), (" sur ", "/"), (",", ".")):
        e = e.replace(a, b)
    if re.search(r"[a-z]", e):
        return None  # des mots qui restent : ce n'est pas un calcul simple, l'IA s'en charge
    ops = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv, ast.USub: op.neg}

    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in ops:
            return ops[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in ops:
            return ops[type(n.op)](ev(n.operand))
        raise ValueError
    try:
        v = ev(ast.parse(e.strip(), mode="eval").body)
    except (ValueError, SyntaxError, ZeroDivisionError):
        return None
    v = round(v, 4)
    txt = (f"{int(v)}" if float(v).is_integer() else f"{v}".replace(".", ","))
    return f"Ça fait {txt}."


def _scroll(direction, amt=None):
    import time as _t
    n = {"un peu": 2, "un petit peu": 1, "beaucoup": 15, "d'une page": 8}.get(amt or "", 5)
    res = actions.scroll(direction, n)
    if direction in ("up", "down"):
        _last.update(fn=lambda half=False: actions.scroll(direction, max(1, n // 2) if half else n), t=_t.time())
    return res


def _repeat(t: str):
    import time as _t
    if not AGAIN.match(t) or not _last["fn"] or _t.time() - _last["t"] > REPEAT_S:
        return None
    _last["t"] = _t.time()
    return _last["fn"](half=t in ("un peu plus", "encore un peu"))


def _cours(action, m):
    """Cours particuliers (Planning partagé) : seulement si la clé est mise, sinon l'IA s'en occupe."""
    cfg = config.load()
    if not (cfg.get("cours_key") or "").strip():
        return None
    from . import cours
    ask = getattr(route, "confirm", None) or (lambda q: False)
    if action == "book":
        return cours.book(cfg, m.string, ask)
    if action == "free":
        return cours.free(cfg, m.string)
    if action == "next":
        return cours.next_course(cfg)
    return cours.cancel(cfg, ask)


def _help():
    from . import capacites
    show = getattr(route, "show_help", None)
    if show:
        try:
            show()
        except Exception:
            pass
    return capacites.spoken()


RULES = [
    # « le deuxième » : réponse à « J'en ai trouvé plusieurs, lequel ? » (seulement juste après la question)
    (r"^(?:ouvre |prends |c'est |choisis )?(?:le |la )?(?:numero )?(?P<n>premier|premiere|1er|deuxieme|second|seconde|troisieme|1|2|3)(?: fichier| document| dossier)?$",
     lambda m: _files().pick(m.group("n"), getattr(route, "confirm", None), config.load())),
    # fichiers du PC par leur nom (index appris au démarrage) ; rien trouvé -> les autres règles / l'IA
    (r"^(ouvre|affiche|montre|lance|retrouve moi et ouvre)( moi)? (le |la |les |l'|mon |ma |mes )" + _FILE_WORDS +
     r" (de |du |d'|des |sur |qui s'appelle |nomme |intitule |appele )?(?P<q>.+)$",
     lambda m: _open_file(m)),
    (r"^(ou est|ou se trouve|ou sont|ou j'ai mis|ou ai je mis|trouve|retrouve|cherche)( moi)? (le |la |les |l'|mon |ma |mes )"
     + _FILE_WORDS + r" (de |du |d'|des |sur |qui s'appelle |nomme |intitule |appele )?(?P<q>.+?)\??$",
     lambda m: _files().where(m.group("q"), _KIND.get(m.group("k"), m.group("k")))),
    (r"^(ou est|ou se trouve|ou sont|ou j'ai mis|ou ai je mis|ou j'ai range)( moi)? (mon |ma |mes |le |la |les |l')(?P<q>.+?)\??$",
     lambda m: _files().where(m.group("q"))),
    (_hist.CLEAR, lambda m: _hist.clear()),
    (_hist.QUERY, lambda m: _hist.summary(m.group("w") or m.group("w2") or m.group("w3") or "aujourd'hui")),
    # temps passé sur les applis (avant la musique : « combien de temps j'ai joué à… »)
    # fenêtres : « reviens à la fenêtre d'avant », « quelles fenêtres sont ouvertes ? »
    (r"^(reviens|retourne|repasse|va|revenir)( moi)? (a|sur|vers) (la |l')?(fenetre|appli|application|page)? ?(d'avant|precedente|d'avant ca)$"
     r"|^(fenetre|appli) (precedente|d'avant)$|^alt tab$",
     lambda m: _mod("fenetres").previous_window()),
    (r"^(quelles?|quels?|liste|dis moi|montre)( moi)?( les| mes)? (fenetres|onglets et fenetres)( (sont|qui sont))?( ouvertes?)?$"
     r"|^qu'est ce qui est ouvert( sur le pc| sur l'ordi)?$",
     lambda m: _mod("fenetres").list_windows()),
    # sortie audio : « mets le son sur le casque », « passe sur les enceintes »
    (r"^(mets|met|passe|bascule|envoie)( moi)?( le son| l'audio| la musique| le volume)? (sur|dans|vers|en|a) (le |les |la |l'|mon |mes |ma )?"
     r"(?P<d>casque|ecouteurs?|airpods?|enceintes?|haut parleurs?|baffles?|ecran|tele|tv|hdmi|moniteur|bluetooth)( .*)?$",
     lambda m: _mod("fenetres").set_output(m.group("d"))),
    (r"^(quelles?|quels?|liste|dis moi)( moi)?( les)? (sorties? (audio|son)|peripheriques? audio)( disponibles?)?$|^(ou|sur quoi) sort le son$",
     lambda m: _mod("fenetres").list_outputs()),
    # lire le texte de l'écran (hors ligne, sans IA)
    (r"^(lis|lit|relis|lire)( moi)? (ce texte|le texte( de l'ecran| a l'ecran| affiche| de la fenetre)?|l'ecran|ce qui est (ecrit|affiche)( a l'ecran)?|"
     r"cette page|ce message|cette fenetre|ce qu'il y a (a|sur) l'ecran)$|^qu'est ce qui est (ecrit|marque)( a l'ecran| sur l'ecran)?$",
     lambda m: _mod("ocr").read_screen(window=not re.search(r"ecran", m.string))),
    # ce que je sais faire
    (r"^(qu'est ce que |que |tu sais |dis moi ce que )?(tu sais|sais tu|tu peux|peux tu) faire( quoi)?$|^(aide|help|tes fonctions|tes capacites)$"
     r"|^(qu'est ce que|que) (tu sais|sais tu) faire$|^ce que tu sais faire$",
     lambda m: _help()),
    (r"^(combien de temps|cb de temps)( est ce que)?( j'?ai| ai je| je suis reste| suis je reste)?( passe| joue| ete| reste)? "
     r"(sur|a|au|dans|devant) (?P<app>.+?)( (?P<w>aujourd'hui|hier|cette semaine|la semaine|cette journee))?$",
     lambda m: _usage().app_time(m.group("app"), m.group("w") or "aujourd'hui")),
    (r"^(mon |quel est mon |c'?est quoi mon |donne moi mon |dis moi mon )?temps (d'ecran|devant l'ecran|sur le pc|sur l'ordi)"
     r"( (?P<w>aujourd'hui|d'hier|hier|de la semaine|cette semaine))?$|"
     r"^(sur )?(quelles|quels) (applis|applications|logiciels)( est ce que)? (j'?ai|ai je) (utilise|utilisees|le plus utilise|passe du temps)"
     r"( (?P<w2>aujourd'hui|hier|cette semaine))?$",
     lambda m: _usage().summary(m.group("w") or m.group("w2") or "aujourd'hui")),
    # Jarvis lui-même se met en veille (jamais l'ordinateur)
    (r"^(?:(?:non|allez|ok|bon|bah|eh|he)\s+)*(?:jarvis\s+)?(mets toi|met toi|passe|va|retourne)( en)? (veille|pause|sommeil)$|^(?:(?:non|allez|ok|bon|bah|eh|he)\s+)*(?:jarvis\s+)?(dors|tais toi|chut|repose toi|veille|en veille|silence radio)$",
     lambda m: "Je me mets en veille. Appelez-moi quand vous voulez."),
    (r"^(mets|met|passe)( moi)? (l'ordinateur|l'ordi|le pc|mon pc|mon ordinateur|mon ordi) en veille$",
     lambda m: actions.system("sleep") if getattr(route, "confirm", None) and route.confirm("Je mets l'ordinateur en veille ?")
     else "Veille annulée."),
    (r"\b(economie|economiseur) d'? ?energie\b|\bmode (economie|eco|batterie)\b",
     lambda m: actions.power_mode("economie")),
    (r"\bmode (performances?|performance maximale|max)\b", lambda m: actions.power_mode("performance")),
    (r"\bmode equilibre\b", lambda m: actions.power_mode("equilibre")),
    # outils PC (voir systeme.py)
    (r"\b(nettoie|vide|supprime|efface)( moi)? (les |mes )?fichiers temporaires\b"
     r"|\blibere( moi)? (de l'|un peu d'|un peu de |de la )?(espace|place)( disque| sur (le|mon) (disque|pc|ordi))?$"
     r"|\bfais (le |du )?(menage|nettoyage) (sur|dans|du|de) (le |mon )?(pc|disque|ordi|ordinateur)\b",
     lambda m: _sys().clean_temp(route.confirm) if getattr(route, "confirm", None) else None),
    (r"\b(etat|sante|performances?|utilisation) (du |de mon |de l'|de la )?(pc|ordi|ordinateur|systeme|machine)\b"
     r"|^comment (va|se porte) (le |mon |l')?(pc|ordi|ordinateur)$"
     r"|\b(pc|ordi|ordinateur) (rame|lague|est lent|est tres lent|ralentit)\b"
     r"|\b(utilisation|charge|consommation) (du |de la )?(processeur|cpu|memoire|ram)\b"
     r"|\b(espace|place) (libre |restante? |disponible )?(sur |du |dans )?(le |mon )?(disque|ssd|disque dur)\b"
     r"|\bqu'est ce qui (consomme|utilise|bouffe|prend) (le plus|toute la|la|de la) ?(memoire|ram|processeur|ressources)?",
     lambda m: _sys().status()),
    (r"^empeche (?P<n2>.+?) de (se lancer|demarrer|se lancer tout seul)( au demarrage)?( de windows| avec windows)?$"
     r"|^(desactive|empeche|enleve|retire|supprime|coupe) (?P<n>.+?) (du|au|des) demarrage( de windows| du pc)?$",
     lambda m: _sys().set_startup(m.group("n") or m.group("n2"), False, route.confirm) if getattr(route, "confirm", None) else None),
    (r"^(active|ajoute|remets|reactive) (?P<n>.+?) (au|du) demarrage( de windows| du pc)?$",
     lambda m: _sys().set_startup(m.group("n"), True)),
    (r"\b(quelles?|quels?|liste|montre|affiche|dis moi)( moi)?( les| mes)? (applis?|applications?|programmes?|logiciels?)( qui)? "
     r"(se lancent|se lance|demarrent|demarre|s'ouvrent|au demarrage)\b|^(applis?|applications?|programmes?) (au|du) demarrage$",
     lambda m: _sys().startup_apps()),
    (r"\b(lis|lit|relis|dis moi|qu'est ce qu'il y a dans|qu'y a t il dans|que contient|c'est quoi)( moi)? (le |mon |dans le )?presse ?papiers?\b"
     r"|^(lis|lit|relis)( moi)? ce que j'ai copie$",
     lambda m: _sys().clipboard_spoken(config.load())),
    (r"^(?:(?:non|allez|ok|bon|bah|eh|he)\s+)*(?:jarvis\s+)?(mets|met|place|deplace|range)( moi)? (?P<a>.+?) (a|sur|en|dans) (la partie |le cote |la moitie )?(?P<pa>(en )?(haut |bas )?(a )?(gauche|droite))( de l'ecran)?"
     r"( et (?P<b>.+?) (a|sur|en|dans) (la partie |le cote |la moitie )?(?P<pb>(en )?(haut |bas )?(a )?(gauche|droite))( de l'ecran)?)?$",
     lambda m: actions.arrange_two(m.group("a"), m.group("pa"), m.group("b"), m.group("pb")) if m.group("b")
     else actions.arrange_window(m.group("a"), m.group("pa"))),
    (r"^(mets|met|passe)( moi)? (?P<a>.+?) en (plein ecran|grand)$", lambda m: actions.arrange_window(m.group("a"), "plein")),
    (r"\b(affiche|montre|cherche|trouve|ouvre|mets)( moi)? (une |des |la |les )?(photos?|images?|portraits?) (de |d'|du |des )(?P<q>.+?)( sur (google|internet|le web|le navigateur))?$",
     lambda m: actions.show_images(m.group("q"))),
    (r"\b(lance|joue|ouvre|mets)( moi)?( a)? (un|n'importe quel|n importe quel) (jeu|game)( (sur |de )?(?P<s>steam|epic( games)?))?.*(hasard|n'importe|importe lequel|aleatoire)?",
     lambda m: actions.random_game((m.group("s") or "").split()[0] if m.group("s") else "")
     if re.search(r"hasard|importe|aleatoire|quelconque", m.string) else None),
    (r"\b(bibliotheque steam|mes jeux steam|ma bibliotheque( de jeux)?)\b", lambda m: actions.steam_library()),
    (r"^(ouvre|affiche|montre)( moi)? (mon |l')?historique( de visionnage)?( (youtube|de youtube|sur youtube))?$",
     lambda m: actions.open_url("https://www.youtube.com/feed/history") or "Historique YouTube ouvert."),
    (r"^ferme( moi)? (l'onglet|cet onglet|l'onglet actif|la page|cette page)$", lambda m: actions.close_tab()),
    (r"^ferme( moi)? (l'onglet|la page) (de |d'|du |des |sur )?(?P<n>.+)$", lambda m: actions.close_tab(m.group("n"))),
    (r"^ferme( moi)? (la fenetre|cette fenetre)$", lambda m: actions.close_window()),
    (r"^(ouvre|va sur) google (et |puis )?(cherche|recherche|tape|trouve)( moi)? (?P<q>.+)$",
     lambda m: actions.web_search(m.group("q"))),
    (r"^(cherche|recherche|tape)( moi)? (?P<q>.+?) sur google$", lambda m: actions.web_search(m.group("q"))),
    (r"^(cherche|recherche|tape)( moi)? (sur|dans) (google|internet) (?P<q>.+)$", lambda m: actions.web_search(m.group("q"))),
    (r"(nouveau|nouvelle) (chat|conversation|discussion|session)( (sur|avec|dans))? (?P<ai>claude code|claude|chat ?gpt|gemini|perplexity|mistral|le chat)\b",
     _new_chat),
    # devoirs (page « Mes devoirs ») : à voix haute, ou envoyés sur Discord
    (r"^(envoie|renvoie|balance|mets)( moi)?( mes| les)? devoirs( du jour)? (sur|par|dans) (discord|mon telephone|le telephone|mon tel)$",
     lambda m: (lambda c: __import__("jarvis.devoirs", fromlist=["x"]).send_now(c)[1])(config.load())),
    (r"^(c'?est quoi |quels sont |qu'est ce que j'ai (comme|en) |j'ai quoi (comme|en) |dis moi |lis |donne moi )?"
     r"(mes |les )?devoirs( de [a-z]+)?( a faire| du jour| pour demain| de la semaine)?$",
     lambda m: __import__("jarvis.devoirs", fromlist=["x"]).say(config.load())),
    (r"^(ouvre|lance|affiche)( le| mon)? planning( partage)?$", lambda m: actions.open_app("planning partage")),
    # faire défiler (« descends », « remonte un peu », « tout en bas ») ; « encore » le refait (voir _repeat)
    (r"^(?:descends|defile|fais defiler|scrolle?|va plus bas|plus bas|descends? la page|fais descendre la page)"
     r"(?: vers le bas| en bas)?(?: la page)?(?: (?P<amt>un peu|un petit peu|beaucoup|d'une page|encore))?$",
     lambda m: _scroll("down", m.group("amt"))),
    (r"^(?:remonte|monte la page|defile vers le haut|fais defiler vers le haut|scrolle? vers le haut|va plus haut|plus haut|"
     r"fais remonter la page|remonte la page)(?: la page)?(?: (?P<amt>un peu|un petit peu|beaucoup|d'une page|encore))?$",
     lambda m: _scroll("up", m.group("amt"))),
    (r"^(?:va |descends |defile )?(?:tout en bas|jusqu'en bas|en bas de la page|a la fin de la page)$", lambda m: _scroll("bottom")),
    (r"^(?:va |remonte |defile )?(?:tout en haut|jusqu'en haut|en haut de la page|au debut de la page)$", lambda m: _scroll("top")),
    # mode Guide (idée reprise de Freefall) : on MONTRE l'élément à l'écran, sans cliquer
    (r"^(?:montre|indique|affiche)(?: moi)? (?:ou (?:est|se trouve|sont|il y a|je (?:dois )?clique(?:r)?|cliquer|il faut cliquer)"
     r"(?: pour)?|le bouton(?: pour)?|l'endroit (?:pour|ou)) (?P<t>.+)$|"
     r"^ou (?:est|se trouve|sont|se trouvent) (?P<t2>(?:le |la |l'|les )?(?:bouton|onglet|menu|lien|option|icone|parametre|"
     r"reglage|case|champ|barre)s?\b.*)$|^ou (?:est ce que je |je dois |dois je |faut il |il faut )?clique(?:r)? pour (?P<t3>.+)$",
     lambda m: _mod("montrer").point(m.group("t") or m.group("t2") or m.group("t3"), config.load())),
    (r"^(clique|clic|appuie|tape) (sur )?(?P<c>.+)$", lambda m: _click(m.group("c"))),
    (r"^(ouvre|selectionne|choisis|lance)( moi)? (?P<c>(le profil|la video|la conversation|la discussion|le lien|la playlist|la chaine|l'article|le message) .+)$",
     lambda m: _click(m.group("c"))),
    (r"\b(fais|prends|prend|faire|realise|effectue)( moi)?( un| une| la)? (screenshot|capture( d'ecran)?|screen|impression d'ecran)(?P<r>.*)$",
     lambda m: actions.screenshot("zone" if re.search(r"zone|partie|selection|morceau", m.group("r"))
                                  else "window" if re.search(r"fenetre", m.group("r"))
                                  else "all" if re.search(r"tous les ecrans|deux ecrans|les ecrans", m.group("r"))
                                  else "screen")),
    (r"\b(ouvre|montre|affiche|ou est)( moi)? (la )?(derniere )?(capture|screenshot|screen)( d'ecran)?( que tu (as|viens de) (faite?|prendre|prise))?$",
     lambda m: actions.open_last_screenshot()),
    (r"^rappelle(?: moi)?\b", lambda m: _remind(m.string)),
    (r"^(mets |lance |demarre )?(un )?minuteur (de |d')?.*\d", lambda m: _timer(m.string)),
    (r"^(quels sont |liste |dis moi |lis )?(mes|les) rappels$|^j'ai des rappels$", lambda m: __import__("jarvis.assistant", fromlist=["x"]).list_reminders()),
    (r"^(supprime|efface|annule) (tous )?(mes|les) rappels$", lambda m: __import__("jarvis.assistant", fromlist=["x"]).clear_reminders()),
    (r"^(prends |prend |ajoute )?(une )?note (que |: )?(?P<n>.+)$|^note (que )?(?P<n2>.+)$",
     lambda m: __import__("jarvis.assistant", fromlist=["x"]).add_note(m.group("n") or m.group("n2"))),
    (r"^(lis|relis|dis moi) mes (dernieres )?notes$", lambda m: __import__("jarvis.assistant", fromlist=["x"]).read_notes()),
    (r"^(est ce que )?(j'?ai|ai je|y a t il|il y a|t'?as|tu as)( des| de| du)? (nouveaux |nouveau |nouvel |du )?(mails?|e ?mails?|courriers?|courriels?)( non lus)?( recus)?$|"
     r"^(verifie|regarde|check|consulte|relève|releve|lis|lit)( moi)?( mes| les| ma)? (nouveaux )?(mails?|e ?mails?|courriels?|boite mail|boite de reception)$",
     lambda m: __import__("jarvis.mail", fromlist=["x"]).summary(config.load())),
    (r"^(lis|lit|ouvre|dis moi)( moi)? (le |mon )?(dernier |nouveau )?(mail|e ?mail|courriel|message mail)( recu)?( de (?P<who>.+))?$",
     lambda m: __import__("jarvis.mail", fromlist=["x"]).read(config.load(), m.group("who") or "")),
    (r"^(qu'?est ce que |qu'?est ce qu'|que )?(j'?ai|ai je|j'?ai quoi)( de prevu| prevu| au programme| comme rendez vous)? "
     r"(?P<d>aujourd'hui|ce soir|demain|apres demain|ce (week end|weekend)|cette semaine|la semaine prochaine|"
     r"(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)( prochain)?|le \d{1,2}( \w+)?)$|"
     r"^(mon |l'|ouvre |lis |dis moi |c'?est quoi |quel est )?(mon )?(agenda|programme|emploi du temps|planning du jour|rendez vous)"
     r"(?P<d2>( de| d'| pour| du)? ?(aujourd'hui|demain|apres demain|la semaine|cette semaine|la semaine prochaine|ce week end|"
     r"lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|jour)?)$",
     lambda m: __import__("jarvis.agenda", fromlist=["x"]).summary(config.load(), m.group("d") or m.group("d2") or "aujourd'hui")),
    (r"^(a )?(quelle heure|a quelle heure|quand) (est ce que |qu'est ce que )?(je |j'|on )?(?P<w>commence|debute|finis|fini|finit|termine|sors|rentre)"
     r"( les cours| l'ecole| le lycee| le college)?"
     r"( (?P<d>aujourd'hui|demain|apres demain|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)( prochain)?)?$",
     lambda m: __import__("jarvis.agenda", fromlist=["x"]).bounds(
         config.load(), m.group("d") or "aujourd'hui",
         "start" if m.group("w") in ("commence", "debute") else "end")),
    (r"^(je |j'|on )?(?P<w>commence|debute|finis|fini|finit|termine|sors)( les cours| l'ecole| le lycee| le college)? "
     r"(a )?quelle heure( (?P<d>aujourd'hui|demain|apres demain|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)( prochain)?)?$",
     lambda m: __import__("jarvis.agenda", fromlist=["x"]).bounds(
         config.load(), m.group("d") or "aujourd'hui",
         "start" if m.group("w") in ("commence", "debute") else "end")),
    # « combien j'ai de dossiers dans mon ordinateur ? » : compté dans l'index des fichiers (0 token)
    (r"\bcombien\b.*\b(dossiers?|fichiers?)\b(?!.*\b(telecharg|ouvert|onglet|mail))",
     lambda m: _mod("fichiers").count_answer(m.string)),
    # signaler un problème : journal masqué envoyé (avec confirmation)
    (r"^(envoie|envoi|transmets|partage)( moi)? (ton |mon |le )?(journal|log|logs|rapport)( d'erreurs?)?$|"
     r"^(signale|signaler) (un |le |ce )?(probleme|bug|souci)$|^(il y a|j'ai) (un |encore un )?(bug|probleme) avec (toi|jarvis)$",
     _journal),
    # cours particuliers (Planning partagé) : « marque mon cours pour samedi 12h »
    (r"^(marque|reserve|cale|mets|met|prends|prend|note|bloque|place|deplace|decale)( moi)? (mon |un |le |ma )?(prochain )?"
     r"(cours|seance)( particulier)?( avec \w+)?( pour| a| au| le| ce| a| vers)?\b.*$", lambda m: _cours("book", m)),
    (r"^(quels? |c'est quoi les )?(sont )?(les )?(creneaux|horaires|dispos?|disponibilites)( libres| disponibles| dispo)?"
     r"( pour)?( le| mon| un)?( cours)?.*$|^(quand|a quelle heure) (est ce que )?(je peux|on peut)( avoir| prendre| faire| caler)?"
     r"( mon| un| le)? cours.*$", lambda m: _cours("free", m)),
    (r"^(c'est )?(quand|a quelle heure) (est |c'est )?mon (prochain )?cours( particulier)?( avec \w+)?$|"
     r"^(j'ai|j ai) cours (particulier )?quand$|^mon prochain cours$", lambda m: _cours("next", m)),
    (r"^(annule|supprime|enleve|retire)( moi)? (mon |le )?(prochain )?(cours|seance)( particulier)?( avec \w+)?"
     r"( de (cette semaine|samedi|dimanche|lundi|mardi|mercredi|jeudi|vendredi))?$", lambda m: _cours("cancel", m)),
    (r"^(briefing|mon briefing|fais( moi)? (le|mon) (point|briefing)|quoi de neuf aujourd'hui)$",
     lambda m: __import__("jarvis.assistant", fromlist=["x"]).briefing(config.load().get("user_name", ""))),
    (r"\b(batterie|autonomie)\b", lambda m: __import__("jarvis.assistant", fromlist=["x"]).battery()),
    (r"^(coupe|desactive|eteins|deconnecte)( le)? wifi$", lambda m: __import__("jarvis.assistant", fromlist=["x"]).wifi(False)),
    (r"^(active|allume|ouvre|reconnecte)( le| les)? (wifi|bluetooth|mode avion|economie d'energie|parametres du son|ne pas deranger)$",
     lambda m: __import__("jarvis.assistant", fromlist=["x"]).open_settings_page(m.string)),
    (r"\b(musique|morceau|chanson|son|titre|piste) suivant|\bchange (de|la) (musique|chanson|son)|\bsuivant(e)?$|\bnext\b",
     lambda m: actions.media("next")),
    (r"\b(musique|morceau|chanson|piste) precedent|\bprecedent(e)?$|\bremets? la (musique|chanson) d'avant|^(la |le )?(musique|chanson|son|morceau|titre) d'avant$",
     lambda m: actions.media("previous")),
    (r"^(stop+e?|chut+|tais toi|taisez vous|silence|ca suffit|arrete( toi)?|stop+ jarvis|jarvis stop+)( stp| merci)?$",
     lambda m: _hush()),
    # (« mets la musique en pause » cherchait une musique appelée « en pause »)
    (r"^(?:mets?|passe) (?:la |le |ma |cette )?(?:musique|chanson|son|video|lecture) (?:en|sur) pause$", lambda m: actions.pause_music()),
    (r"^(mets? (en )?|fais )?pause$|^(arrete|stoppe?|stop|coupe)( la| le)? (musique|lecture|video)( stp)?$",
     lambda m: actions.pause_music()),
    # « lance une musique sur YouTube Music au hasard » (19/12 : l'IA avait seulement ouvert YouTube Music)
    (r"^(?=.*\b(mets|lance|joue|lancer|mettre|jouer|ecoute|ecouter)\b)(?=.*\b(musiques?|sons?|morceaux?|chansons?|titres?|zik)\b)"
     r"(?=.*\b(au hasard|aleatoire(ment)?|n'importe (laquelle|lequel|quoi)|quelconque|surprends moi)\b).*$",
     lambda m: _random_music(m.group(0))),
    (r"^((lance|mets|reprends?|relance|demarre|remets)( la| le)? (lecture|musique|son|video)|lecture|play|reprends?|reprise|relance|remets)$",
     lambda m: actions.resume()),
    (r"\b(c'est quoi|quelle est|quel est|c est quoi) (cette|la|ce|le) (musique|chanson|son|titre|morceau)\b|\bqu'est ce qui (joue|passe)\b",
     lambda m: actions.what_is_playing()),
    (r"\b(son|volume)\b\D*?(?P<v>\d{1,3})\s*(%|pour ?cent)?\s+(et|puis)\b.*\bluminosite\b\D*?(?P<l>\d{1,3})",
     lambda m: actions.set_volume(int(m.group("v"))) + " " + actions.set_brightness(int(m.group("l")))),
    (r"\b(son|volume)\b\D*?\b(a|au|sur)\s*(?P<v>\d{1,3})\s*(%|pour ?cent)?(?!.*lumin)", lambda m: actions.set_volume(int(m.group("v")))),
    (r"\b(luminosite|lumiere de l'ecran)\b\D*?\b(a|au|sur)\s*(?P<v>\d{1,3})\s*(%|pour ?cent)?(?!.*(son|volume))",
     lambda m: actions.set_brightness(int(m.group("v")))),
    (r"^(monte|augmente|mets plus de|plus de) (la )?(luminosite|lumiere)( de l'ecran)?( un peu| encore)?$",
     lambda m: actions.brightness("up")),
    (r"^(baisse|diminue|reduis|moins de) (la )?(luminosite|lumiere)( de l'ecran)?( un peu| encore)?$",
     lambda m: actions.brightness("down")),
    (r"^(range|trie|organise|nettoie) (mes |les |le dossier )?(des )?telechargements$",
     lambda m: _confirmed("ranger vos téléchargements", lambda: _mod("dossiers").organize_downloads(config.load()))),
    (r"^(?:combien (?:font|fait|ca fait)|calcule|ca fait combien) (?P<e>[\d ,.+\-*/x()a-z]+?)\s*\??$", lambda m: _calc(m.group("e"))),
    (r"^((monte|mets)( le (son|volume))? a fond|(son|volume) a fond|(le )?(son|volume) au max(imum)?|mets le (son|volume) au max(imum)?)$",
     lambda m: actions.set_volume(100)),
    (r"^(?:mets |monte |mets le son |le son )?(?:un peu |encore )?plus fort(?: le son| la musique)?(?: encore| un peu)?$", lambda m: actions.volume("up", 5)),
    (r"^(?:mets |baisse |mets le son |le son )?(?:un peu |encore )?moins fort(?: le son| la musique)?(?: encore| un peu)?$", lambda m: actions.volume("down", 5)),
    (r"^(monte|augmente|plus fort)( un peu| encore)?( le (son|volume))?( un peu| encore)?$", lambda m: actions.volume("up", 5)),
    (r"^(baisse|diminue|moins fort)( un peu| encore)?( le (son|volume))?( un peu| encore)?$", lambda m: actions.volume("down", 5)),
    (r"^(coupe|mute)( le)? (son|volume)$|^silence$", lambda m: actions.volume("mute")),
    (r"\b(meteo|temps fait|quel temps|temperature|fait (il |t il )?(chaud|froid)|va t il pleuvoir|il va pleuvoir|pleuvoir)\b",
     lambda m: _weather(m.string)),
    (r"\bquelle heure|\bquel jour|\bon est quel|\bla date\b", lambda m: actions.now()),
    (r"^verrouille( le pc| l'ordi(nateur)?| la session)?$", lambda m: actions.system("lock")),
    (r"^(?P<a>eteins|arrete|coupe|redemarre|relance)( moi)? (l'ordi|l'ordinateur|le pc|mon pc|mon ordi|mon ordinateur)"
     r"( dans (?P<n>\d+|une|un) ?(?P<u>minutes?|min|heures?|h)?)?$", lambda m: _power(m)),
    (r"^ferme( moi)? (?!l'onglet|la fenetre|cette|la page|tout)(?P<n>[a-z0-9][a-z0-9 .'+-]{1,30})$", lambda m: _close(m.group("n"))),
    # « rallume Spotify », « redémarre Discord », « éteins Spotify », « quitte le jeu X » : seulement une appli connue
    (r"^(allume|rallume|relance|redemarre|rouvre|remets|active|demarre)( moi)? (?:l'appli(?:cation)? |l'app |le jeu |le |la )?(?P<n>.+?)"
     r"(?: qui (?:est|se trouve) .*| dans (?:la|ma) barre des taches)?$",
     lambda m: _open(m.group("n")) if _is_app(m.group("n")) else None),
    (r"^(eteins|quitte|arrete|coupe|tue)( moi)? (?:l'appli(?:cation)? |l'app |le jeu |le |la )?(?P<n>.+)$",
     lambda m: _close(m.group("n"))),
    (r"^(annule|stoppe|arrete) (l'arret|l'extinction|la mise en veille|la veille|le redemarrage)$|^n'eteins pas( l'ordi(nateur)?| le pc)?$",
     lambda m: _cancel_stop()),
    (r"^(mets|lance|joue)( de la| une)? musique$", lambda m: actions.resume()),
    # « ouvre la page de Call of Duty » : bibliothèque Steam, ou magasin si le jeu n'est pas installé
    (r"^(?:ouvre|montre|affiche|lance|mets|va sur)(?: moi)? (?:la |le )?(?:page|fiche|magasin|store)(?: steam| du jeu| du magasin| epic)*"
     r"(?: (?:de|du|d'|sur))? ?(?P<g>.+?)(?: (?:sur|dans) steam)?$", lambda m: _mod("jeux").page(m.group("g"))),
    (r"^(ouvre|lance|va sur|demarre) (?P<svc>youtube music|yt music|youtube|spotify|deezer) (et|puis|pour) (mets|joue|lance|cherche|ecoute)( moi)? (?P<q>.+)$",
     lambda m: actions.play_music(_q(m.group("q")), SERVICES[m.group("svc")])),
    (r"^(?P<verb>mets|joue|lance|ecoute|cherche)( moi)? (?P<q>.+?)( (sur|avec|dans|via) (?P<svc>youtube music|yt music|youtube|spotify|deezer))?$",
     lambda m: _music(m)),
    (r"^(?P<q>.+?) (sur|avec|dans|via) (?P<svc>youtube music|yt music|youtube|spotify|deezer)$",
     lambda m: actions.play_music(_q(m.group("q")), SERVICES[m.group("svc")])),
    (r"^(lance|ouvre|demarre) (?!le dossier|mes |mon dossier|le site|youtube\.|google\.)(.+)$",
     lambda m: _open(m.group(2))),
    (r"^(ouvre|affiche|montre)( moi)? (mes |le dossier |mon dossier |les dossiers? )(?P<f>.+)$",
     lambda m: actions.open_folder(m.group("f"))),
    # « ouvre mon rapport de stage » (sans dire « fichier ») : ni appli ni dossier -> fichiers du PC
    (r"^(ouvre|affiche|montre)( moi)? (mon |ma |le |la |l')(?P<q>.+)$",
     lambda m: _files().open_best(m.group("q"), None, getattr(route, "confirm", None), config.load(), miss=False)),
]


def _power(m):
    """« Éteins l'ordi (dans 30 minutes) » / « redémarre le PC » : toujours avec confirmation."""
    restart = m.group("a") in ("redemarre", "relance")
    n = m.group("n")
    delay = 30
    if n:
        k = 1 if n in ("un", "une") else int(n)
        delay = k * 3600 if (m.group("u") or "").startswith("h") else k * 60
    when = "maintenant" if delay <= 30 else (f"dans {delay // 3600} h" if delay % 3600 == 0 else f"dans {delay // 60} minutes")
    ask = getattr(route, "confirm", None)
    q = f"{'Je redémarre' if restart else 'J’éteins'} l'ordinateur {when} ?".replace("’", "'")
    if not (ask and ask(q)):
        return "D'accord, je ne fais rien."
    return actions.system("restart" if restart else "shutdown", delay)


def _close(name):
    """« Ferme Discord » : seulement une appli connue (sinon l'IA comprend mieux la phrase)."""
    name = re.sub(r"^(l'appli |l'application |le logiciel |le programme |le jeu )", "", name).strip()
    name = re.sub(r" (aussi|egalement|maintenant|tout de suite|vite)$", "", name)  # « ferme Steam aussi »
    if not _is_app(name):
        return None
    if name in getattr(actions, "WEB_APPS", {}):  # un site (YouTube, Netflix…) : son onglet, jamais tout le navigateur
        return actions.close_tab(name)
    return actions.close_app(name)


def _cancel_stop():
    """« Annule l'arrêt » : arrêt/redémarrage Windows ET mise en veille programmée par une tâche."""
    from . import taches
    slept = taches.cancel_pending()
    actions.system("cancel_shutdown")
    return "Mise en veille annulée." if slept else "Arrêt annulé."


def _usage():
    from . import usage
    return usage


def _sys():
    from . import systeme
    return systeme


VOICE_LEARN = re.compile(r"^((apprends|apprend|apprendre)( a reconnaitre)?|enregistrer?|memoriser?|retiens|retenir|"
                         r"reconnais|reconnaitre|configurer?)( moi)? (ma voix|mon empreinte vocale)$")
VOICE_FORGET = re.compile(r"^(oublier?|effacer?|supprimer?|desactiver?|reinitialiser?)( moi)? (ma voix|mon empreinte vocale|"
                          r"la reconnaissance (de|de ma) voix)$")


VOICE_TRAIN = re.compile(r"^(?:(?:entraine|entrainer|exerce)(?: toi)?(?: a| sur| avec)?(?: ma| la)? (?:voix|me comprendre|parole)|"
                         r"apprends?(?: a)? (?:me comprendre|ma facon de parler|a mieux me comprendre|comment je parle)|"
                         r"apprends? a mieux me comprendre|analyse ma (?:voix|facon de parler)|"
                         r"(?:lance |fais |on fait |commence )?(?:l'|un |mon )?entrainement(?: vocal| de (?:la |ma )?voix| a ma voix)?)$")


def voice_command(text: str):
    """« apprends ma voix » -> "learn", « entraîne-toi à ma voix » -> "train", « oublie ma voix » -> "forget", sinon None."""
    t = clean(text)
    if VOICE_TRAIN.match(t):
        return "train"
    if VOICE_LEARN.match(t):
        return "learn"
    if VOICE_FORGET.match(t):
        return "forget"
    return None


SERVICES = {"youtube music": "youtube_music", "yt music": "youtube_music", "youtube": "youtube",
            "spotify": "spotify", "deezer": "deezer"}


def _is_app(name: str) -> bool:
    """Vrai si « name » est une appli installée ou un site connu (Spotify, Discord, YouTube Music…)."""
    web = getattr(actions, "WEB_APPS", {})
    if name in web:
        return True
    find = getattr(actions, "_find_app", None)
    try:
        return bool(find and find(name)[1])
    except Exception:
        return False


def _app_like(name: str) -> bool:
    if _is_app(name):
        return True
    try:
        from . import comprendre
        return bool(comprendre.name_like(name))
    except Exception:
        return False


def _hush():
    """« Stop » / « chut » / « tais-toi » tout seul : musique en pause si elle joue, sinon Jarvis se tait juste."""
    try:
        if actions._is_playing():
            return actions.pause_music()
    except Exception:
        pass
    return "D'accord."


def _random_music(t):
    svc = next((v for k, v in SERVICES.items() if re.search(rf"\b{k}\b", t)), None)
    return actions.random_music(svc or config.load().get("music_service", "youtube"))


def _q(q: str) -> str:
    q = re.sub(FILLER, "", q.strip()).strip()
    return re.sub(r"^(du |de la |des |de l'|de |d')", "", q).strip()


SONG = re.compile(r"^(?:la |le |une |un |cette |ma |mon )?(?:musique|chanson|son|titre|morceau|clip)s? (?:de |d'|du |qui s'appelle )?(?P<q>.{2,})$")


def _music(m):
    raw = re.sub(r" (au hasard|aleatoirement|n'importe laquelle)$", "", m.group("q").strip())  # « mets PNL au hasard »
    svc = m.group("svc")
    level = re.match(r"^(?:le |la )?(?:a|au|sur) (\d{1,3})(?: ?%| pour ?cent)?$", raw)
    if level:  # « mets-le à 50 » (journal du 27/12 : « le a 50 » cherché comme une musique)
        return actions.set_volume(int(level.group(1)))
    app = re.match(r"^(?:l'|le |la |mon |une |un )?(?:app|appli|application|jeu|logiciel|programme)\b(?: de| d')? (?P<n>.+)$", raw)
    if app and not svc and m.group("verb") in ("lance", "mets", "joue"):
        return _open(app.group("n"))  # « lance l'app Discord », « lance le jeu Roblox » : jamais une musique
    if svc:  # « lance PNL sur YouTube Music » : forcément de la musique
        return actions.play_music(_q(raw), SERVICES[svc])
    if re.match(r"(ca|cela|ceci|le tout|tout ca)\b", raw) or re.search(
            r"\b(dans|sur|a|au) (le |la |les |l'|mon |ma |mes )?(journal|liste|note|notes|agenda|calendrier|memoire|"
            r"presse papiers?|rappels?|fichier|dossier|document|bureau|corbeille)\b", raw):
        return None  # « mets ça dans le journal des erreurs » n'est pas une musique : l'IA décide
    if raw in SERVICES or raw in ("le site " + k for k in SERVICES):
        return _open(raw) if m.group("verb") == "mets" else None  # « mets YouTube » / « lance YouTube Music » = le service
    if m.group("verb") == "mets" and raw in getattr(actions, "WEB_APPS", {}) and raw not in SERVICES:
        return _open(raw)  # « mets Netflix » = ouvrir Netflix, pas chercher « netflix » sur YouTube
    if m.group("verb") == "lance" and re.match(r"(le |la )?(dernier|derniere|nouveau|nouvelle) (titre|son|morceau|chanson|single|clip) d", raw):
        return actions.play_music(_q(raw), config.load().get("music_service", "youtube"))
    song = SONG.match(raw)
    if song and song.group("q").split()[0] in ("que", "qu'", "qui", "dont", "ou"):
        return None  # « lance la musique que j'aime » : l'IA sait laquelle, ce n'est pas un titre
    if song and m.group("verb") in ("lance", "mets", "joue") and song.group("q").split()[0] not in ("de", "suivante", "precedente"):
        return actions.play_music(song.group("q"), config.load().get("music_service", "youtube"))
    from . import comprendre
    ctl = comprendre.control(m.string)  # « mets le volum à 50 », « mets paus » : un réglage mal écrit, pas une musique
    if ctl:
        res = _rules(ctl, music=False)
        if res is not None:
            return res
        raw = re.sub(r"^\w+ (?:moi )?", "", ctl)  # « lance la musike baignée de PNL »
        song = song or SONG.match(raw)
        if song:
            return actions.play_music(song.group("q"), config.load().get("music_service", "youtube"))
    if m.group("verb") in ("lance", "ecoute", "cherche") and _is_app(raw):
        return None  # « lance Discord » = ouvrir l'appli
    if m.group("verb") in ("lance", "joue") and not actions.is_music_phrase(raw):
        from . import jeux
        two = re.split(r" et (?:la |le |l'|les )?(?:lence|lens|lanse|lanc\w*)? ?", raw)  # « lance Discord et lence Roblox »
        if len(two) == 2 and all(comprendre.name_like(x) for x in two):
            return " ".join(_open(comprendre.name_like(x)) or "" for x in two).strip() or None
        game = re.sub(r"^(?:a |au |aux )", "", raw)
        if jeux.is_known(game):
            return _open(game)  # « lance Call of Duty », « joue à GTA » : un jeu, même mal reconnu par la liste des applis
        near = comprendre.name_like(raw)  # « lance spotifaille », « lance disqorde »
        if near and near not in ("youtube", "youtube music"):
            return _open(near)
    if m.group("verb") != "ecoute" and not actions.is_music_phrase(raw):
        front = getattr(actions, "video_front", lambda: None)()
        if front:  # « lance les Simpsons » avec Disney+ devant : la série, pas une musique
            return actions.watch(raw, front)
    NOT_MUSIC = ("nouveau", "nouvelle", "chat", "conversation", "onglet", "fenetre", "page", "site", "recherche",
                 "document", "fichier", "mail", "message", "appel", "partie", "jeu", "minuteur", "rappel", "programme",
                 "logiciel", "application", "appli", "projet", "session", "film", "serie")
    if m.group("verb") in ("lance", "cherche") and (len(raw.split()) >= 4 or any(w in raw.split() for w in NOT_MUSIC)):
        return None  # phrase qui ne ressemble pas à un titre : l'IA décide
    if m.group("verb") == "cherche":
        return None
    return actions.play_music(_q(raw), config.load().get("music_service", "youtube"))


def _weather(t):
    from . import weather
    day = next((d for d in ("apres demain", "demain", "lundi", "mardi", "mercredi", "jeudi", "vendredi",
                            "samedi", "dimanche") if d in t), "aujourd'hui")
    day = "après-demain" if day == "apres demain" else day
    m = re.search(r"\b(?:a|sur|pour) ([a-z][a-z' -]+?)(?: demain| apres demain| aujourd'hui| ce| cette|$)", t)
    city = m.group(1).strip() if m and m.group(1) not in ("quelle", "combien") else ""
    try:
        return weather.weather(city, day)
    except Exception:
        return None  # l'IA prendra le relais


def _open(name):
    res = actions.open_app(name)
    return None if "introuvable" in res else res  # sinon on laisse l'IA chercher mieux


DICT = re.compile(r"^\W*(?:(?:hey|hé|he|ok|dis|et)\W+)?(?:jarvis\W+)?(?:écris|écrit|ecris|tape|dicte)(?:[- ]moi)?\s*[:,]?\s+(.+)$", re.I)


FRAGMENT = re.compile(r"^\s*(?:(?:du|des|de)\s|d['’]\w)", re.I)


def stitch(prev: str, prev_reply: str, age: float, text: str) -> str:
    """Recolle un bout de phrase (« du mont Everest ? ») à la phrase d'avant si Jarvis n'avait pas compris ou avait
    demandé une précision, il y a moins de 25 s. Sinon la phrase reste telle quelle."""
    if not prev or age > 25 or not FRAGMENT.match(text or "") or len(text.split()) > 8:
        return text
    r = (prev_reply or "").strip().lower()
    unclear = r.endswith("?") or any(k in r for k in ("pas compris", "je n'ai rien pu", "pas pu trouver", "de quoi",
                                                       "précis", "pouvez-vous répéter", "je n'ai pas saisi"))
    return f"{prev.rstrip(' ?.!…')} {text.strip()}" if unclear else text


def route(text: str):
    if JOURNAL_ANY.search(clean(text)):  # avant la dictée et la musique (« écris / mets ça dans le journal d'erreurs »)
        return _journal_cmd(text, clean(text))
    again = _repeat(clean(text))  # « encore » juste après un défilement
    if again is not None:
        return again
    try:  # « remplis le champ e-mail avec … » / « écris Dupont dans le champ nom » : AVANT la dictée
        from . import navigateur
        fill = navigateur.parse_fill(text.strip())
        if fill:
            return actions.fill_field(*fill)
    except Exception:
        import logging
        logging.getLogger("jarvis").exception("remplir un champ")
    d = DICT.match(text.strip())
    if d:  # dictée : le texte est tapé tel que dit (accents, majuscules, ponctuation)
        return actions.type_text(d.group(1).strip())
    t = clean(text)
    try:  # corrections apprises pour CETTE personne (« la c'est » -> « lance »)
        from . import comprendre
        t = comprendre.fix_dates(comprendre.apply_learned(t))
    except Exception:
        pass
    try:
        from . import macros
        steps = macros.match(t)
        if steps:
            return macros.run(steps)
    except Exception:
        pass
    try:  # répliques instantanées sans IA (« merci », « ça va ? », « t'es nul »)
        from . import repliques
        res = repliques.reply(text, config.load().get("personality", "cash"))
        if res is not None:
            return res
    except Exception:
        pass
    if not t:
        return None
    try:  # « fais une recherche approfondie sur … » : dossier avec sources (Gemini + Google, gratuit)
        from . import recherche
        q = recherche.topic(text)
        if q:
            return recherche.deep(q, config.load(), getattr(route, "announce", None))
    except Exception:
        import logging
        logging.getLogger("jarvis").exception("recherche approfondie")
    try:  # « lis mes notifications » (base de notifications de Windows, sans IA)
        from . import notifs
        res = notifs.handle(text, config.load())
        if res is not None:
            return res
    except Exception:
        import logging
        logging.getLogger("jarvis").exception("notifications")
    try:  # « préviens-moi si le prix de cette page baisse » (sans IA)
        from . import surveille
        res = surveille.handle(text)
        if res is not None:
            return res
    except Exception:
        import logging
        logging.getLogger("jarvis").exception("surveillance des prix")
    try:  # tâches répétées (« tous les soirs à 22h, éteins l'ordi ») : AVANT tout, pour ne jamais exécuter tout de suite
        from . import taches
        res = taches.handle(text, getattr(route, "confirm", None))
        if res is not None:
            return res
    except Exception:
        import logging
        logging.getLogger("jarvis").exception("tâches répétées")
    try:  # mémoire longue (« retiens que… », « oublie que… », « qu'est-ce que tu sais sur moi »)
        from . import memoire
        res = memoire.handle(text, getattr(route, "confirm", None), config.load())
        if res is not None:
            return res
    except Exception:
        import logging
        logging.getLogger("jarvis").exception("mémoire")
    try:  # listes (« ajoute du lait à la liste de courses ») et Pomodoro
        from . import listes, repliques
        res = listes.handle(t)
        if res is None:
            res = listes.pomodoro(t, getattr(route, "announce", None) or (lambda x: None))
        if res is not None:
            return res
    except Exception:
        import logging
        logging.getLogger("jarvis").exception("listes / répliques")
    try:  # mes lieux (« j'habite au 12 rue X ») et trajets (« combien de temps pour aller au travail en bus ? »)
        from . import trajet
        cfg = config.load()
        res = trajet.handle_setting(text, cfg)
        if res is None:
            res = trajet.from_text(t, cfg)
        if res is not None:
            return res
    except Exception:
        import logging
        logging.getLogger("jarvis").exception("trajet")
    if re.search(r"\b(son|volume|luminosite|lumiere)\b", t):  # « au maximum », « à fond » = 100
        t = re.sub(r"\b(au maximum|au maxi|au max|a fond|a donf|a cent pour cent)\b", "a 100", t)
    try:  # appli Discord : « rejoins la vocale 1 sur Lunaria », « démute-moi »
        from . import discord_app
        res = discord_app.handle(t)
        if res is not None:
            return res
    except Exception:
        import logging
        logging.getLogger("jarvis").exception("discord")
    res = _do(t)
    if res is not None:
        return res
    return _repair(t)


def _do(t):
    """Un ou plusieurs ordres connus, sinon None."""
    multi = _multi(t)  # « mets le volume à 100 et la luminosité à 100 » : chaque ordre est fait
    return multi if multi is not None else _rules(t)


def _sure(cand):
    """Phrase devinée : seulement un réglage connu, une appli / un jeu reconnu ou une demande qui dit « musique ». Jamais
    « mets <n'importe quoi> » : « là c'est bon, t'as vu » (discussion) lançait une musique appelée « bon t'as vu »."""
    from . import comprendre
    if re.match(r"^(clique|clic|appuie|tape|ecris|selectionne|choisis)\b", cand):
        return None  # jamais un clic ni une frappe devinés : « t'as l'heure ? » cliquait sur l'heure (audit du 28/12)
    res = _rules(cand, music=False)
    m = re.match(r"^(lance|ouvre|mets|joue|ferme|allume|rallume|relance) (.+)$", cand)
    if res is not None or not m:
        return res
    verb, rest = m.groups()
    song = SONG.match(rest)
    if song and verb in ("lance", "mets", "joue") and re.match(r"^(?:la |une |le |un )?(?:musique|chanson|titre|morceau)s? ", rest):
        return actions.play_music(song.group("q"), config.load().get("music_service", "youtube"))
    svc = re.match(r"^(?P<q>.+?) (?:sur|avec|dans) (?P<s>youtube music|youtube|spotify|deezer)$", rest)
    if svc and verb != "ferme":
        return actions.play_music(_q(svc.group("q")), SERVICES[svc.group("s")])
    names = [comprendre.name_like(re.sub(r"^(?:lance|ouvre|ferme) ", "", x)) for x in re.split(r" et (?:le |la )?", rest)]
    if len(names) > 3 or not all(names):
        return None
    out = [(_close(n) if verb == "ferme" else _open(n)) for n in names]
    return " ".join(x for x in out if x) or None


def _repair(t):
    """Rien de reconnu tel quel : la phrase est relue PAR LE SON (fautes, mots mal entendus, dyslexie), sans IA."""
    if not config.load().get("fix_mistakes", True) or len(t.split()) > 14:
        return None
    import logging
    log = logging.getLogger("jarvis")
    try:
        from . import comprendre, discord_app
        for cand in comprendre.repair(t):
            res = discord_app.handle(cand)
            if res is None:
                res = _sure(cand)
            if res is not None:
                log.info("compris malgré les fautes : « %s » -> « %s »", t if config.load().get("log_utterances") else "…", cand)
                return res
    except Exception:
        log.exception("phrase avec des fautes")
    return None


def _rules(t, music=True):
    """Première règle qui répond. music=False : sans la règle générale « mets / lance <n'importe quoi> » (musique) ni les
    règles qui suivent (ouvrir une appli ou un fichier de ce nom)."""
    for pat, fn in RULES:
        if not music and isinstance(pat, str) and pat.startswith("^(?P<verb>mets|joue"):
            return None
        m = re.search(pat, t)
        if m:
            try:
                res = fn(m)
            except Exception:
                import logging
                logging.getLogger("jarvis").exception("règle du routeur")
                res = None
            if res is not None:
                return res
    return None


MULTI_VERBS = ("mets", "met", "regle", "monte", "baisse", "passe", "augmente", "diminue", "ouvre", "lance", "ferme",
               "coupe", "remets")


def _multi(t):
    """Plusieurs ordres dans une phrase (journal de Tomas du 19/12 : « volume à 100 et luminosité à 100 », seul le
    volume était fait). Découpé seulement si CHAQUE morceau est un ordre connu ; « la luminosité » reprend le verbe
    du 1er morceau, « … aussi » reprend sa valeur. Sinon : phrase traitée en entier comme avant."""
    sep = re.search(r",? (?:et puis|et ensuite|puis|ensuite|et) ", t)
    if not sep:
        return None
    for pat, fn in RULES:  # une règle faite pour la phrase entière (« ouvre YouTube et mets PNL ») passe d'abord,
        m = re.search(pat, t)  # sauf la musique générale « mets … » (« mets le son au max et la luminosité… »)
        if m:
            if m.start() <= sep.start() and m.end() >= sep.end() and not pat.startswith("^(?P<verb>mets|joue"):
                return None
            break
    parts = [p.strip() for p in re.split(r",? (?:et puis|et ensuite|puis|ensuite|et) ", t) if p.strip()]
    if len(parts) < 2 or len(parts) > 4:
        return None
    verb = parts[0].split()[0]
    value = re.search(r"\b(a|au|sur) \d{1,3}\b", parts[0])
    fixed = [parts[0]]
    for p in parts[1:]:
        if verb in MULTI_VERBS and re.match(r"(?:(?:la|le|les|du|de la|des|mon|ma|mes) |l')", p):
            p = f"{verb} {p}"
        elif verb in ("ouvre", "lance", "ferme", "demarre") and p.split()[0] not in MULTI_VERBS and _app_like(p):
            p = f"{verb} {p}"  # « lance Discord et Roblox » (journal du 28/12 : cherché comme UNE musique)
        if re.search(r"\b(aussi|pareil|egalement)$", p) and value and not re.search(r"\d", p):
            p = re.sub(r"\s*\b(aussi|pareil|egalement)$", "", p) + " " + value.group(0)
        fixed.append(p)
    found = []
    for p in fixed:
        hit = next(((pat, fn) for pat, fn in RULES if re.search(pat, p)), None)
        if not hit:
            return None
        found.append(p)
    out = [_rules(p) for p in found]
    if any(r is None for r in out):
        return " ".join(r for r in out if r) or None
    return " ".join(out)


def looks_like_command(text: str) -> bool:
    """Vrai si la phrase ressemble à une commande connue (sans rien exécuter)."""
    t = clean(text)
    from . import trajet, repliques, listes
    if repliques.reply(text):
        return True
    if not t:
        return False
    if listes.handle_dry(t):
        return True
    from . import taches
    from . import memoire
    return (bool(taches.looks_like_task(text)) or memoire.looks_like(text) or trajet.looks_like_setting(text)
            or trajet.parse(t) is not None) or any(re.search(pat, t) for pat, _ in RULES)
