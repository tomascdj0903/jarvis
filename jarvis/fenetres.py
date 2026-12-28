"""Fenêtres (« reviens à la fenêtre d'avant », « quelles fenêtres sont ouvertes ? ») et sortie audio
(« mets le son sur le casque », « passe sur les enceintes »)."""
import ctypes
import logging
import os
import re
import unicodedata

log = logging.getLogger("jarvis")
user32 = ctypes.windll.user32 if os.name == "nt" else None
SKIP_EXE = {"jarvis.exe", "textinputhost.exe", "shellexperiencehost.exe", "searchhost.exe", "startmenuexperiencehost.exe",
            "lockapp.exe", "systemsettingsbroker.exe"}
SKIP_TITLES = {"program manager", "jarvis", "j.a.r.v.i.s.", "microsoft text input application", "windows input experience"}
NAMES = {"chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox", "explorer.exe": "Explorateur",
         "winword.exe": "Word", "excel.exe": "Excel", "powerpnt.exe": "PowerPoint", "discord.exe": "Discord",
         "spotify.exe": "Spotify", "code.exe": "VS Code", "notepad.exe": "Bloc-notes", "steam.exe": "Steam",
         "whatsapp.exe": "WhatsApp", "teams.exe": "Teams", "ms-teams.exe": "Teams", "outlook.exe": "Outlook",
         "windowsterminal.exe": "Terminal", "cmd.exe": "Invite de commandes", "powershell.exe": "PowerShell"}
BROWSER_TAILS = (" - google chrome", " - microsoft edge", " - brave", " - opera", " - mozilla firefox", " — mozilla firefox",
                 " – google chrome")


def _norm(t):
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _is_app_window(hwnd, exe, title) -> bool:
    """Vraie fenêtre d'appli (ce qu'on voit dans Alt+Tab) : visible, titrée, pas un outil caché ni l'orbe."""
    if not title or exe in SKIP_EXE or title.strip().lower() in SKIP_TITLES:
        return False
    try:
        ex = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
        if ex & 0x80 and not ex & 0x40000:      # WS_EX_TOOLWINDOW sans WS_EX_APPWINDOW
            return False
        if user32.GetWindow(hwnd, 4) and not ex & 0x40000:  # fenêtre possédée (boîte de dialogue, bulle)
            return False
        cloaked = ctypes.c_int(0)  # appli UWP suspendue : « visible » mais cachée par Windows
        ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:
            return False
    except Exception:
        pass
    return True


def app_windows():
    """[(hwnd, exe, titre)] des fenêtres d'applis, la plus récemment active d'abord."""
    from .actions import _windows
    return [w for w in _windows() if _is_app_window(*w)]


def label(exe, title) -> str:
    """« YouTube - Google Chrome » -> « Chrome : YouTube » ; « Document1 - Word » -> « Word : Document1 »."""
    t = title.strip()
    low = t.lower()
    for tail in BROWSER_TAILS:
        if low.endswith(tail):
            t = t[: -len(tail)].strip()
            break
    app = NAMES.get(exe) or (exe.removesuffix(".exe").capitalize() if exe else "")
    parts = [p.strip() for p in re.split(r"\s+[-—–|]\s+", t) if p.strip()]
    stem = _norm(exe.removesuffix(".exe")) if exe else ""
    if len(parts) > 1 and app and (_norm(parts[-1]).startswith(_norm(app)[:4]) or (stem and _norm(parts[-1]) == stem)):
        parts = parts[:-1]  # « Untitled - Notepad » : le nom de l'appli, en anglais ou en français, ne se répète pas
    doc = " - ".join(parts)[:50]
    if not doc or _norm(doc) == _norm(app):
        return app or t[:50]
    return f"{app} : {doc}" if app else doc


def list_windows() -> str:
    wins = app_windows()
    if not wins:
        return "Aucune fenêtre ouverte."
    names = list(dict.fromkeys(label(e, t) for _, e, t in wins))
    head = f"{len(names)} fenêtre{'s' if len(names) > 1 else ''} ouverte{'s' if len(names) > 1 else ''} : "
    return head + ", ".join(names[:8]) + (f", et {len(names) - 8} autres." if len(names) > 8 else ".")


def previous_window() -> str:
    """Alt+Tab intelligent : la fenêtre utilisée juste avant celle de devant (jamais l'orbe de Jarvis)."""
    from .actions import _force_front
    wins = app_windows()
    fg = user32.GetForegroundWindow()
    rest = [w for w in wins if w[0] != fg]
    if wins and wins[0][0] != fg:  # Jarvis (orbe, bulle) est devant : la fenêtre d'avant, c'est la 2e
        rest = wins[1:]
    if not rest:
        return "Il n'y a pas d'autre fenêtre ouverte."
    _force_front(rest[0][0])
    return f"Retour sur {label(rest[0][1], rest[0][2])}."


