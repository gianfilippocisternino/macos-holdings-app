# Screenshot assets

The home pages show each screenshot **inside a CSS device mockup** (MacBook, iPad,
iPhone). Each device auto-rotates through a set of screenshots with a crossfade
(see the rotator script at the bottom of `index.html` / `it/index.html`).

Files are numbered per device; `*-1` is shown first. To change the order, rename;
to add/remove a slide, add/remove the matching `<img class="shot">` in both
`index.html` and `it/index.html`.

| Device  | Files            | Notes |
|---------|------------------|-------|
| Mac     | `mac-1..5.webp`   | macOS **window captures with transparent margins** — they float on the wallpaper drawn in CSS (`.macbook .screen` background). Shown with `object-fit: contain`. |
| iPad    | `ipad-1..4.webp`  | Full-screen iPad captures (opaque), 3:4 **portrait**, `object-fit: cover`. |
| iPhone  | `iphone-1..7.webp`| Full-screen iPhone captures (opaque), 9:19.5 portrait, `object-fit: cover`. |

Source captures are the raw App Store captures in the app repo
(`macos-holdings/marketing/app-store-screenshots/screenshots/en/{mac,ipad,iphone}/`,
taken from the Holdings Demo build), converted with ImageMagick:

```bash
SRC=../macos-holdings/marketing/app-store-screenshots/screenshots
# iPhone 1..7: history overview goal-fire geography monthly assets live-prices (1.5, T-869; SRC/en/<platform>)
magick $SRC/iphone/<name>.png -resize 520x -quality 82 iphone-N.webp
# iPad 1..4: monthly overview history goal-fire
magick $SRC/ipad/<name>.png -resize 750x -quality 82 ipad-N.webp
# Mac 1..5: history monthly live-prices overview goal-fire
magick $SRC/mac/<name>.png -resize 1292x792 -background none -gravity center \
  -extent 1300x800 -quality 85 -define webp:alpha-quality=100 mac-N.webp
```

Keep new files under ~300 KB each.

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
placed under the frame on a transparent canvas, then scaled to 520 px wide (webp with alpha, 520x1053).

```bash
F=.../marketing/app-store-screenshots/assets/iphone-frame.png
magick -size 935x2025 xc:none -fill white -draw "roundrectangle 0,0 934,2024 140,140" mask.png
magick advisor-report-<lang>.png -resize 935x2025! mask.png -alpha off -compose CopyOpacity -composite \
  -background none -extent 1050x2127-58-51 "$F" -compose over -composite \
  -resize 520x -quality 85 -define webp:alpha-quality=100 advisor-iphone-<lang>.webp
# same for advisor-allocation-<lang>.png -> advisor-allocation-iphone-<lang>.webp
```

## Goals section (1.5)

`goal-fire-iphone-{en,it}.webp` (financial-independence goal, route `goalFire`) and
`goals-gallery-iphone-{en,it}.webp` (new-goal preset gallery, route `goalsGallery`), shown in
`#goals`: the raw App Store captures `screenshots/<lang>/iphone/<name>.png` composed into the
iPhone frame with the same recipe as the AI analysis shots.

## Social card (separate folder)

`../social/og-card-2.png` — **1200×630** Open Graph / Twitter card for link previews (the 1.2 design: dark glow background, iPhone Duo + iPhone). Give a new design a new file name, since social networks cache previews by URL.
