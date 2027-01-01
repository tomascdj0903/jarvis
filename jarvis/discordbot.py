"""Contrôler Jarvis depuis le téléphone, par un bot Discord personnel (messages privés).

Chaque utilisateur crée SON bot (discord.com/developers) ; la clé reste chiffrée sur son PC (DPAPI).
Jarvis va chercher les messages (connexion sortante) : rien à ouvrir sur la box ni le pare-feu.
Sécurité : le bot n'obéit qu'à UN compte Discord, relié une fois par un code à 6 chiffres affiché dans
les Réglages (5 essais, 10 minutes). Les autres comptes et les salons de serveur sont ignorés.
Client minimal maison (websocket-client + requests) : pas de dépendance compilée, marche aussi sur ARM."""
import json
import logging
import random
import re
import threading
import time
import uuid

import requests

from . import config

log = logging.getLogger("jarvis")
API = "https://discord.com/api/v10"
GATEWAY = "wss://gateway.discord.gg/?v=10&encoding=json"
INTENTS = 1 << 12           # DIRECT_MESSAGES (le contenu des messages privés est fourni sans intent privilégié)
CODE_MINUTES = 10
MAX_TRIES = 5
ASK_TIMEOUT = 60            # secondes pour répondre Oui / Non
FATAL = {4004: "Clé du bot refusée par Discord : vérifiez-la dans les Réglages.",
         4010: "Discord refuse la connexion (shard).", 4011: "Discord refuse la connexion (shard).",
         4012: "Version de Discord non prise en charge.", 4013: "Intents refusés par Discord.",
         4014: "Intents non autorisés : réglage du bot à vérifier."}
HELP = ("Écrivez-moi comme vous me parleriez : « éteins le PC », « mets du Stromae », « monte le son », "
        "« état du PC », « tous les soirs à 22h éteins l'ordi »… Messages vocaux acceptés. "
        "« écran » : je vous envoie une capture de l'écran du PC.")
HANDLER = None              # fourni par l'appli : handler(texte, ask) -> réponse ; ask(question) -> bool
BOT = None


def _headers(token):
    from . import __version__
    return {"Authorization": f"Bot {token.strip()}",
            "User-Agent": f"DiscordBot (https://github.com/tomascdj0903/jarvis, {__version__})"}


def check_token(token: str):
    """(ok, message, infos) — vérifie la clé du bot auprès de Discord."""
    token = (token or "").strip()
    if not token:
        return False, "Collez d'abord la clé du bot.", None
    try:
        r = requests.get(API + "/users/@me", headers=_headers(token), timeout=10)
    except Exception as e:
        return False, f"Discord injoignable ({e.__class__.__name__}).", None
    if r.status_code == 401:
        return False, "✗ Clé refusée par Discord.", None
    if not r.ok:
        return False, f"✗ Discord répond {r.status_code}.", None
    me = r.json()
    if not me.get("bot"):
        return False, "✗ Ce n'est pas une clé de bot.", None
    return True, f"✓ Bot « {me.get('username')} » prêt.", {"id": me["id"], "name": me.get("username", "")}


def invite_url(app_id: str) -> str:
    """Lien pour ajouter le bot à un serveur (Discord n'autorise les messages privés qu'entre membres d'un serveur)."""
    return f"https://discord.com/oauth2/authorize?client_id={app_id}&scope=bot&permissions=0"


def new_code(cfg) -> str:
    """Code de liaison à 6 chiffres, valable 10 minutes (et 5 essais)."""
    code = f"{random.SystemRandom().randrange(1000000):06d}"
    cfg.update(_discord_code=code, _discord_code_until=time.time() + CODE_MINUTES * 60, _discord_tries=0)
    config.save(cfg)
    return code


def unlink(cfg):
    cfg.update(discord_owner_id="", discord_owner_name="", _discord_code="")
    config.save(cfg)


