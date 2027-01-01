"""Index des fichiers du PC : Jarvis apprend les NOMS et EMPLACEMENTS des fichiers et dossiers (jamais leur contenu)
pour retrouver tout de suite « mon rapport de stage » -> Documents\\Cours\\Rapport_Stage_v3_FINAL.docx,
même si la reconnaissance vocale a entendu « rapport de stade ».
Analyse complète au premier démarrage, puis mise à jour discrète toutes les heures. Tout reste sur le PC (fichiers.db)."""
import difflib
import json
import logging
import os
import re
import sqlite3
import threading
import time
import unicodedata
from pathlib import Path

from . import sons
from . import config
from .config import APP_DIR

log = logging.getLogger("jarvis")
DB = APP_DIR / "fichiers.db"
OPENS = APP_DIR / "fichiers_ouverts.json"  # combien de fois chaque fichier a été ouvert par Jarvis (priorité)
REFRESH = 3600            # mise à jour toutes les heures
FIRST_DELAY = 20          # on laisse Jarvis démarrer avant la première analyse
MAX_ENTRIES = 600_000     # garde-fou (très gros disques)
MAX_DEPTH = 14
MIN_SCORE = 0.72          # en dessous : « je ne trouve pas » plutôt qu'un mauvais fichier
CHOICE_SECONDS = 180      # « le deuxième » marche pendant 3 minutes après la question

# dossiers système / techniques : inutiles pour retrouver « mon fichier »
SKIP_DIRS = {
    "windows", "windows.old", "program files", "program files (x86)", "programdata", "$recycle.bin",
    "system volume information", "recovery", "perflogs", "msocache", "$windows.~bt", "$windows.~ws", "$winreagent",
    "appdata", "application data", "local settings", "intel", "amd", "nvidia", "drivers", "config.msi",
    "node_modules", "__pycache__", "site-packages", "dist-packages", ".git", ".svn", ".hg", "venv", ".venv",
    "_internal", "cache", "caches", "temp", "tmp", "onedrivetemp", ".vs", ".idea", "bower_components",
    "all users", "default", "default user", "public", "obj", "packages", ".gradle", ".m2", ".nuget", ".cargo",
    "shadercache", "dumps", "crashdumps", "logs",
}
# fichiers techniques (bibliothèques, données de jeux, journaux…) : jamais demandés à la voix
SKIP_EXT = {
    ".dll", ".sys", ".tmp", ".pyc", ".pyd", ".so", ".o", ".obj", ".class", ".cache", ".lock", ".log", ".dat",
    ".mui", ".cat", ".manifest", ".etl", ".ldb", ".idx", ".pdb", ".lib", ".pak", ".bin", ".asset", ".assets",
    ".bundle", ".uasset", ".uexp", ".ubulk", ".vpk", ".ini", ".cfg", ".db-journal", ".db-wal", ".db-shm",
    ".blf", ".regtrans-ms", ".ico", ".cur", ".nls", ".tlb", ".ocx", ".ax", ".drv", ".efi", ".msp", ".sig",
    ".crdownload", ".part", ".map", ".meta", ".ds_store",
}
# coffres de mots de passe, clés : on ne les retient même pas de nom
SECRET_EXT = {".kdbx", ".kdb", ".pem", ".key", ".pfx", ".p12", ".ppk", ".gpg", ".asc", ".wallet", ".keystore",
              ".jks", ".ovpn"}
# ce qui LANCE quelque chose : toujours une confirmation avant
RISKY_EXT = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".msi", ".reg",
             ".scr", ".com", ".hta", ".jar", ".lnk", ".url", ".py", ".pyw", ".appref-ms", ".cpl", ".msc"}
