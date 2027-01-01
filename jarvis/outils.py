"""Un seul endroit pour parler à Windows : programmes lancés, PowerShell, presse-papiers.

Avant, chaque module le faisait à sa façon, avec chaque fois les mêmes pièges (1er janvier 2027) :
- un texte glissé dans la commande : « Captures d'écran » contient une apostrophe -> commande cassée, capture jamais copiée ;
- pas de limite de temps -> Jarvis bloqué si Windows ne répond pas ;
- les accents abîmés entre Python et PowerShell.
Ici : les textes passent par des variables (jamais dans la commande), toujours une limite de temps, toujours en UTF-8."""
import ctypes
import logging
import os
import subprocess
import time

log = logging.getLogger("jarvis")
NO_WINDOW = 0x08000000


def run(args, timeout=20, **kw):
    """Lance un programme sans fenêtre et attend (au plus `timeout` s). Jamais d'exception : returncode = -1 si ça n'a pas marché."""
    kw.setdefault("capture_output", True)
    if os.name == "nt":
        kw.setdefault("creationflags", NO_WINDOW)
    try:
        return subprocess.run(args, text=True, encoding="utf-8", errors="replace", timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        log.warning("%s : pas de réponse après %s s", args[0], timeout)
        return subprocess.CompletedProcess(args, -1, "", "temps dépassé")
    except OSError as e:
        log.warning("%s : %s", args[0], e)
        return subprocess.CompletedProcess(args, -1, "", str(e))


def powershell(script: str, timeout=20, sta=False, **texts):
    """Commande PowerShell. Les textes sont donnés à part et lus par $env:JARVIS_NOM : powershell("… $env:JARVIS_CHEMIN", chemin=p)."""
    env = {**os.environ, **{f"JARVIS_{k.upper()}": str(v) for k, v in texts.items()}}
    return run(["powershell", "-NoProfile", *(["-STA"] if sta else []), "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script],
               timeout=timeout, env=env)


def set_clipboard(text: str) -> bool:
    """Met un texte dans le presse-papiers, directement par Windows : accents, € et emojis intacts, immédiat."""
    if os.name != "nt":
        return False
    from ctypes import wintypes
    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    u.OpenClipboard.argtypes, u.OpenClipboard.restype = [wintypes.HWND], wintypes.BOOL
    u.SetClipboardData.argtypes, u.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
    k.GlobalAlloc.argtypes, k.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
    k.GlobalLock.argtypes, k.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
    k.GlobalUnlock.argtypes, k.GlobalFree.argtypes = [wintypes.HGLOBAL], [wintypes.HGLOBAL]
    data = (str(text).replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le", errors="surrogatepass")
    for _ in range(20):  # une autre appli tient parfois le presse-papiers une fraction de seconde
        if u.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        u.EmptyClipboard()
        h = k.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        p = k.GlobalLock(h) if h else None
        if not p:
            return False
        ctypes.memmove(p, data, len(data))
        k.GlobalUnlock(h)
        if not u.SetClipboardData(13, h):  # CF_UNICODETEXT ; en cas de succès, Windows devient propriétaire de la mémoire
            k.GlobalFree(h)
            return False
        return True
    finally:
        u.CloseClipboard()


def set_clipboard_image(path) -> bool:
    """Copie une image (Ctrl+V direct dans Discord, WhatsApp…)."""
    r = powershell("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
                   "$i=[Drawing.Image]::FromFile($env:JARVIS_IMAGE); [Windows.Forms.Clipboard]::SetImage($i); $i.Dispose(); 'copie ok'",
                   timeout=15, sta=True, image=path)
    return "copie ok" in (r.stdout or "")
