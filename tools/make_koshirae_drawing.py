"""Generate a 16:9 blueprint-style engineering drawing of the koshirae scan.

Companion sheet (Sheet 2 of 2) matching tools/make_engineering_drawing.py in
palette, grid, border, typography scale, and CAD title block (7680 x 4320 px,
exact 16:9 / 8K UHD):
  - Automatically restores false dark-lacquer cutout holes from the full-res
    TIFF while preserving the genuine open velvet gaps inside the sageo loops
  - Full-length centered koshirae elevation with overall, tsuka, saya, tsuba,
    width, kojiri, and curvature dimensions plus full Japanese mounting callouts
  - Four true 100% (1:1 native pixel, 190.88 px/cm) macro detail insets:
      A: Kashira / Kabutogane & Samegawa (oyatsubu)
      B: Dragon Menuki & Mekugi
      C: Fuchi, Tsuba, Seppa, Koiguchi & Kurikata
      D: Handachi Kojiri & Textured Black Lacquer
  - Dimensional summary + mounting width profile w(s)
  - Companion blade attribution (Rai Kuninaga / 来国長) & mounting/optical notes
  - Dual-detail acquisition specs & formal CAD title block (Sheet 2 of 2)

Usage:
    python tools/make_koshirae_drawing.py [koshirae_dir] [output_png]
"""

from __future__ import annotations

import json
import math
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

# ---------- Default paths ----------
DEFAULT_KOSHIRAE_DIR = r"C:\images\2026-12-06T19-22-11"
DEFAULT_OUT = os.path.join(DEFAULT_KOSHIRAE_DIR, "figures", "koshirae_engineering_drawing_16x9.png")

# ---------- Canvas (Exact 16:9 / 8K UHD) & Palette (matches Sheet 1) ----------
W, H = 7680, 4320
BG = (8, 18, 28)
PANEL_BG = (11, 24, 36)
PANEL_HDR = (15, 33, 49)
GRID_MINOR = (14, 29, 43)
GRID_MAJOR = (21, 45, 64)

CY = (96, 218, 242)        # primary blueprint cyan
CY_DIM = (52, 126, 150)    # borders, extension lines, frames
CY_FAINT = (30, 72, 92)    # subtle rules
AM = (255, 186, 78)        # amber accent (curvature, detail boxes, highlights)
AM_DIM = (176, 124, 48)
WH = (232, 241, 247)       # primary white-blue text
TX = (200, 218, 230)       # body text
MU = (144, 174, 194)       # muted secondary text / Japanese gloss

FONTS_DIR = r"C:\Windows\Fonts"


def load_font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(os.path.join(FONTS_DIR, name), size)


def f_head(s: int) -> ImageFont.FreeTypeFont:
    return load_font("bahnschrift.ttf", s)


def f_mono(s: int) -> ImageFont.FreeTypeFont:
    return load_font("consola.ttf", s)


def f_monob(s: int) -> ImageFont.FreeTypeFont:
    return load_font("consolab.ttf", s)


def f_jp(s: int) -> ImageFont.FreeTypeFont:
    return load_font("YuGothM.ttc", s)


def f_jpb(s: int) -> ImageFont.FreeTypeFont:
    return load_font("YuGothB.ttc", s)


def f_sans(s: int) -> ImageFont.FreeTypeFont:
    return load_font("segoeui.ttf", s)


def f_sansb(s: int) -> ImageFont.FreeTypeFont:
    return load_font("segoeuib.ttf", s)


# ---------- Clean Cutout Reconstruction & Measurement ----------
def load_clean_koshirae(kdir: str, prefix: str) -> tuple[Image.Image, int, int]:
    """Load koshirae RGBA cutout and restore false black-lacquer interior holes from the TIFF.

    Preserves the genuine open velvet gaps inside the upper sageo bow loops
    while filling dark-lacquer speckles in the koiguchi, kurikata, saya, and kojiri.
    """
    cut = Image.open(os.path.join(kdir, f"{prefix}_cutout.png")).convert("RGBA")
    tif = Image.open(os.path.join(kdir, f"{prefix}.tif")).convert("RGB")

    arr_c = np.array(cut)
    arr_t = np.array(tif)
    alpha = arr_c[..., 3].copy()
    mask = alpha > 128

    inv = (~mask).astype(np.uint8)
    n_lbl, labels, stats, centroids = cv2.connectedComponentsWithStats(inv, connectivity=8)
    border_lbls = (
        set(np.unique(labels[0, :]))
        | set(np.unique(labels[-1, :]))
        | set(np.unique(labels[:, 0]))
        | set(np.unique(labels[:, -1]))
    )

    filled_count = 0
    kept_count = 0
    fill_mask = np.zeros_like(mask, dtype=bool)
    for lbl in range(1, n_lbl):
        if lbl in border_lbls:
            continue
        cx, cy = float(centroids[lbl][0]), float(centroids[lbl][1])
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        # Genuine velvet gaps inside the open sageo bow loops above the saya
        if 6750 <= cx <= 8050 and cy < 360 and area > 2000:
            kept_count += 1
        else:
            fill_mask |= labels == lbl
            filled_count += 1

    outer_filled = mask | fill_mask
    kernel = np.ones((5, 5), np.uint8)
    strict_interior = cv2.erode(outer_filled.astype(np.uint8), kernel, iterations=1).astype(bool)
    restore = cv2.dilate(fill_mask.astype(np.uint8), kernel, iterations=1).astype(bool) & strict_interior

    clean_alpha = alpha.copy()
    clean_alpha[restore] = 255

    clean_rgba = np.empty_like(arr_c)
    clean_rgba[..., :3] = arr_t
    clean_rgba[..., 3] = clean_alpha
    return Image.fromarray(clean_rgba, "RGBA"), filled_count, kept_count


def measure_koshirae(clean_rgba: Image.Image, px_per_cm: float) -> dict:
    """Measure key koshirae dimensions from the cleaned silhouette."""
    arr = np.array(clean_rgba)
    mask = arr[..., 3] > 128

    cols = np.where(mask.any(axis=0))[0]
    x0, x1 = int(cols.min()), int(cols.max())
    xs = np.arange(x0, x1 + 1)
    top = np.array([np.where(mask[:, x])[0].min() for x in xs], dtype=float)
    bot = np.array([np.where(mask[:, x])[0].max() for x in xs], dtype=float)

    # Landmark x-stations verified at 1:1 from diagnostic crops
    x_tsuba_l = 4330
    x_tsuba_c = int(xs[int(np.argmax(bot - top))])
    x_koiguchi = 4470
    x_kojiri_start = 16840

    overall_cm = float((x1 - x0) / px_per_cm)
    tsuka_cm = float((x_tsuba_l - x0) / px_per_cm)
    saya_cm = float((x1 - x_koiguchi) / px_per_cm)
    tsuba_h_cm = float((bot[x_tsuba_c - x0] - top[x_tsuba_c - x0]) / px_per_cm)
    kojiri_cm = float((x1 - x_kojiri_start) / px_per_cm)

    # Perpendicular mid-tsuka and mid-saya projected widths
    cen = (top + bot) / 2.0
    p_tsuka = np.polyfit(xs[600 - x0 : 3600 - x0], cen[600 - x0 : 3600 - x0], 1)
    tsuka_w_cm = float(np.median(bot[1200 - x0 : 3400 - x0] - top[1200 - x0 : 3400 - x0]) * math.cos(math.atan(p_tsuka[0])) / px_per_cm)

    p_saya = np.polyfit(xs[9500 - x0 : 15500 - x0], cen[9500 - x0 : 15500 - x0], 1)
    saya_w_cm = float(np.median(bot[9500 - x0 : 15500 - x0] - top[9500 - x0 : 15500 - x0]) * math.cos(math.atan(p_saya[0])) / px_per_cm)

    # Saya lower-edge curvature (mune-side mounted sori) from koiguchi to near kojiri end
    p_a = np.array([float(x_koiguchi), float(bot[x_koiguchi - x0])])
    p_b = np.array([float(x1 - 100), float(bot[x1 - 100 - x0])])
    ch = p_b - p_a
    Lch = float(np.linalg.norm(ch))
    u = ch / Lch
    nrm_up = np.array([u[1], -u[0]])
    sel_s = (xs >= 8200) & (xs <= x1 - 200)
    pts_s = np.stack([xs[sel_s], bot[sel_s]], axis=1)
    d_s = (pts_s - p_a) @ nrm_up
    k_curv = int(np.argmax(d_s))
    curv_px = float(d_s[k_curv])
    curv_cm = curv_px / px_per_cm
    curv_pt = pts_s[k_curv]
    curv_foot = curv_pt - curv_px * nrm_up

    # Height/width profile along s
    s_cm = (xs - x0) / px_per_cm
    h_cm = (bot - top) / px_per_cm

    return {
        "px_per_cm": px_per_cm,
        "x0": x0,
        "x1": x1,
        "xs": xs,
        "top": top,
        "bot": bot,
        "s_cm": s_cm,
        "h_cm": h_cm,
        "x_tsuba_l": x_tsuba_l,
        "x_tsuba_c": x_tsuba_c,
        "x_koiguchi": x_koiguchi,
        "x_kojiri_start": x_kojiri_start,
        "overall_cm": overall_cm,
        "tsuka_cm": tsuka_cm,
        "saya_cm": saya_cm,
        "tsuba_h_cm": tsuba_h_cm,
        "tsuka_w_cm": tsuka_w_cm,
        "saya_w_cm": saya_w_cm,
        "kojiri_cm": kojiri_cm,
        "curv_cm": curv_cm,
        "curv_p_a": p_a,
        "curv_p_b": p_b,
        "curv_pt": curv_pt,
        "curv_foot": curv_foot,
    }


