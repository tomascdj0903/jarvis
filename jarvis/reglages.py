"""Réglages : données communes (bulles d'aide, listes de choix, micros, diagnostic) et logique des nouvelles
fenêtres en verre (page web `web/reglages.html`, servie par `webui`). Sans tkinter : utilisable partout."""
import logging
import re
import socket
import threading
import time
import webbrowser
from pathlib import Path

import requests

from . import config, webui

log = logging.getLogger("jarvis")

LANGS = [("fr", "Français"), ("pt", "Português"), ("en", "English")]
ADDRESS = [("auto", "Automatique — selon le caractère"), ("tu", "Tutoiement — Jarvis te dit « tu »"),
           ("vous", "Vouvoiement — Jarvis vous dit « vous »")]
PERSOS = [("poli", "Poli — majordome classique, vouvoiement"),
          ("complice", "Complice — humour, taquin, tutoie si vous tutoyez"),
          ("cash", "Cash — du répondant, parle cru, vannes et gros mots s'il le faut")]
VOICES = [("fr-FR-HenriNeural", "Henri (homme, défaut)"), ("fr-FR-RemyMultilingualNeural", "Rémy (homme)"),
          ("fr-FR-DeniseNeural", "Denise (femme)"), ("fr-FR-VivienneMultilingualNeural", "Vivienne (femme)"),
          ("en-GB-RyanNeural", "Ryan (anglais britannique, façon film)")]
SERVICES = [("youtube", "YouTube"), ("youtube_music", "YouTube Music"), ("spotify", "Spotify (appli)"), ("deezer", "Deezer")]
PAUSES = [("normal", "Normalement"), ("slow", "Avec des pauses (Jarvis attend 2 s)"), ("very_slow", "Avec de longues pauses (Jarvis attend 3 s)")]
STTS = [("auto", "Auto : Groq, et locale si pas d'internet ou quota épuisé"),
        ("local", "Locale uniquement (rien n'est envoyé, puce IA ou processeur)"),
        ("groq", "Groq uniquement (en ligne)")]


