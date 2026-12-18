#!/usr/bin/env python3
"""Convert Microsoft Publisher (.pub) files to PDF, Word, HTML, text and pictures, without Publisher.

Each .pub gets its own folder in the output folder:
  <name>/<name>.pdf     the pages, ready to print or share
  <name>/<name>.docx    editable in Word, Google Docs, Pages or LibreOffice
  <name>/<name>.html    opens in any browser: page view (looks like the publication) + reading view
  <name>/<name>.txt     all the text in reading order
  <name>/images/        every picture at full quality, plus .svg copies of Windows clip art (WMF)
Optional: <name>.md (Markdown) and <name>.json (text, styles, positions). A conversion-report.csv
lists every file, what was written and anything that went wrong.

PDF engines (auto picks the first one available):
  browser      Chrome, Edge, Chromium or Brave prints this tool's page view (colors, boxes, pictures)
  libreoffice  LibreOffice's own Publisher import (free, optional); long linked stories can overlap
  builtin      text-only PDF, no extra software
Set PUB_CONVERTER_SOFFICE or PUB_CONVERTER_BROWSER to point at a program in an unusual place.

Examples:
  python3 convert.py flyer.pub -o converted
  python3 convert.py ~/Documents/Newsletters -o converted              # a whole folder
  python3 convert.py old-files.zip -o converted --to pdf,docx
  python3 convert.py flyer.pub -o converted --to all --pdf-engine browser

Exit code: 0 when every file converted, 1 when none did or the input/output is wrong, 3 when some
did and some didn't. Markdown summary by default, JSON with --json.
"""
import argparse
import csv
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import minipdf  # noqa: E402
import pubkit  # noqa: E402
import pubrender  # noqa: E402

FORMATS = ["pdf", "docx", "html", "txt", "images", "md", "json"]
DEFAULT = ["pdf", "docx", "html", "txt", "images"]
ENGINES = ["auto", "libreoffice", "browser", "builtin"]


def parse_formats(value):
    if value.strip().lower() == "all":
        return list(FORMATS)
    out = []
    for part in value.split(","):
        p = part.strip().lower().lstrip(".")
        p = {"word": "docx", "doc": "docx", "text": "txt", "markdown": "md", "htm": "html",
             "pictures": "images", "image": "images"}.get(p, p)
        if not p:
            continue
        if p not in FORMATS:
            raise argparse.ArgumentTypeError("unknown format %r (choose from %s, or all)" % (part, ", ".join(FORMATS)))
        if p not in out:
            out.append(p)
    if not out:
        raise argparse.ArgumentTypeError("no formats given")
    return out


def write_images(doc, names, folder):
    """Every picture as stored, plus an .svg copy of WMF clip art. Returns how many files were written."""
    if not doc.images:
        return 0
    os.makedirs(folder, exist_ok=True)
    n = 0
    for img in doc.images:
        name = names[img.index]
        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(img.data)
        n += 1
        svg = pubrender.svg_for(img)
        if svg:
            with open(os.path.join(folder, name.rsplit(".", 1)[0] + ".svg"), "w", encoding="utf-8") as fh:
                fh.write(svg)
            n += 1
    return n


def make_pdf(doc, data, title, names, pdf_path, engine, tools):
    """Write the PDF with the chosen engine (auto falls back in order). Returns (engine used, note)."""
    order = ["browser", "libreoffice", "builtin"] if engine == "auto" else [engine]
    tried = []
    for eng in order:
        if eng == "libreoffice":
            soffice = tools.setdefault("libreoffice", pubkit.find_libreoffice())
            if not soffice:
                tried.append("LibreOffice isn't installed")
                continue
            if pubkit.libreoffice_pdf(soffice, data, pdf_path):
                if doc.version == "Publisher 97":
                    return "libreoffice", ("LibreOffice can garble non-English text and add blank pages in "
                                           "Publisher 97 files; check it against the .txt")
                return "libreoffice", ""
            tried.append("LibreOffice couldn't open it")
        elif eng == "browser":
            browser = tools.setdefault("browser", pubkit.find_browser())
            if not browser:
                tried.append("no Chrome, Edge, Chromium or Brave found")
                continue
            view = "pages" if doc.layout and doc.pages else "read"
            with tempfile.TemporaryDirectory() as tmp:
                html_path = os.path.join(tmp, "print.html")
                with open(html_path, "w", encoding="utf-8") as fh:
                    fh.write(pubrender.render_print_html(doc, title, names, view=view))
                if pubkit.browser_pdf(browser, html_path, pdf_path):
                    return "browser", "" if view == "pages" else "page layout unreadable, printed the reading view"
            tried.append("the browser couldn't print it")
        else:
            pdf = minipdf.TextPDF(page="a4" if abs(doc.width - 8.27) < 0.1 else "letter", title=title)
            first = True
            for line in pubrender.render_text(doc).split("\n"):
                if line.startswith("=== ") and line.endswith(" ==="):
                    if not first:
                        pdf.page_break()
                    first = False
                    pdf.text(line.strip("= "), size=13, bold=True, gap=6)
                else:
                    pdf.text(line.replace("\t", "    "), size=10)
            pdf.save(pdf_path)
            note = "text only (%s)" % "; ".join(tried) if tried else "text only"
            if pdf.unprintable:
                note += "; %d characters outside Western European text show as ?" % pdf.unprintable
            return "builtin", note
    return None, "; ".join(tried)


