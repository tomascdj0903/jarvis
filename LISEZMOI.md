# J.A.R.V.I.S. — assistant vocal Windows

Dis **« Hey Jarvis »** (prononcé « hé djarvis »), attends le bip, puis donne ta commande.
Autres façons de le réveiller : **Ctrl + Alt + J**, ou **clic sur l'orbe** en bas à droite.
Au tout premier lancement, un petit guide en 5 étapes (prénom, clé gratuite, micro, mot de réveil, voix) règle l'essentiel.

**Mot de réveil au choix** : Réglages → « Mot de réveil » → « Hey Jarvis » (le plus fiable), « Alexa », ou le nom
que tu veux (« Ordinateur », « Vendredi », « Ok maison »…) puis « Tester ». Le nom personnalisé est reconnu sur le PC,
hors ligne (petit modèle d'environ 40 Mo téléchargé une fois, PC Intel/AMD) ; il doit ouvrir la phrase
(« Ordinateur, ouvre Word »). « Jarvis » en début de phrase marche toujours.

**Réglages en verre** (2.2.35) : la fenêtre Réglages est rangée en onglets (Général, Voix, IA, Services, Téléphone,
Vie privée, PC), avec une orbe liquide qui réagit à ton micro. La fenêtre de mise à jour montre un anneau de progression.
Ces fenêtres sont de petites pages servies par Jarvis lui-même, uniquement sur ton PC (127.0.0.1, protégées par un code
secret), affichées avec Edge WebView2 déjà présent dans Windows. Sans WebView2 : fenêtre Edge ; en dernier recours,
l'ancienne fenêtre. « Animations calmes » (Général → Options) réduit les mouvements.
Depuis 2.2.37, le **premier lancement guidé** (5 étapes) et **« Ce que je sais faire »** (recherche, filtres,
clic sur un exemple puis « Essayer ») sont aussi en verre, tout comme l'orbe en bas à droite et l'écran de
démarrage (vraie transparence : lueur douce par-dessus le bureau). `"classic_orb": true` dans config.json
remet l'ancienne orbe.

L'**orbe de veille** reste visible en bas à droite : elle respire doucement et grossit quand
le micro capte du son. Si elle ne bouge pas quand tu parles, c'est le micro (voir plus bas).
Les erreurs s'affichent dans une bulle à côté de l'orbe.

## Installer (le plus simple)
1. Télécharge **[Jarvis-Setup.exe](https://github.com/tomascdj0903/jarvis/releases/latest/download/Jarvis-Setup.exe)**
   (ce lien donne toujours la dernière version : c'est celui à envoyer à quelqu'un).
2. Double-clic → « Suivant » → « Installer ». Pas besoin d'être administrateur.
   Si Windows affiche « Windows a protégé votre ordinateur » : « Informations complémentaires » → « Exécuter quand même »
   (l'installateur n'est pas signé : un certificat coûte plusieurs centaines d'euros par an).
3. Jarvis se lance, demande ta clé et ton nom. Il est dans le menu Démarrer, sur le Bureau, et démarre avec Windows.
4. Les mises à jour se font toutes seules au démarrage.

**Désinstaller** : Paramètres Windows → Applications → Applications installées → J.A.R.V.I.S. → Désinstaller
(ou clic droit sur l'icône près de l'horloge → « Désinstaller Jarvis… »). Windows demande si tu veux aussi effacer
tes réglages : réponds « Non » si tu comptes réinstaller, tu retrouveras tes clés, ta voix et ta mémoire.

Ancienne méthode (toujours possible) : `Jarvis-Windows.zip` dans les Releases, à dézipper, puis lancer `Jarvis.exe`.

## Publier une mise à jour
Change le numéro dans `jarvis/__init__.py` (ex. `1.3.1`) et pousse sur `main`. C'est tout :
GitHub fabrique `Jarvis.exe` et publie la release tout seul (au push, sinon dans les 15 minutes),
puis chaque Jarvis installé la propose au lancement suivant.

## Installation depuis le code
1. Installe **Python 3.11 (Windows x64)** depuis python.org — coche « Add Python to PATH ».
   Sur Snapdragon, la version x64 tourne en émulation et a toutes les bibliothèques nécessaires.
2. Crée une clé gratuite sur **console.groq.com** → API Keys → Create API Key.
3. Double-clique **1_installer.bat**.
4. Double-clique **2_lancer.bat** : Jarvis demande ta clé, ton nom, et s'il doit démarrer avec Windows.
5. Pour le logiciel final : **3_creer_exe.bat** → `dist\Jarvis\Jarvis.exe` (garde tout le dossier `Jarvis`).

## Exemples
- « Lance Spotify » · « Change de musique » · « Pause » · « Monte le son »
- « Mets du Dua Lipa », « Joue Stromae sur Spotify » — YouTube, YouTube Music, Spotify ou Deezer (au choix dans Réglages), sans compte Premium ni clé API
- « Lance Brawlhalla » / « Ouvre Discord » · « Ferme Chrome »
- « Ouvre mes téléchargements » · « Range mes téléchargements » · « Trouve mon fichier Volvo »
- « Cherche la météo à Nice » · « Ouvre youtube.com »
- « Mets un minuteur de 10 minutes » · « Quelle heure est-il ? »
- « Verrouille le PC » · « Éteins le PC » (Jarvis demande confirmation)
- « Mon PC rame » / « État du PC » : processeur, mémoire, disque et applis qui consomment le plus
- « Libère de l'espace » : supprime les fichiers temporaires vieux d'une semaine (taille annoncée, confirmation)
- « Quelles applis se lancent au démarrage ? » · « Désactive Discord au démarrage » (réversible)
- « Lis le presse-papiers » · « Résume ce que j'ai copié » · « Déplace mon fichier rapport dans Documents »
- « C'est quoi les news ? » · « Qui a gagné le match du PSG ? » · « Prix du bitcoin » : Jarvis cherche sur internet avant de répondre (pas de chiffres inventés)

## Mémoire
- « Retiens que mon frère s'appelle Hugo » · « N'oublie pas que je suis allergique aux noix »
- « Qu'est-ce que tu sais sur moi ? » · « Oublie que… » · « Oublie tout ce que tu sais sur moi » (confirmation)

Les souvenirs restent sur le PC (`memoire.json`) et servent à toutes les réponses. Jarvis refuse de retenir
un mot de passe, un code ou un numéro de carte.

## Mails et agenda (lecture seule)
- « J'ai des nouveaux mails ? » · « Lis le dernier mail de Léa »
- « Qu'est-ce que j'ai demain ? » · « Mon agenda de la semaine » · « J'ai quoi vendredi ? »
- Le briefing du matin donne aussi le programme du jour et les nouveaux mails.

Réglages → carte « Mails et agenda » :
1. **Mails** : ton adresse + un **mot de passe d'application** (Gmail : bouton « Créer », il faut la validation
   en 2 étapes de Google), puis « Tester ». Marche aussi avec Outlook, iCloud, Yahoo, Orange, Free…
2. **Agenda** : Google Agenda → Paramètres de ton agenda → « Adresse secrète au format iCal » → colle-la, puis « Tester ».

Jarvis n'envoie, n'efface et ne marque rien comme lu. Le contenu d'un mail n'est jamais pris comme une consigne.

## Emploi du temps (Pronote)
- « Qu'est-ce que j'ai demain ? » · « À quelle heure je commence lundi ? » · « Je finis à quelle heure ? »
- Réglages → carte « Emploi du temps (Pronote) » : dans Pronote (sur le site), « Emploi du temps » → bouton
  d'export iCal → « Copier le lien » → collez-le, puis « Tester ». Lu avec l'agenda Google s'il y en a un.
  Pas de bouton iCal ? L'établissement ne l'a pas activé : demandez-le à la vie scolaire. Lien chiffré sur le PC.

## Cours et révisions (planning partagé)
- « Marque mon cours pour samedi 12 h » : Jarvis vérifie, demande confirmation puis réserve. Pas possible ? Il lit les
  créneaux libres les plus proches. Déjà un cours cette semaine ? Il propose de le déplacer.
- « Quels créneaux sont libres samedi ? » · « Quand est mon prochain cours ? » · « Annule mon cours »
- « Interroge-moi sur la pression » · « Qu'est-ce que je peux réviser ? » : questions une par une sur tes notions,
  à partir du contenu de tes onglets. « Stop » donne le score.
- Réglages → carte « Cours et révisions » : colle ta clé (elle commence par pp_), puis « Tester ». Clé chiffrée sur le PC.

## Devoirs sur Discord
- Chaque jour à 17 h 30 (réglable), Jarvis envoie sur le Discord relié la liste des devoirs à faire, en retard d'abord,
  avec les consignes et les fichiers à télécharger. PC éteint à 17 h 30 : envoyé dès l'allumage, jusqu'à 21 h, une fois par jour.
- « Quels sont mes devoirs ? » (à voix haute) · « Envoie-moi les devoirs sur Discord » (tout de suite)
- Réglages → carte « Devoirs sur Discord » : colle l'adresse de la page des devoirs, puis « Envoyer maintenant » pour tester.

## Mes lieux et trajets
- « Combien de temps pour aller au travail ? » · « Comment je vais à l'école en bus ? »
- « Combien de temps pour rentrer chez moi depuis la fac ? » · « Combien de temps à pied pour aller à la gare ? »
- « Montre-moi le trajet pour aller au lycée » (ouvre l'itinéraire dans le navigateur)
- « J'habite au 12 rue de la Paix à Nice » · « Mon travail c'est 5 avenue Jean Médecin, Nice »

Réglages → carte « Mes lieux » : domicile, travail, école, et autant d'autres lieux que tu veux (« salle de sport = adresse »),
puis « Vérifier les adresses ». Jarvis donne le temps à pied, à vélo, en voiture, et en transports en commun **les lignes à
prendre** (« le tram L1 direction Hôpital Pasteur jusqu'à Masséna, puis le bus 15… », heure de départ et d'arrivée).
Les adresses sont chiffrées sur le PC et ne partent qu'aux services de cartes, au moment du calcul.
Cartes : © les contributeurs d'[OpenStreetMap](https://www.openstreetmap.org/copyright) (Nominatim, Photon, OSRM).
Horaires : [Transitous](https://transitous.org/) — [sources des données](https://transitous.org/sources/).

## Retrouver tes fichiers à la voix
- « Ouvre mon rapport de stage » · « Ouvre le pdf du rapport de stage » · « Ouvre la photo du ski à Tignes »
- « Où est mon mémoire de marketing ? » · « Ouvre le dossier Cours »
- S'il y en a plusieurs (le même CV en pdf et en Word), Jarvis demande « lequel ? » : réponds « le premier », « le deuxième »…

Au premier démarrage, Jarvis apprend les **noms et emplacements** des fichiers de tes disques (jamais leur contenu),
puis met sa liste à jour toutes les heures, en priorité basse. Il ignore Windows, les programmes, les dossiers cachés,
les fichiers techniques et les coffres de mots de passe. Il comprend les noms approximatifs (« rapport de stade »
→ `Rapport_Stage_v3_FINAL.docx`) et passe d'abord les fichiers récents ou souvent ouverts. Un programme (.exe, .bat…)
ou un fichier hors de tes dossiers autorisés demande toujours une confirmation. Tout reste sur le PC (`fichiers.db`).
Pour arrêter et tout effacer : Réglages → décocher « Apprendre les noms de mes fichiers ».

## Temps d'écran et historique
- « Combien de temps j'ai joué à Brawlhalla aujourd'hui ? » · « Mon temps d'écran de la semaine » · « Quelles applis j'ai utilisées hier ? »
- « Qu'est-ce que tu as fait aujourd'hui ? » · « Ton historique d'hier » · « Efface ton historique »

Jarvis note seulement le **nom** de l'appli au premier plan (jamais le titre des fenêtres), et ne compte rien quand
personne n'est devant le PC (sauf vidéo ou jeu en plein écran). Tout reste sur le PC (`usage.json`, 35 jours ;
`historique.jsonl`, 14 jours, secrets masqués). Pour arrêter : Réglages → décocher « Compter le temps passé sur mes applis ».

## Fenêtres, son, lecture de l'écran
- « Reviens à la fenêtre d'avant » · « Quelles fenêtres sont ouvertes ? »
- « Mets le son sur le casque » / « sur les enceintes » / « sur la télé » · « Quelles sorties audio ? »
- « Lis ce texte » (fenêtre de devant) · « Lis l'écran » (tout l'écran) : lu par la reconnaissance de texte de
  Windows, sur le PC, sans IA ni internet.

## Listes et Pomodoro
- « Ajoute du lait et des œufs à la liste de courses » · « Enlève le pain de la liste » · « Lis ma liste de courses »
  · « Vide la liste » · « Quelles sont mes listes ? » (n'importe quel nom : « la liste des choses à faire »…).
- « Lance un pomodoro » (25 min de travail, 5 min de pause, longue pause toutes les 4 sessions) · « 45 minutes de
  travail » · « Où j'en suis ? » · « Arrête le pomodoro ». Jarvis annonce chaque pause à voix haute.

## Réponses instantanées et vérification
« Merci », « Ça va ? », « T'es nul », « Bonne nuit »… : réponse tout de suite, sans IA, selon le caractère choisi.
Après « ouvre… », Jarvis vérifie que la fenêtre est vraiment apparue (« ouvert ») ; sinon il dit « se lance… » et
prévient si elle n'arrive jamais. Même chose pour la musique qui ne démarre pas, une capture ou un déplacement raté.
« Qu'est-ce que tu sais faire ? » (ou menu de l'icône → « Ce que je sais faire… ») ouvre la liste de tout.

## L'orbe
À L'ÉCOUTE (cyan) · ANALYSE (or, règles locales) · RÉFLÉCHIT (or, l'IA pense) · le nom de l'action en cours
(« OUVRE L'APPLI… », « CHERCHE SUR INTERNET… ») · J.A.R.V.I.S. quand il parle · ERREUR (rouge, quelques secondes).

## Écrire au lieu de parler
Clique sur la **bulle** de Jarvis (ou sur « ✎ Écrire » sous l'orbe, ou clic droit sur l'orbe, ou menu de l'icône
près de l'horloge → « Écrire à Jarvis… ») : tape ta commande, Entrée pour envoyer, Échap pour fermer.
Tout marche comme à la voix ; les confirmations (« je supprime ? ») s'affichent avec des boutons Oui / Non.
Ça marche aussi sans micro.

## Tâches répétées
- « Tous les soirs à 22 h, éteins l'ordi » : Jarvis prévient et laisse **2 minutes** pour dire « annule l'arrêt »
- « En semaine à 7 h 30, mets de la musique » · « Chaque lundi à 18 h, rappelle-moi de sortir les poubelles »
- « Le week-end à 23 h, mets l'ordi en veille » · « Tous les jours à midi, verrouille le PC »
- « Mes tâches » · « Supprime la tâche de 22 h » · « N'éteins plus l'ordi tous les soirs » · « Supprime toutes mes tâches »

Jarvis doit être lancé (il démarre avec Windows). Une tâche manquée (PC éteint à l'heure prévue) est sautée,
jamais rattrapée : l'ordinateur ne s'éteint pas tout seul juste après l'allumage. Seules des actions sûres
sont acceptées (rien qui supprime, clique ou tape à ta place).

## Depuis ton téléphone (Discord)
Écris (ou envoie un message vocal) à **ton propre bot Discord**, de n'importe où : Jarvis exécute sur le PC
et te répond. « éteins le PC », « mets du Stromae », « état du PC », « écran » (capture du PC)…
Les actions sensibles demandent une confirmation par boutons **Oui / Non** dans Discord.
Un message vocal reçoit aussi une réponse audio. Les rappels et les tâches répétées arrivent aussi sur le téléphone (désactivable dans Réglages → Options).

Réglages → carte « Téléphone (Discord) » :
1. **Créer mon bot** → New Application → onglet Bot → Reset Token → colle la clé, puis **Tester**.
2. **Inviter le bot** sur un de tes serveurs (Discord n'autorise les messages privés qu'entre membres d'un serveur).
3. **Relier mon téléphone** : un code à 6 chiffres s'affiche ; envoie-le en message privé au bot.

Le bot n'obéit qu'à ton compte (code valable 10 min, 5 essais). Les autres comptes et les salons de serveur
sont ignorés. Chacun crée son propre bot ; la clé reste chiffrée sur le PC. Jarvis doit être allumé.

## Reconnaissance de ta voix
Dis **« Hey Jarvis, apprends ma voix »** (ou Réglages → « Apprendre ma voix ») et répète les trois phrases :
Jarvis n'obéira plus qu'à toi. La télé, une vidéo, un invité ou sa propre voix sont ignorés.
Ton empreinte vocale reste sur ton PC (chacun a la sienne). « Oublie ma voix » pour revenir en arrière.
Un clic sur l'orbe ou Ctrl + Alt + J marche toujours, même avec une autre voix.

## Sans internet
La transcription locale (Réglages) et la voix Windows marchent hors ligne. Pour que Jarvis comprenne aussi
sans internet, installe **Ollama** (ollama.com) puis un modèle (ex. `ollama pull qwen2.5:3b`) :
Jarvis l'utilise tout seul en dernier secours.

## Icône près de l'horloge (clic droit)
Micro en pause · Lancer au démarrage · Réindexer les applications · Ce que je sais faire… · Réglages · Signaler un problème… · Journal · Quitter

## Réglages — `%APPDATA%\Jarvis\config.json`
Chaque réglage a un petit « ? » : au survol, une bulle explique à quoi il sert et où trouver la clé.

- `user_name` : comment il t'appelle
- `voice` : voix (`fr-FR-HenriNeural`, `fr-FR-DeniseNeural`, `fr-FR-RemyMultilingualNeural`…)
- `wake_word` : mot de réveil (« Hey Jarvis » par défaut)
- `classic_settings` : `true` = garder les anciennes fenêtres Réglages et mise à jour (sans le style « verre »)
- `calm_ui` : `true` = animations calmes dans les fenêtres
- `wake_threshold` : sensibilité de « Hey Jarvis » (0.25 = très sensible, 0.35 par défaut, 0.6 = moins de faux réveils)
- `allowed_folders` : dossiers où Jarvis peut chercher/ouvrir des fichiers
- `llm_model` : modèle Groq

## Sécurité
- L'écoute du mot « Jarvis » est 100 % locale ; seule la phrase après le bip part chez Groq.
- Arrêt, redémarrage, rangement, désactivation au démarrage et déplacement de fichier demandent un « oui » vocal.
- Jarvis ne supprime jamais tes fichiers : seul « libère de l'espace » efface de vieux fichiers temporaires, après un « oui ».
- Clés API, mots de passe, codes reçus par SMS et numéros de carte sont masqués avant d'être envoyés à l'IA.

## Si ça ne marche pas
- **Signaler un problème** : dis « Jarvis, signale un problème », ou clic droit sur l'icône → « Signaler un problème… »,
  ou Réglages → « Envoyer mon journal ». Les dernières lignes du journal partent avec ton message ; clés, mots de passe,
  mails et numéros sont masqués avant l'envoi. Les erreurs qui reviennent sont toujours envoyées toutes seules (anonymes).
- Pas de réaction : Paramètres Windows → Confidentialité → Microphone → autoriser les applis de bureau.
- Voix muette : il faut internet (voix Microsoft Edge).
- Regarde le Journal (clic droit sur l'icône).