# bulle « ? » de chaque réglage (clé = début du titre du réglage)
AIDE = {
    "ENTRAÎNER JARVIS": "Jarvis dit une phrase, tu la répètes à ta façon : rien à lire. Il apprend comment TU dis « Hey Jarvis » et "
                        "retient les mots qu'il entend mal chez toi. Aussi à la voix : « entraîne-toi à ma voix ». Tout reste sur ce PC.",
    "JE PARLE": "Si Jarvis te coupe la parole quand tu cherches tes mots, choisis « Avec des pauses ». L'entraînement à ta voix "
                "le règle tout seul. Jarvis répond alors un peu moins vite.",
    "MES MOTS": "Les noms propres que Jarvis écrit mal (un ami, un serveur Discord, un artiste, un jeu) : écris-les ici, il les "
                "reconnaîtra mieux à l'oral. Pas de mot de passe ni d'adresse.",
    "CLÉ GROQ": "C'est le cerveau de Jarvis (gratuit). « Obtenir » → connectez-vous avec Google → « Create API Key » "
                "→ copiez la clé (gsk_…) ici, puis « Tester ». Chaque personne a SA clé : elle reste chiffrée sur ce PC.",
    "CLÉS DE SECOURS": "Facultatif. Si Groq est saturé (trop de questions dans la minute), Jarvis passe tout seul sur "
                       "Gemini (gratuit, compte Google). Recommandé : ça évite les « je n'arrive pas à réfléchir ».",
    "CODE SECRET DU T": "Facultatif, 4 chiffres ou plus. Si quelqu'un prend ton téléphone, il ne pourra ni lire tes mails, ton agenda ou "
                         "ton écran, ni éteindre le PC sans ce code. Vol ou perte : dis « oublie mon téléphone » à ton PC.",
    "CADEAU": "Pour offrir Jarvis : remplis avec SES infos à lui (son prénom, SA clé créée avec son compte). Le "
              "dossier créé sur le Bureau va sur une clé USB ; chez lui, tout est réglé dès l'installation.",
    "COMMENT DOIS-JE": "Le nom que Jarvis utilise pour vous parler : votre prénom, « Monsieur », « Boss »…",
    "VOTRE VILLE": "Pour la météo. Laissez vide : Jarvis devine la ville d'après la connexion internet.",
    "LANGUE": "La langue dans laquelle Jarvis vous répond.",
    "TUTOIEMENT": "« Tu » ou « vous » : pour les réponses de l'IA comme pour les phrases toutes faites. "
                  "Automatique = selon le caractère (« Poli » vouvoie, les autres suivent votre façon de parler).",
    "CARACTÈRE": "Le ton de Jarvis. « Cash » vanne et peut parler cru ; « Poli » vouvoie comme un majordome.",
    "MOT DE RÉVEIL": "Le mot qui réveille Jarvis. « Hey Jarvis » est le plus fiable. Vous pouvez taper un autre nom "
                     "(« Ordinateur », « Vendredi »…) puis « Tester » : petit modèle hors ligne téléchargé une fois. "
                     "« Jarvis » au début d'une phrase marche toujours.",
    "SIGNALER UN PROBLÈME": "Envoie les dernières lignes du journal de Jarvis (ce qu'il a entendu, fait, et les "
                            "erreurs), avec votre message. Clés, mots de passe, mails et numéros sont masqués avant "
                            "l'envoi. Vous pouvez aussi dire « Jarvis, signale un problème ».",
    "RECONNAÎTRE MA VOIX": "Jarvis apprend votre voix en 20 secondes et ignore ensuite la télé, les vidéos et les "
                           "autres personnes. L'empreinte reste sur ce PC, jamais envoyée.",
    "TRANSCRIPTION": "Comment Jarvis transforme votre voix en texte. « Auto » est le meilleur choix : en ligne quand "
                     "c'est possible, sur le PC sinon.",
    "VOIX DE JARVIS": "La voix avec laquelle Jarvis parle. « Écouter » pour l'essayer.",
    "OÙ LANCER": "Le site ou l'appli utilisé quand vous dites « mets du… » sans préciser où.",
    "DOMICILE": "Votre adresse, pour « combien de temps pour aller au lycée ? ». Chiffrée sur ce PC.",
    "TRAVAIL": "Adresse du travail, pour les temps de trajet. Facultatif.",
    "ÉCOLE": "Adresse du collège, lycée ou de la fac : « comment je vais à l'école en bus ? ».",
    "AUTRES LIEUX": "Un lieu par ligne, sous la forme « nom = adresse ». Ex. : « piscine = 3 rue du Port, Nice ».",
    "ADRESSE MAIL": "La boîte que Jarvis lit quand vous demandez « j'ai des nouveaux mails ? ». Lecture seule : il "
                    "n'envoie et n'efface jamais rien.",
    "MOT DE PASSE D'APPLICATION": "PAS votre mot de passe habituel : un code spécial de 16 lettres. Gmail : « Créer » → "
                                  "nom « Jarvis » → copiez le code. Il faut la validation en 2 étapes de Google.",
    "AGENDA": "Google Agenda : « Ouvrir » → votre agenda à gauche → ⋮ → « Paramètres et partage » → tout en bas, "
              "« Adresse secrète au format iCal » → copiez. Lecture seule.",
    "EMPLOI DU TEMPS PRONOTE": "Le lien iCal de votre emploi du temps. Pronote (site ou appli) → « Emploi du temps » → "
                               "icône iCal (calendrier) → « Copier le lien ». Si l'icône n'existe pas, votre "
                               "établissement ne l'a pas activée : demandez-la à la vie scolaire.",
    "CLÉ DU PLANNING DES COURS": "La clé personnelle donnée par votre professeur (elle commence par pp_). Elle sert "
                                 "seulement à voir vos créneaux, réserver ou annuler VOTRE cours et lire vos notions "
                                 "pour réviser. Chiffrée sur ce PC.",
    "ADRESSE DE LA PAGE DES DEVOIRS": "Le lien de la page « Mes devoirs » de Planning partagé. Jarvis l'envoie chaque "
                                      "jour sur Discord à l'heure choisie.",
}


STEPS = ["Bienvenue", "Cerveau", "Micro", "Mot de réveil", "Voix"]  # premier lancement guidé
EXEMPLES = ["« Hey Jarvis, ouvre Discord »", "« Mets du Stromae »", "« Rappelle-moi dans 20 minutes de sortir le linge »",
            "« Quel temps fait-il demain ? »", "« Qu'est-ce que tu sais faire ? »"]


