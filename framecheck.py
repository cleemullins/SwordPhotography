"""Per-frame check of a scan run: exposure (EXIF), raw peak/clipping, and sharpness.

    python framecheck.py RUN_FOLDER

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


def sharpness(gray):
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    c = np.percentile(gray, 99) - np.percentile(gray, 1) + 1
    return float(np.percentile(np.hypot(gx, gy), 99.5) / c)


def main():
    run = sys.argv[1]
    rows = list(csv.DictReader(open(os.path.join(run, "scan_log.csv"))))
    for r in rows:
        nef = os.path.join(run, f"{r['shot']}.nef")
        with rawpy.imread(nef) as raw:
            a = raw.raw_image_visible.astype(np.float32) - raw.black_level_per_channel[0]
            thumb = raw.extract_thumb()
        g = cv2.imdecode(np.frombuffer(thumb.data, np.uint8), cv2.IMREAD_GRAYSCALE).astype(np.float32)
        h, w = g.shape
        tape = sharpness(g[int(h * .6):int(h * .7), w // 6:5 * w // 6])
        blade = sharpness(g[int(h * .33):int(h * .55), w // 3:2 * w // 3])
        mid = a[:, w // 2 - 600:w // 2 + 600]
        e = exposure(nef)
        print(f"shot {r['shot']:>2} tape {r['actual_tape_cm']:>7}  {e['shutter']} f/{e['f']:g} ISO {e['iso']}  "
              f"peak {a.max() / FULL * 100:5.1f}%  centre-strip peak {mid.max() / FULL * 100:5.1f}%  "
              f"clipped {(a >= FULL - 1).mean() * 100:.4f}%  sharp tape {tape:.2f} blade {blade:.2f}")


if __name__ == "__main__":
    main()
