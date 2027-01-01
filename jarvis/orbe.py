"""Orbe en verre (2.2.38) : dessin de l'orbe et des bulles en vraies couleurs avec transparence (PIL + numpy).

render(...) rend une image RGBA de la taille du HUD ; hud.py l'affiche dans une fenêtre Windows « à couches »
(layered.py) : bords doux, lueur, verre translucide par-dessus le bureau. Sans ça, hud.py garde l'ancien dessin Tk.
Les morceaux coûteux (lueurs, sphère) sont calculés une fois puis réutilisés à chaque image (30 images/s)."""
import math
import os
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

CYAN, GOLD, WHITE, RED = (41, 216, 255), (255, 181, 71), (232, 251, 255), (255, 92, 108)
NUIT = (3, 6, 12)
PANEL = (8, 18, 30, 222)  # verre sombre des bulles
PLASMA_A = (232, 251, 255, 255)
SS = 3  # sur-échantillonnage des anneaux (bords lisses)


def _col(state):
    if state == "error":
        return RED
    if state in ("thinking", "ai", "tool"):
        return GOLD
    return CYAN


@lru_cache(maxsize=8)
def font(size, bold=False):
    names = (["segoeuib.ttf", "seguisb.ttf"] if bold else ["segoeui.ttf"]) + ["DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"]
    dirs = [os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts"), "/usr/share/fonts/truetype/dejavu"]
    for n in names:
        for d in dirs:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return ImageFont.truetype(p, size)
    return ImageFont.load_default()


@lru_cache(maxsize=24)
def glow(color, r, strength=1.0):
    """Halo : disque de lumière qui s'efface doucement (r = rayon total)."""
    n = 2 * r
    y, x = np.mgrid[0:n, 0:n] + 0.5
    d = np.hypot(x - r, y - r) / r
    a = np.clip(1 - d, 0, 1) ** 2.2
    img = np.zeros((n, n, 4), np.uint8)
    img[..., :3] = color
    img[..., 3] = (a * 255 * strength).astype(np.uint8)
    return Image.fromarray(img, "RGBA")


@lru_cache(maxsize=16)
def sphere(color, r):
    """Goutte de verre : lumière en haut à gauche, cœur coloré, bord sombre, reflet blanc (comme l'orbe des pages)."""
    s = 4
    n = 2 * r * s
    y, x = (np.mgrid[0:n, 0:n] + 0.5) / s
    d = np.hypot(x - r, y - r) / r                       # 0 au centre, 1 au bord
    h = np.hypot(x - r * 0.68, y - r * 0.58) / (r * 1.35)  # distance au point lumineux (35 % / 30 %)
    c = np.array(color, float)
    stops = [(0.0, np.array([244, 253, 255.0])), (0.22, c * 0.5 + 127), (0.48, c), (1.0, c * 0.22 + np.array(NUIT) * 0.5)]
    rgb = np.zeros(d.shape + (3,))
    hh = np.clip(h, 0, 1)
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        m = (hh >= t0) & (hh <= t1)
        k = ((hh - t0) / (t1 - t0))[..., None]
        rgb = np.where(m[..., None], c0 + (c1 - c0) * k, rgb)
    rim = np.clip((d - 0.78) / 0.22, 0, 1)[..., None]  # bord : un peu plus sombre, puis un liseré clair
    rgb = rgb * (1 - 0.35 * rim) + 255 * 0.18 * np.clip((d - 0.93) / 0.07, 0, 1)[..., None]
    alpha = np.clip((1 - d) * r * s / 1.5, 0, 1)        # bord net mais lisse
    img = np.dstack([np.clip(rgb, 0, 255), alpha * 255]).astype(np.uint8)
    im = Image.fromarray(img, "RGBA").resize((2 * r, 2 * r), Image.LANCZOS)
    hl = Image.new("RGBA", im.size, (0, 0, 0, 0))   # reflet : petite ellipse blanche floue
    ImageDraw.Draw(hl).ellipse((r * 0.42, r * 0.26, r * 0.98, r * 0.66), fill=(255, 255, 255, 110))
    from PIL import ImageFilter
    hl = hl.filter(ImageFilter.GaussianBlur(max(1, r / 9)))
    return Image.alpha_composite(im, hl)


def _paste_center(base, img, cx, cy, sx=1.0, sy=None):
    sy = sx if sy is None else sy
    if sx != 1.0 or sy != 1.0:
        img = img.resize((max(1, round(img.width * sx)), max(1, round(img.height * sy))), Image.BILINEAR)
    base.alpha_composite(img, (round(cx - img.width / 2), round(cy - img.height / 2)))


def _ring_layer(size):
    return Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))