def check_key(key: str):
    """(ok, message, joignable) : la clé Groq est-elle acceptée ?"""
    key = (key or "").strip()
    if not key:
        return False, "Collez votre clé (elle commence par gsk_).", True
    try:
        r = requests.get("https://api.groq.com/openai/v1/models", timeout=10, headers={"Authorization": f"Bearer {key}"})
    except Exception as e:
        return False, f"Pas d'internet ? ({e.__class__.__name__})", False
    if r.ok:
        return True, "✓ Clé valide.", True
    return False, f"✗ Clé refusée ({r.status_code}) : recopiez-la en entier.", True


def _aide(title):
    t = title.upper()
    return next((v for k, v in AIDE.items() if t.startswith(k)), None)


def list_mics():
    """[(index, nom)] des micros d'entrée, sans doublons d'API audio."""
    import sounddevice as sd
    out, seen = [], set()
    try:
        apis = sd.query_hostapis()
        pref = next((i for i, a in enumerate(apis) if "MME" in a["name"]), None)
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0 and (pref is None or d["hostapi"] == pref):
                name = d["name"].strip()
                if name not in seen and "mappeur" not in name.lower() and "mapper" not in name.lower():
                    seen.add(name)
                    out.append((i, name))
    except Exception:
        pass
    return out


def checks(cfg):
    """Diagnostic : [(ok, libellé, action_texte, action_fn)]."""
    res = []
    try:
        socket.create_connection(("api.groq.com", 443), timeout=4).close()
        res.append((True, "Connexion internet", None, None))
    except OSError:
        res.append((False, "Pas d'accès internet (l'IA et la voix en ont besoin)", None, None))
    mics = list_mics()
    res.append((bool(mics), f"Micros détectés : {len(mics)}" if mics else "Aucun micro détecté",
                "Réglages micro Windows", lambda: webbrowser.open("ms-settings:privacy-microphone")))
    from . import actions
    if not actions._APPS:
        actions.scan_apps()
    has_spotify = any("spotify" in k for k in actions._APPS)
    res.append((has_spotify, "Spotify installé" if has_spotify else "Spotify non installé (facultatif)",
                None if has_spotify else "Installer Spotify",
                None if has_spotify else (lambda: webbrowser.open("ms-windows-store://pdp/?productid=9NCBCSZSJRSB"))))
    try:  # IA locale de secours (sans internet), facultative
        tags = requests.get("http://127.0.0.1:11434/api/tags", timeout=1).json().get("models", [])
        names = [m["name"] for m in tags if "embed" not in m.get("name", "")]
        res.append((bool(names), f"IA locale Ollama prête ({names[0]}) : secours sans internet" if names
                    else "Ollama installé mais sans modèle (ex. : ollama pull qwen2.5:3b)", None, None))
    except Exception:
        res.append((False, "IA locale Ollama non installée (facultatif : secours sans internet)", "Installer Ollama",
                    lambda: webbrowser.open("https://ollama.com/download")))
    return res




# ---------------------------------------------------------------------------------------------------------------
# Nouvelle fenêtre Réglages (page web en verre). Toute la logique tourne ici, dans le processus de Jarvis.
# ---------------------------------------------------------------------------------------------------------------
TEXT_KEYS = ["groq_api_key", "gemini_api_key", "openrouter_api_key", "user_name", "home_city", "home_address",
             "work_address", "school_address", "other_places", "mail_address", "mail_password", "agenda_url",
             "pronote_url", "discord_token", "devoirs_url", "devoirs_time", "cours_key", "wake_word", "my_words", "phone_code"]
CHOICE_KEYS = {"language": LANGS, "address": ADDRESS, "personality": PERSOS, "voice": VOICES, "music_service": SERVICES, "stt_engine": STTS, "speech_pause": PAUSES}
BOOL_KEYS = {"_autostart": True, "show_idle_orb": True, "conversation_mode": True, "duck_music": True,
             "morning_briefing": True, "discord_push": True, "devoirs_push": True, "log_utterances": False,
             "pause_when_locked": True, "send_reports": True, "send_journal_auto": True, "ollama_first": True, "track_usage": True, "index_files": True,
             "calm_ui": False, "private_to_all": False, "quiet_night": True}
