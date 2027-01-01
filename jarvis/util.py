"""Petites fonctions pures (testables sans interface)."""
import re

YES = ("oui", "ouais", "confirme", "vas-y", "vas y", "ok", "okay", "d'accord", "affirmatif", "yes", "go", "valide",
       "ouai", "ouaip", "oué", "wé", "ouè", "ouii", "wi", "vasy", "vazy", "yep", "yes", "carrément", "exactement", "bien sûr", "fais-le",
       "fait-le", "je confirme", "c'est ça", "c'est bon")
NO = ("non", "pas", "annule", "arrête", "arrete", "stop", "surtout pas", "jamais", "no")


# Mots permis autour du « oui » : politesse, hésitation, ou l'ordre répété (« oui éteins-le », « oui ferme l'ordi »)
AROUND = set("""jarvis hey s'il s'il te vous plaît plait stp svp merci bien sûr sur euh bah ben bon allez alors je j' tu peux le la les
 l' moi toi l'ordi l'ordinateur ordi pc mon ton éteins eteins éteint éteindre ferme fermer lance ouvre redémarre redemarre supprime efface
 déplace range réserve reserve envoie programme annule-le mets veille en fais fait faire maintenant tout de suite oui""".split())


def is_yes(ans: str) -> bool:
    """Oui franc et court, et RIEN d'autre ; toute négation l'emporte (« non pas ok » = non).
    Avant le 28/12/2026, n'importe quelle phrase de 6 mots passait pour un oui (« bonjour » éteignait le PC)."""
    import re
    text = " ".join(re.findall(r"[a-zà-ÿ'-]+", str(ans or "").lower()))
    words = text.split()
    if not words or len(words) > 8 or any(w in NO for w in words):
        return False
    rest, said = f" {text} ", False
    for y in sorted(YES, key=len, reverse=True):
        if f" {y} " in rest:
            said, rest = True, rest.replace(f" {y} ", "  ").replace("  ", " ")
            rest = f" {rest.strip()} "
    left = [p for w in rest.split() for p in w.split("-") if p]
    return said and all(w in AROUND or w in YES for w in left)


ORDERS = {"ferm": "ferme fermer fermes fermez", "lanc": "lance lancer lances lancez", "ouvr": "ouvre ouvrir ouvres ouvrez",
          "déplac": "déplace déplacer deplace", "rang": "range ranger ranges", "réserv": "réserve réserver reserve"}


# ce qui ne se rattrape pas : là, « oui oui » (télé), « allez go » ou « d'accord merci » (dits à quelqu'un d'autre) ne suffisent pas
GRAVE = re.compile(r"(?i)\b(?:j'éteins|je redémarre|éteindre|redémarrer|en veille|j'efface|je supprime|je vide|j'oublie|supprimer|effacer|vider)\b")


def _clear_yes(ans: str) -> bool:
    """Un seul oui, clair : « oui », « oui Jarvis », « oui vas-y », « je confirme », « oui éteins l'ordi »."""
    ws = re.findall(r"[a-zà-ÿ']+", ans.lower())
    return len(ws) == len(set(ws)) and not {"merci", "allez", "go", "yes", "bien", "sûr", "bon"} & set(ws)


def confirms(question: str, ans: str) -> bool:
    """Oui à CETTE question : « oui », « Aïe Jarvis, je confirme » (« Hey Jarvis » mal transcrit), ou l'ordre répété (« ferme » à « Je
    dois fermer Discord. Vous confirmez ? », Nico 30/12). Jamais l'ordre répété pour ce qui est grave (éteindre, supprimer, effacer)."""
    import re
    ans = strip_wake_word(str(ans or "")).strip()
    if is_yes(ans):
        return not GRAVE.search(str(question)) or _clear_yes(ans)
    words = re.findall(r"[a-zà-ÿ]+", ans.lower())
    said = next((v.split() for k, v in ORDERS.items() if re.search(rf"\b{k}", str(question).lower())), [])
    return bool(said) and 1 <= len(words) <= 4 and any(w in said for w in words) and all(w in said or w in AROUND for w in words)


