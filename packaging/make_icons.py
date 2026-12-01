"""Derive the n0t_aMuseD icon set from the master art.

Usage (from the repo root, with Pillow available):
    .venv/Scripts/python packaging/make_icons.py

Reads  docs/assets/icons/n0t_aMuseD-master.png
Writes docs/assets/icons/n0t_aMuseD-<size>.png, n0t_aMuseD.ico,
       a preview sheet, and src/muse_drive/assets/n0t_aMuseD.ico
       (the copy bundled into the exe and loaded by the tray).
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parents[1]
ICON_DIR = ROOT / "docs" / "assets" / "icons"
MASTER = ICON_DIR / "n0t_aMuseD-master.png"
RUNTIME_ICO = ROOT / "src" / "muse_drive" / "assets" / "n0t_aMuseD.ico"

PNG_SIZES = [16, 24, 32, 48, 64, 128, 256, 512, 1024]
ICO_SIZES = [16, 20, 24, 32, 40, 48, 64, 128, 256]
SMALL_MAX = 32
# Inside-the-frame crop of the master; the frame itself turns to mush below 32px.
SMALL_CROP = (215, 205, 815, 815)


def small_base(master: Image.Image) -> Image.Image:
    inner = master.crop(SMALL_CROP)
    inner = ImageOps.autocontrast(inner, cutoff=1)
    return ImageEnhance.Contrast(inner).enhance(1.25)


def tuned(master: Image.Image, size: int) -> Image.Image:
    """Downscale with contrast/sharpen bumps so toner grain survives tiny sizes."""
    src = small_base(master) if size <= SMALL_MAX else master
    out = src.resize((size, size), Image.LANCZOS)
    if size <= 64:
        out = ImageEnhance.Contrast(out).enhance(1.12)
        out = out.filter(ImageFilter.UnsharpMask(radius=1.2, percent=90, threshold=2))
    return out


def main() -> None:
    master = Image.open(MASTER).convert("RGB")
    if master.width != master.height:
        side = min(master.size)
        left = (master.width - side) // 2
        top = (master.height - side) // 2
        master = master.crop((left, top, left + side, top + side))

    for size in PNG_SIZES:
        tuned(master, size).save(ICON_DIR / f"n0t_aMuseD-{size}.png", optimize=True)

    ico_frames = [tuned(master, s) for s in ICO_SIZES]
    ico_frames[-1].save(
        ICON_DIR / "n0t_aMuseD.ico",
        format="ICO",
        sizes=[(s, s) for s in ICO_SIZES],
        append_images=ico_frames[:-1],
    )
    RUNTIME_ICO.parent.mkdir(parents=True, exist_ok=True)
    RUNTIME_ICO.write_bytes((ICON_DIR / "n0t_aMuseD.ico").read_bytes())

    # Contact sheet: every size upscaled to 128px so grain loss is visible.
    cell = 128
    pad = 8
    sheet = Image.new("RGB", (len(PNG_SIZES) * (cell + pad) + pad, cell + 2 * pad), "#777")
    x = pad
    for size in PNG_SIZES:
        tile = tuned(master, size).resize((cell, cell), Image.NEAREST)
        sheet.paste(tile, (x, pad))
        x += cell + pad
    sheet.save(ICON_DIR / "preview-sheet.png", optimize=True)
    print(f"icons written to {ICON_DIR} (+ runtime ico at {RUNTIME_ICO})")


if __name__ == "__main__":
    main()