DEFAULTS = {"language": "fr", "address": "auto", "personality": "cash", "voice": "fr-FR-HenriNeural", "music_service": "youtube",
            "stt_engine": "auto", "speech_pause": "normal"}


class _Ctx:
    cfg = None
    first_run = False
    on_done = None  # fonction(saved: bool), appelée une seule fois
    window = None
    stream = None
    level = 0.0
    device = None
    discord_app = None
    finished = False


ctx = _Ctx()


def sens_from_threshold(t):
    return max(1, min(10, round((0.75 - float(t)) / 0.06)))


def threshold_from_sens(s):
    return round(0.75 - max(1, min(10, int(s))) * 0.06, 2)


def state(cfg, first_run=False):
    """Tout ce que la page doit afficher au départ."""
    from . import __version__, wake
    v = {k: cfg.get(k, "") or "" for k in TEXT_KEYS}
    v["wake_word"] = wake.current(cfg)
    v["devoirs_time"] = v["devoirs_time"] or "17:30"
    v.update({k: bool(cfg.get(k, d)) for k, d in BOOL_KEYS.items()})
    v.update({k: cfg.get(k) or DEFAULTS[k] for k in CHOICE_KEYS})
    v["sens"] = sens_from_threshold(cfg.get("wake_threshold", 0.35))
    v["input_device"] = cfg.get("input_device")
    voice_ok = stt_ok = False
    try:
        from . import voiceid
        voice_ok = bool(voiceid.active())
    except Exception:
        pass
    try:
        from . import stt_local
        stt_ok = bool(stt_local.ready())
    except Exception:
        pass
    try:
        mics = [list(m) for m in list_mics()]
    except Exception:  # pas de pilote audio
        mics = []
    return {"values": v, "version": __version__, "first_run": first_run,
            "lists": {k: [list(x) for x in lst] for k, lst in CHOICE_KEYS.items()},
            "mics": mics, "wakes": list(wake.CHOICES), "aide": AIDE,
            "voice_learned": voice_ok, "stt_ready": stt_ok, "discord": discord_status(cfg),
            "ollama_ready": bool(cfg.get("ollama_ready"))}


def apply_values(cfg, v):
    """Met les valeurs de la page dans la config (mêmes règles que l'ancienne fenêtre). Renvoie un message d'erreur."""
    if not config.has_brain(dict(cfg, **{k: v[k] for k in ("groq_api_key", "gemini_api_key", "openrouter_api_key")
                                          if k in v})):
        return "Il faut au moins un cerveau : une clé Groq ou Gemini, ou Ollama sur ce PC (bouton « Guide »)."
    cfg.update(parse_values(v))
    return None


def parse_values(v):
    """Les valeurs de la page, vérifiées et converties (aussi pour le mode cadeau). Renvoie un dict."""
    new = {k: str(v.get(k, "") or "").strip() for k in TEXT_KEYS if k in v}
    for k, d in (("user_name", "Monsieur"), ("devoirs_time", "17:30"), ("wake_word", "Hey Jarvis")):
        if k in new:
            new[k] = new[k] or d
    if "mail_password" in new:  # seulement ce que la page a envoyé : un champ absent effaçait le mot de passe des mails
        new["mail_password"] = re.sub(r"\s+", "", new["mail_password"])
    for k, lst in CHOICE_KEYS.items():
        if k in v:
            new[k] = v[k] if v[k] in [c for c, _ in lst] else DEFAULTS[k]
    for k in BOOL_KEYS:
        if k in v:
            new[k] = bool(v[k])
    if "sens" in v:
        new["wake_threshold"] = threshold_from_sens(v["sens"])
    if "input_device" in v:
        d = v["input_device"]
        new["input_device"] = None if d in (None, "", -1, "-1") else int(d)
    return new


