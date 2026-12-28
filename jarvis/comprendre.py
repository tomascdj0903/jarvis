"""Comprendre malgré les fautes, à l'oral comme à l'écrit (demande de Tomas pour Nico, dyslexique, 28/12/2026).

Quand aucune règle ne reconnaît la phrase telle quelle, on la relit PAR LE SON, sans IA :
1. les corrections apprises sur ce PC (« la c'est » -> « lance », `corrections.json`, voir entrainement.py) ;
2. chaque mot inconnu est rapproché d'un mot du vocabulaire des commandes, d'une appli, d'un jeu ou d'un service
   (« lence spotifaille » -> « lance spotify », « met plu for » -> « mets plus fort ») ;
3. la phrase entière est comparée à des commandes connues (« kel tan fait til demin » -> « quel temps fait il demain »).
Le résultat ne sert que s'il correspond à une vraie commande. Sinon l'IA lit la phrase (consigne dans brain._system).
Les actions sensibles gardent leur confirmation."""
import functools
import json
import logging
import re

from . import config
from .sons import phon, words

log = logging.getLogger("jarvis")
FILE = config.APP_DIR / "corrections.json"

VERBS = ("lance", "ouvre", "ferme", "mets", "joue", "ecoute", "monte", "baisse", "cherche", "regarde", "lis", "rejoins",
         "clique", "eteins", "redemarre", "rappelle", "coupe", "arrete", "passe", "change", "quitte", "affiche", "montre",
         "tape", "ecris", "envoie", "marque", "annule", "traduis", "remplis", "active", "desactive", "verrouille", "augmente",
         "diminue", "reprends", "remets", "allume", "rallume", "relance", "descends", "remonte", "dis", "va", "prends", "retiens",
         "oublie", "ajoute", "supprime", "range", "vide", "calcule", "resume", "demute", "mute")
NOUNS = ("musique", "chanson", "volume", "son", "luminosite", "minuteur", "rappel", "rappels", "page", "jeu", "application",
         "appli", "fenetre", "onglet", "ordinateur", "ordi", "ecran", "meteo", "temps", "temperature", "devoirs", "agenda", "mail",
         "mails", "capture", "batterie", "pause", "suivante", "suivant", "precedente", "precedent", "vocal", "serveur", "micro",
         "telephone", "dossier", "fichier", "photo", "video", "bureau", "telechargements", "corbeille", "heure", "demain",
         "aujourd'hui", "maintenant", "minutes", "secondes", "plus", "moins", "fort", "gauche", "droite", "quel", "quelle", "est",
         "fait", "combien", "comment", "pourquoi", "bibliotheque", "titre", "album", "playlist", "notifications", "presse", "papiers",
         "luminosite", "clair", "sombre", "parametres", "reglages", "internet", "site", "cours", "samedi", "dimanche", "lundi", "mardi",
         "mercredi", "jeudi", "vendredi", "pluie", "froid", "chaud", "note", "notes", "liste", "courses", "minute", "pc", "wifi")
SMALL = set("le la les l un une des du de d a au aux et ou en sur dans avec pour par moi toi se s c ce cet cette ces mon ma mes "
            "ton ta tes son sa ses que qu qui quoi il elle je j tu t on nous vous me m te est ai as y ne n pas plus non oui bien "
            "tout tous toute s'il plait stp svp merci va si mais donc puis apres avant ici la-bas".split())
SERVICES = ("spotify", "youtube", "youtube music", "deezer", "discord", "steam", "netflix", "chrome", "google", "twitch", "tiktok",
            "instagram", "whatsapp", "disney", "prime video", "roblox", "word", "excel", "powerpoint", "pronote")
# débuts de phrase qui SONNENT comme un ordre mais s'écrivent avec de vrais mots (vus dans les journaux ou très courants)
STARTS = [(r"^(?:la|las|l'as) (?:c'est|ses|s'est|ce|se|s)\b", "lance"), (r"^(?:lens|lense|lences?|lanse|l'anse|l'ance|lans|lente|lancer?z?)\b", "lance"),
          (r"^(?:mais|mai|mes|m'est|mee?t?|mait|mettez?|metre|maitre|maits)\b(?! (?:quoi|non|si|pas|je|tu|il|c'est))", "mets"),
          (r"^(?:ouf|ouvres?|houvre|ouvr|ouvert|ouvrez|ouvrre|oeuvre|ouvre le)\b", "ouvre"), (r"^(?:firme|fermes|ferment|ferm|fermer?z?)\b", "ferme"),
          (r"^(?:joues|jou|joux|jouer?z?)\b", "joue"), (r"^(?:et tain|et teint?s?|etaint?s?|etins?|eteind[sr]?|eteint|eteignez)\b", "eteins"),
          (r"^(?:monter?z?|montes|mont|mon te)\b", "monte"), (r"^(?:besses?|bai?ces?|baisser?z?|bes|base)\b", "baisse"),
          (r"^(?:skip|skiff|skype|squip|ski)\b(?: de| la)? ?(?=musique|son|titre|$|chanson)", "change de "), (r"^(?:ek+oute|et coute|ecouter?z?)\b", "ecoute")]