def transcribe(cfg, audio: bytes, name="vocal.ogg", mime="audio/ogg") -> str:
    """Message vocal Discord (ogg) -> texte, avec Groq (accepte l'ogg tel quel)."""
    key = (cfg.get("groq_api_key") or "").strip()
    if not key:
        if (cfg.get("gemini_api_key") or "").strip():  # Gemini comprend aussi l'ogg
            from . import gemini
            return gemini.transcribe(cfg["gemini_api_key"], audio, cfg.get("language", "fr"), mime)
        raise RuntimeError("il faut une clé Groq ou Gemini pour les messages vocaux")
    for model in ("whisper-large-v3", "whisper-large-v3-turbo"):
        r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=30,
                          headers={"Authorization": f"Bearer {key}"}, files={"file": (name, audio, mime)},
                          data={"model": model, "language": cfg.get("language", "fr"), "temperature": "0"})
        if r.ok:
            return r.json().get("text", "").strip()
    raise RuntimeError(f"transcription refusée ({r.status_code})")


def screenshot_png() -> bytes:
    import io
    from PIL import ImageGrab
    img = ImageGrab.grab(all_screens=True)
    img.thumbnail((1920, 1920))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


class Bot:
    def __init__(self, cfg, token=None, handler=None, gateway=GATEWAY):
        self.cfg = cfg
        self.token = (token or cfg.get("discord_token") or "").strip()
        self.handler = handler
        self.gateway = gateway
        self.status = "démarrage…"
        self.user = None
        self.stop_ev = threading.Event()
        self.pending = {}      # nonce -> [Event, réponse]
        self.seq = None
        self.session = None
        self.resume_url = None
        self.ws = None
        self.thread = None

    # ---------------------------------------------------------------- REST
    def api(self, method, path, **kw):
        for _ in range(3):
            r = requests.request(method, API + path, headers=_headers(self.token), timeout=20, **kw)
            if r.status_code == 429:
                try:
                    wait = float(r.json().get("retry_after", 1))
                except Exception:
                    wait = 1.0
                time.sleep(min(5.0, wait))
                continue
            if r.status_code >= 400:
                log.warning("Discord %s %s : %s", method, path.split("?")[0], r.status_code)
            return r
        return r

    def send(self, channel, text, components=None):
        body = {"content": (text or "…")[:1990], "allowed_mentions": {"parse": []}}
        if components is not None:
            body["components"] = components
        r = self.api("POST", f"/channels/{channel}/messages", json=body)
        try:
            return r.json().get("id")
        except Exception:
            return None

    def send_file(self, channel, text, data: bytes, filename, mime="image/png"):
        payload = {"content": text[:1990], "attachments": [{"id": 0, "filename": filename}],
                   "allowed_mentions": {"parse": []}}
        self.api("POST", f"/channels/{channel}/messages",
                 data={"payload_json": json.dumps(payload)}, files={"files[0]": (filename, data, mime)})

    def send_voice(self, channel, text):
        """Réponse aussi en audio (quand on m'a parlé par message vocal)."""
        from .tts import tts_file
        from .util import speakable
        path, cached = tts_file((speakable(text) or text)[:900], self.cfg.get("voice") or "fr-FR-HenriNeural")
        if not path:
            return self.send(channel, text)
        try:
            with open(path, "rb") as fh:
                self.send_file(channel, text, fh.read(), "jarvis.mp3", "audio/mpeg")
        finally:
            import os
            from .tts import in_cache
            if not cached and not in_cache(path):  # jamais un fichier du cache
                try:
                    os.remove(path)
                except OSError:
                    pass

    def dm(self, text):
        """Message privé au propriétaire (rappels, tâches) — sans qu'il ait écrit d'abord."""
        owner = str(self.cfg.get("discord_owner_id") or "")
        if not owner:
            return False
        if not getattr(self, "_dm_channel", None):
            r = self.api("POST", "/users/@me/channels", json={"recipient_id": owner})
            try:
                self._dm_channel = r.json().get("id")
            except Exception:
                self._dm_channel = None
        if not self._dm_channel:
            return False
        return bool(self.send(self._dm_channel, text))

    def typing(self, channel):
        try:
            self.api("POST", f"/channels/{channel}/typing")
        except Exception:
            pass

    # ---------------------------------------------------------------- confirmations par boutons
    def ask(self, channel, question, timeout=ASK_TIMEOUT) -> bool:
        nonce = uuid.uuid4().hex[:12]
        ev = threading.Event()
        self.pending[nonce] = [ev, False]
        buttons = [{"type": 1, "components": [
            {"type": 2, "style": 3, "label": "Oui", "custom_id": f"oui:{nonce}"},
            {"type": 2, "style": 4, "label": "Non", "custom_id": f"non:{nonce}"}]}]
        try:
            mid = self.send(channel, question, buttons)
        except Exception:
            self.pending.pop(nonce, None)
            raise
        ok = ev.wait(timeout)
        ans = self.pending.pop(nonce, [None, False])[1]
        if not ok:
            if mid:
                self.api("PATCH", f"/channels/{channel}/messages/{mid}",
                         json={"content": f"{question}\n⏱ Pas de réponse : annulé.", "components": []})
            return False
        return bool(ans)

    def on_interaction(self, it):
        if it.get("type") != 3:  # clic sur un bouton
            return
        who = (it.get("user") or (it.get("member") or {}).get("user") or {}).get("id")
        cid = (it.get("data") or {}).get("custom_id", "")
        url = f"/interactions/{it['id']}/{it['token']}/callback"
        if not who or str(who) != str(self.cfg.get("discord_owner_id")):
            self.api("POST", url, json={"type": 4, "data": {"content": "Ce bouton n'est pas pour vous.", "flags": 64}})
            return
        choice, _, nonce = cid.partition(":")
        slot = self.pending.get(nonce)
        old = ((it.get("message") or {}).get("content") or "").split("\n")[0]
        if not slot:
            self.api("POST", url, json={"type": 7, "data": {"content": f"{old}\n(trop tard)", "components": []}})
            return
        slot[1] = choice == "oui"
        self.api("POST", url, json={"type": 7, "data": {
            "content": f"{old}\n→ {'Oui ✅' if slot[1] else 'Non ❌'}", "components": []}})
        slot[0].set()

    # ---------------------------------------------------------------- messages
    def on_message(self, m):
        a = m.get("author") or {}
        if a.get("bot") or m.get("guild_id"):  # messages privés uniquement, jamais ceux des bots
            return
        uid, ch = str(a.get("id")), m.get("channel_id")
        content = (m.get("content") or "").strip()
        owner = str(self.cfg.get("discord_owner_id") or "")
        if not owner:
            return self._pair(uid, a, ch, content)
        if uid != owner:
            log.warning("Discord : message d'un compte inconnu ignoré")
            return
        audio = next((x for x in m.get("attachments") or [] if str(x.get("content_type", "")).startswith("audio")), None)
        threading.Thread(target=self._handle, args=(ch, content, audio), daemon=True).start()

    def _pair(self, uid, author, ch, content):
        code = self.cfg.get("_discord_code") or ""
        digits = re.sub(r"\D", "", content)
        if not code or time.time() > float(self.cfg.get("_discord_code_until") or 0):
            self.send(ch, "Jarvis n'est relié à personne. Dans Jarvis : Réglages → Téléphone → « Relier mon "
                          "téléphone », puis envoyez-moi le code affiché.")
            return
        if digits == code:
            name = author.get("global_name") or author.get("username") or ""
            self.cfg.update(discord_owner_id=uid, discord_owner_name=name, _discord_code="")
            config.save(self.cfg)
            log.info("Discord : téléphone relié")
            self.send(ch, f"✅ Relié ! Je n'obéis plus qu'à vous sur Discord, {name}.\n" + HELP)
            return
        tries = int(self.cfg.get("_discord_tries") or 0) + 1
        self.cfg["_discord_tries"] = tries
        if tries >= MAX_TRIES:
            self.cfg["_discord_code"] = ""
            self.send(ch, "Trop d'essais : générez un nouveau code dans les Réglages de Jarvis.")
        else:
            self.send(ch, "Envoyez le code à 6 chiffres affiché dans Jarvis (Réglages → Téléphone).")
        config.save(self.cfg)

    def _handle(self, ch, text, audio):
        try:
            if audio:
                self.typing(ch)
                try:
                    data = requests.get(audio["url"], timeout=20).content
                    text = transcribe(self.cfg, data, audio.get("filename") or "vocal.ogg",
                                      audio.get("content_type") or "audio/ogg")
                except Exception as e:
                    self.send(ch, f"Je n'ai pas pu écouter ce message vocal : {e}.")
                    return
                if not text:
                    self.send(ch, "Je n'ai rien entendu dans ce message vocal.")
                    return
                self.send(ch, f"🎙️ « {text} »")
            t = re.sub(r"[^\w\s']", " ", text.lower()).strip()
            if not t:
                return
            if t in ("aide", "help", "start", "bonjour", "salut", "menu"):
                self.send(ch, HELP)
                return
            if re.fullmatch(r"(envoie |montre |fais )?(moi )?(l'|une |la )?(ecran|écran|capture( d'(ecran|écran))?|screenshot)", t):
                from . import verrou
                gate = verrou.phone_gate(self.cfg, text)
                if gate:  # code secret du téléphone : l'écran du PC est privé
                    self.send(ch, gate[0])
                    return
                self.typing(ch)
                self.send_file(ch, "Voici l'écran du PC.", screenshot_png(), "ecran.png")
                return
            if not self.handler:
                self.send(ch, "Jarvis démarre encore, réessayez dans quelques secondes.")
                return
            self.typing(ch)
            reply = self.handler(text, lambda q: self.ask(ch, q)) or "C'est fait."
            if audio:  # on m'a parlé : je réponds aussi à voix haute
                try:
                    self.send_voice(ch, reply)
                    return
                except Exception:
                    log.exception("Discord : réponse vocale")
            self.send(ch, reply)
        except Exception as e:
            log.exception("Discord : commande")
            try:
                self.send(ch, "Désolé, je n'ai pas réussi : " + ("internet ne répond pas." if isinstance(e, requests.RequestException) else
                                                                 f"un problème est survenu ({e.__class__.__name__})."))
            except requests.RequestException:
                pass

    # ---------------------------------------------------------------- connexion (gateway)
    def start(self):
        self.thread = threading.Thread(target=self.run, daemon=True, name="discord")
        self.thread.start()
        return self

    def stop(self):
        self.stop_ev.set()
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass

    def _send_ws(self, op, d):
        self.ws.send(json.dumps({"op": op, "d": d}))

    def run(self):
        delay = 2
        while not self.stop_ev.is_set():
            t0 = time.time()
            try:
                code = self._session()
            except Exception as e:
                log.warning("Discord : connexion perdue (%s)", e.__class__.__name__)
                code = None
            if code in FATAL:
                self.status = FATAL[code]
                log.warning("Discord : %s", self.status)
                return
            if self.stop_ev.is_set():
                break
            self.status = "hors ligne : nouvel essai…"
            if time.time() - t0 > 60:
                delay = 2  # la connexion marchait : on revient tout de suite (au bout de quelques heures, c'était 1 min de silence à chaque fois)
            self.stop_ev.wait(delay)
            delay = min(60, delay * 2)
        self.status = "arrêté"

    def _session(self):
        """Une connexion au gateway ; renvoie le code de fermeture (ou None)."""
        import websocket
        url = self.resume_url if (self.session and self.resume_url) else self.gateway
        ws = self.ws = websocket.create_connection(url, timeout=30, enable_multithread=True)
        try:
            op, data = ws.recv_data(control_frame=True)
            hello = json.loads(data)
            interval = hello["d"]["heartbeat_interval"] / 1000
            acked = {"ok": True}
            alive = threading.Event()

            def beat():
                if alive.wait(interval * random.random()):
                    return
                while not alive.is_set():
                    if not acked["ok"]:  # pas de réponse au battement précédent : connexion morte
                        try:
                            ws.close()
                        except Exception:
                            pass
                        return
                    acked["ok"] = False
                    try:
                        self._send_ws(1, self.seq)
                    except Exception:
                        return
                    if alive.wait(interval):
                        return
            threading.Thread(target=beat, daemon=True).start()
            if self.session:
                self._send_ws(6, {"token": self.token, "session_id": self.session, "seq": self.seq})
            else:
                self._send_ws(2, {"token": self.token, "intents": INTENTS,
                                  "properties": {"os": "windows", "browser": "jarvis", "device": "jarvis"}})
            ws.settimeout(None)
            try:
                while not self.stop_ev.is_set():
                    op, data = ws.recv_data(control_frame=True)
                    if op == 8:  # fermeture
                        code = int.from_bytes(data[:2], "big") if len(data) >= 2 else None
                        if code in (4007, 4009):  # session expirée : reconnexion complète
                            self.session = None
                        return code
                    if op != 1:
                        continue
                    p = json.loads(data)
                    if p.get("s") is not None:
                        self.seq = p["s"]
                    o, t, d = p.get("op"), p.get("t"), p.get("d")
                    if o == 11:
                        acked["ok"] = True
                    elif o == 1:
                        self._send_ws(1, self.seq)
                    elif o == 7:  # Discord demande de se reconnecter
                        return None
                    elif o == 9:  # session invalide
                        if not d:
                            self.session = self.seq = None
                        time.sleep(1 + random.random() * 4)
                        return None
                    elif o == 0:
                        self._dispatch(t, d)
            finally:
                alive.set()
        finally:
            try:
                ws.close()
            except Exception:
                pass

    def _dispatch(self, t, d):
        if t == "READY":
            self.session, self.resume_url = d.get("session_id"), d.get("resume_gateway_url")
            if self.resume_url:
                self.resume_url += "/?v=10&encoding=json" if "?" not in self.resume_url else ""
            self.user = d.get("user", {})
            self.status = f"connecté (bot « {self.user.get('username', '')} »)"
            log.info("Discord : %s", self.status)
        elif t == "RESUMED":
            self.status = f"connecté (bot « {(self.user or {}).get('username', '')} »)"
        elif t == "MESSAGE_CREATE":
            self.on_message(d)
        elif t == "INTERACTION_CREATE":
            threading.Thread(target=self.on_interaction, args=(d,), daemon=True).start()


