"""Urgences (audit du 28/12/2026) : « j'ai une douleur à la poitrine » n'était reconnu nulle part, et sans internet Jarvis
répondait « un problème est survenu ». Ici : réponse immédiate, sans IA ni internet, AVANT toute autre règle.
Jarvis n'appelle personne lui-même : il dit qui appeler."""
import re
import unicodedata

SAMU = "Appelle tout de suite le 15, ou le 112. "
MSG = {
    "medical": SAMU + "Ne reste pas seul, et dis-leur l'adresse en premier. Je ne peux pas appeler à ta place.",
    "inconscient": SAMU + "Mets le haut-parleur : ils te guideront pour le massage cardiaque ou pour l'allonger sur le côté. Je ne peux pas "
                          "appeler à ta place.",
    "feu": "Sors tout de suite, ferme les portes derrière toi, et appelle le 18 ou le 112 une fois dehors. Je ne peux pas appeler à ta place.",
    "danger": "Mets-toi à l'abri et appelle le 17 ou le 112. Si tu ne peux pas parler, envoie un SMS au 114. Je ne peux pas appeler à ta place.",
    "suicide": "Je suis content que tu me le dises. Tu peux appeler le 3114 maintenant : c'est gratuit, jour et nuit, et quelqu'un t'écoutera. Si tu es en "
               "danger tout de suite, appelle le 15 ou le 112. Est-ce qu'il y a quelqu'un près de toi ?",
    "poison": SAMU + "Garde l'emballage du produit, ne fais pas vomir et ne donne rien à boire.",
}
_QUI = r"(?:je|j'|il|elle|on|quelqu'un|mon|ma|mes|le|la|un|une|papa|maman|papi|mamie|son|sa)"
_RULES = [
    ("suicide", r"\b(je veux|j'ai envie de|envie de|je vais|je pense a|je voudrais) (mourir|me tuer|me suicider|en finir|me faire du mal|disparaitre pour toujours)\b"
                r"|\bidees? (suicidaires?|noires)\b|\bje (ne )?veux plus vivre\b|\bje vais me (tuer|suicider|pendre)\b"),
    ("inconscient", r"\b(ne |n')?(respire|repond|bouge) (plus|pas)\b.*\b(pere|mere|frere|soeur|fils|fille|bebe|papa|maman|papi|mamie|mari|femme|ami|copain|copine|voisin)\b"
                    r"|\b(pere|mere|frere|soeur|fils|fille|bebe|papa|maman|papi|mamie|mari|femme|ami|amie|copain|copine|voisin|voisine|quelqu'un|il|elle) (ne |n')?(respire|se reveille) (plus|pas)\b"
                    r"|\b(perdu connaissance|est inconsciente?|arret cardiaque|s'est evanouie?|s'etouffe|je m'etouffe|s'est noyee?)\b"),
    ("medical", r"\b(douleur|mal|serre|oppression|pression)\b.{0,25}\b(a la |dans la |au niveau de la )?(poitrine|thorax|bras gauche)\b|\bmal au coeur\b.{0,20}\b(serre|bras)\b"
                r"|\b(crise cardiaque|infarctus|avc|hemorragie|crise d'epilepsie|choc allergique|convulsions?)\b(?!.*\b(c'est quoi|definition|explique))"
                r"|\b(je n'arrive plus|j'arrive plus|j'ai du mal|je n'arrive pas|j'arrive pas|du mal) a respirer\b|\bje (ne )?peux plus respirer\b"
                r"|\b(saigne|perd du sang)\b.{0,20}\b(beaucoup|enormement|s'arrete (pas|plus))\b|\bvisage\b.{0,20}\b(paralyse|deforme)\b"
                r"|\b(appelle|appeler|il faut|besoin d') ?(le |les |des |un |une |l')?(samu|ambulance|urgences|pompiers|secours)\b"),
    ("poison", r"\b(avale|bu|mange)\b.{0,30}\b(javel|produit (menager|toxique)|medicaments? (de|a) |poison|deboucheur|pile)\b|\boverdose\b"),
    ("feu", r"\b(il y a|y a|ya) (le |un |du )?(feu|incendie)\b(?!.*\b(jeu|partie|minecraft|serveur|artifice|rouge|vert|tricolore|foret noire))|\b(maison|appartement|cuisine|immeuble|chambre)\b.{0,15}\b(brule|en feu|prend feu)\b"
            r"|\b(odeur|fuite) de gaz\b|\bca sent le gaz\b"),
    ("danger", r"\b(quelqu'un|on|il|elle|un homme|des gens) (essaie |essaye |tente |est en train |veut )?(de |d')?(entrer|rentrer|rentre|entre) (chez (moi|nous)|dans la maison|par la fenetre|de force)\b"
               r"|\b(il|elle|on) (me |m'a |va me )(frappe|tape|menace|tuer|agresse)\b|\bon m'agresse\b|\b(cambrioleur|cambriolage)\b.{0,20}\b(maison|chez|ici|maintenant)\b"),
]
RULES = [(k, re.compile(rx)) for k, rx in _RULES]
# questions, jeux, films, expressions : jamais une alerte
NOT = re.compile(r"\b(c'est quoi|qu'est ce qu|que faire|definition|explique|symptomes?|combien|pourquoi|quand|film|serie|chanson|musique|titre|jeu|fortnite|minecraft|"
                 r"mort de rire|partie|boss|perso|personnage|call of|livre|histoire|raconte|cherche|recherche|mets|lance|joue|exercice|expose|cours de|devoirs?|ecris|note|nerfs|systeme)\b")


def _n(t):
    t = "".join(c for c in unicodedata.normalize("NFD", str(t or "").lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", re.sub(r"[’`]", "'", t))).strip()


def check(text: str):
    """Réponse d'urgence, ou None."""
    t = _n(text)
    if not t or len(t.split()) > 30 or NOT.search(t):
        return None
    return next((MSG[k] for k, rx in RULES if rx.search(t)), None)
