"""Génère le logo de Jarvis (logo.png, tray.png, jarvis.ico) avec Pillow, sans rien télécharger.
Relancer : python assets/make_icons.py   (DA : nuit #03060C, cyan #29D8FF, or #FFB547, plasma #E8FBFF)"""
import math
import os

from PIL import Image, ImageChops, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
CYAN, GOLD, PLASMA = (41, 216, 255), (255, 181, 71), (232, 251, 255)


def _radial(size, inner, outer, center=(0.5, 0.5), radius=0.75):
    """Dégradé radial (inner au centre → outer au bord)."""
    small = 256
    img = Image.new("RGB", (small, small))
    px = img.load()
    cx, cy = center[0] * small, center[1] * small
    for y in range(small):
        for x in range(small):
            d = min(1.0, math.hypot(x - cx, y - cy) / (radius * small))
            px[x, y] = tuple(int(inner[k] + (outer[k] - inner[k]) * d) for k in range(3))
    return img.resize((size, size), Image.BICUBIC)


def _glow(layer, blur, strength=1.0):
    g = layer.filter(ImageFilter.GaussianBlur(blur))
    if strength != 1.0:
        a = g.getchannel("A").point(lambda v: min(255, int(v * strength)))
        g.putalpha(a)
    return g


def _arc(d, c, r, a0, a1, color, width):
    d.arc((c - r, c - r, c + r, c + r), a0, a1, fill=color, width=width)


def _triangle(c, r, rot=-90):
    return [(c + r * math.cos(math.radians(rot + k * 120)), c + r * math.sin(math.radians(rot + k * 120)))
            for k in range(3)]


def render(px, simple=False):
    """Logo carré de px pixels. simple=True : version épurée lisible en 16–32 px."""
    S = px * 4  # sur-échantillonnage pour des bords lisses
    c = S / 2
    u = S / 512  # unité : le dessin est pensé sur 512
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # fond : carré arrondi bleu nuit avec léger halo central
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((8 * u, 8 * u, S - 8 * u, S - 8 * u), radius=(96 if simple else 116) * u,
                                           fill=255)
    bg = _radial(S, (16, 40, 66), (3, 6, 12), radius=0.72).convert("RGBA")
    bg.putalpha(mask)
    out.alpha_composite(bg)
    if not simple:
        rim = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(rim).rounded_rectangle((10 * u, 10 * u, S - 10 * u, S - 10 * u), radius=114 * u,
                                              outline=CYAN + (70,), width=int(4 * u))
        out.alpha_composite(rim)

    # anneaux lumineux (dessinés sur un calque, puis halo)
    ring = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(ring)
    if simple:
        _arc(d, c, 176 * u, 0, 360, CYAN + (255,), int(44 * u))
        _arc(d, c, 112 * u, 0, 360, GOLD + (255,), int(18 * u))
    else:
        # anneau extérieur segmenté (10 segments)
        for k in range(10):
            a = -90 + k * 36
            _arc(d, c, 184 * u, a + 4, a + 32, CYAN + (255,), int(26 * u))
        # graduations fines à l'extérieur
        for k in range(60):
            a = math.radians(k * 6)
            r0, r1 = (206 * u, 218 * u) if k % 5 else (204 * u, 224 * u)
            d.line((c + r0 * math.cos(a), c + r0 * math.sin(a), c + r1 * math.cos(a), c + r1 * math.sin(a)),
                   fill=CYAN + (120 if k % 5 else 200,), width=max(1, int(2 * u)))
        # anneau or en deux arcs
        _arc(d, c, 146 * u, -60, 150, GOLD + (255,), int(8 * u))
        _arc(d, c, 146 * u, 170, 280, GOLD + (255,), int(8 * u))
        # anneau intérieur fin
        _arc(d, c, 122 * u, 0, 360, CYAN + (150,), int(3 * u))
    out.alpha_composite(_glow(ring, 14 * u, 1.3))
    out.alpha_composite(ring)

    # cœur : lueur plasma
    core = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    cd = ImageDraw.Draw(core)
    rc = (88 if simple else 108) * u
    cd.ellipse((c - rc, c - rc, c + rc, c + rc), fill=CYAN + (150,))
    core = core.filter(ImageFilter.GaussianBlur(40 * u))
    out.alpha_composite(core)
    hot = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(hot).ellipse((c - 46 * u, c - 46 * u, c + 46 * u, c + 46 * u), fill=PLASMA + (200,))
    out.alpha_composite(hot.filter(ImageFilter.GaussianBlur(26 * u)))

    # triangle du réacteur
    tri = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    td = ImageDraw.Draw(tri)
    pts = _triangle(c, (92 if simple else 84) * u)
    if simple:
        td.polygon(pts, fill=PLASMA + (255,))
    else:
        td.line(pts + [pts[0], pts[1]], fill=PLASMA + (255,), width=int(16 * u), joint="curve")
    out.alpha_composite(_glow(tri, 10 * u, 1.5))
    out.alpha_composite(tri)

    # rien ne dépasse du carré arrondi
    a = ImageChops.multiply(out.getchannel("A"), mask)
    out.putalpha(a)
    return out.resize((px, px), Image.LANCZOS)


def main():
    big = render(512)
    big.save(os.path.join(HERE, "logo.png"))
    render(64, simple=True).save(os.path.join(HERE, "tray.png"))
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    frames = {s: render(s, simple=s <= 48) for s in sizes}
    frames[256].save(os.path.join(HERE, "jarvis.ico"), format="ICO", sizes=[(s, s) for s in sizes],
                     append_images=[frames[s] for s in sizes if s != 256])
    print("logo.png, tray.png, jarvis.ico générés")


if __name__ == "__main__":
    main()
