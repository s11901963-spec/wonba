# Professional design (WONBA)

Make designs a paying client would accept. Every design is ONE HTML file (`designs/<short-english-name>/index.html`
in the workspace), drawn at its real size, then checked with `design_check` and fixed until it passes.

## 1. Decide before drawing
- Format and size (use `design_check` format names): poster 1240x1754 (A4) · square 1080x1080 · story 1080x1920 ·
  landing 1440x900 (scrolls) · card 1050x600 · banner 1500x500 · slide 1920x1080 · mobile 390x844.
- One message, one hierarchy: headline (what), support line (why), details (when/where/price), call to action.
- Mood → palette of 1 dominant + 1 accent + neutrals. Examples: warm café (#3B2414 bg, #F4E1C1 text, #E39B45 accent);
  luxury (#0E0E10, #F5F1E8, #C8A45C); fresh/health (#F3FAF4, #12372A, #2FBF71); tech (#0B1020, #E8ECF8, #5B8CFF);
  kids (#FFF6E5, #1F2A44, #FF6B6B + #4ECDC4). Never more than 2 saturated colours.

## 2. Layout rules
- Fixed canvas for print/social: `html,body{margin:0;width:Wpx;height:Hpx;overflow:hidden}` and a `.canvas` of the
  same size with `position:relative`. Landing pages scroll and must be responsive (`max-width`, `clamp()`).
- 8-point spacing scale (8,16,24,32,48,64,96). Margins ≥ 6% of the short side; nothing important within 4% of edges.
- Grid: 12 columns (landing) or a clear 2–3 zone split (poster). Align everything to it; one strong focal point.
- Type scale ×1.25–1.333: e.g. 96 / 64 / 40 / 28 / 20. Headline 2–6 words. Body line length 45–75 characters.
- Max 2 font families. Arabic: "IBM Plex Sans Arabic", "Tajawal" or "Cairo" (Google Fonts `<link>`), English pairs
  "Inter"/"Poppins"; always add fallbacks: `font-family:"Tajawal",system-ui,sans-serif`.
- Arabic designs: `<html lang="ar" dir="rtl">`, line-height 1.6–1.8 for body, no letter-spacing on Arabic.
- Contrast ≥ 4.5:1 for normal text, ≥ 3:1 for text ≥ 24px. Put text on images only over a dark/light overlay.
- Depth with restraint: one shadow style (`0 10px 30px rgba(0,0,0,.18)`), radius 12–24px consistently.
- Pictures: CSS shapes, gradients, inline SVG illustrations or icons; no external image links that may break.

## 3. Craft details that make it look professional
- Big, confident headline; generous white space; consistent alignment; visual rhythm (repeat a shape/accent).
- Use real content (names, dates, prices) the user gave; never "Lorem ipsum".
- Buttons/CTA: high contrast accent, ≥ 44px tall, clear verb ("احجز الآن").
- Social formats: key text inside the central 80% (safe area for app UI overlays on stories).

## 4. Check and fix (mandatory)
1. `design_check(path, format)` → read every issue.
2. Fix them all (move inside the canvas, shorten text, raise contrast, enlarge type, remove overlaps, ≤ 3 fonts).
3. Check again until `passed: true`, then describe the design briefly and offer `publish_page` for a public link.
