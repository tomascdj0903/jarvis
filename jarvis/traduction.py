"""Mode traduction en direct : « mode traduction en anglais » -> chaque phrase dite ensuite est traduite et dite
avec une voix de la langue (Edge, gratuite), jusqu'à « arrête la traduction » (ou 15 min sans rien dire).
Une seule petite requête à l'IA par phrase, sans outil.
"""
import re
import time

LANGS = {  # langue -> (nom dans la consigne, voix Edge)
    "anglais": ("English", "en-GB-RyanNeural"), "espagnol": ("Spanish", "es-ES-AlvaroNeural"),
    "allemand": ("German", "de-DE-ConradNeural"), "italien": ("Italian", "it-IT-DiegoNeural"),
    "portugais": ("European Portuguese", "pt-PT-DuarteNeural"), "arabe": ("Arabic", "ar-SA-HamedNeural"),
    "chinois": ("Simplified Chinese", "zh-CN-YunxiNeural"), "japonais": ("Japanese", "ja-JP-KeitaNeural"),
    "russe": ("Russian", "ru-RU-DmitryNeural"), "neerlandais": ("Dutch", "nl-NL-MaartenNeural"),
    "turc": ("Turkish", "tr-TR-AhmetNeural"), "polonais": ("Polish", "pl-PL-MarekNeural"),
}
_L = "|".join(LANGS)
START = re.compile(r"\b(?:mode|mets toi en mode|passe en mode|active le mode|lance le mode) traduct\w*(?: en| vers l'| vers le| vers)? "
                   r"(?P<a>" + _L + r")\b|\btraduis (?:tout ce que je dis|tout|mes phrases|ce que je dis)(?: en| vers l')? "
                   r"(?P<b>" + _L + r")\b")
STOP = re.compile(r"\b(arrete|stop|fin|quitte|termine|coupe|desactive)\w*( de)?( la| le mode)? traduct\w*|\bmode normal\b")
# phrase ENTIÈRE qui veut dire « j'ai fini » (une phrase plus longue est traduite : « arrête-toi au feu »)
OUT = re.compile(r"^(?:(?:hey |ok )?jarvis )?(?:stop|arrete(?: toi| tout| ca)?|arrete de traduire|ne traduis plus|desactive(?: la| le mode)? traduct\w*|"
                 r"(?:c'est )?(?:bon|fini|termine|tout)(?: merci| pour moi| pour aujourd'hui)?|(?:ok |oui )?(?:c'est bon|ca suffit|merci c'est bon))(?: jarvis| merci)?$")
IDLE_S = 15 * 60
_state = {"lang": None, "at": 0.0}


def active() -> bool:
    if _state["lang"] and time.time() - _state["at"] > IDLE_S:
        _state["lang"] = None
    return bool(_state["lang"])


def voice():
    return LANGS[_state["lang"]][1] if active() else None


def translate(text: str, lang: str, call) -> str:
    """call(messages) -> message de l'IA (brain._call sans outils)."""
    name = LANGS[lang][0]
    msg = call([{"role": "system", "content": f"Translate the user's sentence into {name}. Answer with the translation "
                                              f"ONLY, natural and spoken, no quotes, no explanation."},
                {"role": "user", "content": text}])
    return (msg.get("content") or "").strip().strip('"«»')


def handle(text: str, call):
    """(réponse, voix) : début / fin du mode, ou phrase traduite pendant le mode. None : rien à voir."""
    from .router import clean
    t = clean(text)
    m = START.search(t)
    if m:
        lang = m.group("a") or m.group("b")
        _state.update(lang=lang, at=time.time())
        return (f"Mode traduction en {lang}. Parlez, je traduis chaque phrase. Dites « stop » "
                f"pour finir.", None)
    if not active():
        return None
    if STOP.search(t) or OUT.match(t):
        _state["lang"] = None
        return ("Fin de la traduction.", None)
    _state["at"] = time.time()
    try:
        out = translate(text, _state["lang"], call)
    except Exception:
        return ("Je n'arrive pas à traduire pour l'instant.", None)
    return (out or "…", LANGS[_state["lang"]][1])
