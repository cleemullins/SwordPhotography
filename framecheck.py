"""Per-frame check of a scan run: exposure (EXIF), raw peak/clipping, framing and sharpness.

    python framecheck.py RUN_FOLDER
    python framecheck.py FILE.nef        one capture (e.g. a test shot); also writes checks/framecheck.jpg
                                         next to this script with clipped photosites in red

Framing: the blade's rows and the tape's rows, as shares of the frame height. The stitch wants
the blade above RULER_TOP (stitch.py UNITS) and the tape below it.

Sharpness = 99.5th percentile of |Sobel| over the local contrast range, from the camera's
embedded JPEG (independent of our own developing). Reference: sharp focus gave tape ~2-3,
the soft scan of 2026-12-05 gave ~0.3-0.5.
"""
import csv
import os
import sys

import cv2
import numpy as np
import rawpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from develop import exposure, FULL  # noqa: E402
from stitch import frame_object_rows, UNITS  # noqa: E402

RULER_TOP = UNITS["cm"]["ruler_top"]


def sharpness(gray):
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    c = np.percentile(gray, 99) - np.percentile(gray, 1) + 1
    return float(np.percentile(np.hypot(gx, gy), 99.5) / c)


def check(nef, label, overlay=None):
    with rawpy.imread(nef) as raw:
        a = raw.raw_image_visible.astype(np.float32) - raw.black_level_per_channel[0]
        thumb = raw.extract_thumb()
    im = cv2.imdecode(np.frombuffer(thumb.data, np.uint8), cv2.IMREAD_COLOR)
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    h, w = g.shape
    br = frame_object_rows(g, RULER_TOP)
    below = np.median(g[int(h * RULER_TOP):, w // 3:2 * w // 3], axis=1) > 100          # the white tape
    ty = np.where(below)[0]
    tr = (int(h * RULER_TOP) + ty.min(), int(h * RULER_TOP) + ty.max() + 1) if ty.size else None
    gf = g.astype(np.float32)
    tape = sharpness(gf[tr[0]:tr[1], w // 6:5 * w // 6]) if tr else float("nan")
    blade = sharpness(gf[br[0]:br[1], w // 3:2 * w // 3]) if br else float("nan")
    strip = a[: int(a.shape[0] * RULER_TOP), a.shape[1] // 2 - 650:a.shape[1] // 2 + 650]
    e = exposure(nef)
    fr = lambda r: f"{r[0] / h:.2f}-{r[1] / h:.2f}" if r else "none"
    print(f"{label}  {e['shutter']} f/{e['f']:g} ISO {e['iso']}  "
          f"peak {a.max() / FULL * 100:5.1f}%  strip peak {strip.max() / FULL * 100:5.1f}%  "
          f"clipped {int((a >= FULL - 1).sum())} (strip {int((strip >= FULL - 1).sum())})  "
          f"blade rows {fr(br)} tape rows {fr(tr)}  sharp tape {tape:.2f} blade {blade:.2f}")
    if overlay:
        m = cv2.resize((a >= FULL - 1).astype(np.uint8) * 255, (w, h), interpolation=cv2.INTER_AREA)
        im[m > 0] = (0, 0, 255)
        cv2.imwrite(overlay, cv2.resize(im, (1512, 1008)))


def main():
    arg = sys.argv[1]
    if arg.lower().endswith(".nef"):
        here = os.path.dirname(os.path.abspath(__file__))
        os.makedirs(os.path.join(here, "checks"), exist_ok=True)
        check(arg, os.path.basename(arg), os.path.join(here, "checks", "framecheck.jpg"))
        return
    for r in csv.DictReader(open(os.path.join(arg, "scan_log.csv"))):
        check(os.path.join(arg, f"{r['shot']}.nef"), f"shot {r['shot']:>2} tape {r['actual_tape_cm']:>7}")


if __name__ == "__main__":
    main()
