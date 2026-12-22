#!/usr/bin/env python3
"""Inspect Microsoft Publisher (.pub) files without Publisher.

For each file: which Publisher version made it, page count and size, words, text boxes, tables,
pictures by format, fonts, links, author and dates, and anything that looks damaged. With --text it
also prints all the text in reading order, page by page.

Examples:
  python3 info.py flyer.pub
  python3 info.py ~/Documents/Newsletters            # every .pub in a folder (and its subfolders)
  python3 info.py old-files.zip --json
  python3 info.py flyer.pub --text                   # read the text without converting

Exit code: 0 when every file was read, 1 when none could be read or an input is missing,
3 when some were read and some weren't. Markdown by default, JSON with --json.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pubfile  # noqa: E402
import pubkit  # noqa: E402
import pubrender  # noqa: E402


def summarize(doc, label):
    tables = sum(1 for p in doc.pages for s in p.shapes if s.kind == "table")
    boxes = sum(1 for p in doc.pages for s in p.shapes if s.text_id in doc.stories)
    fmt = {}
    for img in doc.images:
        fmt[img.ext] = fmt.get(img.ext, 0) + 1
    return {
        "file": label, "version": doc.version, "pages": len(doc.pages),
        "page_size_in": [round(doc.width, 2), round(doc.height, 2)],
        "orientation": "landscape" if doc.width > doc.height else "portrait",
        "words": doc.word_count(), "text_boxes": boxes, "tables": tables,
        "stories": len([s for s in doc.stories.values() if s.text.strip()]),
        "pictures": len(doc.images), "pictures_by_format": fmt,
        "pictures_not_on_a_page": sum(1 for i in doc.images if not i.used),
        "clipart_needing_conversion": sum(1 for i in doc.images if i.ext in ("wmf", "emf", "pict")),
        "text_not_on_a_page": len(doc.unplaced_stories()),
        "fonts": pubrender.used_fonts(doc), "links": list(dict.fromkeys(doc.links)), "metadata": doc.meta,
        "has_preview_picture": bool(doc.thumbnail), "layout_read": doc.layout,
        "warnings": doc.warnings,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog=__doc__.split("\n\n", 1)[1],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="*", help=".pub files, folders or .zip files")
    ap.add_argument("--text", action="store_true", help="also print every file's text in reading order")
    ap.add_argument("--json", action="store_true", help="print JSON instead of markdown")
    ap.add_argument("--no-recursive", action="store_true", help="only look at the top level of folders")
    a = ap.parse_args(argv)
    if not a.inputs:
        import find_files
        return find_files.main(["--json"] if a.json else [])
    try:
        sources, notes = pubkit.collect(a.inputs, recursive=not a.no_recursive)
    except pubkit.InputError as e:
        print("Error: %s" % e, file=sys.stderr)
        return 1
    if not sources:
        print("Error: no .pub files found (%s)" % "; ".join(notes or ["nothing to read"]), file=sys.stderr)
        return 1
    results, failed = [], []
    for src in sources:
        doc, err = pubkit.load(src)
        if err:
            failed.append({"file": src.label, "reason": err})
            continue
        try:
            r = summarize(doc, src.label)
            if a.text:
                r["text"] = pubrender.render_text(doc)
        except (ValueError, KeyError, IndexError, MemoryError, RecursionError) as e:
            failed.append({"file": src.label, "reason": "couldn't read it all (%s); the file may be damaged" % e})
            continue
        results.append(r)
    if a.json:
        print(json.dumps({"files": results, "unreadable": failed, "notes": notes}, indent=2, ensure_ascii=False))
    else:
        print(render_md(results, failed, notes))
    if not results:
        return 1
    return 3 if failed else 0


def render_md(results, failed, notes):
    out = ["# Publisher files: %d read, %d unreadable" % (len(results), len(failed)), ""]
    for r in results:
        out.append("## %s" % r["file"])
        out.append("- Made with: %s" % r["version"])
        out.append("- Pages: %d (%.2f x %.2f in, %s)" % (r["pages"], r["page_size_in"][0], r["page_size_in"][1],
                                                        r["orientation"]))
        out.append("- Words: %d in %d text boxes%s" % (r["words"], r["text_boxes"],
                                                        ", %d tables" % r["tables"] if r["tables"] else ""))
        if r["pictures"]:
            fm = ", ".join("%d %s" % (n, k.upper()) for k, n in sorted(r["pictures_by_format"].items()))
            extra = []
            if r["clipart_needing_conversion"]:
                extra.append("%d are Windows clip art (WMF/EMF) that browsers can't show; the converter makes SVG copies"
                             % r["clipart_needing_conversion"])
            if r["pictures_not_on_a_page"]:
                extra.append("%d not placed on any page" % r["pictures_not_on_a_page"])
            out.append("- Pictures: %d (%s)%s" % (r["pictures"], fm, "; " + "; ".join(extra) if extra else ""))
        else:
            out.append("- Pictures: none")
        if r["text_not_on_a_page"]:
            out.append("- Text boxes not on any page (scratch area or damaged layout): %d" % r["text_not_on_a_page"])
        if r["fonts"]:
            out.append("- Fonts: %s" % ", ".join(r["fonts"][:12]) + (" (+%d more)" % (len(r["fonts"]) - 12)
                                                                       if len(r["fonts"]) > 12 else ""))
        if r["links"]:
            out.append("- Links: %s" % ", ".join(r["links"][:8]))
        md = r["metadata"]
        bits = ["%s: %s" % (k.replace("_", " "), v) for k, v in md.items() if k in ("title", "author", "created",
                                                                                     "last_saved")]
        if bits:
            out.append("- " + "; ".join(bits))
        if not r["layout_read"]:
            out.append("- Page layout: couldn't be read; text is listed without page positions")
        for w in r["warnings"]:
            out.append("- Warning: %s" % w)
        if "text" in r:
            out += ["", "### Text", "", "```", r["text"].rstrip(), "```"]
        out.append("")
    if failed:
        out.append("## Unreadable")
        for f in failed:
            out.append("- %s: %s" % (f["file"], f["reason"]))
        out.append("")
    for n in notes:
        out.append("Note: %s" % n)
    return "\n".join(out).rstrip() + "\n"


if __name__ == "__main__":
    for _s in (sys.stdout, sys.stderr):  # Windows pipes default to cp1252, which can't print emoji
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
