"""Develop a scan run's NEFs with ONE set of settings, for stitching.

    python develop.py RUN_FOLDER

1. Exposure check: shutter/ISO of every NEF must match; raw peak and clipped share per frame.
2. White balance from the gray card (the shot marked "gray card reference"), in linear raw.
3. Each NEF -> linear sRGB (rawpy, fixed WB, no auto-brightness), then one global tone curve:
   scale so the brightest raw value of the whole run maps to white, lift the shadows with an
   extended-Reinhard curve on luminance so the blade's dark steel (shinogi-ji, nakago: its 20th
   percentile) lands at DARK_TARGET while highlights roll off instead of clipping, sRGB encode.
4. Writes RUN_FOLDER/dev/N.png and RUN_FOLDER/scan_log_dev.csv (preview -> dev/N.png),
   and dev_report.json.

Then stitch the developed frames:  python stitch.py RUN_FOLDER/scan_log_dev.csv

The gray card is found as the largest even mid-grey area above the blade in that frame;
dev_report.json records where ("gray_card") and whether it was used ("wb_source": "gray card",
otherwise the camera's white balance was used). The blade's rows are found per frame
(stitch.py's finder), so the framing may change between runs.
LibRaw can't decode Nikon High Efficiency NEFs: keep RAW compression at lossless.
"""
import csv
import json
import os
import struct
import sys

import cv2
import numpy as np
import rawpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stitch import frame_object_rows, UNITS  # noqa: E402

FULL = 16383 - 1008
RULER_TOP = UNITS["cm"]["ruler_top"]     # the tape lies below this share of the frame height
DARK_TARGET = 0.18         # where the blade's dark steel (its 20th percentile: shinogi-ji, nakago) should land (linear 0..1 before sRGB)
DARK_PCT = 20


def exposure(nef):
    d = open(nef, "rb").read(300000)
    rd = lambda fmt, o: struct.unpack_from("<" + fmt, d, o)
    def ifd(off):
        n, = rd("H", off)
        return {rd("HHII", off + 2 + 12 * i)[0]: rd("HHII", off + 2 + 12 * i)[1:] + (off + 2 + 12 * i + 8,) for i in range(n)}
    ex = ifd(ifd(rd("I", 4)[0])[0x8769][2])
    rat = lambda t: rd("II", t[2])[0] / rd("II", t[2])[1]
    t = rat(ex[0x829a])
    out = {"shutter": f"1/{round(1 / t)}" if t < 1 else str(t), "f": rat(ex[0x829d]), "iso": rd("H", ex[0x8827][3])[0]}
    if 0x920a in ex:
        out["focal_mm"] = round(rat(ex[0x920a]), 1)
    return out


def blade_rows(L):
    """Rows of the blade in a linear half-size frame (None if not found), via stitch.py's finder."""
    g8 = (np.clip(L / max(float(np.percentile(L, 99.9)), 1e-6), 0, 1) * 255).astype(np.uint8)
    return frame_object_rows(g8, RULER_TOP)


