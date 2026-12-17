# Deny Everything: The Cat on the Keyboard

[![make.fun · u-jackxyz72-deny-everything-the-cat-on-the-keyboard-ffa826e7](https://make.fun/badge/u-jackxyz72-deny-everything-the-cat-on-the-keyboard-ffa826e7.svg)](https://make.fun/bounty/u-jackxyz72-deny-everything-the-cat-on-the-keyboard-ffa826e7?utm_source=github&utm_medium=readme&utm_campaign=u-jackxyz72-deny-everything-the-cat-on-the-keyboard-ffa826e7)
[![rank](https://make.fun/badge/u-jackxyz72-deny-everything-the-cat-on-the-keyboard-ffa826e7/cafor01/cat-on-the-keyboard/rank.svg)](https://make.fun/bounty/u-jackxyz72-deny-everything-the-cat-on-the-keyboard-ffa826e7/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-jackxyz72-deny-everything-the-cat-on-the-keyboard-ffa826e7)
[![reward](https://make.fun/badge/u-jackxyz72-deny-everything-the-cat-on-the-keyboard-ffa826e7/cafor01/cat-on-the-keyboard/reward.svg)](https://make.fun/bounty/u-jackxyz72-deny-everything-the-cat-on-the-keyboard-ffa826e7?utm_source=github&utm_medium=readme&utm_campaign=u-jackxyz72-deny-everything-the-cat-on-the-keyboard-ffa826e7)

Bounty page: <https://make.fun/bounty/u-jackxyz72-deny-everything-the-cat-on-the-keyboard-ffa826e7>

A single-frame, magazine-style comic illustration generated **entirely from code**
with [Pillow](https://python-pillow.org/). No AI image generation, no external
bitmaps, no stock art — every pixel is geometry, gradients, procedural noise and
vector-ish drawing calls.

The joke in one picture: a ginger tabby has been caught sitting on the keyboard.
One paw is still planted on the keys, the monitor is glowing with the garbage it
just typed, and its face is doing everything it can to say *"I did not do that."*

![entry.png](entry.png)

## Output

| File | Size | Notes |
| --- | --- | --- |
| `entry.png` | 1024 × 1024 px | RGB, lossless PNG, written next to `main.py` |
| `/output/entry.png` | 1024 × 1024 px | Also written **if** `/output` exists and is writable |

## Requirements

- Python 3.9+ (developed on 3.12)
- Pillow
- NumPy

```bash
pip install pillow numpy
```

**No font files are needed.** Every glyph in the picture — the code on the
monitor, the keycap legends and the floating "?" — is drawn as geometry, using a
built-in 5×7 bitmap font and procedural stroke runs. The output is therefore
identical on Windows, macOS and Linux no matter which fonts are installed.

## Run

```bash
cd cat-keyboard
python main.py
```

Expected console output:

```
rendering cat-on-keyboard illustration ...
[ok] wrote .../cat-keyboard/entry.png  (1024x1024)
[skip] /output not a writable directory      # or: [ok] wrote /output/entry.png
```

The image is rendered internally at 2048 × 2048 and downsampled to 1024 × 1024
with Lanczos for clean anti-aliasing.

## How it is drawn

Everything is composed in layers, in 1024-space coordinates, then supersampled:

1. **Background** — a warm, dim room: vertical gradient, a sunburst radiating from
   behind the cat, a broad amber bounce from the monitor, a baked-in vignette and
   film grain.
2. **Monitor** — an angled bezel around a **deep teal-blue panel** so the text pops:
   sixteen lines of font-free "code" (runs of bright strokes, tall bars, brackets
   and dots in cyan / mint / amber / pink), a phosphor glow blur behind them, a
   block cursor, scanlines, a faint glass glare and an additive bloom that makes
   the screen the cool key light of the scene.
3. **Keyboard** — a laptop-style deck drawn in perspective with bilinear
   interpolation: four letter rows plus a spacebar row, each key with a coloured
   cap, bevel highlights and a dark front wall; legends use the built-in 5×7
   bitmap font. Keys under the paw sink, darken and lose their depth so the
   weight reads.
4. **Cat** — body, ears with pink inner ear, head, cream chest ruff, muzzle, eyes
   (sclera, amber iris with fibres, round dilated pupil, twin catchlights, soft
   lid shadow instead of an inked rim), nose, a small open "denial" mouth, tabby
   stripes on head and shoulders, whiskers, a short rounded foreleg and a round
   paw that leans in from above with four uneven toe beans peeking out along its
   lower edge (one continuous silhouette, so no ink line cuts across the beans).
5. **Shading** — form shadows away from the screen, a chin shadow, a cast shadow
   from the foreleg, a cool rim light on the screen side, a warm room bounce on
   the shadow side, a halftone dot screen over the shadow areas, and several
   thousand short fur strokes clipped to the cat's silhouette.
6. **Grade** — bloom from bright areas, warm/cool split-tone, an S-curve, vignette
   and fine grain, then Lanczos downsample to 1024 × 1024.

## Notes

- The drawing is deterministic: both the `random.Random` and `numpy` generators
  are seeded, so repeated runs produce the same image.
- Roughly 10–20 seconds per render depending on the machine, almost all of it in
  the Gaussian blurs and the fur-stroke passes.

## License

MIT — see [LICENSE](LICENSE). © 2026 cafor01
