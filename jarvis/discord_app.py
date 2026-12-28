"""L'appli Discord du PC (journal de Nico, 26/12/2026 : « rejoins la vocale 1 sur le serveur Lunaria », 8 essais ratés,
« démute-moi » cliqué au mauvais endroit). Rien à voir avec discordbot.py (le téléphone).

Tout passe par les noms que Discord donne à ses boutons (accessibilité de Windows), dans un petit processus à part.
Les noms de serveurs et de salons vocaux sont comparés par leur PRONONCIATION, décorations ignorées
(« l'unarrière » / « lunaire » -> « ⋆⁺‧₊☽ Lunaria ☾₊‧⁺⋆ »)."""
import json
import logging
import re
import time

log = logging.getLogger("jarvis")

NUM = {"un": "1", "une": "1", "deux": "2", "trois": "3", "quatre": "4", "cinq": "5", "six": "6"}
VOICE_CH = re.compile(r"\b(salon vocal|voice channel|canal de voz|sprachkanal|canale vocale|salon de conference|stage channel)\b")
TAIL = re.compile(r"\s*[,(].*$")
MUTE = re.compile(r"^(?:rendre muet|couper (?:le |mon |ton )?micro|desactiver (?:le |mon |ton )?micro|(?:se )?mettre en muet|mute|muet)$")
UNMUTE = re.compile(r"^(?:ne plus rendre muet|ne plus etre muet|retablir (?:le |mon |ton )?(?:son|micro)|reactiver (?:le |mon |ton )?micro|"
                    r"activer (?:le |mon |ton )?micro|demuter|unmute|desactiver le mode muet|enlever le mode muet)$")
LEAVE = re.compile(r"^(?:se deconnecter|deconnecter|quitter le vocal|raccrocher|disconnect)$")
JOIN_ASK = re.compile(r"^(?:rejoins?|rejoindre|va|vas|connecte|entre|reviens|retourne|mets)(?: toi| moi)?(?: (?:dans|sur|en|a|au))?"
                      r"(?: (?:le|la|les|un|une))? (?:salon )?(?:vocale?|voc|voice|voix|salon)\b(?P<rest>.*)$")
SERVER_ASK = re.compile(r"\b(?:sur|dans|de|du)(?: le| la| mon)?(?: serveur| serv| discord)(?: discord)?(?: de | du | d'| )?(?P<s>.+)$")
MUTE_ASK = re.compile(r"^(?:mute|coupe|desactive|ferme)(?: moi)?(?: mon| le)?(?: micro)?(?: (?:sur|dans) discord)?$")
UNMUTE_ASK = re.compile(r"^(?:de ?mute|unmute|dé ?mute|demut|reactive|active|rallume|remets|ouvre)(?: moi)?(?: mon| le)?(?: micro)?"
                        r"(?: (?:sur|dans) discord)?$")
LEAVE_ASK = re.compile(r"^(?:quitte|quitter|sors|deconnecte|raccroche|pars)(?: toi| moi)?(?: (?:de|du|dans|le|la))*"
                       r"(?: (?:salon )?(?:vocale?|voc|voice|appel))(?: (?:sur|de|dans) discord)?$")
_memory = {"channel": "", "server": ""}  # « rejoins la vocale que je viens de quitter »


def plain(t: str) -> str:
    """Nom sans décorations, emojis ni accents, chiffres en chiffres : « ⋆☽ Lunaria ☾⋆ » -> « lunaria »."""
    from .jeux import norm
    return " ".join(NUM.get(w, w) for w in norm(t).split())


def closest(want: str, names, minimum=0.62):
    """Numéro du nom qui ressemble le plus à `want` (mots, puis prononciation). None si rien ne ressemble."""
    from . import sons
    w = plain(want)
    if not w:
        return None
    best, best_s = None, 0.0
    for i, n in enumerate(names):
        p = plain(TAIL.sub("", n))
        if not p:
            continue
        ws, ps = w.split(), p.split()
        digits_w, digits_p = [x for x in ws if x.isdigit()], [x for x in ps if x.isdigit()]
        s = 1.0 if p == w else 0.95 if set(ws) <= set(ps) else max(
            sons.sounds_like(w, p), max((sons.sounds_like(w, x) for x in ps if len(x) > 3), default=0) * 0.95)
        if digits_w and digits_p and digits_w != digits_p:
            continue  # « vocal 1 » n'est jamais « vocal 2 »
        if s > best_s:
            best, best_s = i, s
    return best if best_s >= minimum else None


