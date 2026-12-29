#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "pillow>=11.3", "scipy", "scikit-image"]
# ///
"""Turn an image into fine-line tattoo flash, drawn in braille dots for the Neovim dashboard.

Stages: isolate subject -> ink map -> trace lines -> stipple shading -> braille.
See README.md for the reasoning and the knobs.
"""

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps
from scipy import ndimage as ndi
from skimage.exposure import equalize_adapthist
from skimage.feature import hessian_matrix, hessian_matrix_eigvals
from skimage.filters import apply_hysteresis_threshold, threshold_otsu
from skimage.measure import label
from skimage.morphology import disk, remove_small_objects, skeletonize

HERE = Path(__file__).resolve().parent
OUT_DIR = HERE.parent / "nvim" / "lua" / "art"

# Terminal geometry in px, measured from a dashboard screenshot. Only ratios matter.
CELL_W, CELL_H = 14, 37
DOT_X = (0, 7)
DOT_Y = (0, 8, 16, 24)
DOT_ASPECT = (CELL_H / 4) / (CELL_W / 2)  # a dot step down is this much longer than one across

SS = 6  # working pixels per dot
EIGHT = np.ones((3, 3), bool)


# --- 1. isolate ------------------------------------------------------------------------


def vision_cutout(path):
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "in.png", Path(tmp) / "out.png"
        ImageOps.exif_transpose(Image.open(path)).convert("RGB").save(src)
        run = subprocess.run(
            ["swift", str(HERE / "cutout.swift"), str(src), str(out)], capture_output=True, text=True
        )
        if run.returncode:
            print(f"  cutout failed ({run.stderr.strip()}), using the whole image")
            return None
        return Image.open(out).convert("RGBA").copy()


