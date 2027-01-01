"""Clic « précis » : on lit l'arbre d'accessibilité de Windows (UI Automation) de la fenêtre active
— titres de vidéos, liens, boutons, profils, menus — et on clique au centre exact de l'élément.
Aucune IA, aucun token, précis au pixel. La vision (capture + IA) ne sert qu'en secours."""
import re
import time
import unicodedata

try:
    from .sons import same_word, sounds_like
except ImportError:  # lancé comme simple fichier
    from jarvis.sons import same_word, sounds_like

FILLER = r"^(toi |moi |sur |la |le |les |l'|un |une |ce |cette |cet )*"
KINDS = r"(video|bouton|lien|profil|onglet|icone|menu|image|photo|case|option|element|titre|chaine|playlist|dossier|fichier|article|message|conversation|contact|musique|chanson|son|morceau|album|artiste|clip|son)s?"
STOP = {"de", "du", "des", "la", "le", "les", "un", "une", "et", "a", "en", "d'", "l'", "sur", "par"}
WHERE = r"\b(a|sur|dans) (l'ecran|la page|la fenetre)\b|\ben (haut|bas)( a (gauche|droite))?\b|\ba (gauche|droite)\b"


def _norm(t):
    t = unicodedata.normalize("NFD", str(t).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9' ]+", " ", t).strip()


def clean_target(target: str):
    """« la vidéo devine le pokémon à l'écran » -> ('devine le pokemon', 'video', '') ;
    « le profil T-O-M-A-S » -> ('tomas', 'profil', '') ; « le profil en haut à gauche » -> ('', 'profil', 'en haut a gauche')."""
    t = _norm(target)
    t = re.sub(r"\b((?:[a-z] ){2,}[a-z])\b", lambda m: m.group(1).replace(" ", ""), t)  # t o m a s -> tomas
    where = " ".join(m.group(0) for m in re.finditer(WHERE, t))
    t = re.sub(WHERE, " ", t)
    t = re.sub(FILLER, "", t.strip())
    kind = ""
    m = re.match(KINDS + r"( (de |du |des |d'|nomme |appele |qui s'appelle ))?", t)
    if m:
        kind = re.sub(r"s$", "", m.group(0).split()[0])
        t = t[m.end():]
    t = re.sub(FILLER, "", t.strip())
    return re.sub(r"\s+", " ", t).strip(), kind, where.strip()


def _score(want, name):
    w = [x for x in want.split() if len(x) > 1 and x not in STOP] or [x for x in want.split() if len(x) > 1]
    n = _norm(name)
    if not w or not n:
        return 0.0
    words = set(n.split())
    hit = sum(1 if x in words or (len(x) >= 4 and any(y.startswith(x[:4]) for y in words)) else
              0.5 if any(same_word(x, y) for y in words) else 0  # même son, autre orthographe : à moitié
              for x in w)  # (« tomas » épelé n'est pas « Thomas Martin »)
    s = hit / len(w)
    if s < 1 and len(n) <= 40:  # nom mal entendu ou coupé (« you tube » = « YouTube ») : on compare les SONS
        near = sounds_like(want, n)
        if near >= 0.85:
            s = max(s, near - 0.1)
    if n == want:
        s += 1.0
    elif n.startswith(want):
        s += 0.3
    s -= min(0.3, max(0, len(n.split()) - len(w)) * 0.01)  # nom bien plus long = moins sûr
    return s


def _row_score(want, ctrl, name):
    """Liste de musiques / vidéos : le titre est un élément, l'artiste un autre de la même ligne.
    Si tous les mots du nom sont dans la demande, on complète avec les textes de la ligne (parent, grand-parent)."""
    nw = [x for x in _norm(name).split() if x not in STOP]
    ww = set(want.split())
    if not nw or not all(x in ww for x in nw):
        return 0.0
    texts, node = [name], ctrl
    for _ in range(2):
        try:
            node = node.GetParentControl()
            if node is None:
                break
            texts += [c.Name for c in node.GetChildren()[:12] if c.Name and len(c.Name) < 120]
        except Exception:
            break
        if _score(want, " ".join(texts)) >= 0.99:
            break
    return min(_score(want, " ".join(texts)), 1.0) - 0.05


def wake_chrome(hwnd) -> int:
    """Chrome / Edge (et leurs applis installées comme YouTube Music) n'exposent le contenu de la page
    à l'accessibilité qu'après qu'un « lecteur » l'a demandé. On le demande sur chaque zone de page
    (Chrome_RenderWidgetHostHWND) : c'est la méthode utilisée par les lecteurs d'écran. Renvoie le nombre de zones."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    oleacc = ctypes.windll.oleacc
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _):
        buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(h, buf, 64)
        if buf.value == "Chrome_RenderWidgetHostHWND":
            found.append(h)
        return True
    user32.EnumChildWindows(hwnd, cb, 0)

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]
    iid = GUID(0x618736E0, 0x3C3D, 0x11CF, (ctypes.c_ubyte * 8)(0x81, 0x0C, 0x00, 0xAA, 0x00, 0x38, 0x9B, 0x71))  # IAccessible
    for h in found:
        ptr = ctypes.c_void_p()
        try:
            oleacc.AccessibleObjectFromWindow(h, wintypes.DWORD(0xFFFFFFFC), ctypes.byref(iid), ctypes.byref(ptr))  # OBJID_CLIENT
            user32.SendMessageTimeoutW(h, 0x003D, 0, 0xFFFFFFE7, 2, 500, None)  # WM_GETOBJECT, UiaRootObjectId
        except Exception:
            pass
    return len(found)


def find(target: str, deadline=8.0, hwnd=None):
    """Meilleur élément visible de la fenêtre (active par défaut) dont le nom correspond. (ctrl, score) ou (None, 0)."""
    import ctypes
    import uiautomation as auto
    want, kind, where = clean_target(target)
    if not want:
        return None, 0.0
    hwnd = hwnd or ctypes.windll.user32.GetForegroundWindow()
    try:
        if wake_chrome(hwnd):
            time.sleep(0.8)  # Chrome construit l'arbre de la page
    except Exception:
        pass
    root = auto.ControlFromHandle(hwnd)
    if root is None:
        return None, 0.0
    good_types = {auto.ControlType.HyperlinkControl, auto.ControlType.ButtonControl, auto.ControlType.ListItemControl,
                  auto.ControlType.MenuItemControl, auto.ControlType.TabItemControl, auto.ControlType.TreeItemControl,
                  auto.ControlType.ImageControl, auto.ControlType.CheckBoxControl, auto.ControlType.RadioButtonControl,
                  auto.ControlType.DataItemControl, auto.ControlType.SplitButtonControl}
    best, best_s = None, 0.0
    end = time.time() + deadline
    for _ in range(6):  # l'arbre de la page arrive par morceaux : on repasse jusqu'à la limite de temps
        for ctrl, _depth in auto.WalkControl(root, includeTop=False, maxDepth=60):
            if time.time() > end:
                break
            try:
                name = ctrl.Name
                if not name or len(name) > 300:
                    continue
                sc = _score(want, name)
                if sc < 0.85:
                    sc = max(sc, _row_score(want, ctrl, name))
                if sc < 0.6:
                    continue
                if ctrl.ControlType in good_types:
                    sc += 0.15
                if kind == "profil" and ctrl.ControlType in (auto.ControlType.ImageControl, auto.ControlType.ButtonControl):
                    sc += 0.1
                if ctrl.IsOffscreen:
                    continue
                if getattr(ctrl, "IsPassword", False):
                    continue  # un champ de mot de passe n'est jamais une cible (idée reprise de Freefall)
                r = ctrl.BoundingRectangle
                if r.width() <= 2 or r.height() <= 2:
                    continue
                if sc > best_s:
                    best, best_s = ctrl, sc
            except Exception:
                continue
        if best is not None or time.time() > end:
            break
        time.sleep(0.6)
    if best is not None and best.ControlType in (auto.ControlType.TextControl, auto.ControlType.GroupControl,
                                                 auto.ControlType.CustomControl):
        # un TEXTE dans un lien (tuile YouTube Music « SANS RÉCOMPENSE », 19/12) : on remonte au lien / bouton qui le
        # contient. Sinon le « clic sans souris » sur le texte ne faisait que l'encadrer, sans lancer la musique.
        try:
            p = best
            for _ in range(4):
                p = p.GetParentControl()
                if p is None:
                    break
                if p.ControlType in (auto.ControlType.HyperlinkControl, auto.ControlType.ButtonControl,
                                     auto.ControlType.ListItemControl):
                    if not p.IsOffscreen and p.BoundingRectangle.width() > 2:
                        return p, best_s
                    break
        except Exception:
            pass
    if best is not None and best.ControlType not in (auto.ControlType.HyperlinkControl, auto.ControlType.ButtonControl):
        # une LIGNE a été trouvée (« Armistice Jossman 3:12 ») : on vise son lien / bouton de titre
        ww = set(want.split())
        try:
            for c, _d in auto.WalkControl(best, includeTop=False, maxDepth=4):
                if c.ControlType in (auto.ControlType.HyperlinkControl, auto.ControlType.ButtonControl) and c.Name:
                    nw = [x for x in _norm(c.Name).split() if x not in STOP]
                    if nw and all(x in ww for x in nw):
                        return c, best_s
        except Exception:
            pass
    return best, best_s


def _run(mode: str, target: str, timeout: float = 16) -> dict:
    """Lance le PETIT PROCESSUS À PART (« --uiclick », « --uilocate », « --uiread », « --uifill ») et lit sa réponse : la bibliothèque UI
    Automation rend le processus « conscient du DPI », ce qui déplaçait l'orbe de Jarvis au milieu de l'écran."""
    import json
    import os
    import subprocess
    import sys
    import tempfile
    import uuid
    # un fichier par appel (la voix et le téléphone en même temps ne se mélangent pas), effacé ensuite : il contient parfois le texte d'une page
    out = os.path.join(tempfile.gettempdir(), f"jarvis_{mode}_{uuid.uuid4().hex[:12]}.json")
    # Jarvis.exe n'a pas de console (stdout = None) : le résultat passe par un petit fichier
    cmd = [sys.executable, f"--{mode}", out, target] if getattr(sys, "frozen", False) else \
          [sys.executable, "-m", "jarvis.uiclick", f"--{mode}", out, target]
    try:
        subprocess.run(cmd, timeout=timeout, creationflags=0x08000000 if os.name == "nt" else 0)
        with open(out, encoding="utf-8") as f:
            return json.load(f)
    finally:
        try:
            os.remove(out)
        except OSError:
            pass


def click(target: str):
    """Clic précis (processus à part). Renvoie la phrase « Clic sur … » ou None (=> vision)."""
    import logging
    try:
        data = _run("uiclick", target)
        logging.getLogger("jarvis").info("clic précis « %s » : %s", target, data)
        return data.get("result")
    except Exception as e:
        logging.getLogger("jarvis").warning("clic précis « %s » : %s", target, e)
        return None


def locate(target: str):
    """Mode Guide : où est l'élément, SANS cliquer. {"rect": [g, h, d, b] en pixels écran de Jarvis, "name": …} ou {}."""
    import logging
    try:
        data = _run("uilocate", target)
        logging.getLogger("jarvis").info("élément montré « %s » : %s", target, data)
        return data
    except Exception as e:
        logging.getLogger("jarvis").warning("élément montré « %s » : %s", target, e)
        return {}


APP_IN = re.compile(r"^(?P<t>.+?)\s+(?:dans|sur)\s+(?:l'appli(?:cation)?\s+|la fenetre\s+|le logiciel\s+)?(?P<app>[\w][\w .+-]{1,30})$")


def window_for(target: str):
    """« le bouton lecture dans Spotify » -> (fenêtre de Spotify, « le bouton lecture ») si une fenêtre visible porte
    ce nom : on agit dedans SANS la passer devant (clic en arrière-plan). Sinon (None, target)."""
    m = APP_IN.match(_norm(target))
    if not m:
        return None, target
    app = m.group("app").strip()
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _):
        if user32.IsWindowVisible(h):
            n = user32.GetWindowTextLengthW(h)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(h, buf, n + 1)
                if re.search(r"\b" + re.escape(app) + r"\b", _norm(buf.value)):
                    found.append(h)
        return True
    user32.EnumWindows(cb, 0)
    return (found[0], m.group("t")) if found else (None, target)


