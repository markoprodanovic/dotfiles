# tattoo

Turns an image into fine-line tattoo flash, drawn in braille dots for the Neovim dashboard.

```bash
./tattoo.py ~/Downloads/skull.webp --name my_piece --preview /tmp/flash
```

Writes `nvim/lua/art/my_piece.lua`. To use it, set this in `nvim/lua/plugins/dashboard.lua`:

```lua
opts.dashboard.preset.header = require("art.my_piece")
```

Needs `uv` (Python packages are fetched on first run). Photos with a busy background also
need `swift` and macOS 14+, for the on-device subject cutout.

## How it works

1. **Isolate** - flatten paper texture, or cut the subject out of a photo. Captions and
   watermarks detached from the main motif are dropped.
2. **Trace** - strokes become clean one-dot lines, plus one continuous silhouette.
3. **Fill** - black or densely hatched areas become solid, with a bare gap around them.
4. **Stipple** - mid-tones get sparse, evenly scattered dots.

Drawings: ink becomes dots. Photos: light becomes dots, otherwise they look like negatives.

## Knobs

| Problem | Try |
|---|---|
| It's a logo, icon or lettering | `--flat` |
| Too busy | `--detail 0.2 --min-stroke 10 --shade 0` |
| Missing fine lines | `--detail 0.9` |
| Solid areas too heavy | `--solid 0.2` (stippled) or `--solid 0` (outline only) |
| Hatching clumps together / should clump more | `--smooth 0.4` / `--smooth 0.9` |
| Looks like a negative | `--ink light` or `--ink dark` |
| A detached part vanished | `--keep-all` |
| Wrong subject cutout | `--cutout never`, or crop the image first |
| Wrong size | `--rows 20 --cols 50` |

Proportions assume the 14x37 px cells of the current font and line height. If those change,
update `CELL_W`, `CELL_H` and `DOT_Y` in `tattoo.py`, or the art will look stretched.
