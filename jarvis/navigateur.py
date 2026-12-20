"""Piloter le navigateur pour de vrai, sans rien installer : lire TOUTE la page ouverte (pas seulement ce qui est à
l'écran) et remplir un champ par son nom (« remplis le champ e-mail avec … »).

Comme le clic précis, tout passe par l'arbre d'accessibilité de Windows (UI Automation), dans un PETIT PROCESSUS À
PART (`--uiread` / `--uifill`) : la bibliothèque rend le processus « conscient du DPI » et déplacerait l'orbe.
Un champ de mot de passe n'est jamais lu ni rempli.
"""
import logging
import re

log = logging.getLogger("jarvis")

MAX_CHARS = 12000  # ~3 000 tokens : assez pour résumer une page, pas de quoi vider le quota gratuit
SEP = "\x1f"       # sépare le nom du champ et la valeur dans la ligne de commande du petit processus


def _browser_window():
    """La fenêtre de navigateur la plus devant (Chrome, Edge, Brave, Opera, Firefox), sinon celle de devant."""
    import ctypes
    from ctypes import wintypes
    from .uiclick import is_browser
    user32 = ctypes.windll.user32
    fg = user32.GetForegroundWindow()
    if is_browser(fg) or _is_firefox(fg):
        return fg
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _):  # dans l'ordre d'empilement : la première trouvée est la plus devant
        if user32.IsWindowVisible(h) and user32.GetWindowTextLengthW(h) and (is_browser(h) or _is_firefox(h)):
            found.append(h)
            return False
        return True
    user32.EnumWindows(cb, 0)
    return found[0] if found else fg


def _is_firefox(hwnd) -> bool:
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(64)
        ctypes.windll.user32.GetClassNameW(hwnd, buf, 64)
        return buf.value == "MozillaWindowClass"
    except Exception:
        return False


def clean_text(text: str) -> str:
    """Texte de page : lignes vides et espaces en trop retirés, coupé à MAX_CHARS."""
    lines, seen = [], set()
    for line in str(text or "").splitlines():
        line = re.sub(r"[ \t\u00a0]+", " ", line).strip()
        if not line or (len(line) < 60 and line in seen):  # menus répétés
            continue
        seen.add(line)
        lines.append(line)
    out = "\n".join(lines)
    return out[:MAX_CHARS] + (" […]" if len(out) > MAX_CHARS else "")


def read_cli(out: str, _target: str = ""):
    """(Processus à part) titre + texte de la page du navigateur le plus devant."""
    import ctypes
    import json
    import time
    import uiautomation as auto
    from .uiclick import wake_chrome
    res = {}
    try:
        hwnd = _browser_window()
        try:
            if wake_chrome(hwnd):
                time.sleep(0.8)  # Chrome construit l'arbre de la page
        except Exception:
            pass
        root = auto.ControlFromHandle(hwnd)
        buf = ctypes.create_unicode_buffer(300)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, 300)
        doc, text, url = None, "", ""
        for ctrl, _d in auto.WalkControl(root, includeTop=True, maxDepth=25):
            if ctrl.ControlType == auto.ControlType.EditControl and not url:
                try:  # barre d'adresse : la 1re zone de texte qui contient une adresse de site
                    v = (ctrl.GetValuePattern().Value or "").strip()
                    if re.match(r"^(https?://)?[\w-]+(\.[\w-]+)+(/\S*)?$", v):
                        url = v if v.startswith("http") else "https://" + v
                except Exception:
                    pass
            if ctrl.ControlType == auto.ControlType.DocumentControl:
                doc = ctrl
                break
        if doc is not None:
            try:
                text = doc.GetTextPattern().DocumentRange.GetText(MAX_CHARS * 2)
            except Exception:
                text = ""
        if not text.strip():  # pas de motif « texte » : on assemble les textes visibles de la page
            parts = []
            for ctrl, _d in auto.WalkControl(doc or root, includeTop=False, maxDepth=40):
                if ctrl.ControlType in (auto.ControlType.TextControl, auto.ControlType.HyperlinkControl) and ctrl.Name:
                    if not getattr(ctrl, "IsPassword", False):
                        parts.append(ctrl.Name)
                if sum(len(p) for p in parts) > MAX_CHARS * 2:
                    break
            text = "\n".join(parts)
        res = {"title": buf.value, "text": clean_text(text), "url": url}
    except Exception as e:
        res = {"error": str(e)[:200]}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)


def _field_names(ctrl) -> str:
    """Tout ce qui décrit un champ : son nom, son aide (texte gris « Adresse e-mail »), son identifiant."""
    names = []
    for attr in ("Name", "HelpText", "AutomationId"):
        try:
            v = getattr(ctrl, attr) or ""
            if v and len(v) < 120:
                names.append(v)
        except Exception:
            pass
    try:
        v = ctrl.GetLegacyIAccessiblePattern().Description
        if v and len(v) < 120:
            names.append(v)
    except Exception:
        pass
    return " ".join(names)


