# Instructions

How to set up the rig and reproduce a scan. Commands are PowerShell, run from the repo root.

## 1. One-time setup

1. Install Python 3.11 or newer (3.15 was used) and tick **Add python.exe to PATH**.
   If `python` opens the Microsoft Store, turn off the alias under
   Settings > Apps > Advanced app settings > App execution aliases.
2. Install the edelkrone SDK:

   ```powershell
   pip install -r requirements.txt
   ```

3. Pair the Xbox controller over Bluetooth (Settings > Bluetooth & devices). No extra
   driver or package is needed: `xbox_slider.py` reads it through XInput, or as raw
   Bluetooth HID when XInput doesn't see it.

## 2. Before each session

1. Switch on the slider and **close the edelkrone phone app**: a slider connected to the
   app (or to another script) does not advertise and is not found.
2. Start the Nikon MCP server (ArcEngineNet10). Note its port and bearer token; the port
   can change between runs.

   ```powershell
   $env:NIKON_MCP_TOKEN = "<bearer token>"
   $env:NIKON_MCP_URL   = "http://127.0.0.1:<port>/mcp"   # only if not 50507
   ```

3. Check the camera is connected and ready (`isConnected`, `canCapture`):

   ```powershell
   python -c "import nikon; print(nikon.call('nikon_camera_get_state'))"
   ```

4. Check the slider is found (this only scans, nothing moves):

   ```powershell
   python -m edelkrone.examples.read_device
   ```

   Expect `Motor Module V3 C4:DE:E2:EA:5A:E8`, layout `slide_only`, axis `slide`.

5. **After a power cycle**, the slider reports `is_calibrated: false` and its `slide_cm`
   scale may have moved. Drive to the far right end (see 3) and check it reads about
   **-0.15 cm** (measured 2026-12-05). If it doesn't, re-measure the ends
   (`run_config.py set-ends`); the scan shifts its tape positions by the same amount. Redo
   the tape calibration (step 4) only if the camera or tape moved.

## 3. Manual positioning with the Xbox controller

```powershell
python xbox_slider.py --controller-only   # check the stick, no slider
python xbox_slider.py                     # drive the slider
```

- **Keep the terminal running it focused** (click into it). When Windows runs the
  controller as an XInput gamepad, the stick reaches the script only while its window
  has focus; otherwise it may move the mouse pointer instead.
- Left stick left/right moves the carriage, up to `MAX_SPEED` (30%). Releasing it stops.
- **B** or **Ctrl+C** stops and quits.
- Pushing right moves the carriage right (`INVERT = True`); right is **lower** `slide_cm`.
- Only one program can be connected to the slider at a time: quit this before running
  `slider_goto.py` or `slider_scan.py`.

Move to a known position without the controller:

```powershell
python slider_goto.py          # centre of travel, 44.453 cm
python slider_goto.py 20.5     # any slide_cm inside the travel
```

## 4. Tape calibration

Scan positions are readings on the **metric tape measure** (Class 1, 1 mm ticks) along the
bed, in cm. `slider_scan.py` converts them to `slide_cm` with `TAPE_OFFSET_CM` (tape reading
at the image centre minus `slide_cm`), measured when the rail's right end read
`CAL_RIGHT_END_CM`. Redo it whenever the camera or tape is moved. A shifted slider zero
(after a power cycle) is handled by re-measuring the rail ends instead.

1. Move the slider to near the middle of the rail, e.g. `python slider_goto.py 44.6`.
2. Take a picture and extract a preview:

   ```powershell
   $nef = python nikon.py capture
   python nikon.py preview $nef
   ```

3. Open the `_preview.jpg` and read the tape at the **horizontal centre** of the image
   (x = 3024 in a 6048 px frame) to 0.1 mm. Note the slider position (`slide_cm`, printed by
   `slider_goto.py`). The tape is upside down in the frame and its numbers increase to the
   left; a crop of the centre with a line drawn at x = 3024 makes reading it easy.
4. Move about 5 cm toward higher `slide_cm`, capture and read the centre again. The reading
   should rise by the same amount as `slide_cm` (1 cm per cm).