def convert_one(src, outdir, stem, formats, engine, tools):
    row = {"file": src.label, "status": "failed", "folder": stem, "version": "", "pages": None, "words": None,
           "pictures": None, "written": "", "pdf_engine": "", "notes": ""}
    doc, err = pubkit.load(src)
    if err:
        row["notes"] = err
        return row
    data = src.read()
    folder = os.path.join(outdir, stem)
    os.makedirs(folder, exist_ok=True)
    names = pubrender.picture_names(doc)
    title = os.path.splitext(os.path.basename(src.label))[0] or stem
    written, notes = [], list(doc.warnings)
    row.update(version=doc.version, pages=len(doc.pages), words=doc.word_count(), pictures=len(doc.images))

    def path(ext):
        return os.path.join(folder, stem + "." + ext)

    for fmt in formats:
        try:
            if fmt == "html":
                with open(path("html"), "w", encoding="utf-8") as fh:
                    fh.write(pubrender.render_html(doc, title, names))
            elif fmt == "txt":
                with open(path("txt"), "w", encoding="utf-8") as fh:
                    fh.write(pubrender.render_text(doc))
            elif fmt == "md":
                with open(path("md"), "w", encoding="utf-8") as fh:
                    fh.write(pubrender.render_markdown(doc, title, names))
            elif fmt == "json":
                with open(path("json"), "w", encoding="utf-8") as fh:
                    json.dump(pubrender.to_json(doc, names, src.label), fh, indent=2, ensure_ascii=False)
            elif fmt == "docx":
                pubrender.write_docx(doc, names, path("docx"), title)
            elif fmt == "images":
                if not write_images(doc, names, os.path.join(folder, "images")):
                    continue
                written.append("images")
                continue
            elif fmt == "pdf":
                used, note = make_pdf(doc, data, title, names, path("pdf"), engine, tools)
                if not used:
                    notes.append("no PDF: " + note)
                    continue
                row["pdf_engine"] = used
                if note:
                    notes.append("PDF: " + note)
            written.append(fmt)
        except (OSError, ValueError, KeyError, IndexError, MemoryError, RecursionError) as e:
            notes.append("%s failed: %s" % (fmt, e))
    n_un = len(doc.unplaced_stories())
    if n_un:
        notes.append("%d text box%s weren't on any page; they're at the end of each file"
                     % (n_un, "" if n_un == 1 else "es"))
    no_pos = sum(1 for p in doc.pages for s in p.shapes
                 if s.x is None and s.text_id in doc.stories and doc.stories[s.text_id].text.strip())
    if no_pos and doc.layout:
        notes.append("%d text box%s had no position; their text is in the reading view, Word and text files"
                     % (no_pos, "" if no_pos == 1 else "es"))
    row["written"] = ", ".join(written)
    row["notes"] = "; ".join(dict.fromkeys(notes))
    row["status"] = "converted" if written else "failed"
    if written and any(n.startswith(("no PDF", "docx failed", "html failed", "pdf failed")) for n in notes):
        row["status"] = "partly converted"
    return row


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n", 1)[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help=".pub files, folders or .zip files")
    ap.add_argument("-o", "--out", required=True, help="output folder (created if missing)")
    ap.add_argument("--to", type=parse_formats, default=list(DEFAULT),
                    help="comma list from %s, or all (default: %s)" % (",".join(FORMATS), ",".join(DEFAULT)))
    ap.add_argument("--pdf-engine", choices=ENGINES, default="auto", help="how to make the PDF (default: auto)")
    ap.add_argument("--overwrite", action="store_true", help="replace earlier results in the output folder")
    ap.add_argument("--no-recursive", action="store_true", help="only look at the top level of folders")
    ap.add_argument("--json", action="store_true", help="print JSON instead of markdown")
    a = ap.parse_args(argv)

    try:
        sources, notes = pubkit.collect(a.inputs, recursive=not a.no_recursive)
    except pubkit.InputError as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1
    if not sources:
        print("Error: no .pub files found (%s)" % "; ".join(notes or ["nothing to read"]), file=sys.stderr)
        return 1
    outdir = os.path.abspath(os.path.expanduser(a.out))
    if os.path.exists(outdir) and not os.path.isdir(outdir):
        print("Error: %s is a file, not a folder" % a.out, file=sys.stderr)
        return 1
    used, stems = set(), []
    for src in sources:
        stems.append(pubkit.safe_stem(src.label, used))
    clash = [s for s in stems if os.path.exists(os.path.join(outdir, s)) and os.listdir(os.path.join(outdir, s))]
    if clash and not a.overwrite:
        print("Error: %s already has results for %s. Use --overwrite to replace them, or pick another -o folder."
              % (a.out, ", ".join(clash[:5]) + (" and %d more" % (len(clash) - 5) if len(clash) > 5 else "")),
              file=sys.stderr)
        return 1
    os.makedirs(outdir, exist_ok=True)
    tools, rows = {}, []
    for src, stem in zip(sources, stems):
        if a.overwrite:
            target = os.path.join(outdir, stem)
            if os.path.isdir(target):
                shutil.rmtree(target)
        rows.append(convert_one(src, outdir, stem, a.to, a.pdf_engine, tools))
    report = os.path.join(outdir, "conversion-report.csv")
    fields = list(rows[0].keys())
    earlier = []
    if os.path.exists(report):  # keep rows of earlier runs into the same folder, except folders redone now
        redone = {r["folder"].lower() for r in rows}
        try:
            with open(report, newline="", encoding="utf-8-sig") as fh:
                earlier = [r for r in csv.DictReader(fh) if (r.get("folder") or "").lower() not in redone
                           and os.path.isdir(os.path.join(outdir, r.get("folder") or "\0"))]
        except (OSError, csv.Error, UnicodeDecodeError):
            earlier = []
    with open(report, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in earlier:
            w.writerow(r)
        for r in rows:
            w.writerow({k: _csv_safe("" if v is None else v) for k, v in r.items()})
    ok = [r for r in rows if r["status"] != "failed"]
    if a.json:
        print(json.dumps({"output_folder": outdir, "report": report, "files": rows, "notes": notes},
                         indent=2, ensure_ascii=False))
    else:
        print(render_md(rows, outdir, notes))
    if not ok:
        return 1
    return 3 if len(ok) < len(rows) else 0


def _csv_safe(v):
    """Stop spreadsheet apps from running a cell as a formula."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def render_md(rows, outdir, notes):
    ok = [r for r in rows if r["status"] != "failed"]
    out = ["# Converted %d of %d Publisher files" % (len(ok), len(rows)), "", "Output folder: %s" % outdir, ""]
    out.append("| File | Folder | Status | Pages | Words | Pictures | Written | PDF made with | Notes |")
    out.append("|---|---|---|---:|---:|---:|---|---|---|")
    for r in rows:
        cells = [r["file"], r["folder"], r["status"]] + ["" if r[k] is None else r[k] for k in ("pages", "words", "pictures")] + \
            [r["written"], r["pdf_engine"], r["notes"]]
        out.append("| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ") for c in cells) + " |")
    out += ["", "Full list: conversion-report.csv in the output folder."]
    if any(r["pdf_engine"] == "builtin" and "text only (" in r["notes"] for r in rows):
        out.append("Some PDFs are text only. Install Chrome (or LibreOffice, both free) for PDFs that look like "
                   "the pages.")
    for n in notes:
        out.append("Note: %s" % n)
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.exit(main())
