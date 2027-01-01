"""Contrôles automatiques sur TOUT le code de Jarvis (demande de Tomas, 1er janvier 2027 : « que les erreurs soient évitées à tout prix »).

Chaque contrôle correspond à une vraie erreur déjà rencontrée, que les essais ne voyaient pas :
  1. un nom défini deux fois dans un fichier : le 2e efface le 1er (« ferme l'onglet » cassé par deux listes BROWSERS) ;
  2. une fonction, un attribut ou un argument qui n'existe pas dans un autre module (méthode effacée, nom mal écrit, mauvais nombre d'arguments) ;
  3. un message d'erreur utilisé après la fin de son « except » (l'erreur plante à son tour) ;
  4. un texte glissé dans une commande PowerShell sans protection (« Captures d'écran » : l'apostrophe cassait la commande) ;
  5. un fichier de données écrit directement (à moitié vide si le PC s'éteint), un programme lancé sans limite de temps ;
  6. un réglage lu dans le code mais absent de la liste des réglages.

  python tests/code_check.py"""
import ast
import builtins
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "jarvis")
OK = re.compile(r"#\s*contrôle ok")   # ligne vérifiée à la main, avec la raison juste après


def load():
    out = {}
    for f in sorted(os.listdir(SRC)):
        if f.endswith(".py"):
            text = open(os.path.join(SRC, f), encoding="utf-8").read()
            out[f[:-3]] = (ast.parse(text), text.splitlines())
    return out


def targets(node):
    if isinstance(node, ast.Name):
        yield node.id
    elif isinstance(node, (ast.Tuple, ast.List)):
        for e in node.elts:
            yield from targets(e)


def top_level(tree):
    """{nom: [(ligne, genre)]} des noms définis au niveau du fichier, hors if / try (versions de secours voulues)."""
    names = {}
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.setdefault(n.name, []).append((n.lineno, "def"))
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                for x in targets(t):
                    names.setdefault(x, []).append((n.lineno, "="))
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            names.setdefault(n.target.id, []).append((n.lineno, "="))
    return names


def all_names(tree):
    """Tous les noms qu'un module expose (définitions, imports, global…)."""
    got = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            got.add(n.name)
        elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                got.update(targets(t))
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            got.update((a.asname or a.name).split(".")[0] for a in n.names)
        elif isinstance(n, (ast.For, ast.AsyncFor)):
            got.update(targets(n.target))
        elif isinstance(n, ast.withitem) and n.optional_vars is not None:
            got.update(targets(n.optional_vars))
    return got


def module_names(tree):
    """Noms vraiment au niveau du module (y compris dans if / try / for, et « global x » d'une fonction)."""
    got = set()

    def walk(body):
        for n in body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                got.add(n.name)
                continue
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    got.update(targets(t))
            elif isinstance(n, (ast.AnnAssign, ast.AugAssign)):
                got.update(targets(n.target))
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                got.update((a.asname or a.name).split(".")[0] for a in n.names)
            elif isinstance(n, ast.For):
                got.update(targets(n.target))
            for part in ("body", "orelse", "finalbody"):
                walk(getattr(n, part, []) or [])
            for h in getattr(n, "handlers", []) or []:
                walk(h.body)
    walk(tree.body)
    for n in ast.walk(tree):
        if isinstance(n, ast.Global):
            got.update(n.names)
    return got


def signature_error(fn, call, method=False):
    """« » si l'appel est possible, sinon ce qui cloche."""
    a = fn.args
    if any(isinstance(x, ast.Starred) for x in call.args) or any(k.arg is None for k in call.keywords):
        return ""
    pos = [x.arg for x in a.posonlyargs + a.args]
    if method and pos:
        pos = pos[1:]
    need = pos[:len(pos) - len(a.defaults)] if a.defaults else pos
    kw = {k.arg for k in call.keywords}
    known = set(pos) | {x.arg for x in a.kwonlyargs}
    if len(call.args) > len(pos) and not a.vararg:
        return f"{len(call.args)} arguments donnés, {len(pos)} au plus"
    if not a.kwarg and kw - known:
        return f"argument inconnu : {', '.join(sorted(kw - known))}"
    given = set(pos[:len(call.args)]) | kw
    missing = [x for x in need if x not in given] + [x.arg for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is None and x.arg not in kw]
    return f"argument manquant : {', '.join(missing)}" if missing else ""


