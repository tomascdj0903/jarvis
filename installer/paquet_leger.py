"""Mise à jour légère (audit point 4) : lancé par release.yml juste après PyInstaller.

1. Calcule l'EMPREINTE des bibliothèques (tout le dossier sauf le code de Jarvis : exe, pages web, images) et l'écrit
   dans dist/Jarvis/deps.txt (le PC installé sait ainsi quelles bibliothèques il a).
2. Fabrique Jarvis-Windows-code.zip (seulement le code : quelques Mo) + .sha256, et Jarvis-Windows-code.deps
   (l'empreinte, lue par updater.check SANS rien télécharger de gros).
Le PC dont deps.txt est identique prend le petit zip ; sinon le gros zip complet, comme avant.

Usage : python installer/paquet_leger.py dist/Jarvis [dossier_de_sortie]
"""
import hashlib
import sys
import zipfile
from pathlib import Path

# ce qui change à chaque version (le reste = bibliothèques, identiques tant que requirements.txt ne bouge pas)
LIGHT_FILES = {"Jarvis.exe", "deps.txt", "deps.lst", "_internal/base_library.zip"}
LIGHT_DIRS = ("_internal/jarvis/", "_internal/assets/")


def is_light(rel: str) -> bool:
    return rel in LIGHT_FILES or rel.startswith(LIGHT_DIRS)


def manifest(root: Path) -> list:
    """[(empreinte, chemin)] de chaque bibliothèque (deps.lst : sert à trouver un fichier qui change à chaque build)."""
    out = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        # RECORD (liste d'installation de pip) est réécrit quand les tests tournent avant la construction : seul
        # fichier qui changeait d'un build à l'autre (mesuré le 19/12), et inutile pour faire tourner Jarvis
        if is_light(rel) or "__pycache__" in rel or rel.endswith(".dist-info/RECORD"):
            continue
        out.append((hashlib.sha256(p.read_bytes()).hexdigest(), rel))
    return out


def fingerprint(root: Path) -> str:
    h = hashlib.sha256()
    for sha, rel in manifest(root):
        h.update(rel.encode() + b"\0" + sha.encode() + b"\n")
    return h.hexdigest()


def build(root: Path, out: Path):
    root, out = Path(root), Path(out)
    fp = fingerprint(root)
    (root / "deps.txt").write_text(fp + "\n", encoding="ascii")
    (root / "deps.lst").write_text("".join(f"{sha}  {rel}\n" for sha, rel in manifest(root)), encoding="utf-8")
    z = out / "Jarvis-Windows-code.zip"
    n = 0
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(root.rglob("*")):
            rel = p.relative_to(root).as_posix()
            if p.is_file() and is_light(rel):
                zf.write(p, "Jarvis/" + rel)
                n += 1
    sha = hashlib.sha256(z.read_bytes()).hexdigest()
    (out / "Jarvis-Windows-code.zip.sha256").write_text(f"{sha}  {z.name}\n", encoding="ascii")
    (out / "Jarvis-Windows-code.deps").write_text(fp + "\n", encoding="ascii")
    big = sorted(((p.stat().st_size, p.relative_to(root).as_posix()) for p in root.rglob("*") if p.is_file()),
                 reverse=True)[:8]
    print(f"empreinte des bibliothèques : {fp[:16]}…  |  paquet léger : {n} fichiers, {z.stat().st_size / 2**20:.1f} Mo")
    for size, rel in big:
        print(f"  {size / 2**20:7.1f} Mo  {rel}{'  (léger)' if is_light(rel) else ''}")
    return fp


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2] if len(sys.argv) > 2 else "."))