# ---------- Drawing Primitives (identical style to Sheet 1) ----------
class BlueprintCanvas:
    def __init__(self, width: int, height: int):
        self.w = width
        self.h = height
        self.im = Image.new("RGB", (width, height), BG)
        self.d = ImageDraw.Draw(self.im)
        self._draw_grid_and_border()

    def _draw_grid_and_border(self):
        for x in range(0, self.w, 30):
            self.d.line([(x, 0), (x, self.h)], fill=GRID_MAJOR if x % 150 == 0 else GRID_MINOR, width=1)
        for y in range(0, self.h, 30):
            self.d.line([(0, y), (self.w, y)], fill=GRID_MAJOR if y % 150 == 0 else GRID_MINOR, width=1)

        m0, m1 = 26, 58
        self.d.rectangle([m0, m0, self.w - m0, self.h - m0], outline=CY_DIM, width=3)
        self.d.rectangle([m1, m1, self.w - m1, self.h - m1], outline=CY_DIM, width=1)

        zf = f_monob(22)
        n_cols, n_rows = 12, 7
        for i in range(n_cols):
            x = m1 + (self.w - 2 * m1) * i / n_cols
            xc = x + (self.w - 2 * m1) / (2 * n_cols)
            if i > 0:
                self.d.line([(x, m0), (x, m1)], fill=CY_DIM, width=2)
                self.d.line([(x, self.h - m1), (x, self.h - m0)], fill=CY_DIM, width=2)
            self.d.text((xc, (m0 + m1) / 2), str(i + 1), font=zf, fill=CY_DIM, anchor="mm")
            self.d.text((xc, self.h - (m0 + m1) / 2), str(i + 1), font=zf, fill=CY_DIM, anchor="mm")

        for i, letter in enumerate("ABCDEFG"):
            y = m1 + (self.h - 2 * m1) * i / n_rows
            yc = y + (self.h - 2 * m1) / (2 * n_rows)
            if i > 0:
                self.d.line([(m0, y), (m1, y)], fill=CY_DIM, width=2)
                self.d.line([(self.w - m1, y), (self.w - m0, y)], fill=CY_DIM, width=2)
            self.d.text(((m0 + m1) / 2, yc), letter, font=zf, fill=CY_DIM, anchor="mm")
            self.d.text((self.w - (m0 + m1) / 2, yc), letter, font=zf, fill=CY_DIM, anchor="mm")

        cx, cy = self.w / 2, self.h / 2
        for pts in [
            [(cx, m0), (cx, m1 + 12)],
            [(cx, self.h - m0), (cx, self.h - m1 - 12)],
            [(m0, cy), (m1 + 12, cy)],
            [(self.w - m0, cy), (self.w - m1 - 12, cy)],
        ]:
            self.d.line(pts, fill=CY, width=3)

    def paste_rgba_with_glow(self, rgba: Image.Image, pos: tuple[int, int], glow_radius: int = 10, glow_strength: float = 0.24):
        alpha = rgba.split()[3]
        glow = Image.new("RGBA", rgba.size, CY + (0,))
        ga = alpha.filter(ImageFilter.GaussianBlur(glow_radius)).point(lambda v: int(v * glow_strength))
        glow.putalpha(ga)
        self.im.paste(glow, pos, glow)
        self.im.paste(rgba, pos, rgba)

    def text_bg(self, xy, text, font, fill=WH, anchor="mm", pad_x=12, pad_y=6, bg=BG):
        bb = self.d.textbbox(xy, text, font=font, anchor=anchor)
        self.d.rectangle([bb[0] - pad_x, bb[1] - pad_y, bb[2] + pad_x, bb[3] + pad_y], fill=bg)
        self.d.text(xy, text, font=font, fill=fill, anchor=anchor)
        return bb

    def arrow_head(self, p, q, col, size=24, half_w=9):
        ang = math.atan2(q[1] - p[1], q[0] - p[0])
        ca, sa = math.cos(ang), math.sin(ang)
        a = (q[0] - size * ca + half_w * sa, q[1] - size * sa - half_w * ca)
        b = (q[0] - size * ca - half_w * sa, q[1] - size * sa + half_w * ca)
        self.d.polygon([q, a, b], fill=col)

    def dashed_line(self, p, q, col, dash=16, gap=10, width=2):
        L = math.dist(p, q)
        if L < 1e-3:
            return
        step = dash + gap
        n = int(L // step) + 1
        for i in range(n):
            t0 = (i * step) / L
            t1 = min(1.0, (i * step + dash) / L)
            if t0 >= 1.0:
                break
            p0 = (p[0] + (q[0] - p[0]) * t0, p[1] + (q[1] - p[1]) * t0)
            p1 = (p[0] + (q[0] - p[0]) * t1, p[1] + (q[1] - p[1]) * t1)
            self.d.line([p0, p1], fill=col, width=width)

    def dashed_rect(self, x0, y0, x1, y1, col, dash=12, gap=8, width=3):
        self.dashed_line((x0, y0), (x1, y0), col, dash, gap, width)
        self.dashed_line((x1, y0), (x1, y1), col, dash, gap, width)
        self.dashed_line((x1, y1), (x0, y1), col, dash, gap, width)
        self.dashed_line((x0, y1), (x0, y0), col, dash, gap, width)

    def dim_h(self, x0, x1, y, label, sub=None, col=CY, font=None, sub_font=None, label_x=None, sub_off=46):
        font = font or f_head(52)
        sub_font = sub_font or f_jp(32)
        self.d.line([(x0, y), (x1, y)], fill=col, width=3)
        self.arrow_head((x1, y), (x0, y), col)
        self.arrow_head((x0, y), (x1, y), col)
        mx = label_x if label_x is not None else (x0 + x1) / 2
        self.text_bg((mx, y), label, font, fill=col, anchor="mm", pad_x=20, pad_y=6)
        if sub:
            self.text_bg((mx, y + sub_off), sub, sub_font, fill=MU, anchor="mm", pad_x=12, pad_y=2)

    def ext_line(self, p, q, col=CY_DIM, width=2):
        self.d.line([p, q], fill=col, width=width)

    def callout(
        self,
        target: tuple[float, float],
        elbow: tuple[float, float],
        title: str,
        sub: str | None = None,
        align: str = "left",
        col=WH,
        line_col=CY,
        dot_r: int = 7,
        shelf_len: float = 42,
        title_font=None,
        sub_font=None,
        sub_off: int = 44,
        bg=BG,
    ):
        title_font = title_font or f_head(46)
        sub_font = sub_font or f_jp(30)
        ex, ey = elbow
        tx, ty = target
        sx = ex + shelf_len if align == "left" else ex - shelf_len

        self.d.line([(tx, ty), (ex, ey), (sx, ey)], fill=line_col, width=3)
        self.d.ellipse([tx - dot_r, ty - dot_r, tx + dot_r, ty + dot_r], fill=BG, outline=line_col, width=3)
        self.d.ellipse([tx - 3, ty - 3, tx + 3, ty + 3], fill=line_col)

        anchor = "lm" if align == "left" else "rm"
        pad_dir = 12 if align == "left" else -12
        self.text_bg((sx + pad_dir, ey - 1), title, title_font, fill=col, anchor=anchor, pad_x=10, pad_y=4, bg=bg)
        if sub:
            self.text_bg((sx + pad_dir, ey + sub_off), sub, sub_font, fill=MU, anchor=anchor, pad_x=10, pad_y=2, bg=bg)

    def panel_box(self, x, y, w, h, tag: str | None, title: str, sub: str | None = None, hdr_h: int = 98):
        self.d.rectangle([x, y, x + w, y + h], fill=PANEL_BG, outline=CY_DIM, width=2)
        self.d.rectangle([x + 1, y + 1, x + w - 1, y + hdr_h], fill=PANEL_HDR)
        self.d.line([(x, y + hdr_h), (x + w, y + hdr_h)], fill=CY_DIM, width=2)
        tx = x + 26
        if tag:
            bx0, by0 = x + 18, y + 18
            self.d.rectangle([bx0, by0, bx0 + 62, by0 + 62], outline=AM, width=3)
            self.d.text((bx0 + 31, by0 + 32), tag, font=f_head(44), fill=AM, anchor="mm")
            tx = bx0 + 82
        self.d.text((tx, y + (11 if sub else 24)), title, font=f_head(44), fill=WH)
        if sub:
            self.d.text((tx + 1, y + 59), sub, font=f_jp(27), fill=MU)

    def scale_bar(self, x, y, px_per_cm: float, cm_len: float = 1.0, label: str = "10 mm (1 cm)"):
        bl = px_per_cm * cm_len
        segs = 5
        sw = bl / segs
        for i in range(segs):
            fill = WH if i % 2 == 0 else PANEL_BG
            self.d.rectangle([x + i * sw, y, x + (i + 1) * sw, y + 14], fill=fill, outline=WH, width=1)
        self.d.text((x + bl + 16, y + 7), label, font=f_monob(28), fill=TX, anchor="lm")


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    words = text.split(" ")
    lines, cur = [], ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if draw.textlength(cand, font=font) <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def draw_mixed_line(draw: ImageDraw.ImageDraw, xy, segments: list[tuple[str, ImageFont.FreeTypeFont, tuple[int, int, int]]]):
    x, y = xy
    base_ascent = segments[0][1].getmetrics()[0]
    baseline_y = y + base_ascent
    for txt, font, col in segments:
        draw.text((x, baseline_y), txt, font=font, fill=col, anchor="ls")
        x += draw.textlength(txt, font=font)
    return x


def find_stitched_prefix(scan_dir: str) -> str:
    for fn in os.listdir(scan_dir):
        if fn.startswith("stitched_") and fn.endswith("_cutout.png"):
            return fn[: -len("_cutout.png")]
    raise FileNotFoundError(f"No stitched_*_cutout.png found in {scan_dir}")


# ---------- Main Render ----------
def build_koshirae_drawing(kdir: str, out_path: str):
    pre = find_stitched_prefix(kdir)
    rep = json.load(open(os.path.join(kdir, f"{pre}_report.json"), encoding="utf-8"))
    dev = json.load(open(os.path.join(kdir, "dev_report.json"), encoding="utf-8"))
    P = float(rep["object_px_per_cm"])

    clean_im, n_filled, n_kept = load_clean_koshirae(kdir, pre)
    m = measure_koshirae(clean_im, P)

    print(
        f"KOSHIRAE: overall={m['overall_cm']:.2f} cm | tsuka={m['tsuka_cm']:.2f} cm | saya={m['saya_cm']:.2f} cm | "
        f"tsuba={m['tsuba_h_cm']:.2f} cm | tsuka_w={m['tsuka_w_cm']:.2f} cm | saya_w={m['saya_w_cm']:.2f} cm | "
        f"kojiri={m['kojiri_cm']:.2f} cm | curv={m['curv_cm']:.2f} cm | holes filled={n_filled}, kept={n_kept}"
    )

    cv = BlueprintCanvas(W, H)
    d = cv.d
    LM = 100
    RM = W - 100

    # =========================================================================
    # 1. TOP HEADER BAR (y = 70 .. 250)
    # =========================================================================
    t_font = f_head(112)
    t_str = "NIHONTO KOSHIRAE SURVEY"
    d.text((LM, 72), t_str, font=t_font, fill=WH)
    d.text(
        (LM + 2, 192),
        "ORTHOGRAPHIC PHOTOGRAMMETRIC DRAWING  ·  HANDACHI-STYLE MOUNTING  ·  FOR BLADE ATTRIBUTED TO RAI KUNINAGA",
        font=f_head(37),
        fill=CY,
    )
    jp_tx = int(LM + d.textlength(t_str, font=t_font) + 64)
    d.text((jp_tx, 80), "日本刀 拵図", font=f_jpb(86), fill=AM)

    hx0, hy0, hx1, hy1 = RM - 2280, 72, RM, 236
    d.rectangle([hx0, hy0, hx1, hy1], fill=PANEL_BG, outline=CY_DIM, width=2)
    d.line([(hx0, hy0 + 82), (hx1, hy0 + 82)], fill=CY_FAINT, width=1)
    d.line([(hx0 + 1090, hy0), (hx0 + 1090, hy1)], fill=CY_FAINT, width=1)
    hdr_meta = [
        ("DWG NO.", "SWD-RK-20261206-KSH-16X9"),
        ("SCAN DATE", "2026-12-06  (19:22)"),
        ("MAIN ELEVATION", "36.9 % NATIVE  (70.4 px/cm)"),
        ("DETAIL INSETS (A–D)", "100 % NATIVE  (190.88 px/cm)"),
    ]
    for idx, (k, v) in enumerate(hdr_meta):
        cx = hx0 + 28 + (idx % 2) * 1090
        cy = hy0 + 10 + (idx // 2) * 82
        d.text((cx, cy), k, font=f_mono(25), fill=MU)
        d.text((cx, cy + 31), v, font=f_monob(37), fill=WH)

    d.line([(LM, 250), (RM, 250)], fill=CY_DIM, width=3)

    # =========================================================================
    # 2. MAIN KOSHIRAE ELEVATION (y = 264 .. 2050)
    # =========================================================================
    X0, X1 = m["x0"], m["x1"]
    top, bot = m["top"], m["bot"]

    DRAW_W = 6740.0
    S = DRAW_W / (X1 - X0)           # ~0.36897 canvas px per scan px
    VX = (W - DRAW_W) / 2.0          # 470.0
    VY = 945.0                       # blade height 1676*S ≈ 618 px -> y=945..1563

    def T(x: float, y: float) -> tuple[float, float]:
        return (VX + (x - X0) * S, VY + y * S)

    # View badge
    d.rectangle([LM, 272, LM + 72, 344], outline=AM, width=3)
    d.text((LM + 36, 309), "1", font=f_head(52), fill=AM, anchor="mm")
    d.text((LM + 94, 270), "KOSHIRAE  —  COMPLETE MOUNTING ELEVATION", font=f_head(50), fill=WH)
    d.text((LM + 96, 324), "拵 全身  ·  handachi-style dashi-same tsuka, dragon fittings & black textured lacquer saya  ·  levelled +1.64°", font=f_jp(30), fill=MU)

    # Paste cleaned full-length koshirae
    k_crop = clean_im.crop((X0, 0, X1 + 1, clean_im.height))
    k_scaled = k_crop.resize((int(round(k_crop.width * S)), int(round(k_crop.height * S))), Image.LANCZOS)
    cv.paste_rgba_with_glow(k_scaled, (int(round(VX)), int(round(VY))), glow_radius=12, glow_strength=0.22)

    # Orientation indicator on far right
    ox_r = VX + DRAW_W + 46
    oy_mid = VY + 1020 * S
    d.line([(ox_r, oy_mid - 105), (ox_r, oy_mid + 105)], fill=CY_DIM, width=3)
    cv.arrow_head((ox_r, oy_mid), (ox_r, oy_mid - 105), CY, size=18, half_w=7)
    cv.arrow_head((ox_r, oy_mid), (ox_r, oy_mid + 105), CY, size=18, half_w=7)
    d.text((ox_r + 18, oy_mid - 100), "HA", font=f_head(38), fill=CY, anchor="lm")
    d.text((ox_r + 18, oy_mid - 62), "edge side", font=f_mono(26), fill=MU, anchor="lm")
    d.text((ox_r + 18, oy_mid + 64), "MUNE", font=f_head(38), fill=CY, anchor="lm")
    d.text((ox_r + 18, oy_mid + 102), "spine side", font=f_mono(26), fill=MU, anchor="lm")

    # Key canvas points
    c_left = T(X0, (top[0] + bot[0]) / 2)
    c_right = T(X1, (top[-1] + bot[-1]) / 2)
    c_tsuba_t = T(m["x_tsuba_c"], top[m["x_tsuba_c"] - X0])
    c_tsuba_b = T(m["x_tsuba_c"], bot[m["x_tsuba_c"] - X0])
    c_tsuba_l = T(m["x_tsuba_l"], top[m["x_tsuba_l"] - X0])
    c_koig = T(m["x_koiguchi"], bot[m["x_koiguchi"] - X0])
    c_koj_s = T(m["x_kojiri_start"], top[m["x_kojiri_start"] - X0])

    # ---------- Dimension Lines ABOVE ----------
    y_dim_overall = 418
    y_dim_split = 558

    cv.ext_line((c_left[0], y_dim_overall - 28), (c_left[0], T(X0, top[0])[1] - 18), CY_DIM)
    cv.ext_line((c_tsuba_l[0], y_dim_split - 28), (c_tsuba_l[0], c_tsuba_t[1] - 18), CY_DIM)
    cv.ext_line((c_koig[0], y_dim_split - 28), (c_koig[0], c_tsuba_t[1] - 18), CY_DIM)
    cv.ext_line((c_right[0], y_dim_overall - 28), (c_right[0], T(X1, top[-1])[1] - 18), CY_DIM)

    cv.dim_h(
        c_left[0],
        c_right[0],
        y_dim_overall,
        f"OVERALL KOSHIRAE LENGTH   {m['overall_cm']:.2f} cm   ({m['overall_cm']*10:.1f} mm)",
        sub="全長  —  kashira end to kojiri tip",
        col=CY,
        font=f_head(54),
        sub_font=f_jp(32),
        sub_off=48,
    )
    cv.dim_h(
        c_left[0],
        c_tsuba_l[0],
        y_dim_split,
        f"TSUKA   {m['tsuka_cm']:.2f} cm",
        sub="柄長  (kashira to tsuba)",
        col=CY,
        font=f_head(48),
        sub_font=f_jp(30),
        sub_off=44,
    )
    cv.dim_h(
        c_koig[0],
        c_right[0],
        y_dim_split,
        f"SAYA   {m['saya_cm']:.2f} cm   ({m['saya_cm']*10:.1f} mm)",
        sub="鞘長  —  koiguchi to kojiri tip",
        col=CY,
        font=f_head(50),
        sub_font=f_jp(31),
        sub_off=46,
    )

    # ---------- Local Width Calipers ----------
    # 1. Tsuka width at x=1280 (cleanly inside Box A/left tsuka, well clear of Box B!)
    xt_cal = 1280
    ct_t = T(xt_cal, top[xt_cal - X0])
    ct_b = T(xt_cal, bot[xt_cal - X0])
    d.line([(ct_t[0], ct_t[1] - 122), (ct_t[0], ct_t[1])], fill=CY, width=3)
    d.line([(ct_b[0], ct_b[1]), (ct_b[0], ct_b[1] + 68)], fill=CY, width=3)
    cv.arrow_head((ct_t[0], ct_t[1] - 122), ct_t, CY, size=20, half_w=7)
    cv.arrow_head((ct_b[0], ct_b[1] + 68), ct_b, CY, size=20, half_w=7)
    cv.dashed_line(ct_t, ct_b, CY, dash=8, gap=6, width=2)
    cv.text_bg((ct_t[0] + 18, ct_t[1] - 126), f"TSUKA W {m['tsuka_w_cm']:.2f} cm", f_head(40), fill=CY, anchor="lm")
    cv.text_bg((ct_t[0] + 20, ct_t[1] - 86), "柄幅", f_jp(28), fill=MU, anchor="lm", pad_x=6, pad_y=1)

    # 2. Tsuba height (max width 5.93 cm)
    d.line([(c_tsuba_t[0], c_tsuba_t[1] - 80), (c_tsuba_t[0], c_tsuba_t[1])], fill=AM, width=3)
    d.line([(c_tsuba_b[0], c_tsuba_b[1]), (c_tsuba_b[0], c_tsuba_b[1] + 92)], fill=AM, width=3)
    cv.arrow_head((c_tsuba_t[0], c_tsuba_t[1] - 80), c_tsuba_t, AM, size=20, half_w=7)
    cv.arrow_head((c_tsuba_b[0], c_tsuba_b[1] + 92), c_tsuba_b, AM, size=20, half_w=7)
    cv.text_bg((c_tsuba_b[0] - 22, c_tsuba_b[1] + 74), f"TSUBA H  {m['tsuba_h_cm']:.2f} cm", f_head(42), fill=AM, anchor="rm")
    cv.text_bg((c_tsuba_b[0] - 22, c_tsuba_b[1] + 118), "鍔高 (greatest width)", f_jp(28), fill=MU, anchor="rm", pad_x=6, pad_y=1)

    # 3. Saya width at x=14200
    xs_cal = 14200
    cs_t = T(xs_cal, top[xs_cal - X0])
    cs_b = T(xs_cal, bot[xs_cal - X0])
    d.line([(cs_t[0], cs_t[1] - 110), (cs_t[0], cs_t[1])], fill=CY, width=3)
    d.line([(cs_b[0], cs_b[1]), (cs_b[0], cs_b[1] + 76)], fill=CY, width=3)
    cv.arrow_head((cs_t[0], cs_t[1] - 110), cs_t, CY, size=20, half_w=7)
    cv.arrow_head((cs_b[0], cs_b[1] + 76), cs_b, CY, size=20, half_w=7)
    cv.dashed_line(cs_t, cs_b, CY, dash=8, gap=6, width=2)
    cv.text_bg((cs_t[0] + 18, cs_t[1] - 104), f"SAYA W  {m['saya_w_cm']:.2f} cm", f_head(42), fill=CY, anchor="lm")
    cv.text_bg((cs_t[0] + 20, cs_t[1] - 62), "鞘幅 (mid-scabbard)", f_jp(28), fill=MU, anchor="lm", pad_x=6, pad_y=1)

    # 4. Kojiri length bar above right end
    y_koj = 845
    cv.ext_line((c_koj_s[0], y_koj - 18), (c_koj_s[0], c_koj_s[1] - 16), CY_DIM)
    cv.dim_h(
        c_koj_s[0],
        c_right[0],
        y_koj,
        f"KOJIRI {m['kojiri_cm']:.2f} cm",
        sub="鐺長",
        col=CY,
        font=f_head(40),
        sub_font=f_jp(28),
        sub_off=40,
    )

    # ---------- Saya Curvature (Mounted Sori) Chord BELOW ----------
    c_ca = T(*m["curv_p_a"])
    c_cb = T(*m["curv_p_b"])
    c_cp = T(*m["curv_pt"])
    c_cf = T(*m["curv_foot"])
    cv.dashed_line(c_ca, c_cb, AM, dash=18, gap=12, width=3)
    d.line([c_cf, c_cp], fill=AM, width=4)
    d.ellipse([c_cp[0] - 8, c_cp[1] - 8, c_cp[0] + 8, c_cp[1] + 8], fill=BG, outline=AM, width=3)
    ang_c = math.atan2(c_cb[1] - c_ca[1], c_cb[0] - c_ca[0])
    ang_n = ang_c - math.pi / 2
    sq = 15
    p1 = (c_cf[0] + sq * math.cos(ang_c), c_cf[1] + sq * math.sin(ang_c))
    p2 = (p1[0] + sq * math.cos(ang_n), p1[1] + sq * math.sin(ang_n))
    p3 = (c_cf[0] + sq * math.cos(ang_n), c_cf[1] + sq * math.sin(ang_n))
    d.line([p1, p2, p3], fill=AM, width=3)

    curv_elbow = (c_cf[0] + 64, c_cf[1] + 155)
    d.line([c_cf, curv_elbow, (curv_elbow[0] + 42, curv_elbow[1])], fill=AM, width=3)
    cv.text_bg((curv_elbow[0] + 54, curv_elbow[1] - 4), f"SAYA CURVATURE   {m['curv_cm']:.2f} cm   ({m['curv_cm']*10:.1f} mm)", f_head(48), fill=AM, anchor="lm")
    cv.text_bg((curv_elbow[0] + 54, curv_elbow[1] + 42), "鞘反り  —  max. perpendicular lower-edge offset (koiguchi → kojiri)", f_jp(30), fill=MU, anchor="lm")

    # ---------- Detail Inset Region Boxes on Main Elevation ----------
    INSET_BOXES = {
        "A": (90, 680, 1550, 1580),       # 1460 x 900 px: kashira / kabutogane & oyatsubu same
        "B": (1860, 480, 3120, 1240),     # 1260 x 760 px: dragon menuki & mekugi
        "C": (3940, 160, 6180, 1200),     # 2240 x 1040 px: fuchi, tsuba, seppa, koiguchi, kurikata
        "D": (16620, 580, 18440, 1540),   # 1820 x 960 px: handachi kojiri & textured black lacquer
    }
    for tag, (bx0, by0, bx1, by1) in INSET_BOXES.items():
        p0 = T(bx0, by0)
        p1 = T(bx1, by1)
        cv.dashed_rect(p0[0], p0[1], p1[0], p1[1], AM_DIM, dash=11, gap=7, width=2)
        tx_tab = p1[0] - 42 if tag in ("C", "D") else p0[0]
        d.rectangle([tx_tab, p1[1], tx_tab + 42, p1[1] + 42], fill=AM)
        d.text((tx_tab + 21, p1[1] + 22), tag, font=f_head(32), fill=BG, anchor="mm")

    # ---------- Anatomical Callouts (UPPER side) ----------
    # 1. KASHIRA / KABUTOGANE (staggered well below TSUKA (DASHI-SAME) — zero overlap!)
    cv.callout(
        target=T(280, 1020),
        elbow=(T(280, 1020)[0] - 85, 955),
        title="KASHIRA / KABUTOGANE",
        sub="柄頭 · 兜金  (gilt dragon cap & ear plate)",
        align="left",
        shelf_len=36,
    )
    # 2. TSUKA (DASHI-SAME)
    cv.callout(
        target=T(3150, 640),
        elbow=(T(3150, 640)[0] - 105, 745),
        title="TSUKA  (DASHI-SAME)",
        sub="柄 · 出鮫  (exposed white rayskin, oyatsubu)",
        align="right",
        shelf_len=38,
    )
    # 3. FUCHI
    cv.callout(
        target=T(4180, 560),
        elbow=(T(4180, 560)[0] - 120, 910),
        title="FUCHI",
        sub="縁  (gilt relief dragon collar)",
        align="right",
        shelf_len=38,
    )
    # 4. TSUBA & SEPPA
    cv.callout(
        target=T(4370, 260),
        elbow=(T(4370, 260)[0] + 65, 755),
        title="TSUBA & SEPPA",
        sub="鍔 · 切羽  (patinated guard & ribbed gilt washers)",
        align="left",
        shelf_len=38,
    )
    # 5. SAGEO
    cv.callout(
        target=T(6950, 160),
        elbow=(T(6950, 160)[0] + 100, 760),
        title="SAGEO",
        sub="下緒  (braided cord, presentation knot)",
        align="left",
        shelf_len=40,
    )
    # 6. SAYA (TEXTURED LACQUER)
    cv.callout(
        target=T(11400, 420),
        elbow=(T(11400, 420)[0] - 70, 765),
        title="SAYA  (TEXTURED LACQUER)",
        sub="鞘 · 石目塗  (black pebbled lacquer)",
        align="right",
        shelf_len=40,
    )
    # 7. KOJIRI (HANDACHI)
    cv.callout(
        target=T(18160, 1080),
        elbow=(T(18160, 1080)[0] - 140, 1030),
        title="KOJIRI  (HANDACHI)",
        sub="鐺  (engraved metal chape)",
        align="right",
        shelf_len=38,
    )

    # ---------- Anatomical Callouts (LOWER side) ----------
    # 8. MENUKI (DRAGON)
    cv.callout(
        target=T(2410, 915),
        elbow=(T(2410, 915)[0] - 115, 1745),
        title="MENUKI  (DRAGON)",
        sub="目貫 · 龍  (sculpted dark-metal hilt ornament)",
        align="right",
        shelf_len=40,
    )
    # 9. MEKUGI
    cv.callout(
        target=T(2825, 845),
        elbow=(T(2825, 845)[0] + 60, 1895),
        title="MEKUGI",
        sub="目釘  (retaining pin)",
        align="left",
        shelf_len=38,
    )
    # 10. KOIGUCHI
    cv.callout(
        target=T(4550, 960),
        elbow=(T(4550, 960)[0] + 85, 1745),
        title="KOIGUCHI",
        sub="鯉口  (gloss black scabbard mouth)",
        align="left",
        shelf_len=38,
    )
    # 11. KURIKATA (shifted slightly right so leader clears KOIGUCHI subtitle completely)
    cv.callout(
        target=T(5900, 845),
        elbow=(T(5900, 845)[0] + 195, 1895),
        title="KURIKATA",
        sub="栗形  (gloss black cord knob)",
        align="left",
        shelf_len=38,
    )

    # =========================================================================
    # 3. ROW 1: FOUR TRUE 100% (1:1 NATIVE) MACRO DETAIL INSETS
    #    (y = 2050 .. 3340, height = 1290 px!)
    # =========================================================================
    IY = 2050
    IH = 1290
    GAP = 40
    # 1620 + 1420 + 2380 + 1940 + 3*40 = 7480 px (x = 100 .. 7580)
    panels = [
        ("A", "KASHIRA & SAMEGAWA  (100 % · 1:1)", "柄頭 · 兜金 · 親粒  ·  gilt dragon cap & white rayskin", 1620),
        ("B", "MENUKI & MEKUGI  (100 % · 1:1)", "目貫 · 目釘  ·  sculpted dragon & retaining pin", 1420),
        ("C", "FUCHI, TSUBA, SEPPA & KURIKATA  (100 % · 1:1)", "縁 · 鍔 · 切羽 · 鯉口 · 栗形  ·  hilt collar, guard, cord & knob", 2380),
        ("D", "KOJIRI & LACQUER  (100 % · 1:1)", "鐺 · 石目塗  ·  engraved handachi chape & pebbled saya", 1940),
    ]
    px_cursor = LM
    for tag, title, sub_t, pw in panels:
        cv.panel_box(px_cursor, IY, pw, IH, tag, title, sub_t, hdr_h=98)
        a0, b0, a1, b1 = INSET_BOXES[tag]
        crop_1to1 = clean_im.crop((a0, b0, a1, b1))  # TRUE 1:1 NATIVE PIXELS (190.88 px/cm)
        cw, ch = crop_1to1.size

        body_y0 = IY + 98 + 14
        body_h = IH - 98 - 80
        sx = int(round(px_cursor + (pw - cw) / 2))
        sy = int(round(body_y0 + (body_h - ch) / 2))

        cv.paste_rgba_with_glow(crop_1to1, (sx, sy), glow_radius=8, glow_strength=0.22)

        def IC(xx: float, yy: float) -> tuple[float, float]:
            return (sx + (xx - a0), sy + (yy - b0))

        if tag == "A":
            kp = IC(260, 1020)
            d.line([(kp[0], kp[1]), (kp[0] + 60, sy + 72)], fill=AM, width=3)
            d.ellipse([kp[0] - 7, kp[1] - 7, kp[0] + 7, kp[1] + 7], outline=AM, width=3)
            cv.text_bg((kp[0] + 68, sy + 72), "KASHIRA (gilt dragon)", f_monob(30), fill=AM, anchor="lm", pad_x=8, pad_y=3, bg=PANEL_BG)

            ep = IC(430, 1180)
            d.line([ep, (ep[0] + 80, sy + ch - 44)], fill=CY, width=3)
            d.ellipse([ep[0] - 7, ep[1] - 7, ep[0] + 7, ep[1] + 7], outline=CY, width=3)
            cv.text_bg((ep[0] + 88, sy + ch - 44), "KABUTOGANE EAR", f_monob(28), fill=CY, anchor="lm", pad_x=8, pad_y=3, bg=PANEL_BG)

            op = IC(740, 1180)
            d.line([op, (op[0] + 135, sy + 28)], fill=WH, width=2)
            d.ellipse([op[0] - 7, op[1] - 7, op[0] + 7, op[1] + 7], outline=WH, width=3)
            cv.text_bg((op[0] + 143, sy + 28), "OYATSUBU (central nodules)", f_monob(27), fill=WH, anchor="lm", pad_x=8, pad_y=3, bg=PANEL_BG)

        elif tag == "B":
            mp = IC(2410, 880)
            d.line([mp, (mp[0] - 40, sy - 42)], fill=AM, width=3)
            d.ellipse([mp[0] - 7, mp[1] - 7, mp[0] + 7, mp[1] + 7], outline=AM, width=3)
            cv.text_bg((mp[0] - 40, sy - 60), "DRAGON MENUKI", f_monob(31), fill=AM, anchor="mm", pad_x=8, pad_y=3, bg=PANEL_BG)

            mkp = IC(2825, 845)
            d.line([mkp, (mkp[0] + 40, sy + ch + 42)], fill=CY, width=3)
            d.ellipse([mkp[0] - 28, mkp[1] - 28, mkp[0] + 28, mkp[1] + 28], outline=CY, width=3)
            cv.text_bg((mkp[0] + 40, sy + ch + 58), "MEKUGI (retaining pin)", f_monob(29), fill=CY, anchor="mm", pad_x=8, pad_y=3, bg=PANEL_BG)

        elif tag == "C":
            # Fuchi
            fp = IC(4180, 560)
            d.line([fp, (fp[0] - 40, sy + 52)], fill=AM, width=3)
            cv.text_bg((fp[0] - 40, sy + 36), "FUCHI (gilt dragon)", f_monob(29), fill=AM, anchor="lm", pad_x=8, pad_y=3, bg=PANEL_BG)
            # Seppa
            sp_ = IC(4445, 760)
            d.line([sp_, (sp_[0] + 85, sy + ch - 46)], fill=CY, width=3)
            cv.text_bg((sp_[0] + 92, sy + ch - 46), "SEPPA (ribbed) · KOIGUCHI", f_monob(28), fill=CY, anchor="lm", pad_x=8, pad_y=3, bg=PANEL_BG)
            # Kurikata
            krp = IC(5900, 835)
            d.line([krp, (krp[0] - 35, sy + ch - 46)], fill=AM, width=3)
            d.ellipse([krp[0] - 8, krp[1] - 8, krp[0] + 8, krp[1] + 8], outline=AM, width=3)
            cv.text_bg((krp[0] - 42, sy + ch - 46), "KURIKATA", f_monob(30), fill=AM, anchor="rm", pad_x=8, pad_y=3, bg=PANEL_BG)

        elif tag == "D":
            # Kojiri engraving
            kjp = IC(18160, 1080)
            d.line([kjp, (kjp[0] - 110, sy + 64)], fill=AM, width=3)
            d.ellipse([kjp[0] - 7, kjp[1] - 7, kjp[0] + 7, kjp[1] + 7], outline=AM, width=3)
            cv.text_bg((kjp[0] - 118, sy + 64), "ENGRAVED HANDACHI KOJIRI", f_monob(30), fill=AM, anchor="rm", pad_x=8, pad_y=3, bg=PANEL_BG)
            # Textured lacquer
            lp = IC(17180, 1080)
            d.line([lp, (lp[0] - 80, sy + ch - 44)], fill=CY, width=3)
            d.ellipse([lp[0] - 7, lp[1] - 7, lp[0] + 7, lp[1] + 7], outline=CY, width=3)
            cv.text_bg((lp[0] - 88, sy + ch - 44), "ISHIME / TATAKI-NURI LACQUER", f_monob(28), fill=CY, anchor="rm", pad_x=8, pad_y=3, bg=PANEL_BG)

        cv.scale_bar(px_cursor + 28, IY + IH - 44, P, cm_len=1.0, label="10 mm (1:1 · 0.0524 mm/px)")
        d.text((px_cursor + pw - 26, IY + IH - 37), f"{cw}×{ch} px", font=f_mono(27), fill=MU, anchor="rm")
        px_cursor += pw + GAP

    # =========================================================================
    # 4. ROW 2: MEASUREMENTS/PROFILE  |  ATTRIBUTION & NOTES  |  TITLE BLOCK
    #    (y = 3376 .. 4236, height = 860 px, total width = 7480 px)
    # =========================================================================
    BY = 3376
    BH = 860
    w_left = 2420
    w_mid = 2560
    w_right = (RM - LM) - w_left - w_mid - 2 * GAP  # 2420 px

    # ---------- Panel 2.1: Measurements & Koshirae Profile w(s) ----------
    x_l = LM
    cv.panel_box(x_l, BY, w_left, BH, None, "DIMENSIONAL SUMMARY  &  HEIGHT PROFILE h(s)", "拵寸法諸元 · 外形幅分布 (cleaned silhouette @ 190.88 px/cm)", hdr_h=94)

    metrics = [
        ("OVERALL LENGTH", f"{m['overall_cm']:.2f} cm", "全長 (kashira → kojiri)"),
        ("TSUKA LENGTH", f"{m['tsuka_cm']:.2f} cm", "柄長 (kashira → tsuba)"),
        ("SAYA LENGTH", f"{m['saya_cm']:.2f} cm", "鞘長 (koiguchi → kojiri)"),
        ("TSUBA HEIGHT", f"{m['tsuba_h_cm']:.2f} cm", "鍔高 (greatest projected width)"),
        ("TSUKA / SAYA W", f"{m['tsuka_w_cm']:.2f} / {m['saya_w_cm']:.2f}", "柄幅 / 鞘幅 (cm, mid-section)"),
        ("KOJIRI / SORI", f"{m['kojiri_cm']:.2f} / {m['curv_cm']:.2f}", "鐺長 / 鞘反り (cm)"),
    ]
    cw_card = (w_left - 56 - 2 * 22) / 3
    for idx, (mlab, mval, msub) in enumerate(metrics):
        cx = x_l + 28 + (idx % 3) * (cw_card + 22)
        cy = BY + 112 + (idx // 3) * 148
        d.rectangle([cx, cy, cx + cw_card, cy + 134], fill=(10, 21, 32), outline=CY_FAINT, width=1)
        d.text((cx + 18, cy + 10), mlab, font=f_monob(25), fill=MU)
        d.text((cx + 18, cy + 39), mval, font=f_head(54), fill=AM if idx in (0, 3) else WH)
        d.text((cx + 18, cy + 97), msub, font=f_jp(24), fill=MU)

    gx0, gy0 = x_l + 126, BY + 448
    gx1, gy1 = x_l + w_left - 40, BY + BH - 90

    def gx(s_val: float) -> float:
        return gx0 + (s_val / 98.0) * (gx1 - gx0)

    def gy(h_val: float) -> float:
        return gy1 - (h_val / 6.5) * (gy1 - gy0)

    for sv in range(0, 99, 10):
        d.line([(gx(sv), gy0), (gx(sv), gy1)], fill=GRID_MAJOR, width=1)
        d.text((gx(sv), gy1 + 22), str(sv), font=f_mono(27), fill=MU, anchor="mm")
    for hv in (0.0, 2.0, 4.0, 6.0):
        d.line([(gx0, gy(hv)), (gx1, gy(hv))], fill=GRID_MAJOR, width=1)
        d.text((gx0 - 16, gy(hv)), f"{hv:.1f}", font=f_mono(27), fill=MU, anchor="rm")
    d.rectangle([gx0, gy0, gx1, gy1], outline=CY_DIM, width=2)
    d.text(((gx0 + gx1) / 2, gy1 + 60), "position s  [cm from kashira end]", font=f_mono(27), fill=MU, anchor="mm")
    d.text((gx0, gy0 - 34), "projected vertical extent h [cm]", font=f_mono(26), fill=MU)

    step = 24
    pts_h = [(gx(m["s_cm"][j]), gy(m["h_cm"][j])) for j in range(0, len(m["s_cm"]), step)]
    poly_h = pts_h + [(pts_h[-1][0], gy(0)), (pts_h[0][0], gy(0))]
    ov = Image.new("RGBA", cv.im.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.polygon(poly_h, fill=CY + (34,))
    cv.im.paste(ov, (0, 0), ov)
    d = cv.d = ImageDraw.Draw(cv.im)
    d.line(pts_h, fill=CY, width=4)

    for s_mark, slab, anc in [
        ((m["x_tsuba_c"] - X0) / P, f"tsuba ({m['tsuba_h_cm']:.2f} cm)", "lm"),
        ((m["x_kojiri_start"] - X0) / P, "kojiri", "rm"),
    ]:
        xm = gx(s_mark)
        cv.dashed_line((xm, gy0 + 10), (xm, gy1), AM, dash=8, gap=6, width=2)
        d.text((xm + 14 if anc == "lm" else xm - 14, gy0 + 22), slab, font=f_monob(26), fill=AM, anchor=anc)

    # ---------- Panel 2.2: Companion Blade Attribution & Mounting Notes ----------
    x_m = x_l + w_left + GAP
    cv.panel_box(x_m, BY, w_mid, BH, None, "COMPANION BLADE ATTRIBUTION  &  MOUNTING NOTES", "付属刀身伝承 (所有者記録)  ·  拵所見・測定上の注意", hdr_h=94)

    ax0, ay0 = x_m + 28, BY + 110
    d.rectangle([ax0, ay0, x_m + w_mid - 28, ay0 + 50], fill=(38, 28, 12), outline=AM_DIM, width=2)
    d.text((ax0 + 18, ay0 + 25), "HOUSES BLADE ATTRIBUTED TO RAI KUNINAGA  (OWNER STATEMENT · FITTINGS UNATTRIBUTED)", font=f_monob(26), fill=AM, anchor="lm")

    attr_y = ay0 + 66
    attr_rows = [
        ("BLADE MAKER", [("Rai Kuninaga  (", f_sansb(42), WH), ("来国長", f_jpb(42), AM), (")", f_sansb(42), WH)], 60),
        ("ALSO KNOWN AS", [("Nakajima Rai  ·  Yamashiro-den  ·  Late Kamakura to Nanbokuchō", f_sansb(31), WH)], 48),
        ("ACTIVE / SHEET 1", [("c. 1332–1340  ·  blade overall 76.96 cm, nagasa 62.47 cm, sori 1.11 cm", f_sans(30), TX)], 48),
        ("MOUNTING STYLE", [("Handachi-style dashi-same koshirae  (dragon theme fittings, textured black saya)", f_sansb(30), CY)], 48),
    ]
    for label, segs, row_h in attr_rows:
        d.text((ax0 + 8, attr_y + 7), label, font=f_monob(25), fill=MU)
        draw_mixed_line(d, (ax0 + 345, attr_y), segs)
        d.line([(ax0, attr_y + row_h - 6), (x_m + w_mid - 28, attr_y + row_h - 6)], fill=CY_FAINT, width=1)
        attr_y += row_h

    attr_y += 12
    d.text((ax0 + 8, attr_y), "OWNER'S BLADE ATTRIBUTION:", font=f_monob(25), fill=CY)
    attr_y += 34
    draw_mixed_line(
        d,
        (ax0 + 8, attr_y),
        [
            ("“Rai Kuninaga (", f_sans(29), TX),
            ("来国長", f_jp(29), AM),
            ("), also known as Nakajima Rai, was a Yamashiro-den swordsmith of the late Kamakura through Nanbokuchō", f_sans(29), TX),
        ],
    )
    attr_y += 37
    d.text(
        (ax0 + 8, attr_y),
        "periods. Historical records and sword catalogs place his active years around 1332–1340.”",
        font=f_sans(29),
        fill=TX,
    )

    cav_y = BY + 548
    d.line([(ax0, cav_y - 14), (x_m + w_mid - 28, cav_y - 14)], fill=CY_DIM, width=2)
    d.text((ax0 + 8, cav_y), "SURVEY NOTES  &  OPTICAL CAVEATS", font=f_head(36), fill=CY)
    if n_filled > 0:
        hole_note = f"2. Lacquer cutout restoration: {n_filled} dark-lacquer pinholes were restored from the stitched TIFF (preserving {n_kept} sageo loop gaps)."
    else:
        hole_note = "2. Lacquer silhouette: composited from the hole-filled stitched cutout to preserve solid dark textured lacquer without pinholes."
    caveats = [
        "1. Projected extents only: top-down view of assembled koshirae; out-of-plane thickness (tsuba width, saya depth) is not measured.",
        hole_note,
        "3. Companion fit: houses the 76.96 cm blade documented on Sheet 1 (nagasa 62.47 cm, nakago 14.50 cm, sori 1.11 cm).",
        "4. Calibration: 190.88 px/cm (0.0524 mm/px) across 37 frames; white same highlights clip ≤7.5k px/frame (saya 0 clipped).",
    ]
    cy_cur = cav_y + 48
    cav_font = f_sans(28)
    for item in caveats:
        for line in wrap_text(d, item, cav_font, w_mid - 72):
            d.text((ax0 + 8, cy_cur), line, font=cav_font, fill=TX)
            cy_cur += 36
        cy_cur += 10

    # ---------- Panel 2.3: Acquisition Specs & Formal CAD Title Block ----------
    x_r = x_m + w_mid + GAP
    cv.panel_box(x_r, BY, w_right, BH, None, "ACQUISITION  &  TITLE BLOCK", "撮影・処理仕様 (拵)  ·  図面表題欄", hdr_h=94)

    wb = dev["wb"]
    spec_rows = [
        ("CAMERA", "Nikon Z5 II · 85 mm f/8 · 1/13 s · ISO 100 · RAW"),
        ("LIGHTING", "2 × GVM BD45R LED tubes, uniform single state"),
        ("SCAN RUN", f"37 stops (tape 24–112 cm @ 2.5 cm) · offset 23.1 cm"),
        ("STITCH", f"36 seams · min NCC {rep['worst_seam_score']:.3f} · max step 0.015 EV"),
        ("RESOLUTION", f"{P:.2f} px/cm (0.0524 mm/px) · {rep['size_px'][0]}×{rep['size_px'][1]} px"),
        ("LEVEL / WB", f"levelled {rep['level_angle_deg']:+.2f}° · WB R {wb[0]:.3f} G 1.000 B {wb[2]:.3f}"),
        ("SOURCES", f"{pre}_cutout.png + {pre}.tif" if n_filled > 0 else f"{pre}_cutout.png  (hole-filled mosaic)"),
    ]
    sy_r = BY + 110
    for k, v in spec_rows:
        d.text((x_r + 26, sy_r), k, font=f_monob(26), fill=MU)
        d.text((x_r + 255, sy_r), v, font=f_mono(27), fill=WH)
        d.line([(x_r + 22, sy_r + 40), (x_r + w_right - 22, sy_r + 40)], fill=CY_FAINT, width=1)
        sy_r += 48

    # Formal CAD Title Block grid
    tb_y0 = BY + 462
    tb_x0, tb_x1, tb_y1 = x_r + 22, x_r + w_right - 22, BY + BH - 20
    d.rectangle([tb_x0, tb_y0, tb_x1, tb_y1], fill=(8, 17, 26), outline=CY, width=3)

    r1_h = 136
    d.line([(tb_x0, tb_y0 + r1_h), (tb_x1, tb_y0 + r1_h)], fill=CY_DIM, width=2)
    d.text((tb_x0 + 22, tb_y0 + 10), "TITLE", font=f_mono(22), fill=MU)
    d.text((tb_x0 + 22, tb_y0 + 36), "NIHONTO KOSHIRAE ENGINEERING DRAWING", font=f_head(54), fill=WH)
    draw_mixed_line(
        d,
        (tb_x0 + 22, tb_y0 + 93),
        [
            ("Companion Mounting  ·  Blade Attributed to ", f_sans(29), MU),
            ("Rai Kuninaga (", f_sansb(29), CY),
            ("来国長", f_jpb(29), AM),
            (")", f_sansb(29), CY),
            ("  ·  Yamashiro-den", f_sans(29), TX),
        ],
    )

    r2_y0, r2_h = tb_y0 + r1_h, 122
    d.line([(tb_x0, r2_y0 + r2_h), (tb_x1, r2_y0 + r2_h)], fill=CY_DIM, width=1)
    c1 = tb_x0 + 755
    c2 = tb_x0 + 1560
    d.line([(c1, r2_y0), (c1, r2_y0 + r2_h)], fill=CY_DIM, width=1)
    d.line([(c2, r2_y0), (c2, r2_y0 + r2_h)], fill=CY_DIM, width=1)

    d.text((tb_x0 + 22, r2_y0 + 10), "UNITS / DATUM", font=f_mono(22), fill=MU)
    d.text((tb_x0 + 22, r2_y0 + 40), "cm (mm) · Kashira end = 0", font=f_monob(31), fill=WH)
    d.text((tb_x0 + 22, r2_y0 + 82), "alpha-derived @ 190.88 px/cm", font=f_mono(24), fill=MU)

    d.text((c1 + 22, r2_y0 + 10), "PROJECTION", font=f_mono(22), fill=MU)
    d.text((c1 + 22, r2_y0 + 40), "TOP-DOWN ORTHOGRAPHIC", font=f_monob(31), fill=WH)
    d.text((c1 + 22, r2_y0 + 82), "37-frame centre-strip mosaic", font=f_mono(24), fill=MU)

    d.text((c2 + 22, r2_y0 + 10), "SCALE", font=f_mono(22), fill=MU)
    d.text((c2 + 22, r2_y0 + 40), "VIEW 36.9% | INSETS 100%", font=f_monob(31), fill=AM)
    d.text((c2 + 22, r2_y0 + 82), "70.4 px/cm / 190.88 px/cm", font=f_mono(24), fill=MU)

    r3_y0 = r2_y0 + r2_h
    cols_r3 = [
        (tb_x0, tb_x0 + 880, "DRAWING NO.", "SWD-RK-20261206-KSH-16X9"),
        (tb_x0 + 880, tb_x0 + 1320, "SCAN DATE", "2026-12-06"),
        (tb_x0 + 1320, tb_x0 + 1940, "SUBJECT", "KOSHIRAE"),
        (tb_x0 + 1940, tb_x1, "SHEET", "2 OF 2"),
    ]
    for idx_c, (cx0, cx1, ck, cv_txt) in enumerate(cols_r3):
        if idx_c > 0:
            d.line([(cx0, r3_y0), (cx0, tb_y1)], fill=CY_DIM, width=1)
        d.text((cx0 + 22, r3_y0 + 14), ck, font=f_mono(22), fill=MU)
        if cv_txt == "KOSHIRAE":
            draw_mixed_line(
                d,
                (cx0 + 22, r3_y0 + 52),
                [("KOSHIRAE (", f_monob(34), WH), ("拵", f_jpb(34), AM), (")", f_monob(34), WH)],
            )
        else:
            d.text((cx0 + 22, r3_y0 + 52), cv_txt, font=f_monob(35), fill=WH)

    # Bottom sheet caption
    d.text(
        (LM, H - 82),
        "SWORDPHOTOGRAPHY  ·  AUTOMATED STRIP-SCAN PHOTOGRAMMETRY  ·  16:9 COMPANION SHEET (7680×4320)  ·  CLEANED LACQUER CUTOUT",
        font=f_mono(25),
        fill=CY_DIM,
    )
    d.text(
        (RM, H - 82),
        "COMPANION TO SHEET 1 (SWD-RK-20261206-OU-16X9)  ·  FITTINGS UNATTRIBUTED",
        font=f_mono(25),
        fill=CY_DIM,
        anchor="ra",
    )

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    cv.im.save(out_path, optimize=True)
    print(f"Saved 16:9 koshirae engineering drawing: {out_path} ({W}x{H}, ratio={W/H:.4f})")


if __name__ == "__main__":
    k_dir = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_KOSHIRAE_DIR
    out_p = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUT
    build_koshirae_drawing(k_dir, out_p)