def check():
    mods = load()
    bad = []
    names = {m: module_names(t) for m, (t, _) in mods.items()}
    funcs = {m: {n.name: n for n in t.body if isinstance(n, ast.FunctionDef)} for m, (t, _) in mods.items()}
    moved = {}
    for n in ast.walk(mods["actions"][0]):  # actions.X rangé dans un autre module
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_MOVED" for t in n.targets):
            moved = eval(compile(ast.Expression(n.value), "moved", "eval"))  # (seulement des listes de noms)
    defaults = set()
    for n in mods["config"][0].body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DEFAULTS":
            defaults = {k.value for k in n.value.keys}

    def report(m, line, text):
        if not OK.search(mods[m][1][line - 1]):
            bad.append(f"{m}.py:{line} {text}")
    for m, (tree, lines) in mods.items():
        # 1. défini deux fois
        for name, defs in top_level(tree).items():
            if len(defs) > 1 and name != "_":
                used_between = False
                report(m, defs[-1][0], f"« {name} » déjà défini ligne {defs[0][0]} : le 2e efface le 1er") if not used_between else None
        for c in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
            seen = {}
            for n in c.body:
                if isinstance(n, ast.FunctionDef) and not n.decorator_list:
                    if n.name in seen:
                        report(m, n.lineno, f"méthode {c.name}.{n.name} déjà définie ligne {seen[n.name]}")
                    seen[n.name] = n.lineno
        # clés répétées dans un dictionnaire : la 2e efface la 1re
        for d in [n for n in ast.walk(tree) if isinstance(n, ast.Dict)]:
            keys = [k.value for k in d.keys if isinstance(k, ast.Constant)]
            for k in {k for k in keys if keys.count(k) > 1}:
                vals = [ast.dump(v) for kk, v in zip(d.keys, d.values) if isinstance(kk, ast.Constant) and kk.value == k]
                if len(set(vals)) > 1:
                    report(m, d.lineno, f"clé {k!r} deux fois dans un dictionnaire, avec deux valeurs différentes")
        # 2. ce qui est demandé aux autres modules existe-t-il ? (avec le bon nombre d'arguments)
        alias = {}
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n.level == 1:
                for a in n.names:
                    if not n.module and a.name in mods:
                        alias.setdefault(a.asname or a.name, set()).add(a.name)
                    elif not n.module and a.name not in ("__version__",):
                        report(m, n.lineno, f"module « {a.name} » introuvable")
                    elif n.module and n.module in mods and a.name != "*" and a.name not in names[n.module] \
                            and not (n.module == "actions" and a.name in moved):
                        report(m, n.lineno, f"« {a.name} » n'existe pas dans {n.module}.py")
        local = {}
        for n in ast.walk(tree):
            if isinstance(n, (ast.Assign, ast.For, ast.arg)):
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.For) else []):
                    for x in targets(t):
                        local[x] = True
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in alias and len(alias[n.value.id]) == 1):
                continue
            other = next(iter(alias[n.value.id]))
            if n.value.id in local or n.attr.startswith("__") or n.attr in names[other] or other == "actions" and n.attr in moved:
                continue
            if isinstance(n.ctx, ast.Load):
                report(m, n.lineno, f"{other}.{n.attr} n'existe pas")
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            fn = None
            if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id in alias and n.func.value.id not in local:
                other = next(iter(alias[n.func.value.id]))
                other = moved.get(n.func.attr, other) if other == "actions" and n.func.attr not in names["actions"] else other
                fn = funcs[other].get(n.func.attr)
            elif isinstance(n.func, ast.Name) and n.func.id in funcs[m] and n.func.id not in local:
                inner = [x for x in ast.walk(tree) if isinstance(x, ast.FunctionDef) and x.name == n.func.id]
                fn = funcs[m][n.func.id] if len(inner) == 1 else None
            if fn and not fn.decorator_list:
                err = signature_error(fn, n)
                if err:
                    report(m, n.lineno, f"appel de {fn.name}() : {err}")
        for c in [n for n in tree.body if isinstance(n, ast.ClassDef)]:  # self.f(…) : bon nombre d'arguments
            meth = {x.name: x for x in c.body if isinstance(x, ast.FunctionDef)}
            for n in ast.walk(c):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "self" \
                        and n.func.attr in meth:
                    fn = meth[n.func.attr]
                    deco = {getattr(d, "id", "") for d in fn.decorator_list}
                    if deco - {"staticmethod", "classmethod", ""}:
                        continue
                    err = signature_error(fn, n, method="staticmethod" not in deco)
                    if err:
                        report(m, n.lineno, f"appel de self.{fn.name}() : {err}")
        # 3. « except … as e » puis e utilisé dans une fonction lancée plus tard
        for h in [n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and n.name]:
            for n in ast.walk(h):
                if isinstance(n, ast.Lambda) and any(isinstance(x, ast.Name) and x.id == h.name for x in ast.walk(n.body)) \
                        and h.name not in {a.arg for a in n.args.args + n.args.kwonlyargs}:
                    report(m, n.lineno, f"« {h.name} » n'existe plus quand cette fonction sera lancée (l'écrire : lambda {h.name}={h.name}: …)")
        # 4. et 5. programmes lancés, fichiers écrits
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            owner = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else ""
            if owner == "subprocess" and name in ("run", "check_output", "call"):
                text = ast.unparse(n)
                if "timeout" not in {k.arg for k in n.keywords}:
                    report(m, n.lineno, "programme lancé sans limite de temps (timeout=) : Jarvis peut rester bloqué")
                if "powershell" in text.lower() and m != "outils":
                    report(m, n.lineno, "PowerShell : passer par outils.powershell (texte protégé, limite de temps)")
            if name == "urlopen" and "timeout" not in {k.arg for k in n.keywords}:
                report(m, n.lineno, "internet sans limite de temps")
            if owner == "requests" and name in ("get", "post", "put", "delete", "head", "patch", "request") and "timeout" not in {k.arg for k in n.keywords}:
                report(m, n.lineno, "internet sans limite de temps (timeout=)")
            if name == "write_text" and owner != "config" and m != "config" and isinstance(f, ast.Attribute):
                report(m, n.lineno, "écriture directe : utiliser config.write_text / write_json (jamais un fichier à moitié écrit)")
        # 6. réglages inconnus
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and n.args and isinstance(n.args[0], ast.Constant) \
                    and isinstance(n.args[0].value, str) and ast.unparse(n.func.value) in ("cfg", "self.cfg", "config.load()", "self.app.cfg", "ctx.cfg"):
                k = n.args[0].value
                if k not in defaults and not k.startswith("_"):
                    report(m, n.lineno, f"réglage « {k} » absent de config.DEFAULTS")
            if isinstance(n, ast.Subscript) and ast.unparse(n.value) in ("cfg", "self.cfg") and isinstance(n.slice, ast.Constant) \
                    and isinstance(n.ctx, ast.Load) and isinstance(n.slice.value, str) and n.slice.value not in defaults and not n.slice.value.startswith("_"):
                report(m, n.lineno, f"réglage « {n.slice.value} » absent de config.DEFAULTS (lecture directe : plante s'il manque)")
    return sorted(set(bad))


