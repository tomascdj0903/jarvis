"""Images de l'installateur (Inno Setup) faites à partir du logo : grande image à gauche, petite en haut à droite.
Lancé par le workflow avant la compilation (ne pas retoucher les .bmp à la main)."""
import os
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
LOGO = Image.open(os.path.join(HERE, "..", "assets", "logo.png")).convert("RGBA")
NIGHT = (3, 6, 12)


def make(size, logo_px, name, glow=True):
    im = Image.new("RGB", size, NIGHT)
    if glow:  # léger halo cyan derrière le logo
        g = Image.new("RGBA", size, (0, 0, 0, 0))
        d = ImageDraw.Draw(g)
        cx, cy = size[0] // 2, size[1] // 2
        for r, a in ((logo_px, 18), (int(logo_px * 0.8), 28)):
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(41, 216, 255, a))
        im.paste(g, (0, 0), g)
    lg = LOGO.resize((logo_px, logo_px), Image.LANCZOS)
    im.paste(lg, ((size[0] - logo_px) // 2, (size[1] - logo_px) // 2), lg)
    im.save(os.path.join(HERE, name))


# tailles Inno Setup 6 (style moderne) : 164x314 à gauche, 55x55 en haut ; versions x2 pour les écrans à 200 %
make((164, 314), 130, "wizard.bmp")
make((328, 628), 260, "wizard_x2.bmp")
make((55, 55), 51, "wizard_small.bmp", glow=False)
make((110, 110), 102, "wizard_small_x2.bmp", glow=False)
print("images de l'installateur OK")