def discord_status(cfg, token=None):
    try:
        from . import discordbot
        owner = cfg.get("discord_owner_name") or cfg.get("discord_owner_id")
        if not ((token or "").strip() or cfg.get("discord_token")):
            return {"msg": "Pas encore configuré.", "tone": "info"}
        if owner:
            return {"msg": f"✓ Relié au compte Discord « {owner} » · bot : {discordbot.status()}", "tone": "ok"}
        return {"msg": f"Bot : {discordbot.status()} · aucun téléphone relié.", "tone": "info"}
    except Exception as e:
        return {"msg": f"Discord indisponible : {e}", "tone": "err"}


# ---- micro (vu-mètre de la page et de l'orbe) ----
def start_meter(device=None):
    stop_meter()
    ctx.device = device
    try:
        import numpy as np
        import sounddevice as sd

        def cb(data, frames, t, status):
            ctx.level = min(1.0, float(np.sqrt(np.mean(data.astype(np.float32) ** 2))) / 3000)
        ctx.stream = sd.InputStream(device=device, samplerate=16000, channels=1, dtype="int16", callback=cb)
        ctx.stream.start()
        ctx.level = 0.0
    except Exception:
        ctx.stream, ctx.level = None, -1


def stop_meter():
    if ctx.stream:
        try:
            ctx.stream.close()
        except Exception:
            pass
    ctx.stream = None


def _dev(v):
    d = v.get("input_device")
    return None if d in (None, "", -1, "-1") else int(d)


def _cfgv(v):
    """La config avec les valeurs en cours de saisie (pour « Tester » avant d'enregistrer)."""
    c = dict(ctx.cfg or {})
    tmp = dict(c)
    try:
        apply_values(tmp, dict(v, groq_api_key=v.get("groq_api_key") or "x"))
    except Exception:
        pass
    tmp["groq_api_key"] = str(v.get("groq_api_key", c.get("groq_api_key", ""))).strip()
    return tmp


# ---- actions des boutons ----
def _test_key(v, up):
    ok, msg, _ = check_key(v.get("groq_api_key", ""))
    return ok, msg


def _test_gemini(v, up):
    from . import gemini
    from .brain import TOOLS  # le test envoie les mêmes outils qu'une vraie demande
    return gemini.check(v.get("gemini_api_key", ""), TOOLS)


def _test_mic(v, up):
    import numpy as np
    import sounddevice as sd
    dev = _dev(v)
    stop_meter()
    try:
        up("● Parlez maintenant… (3 s)")
        rec = sd.rec(int(3 * 16000), samplerate=16000, channels=1, dtype="int16", device=dev)
        sd.wait()
        peak = int(np.abs(rec).max())
        up("▶ Réécoute…")
        sd.play(rec, 16000)
        sd.wait()
        if peak < 300:
            return False, "✗ Presque rien capté : essayez un autre micro"
        return True, "✓ Ce micro fonctionne"
    except Exception as e:
        return False, f"✗ Micro inutilisable ({e.__class__.__name__})"
    finally:
        start_meter(dev)


def _test_voice(v, up):
    from .voice import Voice
    fake = type("V", (), {})()
    fake.cfg = dict(ctx.cfg or {}, voice=v.get("voice") or DEFAULTS["voice"])
    fake.speaking, fake.stop_speech = threading.Event(), threading.Event()
    fake.on_state = lambda *a: None
    name = str(v.get("user_name") or "Monsieur").strip()
    Voice.speak(fake, f"Bonjour {name}. Je suis Jarvis, à votre service.")
    return True, "▶ Voix jouée."


def _setup_stt(v, up):
    from . import stt_local
    import numpy as np
    if not stt_local.ready():
        stt_local.download(lambda p: up(f"Téléchargement du modèle Whisper (~75 Mo)… {int(p * 100)} %"))
    t0 = time.time()
    stt_local.transcribe_pcm(np.zeros(16000, dtype=np.int16))
    return True, (f"✓ Transcription locale prête — moteur : {stt_local.engine_name()} — "
                  f"{int((time.time() - t0) * 1000)} ms pour 1 s d'audio.")