def _scale(hwnd) -> float:
    """Pixels réels -> pixels « mis à l'échelle » de Jarvis (affichage à 125 %, 150 %…)."""
    try:
        import ctypes
        return (ctypes.windll.user32.GetDpiForWindow(hwnd) or 96) / 96
    except Exception:
        return 1.0


def is_browser(hwnd) -> bool:
    """Fenêtre Chrome / Edge / appli web installée (YouTube Music) : classe « Chrome_WidgetWin_… »."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(128)
        ctypes.windll.user32.GetClassNameW(hwnd, buf, 128)
        return buf.value.startswith("Chrome_WidgetWin")
    except Exception:
        return False


def mouse_first(ctrl, browser: bool) -> bool:
    """Dans une page web, un élément qui n'est ni un lien ni un bouton (texte, carte…) : le « clic sans souris »
    ne fait souvent que le sélectionner (vu le 19/12 : titre encadré, musique pas lancée) -> vrai clic de souris."""
    import uiautomation as auto
    return browser and ctrl.ControlType not in (auto.ControlType.HyperlinkControl, auto.ControlType.ButtonControl,
                                                auto.ControlType.CheckBoxControl, auto.ControlType.TabItemControl)


def _activate(ctrl, browser=False):
    """Déclenche l'élément SANS viser à la souris quand c'est possible (comme Entrée sur un lien) :
    marche même si l'élément est à moitié caché dans un carrousel. Sinon clic au centre de sa partie VISIBLE."""
    import uiautomation as auto
    # sans la souris d'abord (« arrière-plan », idée reprise de Freefall) : la souris ne bouge pas et l'appli
    # n'a pas besoin d'être devant ; sauf dans une page web pour un simple texte (voir mouse_first)
    for how in (() if mouse_first(ctrl, browser) else ("invoke", "toggle", "select", "expand", "legacy")):
        try:
            if how == "invoke":
                pat = ctrl.GetPattern(auto.PatternId.InvokePattern)
                if pat:
                    pat.Invoke()
                    return "invoke"
            elif how == "toggle":
                pat = ctrl.GetPattern(auto.PatternId.TogglePattern)
                if pat:
                    pat.Toggle()
                    return "toggle"
            elif how == "select":
                pat = ctrl.GetPattern(auto.PatternId.SelectionItemPattern)
                if pat:
                    pat.Select()
                    return "select"
            elif how == "expand":
                pat = ctrl.GetPattern(auto.PatternId.ExpandCollapsePattern)
                if pat:
                    pat.Expand()
                    return "expand"
            else:
                pat = ctrl.GetPattern(auto.PatternId.LegacyIAccessiblePattern)
                if pat and pat.DefaultAction:
                    pat.DoDefaultAction()
                    return "action"
        except Exception:
            pass
    import ctypes
    from ctypes import wintypes
    here = wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(here))
    try:
        return _mouse_click(ctrl, auto)
    finally:  # la souris revient où elle était : l'utilisateur ne la « perd » pas
        time.sleep(0.12)
        ctypes.windll.user32.SetCursorPos(here.x, here.y)


