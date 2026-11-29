"""Draws agent.ico (tray icon) once. Re-run only to change the look.
Dark disc + light rim + blue arc at the top, like the radial menu."""
import os
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
SIZES = (16, 20, 24, 32, 40, 48, 64, 256)


def draw(px):
    ss = 8
    n = px * ss
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = n * 0.04
    d.ellipse((pad, pad, n - pad, n - pad), fill=(28, 28, 30, 255), outline=(200, 200, 206, 255),
              width=max(ss, int(n * 0.07)))
    m = n * 0.20
    d.arc((m, m, n - m, n - m), start=210, end=330, fill=(10, 132, 255, 255), width=int(n * 0.13))
    r = n * 0.08
    c = n / 2
    d.ellipse((c - r, c + n * 0.08 - r, c + r, c + n * 0.08 + r), fill=(245, 245, 247, 255))
    return img.resize((px, px), Image.LANCZOS)


if __name__ == "__main__":
    imgs = [draw(s) for s in SIZES]
    out = os.path.join(HERE, "agent.ico")
    imgs[-1].save(out, sizes=[(s, s) for s in SIZES], append_images=imgs[:-1])
    print("wrote", out)