def card_wb(nef):
    """WB multipliers (R, G, B) that make the gray card neutral, from the linear camera image, and
    where the card was found. The card is the largest even, mid-grey area above the blade."""
    with rawpy.imread(nef) as r:
        img = r.postprocess(gamma=(1, 1), no_auto_bright=True, output_bps=16, user_wb=[1, 1, 1, 1],
                            output_color=rawpy.ColorSpace.raw, half_size=True).astype(np.float32)
    g = img.mean(2)
    rows = blade_rows(g)
    top = g[: rows[0]] if rows else g[: int(g.shape[0] * 0.45)]
    thr = np.percentile(top, 97) * 0.6
    n, lab, st, _ = cv2.connectedComponentsWithStats((top > thr).astype(np.uint8))
    if n < 2:
        return None, None
    k = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    if st[k, cv2.CC_STAT_AREA] < 500:
        return None, None
    sel = lab == k
    sel = cv2.erode(sel.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0     # stay off the card's edge
    m = np.median(img[: top.shape[0]][sel], axis=0)
    x, y, w, h = (int(v) for v in st[k, :4])
    where = {"rows_half": [y, y + h], "cols_half": [x, x + w], "px_half": int(sel.sum()),
             "level_pct_of_full": round(float(m.mean()) / 65535 * 100, 2)}
    return [float(m[1] / m[0]), 1.0, float(m[1] / m[2])], where


def develop_linear(nef, wb, half=False):
    with rawpy.imread(nef) as r:
        rgb = r.postprocess(gamma=(1, 1), no_auto_bright=True, output_bps=16, user_wb=[wb[0], 1, wb[2], 1],
                            output_color=rawpy.ColorSpace.sRGB, use_camera_wb=False, half_size=half)
    return rgb.astype(np.float32) / 65535.0


def tone(lin, scale, k, black=0.0):
    """lin * scale -> 0..1 (run peak = 1), minus the velvet's black level; extended Reinhard on
    luminance with gain k, white point at 1."""
    x = np.clip((lin * scale - black) / (1 - black), 0, None)
    L = 0.2126 * x[..., 0] + 0.7152 * x[..., 1] + 0.0722 * x[..., 2]
    Lk = L * k
    W = k                                                   # white point (the run's peak) after gain
    Lo = Lk * (1 + Lk / (W * W)) / (1 + Lk)
    ratio = np.where(L > 1e-6, Lo / np.maximum(L, 1e-6), 0)
    y = np.clip(x * ratio[..., None], 0, 1)
    srgb = np.where(y <= 0.0031308, 12.92 * y, 1.055 * np.power(y, 1 / 2.4) - 0.055)
    return (srgb * 255 + 0.5).astype(np.uint8)


def main():
    run = sys.argv[1]
    rows = list(csv.DictReader(open(os.path.join(run, "scan_log.csv"))))
    nefs = [os.path.join(run, f"{r['shot']}.nef") for r in rows]
    report = {"frames": []}
    exps = [exposure(n) for n in nefs]
    peaks, clipped = [], []
    for n in nefs:
        with rawpy.imread(n) as r:
            a = r.raw_image_visible.astype(np.float32) - r.black_level_per_channel[0]
        peaks.append(float(a.max())); clipped.append(float((a >= FULL - 1).mean() * 100))
    for r, e, p, c in zip(rows, exps, peaks, clipped):
        report["frames"].append({"shot": r["shot"], "tape_cm": r["target_tape_cm"], **e,
                                 "raw_peak": p, "raw_peak_pct": round(p / FULL * 100, 1), "clipped_pct": round(c, 4)})
    report["exposure_consistent"] = len({(e["shutter"], e["f"], e["iso"]) for e in exps}) == 1
    gray = [n for r, n in zip(rows, nefs) if r.get("note") == "gray card reference"]
    wb, where = card_wb(gray[0]) if gray else (None, None)
    report["wb_source"] = "gray card" if wb else "camera"
    report["gray_card"] = {"shot": os.path.basename(gray[0]), **where} if wb else None
    if not wb:
        with rawpy.imread(nefs[0]) as r:
            cw = r.camera_whitebalance
        wb = [cw[0] / cw[1], 1.0, cw[2] / cw[1]]
    report["wb"] = wb
    # Global scale: the run's brightest developed value -> 1. Sample every frame's 99.995th percentile.
    hi, mids, blacks, found = [], [], [], []
    for n in nefs:
        lin = develop_linear(n, wb, half=True)          # half size: rows/cols halved
        L = lin.mean(2)
        h, w = L.shape
        hi.append(float(np.percentile(L[: int(h * RULER_TOP), w // 2 - 325:w // 2 + 325], 99.995)))   # stitched strip, above the tape
        rows_b = blade_rows(L)
        found.append(list(map(int, rows_b)) if rows_b else None)
        blacks.append(float(np.median(L[L < np.percentile(L, 50)])))             # velvet
        if rows_b:
            blade = L[rows_b[0]:rows_b[1], w // 2 - 650:w // 2 + 650]
            steel = blade[blade > 4 * blacks[-1]]                                  # steel, not velvet
            if steel.size > 1000:
                mids.append(float(np.percentile(steel, DARK_PCT)))                 # the blade's dark steel
    report["blade_rows_half"] = found
    scale = 1.0 / max(hi)
    black = float(np.median(blacks)) * scale
    mid = (float(np.median(mids)) * scale - black) / (1 - black) if mids else 0.05
    # solve k so the dark steel lands at DARK_TARGET: Lo(k*mid) with W=k
    lo, hi_k = 1.0, 200.0
    for _ in range(60):
        k = (lo + hi_k) / 2
        Lk = k * mid
        val = Lk * (1 + Lk / (k * k)) / (1 + Lk)
        lo, hi_k = (k, hi_k) if val < DARK_TARGET else (lo, k)
    report.update({"scale": scale, "black": black, "dark_steel_linear": mid, "tone_gain": k})
    os.makedirs(os.path.join(run, "dev"), exist_ok=True)
    out_rows = []
    for r, n in zip(rows, nefs):
        img = tone(develop_linear(n, wb), scale, k, black)
        path = os.path.join(run, "dev", f"{r['shot']}.png")
        cv2.imwrite(path, cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_PNG_COMPRESSION, 3])
        out_rows.append({**r, "preview": path})
    with open(os.path.join(run, "scan_log_dev.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader(); w.writerows(out_rows)
    json.dump(report, open(os.path.join(run, "dev_report.json"), "w"), indent=2)
    print(json.dumps({k_: v for k_, v in report.items() if k_ != "frames"}, indent=1))
    for fr in report["frames"]:
        print(fr)


if __name__ == "__main__":
    main()