def _learn_voice(v, up):
    import numpy as np
    import sounddevice as sd
    from . import voiceid
    dev = _dev(v)
    stop_meter()
    try:
        if not voiceid.ready():
            voiceid.download(lambda p: up(f"Téléchargement du modèle de voix (~26 Mo)… {int(p * 100)} %"))
        clips = []
        for i, line in enumerate(voiceid.LINES, 1):
            up(f"Phrase {i}/3 — préparez-vous à lire :\n« {line} »")
            time.sleep(1.5)
            up(f"● Phrase {i}/3 — LISEZ À VOIX HAUTE :\n« {line} »")
            rec = sd.rec(int(5 * 16000), samplerate=16000, channels=1, dtype="int16", device=dev)
            sd.wait()
            clips.append(np.asarray(rec).ravel())
        up("Analyse de votre voix…")
        voiceid.enroll(clips)
        return True, "✓ Voix apprise : Jarvis n'obéit plus qu'à vous (un clic sur l'orbe marche toujours)."
    except Exception as e:
        return False, f"✗ {str(e)[:1].upper() + str(e)[1:]}. Réessayez."
    finally:
        start_meter(dev)


def _forget_voice(v, up):
    from . import voiceid
    had = voiceid.forget()
    return True, ("Voix oubliée : tout le monde peut de nouveau commander Jarvis." if had
                  else "Aucune voix n'était apprise.")


def _test_discord(v, up):
    from . import discordbot
    ok, msg, info = discordbot.check_token(str(v.get("discord_token", "")).strip())
    ctx.discord_app = info["id"] if ok else None
    return ok, msg + (" Étape suivante : « Inviter le bot »." if ok else "")


def _invite_discord(v, up):
    from . import discordbot
    if not ctx.discord_app:
        ok, msg = _test_discord(v, up)
        if not ok:
            return ok, msg
    webbrowser.open(discordbot.invite_url(ctx.discord_app))
    return True, "Page d'invitation ouverte dans le navigateur."


def _pair_discord(v, up):
    from . import discordbot
    tok = str(v.get("discord_token", "")).strip()
    if not tok:
        return False, "Collez d'abord la clé du bot, puis « Tester »."
    cfg = ctx.cfg
    cfg.update(discord_token=tok, discord_owner_id="", discord_owner_name="")  # relier = remplacer l'ancien compte
    discordbot.ensure(cfg, tok)  # le bot se connecte tout de suite pour recevoir le code
    code = discordbot.new_code(cfg)
    return True, {"code": f"{code[:3]} {code[3:]}",
                  "msg": f"Dans Discord : cliquez sur votre bot → Message → envoyez ce code "
                         f"(valable {discordbot.CODE_MINUTES} min)."}


def _unlink_discord(v, up):
    from . import discordbot
    discordbot.unlink(ctx.cfg)
    return True, "Téléphone délié : le bot n'obéit plus à personne."


def _test_mail(v, up):
    from . import mail
    ok, msg = mail.check(_cfgv(v))
    return ok, msg[:160]


def _test_agenda(v, up):
    from . import agenda
    ok, msg = agenda.check(_cfgv(v), only="agenda_url")
    return ok, msg[:160]


def _test_pronote(v, up):
    from . import agenda
    ok, msg = agenda.check(_cfgv(v), only="pronote_url")
    return ok, msg[:160]


def _test_places(v, up):
    from . import trajet
    ok, msg = trajet.check(_cfgv(v))
    return ok, msg[:220]


def _test_devoirs(v, up):
    from . import devoirs
    ok, msg = devoirs.send_now(_cfgv(v))
    return ok, msg[:220]


def _test_cours(v, up):
    from . import cours
    ok, msg = cours.check(_cfgv(v))
    return ok, msg[:200]


def _test_wake(v, up):
    from . import wake
    name = str(v.get("wake_word", "")).strip() or "Hey Jarvis"
    up(f"Préparation de « {name} »… (1re fois : téléchargement d'environ 40 Mo)")
    ok, msg = wake.check(ctx.cfg or {}, name)
    return ok, msg[:220]


def _send_journal(v, up):
    from . import feedback
    return feedback.send_journal(ctx.cfg or {}, str(v.get("message", "")).strip())


def _clear_log(v, up):
    for h in logging.getLogger().handlers:
        try:
            h.flush(); h.stream.seek(0); h.stream.truncate()
        except Exception:
            pass
    try:
        if config.LOG_FILE.stat().st_size > 4096:  # journal pas ouvert à cet instant : vidé directement
            open(config.LOG_FILE, "w", encoding="utf-8").close()
    except OSError:
        pass
    for f in config.APP_DIR.glob("jarvis.log*"):
        try:
            if f.name != "jarvis.log":
                f.unlink()
        except OSError:
            pass
    return True, "Journal effacé."