# ---------------------------------------------------------------- sortie audio (casque / enceintes)
HEADSET = ("casque", "ecouteur", "airpod", "headset", "headphone", "earbud", "buds", "bluetooth", "hands-free", "kopfh")
SPEAKERS = ("enceinte", "haut parleur", "haut-parleur", "speaker", "realtek", "lautsprecher")
SCREEN = ("ecran", "hdmi", "tele", "tv", "display", "monitor", "nvidia high definition", "intel(r) display", "amd high definition")


def _com():
    """Interfaces COM de Windows pour lister les sorties audio et choisir celle par défaut (IPolicyConfig)."""
    import comtypes
    from comtypes import GUID, COMMETHOD, HRESULT, IUnknown
    from ctypes import POINTER, c_uint, c_void_p
    from ctypes.wintypes import DWORD, LPCWSTR, LPWSTR

    class PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", GUID), ("pid", DWORD)]

    class PROPVARIANT(ctypes.Structure):
        _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                    ("pwszVal", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]

    class IPropertyStore(IUnknown):
        _iid_ = GUID("{886d8eeb-8cf2-4446-8d02-cdba1dbdcf99}")
        _methods_ = [COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(DWORD))),
                     COMMETHOD([], HRESULT, "GetAt", (["in"], DWORD), (["out"], POINTER(PROPERTYKEY))),
                     COMMETHOD([], HRESULT, "GetValue", (["in"], POINTER(PROPERTYKEY)), (["out"], POINTER(PROPVARIANT)))]

    class IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID)), (["in"], DWORD), (["in"], c_void_p),
                               (["out"], POINTER(c_void_p))),
                     COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], DWORD), (["out"], POINTER(POINTER(IPropertyStore)))),
                     COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(LPWSTR))),
                     COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(DWORD)))]

    class IMMDeviceCollection(IUnknown):
        _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
        _methods_ = [COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_uint))),
                     COMMETHOD([], HRESULT, "Item", (["in"], c_uint), (["out"], POINTER(POINTER(IMMDevice))))]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], DWORD), (["in"], DWORD),
                               (["out"], POINTER(POINTER(IMMDeviceCollection)))),
                     COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], DWORD), (["in"], DWORD),
                               (["out"], POINTER(POINTER(IMMDevice))))]

    class IPolicyConfig(IUnknown):  # interface non documentée, utilisée par le panneau Son de Windows
        _iid_ = GUID("{f8679f50-850a-41cf-9c72-430f290290c8}")
        _methods_ = [COMMETHOD([], HRESULT, "GetMixFormat"), COMMETHOD([], HRESULT, "GetDeviceFormat"),
                     COMMETHOD([], HRESULT, "ResetDeviceFormat"), COMMETHOD([], HRESULT, "SetDeviceFormat"),
                     COMMETHOD([], HRESULT, "GetProcessingPeriod"), COMMETHOD([], HRESULT, "SetProcessingPeriod"),
                     COMMETHOD([], HRESULT, "GetShareMode"), COMMETHOD([], HRESULT, "SetShareMode"),
                     COMMETHOD([], HRESULT, "GetPropertyValue"), COMMETHOD([], HRESULT, "SetPropertyValue"),
                     COMMETHOD([], HRESULT, "SetDefaultEndpoint", (["in"], LPCWSTR), (["in"], DWORD)),
                     COMMETHOD([], HRESULT, "SetEndpointVisibility")]

    comtypes.CoInitialize()
    enum = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), IMMDeviceEnumerator,
                                     comtypes.CLSCTX_ALL)
    name_key = PROPERTYKEY(GUID("{a45c254e-df1c-4efd-8020-67d146a850e0}"), 14)  # PKEY_Device_FriendlyName
    return comtypes, enum, name_key, IPolicyConfig, GUID


