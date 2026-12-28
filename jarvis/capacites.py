"""Page « Ce que je sais faire » (menu de l'icône, ou « qu'est-ce que tu sais faire ? ») : des exemples par domaine."""
from . import webui

DOMAINES = [
    ("Applis et fenêtres", ["Ouvre Discord", "Ferme Spotify", "Mets Chrome à gauche et Discord à droite",
                            "Reviens à la fenêtre d'avant", "Quelles fenêtres sont ouvertes ?", "Mets YouTube en plein écran"]),
    ("Jeux et Discord", ["Lance Call of Duty", "Ouvre la page de Fortnite", "Lance Discord et Roblox",
                         "Rejoins le vocal 1 sur le serveur Lunaria", "Coupe mon micro sur Discord", "Quitte le vocal"]),
    ("Musique et son", ["Mets du Stromae", "Mets mes titres likés sur YouTube Music", "Pause", "Suivant",
                        "C'est quoi ce son ?", "Monte le son", "Mets le son sur le casque", "Passe sur les enceintes"]),
    ("Fichiers", ["Ouvre mon rapport de stage", "Où est mon mémoire de marketing ?", "Ouvre le dossier Cours",
                  "Range mes téléchargements", "Fais une capture d'écran"]),
    ("Écran", ["Lis ce texte (lecture de l'écran, sans internet)", "Regarde mon écran, c'est quoi cette erreur ?",
               "Clique sur S'abonner", "Écris Bonjour à tous"]),
    ("Organisation", ["Rappelle-moi dans 20 minutes de sortir le linge", "Minuteur 10 minutes",
                      "Lance un pomodoro (technique pour réviser : 25 min de travail, 5 min de pause)",
                      "Ajoute du lait et des œufs à la liste de courses", "Lis ma liste de courses",
                      "Mets un réveil à 7 h", "Décale le rappel à 11 heures", "Annule ça (défait la dernière action)",
                      "Tous les soirs à 22 h, éteins l'ordi", "Retiens que Léa aime les sushis"]),
    ("Mails, agenda, devoirs", ["J'ai des nouveaux mails ?", "Lis le dernier mail de Léa", "Qu'est-ce que j'ai demain ?",
                                "À quelle heure je commence lundi ?", "Je finis à quelle heure ?",
                                "Quels sont mes devoirs ?", "Envoie-moi les devoirs sur Discord"]),
    ("Cours et révisions", ["Marque mon cours pour samedi 12 h", "Quels créneaux sont libres samedi ?",
                            "Quand est mon prochain cours ?", "Annule mon cours", "Interroge-moi sur la pression",
                            "Qu'est-ce que je peux réviser ?", "Stop l'interro"]),
    ("Trajets et infos", ["Combien de temps pour aller au travail en bus ?", "Montre-moi le trajet pour aller au lycée",
                          "J'habite au 12 rue de la Paix à Nice", "Quel temps fait-il demain ?", "Qui a gagné le match hier ?"]),
    ("PC", ["Pourquoi le PC rame ?", "Libère de l'espace", "Quelles applis se lancent au démarrage ?",
            "Combien de temps j'ai passé sur YouTube aujourd'hui ?", "Qu'est-ce que tu as fait aujourd'hui ?",
            "Éteins l'ordi dans 30 minutes", "Mode avion", "Signale un problème"]),
]


def spoken() -> str:
    return ("Je sais ouvrir et ranger vos applis, lancer la musique, retrouver vos fichiers, lire l'écran, gérer rappels, "
            "listes et Pomodoro, lire vos mails, votre agenda et vos devoirs, calculer vos trajets et surveiller le PC. "
            "J'ouvre la liste complète avec des exemples.")


def text() -> str:
    out = []
    for titre, ex in DOMAINES:
        out.append(titre.upper())
        out += [f"  « {e.partition(' (')[0]} »" + (f" ({e.partition(' (')[2]}" if " (" in e else "") for e in ex]
        out.append("")
    return "\n".join(out).strip()


# ---- fenêtre en verre (web/capacites.html) ; show() reste en secours ----
class _Ctx:
    window = None
    on_try = None  # fonction(phrase) : Jarvis exécute la phrase comme si on l'avait écrite
    wake = "Hey Jarvis"


ctx = _Ctx()


@webui.route("capacites/state")
def _state(body):
    return {"domaines": [{"titre": t, "exemples": ex} for t, ex in DOMAINES], "essai": ctx.on_try is not None,
            "wake": ctx.wake}


@webui.route("capacites/essayer")
def _essayer(body):
    phrase = str(body.get("phrase") or "").strip()[:200]
    if not phrase or ctx.on_try is None:
        return {"ok": False}
    ctx.on_try(phrase)
    return {"ok": True}


