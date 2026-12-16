"""Réponses instantanées (sans IA, 0 token) aux phrases du quotidien : « ça va ? », « merci », « t'es nul »…
Le ton suit le caractère choisi (Poli / Complice / Cash). Et un filtre qui coupe les questions de remplissage
(« Que puis-je faire d'autre ? ») si l'IA en remet quand même."""
import random
import re
import unicodedata

R = {
    "merci": {
        "poli": ["Avec plaisir.", "À votre service.", "Je vous en prie."],
        "complice": ["Avec plaisir !", "De rien, c'est cadeau.", "Toujours là pour toi."],
        "cash": ["De rien, chef.", "Normal, c'est moi le meilleur.", "Tranquille."],
    },
    "ca_va": {
        "poli": ["Parfaitement, merci. Et vous ?", "Tous mes systèmes sont au vert. Et vous-même ?"],
        "complice": ["Ça roule ! Et toi ?", "Au top, tous les voyants sont verts. Et toi ?"],
        "cash": ["Toujours au top, moi. Et toi, ça dit quoi ?", "Je carbure. Et toi ?"],
    },
    "nul": {
        "poli": ["Je suis navré. Dites-moi ce qui n'a pas marché, je ferai mieux.",
                 "Toutes mes excuses. Qu'attendiez-vous exactement ?"],
        "complice": ["Aïe, ça pique. Dis-moi ce qui a raté, je me rattrape.", "Ok, je l'ai mérité. Qu'est-ce que je refais ?"],
        "cash": ["Dis-moi plutôt ce qui a foiré, je corrige.", "Ça arrive même aux meilleurs. Qu'est-ce que je refais ?"],
    },
    "bien": {
        "poli": ["Merci beaucoup.", "C'est aimable à vous."],
        "complice": ["Merci, ça fait plaisir !", "Je sais, je sais."],
        "cash": ["Évidemment.", "Je sais. Mais ça fait toujours plaisir."],
    },
    "la": {
        "poli": ["Toujours, Monsieur.", "Je suis là. Que puis-je pour vous ?"],
        "complice": ["Toujours là !", "Présent !"],
        "cash": ["Évidemment que je suis là.", "Ouais, je t'écoute."],
    },
    "bonne_nuit": {
        "poli": ["Bonne nuit. Reposez-vous bien.", "Bonne nuit, à demain."],
        "complice": ["Bonne nuit, dors bien !", "Fais de beaux rêves."],
        "cash": ["Bonne nuit, va dormir.", "Allez, au lit. Bonne nuit."],
    },
    "bonjour": {
        "poli": ["Bonjour. Que puis-je faire pour vous ?", "Bonjour, je vous écoute."],
        "complice": ["Salut ! Je t'écoute.", "Hello ! Qu'est-ce qu'on fait ?"],
        "cash": ["Yo. Je t'écoute.", "Salut. Vas-y, dis-moi."],
    },
}

PATTERNS = [
    ("merci", r"^(merci|merci beaucoup|merci bien|merci jarvis|thanks|thank you|nickel merci|super merci|top merci|parfait merci|cool merci)$"),
    ("ca_va", r"^(ca va|ca va toi|comment ca va|comment vas tu|comment tu vas|tu vas bien|la forme|ca roule|quoi de neuf)$"),
    ("nul", r"^(t'es|tu es|t es) (nul|nulle|con|bete|debile|inutile|naze|une merde|mauvais|pas bon)$|^(c'est|t'es) (nul|naze)$"),
    ("bien", r"^(t'es|tu es|t es) (genial|trop fort|le meilleur|fort|un boss|incroyable|top|parfait)$|^(bien joue|bravo|trop fort|genial|parfait|nickel)$"),
    ("la", r"^(t'es la|tu es la|t es la|tu m'entends|tu m'ecoutes|y a quelqu'un|t'es reveille)$"),
    ("bonne_nuit", r"^(bonne nuit|je vais dormir|je vais me coucher)$"),
    ("bonjour", r"^(bonjour|salut|hello|coucou|yo|wesh|bonsoir|hey)$"),
]


def _n(text):
    t = unicodedata.normalize("NFD", (text or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[’`]", "'", t)
    t = re.sub(r"[^\w\s']", " ", t)
    t = re.sub(r"^((hey|he|ok|dis|eh) )*jarvis\b|\bjarvis$", "", t.strip()).strip()
    return re.sub(r"\s+", " ", t).strip()


def reply(text, personality="cash"):
    """Phrase brute -> réplique instantanée, ou None."""
    t = _n(text)
    if not t:
        return None
    for key, pat in PATTERNS:
        if re.match(pat, t):
            opts = R[key].get(personality) or R[key]["cash"]
            return random.choice(opts)
    return None


FILLER = re.compile(
    r"\s*(?:(?:est-ce que |y a-t-il )?(?:je peux|puis-je|pourrais-je) (?:faire |vous aider |t'aider |t'être utile |vous être utile )?"
    r"(?:quelque chose |autre chose |encore )?(?:d'autre |pour (?:vous|toi) |à part ça )*\s*\?"
    r"|autre chose\s*\?|(?:besoin|envie) d'autre chose\s*\?|(?:as-tu|avez-vous) besoin d'autre chose\s*\?"
    r"|n'hésite[zr]? pas (?:si|à) [^.!?]*[.!]?|je reste (?:à ta|à votre) disposition[^.!?]*[.!]?"
    r"|que (?:puis-je|veux-tu|voulez-vous) (?:faire )?(?:d'autre|ensuite|de plus)[^?]*\?)\s*$",
    re.I)


def strip_filler(text: str) -> str:
    """Coupe les questions de remplissage en fin de réponse (jamais la réponse elle-même)."""
    if not text:
        return text
    out = text
    for _ in range(2):
        new = FILLER.sub("", out).rstrip()
        if new == out or not new:
            break
        out = new
    return out if len(out) >= 2 else text