def master_volume(value=None):
    """Volume général en % (lu sur la sortie par défaut), après l'avoir réglé si value est donné. None = pas lisible."""
    try:
        comtypes, enum, _, _, GUID = _com()
        from comtypes import COMMETHOD, HRESULT, IUnknown
        from ctypes import POINTER, c_float, c_int, c_uint, c_void_p

        class IAudioEndpointVolume(IUnknown):
            _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
            _methods_ = [COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], c_void_p)),
                         COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], c_void_p)),
                         COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(c_uint))),
                         COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float), (["in"], c_void_p)),
                         COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float), (["in"], c_void_p)),
                         COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float))),
                         COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float))),
                         COMMETHOD([], HRESULT, "SetChannelVolumeLevel", (["in"], c_uint), (["in"], c_float), (["in"], c_void_p)),
                         COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar", (["in"], c_uint), (["in"], c_float), (["in"], c_void_p)),
                         COMMETHOD([], HRESULT, "GetChannelVolumeLevel", (["in"], c_uint), (["out"], POINTER(c_float))),
                         COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar", (["in"], c_uint), (["out"], POINTER(c_float))),
                         COMMETHOD([], HRESULT, "SetMute", (["in"], c_int), (["in"], c_void_p)),
                         COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(c_int)))]
        dev = enum.GetDefaultAudioEndpoint(0, 1)
        iid = IAudioEndpointVolume._iid_
        raw = dev.Activate(ctypes.byref(iid), comtypes.CLSCTX_ALL, None)
        vol = ctypes.cast(raw, POINTER(IAudioEndpointVolume))
        if value is not None:
            vol.SetMasterVolumeLevelScalar(max(0.0, min(1.0, float(value) / 100)), None)
            if value > 0:
                vol.SetMute(0, None)
        return round(vol.GetMasterVolumeLevelScalar() * 100)
    except Exception as e:
        log.info("volume non lisible (%s)", type(e).__name__)
        return None


def outputs():
    """[(id, nom, est_par_défaut)] des sorties audio branchées."""
    comtypes, enum, key, _, _ = _com()
    out = []
    default = None
    try:
        default = enum.GetDefaultAudioEndpoint(0, 1).GetId()  # eRender, eMultimedia
    except Exception:
        pass
    coll = enum.EnumAudioEndpoints(0, 1)  # eRender, DEVICE_STATE_ACTIVE
    for i in range(coll.GetCount()):
        dev = coll.Item(i)
        did = dev.GetId()
        try:
            name = dev.OpenPropertyStore(0).GetValue(ctypes.byref(key)).pwszVal or did
        except Exception:
            name = did
        out.append((did, name, did == default))
    return out


def _set_default(did):
    comtypes, _, _, IPolicyConfig, GUID = _com()
    pc = comtypes.CoCreateInstance(GUID("{870af99c-171d-4f9e-af0d-e63df40c2bc9}"), IPolicyConfig, comtypes.CLSCTX_ALL)
    for role in (0, 1, 2):  # console, multimédia, communications
        pc.SetDefaultEndpoint(did, role)


def choose(want: str, devices):
    """Sortie qui correspond à « casque », « enceintes », « écran », ou à un nom (« AirPods », « Realtek »)."""
    w = _norm(want)
    words = HEADSET if any(k in w for k in ("casque", "ecouteur", "airpod", "buds", "bluetooth")) else \
        SPEAKERS if any(k in w for k in ("enceinte", "haut parleur", "haut-parleur", "baffle", "pc", "ordi")) else \
        SCREEN if any(k in w for k in ("ecran", "tele", "tv", "hdmi", "moniteur")) else None
    best = None
    for did, name, _ in devices:
        n = _norm(name)
        if words and any(k in n for k in words):
            if words is SPEAKERS and any(k in n for k in HEADSET + SCREEN):
                continue
            return did, name
        if not words and any(x in n for x in w.split() if len(x) > 2):
            best = best or (did, name)
    return best


def set_output(want: str) -> str:
    try:
        devs = outputs()
    except Exception as e:
        log.warning("sorties audio : %s", e)
        return "Je n'arrive pas à lire les sorties audio de Windows."
    if not devs:
        return "Aucune sortie audio n'est branchée."
    pick = choose(want, devs)
    if not pick:
        return "Je ne trouve pas cette sortie. Sorties disponibles : " + ", ".join(n for _, n, _ in devs[:5]) + "."
    did, name = pick
    if any(d == did and cur for d, _, cur in devs):
        return f"Le son est déjà sur {name}."
    try:
        _set_default(did)
    except Exception as e:
        log.warning("changer la sortie audio : %s", e)
        return f"Windows refuse de passer le son sur {name}."
    try:  # vérification : la sortie par défaut a-t-elle vraiment changé ?
        if not any(d == did and cur for d, _, cur in outputs()):
            return f"J'ai demandé à passer le son sur {name}, mais Windows ne l'a pas pris."
    except Exception:
        pass
    return f"Son passé sur {name}."


def list_outputs() -> str:
    try:
        devs = outputs()
    except Exception:
        return "Je n'arrive pas à lire les sorties audio de Windows."
    if not devs:
        return "Aucune sortie audio n'est branchée."
    cur = next((n for _, n, c in devs if c), None)
    return (f"Le son sort sur {cur}. " if cur else "") + "Sorties disponibles : " + ", ".join(n for _, n, _ in devs) + "."