5. Set `TAPE_OFFSET_CM` = the mean of (tape − `slide_cm`) over both photos, and
   `CAL_RIGHT_END_CM` = the right end in `slider_calibration.json` at the time.

The 2026-12-05 calibration (right end at -0.145 cm): centre read **64.970 cm at slide_cm
44.490** and **69.894 cm at slide_cm 49.436**; offsets 20.480 and 20.458, so
`TAPE_OFFSET_CM = 20.469`. The frame centre can reach tape ~21.3–109.6 cm.

Reading the tape: in a 6048 px wide frame at this camera height, mm ticks are about
20.1 px apart, so a frame spans about 30 cm. (Before 2026-12-05 the scan used a SAVAGE inch
ruler; old run logs are in inches, and `stitch.py` still reads them.)

## 5. Running a scan

### With Claude Code: "Create a run"

Open Claude Code in this folder and say **"Create a run"**. The `create-run` skill
(`.claude/skills/create-run/SKILL.md`) walks through:

1. **API key**, only if it isn't stored yet. It's saved in the Windows user environment
   variable `NIKON_MCP_TOKEN` (`run_config.py set-token`), which `nikon.py` reads when it
   needs it. It is never written to the repo.
2. **Slider calibration, on the first run** (first run in a Claude conversation, or after
   the slider was switched off or the rig moved). It reads the slider's status; this
   SliderPLUS v5 always reports `is_calibrated: false`, so it starts `xbox_slider.py` and
   has you drive to the far right, then the far left. The two readings are stored in
   `slider_calibration.json` (`run_config.py set-ends`). If the slider's zero moved, the
   scan shifts its ruler positions by the same amount.
3. **Start, stop and interval** in ruler inches, offering the last run's answers
   (`run_defaults.json`) as defaults. Any numbers work, including fractions and a start
   higher than the stop.
4. **Check and confirm**: it checks every stop is within the slider's reach, describes
   the motion, and waits for your go-ahead before anything moves.
5. **Run and report**: `slider_scan.py` in a terminal tab (Ctrl+C stops it), then a
   summary of the run folder and positioning accuracy.

`run_defaults.json` and `slider_calibration.json` are per-machine and not committed.

### By hand

1. Clear the rail path. Check the gray card and object are where you expect on the tape.
2. Lock the camera: **manual focus, aperture, shutter speed, ISO and white balance**
   (match the lights: 5600K, the GVM tubes' setting). Anything left on auto changes from frame to frame; see "Exposure and
   white balance" in HOW_IT_WORKS.md.
3. Run:

   ```powershell
   python slider_scan.py              # tape 23 to 97 cm, every 2.5 cm (31 shots)
   python slider_scan.py 22 97 2.5    # every 2.5 cm (31 shots; the last stop is always included)
   python slider_scan.py 30 60        # any tape range in cm
   ```

   The scan moves to the first stop at 30% speed, then steps at 10% speed, waits 1 s to
   settle, captures, moves the file into the run folder, and logs. 16 shots take about
   2–3 minutes.
4. Results: one run folder, see "Run folders and file naming" below.
5. Check a few previews: the tape reading at the image centre should match
   `target_tape_cm` in the log.

### Run folders and file naming

Every run of `slider_scan.py` is stored in its **own folder**, and the images inside it
are named **only by their shot number**:

```
c:\images\
  2026-10-25T21-51-11\        <- one run, named for its start time
    0.nef   0.jpg             <- shot 0: raw file and its preview
    1.nef   1.jpg
    2.nef   2.jpg
    ...
    scan_log.csv              <- one row per shot
```

- **Folder name**: the run's start time as `yyyy-mm-ddThh-mm-ss` (local time, 24-hour).
  This is ISO 8601 with `-` instead of `:` between hours, minutes and seconds, because
  Windows does not allow `:` in file or folder names. Names sort in time order.
- **File names**: `0`, `1`, `2`, ... in shot order, starting at 0, with no padding and no
  inch or label in the name. `N.nef` is the raw file, `N.jpg` its preview.
- **Where the details are**: `scan_log.csv` maps each shot number to its tape position
  (`target_tape_cm`, `actual_tape_cm`), slider position (`target_slide_cm`,
  `actual_slide_cm`), the camera's original file name (`camera_file`, e.g. `0045.nef`) and
  notes. The gray card lies beside the blade at tape 30–40 cm (`GRAY_CARD_TAPE_CM` in
  `slider_scan.py`; the habaki is at 54–60 cm, `HABAKI_TAPE_CM`). The stop nearest the
  card's centre whose frame holds the whole card is marked `gray card reference` in the
  `note` column (tape 37 cm in the default scan). Runs before 2026-12-05 logged
  ruler inches instead (`target_inch`, `actual_inch`, `target_cm`, `actual_cm`).
- **How it's done**: the Nikon MCP server cannot choose where it saves (its tools take no
  arguments), so the camera still writes `c:\images\NNNN.nef`. Right after each capture,
  `slider_scan.py` moves that file into the run folder and renames it. The run folder must
  be on the same drive as `c:\images` for the move to be instant.
