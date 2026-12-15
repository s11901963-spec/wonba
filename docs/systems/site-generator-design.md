# Starter website design (`siteFiles()` in `site/wonba-app.js`)

Written before the code, as this project's rule requires. Scope: only the visual quality of the starter site that
`create_website` / `siteFiles(name, description)` generates — not `check_website`'s parsing logic, not
`preview_html`, not the offline `/site` command dispatch. Those are read-only inputs here and must keep working
unchanged (see "contract kept" below).

## The complaint

The project owner personally tried this tool (asked it to build a portfolio site) and judged the result: it does
the basic things, but the design is weak — plain HTML/CSS/JS, no icons, no real design; a bare, un-worked prototype.

## What the old `siteFiles()` actually produced (read before writing a line of the new one)

- **HTML**: one `<header>` with an `<h1>` + one sentence, then a `<main>` with a single `<section class="cards">`
  holding exactly three `<article>` blocks ("من نحن" / "خدماتنا" / "تواصل" with an email form), then one stray
  `<button id="like">` outside any section, then a one-line `<footer>`. No hero/intro separate from the header, no
  projects/work grid (a portfolio generator with no place to list projects), no icons anywhere, no nav.
- **CSS**: `font-family:system-ui,sans-serif` with no scale at all — `h1` has one `clamp()` size, every other
  heading/paragraph is the untouched browser default. One accent color (`#ff4f00`) used only on the button. Flat
  `#f6f5f2` background, one generic `box-shadow`, no spacing scale (ad-hoc `padding:48px 6vw` / `18px` / `24px 6vw`
  values with no relation to each other). No responsive breakpoints beyond the auto-fit grid.
- **JS**: a "like" counter and a client-side email-format check on the contact form. Fine, kept as-is.

This matches the owner's verdict exactly: it "does the basics" (valid document, a contact form, a working script)
but reads as an untouched boilerplate — no icons, no type scale, no hero, no real hierarchy.

## What I'm changing

1. **Icons** — a small set of hand-authored inline SVG icons (mail, arrow/link, github-style circle, globe) defined
   once in the HTML as a hidden `<svg><symbol>` sprite and referenced with `<use href="#icon-x">`. No icon font, no
   CDN — must stay offline-safe. Used in the contact section and project-card footers.
2. **Typography** — a real scale via CSS custom properties (`--fs-1` … `--fs-6` using `clamp()`), a heavier display
   weight for the hero headline, tighter `letter-spacing` on large text, `line-height` tuned per role (tight for
   headings, relaxed for body). Still `system-ui`-first stacks (`"Segoe UI"`, `Tahoma`, `Geneva`, `Verdana` fallbacks
   for Arabic glyph coverage) — no external font request.
3. **Layout** — hero section (name/title + one-line pitch + two CTA buttons with icons), a projects/work section
   with an actual 3-card grid (image placeholder block + title + tag + link, not a bare `<article>` of text), a
   skills/about strip, and a contact section + footer. A `--space-*` scale (4/8/12/16/24/32/48/64/96px) replaces the
   old ad-hoc numbers. Mobile-first with two real breakpoints (`600px`, `960px`).
4. **Color** — one intentional dark/light duotone palette: deep near-black ink background for the hero
   (`#0f1115`-ish) against a warm off-white page (`#faf8f5`), a single confident accent reused everywhere
   (amber `#e8862b`-ish, distinct from the generic indigo/purple "AI slop" gradient look), and real borders instead
   of relying only on shadow. No gradient blobs, no pill/eyebrow tag over the hero.
5. **Personalization stays obvious** — headline still reads `${title}` from the name/description the user gave, and
   every project card is explicitly a `[اسم المشروع]`-style placeholder the user is clearly meant to replace, so the
   "starter" promise is not lost the moment it looks polished.
6. **Still 3 files.** No new file added — the SVG sprite lives inline in `index.html`, icon-related CSS lives in
   `style.css` with the rest.

## Contract kept (must not break)

- `create_website` still returns `{ folder, files: ["index.html","style.css","script.js"] }`, writing exactly those
  three paths under `name/`.
- `checkSite()` parses `index.html`, requires a non-empty `<title>`, and verifies every local `href`/`src` referenced
  by `link`/`script`/`img` tags actually exists on disk. The new HTML must keep `<title>${title}</title>`, must not
  reference any external asset path besides `style.css` and `script.js` (no new files, no external CDN links), and
  any `<img>` placeholders must either be omitted or use a scheme `checkSite` already skips (`data:`), never a bare
  relative path that doesn't exist.
- `preview()` inlines `style.css` and `script.js` into an iframe `srcdoc` by regex-matching
  `<link ... href="*.css">` and `<script ... src="*.js"></script>`; the new HTML must keep exactly one `<link
  rel="stylesheet" href="style.css">` and one `<script src="script.js"></script>` tag in that literal shape (no
  extra attributes that would break the existing regexes, e.g. no `type="module"`, no `async`/`defer` since the
  regex doesn't care but keep it simple).
- Language stays Arabic (`lang="ar" dir="rtl"`), matching existing behavior — `siteFiles` never looked at a language
  parameter, so no i18n logic is added or removed, only the visual template.

## Verification plan

No Playwright/Puppeteer/headless-browser tooling exists anywhere in this repo (checked `tests/` and
`package.json` — none present, and `node_modules` has neither `playwright` nor `puppeteer` installed). Verification
is therefore: (1) generate the real output of the new `siteFiles()` to disk with a small Node/JS harness, (2) run
the existing `check_website`-equivalent logic (a JSDOM-free read + regex check mirroring `checkSite`) against that
output, (3) manually read the generated HTML/CSS for validity, no leftover placeholders in the wrong place, and no
selector that doesn't exist in the HTML. This is stated plainly in the final report rather than claiming a visual
render that wasn't actually produced.