_CHECK_ACTIONS = []


def _checks(v, up):
    res = checks(ctx.cfg or {})
    _CHECK_ACTIONS[:] = [fn for _, _, _, fn in res]
    return True, {"items": [{"ok": ok, "text": txt, "action": act if fn else None, "i": i}
                            for i, (ok, txt, act, fn) in enumerate(res)]}


ACTIONS = {"test_key": _test_key, "test_gemini": _test_gemini, "test_mic": _test_mic, "test_voice": _test_voice,
           "setup_stt": _setup_stt, "learn_voice": _learn_voice, "forget_voice": _forget_voice,
           "test_discord": _test_discord, "invite_discord": _invite_discord, "pair_discord": _pair_discord,
           "unlink_discord": _unlink_discord, "test_mail": _test_mail, "test_agenda": _test_agenda,
           "test_pronote": _test_pronote, "test_places": _test_places, "test_devoirs": _test_devoirs,
           "test_cours": _test_cours, "test_wake": _test_wake, "send_journal": _send_journal,
           "clear_log": _clear_log, "checks": _checks}
LINKS = {"groq": "https://console.groq.com/keys", "gemini": "https://aistudio.google.com/apikey",
         "openrouter": "https://openrouter.ai/settings/keys", "apppasswords": "https://myaccount.google.com/apppasswords",
         "calendar": "https://calendar.google.com/calendar/r/settings",
         "discord": "https://discord.com/developers/applications", "transitous": "https://transitous.org/sources/",
         "osm": "https://www.openstreetmap.org/copyright", "ollama": "https://ollama.com/download/windows"}


@webui.route("reglages/state")
def _r_state(body):
    if ctx.cfg is None:
        return {"error": "fermé"}
    st = state(ctx.cfg, ctx.first_run)
    start_meter(st["values"]["input_device"])
    return st


@webui.route("reglages/level")
def _r_level(body):
    return {"level": round(ctx.level, 3)}


@webui.route("reglages/mic")
def _r_mic(body):
    start_meter(_dev(body))
    return {"ok": ctx.stream is not None}


@webui.route("reglages/action")
def _r_action(body):
    name = str(body.get("name", ""))
    fn = ACTIONS.get(name)
    if not fn or ctx.cfg is None:
        return {"error": "inconnu"}
    v = body.get("values") or {}
    return {"job": webui.job(lambda up: fn(v, up))}


@webui.route("reglages/open")
def _r_open(body):
    what = str(body.get("what", ""))
    if what == "folder":
        import os
        os.startfile(str(config.APP_DIR))  # noqa: S606 (Windows)
    elif what.startswith("check:"):
        i = int(what[6:])
        if 0 <= i < len(_CHECK_ACTIONS) and _CHECK_ACTIONS[i]:
            _CHECK_ACTIONS[i]()
    elif what in LINKS:
        webbrowser.open(LINKS[what])
    return {"ok": True}


# outils de l'onglet PC (avant dans le menu de l'icône) : fonctions fournies par app.py
TOOLS = {"export": lambda: export_settings(), "import": lambda: import_settings()}  # nom -> fonction() (+ app.py)
# exporter / importer ses réglages (nouveau PC, ou les donner à un proche) : JAMAIS les clés ni les adresses
EXPORT_SKIP = set(config.SECRETS) | {"install_id", "input_device", "discord_owner_id", "discord_owner_name",
                                     "ollama_ready", "ollama_model", "ollama_url", "user_name", "accueil_vu",
                                     "allowed_folders", "cadeau_id", "cadeau_sel", "cadeau_passe"}


def export_file():
    return Path(config.known_folder("Documents") or Path.home()) / "Jarvis-reglages.json"


def export_settings(cfg=None):
    import json
    cfg = cfg if cfg is not None else (ctx.cfg or config.load())
    data = {k: v for k, v in cfg.items() if k in config.DEFAULTS and k not in EXPORT_SKIP and not k.startswith("_")}
    f = export_file()
    config.write_json(f, {"jarvis_reglages": 1, "values": data}, backup=False)
    return f"Réglages exportés (sans clés ni adresses) dans Documents › {f.name}."


