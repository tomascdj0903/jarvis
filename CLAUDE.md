# Jarvis — instructions pour Claude Code

Assistant vocal Windows façon Iron Man (« Hey Jarvis »), en Python 3.11, distribué en .exe (PyInstaller) avec mises à jour automatiques depuis les releases GitHub de ce dépôt.

## Règles de l'utilisateur (Tomas)
- Réponds en français, court, sans jargon. Pas de chemins de fichiers complets à rallonge.
- Ne dis JAMAIS « corrigé » sans preuve (ligne du journal, test sur son PC, ou test réel dans le build GitHub). Sinon : « à vérifier sur ton PC ».
- Les clés API restent chiffrées sur le PC de chaque utilisateur (DPAPI), jamais dans le code ni sur GitHub.
- Pas de double authentification GitHub : ne la propose pas.
- Plusieurs personnes utilisent Jarvis : chacun a ses propres clés.

## Où sont les choses
- Code : `jarvis/` (app.py = boucle principale, router.py = règles locales 0 token, brain.py = IA + outils (+ secours Ollama local), actions.py = actions Windows, uiclick.py = clic précis par UI Automation, vision.py = clic par capture + IA, gemini.py = client Gemini natif, feedback.py = rapports d'erreurs, voiceid.py = reconnaissance de la voix du propriétaire, systeme.py = état du PC / Temp / démarrage / presse-papiers / déplacement, privacy.py = masquage des secrets avant l'IA, taches.py = tâches répétées « tous les soirs à 22h, éteins l'ordi » (fichier `taches.json`, jamais rattrapées PC rallumé, 2 min pour « annule l'arrêt »)).
- Mémoire longue : `memoire.py` (« retiens que… », fichier `memoire.json`, faits donnés à l'IA via `for_prompt`, jamais de secret). Mails : `mail.py` (IMAP, mot de passe d'application, lecture seule « PEEK »). Agenda : `agenda.py` (adresse secrète iCal, `icalendar` + `recurring_ical_events`). Infos du jour : `brain.live_question` -> `weather.ask_web` AVANT l'IA. Voix : `tts.py` (edge-tts + cache des phrases courtes), `voice.speak` dit les longues réponses phrase par phrase. Test réel : `tests/services_check.py`.
- Fichiers du PC : `fichiers.py` (index SQLite `fichiers.db` des noms et emplacements, jamais le contenu ; dossier personnel d'abord puis disques fixes, dossiers système/cachés/jonctions et extensions techniques ou secrètes ignorés ; mise à jour toutes les heures en priorité basse ; recherche tolérante `find` -> `open_best` / `where` / « le deuxième » ; .exe ou hors dossiers autorisés = confirmation ; option `index_files`, décochée = tout effacé). Utilisé par le routeur, l'outil IA `open_file` et `actions._search`. Test réel : `tests/pc_check.py` partie 7.
- Temps d'écran : `usage.py` (appli au premier plan toutes les 5 s, noms d'applis seulement, inactivité > 2 min ignorée sauf plein écran, `usage.json` 35 jours, option `track_usage`). Historique : `historique.py` (`historique.jsonl` 14 jours, secrets masqués, rempli par `app._remember_action`, rappels et tâches compris).
- Téléphone : `discordbot.py` = bot Discord personnel (client gateway maison, websocket-client). Clé `discord_token` (DPAPI), propriétaire relié par code à 6 chiffres (`discord_owner_id`), seuls ses messages privés sont exécutés via `app.remote_command` (réponse renvoyée, confirmations par boutons Discord, réponse audio à un vocal, rappels poussés par `discordbot.push`). Journal : « USER (téléphone): », « CONFIRM (téléphone) ». Test : `tests/discord_check.py` (faux gateway + vrai Discord avec fausse clé).
- Écrire au lieu de parler : clic sur une bulle / « ✎ Écrire » / clic droit sur l'orbe / menu → `hud.ask_text` → `app.handle_typed` → même `app.process` que la voix ; confirmations par boutons Oui/Non (`app._ask_yes_no`) ; marche sans micro. Le journal note « USER (écrit): ».
- Design : `hud.py` = orbe animée (veille / écoute / analyse / réfléchit = l'IA / tool = action en cours avec son nom / parle / error = rouge 4 s ; le cerveau prévient via `brain.on_status`, bulles arrondies), `settings.py` = Réglages en cartes, `app.py:splash` = écran de démarrage. Logo, icône et icône de notification sont générés par `python assets/make_icons.py` (ne pas les retoucher à la main). DA : nuit #03060C, cyan #29D8FF, or #FFB547, plasma #E8FBFF.
- Reconnaissance de voix : modèle WeSpeaker téléchargé dans `%APPDATA%\Jarvis\models\voiceid`, empreinte dans `%APPDATA%\Jarvis\voix.npy` (jamais envoyée). Seuil 0,30 mesuré sur 30 voix réelles (`voice_id_threshold` dans config.json). Le clic sur l'orbe / Ctrl+Alt+J ne vérifie pas la voix. Le journal note « voix : ressemblance X » et « voix non reconnue ».
- Journal de l'utilisateur : `%APPDATA%\Jarvis\jarvis.log`, `update.log`, `a_corriger.jsonl`. « Regarde le journal » = lire les dernières lignes USER / JARVIS / outil / clic précis / WARNING / ERROR.
- Rapports d'erreurs anonymes : table `public.jarvis_reports` du projet Supabase « IB Club Project » `hbrxznveswjaegnlmwab` (types echec_outil, incompris, exception, correction ; le public peut seulement ajouter, jamais lire). L'ancien projet `jkecsanrqktnrsibyiod` a été supprimé le 16/12/2026. Ne touche à AUCUNE autre table : elles appartiennent à la compta d'IB Club.

## Chaîne de travail (obligatoire)
1. Modifier le code.
2. `python -m py_compile jarvis/*.py` puis `python tests/test_core.py` → doit afficher « TOUS LES TESTS OK ». Toute correction ajoute un test (la phrase d'origine dans CASES, ou un test dédié).
3. Augmenter le dernier chiffre de `__version__` dans `jarvis/__init__.py` (c'est ce qui déclenche une release).
4. Commit + push sur `main`. Le workflow `.github/workflows/release.yml` teste (dont `tests/ui_check.py` : vrai clic dans une appli Chrome, `tests/stt_check.py`, `tests/pc_check.py` : vrais outils PC, `tests/voiceid_check.py` : vraie reconnaissance de voix), construit l'exe x64 et ARM64, fait l'auto-test `--selftest`, puis publie la release. Attendre qu'il soit vert avant d'annoncer quoi que ce soit.
   Sur une autre branche que `main`, `.github/workflows/check.yml` fait les mêmes tests réels sur Windows (+ captures des Réglages, de l'orbe dans chaque état et de l'écran de démarrage) SANS rien publier : artefacts « captures » et « Jarvis-Windows-test ».
   Installateur : `installer/jarvis.iss` (Inno Setup, sans droits admin, toujours dans `%LOCALAPPDATA%\Programs\Jarvis`, AppId `JarvisAssistant`) → `Jarvis-Setup.exe`, testé pour de vrai par `tests/setup_check.py` (installer, réinstaller par-dessus un Jarvis ouvert, désinstaller). Lien permanent : `releases/latest/download/Jarvis-Setup.exe`. Les mises à jour restent faites avec `Jarvis-Windows.zip` ; `updater.sync_installed_version` corrige la version affichée par Windows.
5. Les PC se mettent à jour seuls au démarrage (SHA256, auto-test du nouvel exe, retour arrière si échec).

## Pièges déjà rencontrés
- Le PC de Tomas est un Intel x64 (pas ARM) : l'asset ARM64 s'appelle `.pkg` exprès pour ne jamais être pris par un PC x64.
- `uiautomation` rend le processus « DPI aware » : il tourne dans un processus séparé (`--uiclick`), sinon l'orbe du HUD saute au milieu de l'écran.
- Les applis web installées depuis Chrome (YouTube Music) sont des raccourcis `.lnk` avec `--app-id=` ; l'accessibilité de Chrome doit être « réveillée » (`uiclick.wake_chrome`).
- Les clics par la vision doivent passer en coordonnées physiques (affichage à 125/150 %).
- Ne jamais dire qu'une appli est introuvable sans avoir regardé ce que `scan_apps` a vraiment trouvé (le journal le note).
- Plus de correction automatique (décision de Tomas, 16/12/2026) : les rapports `jarvis_reports` sont lus et corrigés à la main, à sa demande.