def web():
    """Les pages (jarvis/web) et le code Python se parlent par des noms : chaque adresse, bouton, réglage et élément demandé existe."""
    bad, folder = [], os.path.join(SRC, "web")
    py = "\n".join(open(os.path.join(SRC, f), encoding="utf-8").read() for f in os.listdir(SRC) if f.endswith(".py"))
    routes = set(re.findall(r"""route\(["']([\w/]+)["']\)""", py))
    acts = set(re.findall(r'"(\w+)": _\w+', py[py.index("ACTIONS = {"):py.index("LINKS = {")]))
    links = set(re.findall(r'"(\w+)": "https?:', py[py.index("LINKS = {"):])) | {"folder"}
    tools = set(re.findall(r'"(\w+)": lambda', py[py.index("TOOLS = {"):py.index("EXPORT_SKIP")])) | \
        set(re.findall(r'"(\w+)":', py[py.index("TOOLS.update({"):][:1500]))
    keys = py[py.index("TEXT_KEYS = ["):py.index("class _Ctx:", py.index("TEXT_KEYS = ["))]
    keys = set(re.findall(r'"(\w+)"', keys)) | {"sens", "input_device"}
    js = {f: open(os.path.join(folder, f), encoding="utf-8").read() for f in os.listdir(folder) if f.endswith((".js", ".html"))}
    for f, s in js.items():
        called = set(re.findall(r"""(?:\bapi|\btache)\([^;\n]*?["']((?:reglages|cerveau|bienvenue|accueil|capacites|cadeau|maj)/\w+)["']""", s))
        called |= set(re.findall(r"""["']((?:reglages|cerveau|bienvenue|accueil|capacites|cadeau|maj)/\w+)["']""", s))
        for r in called:
            if r not in routes:
                bad.append(f"web/{f} adresse « {r} » inconnue de Jarvis")
        for attr, known in (("data-act", acts), ("data-open", links), ("data-outil", tools), ("data-k", keys)):
            for v in set(re.findall(rf'{attr}="([^"]+)"', s)) - known:
                bad.append(f"web/{f} {attr}=« {v} » : rien ne répond à ça dans le code")
        page = s + "".join(js[x] for x in re.findall(r'src="/s/([\w.]+\.js)"', s)) if f.endswith(".html") else ""
        if page:
            ids = set(re.findall(r'id="([\w-]+)"', s))
            own = s + "".join(js[x] for x in re.findall(r'src="/s/([\w.]+\.js)"', s) if x not in ("commun.js", "cerveau.js"))
            for i in set(re.findall(r"""\$\(["']#([\w-]+)["'][,)]""", own)) - ids:
                bad.append(f"web/{f} élément « #{i} » utilisé par le script mais absent de la page")
            bad += [f"web/{f} identifiant « {i} » présent deux fois" for i in ids if len(re.findall(rf'\bid="{i}"', s)) > 1]
    return sorted(set(bad))


