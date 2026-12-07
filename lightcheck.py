"""Shoot one frame with given GVM tube levels and report clipping in the part that gets stitched.

    python lightcheck.py NAME [tube1=LEVEL] [tube2=LEVEL]     (a tube left out is set to 0 %)
    python lightcheck.py NAME both=100

Use it after the camera or the lights move: shoot each tube alone, then both, at a mid-blade
stop, and look for clipped photosites (a tube mirrored off a flat into the lens).

Prints the shot's exposure, the raw peak and the clipped photosites in the centre strip above
the tape (the rows stitch.py uses), and where the clipping is. Writes NAME.jpg next to this
script's checks/ folder with clipped photosites in red. Leaves both tubes at 100 % 5600K afterwards.

Needs the gvm package (the GVM light controller) and its rig config, found the usual way:
GVM_CONFIG, ./gvm.toml, or the user config file.
"""
import os
import sys

import cv2
import numpy as np
import rawpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nikon  # noqa: E402
from develop import exposure, FULL  # noqa: E402
from stitch import UNITS, frame_object_rows  # noqa: E402
from gvm.config import RigConfig, find_config  # noqa: E402
from gvm.controller import Controller  # noqa: E402


def main():
    name = sys.argv[1]
    levels = {"tube1": 0.0, "tube2": 0.0}
    for a in sys.argv[2:]:
        k, v = a.split("=")
        if k == "both":
            levels = {"tube1": float(v), "tube2": float(v)}
        else:
            levels[k] = float(v)
    config = find_config()
    if config is None:
        raise SystemExit("no gvm rig config found: set GVM_CONFIG to your gvm.toml, or run from its folder")
    ctl = Controller(RigConfig.load(config))
    try:
        for tube, lv in levels.items():
            ctl.white(lv, 5600, fixtures=[tube])
        nef = nikon.capture()
    finally:
        ctl.white(100, 5600)
    with rawpy.imread(nef) as r:
        a = r.raw_image_visible.astype(np.float32) - r.black_level_per_channel[0]
        t = r.extract_thumb()
    h, w = a.shape
    s = a[:int(h * UNITS["cm"]["ruler_top"]), w // 2 - 650:w // 2 + 650]       # above the tape, as stitch.py sees it
    c = s >= FULL - 1
    ys = np.where(c)[0]
    # The blade's two faces: its rows from the embedded preview, split at the middle (the shinogi
    # line, near enough). Means tell which face a tube lights; a face under ~1 % mirrors the ceiling.
    g = cv2.imdecode(np.frombuffer(t.data, np.uint8), cv2.IMREAD_GRAYSCALE)
    br = frame_object_rows(g, UNITS["cm"]["ruler_top"])
    faces = ""
    if br:
        y0, y1 = (int(v * h / g.shape[0]) for v in br)
        mid = (y0 + y1) // 2
        up, lo = s[y0:mid], s[mid:y1]
        faces = (f"  upper face mean {up.mean() / FULL * 100:.1f}% p99 {np.percentile(up, 99) / FULL * 100:.1f}%"
                 f"  lower face mean {lo.mean() / FULL * 100:.1f}% p99 {np.percentile(lo, 99) / FULL * 100:.1f}%")
    print(f"{name} {levels} {nef} {exposure(nef)}: strip peak {s.max() / FULL * 100:.1f}%  clipped {int(c.sum())}"
          + (f" rows {ys.min()}-{ys.max()}" if ys.size else "") + faces)
    im = cv2.imdecode(np.frombuffer(t.data, np.uint8), cv2.IMREAD_COLOR)
    m = cv2.resize((a >= FULL - 1).astype(np.uint8) * 255, (im.shape[1], im.shape[0]), interpolation=cv2.INTER_AREA)
    im[m > 0] = (0, 0, 255)
    os.makedirs(os.path.join(HERE, "checks"), exist_ok=True)
    cv2.imwrite(os.path.join(HERE, "checks", name + ".jpg"), cv2.resize(im, (1512, 1008)))


if __name__ == "__main__":
    main()
