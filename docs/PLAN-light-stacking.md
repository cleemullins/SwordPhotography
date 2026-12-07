# Plan: light stacking (bracketing the light, not the exposure)

Status: planned, 2026-12-06. Do after the other-side (ura) run with the current diffused setup.

## Why

The diffused setup (tube2 behind a white sheet on the edge side, tube1 as fill) gives even
light along and across the blade: on 2026-12-06 15:33 the ji's mid band ran 112–138 along the
whole blade, where the bare tube gave 132–240 and a highlight stripe that wandered with the
blade's curvature. The price is character: a broad source makes every part of a curved
polished surface reflect the same grey, so the sheen, the hada's flashes and a grazing-light
hamon are gone.

Exposure HDR would not bring them back. The scene spans under 5 stops (darkest steel ~3 %,
brightest ji ~88 %) on a 13-stop sensor; the only clipping is a one-pixel specular hairline on
the kissaki edge that no bracket recovers. A polished surface's appearance is a function of
the **angle** of the light, so the information to capture is the blade's response to light
from different directions: bracket the light.

## What

At every slider stop, take one frame per lighting state, switched over DMX:

| state | lights | purpose |
|---|---|---|
| `base` | tube2 through the sheet (+ tube1 fill as now) | the even record we have today |
| `kick` | tube1 alone, repositioned as a narrow source at a chosen angle | sheen / hada / hamon accent |

Possibly more states later (a second kicker angle, a grazing one for the hamon). Each state is
developed and stitched **separately**; the slider positions are identical, so the mosaics
register pixel for pixel. The accent is then blended over the base in post:

    result = base + k × kick          (k set per image, or per region, in Photoshop as layer opacity)

The evenness stays underneath; the accent goes on top at whatever strength reads well.

## Changes

1. **`slider_scan.py`** — a list of lighting states per stop. Each state: a name and the tube
   levels (e.g. `base: tube1=100 tube2=100`, `kick: tube1=100 tube2=0`). At each stop, for
   each state: set the lights (gvm `Controller.white`), wait ~0.3 s, capture, file the NEF as
   `<shot>_<state>.nef`; log a `state` column. Restore `base` levels at the end. Lights are set
   through the gvm package directly (as `lightcheck.py` does), so the MCP server must not be
   holding the adapter. Scan time roughly doubles (~13 min for 31 stops × 2 states).
2. **`develop.py`** — develop per state (`scan_log_dev_<state>.csv`, `dev/<state>/N.png`).
   One white balance for all states (the card under `base`); one tone scale per state, or a
   shared scale so the blend is linear-light consistent — decide when the first data is in.
   Simplest consistent choice: develop both states with the `base` scale and no tone curve
   (linear-light 16-bit PNG), blend in linear light, then apply the tone curve to the blend.
3. **`stitch.py`** — stitch per state with the **same registration**: run registration on
   `base`, then apply the stored offsets/gains to `kick` (add `--offsets-from <report.json>`),
   so the two mosaics align exactly. Write `stitched_<range>_<state>.tif` and the cutout from
   `base`'s alpha (used for both).
4. **Blend** — a small `blend.py`: `base + k × kick` in linear light, tone curve, then the
   same presentation outputs (transparent / black / white, caption noting the states and k).
   Or hand the two TIFFs to Photoshop as layers and set opacity there; both.
5. **Caption** — list the states: "base: diffused tube2; kick: tube1 at ~25° from the edge
   side, k = 0.4".

## Kicker placement (to test first, one frame at tape 52)

- Start from where tube1 sat for the 14:21 run (tape side, high, ~35 cm out): that gave a
  directional fill on the shinogi-ji. For sheen on the ji, bring it to the edge side beyond
  the sheet's edge, about 20–30° off vertical. For hamon, a grazing angle along the blade is
  usually needed (the tube's long axis across the blade rather than parallel) — separate
  state, separate test.
- `lightcheck.py` with `tube1=100` alone gives the face readout; the aim for `kick` is a
  peak of 60–90 % with the rest dark; it does not need to be even.
- Keep the sheet and tube2 untouched between states; only DMX levels change during a run.

## Risks

- A tube switched by DMX settles instantly, but the camera's exposure must not change between
  states (manual mode, as now).
- The kick frames have little light outside the accent: the stitch registers on `base`, so
  that is fine, but `framecheck.py` will report "blade not found" on them — expected.
- The combined scan is long enough that a bumped sheet or stand mid-run shows as a step in the
  seams' `brightness_step_stops`; check it as usual.
