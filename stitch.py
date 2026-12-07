"""Stitch the centre strips of a scan run into one image of the object.

    python stitch.py runs                    list the runs found, newest first (JSON)
    python stitch.py info RUN_LOG            what a run contains: frames, interval, range (JSON)
    python stitch.py RUN_LOG [options]       stitch it

Options (all optional; defaults come from the run itself). Positions and lengths are in
the run's own unit: tape cm for runs logged with target_tape_cm, ruler inches for older
runs logged with target_inch.
    --from X --to X         range of frame centres to use (default: the whole run)
    --end X                 the least the outer strips reach past the first/last frame centre
                            (default: half the interval). They reach further on their own when
                            the object extends further in the end frames (end_used in the report).
    --blend X               cross-fade width at each seam (default: 1/4" (0.635 cm) or a
                            quarter of the interval, whichever is smaller)
    --margin X              space kept around the object when cropping (default 1/4" = 0.635 cm)
    --out PATH              output path without extension (default: next to the log,
                            stitched_<from>-<to>cm or ..in)
    --note TEXT             added to the caption's title, e.g. "ura side"

How it works
- The interval between shots is read from the log (target_tape_cm, or target_inch). Each frame
  contributes the strip around its own centre column, and neighbouring strips meet
  halfway between the two frame centres, so the strip width always equals the
  interval: no gaps, and the narrowest strips the run allows.
- Frames are placed by registering neighbours on the object itself, not by the
  ruler or slider positions: the object sits above the bed, closer to the camera, so
  it is magnified more than the ruler. A coarse phase correlation of the whole frames
  finds the shift whatever the lens or interval; template matching on the object then
  refines it (x and y) to sub-pixel.
- The object is found as the bright area against the black velvet.
- Gain matching: a polished object reflects the lights differently from each camera
  position, so neighbouring frames can show the same steel a few percent brighter or darker,
  which shows as bands at every seam. At each seam the two frames' brightness ratio is
  measured row by row; each strip's gain ramps from its left seam to its right so both sides
  meet halfway. The report lists each seam's brightness_step_stops. --no-gain-match turns it off.
- Levelling and crop: the object is the bright connected area in the registration band (a
  ruler or gray card beside it is separate). The result is rotated so the object's centre line
  is horizontal (the slider is rarely exactly parallel to it; level_angle_deg in the report;
  --no-level turns it off), then cropped to the object plus --margin, pulled in so the margin
  holds no other object. uncovered_px counts crop pixels no frame covered (should be 0).
- Stitch one object at a time. Objects at different heights are magnified
  differently (on 2026-10-25: box top ~529 px/in, gray card on the bed ~513 px/in),
  and a seam over mostly background matches poorly; such seams are listed in the
  report as weak_seams (score below WEAK_SEAM_SCORE).

- Cutout: OUT_cutout.png is the same crop with the background made transparent (RGBA). The outline
  goes on the strongest edge between surely-steel and surely-velvet pixels (a watershed on log
  brightness), so a dark mune face stays whole and the glow around a bright tip stays out. Holes
  that show velvet (a nakago's mekugi-ana) stay transparent and are counted in
  cutout_see_through_holes; the outline is smoothed and anti-aliased, and edge pixels take the
  steel's colour, so there's no dark fringe on a light background. --no-cutout skips it.

- Presentation: the cutout with a two-line caption under it (run, frames and interval, lens and
  exposure, white balance source; overall length, greatest width, scale, seam quality) as
  OUT_transparent.png (grey text), OUT_black.png (white text) and OUT_white.png (black text), plus
  OUT_caption.png, the caption alone on transparency, to use as a layer.

Writes OUT_cutout.png, OUT_transparent.png, OUT_black.png, OUT_white.png, OUT_caption.png,
OUT.tif (full resolution), OUT_preview.jpg (quarter size), OUT_seams.jpg (400 px full-resolution
crops centred on each seam) and OUT_report.json.
"""
import argparse
import csv
import glob
import json
import os
import re
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RUN_DIRS = [r"c:\images\*", os.path.join(HERE, "scan", "*")]
OBJECT_THRESHOLD = 20         # grey level separating the object (dark grain dips to ~50) from black velvet (~3)
COARSE_SCALE = 4              # downsampling for the coarse shift
SEARCH_PX = 60                # refine search window around the coarse shift, each way (full resolution)
MIN_OVERLAP_PX = 300          # least shared object width two neighbours need to be registered
WEAK_SEAM_SCORE = 0.6         # below this the match is unreliable (e.g. mostly background between objects)
GAIN_WINDOW_PX = 200         # half-width of the window around each seam where brightness is compared
GAIN_SIGMA_ROWS = 25          # vertical smoothing of the per-row gain at each seam
GAIN_LIMIT = 0.5              # largest gain correction allowed at a seam, in stops
CUTOUT_LOOSE_THRESHOLD = 22   # cutout: pixels well clear of anything above this are velvet (velvet ~5-20, darkest steel ~30-50)
CUTOUT_SURE_STEP = 20         # cutout seeds: this far above the local velvet is surely object...
CUTOUT_SEED_SHARE = 0.35      # ...and at least this share of the brightest steel within CUTOUT_REACH_PX
CUTOUT_REACH_PX = 8
CUTOUT_VELVET_STEP = 6        # ...and less than this above it surely velvet; the outline goes on the strongest edge between
CUTOUT_FIBRE_PX = 2           # velvet fibres up to ~2x this wide that touch the outline are dropped from the cutout
CUTOUT_SMOOTH_PX = 2.0        # outline smoothing (Gaussian sigma): removes pixel-scale bumps, keeps the shape
CAPTION_FONT = r"C:\Windows\Fonts\arial.ttf"   # falls back to Pillow's default font if missing
CAPTION_DIV = 110             # caption font height = image width / this
CUTOUT_SPECK_PX = 50         # holes smaller than this are always filled (dark specks on the steel)
OBJECT_COL_SHARE = 0.10      # a column shows the object if this share of the object rows is brighter than OBJECT_THRESHOLD


