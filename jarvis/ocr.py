"""« Lis ce texte » : le texte affiché à l'écran, lu par la reconnaissance de texte de Windows (hors ligne, sans IA,
rien n'est envoyé). Fenêtre au premier plan par défaut, ou tout l'écran."""
import asyncio
import logging
import os
import re
import tempfile

log = logging.getLogger("jarvis")


async def _await(op):
    return await op


def _engine():
    from winrt.windows.media.ocr import OcrEngine
    eng = OcrEngine.try_create_from_user_profile_languages()
    if eng is None:  # aucune langue OCR installée pour le profil : on prend la première disponible
        langs = list(OcrEngine.available_recognizer_languages)
        eng = OcrEngine.try_create_from_language(langs[0]) if langs else None
    return eng


def image_text(path: str) -> str:
    """Texte d'une image (PNG), ligne par ligne."""
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.storage import FileAccessMode, StorageFile

    async def run():
        f = await StorageFile.get_file_from_path_async(os.path.abspath(path))
        stream = await f.open_async(FileAccessMode.READ)
        dec = await BitmapDecoder.create_async(stream)
        bmp = await dec.get_software_bitmap_async()
        eng = _engine()
        if eng is None:
            raise RuntimeError("aucune langue de reconnaissance de texte installée")
        res = await eng.recognize_async(bmp)
        return "\n".join(line.text for line in res.lines)
    return asyncio.run(run())


def _grab(window=True):
    """Capture de la fenêtre au premier plan (hors Jarvis) ou de tout l'écran -> chemin PNG temporaire."""
    from PIL import ImageGrab
    box = None
    if window:
        try:
            import ctypes
            from ctypes import wintypes
            from .fenetres import app_windows
            wins = app_windows()
            if wins:
                hwnd = wins[0][0]
                r = wintypes.RECT()
                # coordonnées physiques (affichage à 125/150 %)
                ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r))
                if r.right - r.left > 50 and r.bottom - r.top > 50:
                    box = (r.left, r.top, r.right, r.bottom)  # (négatif = écran à gauche du principal)
        except Exception:
            box = None
    img = ImageGrab.grab(bbox=box, all_screens=True)  # tous les écrans : une fenêtre sur le 2e donnait une image noire
    if img.width < 1400:  # petit texte : on agrandit, la reconnaissance est bien meilleure
        img = img.resize((img.width * 2, img.height * 2))
    try:  # Windows refuse une image plus grande que sa limite (deux écrans 4K)
        from winrt.windows.media.ocr import OcrEngine
        top = int(OcrEngine.max_image_dimension)
        if max(img.size) > top:
            img.thumbnail((top, top))
    except Exception:
        pass
    fd, path = tempfile.mkstemp(suffix=".png", prefix="jarvis_ocr_")
    os.close(fd)
    img.save(path)
    return path


def clean(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if len(ln) > 2 and re.search(r"[A-Za-zÀ-ÿ]{2}", ln)]  # pas de bouts d'icônes
    return "\n".join(lines)


def screen_text(window=True) -> str:
    path = _grab(window)
    try:
        return clean(image_text(path))
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def read_screen(window=True, limit=700) -> str:
    """Pour la voix : le texte de la fenêtre de devant, raccourci."""
    try:
        txt = screen_text(window)
    except Exception as e:
        log.warning("lecture de l'écran : %s", e)
        return "Je n'arrive pas à lire le texte de l'écran."
    if not txt:
        return "Je ne vois pas de texte lisible à l'écran."
    flat = " ".join(txt.split("\n"))
    if len(flat) > limit:
        cut = flat[:limit]
        flat = cut[: cut.rfind(" ")] + "… (la suite est trop longue à lire)"
    return flat
