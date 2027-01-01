"""Fichiers et dossiers : recherche, ouverture, rangement des téléchargements (sorti de actions.py)."""
import logging
import os
import re
from pathlib import Path

from . import actions as core
from . import annuler

log = logging.getLogger("jarvis")


# ---------- Fichiers ----------
def _allowed(p: Path, cfg) -> bool:
    p = p.resolve()
    for f in cfg["allowed_folders"]:
        try:
            if p.is_relative_to(Path(f).resolve()):
                return True
        except (OSError, ValueError):
            pass
    return False


def _key(name: str) -> str:
    """« Jarvis-Windows », « jarvis windows », « Jarvis_Windows.zip » -> « jarviswindows »"""
    return re.sub(r"[^a-z0-9]", "", core._norm_txt(name))


def _search(query: str, cfg, dirs_only=False, limit=15, depth=4):
    try:  # index des fichiers du PC (appris au démarrage) : instantané, tolère les fautes de reconnaissance
        from . import fichiers
        if fichiers.ready():
            found = fichiers.paths(query, dirs_only=dirs_only, limit=limit)
            if found:
                return found
    except Exception:
        log.exception("index des fichiers")
    q = _key(query)
    if not q:
        return []
    hits = []
    for folder in cfg["allowed_folders"]:
        root = Path(folder)
        if not root.exists():
            continue
        stack = [(root, 0)]
        while stack:
            d, lv = stack.pop()
            try:
                entries = list(os.scandir(d))
            except OSError:
                continue
            for e in entries:
                if e.name.startswith((".", "$")) or e.name in ("node_modules", "_internal", "AppData"):
                    continue
                is_dir = e.is_dir(follow_symlinks=False)
                k = _key(Path(e.name).stem if not is_dir else e.name)
                if (not dirs_only or is_dir) and (q == k or q in k):
                    hits.append((0 if q == k else 1, 0 if is_dir else 1, len(k), e.path))
                if is_dir and lv < depth:
                    stack.append((e.path, lv + 1))
    hits.sort()
    return [h[3] for h in hits[:limit]]


def find_files(query: str, cfg) -> str:
    return "\n".join(_search(query, cfg)) or "Aucun fichier trouvé."


def is_shortcut(path: str) -> bool:
    """Raccourci d'appli (.lnk/.url) du menu Démarrer ou du Bureau."""
    p = str(path).lower()  # (OneDrive en français appelle le Bureau « Bureau », pas « Desktop »)
    return p.endswith((".lnk", ".url")) and any(k in p for k in ("\\start menu\\", "\\menu démarrer\\", "\\desktop\\", "\\bureau\\"))


def open_path(path: str, cfg) -> str:
    p = Path(os.path.expandvars(os.path.expanduser(path)))
    if not p.exists():
        return "Ce chemin n'existe pas."
    if is_shortcut(str(p)):
        try:
            os.startfile(str(p))
        except OSError:
            return core.open_app(p.stem)  # raccourci cassé : on passe par l'appli installée (Store…)
        return f"{p.stem} lancé."
    if not _allowed(p, cfg):
        return "Ce dossier n'est pas dans les dossiers autorisés."
    os.startfile(str(p))
    return f"{p.stem} ouvert."


def open_folder(name: str, cfg=None) -> str:
    known = {"bureau": "Desktop", "documents": "Documents", "telechargements": "Downloads",
             "téléchargements": "Downloads", "musique": "Music", "images": "Pictures", "vidéos": "Videos",
             "videos": "Videos", "photos": "Pictures"}
    sub = known.get(name.lower().strip())
    if sub:
        from . import config as _c
        real = Path(_c.known_folder(sub))
        if real.exists():
            os.startfile(str(real)); core.bring_to_front(exes=("explorer.exe",), delay=0.8)
            return f"Dossier {name} ouvert."
    from . import config as _c
    hits = _search(name, cfg or _c.load(), dirs_only=True, limit=1)
    if hits:
        os.startfile(hits[0]); core.bring_to_front(exes=("explorer.exe",), delay=0.8)
        return f"Dossier {Path(hits[0]).name} ouvert."
    return f"Je ne trouve aucun dossier nommé « {name} »."


def organize_downloads(cfg) -> str:
    from . import config as _c
    dl = Path(_c.known_folder("Downloads"))
    groups = {"Images": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic"},
              "Documents": {".pdf", ".docx", ".doc", ".xlsx", ".pptx", ".txt", ".csv"},
              "Musique": {".mp3", ".wav", ".flac", ".m4a"}, "Vidéos": {".mp4", ".mkv", ".mov", ".avi"},
              "Archives": {".zip", ".rar", ".7z"}, "Installateurs": {".exe", ".msi"}}
    moved, busy = [], 0
    for f in list(dl.iterdir()):
        if f.is_file():
            g = next((g for g, exts in groups.items() if f.suffix.lower() in exts), None)
            dest = dl / g / f.name if g else None
            if not dest or dest.exists():
                continue
            try:
                dest.parent.mkdir(exist_ok=True)
                f.rename(dest)
                moved.append((f, dest))
            except OSError:  # fichier ouvert ou en cours de téléchargement : les autres sont rangés quand même
                busy += 1

    def back():
        n = 0
        for src, dest in moved:
            try:
                if not src.exists():
                    dest.rename(src)
                    n += 1
            except OSError:
                pass
        return f"{n} fichier{'s' if n > 1 else ''} remis à leur place."
    if moved:
        annuler.push("le rangement des téléchargements", back)
    n = len(moved)
    return (f"{n} fichier{'s' if n > 1 else ''} rangé{'s' if n > 1 else ''} dans Téléchargements." if n else "Rien à ranger dans Téléchargements.") + \
        (f" {busy} en cours d'utilisation, laissé{'s' if busy > 1 else ''} en place." if busy else "")