def tests():
    """Dans tests/test_core.py : un test écrit deux fois (le 1er n'est jamais lancé) ou jamais appelé."""
    s = open(os.path.join(HERE, "test_core.py"), encoding="utf-8").read()
    names = re.findall(r"^def (test_\w+)", s, re.M)
    end = s[s.rindex("\nif __name__"):]
    return [f"test « {n} » écrit deux fois" for n in {n for n in names if names.count(n) > 1}] + \
        [f"test « {n} » jamais lancé" for n in names if n + "(" not in end]


def undefined():
    """Noms utilisés mais jamais définis (pyflakes, s'il est installé)."""
    try:
        from pyflakes import api, reporter
    except ImportError:
        return []
    import io
    out = io.StringIO()
    for f in sorted(os.listdir(SRC)):
        if f.endswith(".py"):
            api.checkPath(os.path.join(SRC, f), reporter.Reporter(out, out))
    return [ln for ln in out.getvalue().splitlines() if "undefined name" in ln or "redefinition" in ln or "referenced before" in ln]


if __name__ == "__main__":
    assert builtins
    found = check() + web() + tests() + undefined()
    for b in found:
        print("  !", b)
    print(f"contrôle du code : {len(found)} problème(s)")
    if found:
        sys.exit(1)
    print("CODE OK")
