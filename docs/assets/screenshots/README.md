# Screenshot assets

The home pages show each screenshot **inside a CSS device mockup** (MacBook, iPad,
iPhone). Each device auto-rotates through a set of screenshots with a crossfade
(see the rotator script at the bottom of `index.html` / `it/index.html`).

**Light and dark (T-887).** Every screenshot has two variants: `<name>.webp` (light, the default) and
`<name>-dark.webp`. The pages wrap each image in
`<picture><source media="(prefers-color-scheme: dark)" srcset="<name>-dark.webp"><img src="<name>.webp"></picture>`,
so the browser shows the one matching the device theme (Mac or iPhone). Always regenerate both together.

Files are numbered per device; `*-1` is shown first. To change the order, rename;
to add/remove a slide, add/remove the matching `<img class="shot">` in both
`index.html` and `it/index.html`.

| Device  | Files            | Notes |
|---------|------------------|-------|
| Mac     | `mac-1..5.webp`   | macOS **window captures with transparent margins** — they float on the wallpaper drawn in CSS (`.macbook .screen` background). Shown with `object-fit: contain`. |
| iPad    | `ipad-landscape-1..4.webp` | Full-screen iPad Pro 13" captures (opaque), **landscape** 1000x750, `object-fit: cover`, in the landscape frame `frames/ipad-landscape.webp` (the engine's iPad frame rotated 90° counter-clockwise). |
| iPhone Duo | `duo-1..6-{en,it}.webp` | Only on an iPhone Duo (detected by `landing.js`), in place of the iPhone. Inner display open, landscape, 1000x703, frame `frames/duo.webp`. **Dark only, per language**: from the App Store captures `marketing/app-store-screenshots/screenshots/<lang>/duo` (1 trend, 2 overview, 3 geography, 4 monthly, 5 assets, 6 sectors), `magick <src> -resize 1000x -quality 82`. |
| iPhone  | `iphone-1..7.webp`| Full-screen iPhone captures (opaque), 9:19.5 portrait, `object-fit: cover`. |

Source captures are the raw captures from the Holdings **Demo** build, once per appearance
(`marketing/app-store-screenshots/scripts/capture.sh`, run with `APPEARANCE=light|dark`; Mac needs the
`-screenshotAppearance light` launch argument, see T-887). iOS: `xcrun simctl ui <udid> appearance light|dark`.
Same routes, language `en` (and `it` for the iPhone Goals/AI shots), same simulators for both themes.

```bash
# raw captures: <raw>/<light|dark>/<lang>/{iphone,ipad,mac}/<name>.png ; for each theme, SUFFIX="" (light) or "-dark"
# iPhone 1..7: history overview goal-fire geography monthly assets live-prices
magick <raw>/iphone/<name>.png -resize 520x -quality 82 iphone-N$SUFFIX.webp
# iPad 1..4 (landscape capture): monthly overview history goal-fire
magick <raw>/ipad/<name>.png -resize 1000x -quality 82 ipad-landscape-N$SUFFIX.webp
# Mac 1..5: history monthly live-prices overview goal-fire
magick <raw>/mac/<name>.png -resize 1292x792 -background none -gravity center \
  -extent 1300x800 -quality 85 -define webp:alpha-quality=100 mac-N$SUFFIX.webp
```

Keep new files under ~300 KB each.

**Spanish, French, German (T-941).** `iphone-1..7-<lang>.webp`, `mac-1..5-<lang>.webp`,
`goal-fire-iphone-<lang>.webp` and `goals-gallery-iphone-<lang>.webp`, same recipes, from the App Store
captures `screenshots/<lang>/{iphone,mac}`. **Dark only**: `tools/build_l10n.py` uses one file for both themes.
iPad landscape, iPhone Duo and the AI report stay in English.

## AI analysis section (separate from the device rotators)

Static iPhone captures of the Advisor report, shown in the `#ai-analysis` section of
both home pages (`<img loading="lazy">` with explicit width/height).

| Files | Shows | Source |
|-------|-------|--------|
| `advisor-iphone-{en,it}.webp` | Advisor report: risk score out of 100 and overview | Holdings **Demo** build on the iPhone Simulator, `-screenshotRoute advisor -advisorScenario homeAndMortgage` (reference sample), language `-AppleLanguages "(en)"` / `"(it)" -AppleLocale it_IT` |
| `advisor-allocation-iphone-{en,it}.webp` | Advisor report scrolled to allocation by asset class and currency | same launch, scrolled to the allocation card |

Both are composed into the App Store screenshot tool's iPhone frame
(`macos-holdings/marketing/app-store-screenshots/assets/iphone-frame.png`, 1050x2127, screen window
x=58 y=51 935x2025, corner radius 140): the capture is resized to 935x2025, masked with rounded corners,
pasted under the frame on a transparent canvas, then scaled to 520 px wide (webp with alpha, 520x1053).
The `-dark` file is the same recipe with the dark capture.

**Do not use the old ImageMagick `-compose CopyOpacity` recipe** (it made the screen semi-transparent, so on the
white page a dark capture came out washed out and grey: the "black and white" Goals shots, T-887). Use Pillow:

```python
from PIL import Image, ImageDraw
raw = Image.open("capture.png").convert("RGB").resize((935, 2025), Image.LANCZOS)
mask = Image.new("L", (935, 2025), 0); ImageDraw.Draw(mask).rounded_rectangle((0, 0, 934, 2024), 140, fill=255)
canvas = Image.new("RGBA", (1050, 2127), (0, 0, 0, 0)); canvas.paste(raw.convert("RGBA"), (58, 51), mask)
canvas = Image.alpha_composite(canvas, Image.open("iphone-frame.png").convert("RGBA"))
canvas.resize((520, 1053), Image.LANCZOS).save("out.webp", "WEBP", quality=85, alpha_quality=100, method=6)
```

The allocation shot needs the report scrolled to the allocation card (`-advisorScrollTo allocation`, a Demo-only
launch argument, see T-887; the Simulator can't scroll by script otherwise). Launch:
`-screenshotRoute advisor -advisorScenario homeAndMortgage [-advisorScrollTo allocation] -AppleLanguages "(en)"`.

## Goals section (1.5)

`goal-fire-iphone-{en,it}.webp` (financial-independence goal, route `goalFire`) and
`goals-gallery-iphone-{en,it}.webp` (new-goal preset gallery, route `goalsGallery`), shown in
`#goals`: the raw App Store captures `screenshots/<lang>/iphone/<name>.png` composed into the
iPhone frame with the same recipe as the AI analysis shots.

## Social card (separate folder)

`../social/og-card-3.png` — **1200×630** Open Graph / Twitter card for link previews (the 1.2 design: dark glow background, iPhone Duo + iPhone). Give a new design a new file name, since social networks cache previews by URL.