# --- Runs -------------------------------------------------------------------

# Log columns and length of 1/4" for each unit a run can be logged in.
UNITS = {
    "cm": {"target": "target_tape_cm", "actual": "actual_tape_cm", "suffix": "cm", "quarter_inch": 0.635,
           "ruler_top": 0.68},        # metric tape: below ~73% of the frame height with the 85 mm lens (2026-12-06); was ~58% before

    "inch": {"target": "target_inch", "actual": "actual_inch", "suffix": "in", "quarter_inch": 0.25,
             "ruler_top": 0.72},       # inch ruler along the bottom edge

}


def log_unit(rows):
    return "cm" if rows and "target_tape_cm" in rows[0] else "inch"


def read_log(log_path):
    with open(log_path, newline="") as f:
        return list(csv.DictReader(f))


def preview_path(log_path, row):
    path = row["preview"]
    base = os.path.dirname(os.path.abspath(log_path))
    for candidate in (path, os.path.join(base, os.path.basename(path)), os.path.join(HERE, path)):
        if os.path.exists(candidate):
            return candidate
    return None


def run_info(log_path):
    rows = read_log(log_path)
    unit = log_unit(rows)
    col = UNITS[unit]
    targets = [float(r[col["target"]]) for r in rows]
    actual = [float(r[col["actual"]]) for r in rows]
    steps = [abs(b - a) for a, b in zip(targets, targets[1:])]
    interval = float(np.median(steps)) if steps else None
    # The last step can be shorter (the stop is always included); anything else is irregular.
    irregular = [round(s, 3) for s in steps[:-1] if interval and abs(s - interval) > 0.01]
    missing = [r["shot"] for r in rows if not preview_path(log_path, r)]
    return {
        "log": os.path.abspath(log_path),
        "run": os.path.basename(os.path.dirname(os.path.abspath(log_path))),
        "shots": len(rows),
        "unit": unit,
        f"interval_{unit}": interval,
        "irregular_steps": irregular,
        f"range_{unit}": [min(targets), max(targets)] if targets else None,
        "frames": [{"shot": r["shot"], f"target_{unit}": t, f"actual_{unit}": a, "note": r.get("note", "")}
                   for r, t, a in zip(rows, targets, actual)],
        "missing_previews": missing,
        "stitched": sorted(os.path.basename(p) for p in
                           glob.glob(os.path.join(os.path.dirname(os.path.abspath(log_path)), "stitched*.tif"))),
    }


def list_runs():
    logs = []
    for pattern in RUN_DIRS:
        logs += glob.glob(os.path.join(pattern, "scan_log.csv"))
    logs.sort(key=os.path.getmtime, reverse=True)
    runs = []
    for log in logs:
        info = run_info(log)
        u = info["unit"]
        runs.append({k: info[k] for k in ("run", "log", "shots", "unit", f"interval_{u}", f"range_{u}", "stitched")})
    return runs


# --- Registration -----------------------------------------------------------

