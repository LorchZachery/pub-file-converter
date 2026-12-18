# Outputs

`convert.py INPUT -o OUT` writes one folder per .pub file plus a report:

```
OUT/
  conversion-report.csv
  Spring Newsletter/
    Spring Newsletter.pdf
    Spring Newsletter.docx
    Spring Newsletter.html
    Spring Newsletter.txt
    images/
      page-01-picture-1.jpg
      page-02-picture-1.wmf
      page-02-picture-1.svg
```

`--to` picks formats: `pdf, docx, html, txt, images` by default, plus `md` and `json`; `--to all` writes all seven.

## HTML (`.html`)

One self-contained file: pictures are embedded once each, nothing is loaded from the internet, and its security policy blocks network requests. Two tabs:

- **Page view**: each page at its real size, with every text box, table, picture, colored box, line, freeform shape and simple shape (stars, triangles, diamonds) placed where Publisher put it, rotated as in Publisher and in Publisher's stacking order. Text in a substitute font that runs longer than its box is shrunk slightly so no line is lost. Shared elements from the master page (headers, page numbers, background bars) are drawn on each page that uses it.
- **Reading view**: the same content top to bottom in reading order (columns read left to right, then down), with links that can be clicked, followed by pictures not on any page and the list of links.

Printing the page view (Ctrl+P / Cmd+P, Save as PDF) gives the same PDF the browser engine makes.

## Word (`.docx`)

For editing. Keeps paragraphs, bold, italic, underline, sizes, fonts, colors, alignment, bullets, links, tables and pictures (also old WMF/EMF clip art, which Word draws), in reading order, with a page break between publication pages and the publication's page size and orientation. It does not keep text boxes at fixed positions; that is what makes it easy to edit. Opens in Word, Google Docs, Pages and LibreOffice.

## PDF (`.pdf`)

| Engine | When used | Looks like |
|---|---|---|
| browser | Chrome, Edge, Chromium or Brave found (auto picks this first) | The page view: positions, colors, pictures, clip art |
| libreoffice | `--pdf-engine libreoffice`, or auto when no browser | LibreOffice's own Publisher import; good with fonts and WordArt, but stories that flow between linked boxes can overlap |
| builtin | Neither found | Text only, page by page; Western European characters only (others print as `?` and the report says how many) |

Fonts: the PDF uses fonts installed on the computer. A missing font (Rockwell, Franklin Gothic, Gill Sans) is replaced by a similar serif or sans-serif font, so lines can break differently from Publisher.

## Text (`.txt`) and Markdown (`.md`)

All text in reading order under `=== Page N ===` headings, tables as tab-separated rows, then any text not on a page and the links. Markdown adds headings for pages, bold/italic, links, tables and picture links into `images/`.

## Pictures (`images/`)

Every picture stored in the publication (not the small pattern tiles used as shape fills) at its original quality and format (JPEG, PNG, GIF, BMP, TIFF, WMF, EMF, PICT). Names say where each was: `page-02-picture-1.jpg`, `every-page-picture-1.png` (from the master page), `unplaced-picture-1.png` (stored in the file but not on any page, for example on the scratch area). Old Windows clip art (`.wmf`) also gets an `.svg` copy that any browser or design app opens.

## JSON (`.json`)

`source`, `version`, `page_size_in`, `pages` (each with `items`: kind, `box_in` [x, y, width, height in inches from the top-left], `story` id, `picture` file), `stories` (id, text, paragraphs with spans and their styles), `pictures` (file, format, bytes, on_page, pixels), `fonts`, `links`, `metadata`, `warnings`.

## conversion-report.csv

One row per input, kept across runs into the same folder (a file converted again replaces its row): `file, status (converted / partly converted / failed), folder, version, pages, words, pictures, written, pdf_engine, notes`. UTF-8 with a byte order mark so Excel shows accents; cells that look like formulas are neutralized.