def import_settings(cfg=None):
    import json
    cfg = cfg if cfg is not None else (ctx.cfg or config.load())
    f = export_file()
    try:
        data = json.loads(f.read_text(encoding="utf-8")).get("values", {})
    except (OSError, ValueError, AttributeError):
        return f"Impossible : mettez le fichier {f.name} dans Documents, puis réessayez."
    keep = {k: config.fits(k, v) for k, v in data.items() if k in config.DEFAULTS and k not in EXPORT_SKIP}
    keep = {k: v for k, v in keep.items() if v is not None}
    cfg.update(keep)
    config.save(cfg)
    return f"{len(keep)} réglages importés. Fermez et rouvrez les Réglages pour les voir."


TOOL_MSG = {"update": "Recherche d'une mise à jour…", "rescan": "Réindexation des applications lancée.",
            "macros": "Fichier des macros ouvert.", "journal": "Journal ouvert.", "rollback": "", "uninstall": ""}


@webui.route("reglages/outil")
def _r_outil(body):
    what = str(body.get("what", ""))
    fn = TOOLS.get(what)
    if not fn:
        return {"error": True, "msg": "Indisponible ici."}
    try:
        res = fn()
    except Exception as e:
        log.exception("outil %s", what)
        return {"error": True, "msg": f"Impossible : {e}"}
    if isinstance(res, str) and res:  # réponse à montrer dans les Réglages (ex. « Jarvis est à jour »)
        return {"msg": res, "error": res.startswith("Impossible")}
    return {"msg": TOOL_MSG.get(what, "")}


@webui.route("reglages/discord")
def _r_discord(body):
    cfg = ctx.cfg or {}
    paired = bool(cfg.get("discord_owner_id")) and not cfg.get("_discord_code")
    return dict(discord_status(cfg, body.get("token")), paired=paired)


def _finish(saved):
    if ctx.finished:
        return
    ctx.finished = True
    stop_meter()
    w, cb = ctx.window, ctx.on_done
    if w:
        w.close()
    if cb:
        cb(saved)


@webui.route("reglages/save")
def _r_save(body):
    err = apply_values(ctx.cfg, body.get("values") or {})
    if err:
        return {"ok": False, "msg": err}
    config.save(ctx.cfg)
    try:  # index des fichiers : décoché -> tout ce qui a été appris est effacé ; coché -> analyse lancée
        from . import fichiers
        fichiers.start(ctx.cfg) if ctx.cfg.get("index_files", True) else fichiers.forget_all()
    except Exception:
        log.exception("index des fichiers")
    log.info("réglages enregistrés (fenêtre en verre)")
    threading.Timer(0.6, _finish, args=(True,)).start()  # le temps de montrer « Enregistré ✓ »
    return {"ok": True}


@webui.route("reglages/cancel")
def _r_cancel(body):
    _finish(False)
    return {"ok": True}


def open_window(cfg, first_run=False, on_done=None, on_fail=None, onglet=None):
    """Ouvre les Réglages en verre. Déjà ouverts : on les remet devant. on_fail : pas de fenêtre web possible."""
    if ctx.window and ctx.window.alive() and not ctx.finished:
        ctx.window.front()
        return ctx.window
    ctx.cfg, ctx.first_run, ctx.on_done, ctx.finished = cfg, first_run, on_done, False

    def closed():  # croix de la fenêtre = Annuler
        _finish(False)

    def failed():
        ctx.finished = True
        stop_meter()
        if on_fail:
            on_fail()
    ctx.window = webui.open_window("reglages", "J.A.R.V.I.S. — " + ("Bienvenue" if first_run else "Réglages"),
                                   1200, 800, on_close=closed, on_fail=failed, maximized=True, **({"onglet": onglet} if onglet else {}))
    return ctx.window


from . import cerveau  # noqa: E402,F401  (routes « cerveau/* » des guides Groq / Gemini / Ollama)
from . import cadeau  # noqa: E402,F401  (route « cadeau/preparer » : Jarvis préconfiguré pour un proche)