def load(path, cutout):
    """Return (luminance 0..1, alpha mask or None). A mask means the subject is already cut out."""
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGBA")
    has_alpha = np.asarray(img)[..., 3].min() < 128
    if cutout == "auto":
        rgb = np.asarray(img.convert("RGB"), float)
        m = max(2, min(rgb.shape[:2]) // 40)
        border = np.concatenate([
            rgb[:m].reshape(-1, 3), rgb[-m:].reshape(-1, 3), rgb[:, :m].reshape(-1, 3), rgb[:, -m:].reshape(-1, 3),
        ])
        # Paper is one colour all round the edge; a photo is not.
        off = np.abs(border - np.median(border, 0)).max(1)
        cutout = "never" if has_alpha or np.mean(off > 60) < 0.1 else "always"
    if cutout == "always":
        print("  background is not plain paper: cutting the subject out with Vision")
        if cut := vision_cutout(path):
            img, has_alpha = cut, True
    img.thumbnail((1400, 1400), Image.LANCZOS)
    a = np.asarray(img, float) / 255
    lum = a[..., :3] @ [0.299, 0.587, 0.114]
    if not has_alpha:
        return lum, None
    alpha = a[..., 3] > 0.5
    if lum[alpha].std() < 0.08:  # one flat colour on transparency: the shape itself is the ink
        return 1 - a[..., 3], None
    return lum, alpha


def ink_map(lum, alpha, polarity):
    """1 = full ink, 0 = bare skin."""
    if alpha is not None:
        # A drawing's ink is its dark lines, but in a photo dots stand for light: lighting
        # up the shadows would look like a negative on a dark terminal.
        # Artwork is mostly pure black and white; a photo is mostly in between.
        photo = np.mean((lum[alpha] > 0.15) & (lum[alpha] < 0.85)) > 0.4
        if photo:
            flat = np.where(alpha, lum, np.median(lum[alpha]))
            lum = equalize_adapthist(np.clip(flat, 0, 1), kernel_size=max(lum.shape) // 6, clip_limit=0.02)
        if polarity == "light" or (polarity == "auto" and photo):
            lum = 1 - lum
        lo, hi = np.percentile(lum[alpha], [3, 95])
        return np.where(alpha, np.clip((hi - lum) / max(hi - lo, 1e-3), 0, 1), 0)
    edge = np.concatenate([lum[0], lum[-1], lum[:, 0], lum[:, -1]])
    if polarity == "light" or (polarity == "auto" and np.median(edge) < 0.4):  # light drawing on a dark ground
        lum = 1 - lum
    # Divide out the paper so shadows, gradients and texture don't count as ink.
    r = max(lum.shape) // 12
    small = ndi.zoom(lum, 0.25, order=1)
    paper = ndi.gaussian_filter(ndi.percentile_filter(small, 85, size=max(3, r // 2)), r / 8)
    paper = np.maximum(ndi.zoom(paper, np.array(lum.shape) / paper.shape, order=1), np.median(edge) * 0.8)
    ink = np.clip(1 - lum / np.maximum(paper, 0.05), 0, 1)
    t = threshold_otsu(ink)
    full = np.median(ink[ink > t])
    return np.clip((ink - t * 0.45) / max(full - t * 0.45, 1e-3), 0, 1)


def keep_motif(ink, alpha, keep_all):
    """Drop captions, watermarks and specks that sit apart from the main drawing."""
    solid = alpha if alpha is not None else ink > 0.5
    size = max(solid.shape)
    blobs = label(ndi.binary_dilation(solid, disk(max(1, size // 150))), connectivity=2)
    if blobs.max() == 0:
        sys.exit("no ink found in image")
    if keep_all:
        near = blobs > 0
    else:
        main = blobs == np.bincount(blobs[blobs > 0]).argmax()
        reach = ndi.distance_transform_edt(~main)
        dist = ndi.minimum(reach, blobs, range(1, blobs.max() + 1))
        near = np.isin(blobs, 1 + np.flatnonzero(np.asarray(dist) <= size * 0.01))
    ys, xs = np.nonzero(near & solid)
    box = np.s_[ys.min(): ys.max() + 1, xs.min(): xs.max() + 1]
    return np.where(near, ink, 0)[box], None if alpha is None else (alpha & near)[box]


# --- 2. redraw at dot resolution -------------------------------------------------------


def fit(shape, rows, cols):
    """Dot grid (h, w) that fits the box and keeps proportions on screen."""
    h, w = shape
    scale = min((rows * 4 - 2) * DOT_ASPECT / h, (cols * 2 - 2) / w)
    return max(4, round(h * scale / DOT_ASPECT)), max(4, round(w * scale))


def to_grid(mask, how=np.max):
    h, w = mask.shape
    return how(mask.reshape(h // SS, SS, w // SS, SS), axis=(1, 3))


def silhouette(ink, alpha):
    if alpha is not None:
        return ndi.binary_opening(ndi.binary_fill_holes(alpha), disk(SS // 2))
    # Close small gaps in the outline, fill, then undo the growth.
    grown = ndi.binary_dilation(np.pad(ink > 0.4, SS * 2), disk(SS))
    shape = ndi.binary_erosion(ndi.binary_fill_holes(grown), disk(SS))[SS * 2: -SS * 2, SS * 2: -SS * 2]
    return ndi.binary_opening(shape, disk(SS))


def rim(shape):
    """One-dot outline just inside a dot-resolution shape."""
    padded = np.pad(shape, 1)
    return (padded & ~ndi.binary_erosion(padded))[1:-1, 1:-1]


def trace_strokes(ink, detail):
    """Centre lines of drawn strokes: ridges of the blurred ink, thinned to one dot."""
    sigma = SS * 0.62
    H = hessian_matrix(ink, sigma=sigma, order="rc", use_gaussian_derivatives=False)
    ridge = np.maximum(-hessian_matrix_eigvals(H)[1], 0) * sigma**2
    hi = 0.30 - 0.2 * detail
    return skeletonize(apply_hysteresis_threshold(ridge, hi * 0.5, hi))


def blue_noise(h, w, seed=7):
    """Rank map 0..1 whose every threshold is evenly scattered, like hand-poked dots."""
    n = 48
    rng = np.random.default_rng(seed)
    energy = rng.random((n, n)) * 1e-3
    yy, xx = np.indices((n, n))
    dy = np.minimum(yy, n - yy) * DOT_ASPECT
    dx = np.minimum(xx, n - xx)
    bump = np.exp(-(dy**2 + dx**2) / (2 * 1.7**2))
    rank = np.empty((n, n))
    for i in range(n * n):
        y, x = np.unravel_index(energy.argmin(), energy.shape)
        rank[y, x] = i / (n * n)
        energy += np.roll(bump, (y, x), (0, 1))
        energy[y, x] = np.inf
    return np.tile(rank, (h // n + 1, w // n + 1))[:h, :w]


def draw(ink, alpha, a):
    gh, gw = fit(ink.shape, a.rows, a.cols)
    size = (gw * SS, gh * SS)
    big = np.asarray(Image.fromarray((ink * 255).astype("uint8")).resize(size, Image.LANCZOS), float) / 255
    if a.flat:  # already pure ink: sample it as is, no redrawing
        return to_grid(big, np.mean) > 0.45
    big_alpha = None
    if alpha is not None:
        big_alpha = np.asarray(Image.fromarray((alpha * 255).astype("uint8")).resize(size)) > 127

    body = to_grid(silhouette(big, big_alpha), np.mean) > 0.5
    tone = to_grid(ndi.gaussian_filter(big, SS * 0.8), np.mean)

    # Black areas, judged by local tone so dense cross-hatching counts as black too.
    mass = ndi.gaussian_filter(big, SS * a.smooth) > 0.6
    mass = to_grid(ndi.binary_opening(mass, disk(round(SS * 0.9))), np.mean) > 0.5
    mass = remove_small_objects(mass, max_size=9)

    strokes = to_grid(trace_strokes(big, a.detail))
    strokes &= ~ndi.binary_dilation(mass, EIGHT)  # a bare gap keeps masses crisp
    strokes = skeletonize(strokes)
    if a.outline:
        near_rim = body & ~ndi.binary_erosion(body, EIGHT, iterations=2)
        strokes = (strokes & ~near_rim) | rim(body)
    strokes = remove_small_objects(strokes, max_size=a.min_stroke - 1, connectivity=2)

    noise = blue_noise(gh, gw)
    fill = mass if a.solid >= 1 else rim(mass) | (mass & (noise < a.solid) & ndi.binary_erosion(mass, EIGHT, iterations=2))
    clear = ~ndi.binary_dilation(strokes | mass, EIGHT)
    # Only shade patches big enough to read as shading; lone dots look like dead pixels.
    patch = remove_small_objects((tone > 0.22) & clear & body, max_size=30)
    dots = patch & (noise < tone * a.shade)
    return strokes | fill | dots


# --- 3. output -------------------------------------------------------------------------


def to_braille(grid):
    h, w = grid.shape
    g = np.pad(grid, ((0, -h % 4), (0, -w % 2))).astype(int)
    bits = np.array([[0x01, 0x08], [0x02, 0x10], [0x04, 0x20], [0x40, 0x80]])
    cells = (g.reshape(g.shape[0] // 4, 4, g.shape[1] // 2, 2) * bits[None, :, None, :]).sum((1, 3))
    return "\n".join("".join(chr(0x2800 + c) for c in row) for row in cells)


def preview(text, path, bg=(8, 16, 25), fg=(188, 204, 216)):
    """Draw the text the way the terminal does, gaps between rows included."""
    rows = text.split("\n")
    img = Image.new("RGB", ((max(map(len, rows)) + 8) * CELL_W, (len(rows) + 4) * CELL_H), bg)
    d = ImageDraw.Draw(img)
    order = [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (0, 3), (1, 3)]
    for r, row in enumerate(rows):
        for c, ch in enumerate(row):
            for bit, (dx, dy) in enumerate(order):
                if (ord(ch) - 0x2800) >> bit & 1:
                    x, y = (c + 4) * CELL_W + DOT_X[dx], (r + 2) * CELL_H + DOT_Y[dy]
                    d.rectangle([x, y, x + 2, y + 2], fill=fg)
    img.save(path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("images", nargs="+", type=Path)
    p.add_argument("--rows", type=int, default=26, help="max height in terminal rows (26)")
    p.add_argument("--cols", type=int, default=64, help="max width in terminal columns (64)")
    p.add_argument("--detail", type=float, default=0.5, help="0 = only bold strokes, 1 = every hairline (0.5)")
    p.add_argument("--shade", type=float, default=0.3, help="stipple density in mid-tones, 0 for pure line work (0.3)")
    p.add_argument("--solid", type=float, default=1, help="black areas: 1 filled, 0 hollow, between = stippled (1)")
    p.add_argument("--smooth", type=float, default=0.6, help="how readily hatching merges into black, in dots (0.6)")
    p.add_argument("--ink", choices=["auto", "dark", "light"], default="auto", help="which end of the source becomes dots")
    p.add_argument("--min-stroke", type=int, default=5, help="drop strokes shorter than this many dots (5)")
    p.add_argument("--flat", action="store_true", help="logos and icons: copy the shapes exactly, no redrawing")
    p.add_argument("--no-outline", dest="outline", action="store_false", help="don't draw the silhouette")
    p.add_argument("--keep-all", action="store_true", help="keep pieces detached from the main motif")
    p.add_argument("--cutout", choices=["auto", "always", "never"], default="auto", help="Vision subject cutout")
    p.add_argument("--name", help="module name (default: from the file name; one image only)")
    p.add_argument("--out", type=Path, default=OUT_DIR, help="where the .lua files go")
    p.add_argument("--preview", type=Path, metavar="DIR", help="also write PNG previews here")
    p.add_argument("--print", action="store_true", help="print the art instead of saving it")
    a = p.parse_args()
    if a.name and len(a.images) > 1:
        p.error("--name only works with a single image")

    for path in a.images:
        name = re.sub(r"\W+", "_", a.name or path.stem).strip("_").lower()
        print(f"{path.name} -> {name}")
        lum, alpha = load(path, a.cutout)
        ink, alpha = keep_motif(ink_map(lum, alpha, a.ink), alpha, a.keep_all)
        text = to_braille(draw(ink, alpha, a))
        if a.print:
            print(text)
        else:
            a.out.mkdir(parents=True, exist_ok=True)
            (a.out / f"{name}.lua").write_text(f"return [[\n{text}\n]]\n")
        if a.preview:
            a.preview.mkdir(parents=True, exist_ok=True)
            preview(text, a.preview / f"{name}.png")


if __name__ == "__main__":
    main()
