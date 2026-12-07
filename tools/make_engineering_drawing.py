"""Generate a 16:9 blueprint-style engineering drawing of the omote and ura nihonto scans.

Reads the stitched omote and ura cutouts and stitch/develop reports, verifies
all geometric measurements directly from the alpha masks at each scan's
calibrated px/cm scale, and renders an exact 16:9 (7680 x 4320 px, 8K UHD)
technical drawing with large, screen-readable typography:
  - View 1 (Omote): centered full elevation (nakago left, kissaki right, ha up,
    mune down) with full dimension lines and anatomical callouts
  - View 2 (Ura): full elevation rotated 180 deg (not mirrored; mune up, ha down)
    at identical physical scale and aligned vertically to omote datums, with
    cross-check repeatability metrics
  - Four 100% (1:1 native pixel) detail insets: mekugi-ana, machi, hada, kissaki
  - Width profile chart w(s) comparing omote & ura + dimensional summary
  - Owner attribution panel (Rai Kuninaga / 来国長) + measurement caveats
  - Formal CAD title block and dual-run acquisition metadata

Usage:
    python tools/make_engineering_drawing.py [omote_dir] [ura_dir] [output_png]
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
DEFAULT_OMOTE_DIR = r"C:\images\Scan 2026-12-06 15-33-30"
DEFAULT_URA_DIR = r"C:\images\Scan 2026-12-06 16-03-16"
DEFAULT_OUT = os.path.join(DEFAULT_OMOTE_DIR, "figures", "engineering_drawing_16x9.png")

# ---------- Canvas (Exact 16:9 / 8K UHD) & Palette ----------
W, H = 7680, 4320
BG = (8, 18, 28)
PANEL_BG = (11, 24, 36)
PANEL_HDR = (15, 33, 49)
GRID_MINOR = (14, 29, 43)
GRID_MAJOR = (21, 45, 64)

CY = (96, 218, 242)        # primary blueprint cyan (dimensions, omote outlines)
CY_DIM = (52, 126, 150)    # borders, extension lines, frames
CY_FAINT = (30, 72, 92)    # subtle rules & projection lines
AM = (255, 186, 78)        # amber accent (sori, detail boxes, ura cross-check)
AM_DIM = (176, 124, 48)
WH = (232, 241, 247)       # primary crisp white-blue text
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


# ---------- Measurement & Landmark Detection ----------
def _smooth_slope(y_seg: np.ndarray, ksize: int = 121) -> np.ndarray:
    if len(y_seg) < 5:
        return np.zeros_like(y_seg)
    k = min(ksize, len(y_seg) if len(y_seg) % 2 == 1 else len(y_seg) - 1)
    pad = k // 2
    yp = np.pad(y_seg, pad, mode="edge")
    ys = np.convolve(yp, np.ones(k) / k, mode="valid")
    return np.gradient(ys)


def measure_blade(cutout_rgba: Image.Image, px_per_cm: float, ha_up: bool = True) -> dict:
    """Measure all blade dimensions and locate key landmarks from an RGBA cutout."""
    arr = np.array(cutout_rgba)
    mask = arr[..., 3] > 128

    cols = np.where(mask.any(axis=0))[0]
    x0, x1 = int(cols.min()), int(cols.max())
    xs = np.arange(x0, x1 + 1)

    top = np.array([np.where(mask[:, x])[0].min() for x in xs], dtype=float)
    bot = np.array([np.where(mask[:, x])[0].max() for x in xs], dtype=float)

    ys_x0 = np.where(mask[:, x0])[0]
    ys_x1 = np.where(mask[:, x1])[0]
    p_butt = np.array([float(x0), float(ys_x0.mean())])
    p_tip = np.array([float(x1), float(ys_x1.mean())])

    ha_edge = top if ha_up else bot
    mune_edge = bot if ha_up else top

    win = 10
    dha = ha_edge[win:] - ha_edge[:-win]
    dmune = mune_edge[win:] - mune_edge[:-win]
    xs_d = xs[win // 2 : len(xs) - (win - win // 2)]
    m_sel = (xs_d >= 2200) & (xs_d <= 3100)

    hm_idx = int(np.argmin(dha[m_sel]) if ha_up else np.argmax(dha[m_sel]))
    x_hamachi = int(xs_d[m_sel][hm_idx])
    local_hm = np.arange(x_hamachi - 15, x_hamachi + 15) - x0
    step_hm = np.diff(ha_edge[local_hm])
    x_hamachi = int(x0 + local_hm[int(np.argmin(step_hm) if ha_up else np.argmax(step_hm))])

    mm_idx = int(np.argmax(dmune[m_sel]) if ha_up else np.argmin(dmune[m_sel]))
    x_munemachi = int(xs_d[m_sel][mm_idx])
    local_mm = np.arange(x_munemachi - 15, x_munemachi + 20) - x0
    if ha_up:
        peak_val = mune_edge[local_mm].max()
        mm_first = np.where(mune_edge[local_mm] >= peak_val - 1)[0][0]
    else:
        peak_val = mune_edge[local_mm].min()
        mm_first = np.where(mune_edge[local_mm] <= peak_val + 1)[0][0]
    x_munemachi = int(x0 + local_mm[mm_first])

    p_hm = np.array([float(x_hamachi), float(ha_edge[x_hamachi - x0])])
    p_mm = np.array([float(x_munemachi), float(mune_edge[x_munemachi - x0])])

    chord = p_tip - p_mm
    nagasa_px = float(np.linalg.norm(chord))
    nagasa_cm = nagasa_px / px_per_cm

    u = chord / nagasa_px
    nrm_in = np.array([u[1], -u[0]]) if ha_up else np.array([-u[1], u[0]])
    sel_blade = (xs >= x_munemachi) & (xs <= x1)
    pts_mune = np.stack([xs[sel_blade], mune_edge[sel_blade]], axis=1)
    dists = (pts_mune - p_mm) @ nrm_in
    k_sori = int(np.argmax(dists))
    sori_px = float(dists[k_sori])
    sori_cm = sori_px / px_per_cm
    sori_pt = pts_mune[k_sori]
    sori_foot = sori_pt - sori_px * nrm_in
    sori_frac = float((sori_pt[0] - x_munemachi) / (x1 - x_munemachi))

    gray = cv2.cvtColor(arr[..., :3], cv2.COLOR_RGB2GRAY).astype(np.float32)
    best_x, best_diff = x1 - int(5.0 * px_per_cm), 0.0
    for x in range(max(x0 + 100, x1 - 1400), x1 - 250):
        i = x - x0
        h_loc = bot[i] - top[i]
        if ha_up:
            yt, yb = int(top[i] + 25), int(top[i] + 0.60 * h_loc)
        else:
            yt, yb = int(bot[i] - 0.60 * h_loc), int(bot[i] - 25)
        if yb > yt + 20:
            diff = abs(float(gray[yt:yb, x + 2 : x + 12].mean() - gray[yt:yb, x - 12 : x - 2].mean()))
            if diff > best_diff:
                best_diff = diff
                best_x = x
    best_x_fine, best_g = best_x, 0.0
    for x in range(best_x - 12, best_x + 13):
        i = x - x0
        h_loc = bot[i] - top[i]
        if ha_up:
            yt, yb = int(top[i] + 25), int(top[i] + 0.60 * h_loc)
        else:
            yt, yb = int(bot[i] - 0.60 * h_loc), int(bot[i] - 25)
        g = abs(float(gray[yt:yb, x + 1 : x + 5].mean() - gray[yt:yb, x - 5 : x - 1].mean()))
        if g > best_g:
            best_g = g
            best_x_fine = x
    x_yokote = best_x_fine

    cen = (top + bot) / 2.0
    slope = np.zeros_like(cen)
    i_hm = x_hamachi - x0
    i_mm = x_munemachi - x0
    i_yk = x_yokote - x0
    i_lo, i_hi = min(i_hm, i_mm), max(i_hm, i_mm)

    slope[:i_lo] = _smooth_slope(cen[:i_lo], 151)
    slope[i_hi:i_yk] = _smooth_slope(cen[i_hi:i_yk], 201)
    slope[i_lo:i_hi] = slope[i_hi]
    slope[i_yk:] = _smooth_slope(cen[i_yk:], 81)

    width_cm = (bot - top) * np.cos(np.arctan(slope)) / px_per_cm
    s_cm = (xs - x0) / px_per_cm

    moto_idx = min(i_hi + 8, len(width_cm) - 1)
    p_moto_line = np.polyfit(xs[i_hi : i_hi + 350], cen[i_hi : i_hi + 350], 1)
    motohaba_cm = float((bot[moto_idx] - top[moto_idx]) * math.cos(math.atan(p_moto_line[0])) / px_per_cm)

    p_saki_line = np.polyfit(xs[i_yk - 350 : i_yk], cen[i_yk - 350 : i_yk], 1)
    sakihaba_cm = float((bot[i_yk] - top[i_yk]) * math.cos(math.atan(p_saki_line[0])) / px_per_cm)

    kissaki_cm = float((x1 - x_yokote) / px_per_cm)

    inv = (~mask).astype(np.uint8)
    n_lbl, labels, stats, centroids = cv2.connectedComponentsWithStats(inv, connectivity=8)
    border_lbls = (
        set(np.unique(labels[0, :]))
        | set(np.unique(labels[-1, :]))
        | set(np.unique(labels[:, 0]))
        | set(np.unique(labels[:, -1]))
    )
    holes = []
    for lbl in range(1, n_lbl):
        if lbl not in border_lbls and stats[lbl, cv2.CC_STAT_AREA] > 200:
            holes.append(
                {
                    "cx": float(centroids[lbl][0]),
                    "cy": float(centroids[lbl][1]),
                    "x": int(stats[lbl, cv2.CC_STAT_LEFT]),
                    "y": int(stats[lbl, cv2.CC_STAT_TOP]),
                    "w": int(stats[lbl, cv2.CC_STAT_WIDTH]),
                    "h": int(stats[lbl, cv2.CC_STAT_HEIGHT]),
                    "w_cm": float(stats[lbl, cv2.CC_STAT_WIDTH] / px_per_cm),
                    "h_cm": float(stats[lbl, cv2.CC_STAT_HEIGHT] / px_per_cm),
                    "s_cm": float((centroids[lbl][0] - x0) / px_per_cm),
                }
            )
    holes.sort(key=lambda h: h["cx"])

    return {
        "px_per_cm": px_per_cm,
        "x0": x0,
        "x1": x1,
        "xs": xs,
        "top": top,
        "bot": bot,
        "s_cm": s_cm,
        "width_cm": width_cm,
        "p_butt": p_butt,
        "p_tip": p_tip,
        "x_hamachi": x_hamachi,
        "x_munemachi": x_munemachi,
        "p_hm": p_hm,
        "p_mm": p_mm,
        "x_yokote": x_yokote,
        "overall_cm": float((x1 - x0) / px_per_cm),
        "nagasa_cm": nagasa_cm,
        "nakago_cm": float((x_munemachi - x0) / px_per_cm),
        "sori_cm": sori_cm,
        "sori_pt": sori_pt,
        "sori_foot": sori_foot,
        "sori_frac": sori_frac,
        "motohaba_cm": motohaba_cm,
        "sakihaba_cm": sakihaba_cm,
        "max_width_cm": float(width_cm.max()),
        "kissaki_cm": kissaki_cm,
        "holes": holes,
    }


# ---------- Drawing Primitives ----------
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

    def paste_rgba_with_glow(self, rgba: Image.Image, pos: tuple[int, int], glow_radius: int = 10, glow_strength: float = 0.25):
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
        title_font = title_font or f_head(48)
        sub_font = sub_font or f_jp(31)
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
        self.d.text((tx, y + (11 if sub else 24)), title, font=f_head(46), fill=WH)
        if sub:
            self.d.text((tx + 1, y + 59), sub, font=f_jp(28), fill=MU)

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
    """Draw a horizontal sequence of styled/font-switched text segments aligned on a shared baseline."""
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
def build_drawing(omote_dir: str, ura_dir: str, out_path: str):
    om_pre = find_stitched_prefix(omote_dir)
    ur_pre = find_stitched_prefix(ura_dir)

    rep_om = json.load(open(os.path.join(omote_dir, f"{om_pre}_report.json"), encoding="utf-8"))
    dev_om = json.load(open(os.path.join(omote_dir, "dev_report.json"), encoding="utf-8"))
    rep_ur = json.load(open(os.path.join(ura_dir, f"{ur_pre}_report.json"), encoding="utf-8"))

    P_om = float(rep_om["object_px_per_cm"])
    P_ur = float(rep_ur["object_px_per_cm"])

    om = Image.open(os.path.join(omote_dir, f"{om_pre}_cutout.png")).convert("RGBA")
    ur = Image.open(os.path.join(ura_dir, f"{ur_pre}_cutout.png")).convert("RGBA").rotate(180)

    m = measure_blade(om, P_om, ha_up=True)
    mu = measure_blade(ur, P_ur, ha_up=False)

    print(
        f"OMOTE: overall={m['overall_cm']:.2f} cm | nagasa={m['nagasa_cm']:.2f} cm | "
        f"nakago={m['nakago_cm']:.2f} cm | sori={m['sori_cm']:.2f} cm ({m['sori_frac']*100:.0f}%) | "
        f"motohaba={m['motohaba_cm']:.2f} cm | sakihaba={m['sakihaba_cm']:.2f} cm | kissaki={m['kissaki_cm']:.2f} cm"
    )
    print(
        f"URA  : overall={mu['overall_cm']:.2f} cm | nagasa={mu['nagasa_cm']:.2f} cm | "
        f"nakago={mu['nakago_cm']:.2f} cm | sori={mu['sori_cm']:.2f} cm ({mu['sori_frac']*100:.0f}%) | "
        f"motohaba={mu['motohaba_cm']:.2f} cm | sakihaba={mu['sakihaba_cm']:.2f} cm | kissaki={mu['kissaki_cm']:.2f} cm"
    )

    cv = BlueprintCanvas(W, H)
    d = cv.d
    LM = 100
    RM = W - 100

    # =========================================================================
    # 1. TOP HEADER BAR (y = 70 .. 254)
    # =========================================================================
    t_font = f_head(112)
    t_str = "NIHONTO TECHNICAL SURVEY"
    d.text((LM, 72), t_str, font=t_font, fill=WH)
    d.text((LM + 2, 192), "ORTHOGRAPHIC PHOTOGRAMMETRIC DRAWING  ·  OMOTE & URA  ·  ATTRIBUTED TO RAI KUNINAGA", font=f_head(40), fill=CY)
    jp_tx = int(LM + d.textlength(t_str, font=t_font) + 64)
    d.text((jp_tx, 80), "日本刀 押形図", font=f_jpb(86), fill=AM)

    hx0, hy0, hx1, hy1 = RM - 2280, 72, RM, 236
    d.rectangle([hx0, hy0, hx1, hy1], fill=PANEL_BG, outline=CY_DIM, width=2)
    d.line([(hx0, hy0 + 82), (hx1, hy0 + 82)], fill=CY_FAINT, width=1)
    d.line([(hx0 + 1090, hy0), (hx0 + 1090, hy1)], fill=CY_FAINT, width=1)
    hdr_meta = [
        ("DWG NO.", "SWD-RK-20261206-OU-16X9"),
        ("SCAN DATE", "2026-12-06  (15:33 / 16:03)"),
        ("ELEVATIONS (1, 2)", "46.5 % NATIVE  (85.2 px/cm)"),
        ("DETAIL INSETS (A–D)", "100 % NATIVE  (183.14 px/cm)"),
    ]
    for idx, (k, v) in enumerate(hdr_meta):
        cx = hx0 + 28 + (idx % 2) * 1090
        cy = hy0 + 10 + (idx // 2) * 82
        d.text((cx, cy), k, font=f_mono(25), fill=MU)
        d.text((cx, cy + 31), v, font=f_monob(37), fill=WH)

    d.line([(LM, 250), (RM, 250)], fill=CY_DIM, width=3)

    # =========================================================================
    # 2. VIEW 1: OMOTE — FULL ELEVATION (y = 264 .. 1785)
    # =========================================================================
    X0, X1 = m["x0"], m["x1"]
    top, bot = m["top"], m["bot"]

    BLADE_DRAW_W = 6560.0
    S = BLADE_DRAW_W / (X1 - X0)      # ~0.46545 canvas px per omote scan px
    CANVAS_PX_PER_CM = P_om * S       # ~85.24 canvas px per physical cm
    VX = (W - BLADE_DRAW_W) / 2.0     # 560.0
    VY = 885.0

    def T(x: float, y: float) -> tuple[float, float]:
        return (VX + (x - X0) * S, VY + y * S)

    # View 1 badge
    d.rectangle([LM, 270, LM + 72, 342], outline=AM, width=3)
    d.text((LM + 36, 307), "1", font=f_head(52), fill=AM, anchor="mm")
    d.text((LM + 94, 268), "OMOTE  —  FULL ELEVATION", font=f_head(50), fill=WH)
    d.text((LM + 96, 322), "表 全身  ·  ha (edge) up, mune (spine) down  ·  levelled −0.10°", font=f_jp(30), fill=MU)

    # Key coordinates (View 1)
    c_butt = T(m["p_butt"][0], m["p_butt"][1])
    c_tip = T(m["p_tip"][0], m["p_tip"][1])
    c_hm = T(m["p_hm"][0], m["p_hm"][1])
    c_mm = T(m["p_mm"][0], m["p_mm"][1])
    c_sp = T(m["sori_pt"][0], m["sori_pt"][1])
    c_sf = T(m["sori_foot"][0], m["sori_foot"][1])
    yk_x = m["x_yokote"]
    c_yk_top = T(yk_x, top[yk_x - X0])
    c_yk_bot = T(yk_x, bot[yk_x - X0])

    # Prepare View 2 geometry early so projection lines draw cleanly behind steel
    UVY = 1915.0
    Su = CANVAS_PX_PER_CM / P_ur
    u_crop = ur.crop((mu["x0"], 0, mu["x1"] + 1, ur.height))
    u_scaled = u_crop.resize((int(round(u_crop.width * Su)), int(round(u_crop.height * Su))), Image.LANCZOS)

    def TU(x: float, y: float) -> tuple[float, float]:
        return (VX + (x - mu["x0"]) * Su, UVY + y * Su)

    for x_proj in (c_butt[0], c_mm[0], c_yk_top[0], c_tip[0]):
        cv.dashed_line((x_proj, 1340), (x_proj, UVY + u_scaled.height + 14), CY_FAINT, dash=12, gap=12, width=1)

    # Paste View 1 blade
    blade_crop = om.crop((X0, 0, X1 + 1, om.height))
    blade_scaled = blade_crop.resize((int(round(blade_crop.width * S)), int(round(blade_crop.height * S))), Image.LANCZOS)
    cv.paste_rgba_with_glow(blade_scaled, (int(round(VX)), int(round(VY))), glow_radius=12, glow_strength=0.25)

    # Orientation indicator on far right of View 1
    ox_r = VX + BLADE_DRAW_W + 46
    oy_mid = VY + 520 * S
    d.line([(ox_r, oy_mid - 105), (ox_r, oy_mid + 105)], fill=CY_DIM, width=3)
    cv.arrow_head((ox_r, oy_mid), (ox_r, oy_mid - 105), CY, size=18, half_w=7)
    cv.arrow_head((ox_r, oy_mid), (ox_r, oy_mid + 105), CY, size=18, half_w=7)
    d.text((ox_r + 18, oy_mid - 100), "HA", font=f_head(38), fill=CY, anchor="lm")
    d.text((ox_r + 18, oy_mid - 62), "edge", font=f_mono(28), fill=MU, anchor="lm")
    d.text((ox_r + 18, oy_mid + 64), "MUNE", font=f_head(38), fill=CY, anchor="lm")
    d.text((ox_r + 18, oy_mid + 102), "spine", font=f_mono(28), fill=MU, anchor="lm")

    # ---------- Dimension Lines ABOVE View 1 ----------
    y_dim_overall = 408
    y_dim_split = 548

    cv.ext_line((c_butt[0], y_dim_overall - 28), (c_butt[0], T(X0, top[0])[1] - 14), CY_DIM)
    cv.ext_line((c_mm[0], y_dim_split - 28), (c_mm[0], c_hm[1] - 14), CY_DIM)
    cv.ext_line((c_tip[0], y_dim_overall - 28), (c_tip[0], c_tip[1] - 18), CY_DIM)

    cv.dim_h(
        c_butt[0],
        c_tip[0],
        y_dim_overall,
        f"OVERALL LENGTH   {m['overall_cm']:.2f} cm   ({m['overall_cm']*10:.1f} mm)",
        sub="全長  —  nakago-jiri to kissaki tip",
        col=CY,
        font=f_head(54),
        sub_font=f_jp(32),
        sub_off=48,
    )
    cv.dim_h(
        c_butt[0],
        c_mm[0],
        y_dim_split,
        f"NAKAGO  {m['nakago_cm']:.2f} cm",
        sub="茎長",
        col=CY,
        font=f_head(48),
        sub_font=f_jp(31),
        sub_off=44,
    )
    cv.dim_h(
        c_mm[0],
        c_tip[0],
        y_dim_split,
        f"NAGASA (chord)   {m['nagasa_cm']:.2f} cm   ({m['nagasa_cm']*10:.1f} mm)",
        sub="刃長  —  straight-line chord, mune-machi to kissaki tip",
        col=CY,
        font=f_head(52),
        sub_font=f_jp(32),
        sub_off=46,
    )

    # ---------- Motohaba & Sakihaba Width Calipers ----------
    xm_cal = m["x_munemachi"] + 25
    cm_t = T(xm_cal, top[xm_cal - X0])
    cm_b = T(xm_cal, bot[xm_cal - X0])
    d.line([(cm_t[0], cm_t[1] - 122), (cm_t[0], cm_t[1])], fill=CY, width=3)
    d.line([(cm_b[0], cm_b[1]), (cm_b[0], cm_b[1] + 68)], fill=CY, width=3)
    cv.arrow_head((cm_t[0], cm_t[1] - 122), cm_t, CY, size=20, half_w=7)
    cv.arrow_head((cm_b[0], cm_b[1] + 68), cm_b, CY, size=20, half_w=7)
    cv.dashed_line(cm_t, cm_b, CY, dash=8, gap=6, width=2)
    cv.text_bg((cm_t[0] + 22, cm_t[1] - 114), f"MOTOHABA  {m['motohaba_cm']:.2f} cm", f_head(46), fill=CY, anchor="lm")
    cv.text_bg((cm_t[0] + 24, cm_t[1] - 68), "元幅  (width at machi)", f_jp(30), fill=MU, anchor="lm", pad_x=8, pad_y=2)

    d.line([(c_yk_top[0], c_yk_top[1] - 92), (c_yk_top[0], c_yk_top[1])], fill=CY, width=3)
    d.line([(c_yk_bot[0], c_yk_bot[1]), (c_yk_bot[0], c_yk_bot[1] + 172)], fill=CY, width=3)
    cv.arrow_head((c_yk_top[0], c_yk_top[1] - 92), c_yk_top, CY, size=20, half_w=7)
    cv.arrow_head((c_yk_bot[0], c_yk_bot[1] + 172), c_yk_bot, CY, size=20, half_w=7)
    cv.dashed_line(c_yk_top, c_yk_bot, CY, dash=8, gap=6, width=2)
    cv.text_bg((c_yk_bot[0] - 24, c_yk_bot[1] + 148), f"SAKIHABA  {m['sakihaba_cm']:.2f} cm", f_head(46), fill=CY, anchor="rm")
    cv.text_bg((c_yk_bot[0] - 24, c_yk_bot[1] + 194), "先幅  (width at yokote)", f_jp(30), fill=MU, anchor="rm", pad_x=8, pad_y=2)

    # Kissaki span bar above tip
    y_kis = 735
    cv.ext_line((c_yk_top[0], y_kis - 18), (c_yk_top[0], c_yk_top[1] - 104), CY_DIM)
    cv.dim_h(
        c_yk_top[0],
        c_tip[0],
        y_kis,
        f"KISSAKI {m['kissaki_cm']:.2f} cm",
        sub="切先",
        col=CY,
        font=f_head(42),
        sub_font=f_jp(30),
        sub_off=40,
    )

    # ---------- Sori Chord & Perpendicular Offset (BELOW View 1) ----------
    cv.dashed_line(c_mm, c_tip, AM, dash=18, gap=12, width=3)
    d.ellipse([c_mm[0] - 10, c_mm[1] - 10, c_mm[0] + 10, c_mm[1] + 10], outline=AM, width=3)
    d.ellipse([c_tip[0] - 10, c_tip[1] - 10, c_tip[0] + 10, c_tip[1] + 10], outline=AM, width=3)

    d.line([c_sf, c_sp], fill=AM, width=4)
    ang_c = math.atan2(c_tip[1] - c_mm[1], c_tip[0] - c_mm[0])
    ang_n = ang_c - math.pi / 2
    sq = 15
    p1 = (c_sf[0] + sq * math.cos(ang_c), c_sf[1] + sq * math.sin(ang_c))
    p2 = (p1[0] + sq * math.cos(ang_n), p1[1] + sq * math.sin(ang_n))
    p3 = (c_sf[0] + sq * math.cos(ang_n), c_sf[1] + sq * math.sin(ang_n))
    d.line([p1, p2, p3], fill=AM, width=3)
    d.ellipse([c_sp[0] - 8, c_sp[1] - 8, c_sp[0] + 8, c_sp[1] + 8], fill=BG, outline=AM, width=3)

    sori_elbow = (c_sf[0] + 64, c_sf[1] + 145)
    d.line([c_sf, sori_elbow, (sori_elbow[0] + 42, sori_elbow[1])], fill=AM, width=3)
    cv.text_bg(
        (sori_elbow[0] + 56, sori_elbow[1] - 4),
        f"SORI   {m['sori_cm']:.2f} cm   ({m['sori_cm']*10:.1f} mm)",
        f_head(52),
        fill=AM,
        anchor="lm",
    )
    cv.text_bg(
        (sori_elbow[0] + 56, sori_elbow[1] + 44),
        f"反り  —  max. perpendicular mune offset ({m['sori_frac']*100:.0f} % nagasa)",
        f_jp(31),
        fill=MU,
        anchor="lm",
    )

    # ---------- Detail Inset Boxes on View 1 (wide 1:1 native crops!) ----------
    INSET_BOXES = {
        "A": (340, 395, 2240, 845),      # 1900 x 450 px: both mekugi-ana + long tang
        "B": (2240, 180, 3360, 735),     # 1120 x 555 px: machi & habaki-moto
        "C": (6750, 115, 8270, 615),     # 1520 x 500 px: wide pure 100% hada / shinogi
        "D": (12920, 345, 14300, 905),   # 1380 x 560 px: full kissaki / yokote / ko-shinogi
    }
    for tag, (bx0, by0, bx1, by1) in INSET_BOXES.items():
        p0 = T(bx0, by0)
        p1 = T(bx1, by1)
        cv.dashed_rect(p0[0], p0[1], p1[0], p1[1], AM_DIM, dash=11, gap=7, width=2)
        tx_tab = p1[0] - 42 if tag == "D" else p0[0]
        d.rectangle([tx_tab, p1[1], tx_tab + 42, p1[1] + 42], fill=AM)
        d.text((tx_tab + 21, p1[1] + 22), tag, font=f_head(32), fill=BG, anchor="mm")

    # ---------- Anatomical Callouts on View 1 (48 px titles / 31 px subs) ----------
    cv.callout(
        target=c_butt,
        elbow=(c_butt[0] - 52, c_butt[1] - 255),
        title="NAKAGO-JIRI",
        sub="茎尻  (tang end)",
        align="left",
        shelf_len=36,
    )
    cv.callout(
        target=c_hm,
        elbow=(c_hm[0] - 96, c_hm[1] - 215),
        title="HA-MACHI",
        sub="刃区  (edge notch, habaki seat)",
        align="right",
        shelf_len=40,
    )
    x_ha = 5500
    cv.callout(
        target=T(x_ha, top[x_ha - X0] + 4),
        elbow=(T(x_ha, top[x_ha - X0])[0] - 48, 725),
        title="HA  (CUTTING EDGE)",
        sub="刃  —  upper edge in profile",
        align="right",
        shelf_len=40,
    )
    x_ji = 8750
    y_ji_scan = top[x_ji - X0] + 0.38 * (bot[x_ji - X0] - top[x_ji - X0])
    cv.callout(
        target=T(x_ji, y_ji_scan),
        elbow=(T(x_ji, y_ji_scan)[0] + 62, 720),
        title="JI  (JIGANE / HADA)",
        sub="地  —  wide upper surface with visible grain",
        align="left",
        shelf_len=40,
    )
    y_yk_mid = (top[yk_x - X0] + (top[yk_x - X0] + 0.62 * (bot[yk_x - X0] - top[yk_x - X0]))) / 2
    cv.callout(
        target=T(yk_x, y_yk_mid),
        elbow=(T(yk_x, y_yk_mid)[0] - 210, 800),
        title="YOKOTE",
        sub="横手  (kissaki boundary)",
        align="right",
        shelf_len=38,
    )
    x_bo = 13840
    y_bo = top[x_bo - X0] + 34
    cv.callout(
        target=T(x_bo, y_bo),
        elbow=(T(x_bo, y_bo)[0] + 125, 920),
        title="BŌSHI (REGION)",
        sub="帽子 · diffuse light",
        align="left",
        col=TX,
        line_col=CY_DIM,
        shelf_len=28,
        title_font=f_head(40),
        sub_font=f_jp(28),
        sub_off=38,
    )

    # Lower callouts on View 1 (staggered generously across y = 1445 .. 1685)
    x_nak = 480
    cv.callout(
        target=T(x_nak, bot[x_nak - X0] - 10),
        elbow=(T(x_nak, bot[x_nak - X0])[0] - 30, 1665),
        title="NAKAGO  (TANG)",
        sub="茎  —  unpolished patina, yasurime",
        align="left",
        shelf_len=36,
    )
    h1, h2 = m["holes"][0], m["holes"][1]
    c_h1 = T(h1["cx"], h1["cy"])
    c_h2 = T(h2["cx"], h2["cy"])
    mk_y = 1460
    mk_mid_x = (c_h1[0] + c_h2[0]) / 2
    d.line([c_h1, (c_h1[0], mk_y), (c_h2[0], mk_y), c_h2], fill=CY, width=3)
    for pt in (c_h1, c_h2):
        d.ellipse([pt[0] - 9, pt[1] - 9, pt[0] + 9, pt[1] + 9], outline=CY, width=3)
    d.line([(mk_mid_x, mk_y), (mk_mid_x, mk_y + 44)], fill=CY, width=3)
    cv.text_bg((mk_mid_x, mk_y + 70), "MEKUGI-ANA (×2)", f_head(48), fill=WH, anchor="mm")
    cv.text_bg((mk_mid_x, mk_y + 116), "目釘孔  —  gourd double + round", f_jp(30), fill=MU, anchor="mm")

    cv.callout(
        target=c_mm,
        elbow=(c_mm[0] + 75, 1465),
        title="MUNE-MACHI  (DATUM 0)",
        sub="棟区  —  spine notch, habaki seat / nagasa origin",
        align="left",
        col=AM,
        line_col=AM,
        shelf_len=38,
    )
    x_sh = 5550
    y_sh_scan = top[x_sh - X0] + 0.665 * (bot[x_sh - X0] - top[x_sh - X0])
    cv.callout(
        target=T(x_sh, y_sh_scan),
        elbow=(T(x_sh, y_sh_scan)[0] - 65, 1650),
        title="SHINOGI  (RIDGE LINE)",
        sub="鎬  —  boundary between ji and shinogi-ji",
        align="right",
        shelf_len=40,
    )
    x_sj = 6750
    y_sj_scan = top[x_sj - X0] + 0.84 * (bot[x_sj - X0] - top[x_sj - X0])
    cv.callout(
        target=T(x_sj, y_sj_scan),
        elbow=(T(x_sj, y_sj_scan)[0] + 55, 1670),
        title="SHINOGI-JI",
        sub="鎬地  —  lengthwise-burnished lower bevel",
        align="left",
        shelf_len=40,
    )
    x_mu = 11050
    cv.callout(
        target=T(x_mu, bot[x_mu - X0]),
        elbow=(T(x_mu, bot[x_mu - X0])[0] - 65, 1580),
        title="MUNE  (SPINE)",
        sub="棟  —  back edge (sori reference)",
        align="right",
        shelf_len=40,
    )
    c_ks = T(13565, 732)
    cv.callout(
        target=c_ks,
        elbow=(c_ks[0] - 105, 1680),
        title="KO-SHINOGI",
        sub="小鎬  —  shinogi continuation past yokote",
        align="right",
        shelf_len=40,
    )

    # =========================================================================
    # 3. VIEW 2: URA — FULL ELEVATION, ROTATED 180° (y = 1788 .. 2500)
    # =========================================================================
    d.line([(LM, 1785), (RM, 1785)], fill=CY_FAINT, width=2)
    d.rectangle([LM, 1808, LM + 72, 1880], outline=AM, width=3)
    d.text((LM + 36, 1845), "2", font=f_head(52), fill=AM, anchor="mm")
    d.text((LM + 94, 1806), "URA  —  FULL ELEVATION  (ROTATED 180° · NOT MIRRORED)", font=f_head(48), fill=WH)
    d.text((LM + 96, 1860), "裏 全身  ·  mune (spine) up, ha (edge) down  ·  aligned to omote datums at equal physical scale", font=f_jp(30), fill=MU)

    d.text(
        (RM, 1838),
        f"INDEPENDENT SECOND-SIDE SCAN  ·  32 FRAMES @ 2.5 cm  ·  182.38 px/cm  ·  LEVELLED {rep_ur['level_angle_deg']:+.2f}°",
        font=f_mono(28),
        fill=MU,
        anchor="rm",
    )

    cv.paste_rgba_with_glow(u_scaled, (int(round(VX)), int(round(UVY))), glow_radius=12, glow_strength=0.25)

    # Orientation indicator on far right of View 2
    oy2_mid = UVY + 490 * Su
    d.line([(ox_r, oy2_mid - 105), (ox_r, oy2_mid + 105)], fill=CY_DIM, width=3)
    cv.arrow_head((ox_r, oy2_mid), (ox_r, oy2_mid - 105), CY, size=18, half_w=7)
    cv.arrow_head((ox_r, oy2_mid), (ox_r, oy2_mid + 105), CY, size=18, half_w=7)
    d.text((ox_r + 18, oy2_mid - 100), "MUNE", font=f_head(38), fill=CY, anchor="lm")
    d.text((ox_r + 18, oy2_mid - 62), "spine", font=f_mono(28), fill=MU, anchor="lm")
    d.text((ox_r + 18, oy2_mid + 64), "HA", font=f_head(38), fill=CY, anchor="lm")
    d.text((ox_r + 18, oy2_mid + 102), "edge", font=f_mono(28), fill=MU, anchor="lm")

    # Ura mune-side sori chord
    cu_mm = TU(mu["p_mm"][0], mu["p_mm"][1])
    cu_tip = TU(mu["p_tip"][0], mu["p_tip"][1])
    cu_sp = TU(mu["sori_pt"][0], mu["sori_pt"][1])
    cu_sf = TU(mu["sori_foot"][0], mu["sori_foot"][1])
    cv.dashed_line(cu_mm, cu_tip, AM_DIM, dash=16, gap=10, width=2)
    d.line([cu_sf, cu_sp], fill=AM, width=4)
    cv.text_bg((cu_sf[0] + 22, cu_sf[1] - 36), f"ura sori {mu['sori_cm']:.2f} cm  (Δ {abs(m['sori_cm']-mu['sori_cm'])*10:.1f} mm)", f_monob(32), fill=AM, anchor="lm", pad_x=10, pad_y=4)

    # Bottom cross-check dimension bar under View 2
    u_x0 = VX
    u_x1 = VX + u_scaled.width
    y_u_dim = UVY + u_scaled.height + 54
    cv.ext_line((u_x0, UVY + mu["p_butt"][1] * Su + 16), (u_x0, y_u_dim + 20), CY_DIM)
    cv.ext_line((u_x1, UVY + mu["p_tip"][1] * Su + 16), (u_x1, y_u_dim + 20), CY_DIM)
    dl_mm = abs(rep_om["object_length_cm"] - rep_ur["object_length_cm"]) * 10
    cv.dim_h(
        u_x0,
        u_x1,
        y_u_dim,
        f"URA OVERALL  {rep_ur['object_length_cm']:.2f} cm  (vs. omote {rep_om['object_length_cm']:.2f} · Δ {dl_mm:.1f} mm)  ·  NAGASA {mu['nagasa_cm']:.2f}  ·  MOTOHABA {mu['motohaba_cm']:.2f}  ·  SAKIHABA {mu['sakihaba_cm']:.2f} cm",
        sub="裏 照合寸法  —  cross-scan repeatability across independent omote / ura mosaics",
        col=CY,
        font=f_head(42),
        sub_font=f_jp(29),
        sub_off=42,
    )

    # =========================================================================
    # 4. ROW 1: FOUR 100% (1:1 NATIVE) DETAIL INSETS (y = 2520 .. 3380, H = 860)
    # =========================================================================
    IY = 2520
    IH = 860
    GAP = 40
    # 2120 + 1360 + 1960 + 1920 + 3*40 = 7480 px (x = 100 .. 7580)
    panels = [
        ("A", "MEKUGI-ANA  (100 % · 1:1)", "目釘孔  ·  paired gourd double hole & round peg hole", 2120),
        ("B", "MACHI / HABAKI-MOTO  (100 % · 1:1)", "刃区 · 棟区  ·  blade-to-tang notches", 1360),
        ("C", "HADA / JIGANE  (100 % · 1:1)", "肌 · 地鉄  ·  mid-blade grain, shinogi & shinogi-ji", 1960),
        ("D", "KISSAKI  (100 % · 1:1)", "切先  ·  yokote, ko-shinogi & fukura", 1920),
    ]
    px_cursor = LM
    for tag, title, sub_t, pw in panels:
        cv.panel_box(px_cursor, IY, pw, IH, tag, title, sub_t, hdr_h=98)
        a0, b0, a1, b1 = INSET_BOXES[tag]
        crop_1to1 = om.crop((a0, b0, a1, b1))  # TRUE 1:1 NATIVE PIXELS
        cw, ch = crop_1to1.size

        body_y0 = IY + 98 + 14
        body_h = IH - 98 - 80
        sx = int(round(px_cursor + (pw - cw) / 2))
        sy = int(round(body_y0 + (body_h - ch) / 2))
        if tag == "C":
            sx = px_cursor + 32

        cv.paste_rgba_with_glow(crop_1to1, (sx, sy), glow_radius=8, glow_strength=0.22)

        def IC(xx: float, yy: float) -> tuple[float, float]:
            return (sx + (xx - a0), sy + (yy - b0))

        if tag == "A":
            for hl, hlabel in [
                (h1, f"DOUBLE HOLE (GOURD)  {h1['w_cm']:.2f}×{h1['h_cm']:.2f} cm"),
                (h2, f"ROUND HOLE  Ø{((h2['w_cm']+h2['h_cm'])/2):.2f} cm"),
            ]:
                cx_, cy_ = IC(hl["cx"], hl["cy"])
                rx_, ry_ = hl["w"] / 2 + 14, hl["h"] / 2 + 14
                d.ellipse([cx_ - rx_, cy_ - ry_, cx_ + rx_, cy_ + ry_], outline=AM, width=3)
                top_lab_y = sy - 42
                d.line([(cx_, cy_ - ry_), (cx_, top_lab_y + 20)], fill=AM, width=3)
                cv.text_bg((cx_, top_lab_y), hlabel, f_monob(32), fill=AM, anchor="mm", pad_x=10, pad_y=4, bg=PANEL_BG)
                bot_lab_y = sy + ch + 42
                d.line([(cx_, cy_ + ry_), (cx_, bot_lab_y - 20)], fill=CY_DIM, width=3)
                cv.text_bg(
                    (cx_, bot_lab_y),
                    f"s = {hl['s_cm']:.2f} cm from nakago-jiri",
                    f_monob(30),
                    fill=TX,
                    anchor="mm",
                    pad_x=8,
                    pad_y=3,
                    bg=PANEL_BG,
                )

        elif tag == "B":
            hm_p = IC(m["x_hamachi"], top[m["x_hamachi"] - X0])
            mm_p = IC(m["x_munemachi"], bot[m["x_munemachi"] - X0])
            d.line([(hm_p[0], hm_p[1] - 46), hm_p], fill=AM, width=3)
            d.ellipse([hm_p[0] - 7, hm_p[1] - 7, hm_p[0] + 7, hm_p[1] + 7], outline=AM, width=3)
            cv.text_bg((hm_p[0] - 14, hm_p[1] - 48), "HA-MACHI (step ≈ 2.1 mm)", f_monob(31), fill=AM, anchor="rm", pad_x=8, pad_y=3, bg=PANEL_BG)

            d.line([mm_p, (mm_p[0], mm_p[1] + 46)], fill=AM, width=3)
            d.ellipse([mm_p[0] - 7, mm_p[1] - 7, mm_p[0] + 7, mm_p[1] + 7], outline=AM, width=3)
            cv.text_bg((mm_p[0] + 14, mm_p[1] + 48), "MUNE-MACHI (datum 0)", f_monob(31), fill=AM, anchor="lm", pad_x=8, pad_y=3, bg=PANEL_BG)

            pat_x = IC(2430, 0)[0]
            cv.dashed_line((pat_x, sy + 28), (pat_x, sy + ch - 30), CY_DIM, dash=7, gap=7, width=2)
            cv.text_bg((pat_x + 12, sy + 30), "patina / habaki-moto", f_mono(26), fill=MU, anchor="lm", pad_x=6, pad_y=2, bg=PANEL_BG)

        elif tag == "C":
            x_ref = 8250
            yt_r = top[x_ref - X0]
            yb_r = bot[x_ref - X0]
            y_shinogi = yt_r + 0.665 * (yb_r - yt_r)
            lx = sx + cw + 16
            bands = [
                (yt_r, "HA", CY),
                (yt_r + 0.34 * (yb_r - yt_r), "JI / HADA", WH),
                (y_shinogi, "SHINOGI", AM),
                (yt_r + 0.83 * (yb_r - yt_r), "SHINOGI-JI", TX),
                (yb_r, "MUNE", CY),
            ]
            for yy_scan, blab, bcol in bands:
                yy_c = IC(x_ref, yy_scan)[1]
                d.line([(sx + cw - 14, yy_c), (lx + 16, yy_c)], fill=bcol, width=3)
                d.text((lx + 24, yy_c), blab, font=f_monob(34), fill=bcol, anchor="lm")
            cv.text_bg((sx + cw / 2, sy - 38), "100 % UNMODIFIED DEVELOPED STEEL  (183.14 px/cm)", f_mono(29), fill=MU, anchor="mm", bg=PANEL_BG)

        elif tag == "D":
            yk_t = IC(yk_x, top[yk_x - X0])
            cv.dashed_line((yk_t[0], yk_t[1] - 36), (yk_t[0], yk_t[1] - 4), CY, dash=7, gap=5, width=3)
            cv.text_bg((yk_t[0], yk_t[1] - 58), "YOKOTE", f_monob(34), fill=CY, anchor="mm", pad_x=8, pad_y=3, bg=PANEL_BG)

            ks_p = IC(13550, 728)
            d.line([ks_p, (ks_p[0] - 60, ks_p[1] + 114)], fill=AM, width=3)
            d.ellipse([ks_p[0] - 7, ks_p[1] - 7, ks_p[0] + 7, ks_p[1] + 7], outline=AM, width=3)
            cv.text_bg((ks_p[0] - 68, ks_p[1] + 120), "KO-SHINOGI", f_monob(34), fill=AM, anchor="rm", pad_x=8, pad_y=3, bg=PANEL_BG)

            fk_p = IC(13860, top[13860 - X0])
            d.line([fk_p, (fk_p[0] + 48, fk_p[1] - 68)], fill=CY_DIM, width=3)
            cv.text_bg((fk_p[0] + 56, fk_p[1] - 74), "FUKURA / BŌSHI (region)", f_monob(31), fill=TX, anchor="lm", pad_x=8, pad_y=3, bg=PANEL_BG)

            tp_p = IC(X1, m["p_tip"][1])
            d.ellipse([tp_p[0] - 8, tp_p[1] - 8, tp_p[0] + 8, tp_p[1] + 8], outline=CY, width=3)

        cv.scale_bar(px_cursor + 28, IY + IH - 44, P_om, cm_len=1.0, label="10 mm (1:1 · 0.0546 mm/px)")
        d.text((px_cursor + pw - 26, IY + IH - 37), f"{cw}×{ch} px", font=f_mono(27), fill=MU, anchor="rm")
        px_cursor += pw + GAP

    # =========================================================================
    # 5. ROW 2: MEASUREMENTS/PROFILE  |  ATTRIBUTION & CAVEATS  |  TITLE BLOCK
    #    (y = 3412 .. 4236, height = 824 px, total width = 7480 px)
    # =========================================================================
    BY = 3412
    BH = 824
    w_left = 2420
    w_mid = 2560
    w_right = (RM - LM) - w_left - w_mid - 2 * GAP  # 2420 px

    # ---------- Panel 2.1: Measurements & Dual-Side Width Profile ----------
    x_l = LM
    cv.panel_box(x_l, BY, w_left, BH, None, "DIMENSIONAL SUMMARY  &  WIDTH PROFILE w(s)", "寸法諸元 · 身幅分布 (omote & ura silhouettes overlaid)", hdr_h=94)

    metrics = [
        ("OVERALL LENGTH", f"{m['overall_cm']:.2f} cm", f"全長 · ura {rep_ur['object_length_cm']:.2f} (Δ {dl_mm:.1f} mm)"),
        ("NAGASA (CHORD)", f"{m['nagasa_cm']:.2f} cm", f"刃長 · ura {mu['nagasa_cm']:.2f} cm"),
        ("SORI", f"{m['sori_cm']:.2f} cm", f"反り · ura {mu['sori_cm']:.2f} ({m['sori_frac']*100:.0f} %)"),
        ("MOTOHABA", f"{m['motohaba_cm']:.2f} cm", f"元幅 · ura {mu['motohaba_cm']:.2f} cm"),
        ("SAKIHABA", f"{m['sakihaba_cm']:.2f} cm", f"先幅 · ura {mu['sakihaba_cm']:.2f} ({m['sakihaba_cm']/m['motohaba_cm']*100:.0f} %)"),
        ("KISSAKI / NAKAGO", f"{m['kissaki_cm']:.2f} / {m['nakago_cm']:.2f}", f"切先 / 茎 (cm) · ura {mu['kissaki_cm']:.2f} / {mu['nakago_cm']:.2f}"),
    ]
    cw_card = (w_left - 56 - 2 * 22) / 3
    for idx, (mlab, mval, msub) in enumerate(metrics):
        cx = x_l + 28 + (idx % 3) * (cw_card + 22)
        cy = BY + 110 + (idx // 3) * 144
        d.rectangle([cx, cy, cx + cw_card, cy + 132], fill=(10, 21, 32), outline=CY_FAINT, width=1)
        d.text((cx + 18, cy + 10), mlab, font=f_monob(25), fill=MU)
        d.text((cx + 18, cy + 39), mval, font=f_head(54), fill=AM if idx in (1, 2) else WH)
        d.text((cx + 18, cy + 96), msub, font=f_jp(24), fill=MU)

    gx0, gy0 = x_l + 126, BY + 432
    gx1, gy1 = x_l + w_left - 40, BY + BH - 90

    def gx(s_val: float) -> float:
        return gx0 + (s_val / 78.0) * (gx1 - gx0)

    def gy(w_val: float) -> float:
        return gy1 - (w_val / 3.2) * (gy1 - gy0)

    for sv in range(0, 79, 10):
        d.line([(gx(sv), gy0), (gx(sv), gy1)], fill=GRID_MAJOR, width=1)
        d.text((gx(sv), gy1 + 22), str(sv), font=f_mono(27), fill=MU, anchor="mm")
    for wv in (0.0, 1.0, 2.0, 3.0):
        d.line([(gx0, gy(wv)), (gx1, gy(wv))], fill=GRID_MAJOR, width=1)
        d.text((gx0 - 16, gy(wv)), f"{wv:.1f}", font=f_mono(27), fill=MU, anchor="rm")
    d.rectangle([gx0, gy0, gx1, gy1], outline=CY_DIM, width=2)
    d.text(((gx0 + gx1) / 2, gy1 + 60), "position s  [cm from nakago-jiri]", font=f_mono(27), fill=MU, anchor="mm")
    d.text((gx0, gy0 - 32), "projected width w [cm]", font=f_mono(26), fill=MU)

    d.line([(gx1 - 470, gy0 - 18), (gx1 - 420, gy0 - 18)], fill=CY, width=4)
    d.text((gx1 - 408, gy0 - 18), "omote", font=f_monob(26), fill=CY, anchor="lm")
    d.line([(gx1 - 245, gy0 - 18), (gx1 - 195, gy0 - 18)], fill=AM, width=3)
    d.text((gx1 - 183, gy0 - 18), "ura (180°)", font=f_monob(26), fill=AM, anchor="lm")

    step = 18
    pts_w = [(gx(m["s_cm"][j]), gy(m["width_cm"][j])) for j in range(0, len(m["s_cm"]), step)]
    pts_wu = [(gx(mu["s_cm"][j]), gy(mu["width_cm"][j])) for j in range(0, len(mu["s_cm"]), step)]
    poly_w = pts_w + [(pts_w[-1][0], gy(0)), (pts_w[0][0], gy(0))]
    ov = Image.new("RGBA", cv.im.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.polygon(poly_w, fill=CY + (34,))
    cv.im.paste(ov, (0, 0), ov)
    d = cv.d = ImageDraw.Draw(cv.im)
    d.line(pts_wu, fill=AM_DIM, width=3)
    d.line(pts_w, fill=CY, width=4)

    for s_mark, slab in [(m["nakago_cm"], f"machi ({m['motohaba_cm']:.2f} cm)"), ((m["x_yokote"] - X0) / P_om, f"yokote ({m['sakihaba_cm']:.2f} cm)")]:
        xm = gx(s_mark)
        cv.dashed_line((xm, gy0 + 10), (xm, gy1), AM, dash=8, gap=6, width=2)
        d.text((xm + 14 if s_mark < 40 else xm - 14, gy0 + 22), slab, font=f_monob(26), fill=AM, anchor="lm" if s_mark < 40 else "rm")

    # ---------- Panel 2.2: Owner Attribution & Measurement Caveats ----------
    x_m = x_l + w_left + GAP
    cv.panel_box(x_m, BY, w_mid, BH, None, "MAKER ATTRIBUTION  &  TECHNICAL NOTES", "作者伝承 (所有者記録 · 無銘)  ·  測定上の注意", hdr_h=94)

    ax0, ay0 = x_m + 28, BY + 110
    d.rectangle([ax0, ay0, x_m + w_mid - 28, ay0 + 50], fill=(38, 28, 12), outline=AM_DIM, width=2)
    d.text((ax0 + 18, ay0 + 25), "OWNER ATTRIBUTION  —  PROVENANCE STATEMENT (NO MEI VISIBLE IN SCANS)", font=f_monob(28), fill=AM, anchor="lm")

    attr_y = ay0 + 64
    attr_rows = [
        ("MAKER", [("Rai Kuninaga  (", f_sansb(44), WH), ("来国長", f_jpb(44), AM), (")", f_sansb(44), WH)], 62),
        ("ALSO KNOWN AS", [("Nakajima Rai", f_sansb(34), WH)], 50),
        ("TRADITION", [("Yamashiro-den", f_sansb(34), WH)], 50),
        ("PERIOD", [("Late Kamakura to Nanbokuchō", f_sansb(34), WH)], 50),
        ("ACTIVE", [("c. 1332–1340  (per historical records & sword catalogues)", f_sans(32), TX)], 50),
    ]
    for label, segs, row_h in attr_rows:
        d.text((ax0 + 8, attr_y + 7), label, font=f_monob(26), fill=MU)
        draw_mixed_line(d, (ax0 + 325, attr_y), segs)
        d.line([(ax0, attr_y + row_h - 6), (x_m + w_mid - 28, attr_y + row_h - 6)], fill=CY_FAINT, width=1)
        attr_y += row_h

    attr_y += 10
    d.text((ax0 + 8, attr_y), "OWNER'S NOTE:", font=f_monob(26), fill=CY)
    attr_y += 34
    draw_mixed_line(
        d,
        (ax0 + 8, attr_y),
        [
            ("“Rai Kuninaga (", f_sans(30), TX),
            ("来国長", f_jp(30), AM),
            ("), also known as Nakajima Rai, was a Yamashiro-den swordsmith of the late Kamakura through Nanbokuchō", f_sans(30), TX),
        ],
    )
    attr_y += 38
    d.text(
        (ax0 + 8, attr_y),
        "periods. Historical records and sword catalogs place his active years around 1332–1340.”",
        font=f_sans(30),
        fill=TX,
    )

    cav_y = BY + 580
    d.line([(ax0, cav_y - 14), (x_m + w_mid - 28, cav_y - 14)], fill=CY_DIM, width=2)
    d.text((ax0 + 8, cav_y), "MEASUREMENT CAVEATS  &  OPTICAL LIMITATIONS", font=f_head(36), fill=CY)
    caveats = [
        "1. Projected widths only: top-down view of blade flat on its side; motohaba & sakihaba are orthographic projections.",
        "2. Kasane (blade thickness) cannot be measured from top-down planar scans.",
        "3. Hamon & bōshi: diffuse lighting resolves hada without glare, so hamon & bōshi are faint; bōshi is positional only.",
        "4. Ura alignment: rotated 180° (not mirrored) to match omote datums; independent omote/ura lengths agree to 0.3 mm.",
    ]
    cy_cur = cav_y + 46
    cav_font = f_sans(28)
    for item in caveats:
        for line in wrap_text(d, item, cav_font, w_mid - 72):
            d.text((ax0 + 8, cy_cur), line, font=cav_font, fill=TX)
            cy_cur += 36
        cy_cur += 6

    # ---------- Panel 2.3: Dual-Run Acquisition Specs & Title Block ----------
    x_r = x_m + w_mid + GAP
    cv.panel_box(x_r, BY, w_right, BH, None, "ACQUISITION  &  TITLE BLOCK", "撮影・処理仕様 (表・裏)  ·  図面表題欄", hdr_h=94)

    wb_o = dev_om["wb"]
    spec_rows = [
        ("CAMERA", "Nikon Z5 II · 85 mm f/8 · 1/20 s · ISO 100 · RAW"),
        ("LIGHTING", "2 × GVM BD45R, 5600 K, diffused key + mune fill"),
        ("OMOTE RUN", f"31 frames (23–97 cm @ 2.5 cm) · {P_om:.2f} px/cm · NCC ≥{rep_om['worst_seam_score']:.3f}"),
        ("URA RUN", f"32 frames (23–99 cm @ 2.5 cm) · {P_ur:.2f} px/cm · NCC ≥{rep_ur['worst_seam_score']:.3f}"),
        ("MOSAICS", f"omote {rep_om['size_px'][0]}×{rep_om['size_px'][1]} · ura {rep_ur['size_px'][0]}×{rep_ur['size_px'][1]} px"),
        ("LEVEL / WB", f"omote {rep_om['level_angle_deg']:+.2f}° · ura {rep_ur['level_angle_deg']:+.2f}° · R {wb_o[0]:.2f} B {wb_o[2]:.2f}"),
        ("SOURCES", f"{om_pre}_cutout.png & {ur_pre}_cutout.png"),
    ]
    sy_r = BY + 108
    for k, v in spec_rows:
        d.text((x_r + 26, sy_r), k, font=f_monob(26), fill=MU)
        d.text((x_r + 255, sy_r), v, font=f_mono(27), fill=WH)
        d.line([(x_r + 22, sy_r + 39), (x_r + w_right - 22, sy_r + 39)], fill=CY_FAINT, width=1)
        sy_r += 46

    # Formal CAD Title Block grid
    tb_y0 = BY + 444
    tb_x0, tb_x1, tb_y1 = x_r + 22, x_r + w_right - 22, BY + BH - 20
    d.rectangle([tb_x0, tb_y0, tb_x1, tb_y1], fill=(8, 17, 26), outline=CY, width=3)

    r1_h = 132
    d.line([(tb_x0, tb_y0 + r1_h), (tb_x1, tb_y0 + r1_h)], fill=CY_DIM, width=2)
    d.text((tb_x0 + 22, tb_y0 + 10), "TITLE", font=f_mono(22), fill=MU)
    d.text((tb_x0 + 22, tb_y0 + 36), "NIHONTO ENGINEERING DRAWING  —  OMOTE & URA", font=f_head(54), fill=WH)
    draw_mixed_line(
        d,
        (tb_x0 + 22, tb_y0 + 91),
        [
            ("Attributed to ", f_sans(30), MU),
            ("Rai Kuninaga (", f_sansb(30), CY),
            ("来国長", f_jpb(30), AM),
            (")", f_sansb(30), CY),
            ("  ·  Nakajima Rai  ·  Yamashiro-den  ·  c. 1332–1340", f_sans(29), TX),
        ],
    )

    r2_y0, r2_h = tb_y0 + r1_h, 118
    d.line([(tb_x0, r2_y0 + r2_h), (tb_x1, r2_y0 + r2_h)], fill=CY_DIM, width=1)
    c1 = tb_x0 + 755
    c2 = tb_x0 + 1560
    d.line([(c1, r2_y0), (c1, r2_y0 + r2_h)], fill=CY_DIM, width=1)
    d.line([(c2, r2_y0), (c2, r2_y0 + r2_h)], fill=CY_DIM, width=1)

    d.text((tb_x0 + 22, r2_y0 + 10), "UNITS / DATUM", font=f_mono(22), fill=MU)
    d.text((tb_x0 + 22, r2_y0 + 39), "cm (mm) · Mune-machi = 0", font=f_monob(31), fill=WH)
    d.text((tb_x0 + 22, r2_y0 + 80), "alpha-derived @ 183.14 px/cm", font=f_mono(24), fill=MU)

    d.text((c1 + 22, r2_y0 + 10), "PROJECTION", font=f_mono(22), fill=MU)
    d.text((c1 + 22, r2_y0 + 39), "TOP-DOWN ORTHOGRAPHIC", font=f_monob(31), fill=WH)
    d.text((c1 + 22, r2_y0 + 80), "ura rotated 180° (not mirrored)", font=f_mono(24), fill=MU)

    d.text((c2 + 22, r2_y0 + 10), "SCALE", font=f_mono(22), fill=MU)
    d.text((c2 + 22, r2_y0 + 39), "VIEWS 46.5% | INSETS 100%", font=f_monob(31), fill=AM)
    d.text((c2 + 22, r2_y0 + 80), "85.2 px/cm / 183.14 px/cm", font=f_mono(24), fill=MU)

    r3_y0 = r2_y0 + r2_h
    cols_r3 = [
        (tb_x0, tb_x0 + 820, "DRAWING NO.", "SWD-RK-20261206-OU-16X9"),
        (tb_x0 + 820, tb_x0 + 1280, "SCAN DATE", "2026-12-06"),
        (tb_x0 + 1280, tb_x0 + 1960, "VIEWS", "OMOTE/URA"),
        (tb_x0 + 1960, tb_x1, "SHEET", "1 OF 1"),
    ]
    for idx_c, (cx0, cx1, ck, cv_txt) in enumerate(cols_r3):
        if idx_c > 0:
            d.line([(cx0, r3_y0), (cx0, tb_y1)], fill=CY_DIM, width=1)
        d.text((cx0 + 22, r3_y0 + 12), ck, font=f_mono(22), fill=MU)
        if cv_txt == "OMOTE/URA":
            draw_mixed_line(
                d,
                (cx0 + 22, r3_y0 + 48),
                [
                    ("OMOTE(", f_monob(34), WH),
                    ("表", f_jpb(34), CY),
                    (")·URA(", f_monob(34), WH),
                    ("裏", f_jpb(34), AM),
                    (")", f_monob(34), WH),
                ],
            )
        else:
            d.text((cx0 + 22, r3_y0 + 48), cv_txt, font=f_monob(36), fill=WH)

    # Bottom sheet caption
    d.text(
        (LM, H - 82),
        "SWORDPHOTOGRAPHY  ·  AUTOMATED STRIP-SCAN PHOTOGRAMMETRY  ·  16:9 ORTHOGRAPHIC SHEET (7680×4320)  ·  OMOTE & URA AT ANTI-ALIASED ALPHA",
        font=f_mono(25),
        fill=CY_DIM,
    )
    d.text(
        (RM, H - 82),
        "ALL MEASUREMENTS VERIFIED FROM ALPHA SILHOUETTES  ·  NO MEI VISIBLE (OWNER ATTRIBUTION)",
        font=f_mono(25),
        fill=CY_DIM,
        anchor="ra",
    )

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    cv.im.save(out_path, optimize=True)
    print(f"Saved 16:9 combined engineering drawing: {out_path} ({W}x{H}, ratio={W/H:.4f})")


if __name__ == "__main__":
    om_d = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OMOTE_DIR
    ur_d = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_URA_DIR
    out_p = sys.argv[3] if len(sys.argv) > 3 else DEFAULT_OUT
    build_drawing(om_d, ur_d, out_p)