def _mouse_click(ctrl, auto):
    r = ctrl.BoundingRectangle
    try:  # partie visible = élément ∩ fenêtre de premier niveau
        top = ctrl.GetTopLevelControl().BoundingRectangle
        left, right = max(r.left, top.left), min(r.right, top.right)
        up, down = max(r.top, top.top), min(r.bottom, top.bottom)
        if right - left > 4 and down - up > 4:
            auto.Click((left + right) // 2, (up + down) // 2, waitTime=0.1)
            return "souris"
    except Exception:
        pass
    ctrl.Click(simulateMove=False, waitTime=0.1)
    return "souris"


def click_here(target: str, found=None, hwnd=None):
    """(Dans le processus à part) déclenche l'élément trouvé, ou None si rien de sûr (=> vision)."""
    import ctypes
    try:
        ctrl, sc = found or find(target, hwnd=hwnd)
    except Exception:
        return None
    if ctrl is None or sc < 0.85:
        return None
    name = ctrl.Name.strip()
    win = hwnd or ctypes.windll.user32.GetForegroundWindow()
    browser = is_browser(win)
    try:
        if mouse_first(ctrl, browser) and hwnd and hwnd != ctypes.windll.user32.GetForegroundWindow():
            ctypes.windll.user32.SetForegroundWindow(hwnd)  # vrai clic : la fenêtre doit être devant
            time.sleep(0.3)
        how = _activate(ctrl, browser)
    except Exception:
        return None
    return f"Clic sur « {name[:60]} »." + ("" if how != "souris" else "")


def cli(out: str, target: str):
    import json
    res, err, best = None, "", ""
    try:
        hwnd, target = window_for(target)
        ctrl, sc = find(target, hwnd=hwnd)
        best = f"{ctrl.Name[:60]} ({sc:.2f})" if ctrl is not None else "rien"
        res = click_here(target, (ctrl, sc), hwnd)
    except Exception as e:
        err = str(e)[:200]
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"result": res, "best": best, "error": err}, f, ensure_ascii=False)