# ---------- petit processus à part ----------
def _named(root, end):
    import uiautomation as auto
    out = []
    for c, _d in auto.WalkControl(root, includeTop=False, maxDepth=60):
        if time.time() > end:
            break
        try:
            if c.Name and len(c.Name) < 160:
                out.append(c)
        except Exception:
            continue
    return out


def _go(c):
    for get in ("GetInvokePattern", "GetTogglePattern", "GetSelectionItemPattern", "GetLegacyIAccessiblePattern"):
        try:
            p = getattr(c, get)()
            (getattr(p, "Invoke", None) or getattr(p, "Toggle", None) or getattr(p, "Select", None)
             or p.DoDefaultAction)()
            return
        except Exception:
            continue
    c.Click(simulateMove=False, waitTime=0)


def join_cli(a: dict) -> dict:
    """Ouvre le serveur demandé (sinon celui affiché) puis clique le salon vocal."""
    import uiautomation as auto
    from . import uiclick
    try:
        if uiclick.wake_chrome(a["hwnd"]):
            time.sleep(0.8)
    except Exception:
        pass
    root, end = auto.ControlFromHandle(a["hwnd"]), time.time() + 14
    server = ""
    if a.get("server"):
        i, items, tries = None, [], time.time() + 8
        while True:  # Discord construit sa liste pour l'accessibilité APRÈS notre 1re demande : on relit jusqu'à la voir
            items = [c for c in _named(root, end) if c.ControlType in (auto.ControlType.TreeItemControl, auto.ControlType.ListItemControl)
                     and not VOICE_CH.search(plain(c.Name))]
            i = closest(a["server"], [c.Name for c in items])
            # liste lue deux fois sans ce serveur : il n'y est pas, inutile d'attendre plus
            if i is not None or time.time() > tries or (len(items) >= 2 and time.time() > tries - 5.5):
                break
            time.sleep(0.5)
        if i is None:
            return {"result": None, "why": "server", "seen": [TAIL.sub("", c.Name).strip()[:40] for c in items[:12]]}
        server = TAIL.sub("", items[i].Name).strip()
        _go(items[i])
        time.sleep(1.2)
    chans, item, opened = [], (items[i] if a.get("server") else None), time.time()
    end = max(end, opened + 7)
    while time.time() < end:
        chans = [c for c in _named(root, end) if VOICE_CH.search(plain(c.Name))]
        if chans:
            break
        if item is not None and time.time() - opened > 1.5:  # le serveur n'a pas réagi au clic « sans souris » : vrai clic
            try:
                item.Click(simulateMove=False, waitTime=0)
            except Exception:
                pass
            item = None
        time.sleep(0.5)
    if not chans:
        return {"result": None, "why": "none", "server": server}
    names = [c.Name for c in chans]
    want = a.get("channel") or ""
    i = closest(want, names, 0.55) if want else 0
    if i is None:
        return {"result": None, "why": "channel", "server": server, "seen": [TAIL.sub("", n).strip()[:40] for n in names[:8]]}
    _go(chans[i])
    return {"result": TAIL.sub("", names[i]).strip()[:60], "server": server}


def button_cli(a: dict) -> dict:
    """Micro muet / rétabli, quitter le vocal : le bouton est trouvé par son nom exact."""
    import uiautomation as auto
    from . import uiclick
    try:
        if uiclick.wake_chrome(a["hwnd"]):
            time.sleep(0.8)
    except Exception:
        pass
    ctrls, names, tries = [], [], time.time() + 6
    while time.time() < tries:  # même attente : la page n'est pas lisible tout de suite
        ctrls = [c for c in _named(auto.ControlFromHandle(a["hwnd"]), time.time() + 10)
                 if c.ControlType in (auto.ControlType.ButtonControl, auto.ControlType.CheckBoxControl)]
        names = [plain(c.Name) for c in ctrls]
        if any(r.match(n) for n in names for r in (MUTE, UNMUTE, LEAVE)):
            break
        time.sleep(0.5)
    rx, other = {"mute": (MUTE, UNMUTE), "unmute": (UNMUTE, MUTE), "leave": (LEAVE, None)}[a["what"]]

    def state(c):
        try:
            return int(c.GetTogglePattern().ToggleState)
        except Exception:
            return None
    for c, n in zip(ctrls, names):
        if rx.match(n):
            if a["what"] != "leave" and state(c) == 1:
                return {"result": "already"}
            _go(c)
            return {"result": "done", "button": c.Name[:60]}
    if other:  # un seul bouton « Rendre muet » enfoncé ou non, selon les versions de Discord
        for c, n in zip(ctrls, names):
            if other.match(n):
                s = state(c)
                if a["what"] == "unmute" and s == 1:
                    _go(c)
                    return {"result": "done", "button": c.Name[:60]}
                return {"result": "already"}
    return {"result": None}


