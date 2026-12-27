"""Draw the Wireproxy UI icons: a tunnel on a rounded tile.

Original artwork. icons/wireproxy_ui.ico (green) is the app's icon and shows
in the tray while wireproxy runs; icons/stopped.ico (grey) shows otherwise.

Usage:  python tools/make_icon.py
Also writes docs/icon_preview.png. Needs Pillow.
"""
import os

from PIL import Image, ImageDraw

SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
COLOURS = {"wireproxy_ui": ((38, 186, 128), (8, 104, 84), (4, 48, 44)),
           "stopped": ((150, 158, 168), (92, 100, 112), (44, 50, 60))}


def draw(size, top, bottom, dark):
    s = 1024
    tile = Image.new("RGB", (1, s))
    for y in range(s):
        tile.putpixel((0, y), tuple(round(a + (b - a) * y / s) for a, b in zip(top, bottom)))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, s - 1, s - 1), radius=220, fill=255)
    image = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    image.paste(tile.resize((s, s)), (0, 0), mask)
    d = ImageDraw.Draw(image)

    def arch(half, crown, fill):               # round top, straight sides
        base = 820
        d.pieslice((512 - half, crown, 512 + half, crown + 2 * half), 180, 360, fill=fill)
        d.rectangle((512 - half, crown + half, 512 + half, base), fill=fill)
    arch(340, 190, (255, 255, 255))
    arch(235, 295, dark)
    # the way out: a road that narrows, with a light at the end
    d.polygon(((330, 820), (694, 820), (560, 560), (464, 560)), fill=(255, 255, 255))
    if size > 24:
        d.ellipse((452, 440, 572, 560), fill=(255, 214, 90))
        d.polygon(((497, 790), (527, 790), (518, 600), (506, 600)), fill=dark)
    return image.resize((size, size), Image.LANCZOS)


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    preview = Image.new("RGBA", (620, 300), (255, 255, 255, 255))
    ImageDraw.Draw(preview).rectangle((0, 150, 620, 300), fill=(32, 32, 36, 255))
    for column, (name, colours) in enumerate(COLOURS.items()):
        images = {size: draw(size, *colours) for size in SIZES}
        images[256].save(os.path.join(root, "icons", f"{name}.ico"), sizes=[(s, s) for s in SIZES],
                         append_images=[images[s] for s in SIZES if s != 256])
        for middle in (75, 225):
            x = 20 + column * 310
            for size in (128, 48, 32, 16):
                preview.alpha_composite(images[size], (x, middle - size // 2))
                x += size + 14
    preview.save(os.path.join(root, "docs", "icon_preview.png"))


if __name__ == "__main__":
    main()