def locate_cli(out: str, target: str):
    """(Processus à part) position de l'élément pour le mode Guide, en pixels de Jarvis. Ne clique pas."""
    import ctypes
    import json
    res = {}
    try:
        hwnd, target = window_for(target)
        hwnd = hwnd or ctypes.windll.user32.GetForegroundWindow()
        ctrl, sc = find(target, hwnd=hwnd)
        if ctrl is not None and sc >= 0.8:
            r, k = ctrl.BoundingRectangle, _scale(hwnd)
            res = {"rect": [round(r.left / k), round(r.top / k), round(r.right / k), round(r.bottom / k)],
                   "name": ctrl.Name.strip()[:60], "score": round(sc, 2)}
    except Exception as e:
        res = {"error": str(e)[:200]}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)


UIMODS = {("spotify", "play_cli"), ("discord_app", "join_cli"), ("discord_app", "button_cli")}  # seuls appels permis


def mod_cli(out: str, target: str):
    """(Processus à part, mode « --uimod ») une action dans une appli précise : {"m": module, "f": fonction, "a": {…}}."""
    import importlib
    import json
    try:
        d = json.loads(target)
        if (d["m"], d["f"]) not in UIMODS:
            raise ValueError("appel non prévu")
        res = getattr(importlib.import_module(f"jarvis.{d['m']}"), d["f"])(d["a"])
    except Exception as e:
        res = {"error": f"{type(e).__name__}: {e}"[:200]}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)


if __name__ == "__main__":
    import sys
    if sys.argv[1] == "--uimod":
        from jarvis.uiclick import mod_cli as _m
        _m(sys.argv[2], " ".join(sys.argv[3:]))
        sys.exit()
    if sys.argv[1] in ("--uiread", "--uifill"):  # navigateur : lire la page / remplir un champ (navigateur.py)
        from jarvis import navigateur
        (navigateur.read_cli if sys.argv[1] == "--uiread" else navigateur.fill_cli)(sys.argv[2], " ".join(sys.argv[3:]))
    elif sys.argv[1] in ("--uiclick", "--uilocate"):
        (locate_cli if sys.argv[1] == "--uilocate" else cli)(sys.argv[2], " ".join(sys.argv[3:]))
    else:
        cli(sys.argv[1], " ".join(sys.argv[2:]))