# ---------- corrections apprises ----------
def corrections() -> dict:
    try:
        d = json.loads(FILE.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def learn(heard: str, meant: str) -> bool:
    """Retient que « heard » (ce que la machine comprend) veut dire « meant » pour cette personne."""
    from .router import _norm
    h, m = " ".join(_norm(heard).split()), " ".join(_norm(meant).split())
    if not h or not m or h == m or len(h) < 3 or h in SMALL or h in VERBS or h in NOUNS:
        return False
    d = corrections()
    d[h] = m
    config.write_json(FILE, dict(list(d.items())[-300:]))
    return True


def apply_learned(t: str) -> str:
    for h, m in sorted(corrections().items(), key=lambda kv: -len(kv[0])):
        t = re.sub(rf"(?<![\w']){re.escape(h)}(?![\w'])", m, t)
    return t


DAYS = ("demain", "aujourd'hui", "maintenant", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche", "semaine",
        "matin", "minutes", "secondes", "heures")


def fix_dates(t: str) -> str:
    """« quel temps fait il demin » : sans ça, la règle répond pour AUJOURD'HUI. Seulement une faute d'écart."""
    def one(m):
        w = m.group(0)
        if len(w) < 5 or w in DAYS or w in ("mardis", "matins", "minute", "seconde", "heure", "samedis", "lundis", "jeudis", "martin",
                                            "marin", "satin", "domaine", "demaine"):
            return w
        return next((d for d in DAYS if d[0] == w[0] and _dist(w, d) <= 1), w)
    return re.sub(r"[a-z']+", one, t)


# ---------- rapprochement par le son ----------
def _dist(a, b):
    """Nombre de fautes entre deux mots ; deux lettres inversées (« setam » / « steam ») ne comptent que pour une."""
    p2, prev = None, list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                v = min(v, p2[j - 2] + 1)
            cur.append(v)
        p2, prev = prev, cur
    return prev[-1]


@functools.lru_cache(maxsize=4096)
def _near(w: str, vocab: tuple) -> str | None:
    """Le mot du vocabulaire qui se prononce pareil, ou à une ou deux lettres près. None si rien d'assez proche."""
    if w in vocab or w in SMALL or w.isdigit() or len(w) < 3:
        return None
    pw, best, best_d = phon(w), None, 9.0
    for v in vocab:
        pv = phon(v)
        d = 0.0 if pw == pv else float(min(_dist(w, v), _dist(pw, pv) + 0.5))
        n = min(len(w), len(v))
        lim = 0 if n < 4 else 1.5 if n < 7 else 2.5
        if d <= lim and (w[0] == v[0] or pw[:1] == pv[:1]) and d < best_d:
            best, best_d = v, d
    return best


def _catalog() -> tuple:
    """Noms des applis et jeux installés + services connus."""
    try:
        from . import actions
        names = [k for k in list(getattr(actions, "_APPS", {}) or {}) if len(k) <= 30]
    except Exception:
        names = []
    return tuple(dict.fromkeys(list(SERVICES) + names))


def name_like(raw: str, minimum=0.84):
    """« spotifaille », « call of dutie », « disqorde » -> le vrai nom installé (ou service connu), sinon None."""
    from . import jeux, sons
    raw = raw.strip()
    if len(raw) < 3:
        return None
    cat = _catalog()
    if raw in cat:
        return raw
    if jeux.norm(raw) in jeux.SHORT or jeux.is_known(raw):
        return jeux.match(raw, cat) or raw
    known = {jeux.norm(k): k for k in list(jeux.KNOWN) + list(cat)}
    r = jeux.norm(raw)
    if len(r) >= 4:  # à une lettre près (deux pour un long nom) : « setam », « rbolox », « discrod »
        d, k = min(((_dist(r, k), k) for k in known if abs(len(k) - len(r)) <= 2), default=(9, ""))
        if k and len(k) >= 5 and d <= (1 if len(k) < 8 else 2):
            return known[k]
    key, s = sons.closest(raw, cat, minimum)
    if key:
        return key
    key, s = sons.closest(raw, list(known), minimum)
    return known[key] if key else None


CONTROL = ("volume", "son", "luminosite", "musique", "chanson", "pause", "minuteur", "rappel", "fort", "moins", "plus", "suivante", "suivant",
           "precedente", "precedent", "economie", "ecran")


def control(t: str):
    """« mets le volum à 50 », « mets paus », « met en pose », « mets plu for » : phrase corrigée si un mot INCONNU est à une
    faute d'un mot de réglage, sinon None. (Une vraie musique « mets Paul Kalkbrenner » n'est pas touchée.)"""
    ws, changed = t.split(), False
    if len(ws) > 7:
        return None
    for i, w in enumerate(ws[1:], 1):
        if w in CONTROL or w in SMALL:
            if w == "for":
                ws[i], changed = "fort", True
            continue
        v = {"plu": "plus", "for": "fort", "fore": "fort", "moin": "moins", "pose": "pause", "plusfort": "plus fort",
             "plufort": "plus fort", "moinsfort": "moins fort", "moinfort": "moins fort"}.get(w)
        if not v and ws[i - 1] in ("plus", "moins") and w[0] == "f" and _dist(w, "fort") <= 2:
            v = "fort"
        if not v:  # mot collé au suivant : « volumea 50 »
            v = next((f"{c} {w[len(c):]}" for c in ("volume", "luminosite", "musique") if w.startswith(c) and (w[len(c):] in ("a", "au", "sur")
                      or c == "musique" and len(w) > len(c) + 2)), None)
        if not v and len(w) >= 4:
            v = _near(w, CONTROL)
        if v:
            ws[i], changed = v, True
    return " ".join(ws) if changed else None


@functools.lru_cache(maxsize=1)
def _phrases() -> tuple:
    """Commandes complètes connues (exemples de « Ce que je sais faire ») + les plus courantes, avec leur son."""
    base = ["quel temps fait il demain", "quel temps fait il", "quelle heure est il", "quelle heure il est", "mets pause", "musique suivante",
            "musique precedente", "change de musique", "monte le son", "baisse le son", "coupe le son", "mets plus fort",
            "mets moins fort", "plus fort", "moins fort", "eteins l'ordinateur", "eteins l'ordi", "eteins le pc", "redemarre le pc",
            "fais une capture d'ecran", "quels sont mes devoirs", "qu'est ce que j'ai demain", "c'est quoi mes devoirs",
            "lis mes notifications", "ferme la fenetre", "ferme l'onglet", "a quelle heure je commence demain",
            "a quelle heure je finis demain", "quand est mon prochain cours", "qu'est ce que tu sais faire", "verrouille le pc",
            "mets la musique", "reprends la musique", "arrete la musique", "mute moi", "demute moi", "quitte le vocal",
            "est ce que j'ai des mails", "annule l'arret", "tais toi", "va te coucher"]
    return tuple((p, phon("".join(words(p)))) for p in base)


def whole(t: str):
    """La phrase ENTIÈRE sonne comme une commande connue. (phrase, ressemblance) ou None."""
    import difflib
    k = phon("".join(words(t)))
    if len(k) < 5:
        return None
    best = max(((difflib.SequenceMatcher(None, k, pk).ratio(), p) for p, pk in _phrases()), default=(0, ""))
    return (best[1], best[0]) if best[0] >= 0.84 else None


def repair(t: str) -> list:
    """Phrases corrigées à essayer, de la plus sûre à la moins sûre (t : phrase déjà nettoyée par router.clean)."""
    out = []

    def add(x):
        x = re.sub(r"\s+", " ", x).strip()
        if x and x != t and x not in out:
            out.append(x)
    base = apply_learned(t)
    add(base)
    start = base
    for rx, v in STARTS:
        n = re.sub(rx, v, start, count=1)
        if n != start:
            start = n
            break
    ws = start.split()
    if ws:
        # « lancespotify », « ouvrediscord » : le verbe collé au reste
        v = next((v for v in VERBS if len(v) >= 4 and ws[0].startswith(v) and len(ws[0]) > len(v) + 2), None)
        if v and ws[0] not in NOUNS and ws[0] not in ("musique",):
            ws = [v, ws[0][len(v):]] + ws[1:]
        first = ws[0] if ws[0] in VERBS else (_near(ws[0], VERBS) or ws[0])
        if first in VERBS and len(ws) > 1:
            rest = " ".join(ws[1:])
            name = name_like(re.sub(r"^(?:moi )?(?:(?:le|la|les|l'|un|une|mon|ma) ?)?(?:jeu|jeux|appli\w*|app|site)? ?", "", rest) or rest) \
                if first in ("lance", "ouvre", "ferme", "allume", "rallume", "relance", "quitte", "eteins", "arrete") else None
            if name:
                add(f"{first} {name}")
            m = re.match(r"^(.+?) (sur|avec|dans) (.+)$", rest)  # « mets béné sur spotifaille »
            if m:
                svc = name_like(m.group(3))
                if svc:
                    add(f"{first} {m.group(1)} {m.group(2)} {svc}")
        vocab = tuple(VERBS + NOUNS + SERVICES)
        fixed = [first] + [w if w in vocab else (_near(w, vocab) or w) for w in ws[1:]]
        hit = whole(" ".join(ws))
        if hit and hit[1] >= 0.93:
            add(hit[0])
        add(" ".join(fixed))
        add(" ".join([first] + ws[1:]))
        if hit:
            add(hit[0])
        hit = whole(" ".join(fixed))
        if hit:
            add(hit[0])
    return out