def ensure(cfg, token=None):
    """(Re)démarre le bot si une clé est réglée ; l'arrête sinon. Renvoie le bot actif (ou None)."""
    global BOT
    token = (token if token is not None else cfg.get("discord_token") or "").strip()
    if BOT and BOT.token == token and not BOT.stop_ev.is_set() and BOT.thread and BOT.thread.is_alive():
        BOT.handler = HANDLER
        return BOT
    if BOT:
        BOT.stop()
        BOT = None
    if token:
        BOT = Bot(cfg, token, HANDLER).start()
    return BOT


def push(text) -> bool:
    """Prévient le téléphone (rappel arrivé, tâche qui se lance), si un téléphone est relié et le bot connecté."""
    try:
        if BOT and not BOT.stop_ev.is_set() and BOT.cfg.get("discord_owner_id") and BOT.cfg.get("discord_push", True):
            return BOT.dm(f"🔔 {text}")
    except Exception:
        log.exception("Discord : notification")
    return False


def send_owner(text) -> bool:
    """Message privé au propriétaire relié (devoirs du jour…), même si les notifications de rappels sont coupées."""
    try:
        if BOT and not BOT.stop_ev.is_set() and BOT.cfg.get("discord_owner_id"):
            return BOT.dm(text)
    except Exception:
        log.exception("Discord : envoi")
    return False


def status() -> str:
    if not BOT:
        return "désactivé"
    return BOT.status
