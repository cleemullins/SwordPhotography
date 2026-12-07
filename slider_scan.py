"""Overlapping photo scan along the metric tape: one Nikon capture per stop.

Positions are readings on the metric tape measure (Class 1, 1 mm ticks) that
runs along the bed, in cm. Calibrated 2026-12-05 from two photos, with the
rail's right end at slide_cm -0.145: the tape at the image centre read
64.97 cm at slide_cm 44.490 and 69.894 cm at slide_cm 49.436. Higher slide_cm
moves the centre toward higher tape numbers, 1 cm per cm (the two photos agree
to 0.2 mm; re-measured 2026-12-06, see TAPE_OFFSET_CM). With the 85 mm lens a frame shows
about 33 cm of tape (about 18.4 px per mm).

    python slider_scan.py              scan 23 cm to 97 cm, every 2.5 cm
    python slider_scan.py 30 60        scan 30 cm to 60 cm, every 2.5 cm
    python slider_scan.py 23 97 5      every 5 cm (the last stop is always included)

The interval sets the strip width the stitch uses (strips meet halfway between frame
centres). Narrower strips come from nearer the frame centre, so every part of the object
is seen and lit from the same relative position: 2.5 cm halves the lighting change
within a strip compared with 5 cm, at twice the shots (~32 for this sword, ~6 min).
Keep both ends of the object within reach of a frame centre, so the end strips are not
stretched: a frame centre reaches tape ~22.2-110.6 cm.
    python slider_scan.py 97 18 2      any start, stop and interval in tape cm, either direction

The frame centre can reach tape readings from about 22.2 cm to 110.6 cm (the
rail's travel minus 1 cm at each end; 2026-12-06 offset). A stop outside that is refused; an
object end just outside it is still in frame, since a frame spans ~30 cm.

Every position is an absolute target (not a step from the last one), so
errors do not add up.

Each run gets its own folder under RUN_ROOT, named for its start time as
yyyy-mm-ddThh-mm-ss (Windows does not allow ":" in names). The camera saves
each shot as c:\\images\\NNNN.nef; the scan moves it into the run folder as
0.nef, 1.nef, ... in shot order, next to a preview (0.jpg, ...) and
scan_log.csv, which also records each shot's original camera file name.

Stop at any time: Ctrl+C, or the stop button on the slider.
"""
import csv
import os
import sys
import time
from datetime import datetime

import edelkrone

import nikon
import slider_goto

# Tape reading at the image centre = slide_cm + TAPE_OFFSET_CM, measured when the
# rail's right end read CAL_RIGHT_END_CM. If the slider's zero has moved since (a
# new right end in slider_calibration.json), shift by the same amount: the tape is
# fixed relative to the rail's ends.
CAL_RIGHT_END_CM = -0.145
# 20.469 measured 2026-12-05; +0.915 after the camera was re-aimed for the 85 mm lens on 2026-12-06
# (the frame centre read 0.95 and 0.88 cm above the old value in two frames, by the tape's labels).
TAPE_OFFSET_CM = 21.384 - (slider_goto.RIGHT_END_CM - CAL_RIGHT_END_CM)
# Other things on the bed, as tape readings (cm). Both lie beside the blade, so they
# appear in the scan's frames too.
GRAY_CARD_TAPE_CM = (51.0, 59.0)   # gray card, for white balance; None if not on the bed (moved 2026-12-06, centred ~55)
HABAKI_TAPE_CM = (54.0, 60.0)      # the habaki, lying beside the blade
FRAME_HALF_WIDTH_CM = 16.5         # a frame shows ~33 cm of tape (85 mm lens, 2026-12-06; ~30 cm before)
DEFAULT_START, DEFAULT_STOP, DEFAULT_INTERVAL = 23.0, 97.0, 2.5   # current sword: tape ~20-97 cm; 20 is in the 23 cm frame (22 is out of reach since 2026-12-06)
SETTLE_S = 1.0              # let vibration die down before each capture
RUN_ROOT = r"c:\images"     # run folders go here, next to the camera's own output


