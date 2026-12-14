---
name: pdf-documents
description: Creates real multi-page PDF files (headings, paragraphs, tables, a chart or image) and reads existing PDFs. Use whenever the user asks for a PDF, a PDF report, or to read/extract text from a .pdf file.
license: MIT
---

# PDF documents

## Check first

Run `python3 -c "import reportlab, pypdf"`. If either is missing, ask to install it (`pip install reportlab pypdf`)
into the project's own environment before continuing; never invent a PDF's contents without actually writing one.

For Arabic text, also check `python3 -c "import arabic_reshaper, bidi.algorithm"`. Without these two packages, or
without an Arabic-capable font on this machine, `pdf_create` refuses Arabic text with a plain error instead of
writing a PDF with broken (reversed, unjoined) Arabic letters. If that happens, say so plainly to the user: offer to
install `arabic_reshaper` and `python-bidi` (approval needed, like any package install), or to write the document in
Latin script instead. Never ship a PDF whose Arabic text is garbled and call it done.

## Creating a PDF

Call `pdf_create` with:
- `path`: where to write it (inside the workspace, or an absolute path the user named).
- `title`: optional document title (shown on the first page and in the PDF's metadata).
- `blocks`: an ordered list of content blocks, each one of:
  - `{"type": "heading", "text": "...", "level": 1}` (level 1 or 2)
  - `{"type": "paragraph", "text": "..."}`
  - `{"type": "table", "headers": ["A", "B"], "rows": [["1", "2"], ["3", "4"]]}`
  - `{"type": "chart", "chart_type": "bar"|"line"|"pie", "labels": [...], "values": [...], "chart_title": "..."}`
    (drawn with matplotlib when it is installed; refused with a plain error otherwise, never a blank space pretending
    to be a chart)
  - `{"type": "image", "path": "existing/image.png", "width_in": 4}` (an existing image file; never invented)
  - `{"type": "page_break"}`

The real file is reopened with `pypdf` right after writing and its real page count is returned — report that number,
never a guess. A single block with a lot of text or many table rows can span more than one page by itself (reportlab
lays it out automatically); do not assume one block equals one page.

Example (a short two-page report with a table and a chart):
```
pdf_create(path="reports/q3.pdf", title="Q3 Summary", blocks=[
  {"type": "heading", "text": "Q3 Summary", "level": 1},
  {"type": "paragraph", "text": "Revenue grew across all three regions this quarter."},
  {"type": "table", "headers": ["Region", "Revenue"], "rows": [["North", "120"], ["South", "95"], ["East", "140"]]},
  {"type": "page_break"},
  {"type": "heading", "text": "Trend", "level": 2},
  {"type": "chart", "chart_type": "bar", "labels": ["North", "South", "East"], "values": [120, 95, 140], "chart_title": "Revenue by region"},
])
```

## Reading a PDF

Call `pdf_read` with `path` (and optional `max_pages`) for the page count and the extracted text of each page.

## Arabic text, honestly

Reportlab draws glyphs in logical order and does not shape or reorder Arabic by itself. This skill reshapes Arabic
runs with `arabic_reshaper` and reorders them for display with `python-bidi` before drawing, and selects an
Arabic-capable font already on the machine (checked by `fc-match :lang=ar`, or a short list of known Arabic-capable
font files such as `FreeSerif`, `Noto Naskh Arabic` or `Tahoma`; no font is bundled with this skill or downloaded).
This gives correctly joined, right-to-left Arabic at the paragraph level, and `table` blocks reverse their column
order (not just the text inside each cell) when the document is Arabic, so the first header reads right-most as
expected. It does not implement full mixed-direction in-line bidi (an Arabic sentence with an embedded Latin phrase
keeps the phrase in its own order but the line is not re-flowed character by character beyond what `python-bidi`'s
paragraph algorithm already does) — say so if asked for more than that. When the packages or a usable font are not present, `pdf_create` returns `ok: false` with
`"reason": "arabic_unavailable"` and the exact missing piece, rather than writing unreadable text.

## Verify

After writing, confirm the real path, the real page count from reopening the file, and (for Arabic content) which
font was used. If `pdf_create` returns `ok: false`, report the reason exactly as given; do not claim the PDF exists.