def _wrap(text, f, width, max_lines=4):
    words, lines, cur = text.split(), [], ""
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(".,; ") + "…"
    return lines


def speech_progress(spoken, cps=15.0, now=None):
    """Part du morceau en cours déjà dite (0 à 1) d'après le temps écoulé ; None quand rien n'est suivi.
    spoken = (morceau, heure de début)."""
    if not spoken:
        return None
    import time
    chunk, t0 = spoken
    return max(0.0, min(1.0, ((now or time.time()) - t0) * cps / max(1, len(chunk))))


def spoken_window(text, progress, size=130):
    """Ancien dessin Tk : ~130 caractères autour de ce qui est dit (coupé aux mots)."""
    if progress is None or len(text) < 140:
        return text if len(text) < 140 else text[:137] + "…"
    start = max(0, min(len(text) - size, int(progress * len(text)) - 40))
    if start:
        sp = text.find(" ", start)
        start = sp + 1 if 0 < sp < len(text) - 20 else start
    end = start + size
    return ("…" if start else "") + text[start:end].rstrip() + ("…" if end < len(text) else "")


def follow_lines(lines, progress, shown=4):
    """Les lignes à montrer quand la réponse est plus longue que la bulle : la fenêtre descend au fil de la voix
    (progress = part déjà dite, 0 à 1), la ligne en train d'être dite reste en 2e position."""
    n = len(lines)
    if n <= shown:
        return list(lines)
    first = max(0, min(n - shown, int(progress * n) - 1))
    out = list(lines[first:first + shown])
    if first > 0:
        out[0] = "…" + out[0]
    if first + shown < n:
        out[-1] = out[-1].rstrip(".,; ") + "…"
    return out