def frame_object_rows(gray, ruler_top):
    """Rows of the object in one frame: the lowest bright run above the ruler (anything else on
    the bed, such as a gray card, lies above the object). None if no run is tall enough."""
    h, w = gray.shape
    band = gray[:, w // 3: 2 * w // 3]
    bright = (np.median(band, axis=1) > OBJECT_THRESHOLD).astype(np.int8)
    bright[int(h * ruler_top):] = 0
    runs, start = [], None
    for y, b in enumerate(bright):
        if b and start is None:
            start = y
        if (not b or y == h - 1) and start is not None:
            end = y if not b else y + 1
            if end - start >= h // 20:
                runs.append((start, end))
            start = None
    return runs[-1] if runs else None


def object_rows(grays, ruler_top):
    """Rows covered by the object in any frame (a curved object, such as a blade with sori,
    sits at different heights along its length)."""
    found = [r for r in (frame_object_rows(g, ruler_top) for g in grays) if r]
    if not found:
        return 0, int(grays[0].shape[0] * ruler_top)   # no clear object: everything above the ruler
    return min(r[0] for r in found), max(r[1] for r in found)


def object_cols(gray, rows):
    """Columns where the object shows somewhere within `rows`."""
    share = (gray[rows[0]:rows[1]] > OBJECT_THRESHOLD).mean(axis=0)
    return np.where(share > OBJECT_COL_SHARE)[0]


def coarse_shift(a, b, rows):
    """Whole-object shift from phase correlation of downsampled frames."""
    s = COARSE_SCALE
    a_small = cv2.resize(a[rows[0]:rows[1]], None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_AREA)
    b_small = cv2.resize(b[rows[0]:rows[1]], None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_AREA)
    window = cv2.createHanningWindow(a_small.shape[::-1], cv2.CV_32F)
    (sx, sy), response = cv2.phaseCorrelate(np.float32(b_small), np.float32(a_small), window)
    return sx * s, sy * s, response


def refine_shift(a, b, coarse, rows):
    """Template matching on the object around the coarse shift.

    Returns (dx, dy, score): a pixel at (x, y) in A is at (x - dx, y - dy) in B.
    """
    h, w = a.shape
    cdx, cdy = coarse
    # Columns of A that B also sees, and where A shows the object.
    ov0, ov1 = int(max(0, cdx)) + SEARCH_PX, int(min(w, w + cdx)) - SEARCH_PX
    obj = object_cols(a, rows)
    lo, hi = max(ov0, obj.min() + 20 if obj.size else ov0), min(ov1, obj.max() - 20 if obj.size else ov1)
    if hi - lo < MIN_OVERLAP_PX:
        raise ValueError(f"only {max(0, hi - lo)} px of shared object between neighbours")
    tw = int(min(hi - lo, w // 8))
    x0 = (lo + hi) // 2 - tw // 2
    th = (rows[1] - rows[0]) - 2 * SEARCH_PX
    y0 = rows[0] + SEARCH_PX
    template = a[y0:y0 + th, x0:x0 + tw]
    bx0 = int(round(x0 - cdx)) - SEARCH_PX
    by0 = int(round(y0 - cdy)) - SEARCH_PX
    bx0c, by0c = max(0, bx0), max(0, by0)
    search = b[by0c:by0 + th + 2 * SEARCH_PX, bx0c:bx0 + tw + 2 * SEARCH_PX]
    score = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
    _, peak, _, (px, py) = cv2.minMaxLoc(score)

    def subpixel(values, i):
        if 0 < i < len(values) - 1:
            l, c, r = values[i - 1], values[i], values[i + 1]
            denom = l - 2 * c + r
            return i + (0.5 * (l - r) / denom if denom else 0.0)
        return float(i)

    bx = bx0c + subpixel(score[py, :], px)
    by = by0c + subpixel(score[:, px], py)
    return float(x0 - bx), float(y0 - by), float(peak)


# --- Stitching --------------------------------------------------------------

def warp_cols(im, ox, oy, left, top, c0, c1, height):
    """Canvas columns c0..c1 of a frame placed at offset (ox, oy)."""
    m = np.float32([[1, 0, ox - left - c0], [0, 1, oy - top]])
    return cv2.warpAffine(im, m, (c1 - c0, height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                          borderValue=(0, 0, 0))


def smooth_rows(num, den, sigma):
    k = cv2.getGaussianKernel(int(sigma * 6) | 1, sigma).ravel()
    n = np.convolve(num, k, "same")
    d = np.convolve(den, k, "same")
    return np.where(d > 1e-3, n / np.maximum(d, 1e-6), 0.0)


def seam_log_gain(a, b):
    """Per-row log2 brightness ratio b/a over the object pixels both crops show.

    A shiny object reflects the lights differently from each camera position, so the same
    point can be brighter in one frame than its neighbour; this measures by how much."""
    ga = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gb = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY).astype(np.float32)
    ok = (ga > 2 * OBJECT_THRESHOLD) & (gb > 2 * OBJECT_THRESHOLD) & (ga < 250) & (gb < 250)
    lr = np.where(ok, np.log2(np.maximum(gb, 1) / np.maximum(ga, 1)), 0)
    num, den = lr.sum(axis=1), ok.sum(axis=1).astype(np.float64)
    row = smooth_rows(num, den, GAIN_SIGMA_ROWS)
    # Rows with little object (edges, background) fall back to the seam's overall ratio.
    overall = float(np.median(lr[ok])) if ok.any() else 0.0
    conf = smooth_rows(den, np.ones_like(den), GAIN_SIGMA_ROWS) / max(1, a.shape[1])
    w = np.clip(conf / 0.3, 0, 1)
    return np.clip(w * row + (1 - w) * overall, -GAIN_LIMIT, GAIN_LIMIT), overall


def main_object_mask(gray, band):
    """Mask of the bright connected area overlapping `band` the most (None if nothing)."""
    s = 8
    m = (gray > 2 * OBJECT_THRESHOLD).astype(np.uint8) * 255
    small = (cv2.resize(m, None, fx=1 / s, fy=1 / s, interpolation=cv2.INTER_AREA) > 127).astype(np.uint8)
    small = cv2.morphologyEx(small, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab = cv2.connectedComponents(small)
    if n < 2:
        return None
    band_s = cv2.resize(band, (small.shape[1], small.shape[0]), interpolation=cv2.INTER_NEAREST)
    overlap = np.bincount(lab[band_s > 0].ravel(), minlength=n)
    overlap[0] = 0
    k = int(np.argmax(overlap))
    if overlap[k] == 0:
        return None
    big = cv2.resize((lab == k).astype(np.uint8), (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_NEAREST)
    return big & (gray > 2 * OBJECT_THRESHOLD).astype(np.uint8)


def clear_margins(gray, obj, y0, y1, x0, x1, top, bottom, gap=12, min_area=400):
    """Pull the crop's top and bottom in so the margin holds no other object (a gray card or a
    ruler next to the object), only background. Small specks (lint) don't count."""
    other = ((gray > 2 * OBJECT_THRESHOLD) & (obj == 0)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(other[y0:y1, x0:x1])
    for k in range(1, n):
        if st[k, cv2.CC_STAT_AREA] < min_area:
            continue
        ky0 = y0 + st[k, cv2.CC_STAT_TOP]
        ky1 = ky0 + st[k, cv2.CC_STAT_HEIGHT]
        if ky1 <= top:                                  # above the object
            y0 = max(y0, min(top, ky1 + gap))
        elif ky0 > bottom:                              # below it
            y1 = min(y1, max(bottom + 1, ky0 - gap))
    return y0, y1


def level_angle(mask):
    """Degrees to rotate (counter-clockwise) so the object's centre line is horizontal."""
    xs, ys = [], []
    for x in range(0, mask.shape[1], 25):
        col = np.where(mask[:, x] > 0)[0]
        if col.size > 20:
            xs.append(x); ys.append((col.min() + col.max()) / 2)
    if len(xs) < 10:
        return 0.0
    slope = np.polyfit(xs, ys, 1)[0]
    return float(np.degrees(np.arctan(slope)))


def rotate_all(canvas, covered, obj, angle):
    """Rotate canvas and masks by `angle` degrees, growing the canvas so nothing is cut."""
    h, w = covered.shape
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    c, s_ = abs(M[0, 0]), abs(M[0, 1])
    nw, nh = int(np.ceil(w * c + h * s_)), int(np.ceil(w * s_ + h * c))
    M[0, 2] += nw / 2 - w / 2
    M[1, 2] += nh / 2 - h / 2
    rc = cv2.warpAffine(canvas, M, (nw, nh), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_CONSTANT)
    rv = cv2.warpAffine(covered, M, (nw, nh), flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT)
    ro = cv2.warpAffine(obj, M, (nw, nh), flags=cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT)
    return rc, rv, ro, M


def cutout(image, obj):
    """The object over a transparent background, as BGRA, plus the number of see-through holes
    left transparent (None if there's no object).

    The outline is put on the strongest edge between surely-object and surely-velvet pixels
    (a watershed on log brightness). No single brightness level separates them: next to the bright
    kissaki the velvet glows at 20-45, as bright as a dark mune face elsewhere (30-50, on velvet at
    10-20). But the real outline is always the sharpest step, a mune face dropping to velvet or a
    glow ramp rising into steel; on log brightness a dark-to-black step counts as much as a
    bright-to-dark one. Seeds: object = more than CUTOUT_SURE_STEP above the local velvet and at
    least CUTOUT_SEED_SHARE of the brightest steel nearby (the piece holding most of `obj`, the
    stitch's object); velvet = less than CUTOUT_VELVET_STEP above
    it. Holes are filled when they are dark steel and left transparent when they show velvet (a
    nakago's mekugi-ana). The outline is then smoothed (bumps of a few pixels are noise, not the
    blade's shape) and alpha is that smooth outline anti-aliased: geometry, not brightness, so dark
    steel stays fully opaque. Edge pixels take the colour of the steel just inside, so no dark
    fringe shows on a light background.
    """
    if obj is None or not obj.any():
        return None, 0
    img = image.astype(np.float32)
    g = cv2.GaussianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32), (0, 0), 1.2)
    ell = lambda r: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))

    # Local velvet level, from pixels that can only be velvet.
    loose = g > CUTOUT_LOOSE_THRESHOLD
    velvet = cv2.dilate(loose.astype(np.uint8), ell(8)) == 0
    den = cv2.GaussianBlur(velvet.astype(np.float32), (0, 0), 25)
    bg = cv2.GaussianBlur(g * velvet, (0, 0), 25) / np.maximum(den, 1e-4)
    bg = np.where(den > 1e-3, bg, float(np.median(g[velvet])) if velvet.any() else 10.0)

    # Seeds.
    # A glow ramp next to bright steel can be far above the velvet too, but it is dim compared with
    # that steel; a wide dark mune face is its own brightest neighbour, so it still qualifies.
    near_max = cv2.dilate(g, ell(CUTOUT_REACH_PX))
    sure = (g > bg + CUTOUT_SURE_STEP) & (g > CUTOUT_SEED_SHARE * near_max)
    sure = cv2.morphologyEx(sure.astype(np.uint8), cv2.MORPH_OPEN, ell(CUTOUT_FIBRE_PX))
    n, lab = cv2.connectedComponents(sure, connectivity=8)
    hits = np.bincount(lab[obj > 0].ravel(), minlength=n)
    hits[0] = 0
    if hits.max() == 0:
        return None, 0
    main = lab == int(np.argmax(hits))
    markers = np.zeros(g.shape, np.int32)
    markers[(g < bg + CUTOUT_VELVET_STEP) | ((lab > 0) & ~main)] = 1     # velvet, and other objects
    markers[main] = 2
    # Watershed on log brightness: OpenCV floods by colour difference between neighbours.
    lg = np.log(g + 5.0)
    lg = ((lg - lg.min()) / max(float(lg.max() - lg.min()), 1e-6) * 255).astype(np.uint8)
    cv2.watershed(cv2.merge([lg, lg, lg]), markers)
    m = (markers == 2).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, ell(1))                    # the watershed's 1 px boundary line

    # Holes: label the background; any part not touching the border is a hole.
    n, lab, st, _ = cv2.connectedComponentsWithStats(1 - m, connectivity=4)
    mean = np.bincount(lab.ravel(), weights=g.ravel().astype(np.float64), minlength=n) / np.maximum(st[:, cv2.CC_STAT_AREA], 1)
    border = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    fill = (mean > OBJECT_THRESHOLD) | (st[:, cv2.CC_STAT_AREA] < CUTOUT_SPECK_PX)
    see_through = ~fill
    fill[border] = see_through[border] = False
    fill[0] = see_through[0] = False
    m |= fill[lab].astype(np.uint8)
    holes = int(see_through.sum())

    # Smooth outline, then anti-alias it.
    m = (cv2.GaussianBlur(m.astype(np.float32), (0, 0), CUTOUT_SMOOTH_PX) > 0.5).astype(np.uint8)
    alpha = np.clip(cv2.GaussianBlur(m.astype(np.float32), (0, 0), 0.7), 0, 1)
    alpha[alpha < 0.02] = 0
    # Colour near the edge: the steel 2 px inside, carried outward (normalised blur).
    inner = cv2.erode(m, ell(2)).astype(np.float32)
    den = cv2.GaussianBlur(inner, (0, 0), 1.5)
    F = cv2.GaussianBlur(img * inner[..., None], (0, 0), 1.5) / np.maximum(den, 1e-4)[..., None]
    edge = (inner == 0) & (alpha > 0) & (den > 1e-3)
    col = img.copy()
    col[edge] = F[edge]
    col[alpha == 0] = 0
    out = np.dstack([np.clip(col + 0.5, 0, 255).astype(np.uint8), (alpha * 255 + 0.5).astype(np.uint8)])
    return out, holes


def object_measurements(alpha, px_per_unit):
    """Overall length and greatest width of the cut-out object, in run units."""
    m = alpha > 128
    cols = np.where(m.any(axis=0))[0]
    if cols.size == 0:
        return None, None
    length = (cols.max() - cols.min() + 1) / px_per_unit
    widths = [np.ptp(np.where(m[:, x])[0]) + 1 for x in cols[::10] if m[:, x].any()]
    return round(float(length), 2), round(float(max(widths)) / px_per_unit, 2)


def caption_lines(report, run_dir, length, width, note=None):
    """Two short lines describing the run and the result, for the presentation images.
    `note` (e.g. "ura side") is added to the title."""
    unit = report["unit"]; sfx = UNITS[unit]["suffix"]
    name = os.path.basename(os.path.normpath(run_dir))
    m = re.match(r"(?:Scan )?(\d{4}-\d{2}-\d{2})[ T](\d{2})-(\d{2})", name)
    title = f"Scan {m.group(1)} {m.group(2)}:{m.group(3)}" if m else name
    if note:
        title += f" — {note}"
    cam = ""
    dev_path = os.path.join(run_dir, "dev_report.json")
    if os.path.exists(dev_path):
        with open(dev_path) as f:
            dev = json.load(f)
        fr = dev.get("frames", [{}])[0]
        parts = []
        if fr.get("focal_mm"):
            parts.append(f"{fr['focal_mm']:g} mm")
        if fr.get("shutter"):
            parts.append(f"{fr['shutter']} s f/{fr['f']:g} ISO {fr['iso']}")
        if dev.get("wb_source"):
            parts.append(f"white balance from {dev['wb_source']}")
        cam = ", ".join(parts)
    n = len(report["frames"])
    line1 = f"{title}   \u00b7   {n} frames every {report[f'interval_{unit}']:g} {sfx}" + (f", {cam}" if cam else "")
    seams = report["seams"]
    step = max(abs(x.get("brightness_step_stops", 0.0)) for x in seams) if seams else 0.0
    size = []
    if length:
        size.append(f"overall length {length:.1f} {sfx}")
    if width:
        size.append(f"greatest width {width:.2f} {sfx}")
    size.append(f"{report[f'object_px_per_{unit}']:.0f} px/{sfx}")
    line2 = "   \u00b7   ".join(size) + f"   \u00b7   {len(seams)} seams, worst match {report['worst_seam_score']:.3f}, " \
            f"largest brightness step {step:.2f} stop"
    return [line1, line2]


def write_presentations(out, cut, lines):
    """The cutout with a caption under it: transparent (grey text), on black (white text), on
    white (black text), and the caption alone on transparency (a layer for Photoshop)."""
    from PIL import Image, ImageDraw, ImageFont
    h, w = cut.shape[:2]
    size = max(24, w // CAPTION_DIV)
    try:
        font = ImageFont.truetype(CAPTION_FONT, size)
    except OSError:
        font = ImageFont.load_default(size=size)
    pad = size
    band = pad + int(size * 1.5) * len(lines) + pad
    rgba = Image.fromarray(cv2.cvtColor(cut, cv2.COLOR_BGRA2RGBA))
    written = []
    for suffix, bg, fg in (("transparent", None, (128, 128, 128, 255)),
                           ("black", (0, 0, 0, 255), (255, 255, 255, 255)),
                           ("white", (255, 255, 255, 255), (0, 0, 0, 255))):
        canvas = Image.new("RGBA", (w, h + band), bg or (0, 0, 0, 0))
        if bg:
            canvas.alpha_composite(rgba, (0, 0))
        else:
            canvas.paste(rgba, (0, 0))
        draw = ImageDraw.Draw(canvas)
        for i, line in enumerate(lines):
            draw.text((pad, h + pad + i * int(size * 1.5)), line, fill=fg, font=font)
        path = f"{out}_{suffix}.png"
        canvas.save(path, compress_level=3)
        written.append(path)
    layer = Image.new("RGBA", (w, h + band), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    for i, line in enumerate(lines):
        draw.text((pad, h + pad + i * int(size * 1.5)), line, fill=(128, 128, 128, 255), font=font)
    layer.save(f"{out}_caption.png", compress_level=3)
    written.append(f"{out}_caption.png")
    return written


def seam_montage(image, seam_xs, half=200):
    crops = []
    for x in seam_xs:
        x = int(round(x))
        crop = image[:, max(0, x - half):x + half]
        if crop.shape[1] < 2 * half:
            crop = cv2.copyMakeBorder(crop, 0, 0, 0, 2 * half - crop.shape[1], cv2.BORDER_CONSTANT)
        crops.append(cv2.copyMakeBorder(crop, 0, 0, 4, 4, cv2.BORDER_CONSTANT, value=(255, 255, 255)))
    return np.hstack(crops) if crops else None


def stitch(log_path, first=None, last=None, end=None, blend=None, margin=None, out=None, match_gain=True,
           level=True, make_cutout=True, note=None):
    info = run_info(log_path)
    unit = info["unit"]
    col = UNITS[unit]
    sfx = col["suffix"]
    interval = info[f"interval_{unit}"]
    if not interval:
        raise SystemExit("the run has fewer than two shots")
    first = info[f"range_{unit}"][0] if first is None else first
    last = info[f"range_{unit}"][1] if last is None else last
    end = interval / 2 if end is None else end
    blend = min(col["quarter_inch"], interval / 4) if blend is None else blend
    margin = col["quarter_inch"] if margin is None else margin

    rows_log = [r for r in read_log(log_path) if first - 1e-6 <= float(r[col["target"]]) <= last + 1e-6]
    rows_log.sort(key=lambda r: float(r[col["target"]]))
    if len(rows_log) < 2:
        raise SystemExit(f"need at least two frames between {first:g} and {last:g} {sfx}")
    frames = []
    for r in rows_log:
        path = preview_path(log_path, r)
        if not path:
            raise SystemExit(f"preview for shot {r['shot']} not found: {r['preview']}")
        frames.append({"shot": r["shot"], "pos": float(r[col["actual"]]), "target": float(r[col["target"]]),
                       "path": path})
    out = out or os.path.join(os.path.dirname(os.path.abspath(log_path)), f"stitched_{first:g}-{last:g}{sfx}")

    images = [cv2.imread(fr["path"], cv2.IMREAD_COLOR) for fr in frames]
    grays = [cv2.cvtColor(im, cv2.COLOR_BGR2GRAY) for im in images]
    h, w = grays[0].shape
    mid = len(frames) // 2
    rows = object_rows(grays, col["ruler_top"])

    offsets, seams = [(0.0, 0.0)], []
    for i in range(len(frames) - 1):
        d_pos = frames[i + 1]["pos"] - frames[i]["pos"]
        cdx, cdy, response = coarse_shift(grays[i], grays[i + 1], rows)
        try:
            dx, dy, score = refine_shift(grays[i], grays[i + 1], (cdx, cdy), rows)
        except ValueError as e:
            raise SystemExit(f'cannot register shots {frames[i]["shot"]} and {frames[i + 1]["shot"]} '
                             f'({frames[i]["target"]:g} and {frames[i + 1]["target"]:g} {sfx}): {e}. '
                             "The interval may be too wide for the frame, or the object doesn't reach "
                             "into both frames: narrow the range with --from/--to.")
        offsets.append((offsets[-1][0] + dx, offsets[-1][1] + dy))
        seams.append({"shots": [frames[i]["shot"], frames[i + 1]["shot"]],
                      f"positions_{unit}": [frames[i]["pos"], frames[i + 1]["pos"]],
                      "dx_px": round(dx, 2), "dy_px": round(dy, 2),
                      "coarse_px": [round(cdx, 1), round(cdy, 1)], "coarse_response": round(response, 3),
                      "score": round(score, 4), f"px_per_{unit}": round(dx / d_pos, 2)})
    px_per_unit = float(np.median([abs(s[f"px_per_{unit}"]) for s in seams]))
    if offsets[-1][0] < offsets[0][0]:
        # The object moves the other way through the frame (e.g. the metric tape reads right to
        # left): lay the frames out in canvas order. Offsets are absolute, so they stay valid.
        images, offsets, frames, seams = images[::-1], offsets[::-1], frames[::-1], seams[::-1]

    # Strips: each frame's centre column +/- halfway to its neighbours; the outer strips
    # reach `end` (run units) past the first and last centres.
    centres = [w / 2 + ox for ox, _ in offsets]
    blend_px = blend * px_per_unit
    # The outer strips reach at least `end` past the end centres, and further when the object
    # does: as far as it shows in the end frames plus the crop margin, within the frame.
    max_end_px = w / 2 - blend_px - 2

    def needed_end_px(im, left_side):
        """How far the object reaches past the frame centre towards that side: the run of object
        columns starting at the centre (gaps under half a unit allowed), so something else
        near the frame's edge doesn't count."""
        cols = object_cols(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), rows)
        c = w / 2
        sel = cols[cols <= c][::-1] if left_side else cols[cols >= c]
        if sel.size == 0:
            return 0.0
        gap = 0.5 * px_per_unit
        if abs(sel[0] - c) > gap:                   # the object doesn't reach the centre on this side
            return 0.0
        edge = sel[0]
        for x in sel[1:]:
            if abs(x - edge) > gap:
                break
            edge = x
        extent = (c - edge) if left_side else (edge - c)
        return extent + margin * px_per_unit + blend_px

    end_l_px = min(max(end * px_per_unit, needed_end_px(images[0], True)), max_end_px)
    end_r_px = min(max(end * px_per_unit, needed_end_px(images[-1], False)), max_end_px)
    bounds = [centres[0] - end_l_px] + [(a + b) / 2 for a, b in zip(centres, centres[1:])] + [centres[-1] + end_r_px]
    min_oy, max_oy = min(o[1] for o in offsets), max(o[1] for o in offsets)
    left = int(np.floor(bounds[0] - blend_px))
    width = int(np.ceil(bounds[-1] + blend_px)) - left
    top = int(np.floor(min_oy))
    height = h + int(np.ceil(max_oy - min_oy)) + 1
    acc = np.zeros((height, width, 3), np.float32)
    wsum = np.zeros((height, width, 1), np.float32)     # per pixel: frames don't all cover every row
    xs = np.arange(width, dtype=np.float32) + left

    # Gain matching: at each seam, meet halfway between the two frames' brightness, row by row;
    # across each strip the gain ramps from its left seam's value to its right seam's.
    n = len(images)
    seam_gain = []
    for j in range(n - 1):
        sx = int(round(bounds[j + 1] - left))
        c0, c1 = max(0, sx - GAIN_WINDOW_PX), min(width, sx + GAIN_WINDOW_PX)
        a = warp_cols(images[j], *offsets[j], left, top, c0, c1, height)
        b = warp_cols(images[j + 1], *offsets[j + 1], left, top, c0, c1, height)
        lg, overall = seam_log_gain(a, b) if match_gain else (np.zeros(height), 0.0)
        seam_gain.append(lg)
        seams[j]["brightness_step_stops"] = round(overall, 3)
    zero = np.zeros(height)
    gains_l = [-(seam_gain[i - 1] / 2) if i > 0 else None for i in range(n)]
    gains_r = [seam_gain[i] / 2 if i < n - 1 else None for i in range(n)]
    for i in range(n):
        if gains_l[i] is None:
            gains_l[i] = gains_r[i] if gains_r[i] is not None else zero
        if gains_r[i] is None:
            gains_r[i] = gains_l[i]

    for i, (im, (ox, oy)) in enumerate(zip(images, offsets)):
        lo, hi = bounds[i], bounds[i + 1]
        if i == 0:
            ramp_lo = (xs >= lo).astype(np.float32)
        else:
            ramp_lo = np.clip((xs - (lo - blend_px / 2)) / blend_px, 0, 1)
        if i == len(images) - 1:
            ramp_hi = (xs <= hi).astype(np.float32)
        else:
            ramp_hi = np.clip(((hi + blend_px / 2) - xs) / blend_px, 0, 1)
        weight = (ramp_lo * ramp_hi).astype(np.float32)
        cols = np.where(weight > 0)[0]
        c0, c1 = cols.min(), cols.max() + 1
        m = np.float32([[1, 0, ox - left - c0], [0, 1, oy - top]])
        piece = cv2.warpAffine(im, m, (c1 - c0, height), flags=cv2.INTER_LANCZOS4,
                               borderMode=cv2.BORDER_CONSTANT).astype(np.float32)
        t = np.clip((xs[c0:c1] - lo) / max(1e-6, hi - lo), 0, 1)
        log_gain = (1 - t)[None, :] * gains_l[i][:, None] + t[None, :] * gains_r[i][:, None]
        piece *= np.exp2(log_gain)[..., None].astype(np.float32)
        cover = cv2.warpAffine(np.ones((h, w), np.float32), m, (c1 - c0, height), flags=cv2.INTER_NEAREST,
                               borderMode=cv2.BORDER_CONSTANT)
        wpx = (cover * weight[None, c0:c1])[..., None]
        acc[:, c0:c1] += piece * wpx
        wsum[:, c0:c1] += wpx
    canvas = np.clip(acc / np.maximum(wsum, 1e-6), 0, 255).astype(np.uint8)
    covered = (wsum[..., 0] > 1e-3).astype(np.uint8)
    del acc, wsum

    # The object: the bright connected area that best fills the registration band of each strip
    # (so a ruler or a gray card beside it doesn't count).
    g = cv2.cvtColor(canvas, cv2.COLOR_BGR2GRAY)
    band = np.zeros_like(covered)
    for i, (_, oy) in enumerate(offsets):
        bx0, bx1 = int(max(0, bounds[i] - left)), int(min(width, bounds[i + 1] - left))
        band[int(max(0, rows[0] + oy - top)):int(rows[1] + oy - top), bx0:bx1] = 1
    obj = main_object_mask(g, band)
    m_px = int(margin * px_per_unit)
    angle = 0.0
    seam_pts = [(b - left, height / 2) for b in bounds[1:-1]]
    if obj is not None and level:
        # Level the object: its centre line (nakago to tip, for a sword) becomes horizontal.
        angle = level_angle(obj)
        canvas, covered, obj, M = rotate_all(canvas, covered, obj, angle)
        seam_pts = [tuple(M @ np.array([x, y, 1.0])) for x, y in seam_pts]
    if obj is not None:
        ys, xs_ = np.where(obj > 0)
        y0, y1 = max(0, ys.min() - m_px), min(canvas.shape[0], ys.max() + 1 + m_px)
        x0, x1 = max(0, xs_.min() - m_px), min(canvas.shape[1], xs_.max() + 1 + m_px)
        y0, y1 = clear_margins(cv2.cvtColor(canvas, cv2.COLOR_BGR2GRAY), obj, y0, y1, x0, x1, ys.min(), ys.max())
    else:
        y0, y1 = 0, height
        x0, x1 = int(bounds[0] - left), int(bounds[-1] - left)
    result = canvas[y0:y1, x0:x1]
    unc = covered[y0:y1, x0:x1] == 0
    uncovered = int(unc.sum())
    uys, uxs = np.where(unc)
    uncovered_bbox = [int(uxs.min()), int(uys.min()), int(uxs.max()) + 1, int(uys.max()) + 1] if uncovered else None
    cut, holes = cutout(result, obj[y0:y1, x0:x1]) if (obj is not None and make_cutout) else (None, 0)
    seam_xs = [x - x0 for x, _ in seam_pts]

    cv2.imwrite(out + ".tif", result)
    cv2.imwrite(out + "_preview.jpg", cv2.resize(result, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA),
                [cv2.IMWRITE_JPEG_QUALITY, 92])
    montage = seam_montage(result, [x for x in seam_xs if 0 <= x < result.shape[1]])
    if montage is not None:
        cv2.imwrite(out + "_seams.jpg", montage, [cv2.IMWRITE_JPEG_QUALITY, 92])
    outputs = [out + ".tif", out + "_preview.jpg", out + "_seams.jpg"]
    length = width = None
    if cut is not None:
        cv2.imwrite(out + "_cutout.png", cut, [cv2.IMWRITE_PNG_COMPRESSION, 3])
        outputs.insert(0, out + "_cutout.png")
        length, width = object_measurements(cut[..., 3], px_per_unit)
    report = {
        "log": os.path.abspath(log_path),
        "unit": unit,
        f"interval_{unit}": interval, f"from_{unit}": first, f"to_{unit}": last,
        f"end_{unit}": end, f"end_used_{unit}": [round(end_l_px / px_per_unit, 2), round(end_r_px / px_per_unit, 2)],
        f"blend_{unit}": blend, f"margin_{unit}": margin,
        "frames": [{"shot": fr["shot"], f"target_{unit}": fr["target"], f"actual_{unit}": fr["pos"],
                    "offset_px": [round(o[0], 2), round(o[1], 2)]} for fr, o in zip(frames, offsets)],
        "seams": seams,
        "worst_seam_score": min(s["score"] for s in seams),
        "weak_seams": [{"shots": s["shots"], f"positions_{unit}": s[f"positions_{unit}"], "score": s["score"]}
                       for s in seams if s["score"] < WEAK_SEAM_SCORE],
        f"object_px_per_{unit}": round(px_per_unit, 2),
        f"drift_px_per_{unit}_y": round(float(np.median([s["dy_px"] / s["dx_px"] for s in seams])) * px_per_unit, 2),
        "object_rows_in_frame": [int(rows[0]), int(rows[1])],
        "level_angle_deg": round(float(angle), 3),
        "uncovered_px": uncovered,
        "uncovered_bbox": uncovered_bbox,                   # [x0, y0, x1, y1] within the output, if any
        "size_px": [int(result.shape[1]), int(result.shape[0])],
        f"size_{unit}": [round(result.shape[1] / px_per_unit, 2), round(result.shape[0] / px_per_unit, 2)],
        "seam_x_px": [round(x, 1) for x in seam_xs],
        "cutout_see_through_holes": holes if cut is not None else None,
        f"object_length_{unit}": length,
        f"object_width_{unit}": width,
        "outputs": outputs,
    }
    if cut is not None:
        lines = caption_lines(report, os.path.dirname(os.path.abspath(log_path)), length, width, note)
        report["caption"] = lines
        outputs.extend(write_presentations(out, cut, lines))
    with open(out + "_report.json", "w") as f:
        json.dump(report, f, indent=2)
    return report


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "runs":
        print(json.dumps(list_runs(), indent=2))
        return
    if len(sys.argv) > 2 and sys.argv[1] == "info":
        print(json.dumps(run_info(sys.argv[2]), indent=2))
        return
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("log")
    p.add_argument("--from", dest="first", type=float)
    p.add_argument("--to", dest="last", type=float)
    p.add_argument("--end", type=float)
    p.add_argument("--blend", type=float)
    p.add_argument("--margin", type=float)
    p.add_argument("--out")
    p.add_argument("--no-gain-match", dest="match_gain", action="store_false",
                   help="don't even out brightness steps between neighbouring frames")
    p.add_argument("--no-level", dest="level", action="store_false",
                   help="don't rotate the result so the object's centre line is horizontal")
    p.add_argument("--no-cutout", dest="make_cutout", action="store_false",
                   help="don't write OUT_cutout.png (the object over a transparent background)")
    p.add_argument("--note", help="added to the caption title, e.g. ura side")
    a = p.parse_args()
    report = stitch(a.log, a.first, a.last, a.end, a.blend, a.margin, a.out, a.match_gain, a.level,
                    a.make_cutout, a.note)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