def is_no(ans: str) -> bool:
    """Un vrai « non » (à distinguer d'une réponse vide ou mal entendue : là, on redemande)."""
    import re
    return any(w in NO or w in ("nan", "nope", "laisse", "nn") for w in re.findall(r"[a-zà-ÿ'-]+", str(ans or "").lower()))


WAKE_FORMS = ("jarvis", "jervis", "jarvi", "jarvice", "djarvis", "charvis", "jarviz", "jervice", "harvis", "garvis")


def _dist(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


_WAKE = {"core": "", "words": []}  # mot de réveil personnalisé (Réglages), sans accents


def _plain(t: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFD", t.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def set_wake(name: str):
    """Mot de réveil choisi : « Jarvis » reste toujours compris, le nom personnalisé en plus."""
    from . import wake
    core = wake.core_word(name or "")
    _WAKE["core"] = "" if core in ("jarvis", "") else core
    _WAKE["words"] = [w for w in wake.norm(name or "").split()] if _WAKE["core"] else []


def wake_regex() -> str:
    """Regex du nom personnalisé en tête de phrase (texte déjà sans accents), « » s'il n'y en a pas."""
    import re
    if not _WAKE["core"]:
        return ""
    name = r"\W+".join(re.escape(w) for w in _WAKE["words"] if w not in ("hey", "ok", "okay"))
    return rf"^\W*((hey|he|eh|et|ok|oke|okay|dis|salut)\W+)?{name}\w?\b\W*"


def has_wake_word(text: str) -> bool:
    """Le mot « Jarvis » (ou le nom choisi, ou une transcription approchante) dans les premiers mots."""
    import re
    words = re.findall(r"[a-zà-ÿ]+", text.lower())[:6]
    if _service().match(text):
        return True
    if any(w in WAKE_FORMS or (len(w) >= 5 and _dist(w, "jarvis") <= 2) for w in words):
        return True
    core = _WAKE["core"]
    return bool(core) and any(_dist(_plain(w), core) <= (2 if len(core) >= 6 else 1 if len(core) >= 4 else 0)
                              for w in words)


def strip_wake_word(text: str) -> str:
    return _strip_wake(text) or text


def speaks_to_me(text: str) -> bool:
    """La phrase ressemble à une demande (un ordre ou une question), pas à un bout de discussion. Sert quand le réveil est
    incertain : Nico, 29/12, « Pas de témoins, bah c'est témoins » (dit à ses amis) recevait une réponse."""
    from .comprendre import VERBS, _near
    ws = _plain(text).replace("'", " ").split()
    if len(ws) < 2:
        return False
    first = [w for w in ws[:6] if w not in ("euh", "bah", "alors", "bon", "hey", "et", "s", "il", "te", "plait", "ok", "oui", "allez")][:3]
    ask = ("quel", "quelle", "quels", "quelles", "quand", "comment", "combien", "pourquoi", "ou", "qui", "que", "qu", "quoi", "est", "peux", "peut", "pourrais",
           "veux", "voudrais", "aimerais", "envie", "besoin", "faut", "donne", "trouve", "raconte", "explique", "aide", "fais", "dis", "skip")
    return any(w in VERBS or _near(w, VERBS) for w in first[:2]) or any(w in ask for w in first)


def after_wake(text: str) -> str:
    """Réveil sûr : les 3 s gardées avant le réveil peuvent contenir la fin d'une discussion (« On mange à midi. Hey Jarvis,
    lance Spotify ») -> on ne garde que ce qui suit le premier « Jarvis »."""
    import re
    m = re.search(r"(?:\b(?:hey|hé|he|eh|et|ok|okay|dis|salut|a|à)\W+)?\b(?:d?jarvis|jervis|jarvi|javis|jarvice|jarviz)\b\W*", text or "", re.I)
    if not m or len(text[:m.start()].split()) > 12:
        return text
    return "Jarvis, " + text[m.end():] if text[m.end():].strip() else "Hey Jarvis"


def only_wake_word(text: str) -> bool:
    """La phrase n'est QUE le mot de réveil (« Et Jarvis. », « Hey Jarvis ? ») : rien à demander à l'IA."""
    import re
    return bool(re.sub(r"\W", "", text or "")) and not re.sub(r"\W", "", _strip_wake(text))


def _service():
    """« service » à la place de « Jarvis » : après « hey », avant une virgule ou un ordre. « Service client de la FNAC » n'est pas un appel."""
    import re
    from .comprendre import VERBS
    return re.compile(r"^\W*(?:(?:hey|hé|he|ok|okay|dis|salut)\W+(?:service|jervice)\b\W*|(?:service|jervice)(?:\s*[,.!?:]+\s*|\s*$|\s+(?=(?:" +
                      "|".join(VERBS) + r")\b)))", re.I)


def _strip_wake(text: str) -> str:
    import re
    t = re.sub(r"^\W*(?:(?:aïe|aie|aille|allez|hey|hé|eh|bon|ah|oh)\W+)*((hey|hé|he|eh|et|ok|okay|dis|salut|j['’]ai|j['’]|ai|chez|e|a|à|ah|oh)\W*)?\w*(jarvis|jervis|jarvi|javis)\w*\W*", "", text,
               flags=re.I).strip()
    if t == text.strip():  # « Hey service, … » / « Service, ouvre… » : Whisper écrit parfois ça pour « Jarvis »
        t = _service().sub("", t).strip()
    if t == text.strip() and _WAKE["core"]:
        # le nom choisi, accents ignorés : on enlève autant de mots que le nom en compte (avec « hey » / « ok »)
        words = text.split()
        core = _WAKE["core"]
        for k in range(1, min(len(_WAKE["words"]) + 1, len(words)) + 1):
            last = re.sub(r"\W+", "", _plain(words[k - 1]))
            if _dist(last, core) <= (2 if len(core) >= 6 else 1 if len(core) >= 4 else 0):
                t = " ".join(words[k:]).strip()
                break
    return t


def _privacy(text: str, cfg) -> str:
    """Journal : phrases masquées par défaut (RGPD)."""
    return text if cfg.get("log_utterances") else f"<{len(text)} caractères>"


def session_locked() -> bool:
    import ctypes
    u = ctypes.windll.user32
    h = u.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
    if not h:
        return True
    ok = u.SwitchDesktop(h)
    u.CloseDesktop(h)
    return not ok




def speakable(text: str) -> str:
    """Texte à lire à voix haute : sans ponctuation « parlée » ni chemins/liens complets."""
    import re
    t = str(text)
    # lien -> nom du site (« youtube »), chemin Windows -> nom du fichier sans extension
    t = re.sub(r"https?://(?:www\.|m\.)?([\w-]+)(?:\.[\w-]+)*\S*?(?=[.,;!?]?(?:\s|$))", lambda m: m.group(1), t)
    t = re.sub(r"\b[A-Za-z]:\\(?:[^\\\n]*\\)*([^\\\n.]+?)(?:\.\w{1,5})?(?=[\s.,;!?]|$)", lambda m: m.group(1), t)
    t = re.sub(r"(?<=\w)[\u2010\u2011\u2012](?=\w)", "-", t)      # puis‑je -> puis-je
    t = re.sub(r"\s[\u2013\u2014-]{1,2}\s", ", ", t)                 # tirets de phrase -> pause
    t = t.replace("…", ".").replace("...", ".").replace("°C", " degrés").replace("°", " degrés")
    n = r"(?<=[\w)²³%€])\s*{}\s*(?=[-−(]?[\w(])"  # « 5 < 7 », « 2 × 3 = 6 » : dits, au lieu d'être effacés
    for sign, word in (("<=|≤", "inférieur ou égal à"), (">=|≥", "supérieur ou égal à"), ("!=|≠", "différent de"), ("<", "inférieur à"), (">", "supérieur à"),
                       ("={1,3}|≈", "égale"), ("[×✕]", "fois"), ("÷", "divisé par")):
        t = re.sub(n.replace("{}", f"(?:{sign})") if sign not in ("<", ">") else r"(?<=[\w)²³%€])\s+" + sign + r"\s+(?=[-−(]?[\w(])", f" {word} ", t)
    t = re.sub(r"[«»\"“”„*#_`~|\\\[\]{}<>^=]", " ", t)
    t = re.sub(r"\s*[()]\s*", ", ", t)
    t = re.sub(r"(?<=[a-zà-ÿ])/(?=[a-zà-ÿ])", " ou ", t)
    t = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", t)  # émojis
    t = re.sub(r"([.!?])(?=[A-ZÀ-Ý])", r"\1 ", t)                        # « Maître.Comment »
    t = re.sub(r"\s+([,.])", r"\1", t)
    t = re.sub(r"([,;:])\1+|,\s*([.!?])", lambda m: m.group(1) or m.group(2), t)
    t = re.sub(r"^[\s,;:]+", "", re.sub(r"\s{2,}", " ", t))
    return t.strip()


def split_for_speech(text: str, short=140, first_min=25, size=220) -> list:
    """Découpe une longue réponse en morceaux à dire l'un après l'autre : la 1re phrase part tout de suite
    pendant que la suite se prépare. Une réponse courte reste d'un seul bloc (pas d'attente en plus)."""
    import re
    t = re.sub(r"\s+", " ", str(text)).strip()
    if len(t) <= short:
        return [t] if t else []
    parts = [p for p in re.split(r"(?<=[.!?;:])\s+(?=\S)", t) if p]
    chunks, cur = [], ""
    for p in parts:
        limit = first_min if not chunks else size
        if cur and len(cur) >= limit or cur and len(cur) + len(p) + 1 > size:
            chunks.append(cur)
            cur = p
        else:
            cur = f"{cur} {p}".strip()
    if cur:
        chunks.append(cur)
    return chunks


# ---------- tutoiement (réglage « address ») ----------
# Les phrases toutes faites de Jarvis sont écrites au « vous » ; avec « Tutoiement », elles passent au « tu ».
# L'IA, elle, reçoit la consigne directement (brain._system).
_TU_VERBS = [  # (forme « vous », forme « tu »), essayées avant la règle générale « vous …ez » -> « tu …es »
    ("avez-vous", "as-tu"), ("êtes-vous", "es-tu"), ("savez-vous", "sais-tu"), ("voyez-vous", "vois-tu"),
    ("faites-vous", "fais-tu"), ("voulez-vous", "veux-tu"), ("pouvez-vous", "peux-tu"), ("souhaitez-vous", "souhaites-tu"),
    ("vous avez", "tu as"), ("vous n'avez", "tu n'as"), ("vous êtes", "tu es"), ("vous n'êtes", "tu n'es"),
    ("vous pouvez", "tu peux"), ("vous voulez", "tu veux"), ("vous devez", "tu dois"), ("vous allez", "tu vas"),
    ("vous faites", "tu fais"), ("vous dites", "tu dis"), ("vous venez", "tu viens"), ("vous voyez", "tu vois"),
    ("vous savez", "tu sais"), ("vous prenez", "tu prends"), ("vous mettez", "tu mets"), ("vous recevez", "tu reçois"),
    ("vous ne pouvez", "tu ne peux"), ("vous ne voulez", "tu ne veux"),
]
_TU_IMPERATIVE = {
    "dites": "dis", "redites": "redis", "cliquez": "clique", "appuyez": "appuie", "vérifiez": "vérifie",
    "réessayez": "réessaie", "essayez": "essaie", "cochez": "coche", "décochez": "décoche", "ouvrez": "ouvre",
    "corrigez": "corrige", "attendez": "attends", "installez": "installe", "choisissez": "choisis",
    "patientez": "patiente", "relancez": "relance", "ajoutez": "ajoute", "branchez": "branche", "indiquez": "indique",
    "précisez": "précise", "répétez": "répète", "allez": "va", "parlez": "parle", "regardez": "regarde",
    "collez": "colle", "copiez": "copie", "tapez": "tape", "écrivez": "écris", "donnez": "donne", "lancez": "lance",
    "activez": "active", "autorisez": "autorise", "renseignez": "renseigne", "remplissez": "remplis",
    "fermez": "ferme", "excusez": "excuse", "rapprochez": "rapproche", "reformulez": "reformule",
    "prenez": "prends", "reprenez": "reprends", "mettez": "mets", "remettez": "remets", "venez": "viens", "revenez": "reviens", "tenez": "tiens",
    "voyez": "vois", "faites": "fais", "refaites": "refais", "répondez": "réponds", "finissez": "finis", "lisez": "lis", "relisez": "relis",
    "éteignez": "éteins", "sortez": "sors", "suivez": "suis", "envoyez": "envoie", "soyez": "sois", "ayez": "aie", "promettez": "promets",
}
_NOT_EZ = {"assez", "chez", "nez", "rez", "rendez", "suez", "fez", "raz"}  # finissent par « ez » sans être un ordre
_MASC_E = {"message", "téléphone", "compte", "programme", "problème", "système", "groupe", "service", "site", "mode",
           "code", "nombre", "titre", "modèle", "rendez-vous", "fichier", "dossier", "journal", "ordinateur", "micro",
           "casque", "écran", "navigateur", "réglage", "cache", "disque", "bureau", "agenda", "trajet", "volume",
           "historique", "calendrier", "anniversaire", "domicile", "logiciel", "jeu", "lien", "mot", "nom", "prénom"}


def _cap(src, dst):
    return dst[:1].upper() + dst[1:] if src[:1].isupper() else dst


def _ton(word):
    w = word.lower()
    if w[:1] in "aeéèêiîoôuûh":
        return "ton"
    fem = w not in _MASC_E and (w.endswith(("e", "ion", "té")) or w in {"voix", "clé"})
    return "ta" if fem else "ton"


def tutoyer(text: str) -> str:
    """« Vous avez 2 mails, dites « lis-les » pour votre résumé » -> « Tu as 2 mails, dis « lis-les » pour ton résumé »."""
    import re
    if not text or not re.search(r"\b(?:vous|votre|vos|faites|dites|\w{2,}ez)\b", text, re.I):
        return text
    t = text
    for a, b in _TU_VERBS:
        t = re.sub(rf"\b{re.escape(a)}\b", lambda m, b=b: _cap(m.group(0), b), t, flags=re.I)
    t = re.sub(r"\b(vous)\s+confirmez\b", lambda m: _cap(m.group(1), "tu confirmes"), t, flags=re.I)
    t = re.sub(r"\b(chez|pour|avec|à|de|sans|comme|après|avant|sur) vous\b", r"\1 toi", t, flags=re.I)
    t = re.sub(r"\b(je|il|elle|on|ça|cela) vous\b", r"\1 te", t, flags=re.I)
    t = re.sub(r"(?<!-)\bvous\s+(?!chez\b|assez\b)(\w+?)ez\b", lambda m: _cap(m.group(0), f"tu {m.group(1)}es"), t, flags=re.I)
    t = re.sub(r"\b(?!rendez-)(\w+)ez-vous\b", lambda m: _cap(m.group(0), f"{m.group(1)}es-tu"), t, flags=re.I)
    for a, b in _TU_IMPERATIVE.items():
        t = re.sub(rf"\b{a}\b", lambda m, b=b: _cap(m.group(0), b), t, flags=re.I)
    # les autres ordres (« utilisez », « sélectionnez », « redemandez-moi ») : verbes réguliers, on retire le « z »
    t = re.sub(r"\b([a-zà-ÿ]{3,}e)z\b", lambda m: m.group(0) if m.group(0).lower() in _NOT_EZ else m.group(1), t, flags=re.I)
    t = re.sub(r"\bvotre\s+([\wéèêàâîôûç'-]+)", lambda m: _cap(m.group(0), f"{_ton(m.group(1))} {m.group(1)}"), t, flags=re.I)
    t = re.sub(r"\bvos\b", lambda m: _cap(m.group(0), "tes"), t, flags=re.I)
    t = re.sub(r"(?<!rendez-)\bvous\b", lambda m: _cap(m.group(0), "tu"), t, flags=re.I)
    return re.sub(r"\b(je|il|elle|on|ça|cela) te (?=[aeiouyéèêàâîôû])", r"\1 t'", t, flags=re.I)  # « je vous aide » -> « je t'aide »


def adapt_address(text: str, cfg) -> str:
    """Applique le réglage « Tutoiement » aux phrases toutes faites (français seulement)."""
    if (cfg or {}).get("address") == "tu" and (cfg or {}).get("language", "fr") == "fr":
        try:
            return tutoyer(text)
        except Exception:
            return text
    return text