# ---------- côté Jarvis ----------
def _window():
    from . import actions as core
    return next((x[0] for x in core._windows() if x[1] == "discord.exe" and x[2]), None)


def _call(fn: str, a: dict) -> dict:
    from . import uiclick
    try:
        return uiclick._run("uimod", json.dumps({"m": "discord_app", "f": fn, "a": a}), timeout=25)
    except Exception as e:
        log.warning("discord : %s", e)
        return {}


def _ready(sleep=time.sleep):
    """Fenêtre de Discord (ouvert s'il était fermé), mise devant."""
    from . import actions as core
    h = _window()
    if not h:
        core.open_app("discord")
        for _ in range(24):
            sleep(0.5)
            h = _window()
            if h:
                sleep(2.0)
                break
    if h:
        core._force_front(h)
    return h


def join(channel: str = "", server: str = "", call=None, ready=None) -> str:
    call, ready = call or _call, ready or _ready
    if not channel and not server:
        channel, server = _memory["channel"], _memory["server"]
    h = ready()
    if not h:
        return "Discord ne s'ouvre pas : lance-le, puis redemande-moi."
    r = call("join_cli", {"hwnd": h, "channel": channel, "server": server})
    log.info("discord : rejoindre « %s » sur « %s » -> %s", channel, server, r)
    if r.get("result"):
        _memory.update(channel=r["result"], server=r.get("server") or server)
        return f"Je te connecte à {r['result']}" + (f" sur {r['server']}." if r.get("server") else ".")
    seen = [s for s in r.get("seen") or [] if s]
    if r.get("why") == "server":
        return f"Je ne trouve pas le serveur « {server} »." + (f" Je vois : {', '.join(seen[:5])}." if seen else "")
    if r.get("why") == "channel":
        return f"Je ne trouve pas ce salon vocal. Il y a : {', '.join(seen[:5])}. Lequel ?"
    return "Je ne vois aucun salon vocal : ouvre le serveur dans Discord, puis redemande-moi."


def press(what: str, call=None, ready=None) -> str:
    call, ready = call or _call, ready or _ready
    h = ready()
    if not h:
        return "Discord n'est pas ouvert."
    r = call("button_cli", {"hwnd": h, "what": what})
    log.info("discord : %s -> %s", what, r)
    if r.get("result") == "done":
        return {"mute": "Ton micro est coupé.", "unmute": "Ton micro est rétabli.", "leave": "Tu as quitté le vocal."}[what]
    if r.get("result") == "already":
        return {"mute": "Ton micro est déjà coupé.", "unmute": "Ton micro est déjà actif."}.get(what, "C'est déjà fait.")
    return "Je ne trouve pas ce bouton dans Discord : tu n'es peut-être pas dans un vocal."


def parse(t: str):
    """Phrase nettoyée -> ("join", salon, serveur) / ("mute"|"unmute"|"leave",), sinon None."""
    about = "discord" in t or "micro" in t
    if LEAVE_ASK.match(t):
        return ("leave",)
    if UNMUTE_ASK.match(t) and (about or re.match(r"^(de ?mut|unmute)", t)):
        return ("unmute",)
    if MUTE_ASK.match(t) and (about or re.match(r"^mute moi$|^mute$", t)):
        return ("mute",)
    m = JOIN_ASK.match(t)
    if not m or (re.match(r"^(va|vas|mets|entre|connecte)", t) and not re.search(r"\b(vocale?|voc)\b", t)):
        return None
    rest = m.group("rest").strip()
    if re.search(r"\b(viens|vient) de (quitter|partir)|d'avant|precedente?\b", rest):
        return ("join", "", "")
    s = SERVER_ASK.search(" " + rest)
    server = s.group("s").strip() if s else ""
    ch = (" " + rest)[:s.start()].strip() if s else rest
    ch = re.sub(r"\b(numero|numéro|appelee?|qui s'appelle)\b", "", ch).strip()
    return ("join", f"vocal {ch}".strip() if (not ch or plain(ch).isdigit()) else ch, server)


def handle(t: str):
    p = parse(t)
    if not p:
        return None
    return join(p[1], p[2]) if p[0] == "join" else press(p[0])