def fill_cli(out: str, target: str):
    """(Processus à part) remplit le champ dont le nom ressemble le plus à `champ`, dans le navigateur le plus devant
    (ou la fenêtre de devant). Champ vide = le champ où se trouve le curseur."""
    import json
    import time
    import uiautomation as auto
    from .uiclick import _norm, _score, wake_chrome
    field, _, value = target.partition(SEP)
    res = {}
    try:
        hwnd = _browser_window()
        try:
            if wake_chrome(hwnd):
                time.sleep(0.8)
        except Exception:
            pass
        root = auto.ControlFromHandle(hwnd)
        want = _norm(field)
        best, best_s, edits = None, 0.0, []
        for ctrl, _d in auto.WalkControl(root, includeTop=False, maxDepth=60):
            try:
                if ctrl.ControlType not in (auto.ControlType.EditControl, auto.ControlType.ComboBoxControl):
                    continue
                if ctrl.IsOffscreen or not ctrl.IsEnabled:
                    continue
                edits.append(ctrl)
                if not want:
                    continue
                sc = _score(want, _field_names(ctrl))
                if sc > best_s:
                    best, best_s = ctrl, sc
            except Exception:
                continue
        if not want:  # « écris … ici » : le champ qui a le curseur, sinon le seul champ de la page
            focused = auto.GetFocusedControl()
            if focused is not None and focused.ControlType in (auto.ControlType.EditControl,
                                                               auto.ControlType.ComboBoxControl):
                best, best_s = focused, 1.0
            elif len(edits) == 1:
                best, best_s = edits[0], 1.0
        if best is None or best_s < 0.6:
            res = {"result": None, "fields": [(_field_names(c) or "sans nom")[:40] for c in edits[:8]]}
        elif getattr(best, "IsPassword", False):
            res = {"result": "password"}
        else:
            name = (best.Name or field or "le champ").strip()[:50]
            done = False
            try:
                best.GetValuePattern().SetValue(value)
                done = (best.GetValuePattern().Value or "").strip() == value.strip()
            except Exception:
                done = False
            if not done:  # champ qui refuse la valeur directe : on clique dedans et on tape, comme une personne
                best.Click(simulateMove=False)
                time.sleep(0.15)
                auto.SendKeys("{Ctrl}a", waitTime=0.05)
                auto.SendKeys(value.replace("{", "{{}").replace("}", "{}}"), interval=0.01, waitTime=0.1)
            res = {"result": name}
    except Exception as e:
        res = {"error": str(e)[:200]}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)


# ---------- côté Jarvis (processus principal) ----------
_W = r"^\W*(?:(?:hey|hé|he|ok|dis|et)\W+)?(?:jarvis\W+)?"
FILL = [  # le texte reste tel que dit (majuscules, accents) : c'est ce qui sera écrit
    re.compile(_W + r"(?:remplis|remplir|complète|complete)\s+(?:le\s+|la\s+)?(?:champ|case|zone)\s+(?:de\s+|du\s+|d'|des\s+)?"
               r"(?P<f>.+?)\s+(?:avec|par)\s+(?P<v>.+?)\W*$", re.I),
    re.compile(_W + r"(?:écris|écrit|ecris|tape|mets|met)(?:[- ]moi)?\s+(?P<v>.+?)\s+dans\s+(?:le\s+|la\s+)?"
               r"(?:champ|case|zone)\s*(?:de\s+|du\s+|d'|des\s+)?(?P<f>.*?)\W*$", re.I),
]


def parse_fill(text: str):
    """« remplis le champ e-mail avec tomas@x.fr » / « écris Dupont dans le champ nom » -> ("e-mail", "tomas@x.fr")."""
    for rx in FILL:
        m = rx.match(text or "")
        if m and m.group("v").strip():
            return m.group("f").strip(), m.group("v").strip().strip("«»\"")
    return None

def read_page() -> dict:
    """{"title", "text"} de la page ouverte dans le navigateur, ou {"error"}."""
    from .uiclick import _run
    try:
        data = _run("uiread", "page")
    except Exception as e:
        return {"error": str(e)[:200]}
    log.info("page lue : %s (%d caractères)", (data.get("title") or "")[:60], len(data.get("text") or ""))
    return data


def page_text(question: str = "") -> str:
    """Pour l'IA (outil read_page) : le texte de la page, présenté comme une donnée."""
    data = read_page()
    if data.get("error") or not (data.get("text") or "").strip():
        return "Je n'arrive pas à lire la page : ouvrez-la dans Chrome ou Edge, puis redemandez."
    return f"Page « {data.get('title', '')[:80]} » :\n{data['text']}"


def fill_field(field: str, value: str) -> str:
    """« remplis le champ e-mail avec tomas@… » -> remplit le champ, sans jamais valider le formulaire."""
    from .uiclick import _run
    value = str(value or "")
    if not value.strip():
        return "Que dois-je écrire dans ce champ ?"
    try:
        data = _run("uifill", f"{field or ''}{SEP}{value}")
    except Exception as e:
        log.warning("remplir un champ : %s", e)
        return "Je n'arrive pas à remplir ce champ."
    log.info("champ rempli « %s » : %s", field, {k: v for k, v in data.items() if k != "fields"})
    if data.get("result") == "password":
        return "C'est un champ de mot de passe : je n'y écris jamais, tapez-le vous-même."
    if data.get("result"):
        return f"J'ai écrit dans « {data['result']} ». Vérifiez avant d'envoyer."
    fields = [f for f in data.get("fields") or [] if f and f != "sans nom"]
    if fields:
        return f"Je ne trouve pas le champ « {field} ». Champs visibles : " + ", ".join(fields[:5]) + "."
    return f"Je ne trouve pas le champ « {field} » sur la page."
