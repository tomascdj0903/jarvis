"""Sons proches : « plusieurs hypothèses, le réel tranche », pour tous les domaines (applis, clics, fichiers, musique).

Une transcription peut déformer un nom (« dis corde » pour Discord, « spoti faille » pour Spotify). Ici :
- `phon` donne une clé de PRONONCIATION approximative (français), accents, lettres muettes et doubles ignorés ;
- `sounds_like` compare deux textes par leur prononciation (0 à 1) ;
- `closest` cherche, dans une liste de VRAIS noms (applis installées, éléments à l'écran, fichiers), celui qui sonne
  pareil ;
- `verified` demande à l'IA quelques noms possibles (une petite requête sans outil) et ne garde que ceux qui
  EXISTENT dans la liste réelle. L'IA propose, le PC tranche : rien n'est inventé.
"""
import difflib
import functools
import logging
import re
import unicodedata

log = logging.getLogger("jarvis")

# fn(entendu, domaine) -> liste de noms possibles ; branché par brain.Brain (None = pas d'IA, ex. dans les tests)
HYPOTHESES = {"fn": None}


def words(text: str) -> list:
    low = "".join(c for c in unicodedata.normalize("NFD", str(text or "").lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", low).split()


_RULES = [  # dans l'ordre : groupes de lettres -> son (« S » = le son « ch », protégé des règles du « c »)
    (r"ph", "f"), (r"ch(?=[rl])", "k"), (r"sch|sh|ch", "S"), (r"qu?", "k"), (r"ck", "k"), (r"c(?=[eiy])", "s"), (r"c", "k"),
    (r"g(?=[eiy])", "j"), (r"gu(?=[eiy])", "g"), (r"y", "i"), (r"w", "v"), (r"z", "s"), (r"x", "ks"),
    (r"h", ""), (r"([a-z])\1+", r"\1"), (r"eau|au", "o"), (r"oo|ou", "u"), (r"ai|ei|ay", "e"), (r"oi", "va"),
    (r"(?:a|e)(?:n|m)(?![aeiou])", "an"), (r"o(?:n|m)(?![aeiou])", "on"), (r"(?:ai|ei|i|u)(?:n|m)(?![aeiou])", "in"),
    (r"ee|ea", "i"),
]


@functools.lru_cache(maxsize=8192)
def phon(word: str) -> str:
    """Clé de prononciation d'UN mot : « Discord » ~ « dis corde », « Spotify » ~ « spoti faille »."""
    w = "".join(words(word))
    if not w or w.isdigit():
        return w
    for a, b in _RULES:
        w = re.sub(a, b, w)
    if len(w) > 3:
        w = re.sub(r"(?:e|es|s|t|d|x|ent)$", "", w)  # lettres finales muettes
    return w


def key(text: str) -> str:
    """Clé de prononciation d'un texte entier (mots collés : « dis corde » = « discord »)."""
    return phon("".join(words(text)))


def sounds_like(a: str, b: str) -> float:
    """Ressemblance de prononciation de deux textes (0 à 1)."""
    ka, kb = key(a), key(b)
    if not ka or not kb:
        return 0.0
    if ka == kb:
        return 1.0
    return difflib.SequenceMatcher(None, ka, kb).ratio()


def same_word(a: str, b: str) -> bool:
    """Deux mots qui se prononcent pareil (« stache » ≠ « stage », « fotos » = « photos »)."""
    pa, pb = phon(a), phon(b)
    return len(pa) >= 3 and pa == pb


def closest(heard: str, names, minimum: float = 0.8):
    """Le vrai nom (parmi `names`) qui sonne le plus comme `heard` : (nom, score) ou (None, 0.0).
    Un nom bien plus court ou plus long ne passe pas (« note » ne devient pas « OneNote »)."""
    best, best_s = None, 0.0
    kh = key(heard)
    if len(kh) < 3:
        return None, 0.0
    for name in names or ():
        kn = key(name)
        if not kn or abs(len(kn) - len(kh)) > max(2, len(kh) // 3):
            continue
        s = sounds_like(heard, name)
        if s > best_s:
            best, best_s = name, s
    return (best, best_s) if best is not None and best_s >= minimum else (None, 0.0)


def verified(heard: str, domain: str, check, propose=None, limit: int = 4):
    """Demande à l'IA ce que la personne a pu vraiment dire, puis garde la 1re hypothèse que `check` confirme.
    `check(hypothèse)` renvoie la vraie chose trouvée (ou None). Renvoie (hypothèse, trouvé) ou (None, None)."""
    propose = propose or HYPOTHESES["fn"]
    if not propose or not heard or not heard.strip():
        return None, None
    try:
        hyps = [h.strip() for h in propose(heard, domain) if h and str(h).strip()][:limit]
    except Exception as e:
        log.warning("hypothèses (%s) : %s", domain, e)
        return None, None
    for h in dict.fromkeys(hyps):
        if h.lower() == heard.lower().strip():
            continue
        try:
            found = check(h)
        except Exception as e:
            log.warning("hypothèse « %s » (%s) : %s", h, domain, e)
            continue
        if found:
            log.info("hypothèse retenue (%s) : « %s » -> « %s »", domain, heard, h)
            return h, found
    log.info("hypothèses (%s) pour « %s » : %s, aucune confirmée", domain, heard, hyps)
    return None, None