IMG = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".bmp", ".tif", ".tiff", ".raw", ".cr2", ".nef", ".svg"}
VID = {".mp4", ".mkv", ".mov", ".avi", ".wmv", ".webm", ".m4v", ".flv"}
AUD = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac", ".wma"}
KINDS = {  # « ouvre la photo… », « le pdf… », « le tableau… »
    "photo": IMG, "image": IMG, "video": VID, "film": VID, "pdf": {".pdf"},
    "word": {".doc", ".docx", ".odt", ".rtf"}, "texte": {".txt", ".doc", ".docx", ".odt", ".rtf", ".md"},
    "excel": {".xls", ".xlsx", ".xlsm", ".csv", ".ods"}, "tableau": {".xls", ".xlsx", ".xlsm", ".csv", ".ods"},
    "powerpoint": {".ppt", ".pptx", ".odp", ".key"}, "presentation": {".ppt", ".pptx", ".odp"},
    "diapo": {".ppt", ".pptx", ".odp"}, "audio": AUD, "son": AUD,
}
STOP = {"mon", "ma", "mes", "le", "la", "les", "l", "de", "du", "des", "d", "un", "une", "fichier", "fichiers",
        "document", "documents", "doc", "et", "a", "en", "sur", "pour", "au", "aux", "ce", "cette", "qui", "s",
        "appelle", "nomme", "intitule", "dans", "avec", "son", "sa", "ses", "mien", "dossier"}

# mots de version qu'on ne dit pas à voix haute : « Rapport_Stage_v3_FINAL » = « rapport de stage »
NOISE = {"v", "final", "finale", "def", "definitif", "definitive", "ok", "copie", "copy", "new", "nouveau", "old",
         "version", "vf", "img", "dsc", "scan", "fr", "en", "doc", "docx", "pdf"}

_lock = threading.Lock()
_state = {"scanning": False, "count": 0, "done_at": 0.0}
_last = {"items": [], "at": 0.0}  # dernière question « lequel ? »
_startfile = getattr(os, "startfile", None)  # remplaçable dans les tests


# ---------- mots ----------
def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", str(s).lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def tokens(name: str) -> list:
    """« Rapport_StageV3-FINAL » -> ['rapport', 'stage', 'v', '3', 'final']"""
    name = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(name))
    return re.findall(r"[a-z]+|\d+", norm(name))


def _key(name: str, is_dir: bool) -> str:
    stem = name if is_dir else os.path.splitext(name)[0]
    return " " + " ".join(tokens(stem)) + " "


# ---------- analyse du disque ----------
def default_roots(cfg=None) -> list:
    """Disques fixes du PC (C:, D:…) + dossiers autorisés. Hors Windows : le dossier personnel."""
    roots = list((cfg or {}).get("file_index_roots") or [])
    if roots:
        return roots
    roots.append(str(Path.home()))  # d'abord les fichiers de l'utilisateur (les plus demandés)
    if os.name == "nt":
        import ctypes
        import string
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i, letter in enumerate(string.ascii_uppercase):
            if mask >> i & 1:
                root = f"{letter}:\\"
                if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:  # disque fixe (pas CD, réseau ni clé USB)
                    roots.append(root)
    home = os.path.normcase(str(Path.home()))
    for f in (cfg or {}).get("allowed_folders", []):  # Documents déplacé sur D:… : aussi avant le reste des disques
        if not os.path.normcase(str(f)).startswith(home) and f not in roots:
            roots.insert(1, f)
    return roots


def _skip_dir(entry, home_users: str) -> bool:
    n = entry.name.lower()
    if n.startswith((".", "$", "~")) or n in SKIP_DIRS:
        return True
    try:
        if entry.is_symlink():
            return True
        attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
        if attrs & 0x6:  # caché ou système
            return True
        if attrs & 0x400:  # point d'analyse : on saute les jonctions (« Mes musiques »…), PAS les dossiers OneDrive
            tag = getattr(os.lstat(entry.path), "st_reparse_tag", 0)
            if tag in (0xA0000003, 0xA000000C):
                return True
    except OSError:
        return True
    p = entry.path.lower()
    # C:\Users : seulement le dossier de l'utilisateur
    if home_users and os.path.dirname(p.rstrip("\\/")) == home_users and p != _HOME:
        return True
    return False