def bubble(img, text, right, cy, border, header=None, header_col=CYAN, pen=False, progress=None):
    """Bulle de verre à gauche de l'orbe (pointe vers elle). Renvoie sa zone (pour les clics).
    progress (0 à 1) : le texte défile en même temps que Jarvis parle, au lieu d'être coupé par « … »."""
    W, H = img.size
    left, pad = 6, 14
    f, fh = font(14), font(11, True)
    if progress is None:
        lines = _wrap(text, f, right - left - 2 * pad)
    else:
        lines = follow_lines(_wrap(text, f, right - left - 2 * pad, max_lines=99), progress)
    lh = 19
    hh = 16 if header else 0
    h = len(lines) * lh + hh + 2 * pad - 4
    top = max(2, min(H - 2 - h, cy - h // 2))
    bottom = top + h
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((left, top, right, bottom), 16, fill=PANEL, outline=border + (150,), width=1)
    d.polygon([(right - 1, cy - 7), (right + 9, cy), (right - 1, cy + 7)], fill=PANEL)
    d.line([(right - 1, cy - 7), (right + 9, cy), (right - 1, cy + 7)], fill=border + (150,), width=1)
    d.line([(left + 16, top + 1), (right - 16, top + 1)], fill=(255, 255, 255, 40))  # reflet du verre
    y = top + pad - 3
    if header:
        d.text((left + pad, y), header, font=fh, fill=header_col + (255,))
        y += hh
    for ln in lines:
        d.text(((left + right) / 2, y), ln, font=f, fill=WHITE + (255,), anchor="ma")
        y += lh
    if pen:
        _pencil(d, right - 15, bottom - 12, CYAN + (170,))  # dessiné : le caractère ✎ s'affichait en carré
    img.alpha_composite(layer)
    return (left, top, right + 9, bottom)


def _pencil(d, x, y, col):
    """Petit crayon dessiné (le caractère ✎ manque dans Segoe UI : il s'affichait en carré)."""
    d.line([(x - 4, y + 4), (x + 4, y - 4)], fill=col, width=3)
    d.polygon([(x - 6, y + 6), (x - 5, y + 2), (x - 2, y + 5)], fill=col)
    d.line([(x + 3, y - 5), (x + 5, y - 3)], fill=(3, 6, 12, 255), width=1)


def pen_button(img, cx, y):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    f = font(12, True)
    w = d.textlength("Écrire", font=f) + 16
    box = (round(cx - w / 2 - 11), y - 12, round(cx + w / 2 + 11), y + 12)
    d.rounded_rectangle(box, 12, fill=PANEL, outline=(255, 255, 255, 40), width=1)
    _pencil(d, box[0] + 16, y, CYAN + (255,))
    d.text((box[0] + 27, y), "Écrire", font=f, fill=PLASMA_A, anchor="lm")
    img.alpha_composite(layer)
    return box


def _vgrad(w, h, top, bottom):
    t = np.linspace(0, 1, h)[:, None, None]
    a = np.array(top, float) * (1 - t) + np.array(bottom, float) * t
    return np.repeat(a, w, axis=1)


def write_panel(W, H, field):
    """Fond « verre » de la case Écrire à Jarvis (image opaque, la fenêtre Tk a des coins arrondis par Windows).
    field = (x0, y0, x1, y1) de la case de saisie. Renvoie une image RGB."""
    s = 2
    a = _vgrad(W * s, H * s, (14, 22, 34), (6, 10, 18))
    img = Image.fromarray(a.astype(np.uint8), "RGB").convert("RGBA")
    g = glow((41, 216, 255), 120 * s, 0.16)
    img.alpha_composite(g, (0, 0), (70 * s, 170 * s))
    g2 = glow((255, 181, 71), 90 * s, 0.10)
    img.alpha_composite(g2, (W * s - 110 * s, H * s - 60 * s), (0, 0, g2.width, min(g2.height, 60 * s)))
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rectangle((0, 0, W * s - 1, H * s - 1), outline=(255, 255, 255, 30), width=s)
    if field:
        x0, y0, x1, y1 = (v * s for v in field)
        d.rounded_rectangle((x0, y0, x1, y1), 12 * s, fill=(3, 6, 12, 200), outline=(41, 216, 255, 90), width=s)
    img.alpha_composite(layer)
    return img.resize((W, H), Image.LANCZOS).convert("RGB")


def send_button(d_px, bg):
    """Bouton rond cyan avec une flèche, posé sur la couleur bg (r, g, b)."""
    s = 4
    n = d_px * s
    img = Image.new("RGBA", (n, n), bg + (255,))
    sph = sphere((41, 216, 255), d_px // 2).resize((n, n), Image.LANCZOS)
    img.alpha_composite(sph)
    d = ImageDraw.Draw(img)
    c = n / 2
    k = n * 0.18
    d.polygon([(c - k * 0.9, c - k), (c + k * 1.1, c), (c - k * 0.9, c + k), (c - k * 0.45, c)], fill=(3, 6, 12, 255))
    return img.resize((d_px, d_px), Image.LANCZOS).convert("RGB")


def render(W, H, cx, cy, state, t, level, text="", detail="", header=None, label="", note="", show_orb=True,
           pen=False, typed=False, shake=0.0, progress=None):
    """Une image de l'orbe. Renvoie (image RGBA, zone de la bulle, zone du bouton Écrire)."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bubble_box = pen_box = None
    col = _col(state)
    if state == "idle":
        if show_orb:
            b = 0.5 + 0.5 * math.sin(t * 1.5)
            g = glow(CYAN, 46)
            _paste_center(img, g, cx, cy, 0.75 + 0.15 * b + 0.5 * level)
            r = 19
            wob = 0.04 * math.sin(t * 2.1)
            s = 1 + 0.06 * b + 0.45 * level
            _paste_center(img, sphere(CYAN, r), cx, cy, s * (1 + wob), s * (1 - wob))
            if pen:
                pen_box = pen_button(img, cx, cy + 52)
        if note:
            bubble_box = bubble(img, note, cx - (44 if show_orb else -60), cy, GOLD)
        return img, bubble_box, pen_box

    cx += shake
    pulse = level if state == "listening" else (0.5 + 0.5 * math.sin(t * 6)) * 0.6 if state == "speaking" else 0.25
    # grande lueur colorée derrière l'orbe
    _paste_center(img, glow(col, 96), cx, cy, 0.85 + 0.25 * pulse)
    # anneaux (dessinés en grand puis réduits : bords lisses)
    R = 72
    size = 2 * (R + 16)
    o = size // 2
    ring = _ring_layer(size)
    d = ImageDraw.Draw(ring)

    def arc(rad, start, extent, color, width, alpha=255):
        bb = [(o - rad) * SS, (o - rad) * SS, (o + rad) * SS, (o + rad) * SS]
        d.arc(bb, start, start + extent, fill=color + (alpha,), width=round(width * SS))

    def dot(x, y, rad, color, alpha=255):
        d.ellipse([(x - rad) * SS, (y - rad) * SS, (x + rad) * SS, (y + rad) * SS], fill=color + (alpha,))
    d.ellipse([(o - R - 2) * SS, (o - R - 2) * SS, (o + R + 2) * SS, (o + R + 2) * SS], fill=NUIT + (150,),
              outline=col + (90,), width=SS)
    if state == "listening":  # barres du micro tout autour
        for i in range(48):
            a = math.radians(i * 7.5 - 90)
            wob = 0.55 + 0.45 * math.sin(t * 9 + i * 1.7) * math.sin(t * 4.3 + i * 0.6)
            ln = 2 + 10 * level * wob
            r0 = R + 3
            d.line([((o + r0 * math.cos(a)) * SS, (o + r0 * math.sin(a)) * SS),
                    ((o + (r0 + ln) * math.cos(a)) * SS, (o + (r0 + ln) * math.sin(a)) * SS)],
                   fill=CYAN + (int(120 + 135 * min(1, level * 1.5)),), width=2 * SS)
    speed = {"thinking": 120, "ai": 70, "tool": 160, "error": 0}.get(state, 25)
    for i in range(12):  # anneau segmenté
        a = 255
        if state == "ai":
            a = 110 if (i - int(t * 8)) % 12 > 2 else 255
        arc(R - 5, i * 30 + t * speed, 20, WHITE if i % 3 == 0 and a == 255 else col, 4.5, a)
    R2 = 58
    if state == "tool":
        for k in (0, 180):
            arc(R2, -t * 260 + k, 120, CYAN, 3)
    elif state == "ai":
        arc(R2, -t * 40, 290, CYAN, 2, 150)
        for k in range(3):
            a = t * 2.2 + k * 2.094
            dot(o + R2 * math.cos(a), o + R2 * math.sin(a), 4, WHITE if k == 0 else GOLD)
    else:
        arc(R2, -t * (200 if state == "thinking" else 0 if state == "error" else 40), 290,
            RED if state == "error" else GOLD if state == "thinking" else GOLD, 2, 200)
    if state == "speaking":  # ondes qui partent du centre
        for k in range(3):
            ph = (t * 0.9 + k / 3) % 1
            arc(20 + 34 * ph, 0, 360, CYAN, 2, int(255 * (1 - ph)))
    ring = ring.resize((size, size), Image.LANCZOS)
    img.alpha_composite(ring, (round(cx - o), round(cy - o)))
    # la goutte de verre au centre
    r = 40
    wob = 0.035 * math.sin(t * 2.3) + 0.02 * math.sin(t * 5.1)
    s = 0.86 + 0.28 * pulse
    _paste_center(img, sphere(col, r), cx, cy, s * (1 + wob), s * (1 - wob))
    if state == "error":
        dd = ImageDraw.Draw(img)
        dd.rounded_rectangle((cx - 3, cy - 20, cx + 3, cy + 6), 3, fill=WHITE + (255,))
        dd.ellipse((cx - 4, cy + 11, cx + 4, cy + 19), fill=WHITE + (255,))
    # libellé sous l'orbe
    if label:
        ImageDraw.Draw(img).text((cx, cy + 101), label, font=font(12, True), fill=col + (255,), anchor="mm")
    if text:
        txt = text if progress is not None or len(text) < 140 else text[:137] + "…"
        bubble_box = bubble(img, txt, cx - 100, cy, col, header, col, pen=typed, progress=progress)
    return img, bubble_box, pen_box


def splash_frame(W, H, t, p, version, msg):
    """Écran de démarrage en verre : carte translucide arrondie, orbe, nom, barre lumineuse (p = 0..1)."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle((8, 8, W - 9, H - 9), 26, fill=(6, 12, 22, 238))
    _paste_center(img, glow(CYAN, 150, 0.32), 90, 40)   # lueurs de fond (coupées par la carte)
    _paste_center(img, glow(GOLD, 130, 0.22), W - 70, H - 20)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((8, 8, W - 9, H - 9), 26, fill=255)
    img.putalpha(Image.fromarray(np.minimum(np.asarray(img)[..., 3], np.asarray(mask))))
    top = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(top)
    d.rounded_rectangle((8, 8, W - 9, H - 9), 26, outline=(255, 255, 255, 38), width=1)
    d.line([(40, 9), (W - 40, 9)], fill=(255, 255, 255, 60))  # reflet du verre
    img.alpha_composite(top)
    cy = 112
    b = 0.5 + 0.5 * math.sin(t * 2)
    _paste_center(img, glow(CYAN, 80, 0.7), W / 2, cy, 0.9 + 0.15 * b)
    wob = 0.04 * math.sin(t * 2.3)
    _paste_center(img, sphere(CYAN, 44), W / 2, cy, 1 + wob, 1 - wob)
    top = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(top)
    d.text((W / 2, 200), "J.A.R.V.I.S.", font=font(30, True), fill=WHITE + (255,), anchor="mm")
    d.text((W / 2, 232), f"ASSISTANT VOCAL  ·  v{version}", font=font(12), fill=CYAN + (230,), anchor="mm")
    bw, by = 280, 268
    x0 = (W - bw) // 2
    d.rounded_rectangle((x0, by, x0 + bw, by + 6), 3, fill=(255, 255, 255, 30))
    pw = max(6, int(bw * max(0.0, min(1.0, p))))
    d.rounded_rectangle((x0, by, x0 + pw, by + 6), 3, fill=CYAN + (255,))
    d.rounded_rectangle((max(x0, x0 + pw - 22), by + 1, x0 + pw, by + 5), 2, fill=WHITE + (255,))
    d.text((W / 2, by + 30), msg, font=font(12), fill=(169, 187, 204, 255), anchor="mm")
    _paste_center(img, glow(CYAN, 18, 0.8), x0 + pw, by + 3)
    img.alpha_composite(top)
    return img


# ---------- mode Guide : l'élément montré à l'écran (idée reprise de Freefall) ----------
@lru_cache(maxsize=4)
def _guide_glow(W, H, box):
    from PIL import ImageFilter
    x0, y0, x1, y1 = box
    g = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(g).rounded_rectangle((x0 - 8, y0 - 8, x1 + 8, y1 + 8), 14, outline=CYAN + (210,), width=9)
    return g.filter(ImageFilter.GaussianBlur(9))


def guide_frame(W, H, box, label, t):
    """Anneau cyan qui pulse autour de box (x0, y0, x1, y1), une étiquette « verre » avec la goutte de l'orbe."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    p = 0.5 + 0.5 * math.sin(t * 4.2)
    arrive = min(1.0, t / 0.35)  # l'anneau se resserre sur l'élément en arrivant
    x0, y0, x1, y1 = box
    a = np.asarray(_guide_glow(W, H, box)).copy()
    a[..., 3] = (a[..., 3] * (0.45 + 0.55 * p) * arrive).astype(np.uint8)
    img.alpha_composite(Image.fromarray(a, "RGBA"))
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    grow = round(2 * p + 26 * (1 - arrive))
    d.rounded_rectangle((x0 - 6 - grow, y0 - 6 - grow, x1 + 6 + grow, y1 + 6 + grow), 12,
                        outline=CYAN + (round(255 * arrive),), width=3)
    f = font(13, True)
    label = (label or "ici")[:48]
    tw = d.textlength(label, font=f)
    lx = int(max(4, min(x0 - 6, W - tw - 44)))
    ly = y0 - 52 if y0 - 52 >= 2 else y1 + 14
    d.rounded_rectangle((lx, ly, lx + tw + 40, ly + 32), 16, fill=PANEL, outline=(255, 255, 255, 46), width=1)
    d.text((lx + 30, ly + 16), label, font=f, fill=PLASMA_A, anchor="lm")
    img.alpha_composite(layer)
    _paste_center(img, sphere(CYAN, 8), lx + 16, ly + 16, 0.6 + 0.4 * arrive, 0.6 + 0.4 * arrive)
    return img


def pill(w, h, text, primary, bg):
    """Bouton « verre » (Annuler / Maintenant) posé sur la couleur bg (r, g, b)."""
    s = 3
    img = Image.new("RGBA", (w * s, h * s), bg + (255,))
    d = ImageDraw.Draw(img)
    if primary:
        d.rounded_rectangle((0, 0, w * s - 1, h * s - 1), h * s // 2, fill=CYAN + (255,))
        col = (3, 6, 12, 255)
    else:
        d.rounded_rectangle((0, 0, w * s - 1, h * s - 1), h * s // 2, fill=(255, 255, 255, 18),
                            outline=(255, 255, 255, 60), width=s)
        col = PLASMA_A
    d.text((w * s / 2, h * s / 2), text, font=font(12 * s, True), fill=col, anchor="mm")
    return img.resize((w, h), Image.LANCZOS).convert("RGB")
