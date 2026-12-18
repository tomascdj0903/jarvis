"""Génère le logo de Jarvis (logo.png, tray.png, jarvis.ico) avec Pillow + numpy, sans rien télécharger.
Logo « La goutte de verre » (2.2.38, direction Verre) : la goutte liquide de l'orbe, lumière en haut à gauche,
reflet de réfraction en bas à droite, halo cyan. Relancer : python assets/make_icons.py
(DA : nuit #03060C, cyan #29D8FF, or #FFB547, plasma #E8FBFF)"""
import math
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
CYAN, GOLD, PLASMA, NUIT = (41, 216, 255), (255, 181, 71), (232, 251, 255), (3, 6, 12)


def _blob(S, cx, cy, R):
    """Distance normalisée à la goutte (1 = son bord) : un cercle à peine déformé, comme un liquide."""
    y, x = np.mgrid[0:S, 0:S] + 0.5
    dx, dy = x - cx, y - cy
    th = np.arctan2(dy, dx)
    r = R * (1 + 0.035 * np.sin(2 * th + 0.6) + 0.018 * np.sin(3 * th - 1.1))
    return np.hypot(dx, dy) / r, dx / R, dy / R


def _drop(S, cx, cy, R):
    """La goutte de verre en RGBA (S×S) : dégradé lumineux, bord plus sombre puis liseré clair."""
    d, nx, ny = _blob(S, cx, cy, R)
    h = np.clip(np.hypot(nx + 0.32, ny + 0.44) / 1.35, 0, 1)  # distance au point lumineux (34 % / 28 %)
    stops = [(0.0, (244, 253, 255)), (0.22, (127, 233, 255)), (0.5, CYAN), (1.0, (10, 75, 102))]
    rgb = np.zeros(d.shape + (3,))
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        m = (h >= t0) & (h <= t1)
        k = ((h - t0) / (t1 - t0))[..., None]
        rgb = np.where(m[..., None], np.array(c0) + (np.array(c1) - np.array(c0)) * k, rgb)
    rim = np.clip((d - 0.8) / 0.2, 0, 1)[..., None]
    rgb = rgb * (1 - 0.3 * rim) + 255 * 0.22 * np.clip((d - 0.94) / 0.06, 0, 1)[..., None]
    alpha = np.clip((1 - d) * R / 1.2, 0, 1)
    return Image.fromarray(np.dstack([np.clip(rgb, 0, 255), alpha * 255]).astype(np.uint8), "RGBA")


def _halo(S, cx, cy, R, strength):
    y, x = np.mgrid[0:S, 0:S] + 0.5
    d = np.hypot(x - cx, y - cy) / R
    a = np.clip(1 - d, 0, 1) ** 2.2 * strength
    img = np.zeros((S, S, 4), np.uint8)
    img[..., :3] = CYAN
    img[..., 3] = (a * 255).astype(np.uint8)
    return Image.fromarray(img, "RGBA")


def render(px, simple=False):
    """Logo carré de px pixels. simple=True : la goutte seule, sans le carré (lisible en 16–24 px et sur une barre
    des tâches claire comme sombre)."""
    S = px * 4  # sur-échantillonnage pour des bords lisses
    u = S / 512
    c = S / 2
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    if not simple:  # carré arrondi bleu nuit, liseré de verre
        mask = Image.new("L", (S, S), 0)
        ImageDraw.Draw(mask).rounded_rectangle((8 * u, 8 * u, S - 8 * u, S - 8 * u), radius=118 * u, fill=255)
        y, x = np.mgrid[0:S, 0:S] / S
        t = np.clip((x * 0.42 + y * 0.9) / 1.1, 0, 1)[..., None]  # du haut-gauche vers le bas
        top, bottom = np.array((17, 35, 58)), np.array((6, 12, 22))
        bg = np.dstack([top + (bottom - top) * t, np.asarray(mask)]).astype(np.uint8)
        out.alpha_composite(Image.fromarray(bg, "RGBA"))
        rim = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(rim).rounded_rectangle((9 * u, 9 * u, S - 9 * u, S - 9 * u), radius=117 * u,
                                              outline=PLASMA + (40,), width=max(1, int(3 * u)))
        out.alpha_composite(rim)
        R = 150 * u
        out.alpha_composite(_halo(S, c, c, 236 * u, 0.42))
    else:
        R = 220 * u
        out.alpha_composite(_halo(S, c, c, 256 * u, 0.30))
    if simple and px <= 32:  # fine ombre : la goutte reste nette sur une barre des tâches claire
        sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(sh).ellipse((c - R * 1.06, c - R * 1.06, c + R * 1.06, c + R * 1.06), fill=NUIT + (120,))
        out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6 * u)))
    out.alpha_composite(_drop(S, c, c, R))
    # reflet blanc en haut à gauche, réfraction en bas à droite
    hl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hl)
    hd.ellipse((c - R * 0.62, c - R * 0.62, c - R * 0.02, c - R * 0.24), fill=(255, 255, 255, 150))
    out.alpha_composite(hl.rotate(24, center=(c - R * 0.32, c - R * 0.43)).filter(ImageFilter.GaussianBlur(R * 0.09)))
    if px >= 40:
        rf = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        a0, a1 = 18, 78  # arc en bas à droite, à l'intérieur du bord
        rr = R * 0.8
        ImageDraw.Draw(rf).arc((c - rr, c - rr, c + rr, c + rr), a0, a1, fill=PLASMA + (150,), width=max(2, int(R * 0.06)))
        out.alpha_composite(rf.filter(ImageFilter.GaussianBlur(R * 0.03)))
        edge = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(edge).ellipse((c - R, c - R, c + R, c + R), outline=PLASMA + (70,), width=max(1, int(2 * u)))
        out.alpha_composite(edge)
    return out.resize((px, px), Image.LANCZOS)


def main():
    render(512).save(os.path.join(HERE, "logo.png"))
    render(64, simple=True).save(os.path.join(HERE, "tray.png"))
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    frames = {s: render(s, simple=s <= 24) for s in sizes}
    frames[256].save(os.path.join(HERE, "jarvis.ico"), format="ICO", sizes=[(s, s) for s in sizes],
                     append_images=[frames[s] for s in sizes if s != 256])
    print("logo.png, tray.png, jarvis.ico générés")


if __name__ == "__main__":
    main()