_HOME = str(Path.home()).lower()


def _background():
    """Analyse en priorité basse (processeur ET disque) : l'utilisateur ne doit rien sentir."""
    if os.name == "nt":
        try:
            import ctypes
            k = ctypes.windll.kernel32
            k.SetThreadPriority(k.GetCurrentThread(), 0x00010000)  # THREAD_MODE_BACKGROUND_BEGIN
        except Exception:
            pass


def scan(cfg=None, roots=None, pause=0.002) -> int:
    """Analyse complète. Écrit un nouvel index à côté puis le remplace d'un coup (les recherches continuent pendant)."""
    roots = roots or default_roots(cfg)
    _state["scanning"] = True
    t0 = time.time()
    tmp = DB.with_name("fichiers.new.db")
    try:
        tmp.unlink()
    except OSError:
        pass
    con = sqlite3.connect(str(tmp))
    con.execute("CREATE TABLE f (path TEXT, name TEXT, key TEXT, dir INTEGER, mtime REAL, ext TEXT)")
    home_users = os.path.dirname(_HOME) if os.name == "nt" else ""
    batch, n, seen = [], 0, set()
    try:
        for root in roots:
            key = os.path.normcase(os.path.abspath(root)).rstrip("\\/")
            if not os.path.isdir(root) or key in seen:
                continue
            seen.add(key)
            stack = [(root, 0)]
            while stack and n < MAX_ENTRIES:
                d, depth = stack.pop()
                try:
                    it = list(os.scandir(d))
                except OSError:
                    continue
                for e in it:
                    try:
                        is_dir = e.is_dir(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_dir:
                        if _skip_dir(e, home_users) or os.path.normcase(e.path).rstrip("\\/") in seen:
                            continue  # (dossier déjà analysé en premier, ex. le dossier personnel)
                        if depth < MAX_DEPTH:
                            stack.append((e.path, depth + 1))
                        ext = ""
                    else:
                        if e.name.startswith(("~$", ".")):
                            continue
                        ext = os.path.splitext(e.name)[1].lower()
                        if ext in SKIP_EXT or ext in SECRET_EXT:
                            continue
                    try:
                        e.path.encode("utf-8")
                        mt = e.stat(follow_symlinks=False).st_mtime
                    except UnicodeEncodeError:  # nom abîmé (caractère impossible) : UN seul faisait échouer toute l'analyse
                        continue
                    except OSError:
                        mt = 0
                    batch.append((e.path, e.name, _key(e.name, is_dir), int(is_dir), mt, ext))
                    n += 1
                if len(batch) >= 3000:
                    con.executemany("INSERT INTO f VALUES (?,?,?,?,?,?)", batch)
                    batch = []
                    if pause:
                        time.sleep(pause)
        if batch:
            con.executemany("INSERT INTO f VALUES (?,?,?,?,?,?)", batch)
        con.commit()
    finally:
        con.close()
    with _lock:
        os.replace(str(tmp), str(DB))
    _state.update(scanning=False, count=n, done_at=time.time())
    log.info("fichiers : %d noms appris en %.0f s (%s)", n, time.time() - t0, ", ".join(roots))
    return n


def count():
    """(fichiers, dossiers) connus par l'index (dossiers système et cachés exclus) ; None si pas encore d'index."""
    if not DB.exists():
        return None
    with _lock:  # (une lecture en cours empêche Windows de remplacer la liste à la fin d'une analyse)
        con = sqlite3.connect(str(DB))
        try:
            return tuple(con.execute("SELECT COALESCE(SUM(dir = 0), 0), COALESCE(SUM(dir = 1), 0) FROM f").fetchone())
        except sqlite3.Error:
            return None
        finally:
            con.close()


def count_answer(t: str) -> str:
    c = count()
    if c is None:
        return ("Je n'ai pas encore la liste de vos fichiers : cochez « Retrouver mes fichiers » dans les Réglages, "
                "puis laissez-moi quelques minutes.")
    files, dirs = c
    n = lambda x: f"{x:,}".replace(",", " ")
    if re.search(r"\bdossiers?\b", t) and not re.search(r"\bfichiers?\b", t):
        head = f"Vous avez {n(dirs)} dossiers"
    elif re.search(r"\bfichiers?\b", t) and not re.search(r"\bdossiers?\b", t):
        head = f"Vous avez {n(files)} fichiers"
    else:
        head = f"Vous avez {n(dirs)} dossiers et {n(files)} fichiers"
    return head + " (sans compter les dossiers de Windows et des programmes)."


def ready() -> bool:
    return DB.exists()


def start(cfg):
    """Analyse au premier démarrage, puis toutes les heures, dans un fil à part en priorité basse."""
    if not cfg.get("index_files", True):
        return
    if _state.get("started"):
        if not DB.exists():
            _kick.set()  # case recochée : l'analyse repart tout de suite (avant : jusqu'à une heure d'attente)
        return
    _state["started"] = True

    def run():
        _background()
        time.sleep(FIRST_DELAY)
        while True:
            try:
                age = time.time() - DB.stat().st_mtime if DB.exists() else REFRESH
                if age >= REFRESH and cfg.get("index_files", True):  # case décochée entre-temps : plus rien
                    scan(cfg)
            except Exception:
                _state["scanning"] = False
                log.exception("index des fichiers")
            _kick.wait(REFRESH)
            _kick.clear()
    threading.Thread(target=run, daemon=True, name="fichiers").start()


_kick = threading.Event()


# ---------- recherche ----------
def _opens() -> dict:
    try:
        return json.loads(OPENS.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _opened(path: str):
    d = _opens()
    d[path] = d.get(path, 0) + 1
    if len(d) > 2000:
        d = dict(sorted(d.items(), key=lambda kv: -kv[1])[:1500])
    try:
        config.write_json(OPENS, d, indent=None, backup=False)
    except OSError:
        pass


def _word_score(q: str, w: str) -> float:
    if q == w:
        return 1.0
    if q.isdigit() or w.isdigit():
        return 0.0
    if len(q) >= 3 and w.startswith(q):
        return 0.9   # « rap » -> « rapport »
    if len(w) >= 4 and q.startswith(w):
        return 0.85  # « rapports » -> « rapport »
    if sons.same_word(q, w):
        return 0.9   # même prononciation : « fotos » -> « photos », « rapor » -> « rapport »
    r = difflib.SequenceMatcher(None, q, w).ratio()
    return r * 0.95 if r >= 0.7 else 0.0  # « stade » ≈ « stage »


def score(query_tokens: list, name_tokens: list) -> float:
    if not query_tokens or not name_tokens:
        return 0.0
    tot = sum(max(_word_score(q, w) for w in name_tokens) for q in query_tokens)
    s = tot / len(query_tokens)
    meaningful = {w for w in name_tokens if w not in NOISE and len(w) > 1 and not w.isdigit()}
    extra = max(0, len(meaningful) - len(query_tokens))
    return s - min(0.1, 0.03 * extra)  # le nom le plus « serré » passe devant


def query_tokens(query: str) -> list:
    return [t for t in tokens(query) if t not in STOP]


def find(query: str, kind: str = None, limit: int = 5, dirs_only: bool = False) -> list:
    """Meilleurs fichiers/dossiers pour un nom approximatif : [{path, name, dir, mtime, score}, …]."""
    qt = query_tokens(query)
    if not qt or not DB.exists():
        return []
    exts = KINDS.get(norm(kind or "").rstrip("s"))
    likes, params = [], []
    for t in qt:
        likes.append("(key LIKE ?) * 2")
        params.append(f"% {t}%")
        if len(t) >= 4:
            likes.append("(key LIKE ?)")
            params.append(f"% {t[:3]}%")
    expr = " + ".join(likes)
    where = "dir = 1 AND " if dirs_only else ""
    sql = f"SELECT path, name, key, dir, mtime, ext, ({expr}) AS s FROM f WHERE {where}({expr}) > 0 " \
          f"ORDER BY s DESC, mtime DESC LIMIT 4000"
    with _lock:
        con = sqlite3.connect(str(DB))
        try:
            rows = con.execute(sql, params + params).fetchall()
        except sqlite3.Error as e:  # liste abîmée (coupure) : refaite tout de suite au lieu d'échouer à chaque demande
            log.error("liste des fichiers illisible : %s", e)
            rows = None
        finally:
            con.close()
        if rows is None:
            try:
                DB.unlink()
            except OSError:
                pass
            _kick.set()
            return []
    opens, now, out = _opens(), time.time(), []
    for path, name, key, is_dir, mt, ext, _ in rows:
        if exts and not is_dir and ext not in exts:
            continue
        sc = score(qt, key.split())
        if sc < MIN_SCORE:
            continue
        if exts and not is_dir:
            sc += 0.03  # c'est bien le genre demandé (photo, pdf…)
        if now - (mt or 0) < 30 * 86400:
            sc += 0.04  # modifié ce mois-ci
        sc += min(0.09, 0.03 * opens.get(path, 0))
        out.append({"path": path, "name": name, "dir": bool(is_dir), "mtime": mt, "score": round(sc, 3)})
    out.sort(key=lambda h: (-h["score"], -(h["mtime"] or 0)))
    best = {}
    for h in out:  # même fichier en double (copie) : on garde le plus récent
        best.setdefault(h["path"].lower(), h)
    return list(best.values())[:limit]


def paths(query: str, dirs_only=False, limit=15) -> list:
    return [h["path"] for h in find(query, limit=limit, dirs_only=dirs_only)]


# ---------- réponses ----------
def _where(h) -> str:
    parent = Path(h["path"]).parent
    parts = [p for p in parent.parts if p not in ("\\", "/") and not p.endswith(":\\")]
    home = Path.home().parts
    if parent.parts[:len(home)] == home:
        parts = list(parent.parts[len(home):])
    label = " › ".join(parts[-2:]) if parts else str(parent)
    return label


def _date(h) -> str:
    if not h.get("mtime"):
        return ""
    return time.strftime(" (modifié le %d/%m)", time.localtime(h["mtime"]))


def _pretty(h) -> str:
    return h["name"] if h["dir"] else os.path.splitext(h["name"])[0]


def _allowed(path: str, cfg) -> bool:
    p = os.path.normcase(os.path.abspath(path))
    for f in (cfg or {}).get("allowed_folders", []):
        base = os.path.normcase(os.path.abspath(f))
        if p == base or p.startswith(base.rstrip("\\/") + os.sep):
            return True
    return False


def open_hit(h, confirm=None, cfg=None) -> str:
    path, name = h["path"], _pretty(h)
    if not os.path.exists(path):
        return f"« {name} » n'est plus là (déplacé ou supprimé). Je mets à jour ma liste à la prochaine analyse."
    ext = os.path.splitext(path)[1].lower()
    if (not h["dir"] and ext in RISKY_EXT) or not _allowed(path, cfg):
        what = "lancer le programme" if ext in RISKY_EXT and not h["dir"] else "ouvrir"
        if not confirm or not confirm(f"Je dois {what} « {name} », dans {_where(h)}. Vous confirmez ?"):
            return "D'accord, je n'ouvre rien."
    if _startfile is None:
        return "Ouverture impossible sur ce système."
    _startfile(path)
    _opened(path)
    return f"Dossier {name} ouvert." if h["dir"] else f"J'ouvre {name}."


def open_best(query: str, kind: str = None, confirm=None, cfg=None, miss=True):
    """« Ouvre mon rapport de stage ». miss=False : None si rien trouvé (le routeur laisse l'IA essayer)."""
    hits = find(query, kind)
    if not hits:
        if not miss:
            return None
        if _state["scanning"] and not _state["count"]:
            return "J'apprends encore les fichiers du PC (première analyse), réessayez dans quelques minutes."
        # nom MAL ENTENDU : l'IA propose quelques noms, gardés seulement s'ils existent VRAIMENT sur le PC
        hits = sons.verified(query, "fichier", lambda h: [x for x in find(h, kind) if x["score"] >= 0.9])[1] or []
        if not hits:
            return f"Je ne trouve aucun fichier qui ressemble à « {query} »."
    top = hits[0]
    close = [h for h in hits if top["score"] - h["score"] < 0.02]  # vraie égalité (même nom en pdf et en docx)
    if len(close) > 1:
        close = close[:3]
        _last.update(items=close, at=time.time())
        nums = ("premier", "deuxième", "troisième")
        parts = [f"le {nums[i]}, {_pretty(h)} dans {_where(h)}{_date(h)}" for i, h in enumerate(close)]
        return "J'en ai trouvé plusieurs : " + " ; ".join(parts) + ". Lequel ? Dites « le premier », « le deuxième »…"
    return open_hit(top, confirm, cfg)


ORDINALS = {"premier": 1, "premiere": 1, "1er": 1, "1": 1, "un": 1, "deuxieme": 2, "second": 2, "seconde": 2,
            "2": 2, "deux": 2, "troisieme": 3, "3": 3, "trois": 3}
def pending() -> bool:
    return bool(_last["items"]) and time.time() - _last["at"] < CHOICE_SECONDS


def pick(word: str, confirm=None, cfg=None):
    """Réponse à « Lequel ? » : « le deuxième »."""
    if not pending():
        return None
    i = ORDINALS.get(norm(word), 0) - 1
    items = _last["items"]
    if not 0 <= i < len(items):
        return f"Il n'y en a que {len(items)}."
    _last.update(items=[], at=0.0)
    return open_hit(items[i], confirm, cfg)


def where(query: str, kind: str = None):
    """« Où est mon rapport de stage ? » -> emplacement, sans rien ouvrir. None si rien (l'IA prend le relais)."""
    hits = find(query, kind, limit=3)
    if not hits:
        return None
    top = hits[0]
    s = f"{_pretty(top)} est dans {_where(top)}{_date(top)}."
    others = [h for h in hits[1:] if top["score"] - h["score"] < 0.06]
    if others:
        s += " Il y a aussi " + " et ".join(f"{_pretty(h)} dans {_where(h)}" for h in others) + "."
    return s


def status() -> str:
    if _state["scanning"]:
        return "Analyse des fichiers en cours…"
    if not DB.exists():
        return "Pas encore analysé."
    try:
        with _lock:
            con = sqlite3.connect(str(DB))
            n = con.execute("SELECT COUNT(*) FROM f").fetchone()[0]
            con.close()
    except sqlite3.Error:
        return "Index illisible : il sera refait à la prochaine analyse."
    return f"{n} fichiers et dossiers connus (mis à jour {time.strftime('%d/%m à %H:%M', time.localtime(DB.stat().st_mtime))})."


def forget_all() -> str:
    """Case décochée dans les Réglages : on efface tout ce qui a été appris."""
    import gc
    with _lock:
        for p in (DB, OPENS, DB.with_name("fichiers.new.db")):
            for _ in range(20):  # Windows : l'antivirus ou une lecture en cours peut garder le fichier ouvert un instant
                try:
                    p.unlink()
                    break
                except FileNotFoundError:
                    break
                except OSError:
                    gc.collect()
                    time.sleep(0.15)
    return "Liste des fichiers effacée."