- `RUN_ROOT` at the top of `slider_scan.py` sets where run folders are created
  (default `c:\images`).

Runs made before this convention (2026-10-25, before 21:58) left their raw files as
`c:\images\0004.nef` ... `0047.nef` and their previews in the repo's `scan\` folder.

## 6. Stitching a run

Say **"Stitch a run"** in Claude Code (the `stitch-run` skill), or by hand:

```powershell
python stitch.py runs                                   # runs found, newest first
python stitch.py info <run>\scan_log.csv                # frames, interval, range
python stitch.py <run>\scan_log_dev.csv                   # the whole run, developed frames (see develop.py)
```

- **Strip width follows the run.** The interval is read from the log; each frame's strip
  runs halfway to its neighbours, so a 5 cm run uses ±2.5 cm around each frame centre and a
  1 cm run ±0.5 cm. Positions are in the run's own unit (tape cm; inches for old runs).
  The outer strips reach past the first and last frame centres as far as the object shows in
  those frames (at least `--end`, default half the interval; `end_used_<unit>` in the report).
  The narrower the interval, the closer to the lens centre every strip is, which gives the
  most even lighting and least distortion: 2.5 cm is the default since 2026-12-06.
- **Placement comes from the images.** Neighbouring frames are matched on the object
  itself (coarse phase correlation, then sub-pixel template matching), so it works for
  any lens or interval, as long as neighbouring frames overlap on the object.
- **One object at a time.** Objects at different heights are magnified differently
  (box top ~529 px/in, gray card on the bed ~513 px/in on 2026-10-25), and a seam across
  bare velvet matches poorly. Such seams are listed as `weak_seams` in the report.
- **Outputs** go into the run folder: `stitched_<from>-<to>cm.tif` (full resolution),
  `_preview.jpg`, `_seams.jpg` (full-resolution crops around each seam, to check the
  joins), `_cutout.png` (the object on transparency), the captioned `_transparent.png`,
  `_black.png` and `_white.png`, `_caption.png` (the caption alone, as a layer) and
  `_report.json` (shifts, match scores, scale, measurements, caption).
- The source is each frame's developed PNG from `develop.py` (one white balance from the
  gray card, one tone curve for the whole run); `scan_log.csv` with the camera's embedded
  JPEG previews still works for a quick look.

## 7. Troubleshooting

| Problem | Fix |
|---|---|
| Slider not found | Close the edelkrone app and any other script; switch the slider off and on |
| `slider is not idle` | Wait: a slider may run a movement of its own after power-on |
| Controller "waiting..." forever | Wake it (Xbox button); run `python tools/controller_probe.py` |
| Controller found but stick does nothing / moves the mouse | Click into the terminal running `xbox_slider.py` so it has focus; check it says `(XInput slot N)` |
| Camera capture times out | Check `nikon_camera_get_state`: connected, `canCapture: true`; check the MCP port |
| Slider stops early in a scan | The `slide_cm` moved outside the recorded travel: re-measure the ends |
