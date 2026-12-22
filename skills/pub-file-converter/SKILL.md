---
name: pub-file-converter
description: "Microsoft Publisher .pub file converter that runs tested scripts on the real file instead of guessing. Use it whenever someone has a .pub file (a flyer, newsletter, brochure, card, menu or calendar made in Microsoft Publisher) and asks how to open it, what it says, or to read, view or convert it, without Publisher, on a Mac, Chromebook, Windows or Linux, or after Publisher left Microsoft 365. Converts PUB to PDF, PUB to Word (DOCX) so the text and pictures can be edited in Word, Google Docs or Pages, PUB to HTML (a page view that places every text box, picture, colored box and line where Publisher put it, plus a reading view), PUB to text and Markdown, and saves every picture at full quality with SVG copies of old Windows clip art. Reads Publisher 97, 98, 2000, 2002 and 2003 to 365 files, single files, folders or zips, reports pages, words, fonts, links and pictures, and explains damaged or unsupported files in plain words."
license: MIT
compatibility: Python 3.9+ standard library. Works offline; no Publisher, no account, no upload. PDFs look best with Chrome, Edge, Chromium or Brave installed (or LibreOffice); otherwise a built-in writer makes a text-only PDF.
metadata:
  author: Lorch Labs LLC
  version: "1.1.0"
---

# PUB File Converter

Open and convert Microsoft Publisher `.pub` files with deterministic scripts. A .pub is a binary OLE file: **never try to read one in the chat, guess its contents, or retype its text into a document by hand**. Run the scripts, then report what they printed.

## Ground rules (always)

- **Inspect first.** Run `info.py` on the input. It names the Publisher version, page count and size, words, text boxes, tables, pictures by format, fonts, links and author, and lists files it can't read with the reason.
- **Never change the user's files.** The scripts only read them and write into a new output folder (`-o`). `convert.py` refuses a folder that already has results for the same file unless `--overwrite`, and even then it deletes only files it wrote itself; a folder holding other files is refused, so pick another `-o`.
- **Report every count and note** the scripts print: files converted and failed, pages, pictures, which PDF engine made each PDF, text boxes that weren't on any page, damaged parts. Never summarize a note away.
- **Set expectations about the look.** The page view and PDF place every text box, picture, table, colored box and line where Publisher put it, but fonts the computer doesn't have are swapped for similar ones (text that would overflow is shrunk slightly), and WordArt, gradients, picture fills, borders made of pictures (BorderArt), shadows, picture cropping and some rare preset shapes aren't drawn. The Word file is for editing: it keeps the text, styles, links, tables and pictures in reading order, one page of the publication after another, not the exact layout. Say this before the user relies on either.
- **The text is always complete.** Even when the layout can't be read, every word is in the .txt, .docx, .md and the HTML reading view. Say so when a file has layout notes.

## Running the scripts

Scripts are in `scripts/` next to this file and need only Python 3.9+. Paths are relative to this skill's folder, for example `python3 scripts/info.py ~/Downloads/flyer.pub`. Both scripts have `--help`, print a markdown report by default and JSON with `--json`. Exit code 0 means every file worked, 3 means some did and some didn't, 1 means none did or the input was wrong (the message says why), 2 is a mistyped option. On Windows, use `py` (or `python`) if `python3` isn't found.

**The user didn't say where the file is?** Don't ask for a path. Run `info.py` with no file (or `find_files.py`, with a folder to look in another place): it lists the likely files in Downloads, Desktop and Documents, newest first, with the next command. Name the one you are about to use, so the user can say if it's the wrong one. It reads only file names and the names inside zips.

Inputs: `.pub` files, folders (subfolders included; `--no-recursive` for the top level only) and `.zip` files of .pub files, mixed freely.

## Which command for which request

| The user says | Run |
|---|---|
| "What's in this .pub?", "which Publisher version", "how many pages" | `info.py FILE` |
| "Read me the text", "what does this flyer say" | `info.py FILE --text` |
| "Open this .pub without Publisher", "convert it", "I don't have Publisher anymore" | `convert.py FILE -o converted` (PDF, Word, HTML, text and pictures), then point to the files |
| "Convert PUB to PDF" | `convert.py FILE -o converted --to pdf` |
| "Convert Publisher to Word", "PUB to DOCX", "I need to edit it" | `convert.py FILE -o converted --to docx` |
| "Get the pictures out", "extract images" | `convert.py FILE -o converted --to images` (status "no pictures" means the file has none) |
| "Convert all my Publisher files", "a folder of .pub files" | `convert.py FOLDER -o converted` and show `conversion-report.csv` |
| "For Google Docs" / "for Pages" | `--to docx`, then upload or open the .docx |
| "Markdown" / "JSON with positions" | `--to md` / `--to json`; `--to all` writes everything |

PDF engines: `--pdf-engine auto` (default) uses Chrome, Edge, Chromium or Brave to print the page view; if none is installed it uses LibreOffice's own Publisher import; if neither, a text-only PDF. `--pdf-engine libreoffice` asks for LibreOffice's rendering (sometimes closer for fonts and WordArt, but long stories that flow between boxes can overlap). The report says which engine made each PDF.

## Workflow

1. **Inspect**: `python3 scripts/info.py INPUT`. If the user doesn't have the file yet or can't find their old Publisher files, use `references/getting-pub-files.md`.
2. **Ask only what changes the result**: which formats (default is PDF, Word, HTML, text and pictures), and for PDFs whether they need the closest look (install Chrome or LibreOffice if neither is present) or just the text.
3. **Run** `convert.py`. For a question about the content ("what's the date on the flyer?"), answer from `info.py --text` instead of converting.
4. **Report** in this shape:

```markdown
**Done:** <what was made, where>

| | Count |
|---|---|
| Files converted | ... |
| Pages | ... |
| Pictures saved | ... |
| PDF made with | browser / LibreOffice / text only |

- <each file or folder made, one line each>
- <each note, in plain words>

Open: `<path to the .pdf or .html>`
Next: <one line, e.g. open the .docx in Word or Google Docs to edit>
```

5. Tell the user how to open what was made: double-click the `.html` (any browser, offline; "Page view" and "Reading view" tabs; Print > Save as PDF works too), open the `.docx` in Word, Google Docs, Pages or LibreOffice, and find every picture in `images/`.

Can't do: write .pub files, open Publisher 1.0 or 2.0 files (1991-1993) or files that aren't Publisher files (some `.pub` files are SSH or PGP public keys, which `info.py` recognises), or draw WordArt, BorderArt and gradients. Say so plainly and give the workaround from `references/troubleshooting.md`.

No code execution available? Explain what the scripts would do and point the user to the repository; don't try to parse a .pub in the chat.

## References

- `references/getting-pub-files.md`: where .pub files come from, finding old ones, Publisher's end of support, and which command answers common requests.
- `references/outputs.md`: what each output holds, page view vs reading view, the Word file, PDF engines and their limits, picture names, report columns, JSON layout.
- `references/troubleshooting.md`: files that won't open, wrong or missing fonts, text in the wrong place, missing pictures, garbled characters, what each note means.
