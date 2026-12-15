"""Bot Discord : vrai protocole WebSocket contre un faux gateway local, puis (option --real) vrai Discord.

Faux gateway : HELLO -> IDENTIFY (clé + intents) -> READY -> message privé -> réponse du bot ;
battement de cœur ; « reconnecte-toi » (op 7) -> RESUME sur l'adresse donnée par READY ;
fermeture 4004 (clé refusée) -> le bot s'arrête et l'explique.
--real : vraie API Discord avec une fausse clé -> refusée (401) et gateway fermé en 4004."""
import json
import sys
import threading
import time

sys.path.insert(0, ".")
from websockets.sync.server import serve  # noqa: E402

from jarvis import discordbot as D  # noqa: E402

D.config.save = lambda c: None
seen = {"conns": [], "beats": 0}
step = threading.Event()


def handler(ws):
    path = ws.request.path
    seen["conns"].append(path)
    ws.send(json.dumps({"op": 10, "d": {"heartbeat_interval": 300}}))
    first = json.loads(ws.recv(timeout=10))
    if not path.startswith("/resume"):
        assert first["op"] == 2, first
        assert first["d"]["token"] == "FAUX.TOKEN.TEST" and first["d"]["intents"] == 4096, first
        ws.send(json.dumps({"op": 0, "s": 1, "t": "READY", "d": {
            "session_id": "S1", "resume_gateway_url": f"ws://127.0.0.1:{PORT}/resume", "user": {"username": "MonJarvis"}}}))
        ws.send(json.dumps({"op": 0, "s": 2, "t": "MESSAGE_CREATE", "d": {
            "author": {"id": "111", "username": "tomas"}, "channel_id": "C", "content": "monte le son"}}))
        ws.send(json.dumps({"op": 0, "s": 3, "t": "MESSAGE_CREATE", "d": {
            "author": {"id": "666", "username": "pirate"}, "channel_id": "C", "content": "éteins le PC"}}))
        end = time.time() + 5
        while time.time() < end and seen["beats"] < 2:  # le bot doit envoyer ses battements de cœur
            try:
                p = json.loads(ws.recv(timeout=1))
            except TimeoutError:
                continue
            if p["op"] == 1:
                seen["beats"] += 1
                ws.send(json.dumps({"op": 11}))
        step.wait(10)
        ws.send(json.dumps({"op": 7, "d": None}))  # Discord : « reconnecte-toi »
        time.sleep(0.5)
        return
    assert first["op"] == 6, first  # reprise de session
    assert first["d"] == {"token": "FAUX.TOKEN.TEST", "session_id": "S1", "seq": 3}, first
    seen["resumed"] = True
    ws.send(json.dumps({"op": 0, "s": 4, "t": "RESUMED", "d": {}}))
    time.sleep(0.3)
    ws.close(4004, "Authentication failed.")


server = serve(handler, "127.0.0.1", 0)
PORT = server.socket.getsockname()[1]
threading.Thread(target=server.serve_forever, daemon=True).start()

sent = []
D.Bot.api = lambda self, m, path, **kw: sent.append((m, path, kw.get("json"))) or type(
    "R", (), {"json": lambda s: {"id": "m"}, "status_code": 200, "ok": True})()
got = []
cfg = {"discord_owner_id": "111"}
bot = D.Bot(cfg, "FAUX.TOKEN.TEST", handler=lambda t, ask: got.append(t) or "Volume monté.",
            gateway=f"ws://127.0.0.1:{PORT}/?v=10&encoding=json")
bot.start()
end = time.time() + 10
while time.time() < end and not (got and seen["beats"] >= 2):
    time.sleep(0.05)
assert bot.status == "connecté (bot « MonJarvis »)", bot.status
assert got == ["monte le son"], got  # le pirate est ignoré
time.sleep(0.3)
replies = [j["content"] for m, p, j in sent if p == "/channels/C/messages"]
assert replies == ["Volume monté."], sent
assert seen["beats"] >= 2, seen
print(f"faux gateway : connecté, commande exécutée, inconnu ignoré, {seen['beats']} battements OK")
step.set()
bot.thread.join(15)
assert not bot.thread.is_alive(), "le bot aurait dû s'arrêter après 4004"
assert seen.get("resumed") and seen["conns"][1].startswith("/resume"), seen
assert bot.status == D.FATAL[4004], bot.status
print("faux gateway : reprise de session OK, clé refusée -> arrêt propre :", bot.status)
server.shutdown()

if "--real" in sys.argv:
    ok, msg, _ = D.check_token("FAUX.TOKEN.TEST")
    if "429" in msg:  # Discord limite parfois les adresses partagées des serveurs GitHub
        print("vrai Discord : API limitée pour ce serveur (429), contrôle de la clé sauté")
    else:
        assert not ok and "refusée" in msg, msg
        print("vrai Discord : fausse clé refusée :", msg)
    real = D.Bot({"discord_owner_id": ""}, "MTAxMjM0NTY3ODkwMTIzNDU2.Gabcde.faux-faux-faux-faux-faux-faux-fa")
    real.start()
    real.thread.join(60)
    assert not real.thread.is_alive() and real.status == D.FATAL[4004], real.status
    print("vrai Discord : gateway joint, fausse clé -> 4004 :", real.status)
print("DISCORD OK")