@webui.route("capacites/fermer")
def _fermer(body):
    if ctx.window:
        ctx.window.close()
    return {"ok": True}


def open_window(on_try=None, on_fail=None, wake="Hey Jarvis"):
    """Ouvre « Ce que je sais faire » en verre (déjà ouverte : remise devant). on_fail : pas de fenêtre web."""
    ctx.on_try, ctx.wake = on_try, wake or "Hey Jarvis"
    if ctx.window and ctx.window.alive():
        ctx.window.front()
        return ctx.window
    ctx.window = webui.open_window("capacites", "Ce que je sais faire — J.A.R.V.I.S.", 820, 720, on_fail=on_fail)
    return ctx.window


def show(root):
    """Fenêtre aux couleurs de Jarvis (à appeler dans le fil de l'interface)."""
    import tkinter as tk
    BG, CARD, CYAN, GOLD, WHITE, GREY = "#03060C", "#0A1420", "#29D8FF", "#FFB547", "#E8FBFF", "#7C93A8"
    w = tk.Toplevel(root)
    w.title("Ce que je sais faire — J.A.R.V.I.S.")
    w.configure(bg=BG)
    w.geometry("560x640")

    tk.Label(w, text="CE QUE JE SAIS FAIRE", fg=CYAN, bg=BG, font=("Segoe UI Black", 15)).pack(anchor="w", padx=18, pady=(14, 0))
    tk.Label(w, text="Dites le mot de réveil (« Hey Jarvis ») puis une de ces phrases, ou écrivez-la (clic sur l'orbe).",
             fg=GREY, bg=BG, font=("Segoe UI", 9)).pack(anchor="w", padx=18, pady=(0, 8))
    box = tk.Text(w, bg=CARD, fg=WHITE, relief="flat", font=("Segoe UI", 10), wrap="word", padx=14, pady=10,
                  highlightthickness=0, cursor="arrow")
    box.tag_configure("t", foreground=GOLD, font=("Segoe UI Semibold", 11), spacing1=8)
    box.tag_configure("e", foreground=WHITE, lmargin1=12, lmargin2=12)
    for titre, ex in DOMAINES:
        box.insert("end", titre + "\n", "t")
        for e in ex:
            phrase, _, note = e.partition(" (")
            box.insert("end", f"« {phrase} »" + (f" ({note}" if note else "") + "\n", "e")
    box.configure(state="disabled")
    box.pack(fill="both", expand=True, padx=18, pady=(0, 10))
    tk.Button(w, text="Fermer", command=w.destroy, bg=CYAN, fg=BG, relief="flat", font=("Segoe UI Semibold", 10),
              activebackground=WHITE, cursor="hand2", padx=18, pady=4).pack(pady=(0, 14))
    w.focus_force()
    from .settings import front_then_normal
    front_then_normal(w)  # devant à l'ouverture, puis fenêtre normale
    return w


UNCLEAR = __import__("re").compile(r"(?i)\b(pas compris|pas saisi|pas bien compris|reformuler|répéter ta|répéter votre|"
                                   r"je ne vois pas ce que|je ne sais pas ce que (tu|vous) veu)")
_STOP = {"le", "la", "les", "un", "une", "des", "de", "du", "à", "a", "au", "et", "est", "ce", "ça", "ca", "mon", "ma",
         "mes", "je", "tu", "il", "me", "moi", "que", "qui", "en", "sur", "dans", "pour", "pas", "ne", "y"}


def suggestions(text, n=2) -> list:
    """Exemples de « Ce que je sais faire » les plus proches de la phrase (mots en commun, puis ressemblance)."""
    import difflib
    import re
    words = {w for w in re.findall(r"[a-zà-ÿ']+", text.lower()) if w not in _STOP and len(w) > 2}
    scored = []
    for _, ex in DOMAINES:
        for e in ex:
            ew = {w for w in re.findall(r"[a-zà-ÿ']+", e.lower()) if w not in _STOP and len(w) > 2}
            common = sum(1 for w in words for x in ew if w[:5] == x[:5])
            scored.append((common, difflib.SequenceMatcher(None, text.lower(), e.lower()).ratio(), e))
    scored.sort(reverse=True)
    return [re.sub(r"\s*\(.*?\)", "", e) for c, r, e in scored[:n] if c > 0 or r > 0.45]


def with_suggestions(text, reply) -> str:
    """Réponse « pas compris » de l'IA : on propose 2 phrases que Jarvis sait faire (audit point 5)."""
    if not reply or not UNCLEAR.search(reply) or "Par exemple" in reply:
        return reply
    ex = suggestions(text)
    if not ex:
        return reply + " Dites « aide » pour voir ce que je sais faire."
    return reply.rstrip() + " Par exemple : " + " ou ".join(f"« {e} »" for e in ex) + "."