def slide_for_tape(tape_cm):
    """slide_cm that puts this tape reading at the image centre."""
    return tape_cm - TAPE_OFFSET_CM


def tape_for_slide(slide_cm):
    """Tape reading at the image centre for this slide_cm."""
    return slide_cm + TAPE_OFFSET_CM


def gray_card_stop(stops):
    """The stop nearest the gray card's centre, if the whole card is in that frame; else None."""
    if GRAY_CARD_TAPE_CM is None or not stops:
        return None
    lo, hi = GRAY_CARD_TAPE_CM
    best = min(stops, key=lambda s: abs(s - (lo + hi) / 2))
    in_frame = best - FRAME_HALF_WIDTH_CM <= lo and hi <= best + FRAME_HALF_WIDTH_CM
    return best if in_frame else None


def plan_stops(start, stop, interval):
    """Tape positions from start to stop, every interval cm; stop is always included."""
    if interval <= 0:
        raise ValueError("interval must be more than 0")
    direction = 1 if stop >= start else -1
    count = int(abs(stop - start) / interval + 1e-9)
    stops = [round(start + direction * i * interval, 3) for i in range(count + 1)]
    if abs(stops[-1] - stop) > 1e-6:
        stops.append(round(stop, 3))
    return stops


def move_into_run(src, dst, attempts=20):
    """Moves a saved capture into the run folder, waiting while the camera app still holds it."""
    for _ in range(attempts):
        try:
            os.replace(src, dst)
            return dst
        except PermissionError:
            time.sleep(0.25)
    os.replace(src, dst)
    return dst


def main():
    first = float(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_START
    last = float(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_STOP
    step = float(sys.argv[3]) if len(sys.argv) > 3 else DEFAULT_INTERVAL
    stops = plan_stops(first, last, step)
    gray_stop = gray_card_stop(stops)
    for tape in stops:
        cm = slide_for_tape(tape)
        if not (slider_goto.RIGHT_END_CM + slider_goto.MARGIN_CM <= cm
                <= slider_goto.LEFT_END_CM - slider_goto.MARGIN_CM):
            raise SystemExit(f"tape {tape:g} cm needs slide_cm {cm:.2f}, outside the recorded travel")
    out_dir = os.path.join(RUN_ROOT, datetime.now().strftime("%Y-%m-%dT%H-%M-%S"))
    os.makedirs(out_dir)
    log_path = os.path.join(out_dir, "scan_log.csv")
    print(f"run folder: {out_dir}")
    device = edelkrone.connect(mac=slider_goto.MAC)
    try:
        if not device.move.wait_until_idle(timeout=10):
            raise SystemExit("slider is not idle; not moving it")
        with open(log_path, "w", newline="") as f:
            log = csv.writer(f)
            log.writerow(["shot", "target_tape_cm", "target_slide_cm", "actual_slide_cm", "actual_tape_cm",
                          "nef", "preview", "camera_file", "note"])
            for shot, tape in enumerate(stops):
                print(f"\n--- shot {shot} ({shot + 1}/{len(stops)}): tape {tape:g} cm")
                slider_goto.goto(device, slide_for_tape(tape))
                time.sleep(SETTLE_S)
                actual = device.status.pose.slide_cm
                camera_file = nikon.capture()
                nef = move_into_run(camera_file, os.path.join(out_dir, f"{shot}.nef"))
                jpg = nikon.preview(nef, os.path.join(out_dir, f"{shot}.jpg"))
                note = "gray card reference" if tape == gray_stop else ""
                log.writerow([shot, tape, f"{slide_for_tape(tape):.3f}", f"{actual:.3f}",
                              f"{tape_for_slide(actual):.3f}", nef, jpg,
                              os.path.basename(camera_file), note])
                f.flush()
                print(f"shot {shot}: {nef} (was {os.path.basename(camera_file)}) "
                      f"at slide {actual:.3f} cm, tape {tape_for_slide(actual):.2f} cm")
    finally:
        device.move.stop()
        device.disconnect()
    print(f"\ndone: {len(stops)} shots, log in {log_path}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nCtrl+C: stopped")
