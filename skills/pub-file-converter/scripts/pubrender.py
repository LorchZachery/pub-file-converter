"""Write a parsed Publisher document as HTML (page view + reading view), Word .docx, text, Markdown and JSON.

Standard library only. The HTML is one self-contained file: pictures are embedded, Windows Metafile clip art
is converted to SVG so browsers can show it, and printing it (or headless Chrome) gives one PDF page per
Publisher page.
"""
import base64
import json
import re
import zipfile
from html import escape
from xml.sax.saxutils import escape as xesc

import pubfile
import wmfsvg

MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp", "tif": "image/tiff",
        "wmf": "image/x-wmf", "emf": "image/x-emf", "pict": "image/pict", "svg": "image/svg+xml"}


# ============================================================================ shared helpers

def default_font(doc):
    """The font of text with no font of its own: Publisher's first font table entry."""
    return next((f for f in doc.fonts if f), None)


def used_fonts(doc):
    """Fonts the text actually uses, most used first (the font table lists many unused ones)."""
    count = {}
    base = default_font(doc)
    for st in doc.stories.values():
        for para in st.paragraphs:
            for sp in para.spans:
                f = sp.font or base
                if f and sp.text.strip():
                    count[f] = count.get(f, 0) + len(sp.text)
    return sorted(count, key=lambda f: -count[f])


def picture_names(doc):
    """File names for every picture: page-02-picture-1.png, or unplaced-picture-1.wmf."""
    names, per_page = {}, {}
    for p in doc.pages:
        for sh in pubfile.reading_order(p.shapes):
            if sh.image and sh.image not in names:
                per_page[p.number] = per_page.get(p.number, 0) + 1
                img = doc.images[sh.image - 1]
                names[sh.image] = "page-%02d-picture-%d.%s" % (p.number, per_page[p.number], img.ext)
    for m in doc.masters.values():
        for sh in m.shapes:
            if sh.image and sh.image not in names:
                per_page["m"] = per_page.get("m", 0) + 1
                names[sh.image] = "every-page-picture-%d.%s" % (per_page["m"], doc.images[sh.image - 1].ext)
    k = 0
    for img in doc.images:
        if img.index not in names:
            k += 1
            names[img.index] = "unplaced-picture-%d.%s" % (k, img.ext)
    return names


_NOT_DONE = object()


def svg_for(img):
    """SVG copy of a WMF picture (cached on the picture), or None."""
    if img.ext != "wmf":
        return None
    cached = getattr(img, "svg_cache", _NOT_DONE)
    if cached is _NOT_DONE:
        try:
            cached = wmfsvg.wmf_to_svg(img.data)
        except Exception:  # never let one odd picture stop the conversion
            cached = None
        img.svg_cache = cached
    return cached


def data_uri(img):
    if img.browser_ok:
        return "data:%s;base64,%s" % (MIME[img.ext], base64.b64encode(img.data).decode())
    svg = svg_for(img)
    if svg:
        return "data:image/svg+xml;base64,%s" % base64.b64encode(svg.encode()).decode()
    return None


def split_linked(doc, page_list):
    """Linked text boxes share one story. Split its paragraphs across the boxes in proportion to box
    area (an estimate of where Publisher breaks the text). Returns {shape seq: [Paragraph]}."""
    boxes = {}
    for p in page_list:
        for sh in pubfile.reading_order(p.shapes):
            if sh.text_id in doc.stories and sh.kind != "table":
                boxes.setdefault(sh.text_id, []).append(sh)
    out = {}
    for sid, shs in boxes.items():
        story = doc.stories[sid]
        if len(shs) == 1:
            out[shs[0].seq] = story.paragraphs
            continue
        areas = [max((s.w or 1) * (s.h or 1), 0.01) for s in shs]
        total_area = sum(areas)
        words = []  # (paragraph index, span index, word chunk)
        pieces = [[] for _ in shs]
        total_chars = sum(len(pp.text) + 1 for pp in story.paragraphs) or 1
        targets, acc = [], 0
        for a in areas:
            acc += a
            targets.append(total_chars * acc / total_area)
        box, seen = 0, 0
        for para in story.paragraphs:
            new_para = pubfile.Paragraph([], None)
            new_para.align = para.align
            new_para.bullet, new_para.numbered = para.bullet, para.numbered
            pieces[box].append(new_para)
            for sp in para.spans:
                for chunk in re.findall(r"\S+\s*|\s+", sp.text) or [sp.text]:
                    if seen >= targets[box] and box < len(shs) - 1 and chunk.strip():
                        box += 1
                        new_para = pubfile.Paragraph([], None)
                        new_para.align = para.align
                        pieces[box].append(new_para)
                    ns = pubfile.Span(chunk)
                    for k in ("bold", "italic", "underline", "size", "font", "color", "sup", "sub", "caps",
                              "small_caps", "link"):
                        setattr(ns, k, getattr(sp, k))
                    if new_para.spans and _same_style(new_para.spans[-1], ns):
                        new_para.spans[-1].text += chunk
                    else:
                        new_para.spans.append(ns)
                    seen += len(chunk)
            seen += 1
        for s, piece in zip(shs, pieces):
            out[s.seq] = piece
    return out


def _same_style(a, b):
    return all(getattr(a, k) == getattr(b, k) for k in ("bold", "italic", "underline", "size", "font", "color",
                                                       "sup", "sub", "caps", "small_caps", "link"))


def reading_items(doc):
    """[(page number or None, kind, payload)] in reading order. Each story appears once (linked boxes
    are joined); kind is 'story', 'table' or 'picture'."""
    items, done, seen_masters = [], set(), set()
    for p in doc.pages:
        shapes = pubfile.reading_order(p.shapes)
        if p.master and p.master.seq not in seen_masters:  # a master's text is listed once, where first used
            seen_masters.add(p.master.seq)
            shapes = pubfile.reading_order(p.master.shapes) + shapes
        for sh in shapes:
            if sh.text_id in doc.stories and sh.text_id not in done:
                done.add(sh.text_id)
                st = doc.stories[sh.text_id]
                if not st.text.strip():
                    continue
                if sh.kind == "table" and st.cell_ends:
                    items.append((p.number, "table", (st, sh.table)))
                else:
                    items.append((p.number, "story", st))
            elif sh.image and doc.images[sh.image - 1]:
                items.append((p.number, "picture", (doc.images[sh.image - 1], sh)))
    for st in doc.unplaced_stories():
        if st.id not in done:
            items.append((None, "story", st))
    return items


def table_grid(story, table):
    cells = story.cells() or []
    rows, cols = table if table else (0, 0)
    # Trust the file's size only when it matches the cells; a damaged file can claim millions of rows.
    if not rows or not cols or rows * cols != len(cells):
        cols = max(1, min(cols or 1, len(cells) or 1))
        rows = (len(cells) + cols - 1) // cols
    grid = [cells[r * cols:(r + 1) * cols] for r in range(rows)]
    return [row + [[]] * (cols - len(row)) for row in grid]


# ============================================================================ HTML

CSS = """
:root{color-scheme:light}
*{box-sizing:border-box}
body{margin:0;background:#e9e9ec;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:#1a1a1a}
header{background:#fff;border-bottom:1px solid #d5d5da;padding:14px 22px;position:sticky;top:0;z-index:5}
header h1{font-size:18px;margin:0 0 2px}
header .meta{color:#555;font-size:13px}
header .warn{color:#8a4b00;font-size:13px;margin-top:4px}
.tabs{margin-top:8px}
.tabs button{font:inherit;font-size:13px;padding:5px 12px;border:1px solid #bbb;background:#f6f6f8;border-radius:6px;cursor:pointer;margin-right:6px}
.tabs button.on{background:#1a1a1a;color:#fff;border-color:#1a1a1a}
.note{font-size:12px;color:#666;margin-top:6px}
#pages{padding:24px 0}
.pagewrap{margin:0 auto 26px;width:max-content}
.pagelabel{font-size:12px;color:#666;margin:0 0 4px}
.page{position:relative;background:#fff;box-shadow:0 1px 4px rgba(0,0,0,.25);overflow:hidden}
.fit{transform-origin:0 0}
.box{position:absolute;overflow:visible;font-family:"Times New Roman",serif;font-size:10pt;line-height:1.15}
.box p{margin:0;white-space:pre-wrap;overflow-wrap:break-word}
.pic{position:absolute}
.shp{position:absolute;overflow:visible}
.pic img{width:100%;height:100%;display:block}
.pic .missing{width:100%;height:100%;border:1px dashed #999;font:11px sans-serif;color:#666;display:flex;align-items:center;justify-content:center;text-align:center;background:#fafafa}
.box table,.read table{border-collapse:collapse;width:100%}
.box td,.read td{border:1px solid #999;padding:2px 4px;vertical-align:top}
#read{display:none;max-width:820px;margin:24px auto;background:#fff;padding:28px 36px;box-shadow:0 1px 4px rgba(0,0,0,.2)}
.read h2{font-size:15px;color:#666;border-bottom:1px solid #ddd;padding-bottom:3px;margin:28px 0 10px}
.read .story{margin:0 0 16px}
.read .story p{margin:0 0 4px;white-space:pre-wrap}
.read img{max-width:100%;height:auto;display:block;margin:8px 0}
.read .cap{font-size:12px;color:#777}
body.reading #pages{display:none}
body.reading #read{display:block}
@media print{
 body{background:#fff}
 header{display:none}
 #pages{padding:0}
 .pagewrap{margin:0;page-break-after:always;break-after:page}
 .pagelabel{display:none}
 .page{box-shadow:none}
 #read{box-shadow:none;margin:0;max-width:none;padding:0}
}
"""

JS = """
document.querySelectorAll('img[data-pic]').forEach(function(i){
 var src = document.querySelector('img[data-picid="' + i.dataset.pic + '"]'); if (src) i.src = src.src;
});
// Text set in a substitute font can run longer than Publisher's; shrink such boxes a little so no line is lost.
document.querySelectorAll('#pages .box').forEach(function(box){
 var fit = box.firstElementChild; if (!fit) return;
 var cs = getComputedStyle(box);
 var avail = box.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
 if (fit.offsetHeight <= avail + 1) return;
 for (var f = 0.96; f >= 0.66; f -= 0.03) {
  fit.style.width = (100 / f) + '%'; fit.style.transform = 'scale(' + f + ')';
  if (fit.offsetHeight * f <= avail + 1) return;
 }
});
document.querySelectorAll('.tabs button').forEach(function(b){b.addEventListener('click',function(){
 document.body.classList.toggle('reading', b.dataset.view==='read');
 document.querySelectorAll('.tabs button').forEach(function(x){x.classList.toggle('on', x===b);});
});});
"""


def span_css(sp, default_size=None):
    st = []
    if sp.bold:
        st.append("font-weight:bold")
    if sp.italic:
        st.append("font-style:italic")
    if sp.underline:
        st.append("text-decoration:underline")
    if sp.size:
        st.append("font-size:%gpt" % sp.size)
    if sp.font:
        st.append("font-family:%s" % _font_stack(sp.font))
    if sp.color:
        st.append("color:%s" % sp.color)
    if sp.caps:
        st.append("text-transform:uppercase")
    if sp.small_caps:
        st.append("font-variant:small-caps")
    return ";".join(st)


def _font_stack(name):
    safe = re.sub(r'["<>;{}]', "", name)
    serif = re.search(r"times|garamond|georgia|antiqua|bookman|roman|serif|palatino|cambria|baskerville|bodoni|"
                      r"century|rockwell|elephant|perpetua|constantia|sylfaen|caslon|minion", name, re.I)
    generic = "sans-serif" if re.search(r"gothic|sans|arial|helvetica|verdana|tahoma", name, re.I) or not serif \
        else "serif"
    return "'%s',%s" % (safe.replace("'", ""), generic)


_SAFE_LINK = re.compile(r"^(https?://|mailto:|ftp://)", re.I)


def spans_html(spans, scale=1.0):
    out = []
    for sp in spans:
        css = span_css(sp)
        if scale != 1.0 and sp.size:
            css = css.replace("font-size:%gpt" % sp.size, "font-size:%gpt" % (sp.size * scale))
        t = escape(sp.text)
        if sp.sup:
            t = "<sup>%s</sup>" % t
        elif sp.sub:
            t = "<sub>%s</sub>" % t
        if css:
            t = '<span style="%s">%s</span>' % (escape(css, True), t)
        if sp.link and _SAFE_LINK.match(sp.link):
            t = '<a href="%s" rel="noopener noreferrer">%s</a>' % (escape(sp.link, True), t)
        out.append(t)
    return "".join(out)


def para_html(p, scale=1.0):
    style = []
    if p.align != "left":
        style.append("text-align:%s" % p.align)
    prefix = ""
    if p.bullet:
        prefix = escape(p.bullet) + " "
    body = spans_html(p.spans, scale) or "&nbsp;"
    attr = ' style="%s"' % ";".join(style) if style else ""
    return "<p%s>%s%s</p>" % (attr, prefix, body)


def table_html(grid, scale=1.0):
    rows = []
    for row in grid:
        rows.append("<tr>%s</tr>" % "".join("<td>%s</td>" % "".join(para_html(p, scale) for p in cell) for cell in row))
    return "<table>%s</table>" % "".join(rows)


def picture_html(img, name, seen=None):
    """An embedded picture. With `seen`, each picture's data goes in the file once; repeats copy it by script."""
    if seen is not None and img.index in seen:
        return '<img data-pic="%d" alt="%s">' % (img.index, escape(name, True)) if seen[img.index] else \
            '<div class="missing">%s picture<br>saved as %s</div>' % (img.ext.upper(), escape(name))
    uri = data_uri(img)
    if seen is not None:
        seen[img.index] = bool(uri)
    if uri:
        return '<img src="%s" data-picid="%d" alt="%s">' % (uri, img.index, escape(name, True))
    return '<div class="missing">%s picture<br>saved as %s</div>' % (img.ext.upper(), escape(name))


_HEX = re.compile(r"^#[0-9a-f]{6}$")


def _col(c):
    return c if c and _HEX.match(c) else None


def _star(n=5, inner=0.38):
    import math
    out = []
    for i in range(2 * n):
        r = 0.5 if i % 2 == 0 else 0.5 * inner
        a = -math.pi / 2 + i * math.pi / n
        out.append((0.5 + r * math.cos(a), 0.5 + r * math.sin(a)))
    return out


_POLYS = {
    "star": _star(),
    "diamond": [(0.5, 0), (1, 0.5), (0.5, 1), (0, 0.5)],
    "triangle": [(0.5, 0), (1, 1), (0, 1)],
    "rtriangle": [(0, 0), (1, 1), (0, 1)],
    "hexagon": [(0.25, 0), (0.75, 0), (1, 0.5), (0.75, 1), (0.25, 1), (0, 0.5)],
    "octagon": [(0.29, 0), (0.71, 0), (1, 0.29), (1, 0.71), (0.71, 1), (0.29, 1), (0, 0.71), (0, 0.29)],
    "pentagon": [(0.5, 0), (1, 0.38), (0.81, 1), (0.19, 1), (0, 0.38)],
}


def _rot(sh):
    return ";transform:rotate(%.2fdeg)" % sh.rotation if getattr(sh, "rotation", 0) else ""


def shape_svg(sh, pos):
    """A plain shape (rectangle, rounded rectangle, ellipse or line) as an absolutely placed SVG."""
    st = sh.style
    fill, line = _col(st["fill"]), _col(st["line"])
    lw = st["line_w_pt"] / 72.0 if line else 0  # inches
    w, h = max(sh.w, 0.0), max(sh.h, 0.0)
    pad = lw / 2 + 0.01
    box = "left:%.3fin;top:%.3fin;width:%.3fin;height:%.3fin" % (sh.x - pad, sh.y - pad, w + 2 * pad, h + 2 * pad)
    stroke = ' stroke="%s" stroke-width="%.4f"' % (line, lw) if line else ' stroke="none"'
    paint = ' fill="%s" fill-opacity="%.2f"' % (fill, st["fill_opacity"]) if fill else ' fill="none"'
    def pt(x, y):
        if st["flip_h"]:
            x = 1 - x
        if st["flip_v"]:
            y = 1 - y
        return "%.4f %.4f" % (pad + x * w, pad + y * h)

    geom = st["geom"]
    if geom == "line":
        if not line:
            return ""
        body = '<path d="M%s L%s"%s/>' % (pt(0, 0), pt(1, 1), stroke)
    elif geom == "ellipse":
        body = '<ellipse cx="%.4f" cy="%.4f" rx="%.4f" ry="%.4f"%s%s/>' % (
            pad + w / 2, pad + h / 2, w / 2, h / 2, paint, stroke)
    elif geom == "path" and st.get("path"):
        d = []
        for cmd, pts in st["path"]:
            d.append(cmd + " ".join(pt(x, y) for x, y in pts))
        body = '<path d="%s" fill-rule="evenodd"%s%s/>' % (" ".join(d), paint, stroke)
    elif geom in _POLYS:
        body = '<polygon points="%s"%s%s/>' % (" ".join(pt(x, y) for x, y in _POLYS[geom]), paint, stroke)
    else:
        r = min(w, h) * 0.16 if geom == "roundrect" else 0
        body = '<rect x="%.4f" y="%.4f" width="%.4f" height="%.4f" rx="%.4f"%s%s/>' % (pad, pad, w, h, r, paint, stroke)
    return ('<svg class="shp" style="%s%s" viewBox="0 0 %.4f %.4f" preserveAspectRatio="none" aria-hidden="true">'
            '%s</svg>' % (box, _rot(sh), w + 2 * pad, h + 2 * pad, body))


def box_style(sh):
    """Background and border CSS for a text box that Publisher filled or outlined."""
    st = sh.style
    if not st:
        return ""
    out = []
    fill = _col(st["fill"])
    if fill and fill != "#ffffff":
        if st["fill_opacity"] < 1:
            r, g, b = int(fill[1:3], 16), int(fill[3:5], 16), int(fill[5:7], 16)
            out.append("background:rgba(%d,%d,%d,%.2f)" % (r, g, b, st["fill_opacity"]))
        else:
            out.append("background:" + fill)
    line = _col(st["line"])
    if line and st["line_w_pt"]:
        out.append("box-shadow:inset 0 0 0 %.2fpt %s" % (st["line_w_pt"], line))
    return ";" + ";".join(out) if out else ""


def render_html(doc, title, names):
    """One self-contained HTML file with a page view and a reading view."""
    meta = [doc.version, "%d page%s" % (len(doc.pages), "" if len(doc.pages) == 1 else "s"),
            "%.2f x %.2f in" % (doc.width, doc.height), "%d words" % doc.word_count(),
            "%d picture%s" % (len(doc.images), "" if len(doc.images) == 1 else "s")]
    if doc.meta.get("author"):
        meta.append("author: " + doc.meta["author"])
    head = ['<header><h1>%s</h1><div class="meta">%s</div>' % (escape(title), escape(" · ".join(meta)))]
    for w in doc.warnings[:6]:
        head.append('<div class="warn">Note: %s</div>' % escape(w))
    head.append('<div class="tabs"><button class="on" data-view="pages">Page view</button>'
                '<button data-view="read">Reading view</button></div>')
    head.append('<div class="note">Page view places every text box and picture where Publisher put it; '
                'fonts, colors and text flow are close but not exact. Reading view has the same content '
                'top to bottom.</div></header>')
    pages_html = []
    seen = {}
    if doc.pages:
        split = split_linked(doc, list(doc.pages) + list(doc.masters.values()))
        for p in doc.pages:
            shapes = (sorted(p.master.shapes, key=lambda s: s.order) if p.master else []) + \
                sorted(p.shapes, key=lambda s: s.order)
            parts = []
            for sh in shapes:
                if sh.x is None or sh.w is None:
                    continue
                pos = "left:%.3fin;top:%.3fin;width:%.3fin;height:%.3fin" % (sh.x, sh.y, max(sh.w, 0.05), max(sh.h, 0.05))
                if sh.style and not sh.image and sh.text_id not in doc.stories:
                    parts.append(shape_svg(sh, pos))
                    continue
                if sh.image:
                    img = doc.images[sh.image - 1]
                    parts.append('<div class="pic" style="%s%s">%s</div>' % (pos, _rot(sh),
                                                                          picture_html(img, names[sh.image], seen)))
                elif sh.text_id in doc.stories:
                    st = doc.stories[sh.text_id]
                    if sh.kind == "table" and st.cell_ends:
                        inner = table_html(table_grid(st, sh.table))
                    else:
                        inner = "".join(para_html(pp) for pp in split.get(sh.seq, st.paragraphs))
                    if inner.strip():
                        parts.append('<div class="box" style="%s;padding:0.04in 0.08in%s%s"><div class="fit">%s</div>'
                                     '</div>' % (pos, box_style(sh), _rot(sh), inner))
                    elif sh.style:
                        parts.append('<div class="box" style="%s%s"></div>' % (pos, box_style(sh)))
            pages_html.append('<div class="pagewrap"><div class="pagelabel">Page %d</div><div class="page" '
                              'style="width:%.3fin;height:%.3fin">%s</div></div>' % (
                                  p.number, doc.width, doc.height, "".join(parts)))
    else:
        pages_html.append('<div class="pagewrap"><div class="pagelabel">No page layout could be read from this '
                          'file. Use Reading view.</div></div>')
    # reading view
    read = ['<div id="read" class="read">']
    cur = object()
    for page, kind, payload in reading_items(doc):
        if page != cur:
            read.append("<h2>%s</h2>" % ("Page %d" % page if page else "Text not placed on a page"))
            cur = page
        if kind == "story":
            read.append('<div class="story">%s</div>' % "".join(para_html(pp) for pp in payload.paragraphs))
        elif kind == "table":
            read.append('<div class="story">%s</div>' % table_html(table_grid(*payload)))
        else:
            img, sh = payload
            w = ' style="width:%.2fin"' % min(sh.w, 7.0) if sh.w and sh.w > 0.2 else ""
            inner = picture_html(img, names[img.index], seen)
            read.append('<div%s>%s</div>' % (w, inner))
    leftovers = [img for img in doc.images if not img.used]
    if leftovers:
        read.append("<h2>Pictures stored in the file but not placed on a page</h2>")
        for img in leftovers:
            read.append(picture_html(img, names[img.index], seen))
    if doc.links:
        read.append("<h2>Links in this publication</h2><ul>%s</ul>" % "".join(
            "<li>%s</li>" % escape(u) for u in dict.fromkeys(doc.links)))
    read.append("</div>")
    page_css = "@page{size:%.3fin %.3fin;margin:0}" % (doc.width, doc.height)
    if default_font(doc):
        page_css += ".box,.read .story{font-family:%s}" % _font_stack(default_font(doc))
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; '
            'style-src \'unsafe-inline\'; script-src \'unsafe-inline\'">'
            '<title>%s</title><style>%s%s</style></head><body>%s<div id="pages">%s</div>%s<script>%s</script>'
            '</body></html>' % (escape(title), CSS, page_css, "".join(head), "".join(pages_html), "".join(read), JS))


def render_print_html(doc, title, names, view="pages"):
    """The same HTML with the chosen view shown (used to print a PDF)."""
    h = render_html(doc, title, names)
    if view == "read":
        h = h.replace("<body>", '<body class="reading">', 1)
        h = h.replace("@page{size:%.3fin %.3fin;margin:0}" % (doc.width, doc.height), "@page{margin:16mm}")
    return h


# ============================================================================ text / markdown / json

def render_text(doc):
    out = []
    cur = object()
    for page, kind, payload in reading_items(doc):
        if kind == "picture":
            continue
        if page != cur:
            out.append("=== %s ===" % ("Page %d" % page if page else "Text not placed on a page"))
            cur = page
        if kind == "story":
            out.append(payload.text.strip("\n"))
        else:
            grid = table_grid(*payload)
            for row in grid:
                out.append("\t".join(" ".join(p.text for p in cell) for cell in row))
        out.append("")
    if doc.links:
        out.append("=== Links ===")
        out.extend(dict.fromkeys(doc.links))
    return "\n".join(out).rstrip() + "\n"


def _md_spans(spans):
    out = []
    for sp in spans:
        t = re.sub(r"([\\`*_\[\]#|])", r"\\\1", sp.text)
        if not t.strip():
            out.append(t)
            continue
        lead = t[:len(t) - len(t.lstrip())]
        trail = t[len(t.rstrip()):]
        core = t.strip()
        if sp.bold and sp.italic:
            core = "***%s***" % core
        elif sp.bold:
            core = "**%s**" % core
        elif sp.italic:
            core = "*%s*" % core
        if sp.link and _SAFE_LINK.match(sp.link):
            core = "[%s](%s)" % (core, sp.link.replace(")", "%29"))
        out.append(lead + core + trail)
    return "".join(out)


def render_markdown(doc, title, names, image_dir="images"):
    out = ["# %s" % title, ""]
    sizes = [sp.size for st in doc.stories.values() for p in st.paragraphs for sp in p.spans if sp.size]
    body = sorted(sizes)[len(sizes) // 2] if sizes else 10
    cur = object()
    for page, kind, payload in reading_items(doc):
        if page != cur:
            out += ["## %s" % ("Page %d" % page if page else "Text not placed on a page"), ""]
            cur = page
        if kind == "story":
            for p in payload.paragraphs:
                line = _md_spans(p.spans).replace("\n", "  \n")
                if not line.strip():
                    continue
                big = max([sp.size or body for sp in p.spans] or [body])
                if big >= body * 1.6 and len(p.text) < 120:
                    line = "### " + line.replace("**", "")
                elif p.bullet:
                    line = "- " + line
                out.append(line)
                out.append("")
        elif kind == "table":
            grid = table_grid(*payload)
            if grid:
                cols = len(grid[0])
                for i, row in enumerate(grid):
                    out.append("| " + " | ".join(" ".join(_md_spans(p.spans) for p in cell).replace("\n", " ")
                                                 for cell in row) + " |")
                    if i == 0:
                        out.append("|" + " --- |" * cols)
                out.append("")
        else:
            img, sh = payload
            name = names[img.index]
            shown = name.rsplit(".", 1)[0] + ".svg" if img.ext == "wmf" and svg_for(img) else name
            out += ["![%s](%s/%s)" % (name, image_dir, shown), ""]
    return "\n".join(out).rstrip() + "\n"


def to_json(doc, names, source=""):
    pages = []
    for p in doc.pages:
        items = []
        for sh in pubfile.reading_order(p.shapes):
            it = {"kind": "table" if sh.kind == "table" else ("picture" if sh.image else "text")}
            if sh.x is not None:
                it["box_in"] = [round(sh.x, 3), round(sh.y, 3), round(sh.w or 0, 3), round(sh.h or 0, 3)]
            if sh.text_id in doc.stories:
                it["story"] = sh.text_id
            if sh.image:
                it["picture"] = names[sh.image]
            items.append(it)
        pages.append({"page": p.number, "items": items})
    return {
        "source": source, "version": doc.version, "page_size_in": [round(doc.width, 3), round(doc.height, 3)],
        "pages": pages, "metadata": doc.meta, "fonts": used_fonts(doc), "links": list(dict.fromkeys(doc.links)),
        "stories": [{"id": sid, "text": doc.stories[sid].text,
                     "paragraphs": [p.to_dict() for p in doc.stories[sid].paragraphs]}
                    for sid in doc.story_order if sid in doc.stories],
        "pictures": [{"file": names[i.index], "format": i.ext, "bytes": len(i.data), "on_page": i.used,
                      "pixels": [i.width, i.height] if i.width else None} for i in doc.images],
        "warnings": doc.warnings,
    }


# ============================================================================ Word (.docx)

EMU = 914400


def _run_xml(sp):
    props = []
    if sp.font:
        f = xesc(sp.font, {'"': "&quot;"})
        props.append('<w:rFonts w:ascii="%s" w:hAnsi="%s" w:cs="%s"/>' % (f, f, f))
    if sp.bold:
        props.append("<w:b/>")
    if sp.italic:
        props.append("<w:i/>")
    if sp.caps:
        props.append("<w:caps/>")
    if sp.small_caps:
        props.append("<w:smallCaps/>")
    if sp.color:
        props.append('<w:color w:val="%s"/>' % sp.color.lstrip("#").upper())
    if sp.size:
        props.append('<w:sz w:val="%d"/>' % max(2, round(sp.size * 2)))
    if sp.underline:
        props.append('<w:u w:val="single"/>')
    if sp.sup:
        props.append('<w:vertAlign w:val="superscript"/>')
    elif sp.sub:
        props.append('<w:vertAlign w:val="subscript"/>')
    rpr = "<w:rPr>%s</w:rPr>" % "".join(props) if props else ""
    parts = []
    for i, line in enumerate(sp.text.split("\n")):
        if i:
            parts.append("<w:br/>")
        for j, seg in enumerate(line.split("\t")):
            if j:
                parts.append("<w:tab/>")
            if seg:
                parts.append('<w:t xml:space="preserve">%s</w:t>' % xesc(_xml_safe(seg)))
    return "<w:r>%s%s</w:r>" % (rpr, "".join(parts))


def _xml_safe(s):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", s)


class Docx:
    def __init__(self, doc, names):
        self.doc = doc
        self.names = names
        self.rels = []      # (id, type, target, external)
        self.media = {}     # name -> bytes
        self.body = []
        self.n_pic = 0
        self.media_rid = {}  # picture index -> relationship id (each picture stored once)
        self.margin_in = 0.5 if min(doc.width, doc.height) >= 5 else 0.25
        self.usable = (max(1.0, min(doc.width, 22) - 2 * self.margin_in),
                       max(1.0, min(doc.height, 22) - 2 * self.margin_in - 0.3))

    def rel(self, rtype, target, external=False):
        rid = "rId%d" % (len(self.rels) + 10)
        self.rels.append((rid, rtype, target, external))
        return rid

    def para(self, p):
        ppr = []
        jc = {"center": "center", "right": "right", "justify": "both"}.get(p.align)
        if jc:
            ppr.append('<w:jc w:val="%s"/>' % jc)
        ppr.append('<w:spacing w:after="80"/>')
        runs = []
        if p.bullet:
            runs.append(_run_xml(pubfile.Span(p.bullet + " ")))
        for sp in p.spans:
            r = _run_xml(sp)
            if sp.link and _SAFE_LINK.match(sp.link):
                rid = self.rel("http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                               sp.link, external=True)
                r = '<w:hyperlink r:id="%s">%s</w:hyperlink>' % (rid, r)
            runs.append(r)
        return "<w:p><w:pPr>%s</w:pPr>%s</w:p>" % ("".join(ppr), "".join(runs))

    def picture(self, img, width_in=None, height_in=None):
        name = self.names[img.index]
        ext = img.ext
        if ext not in ("png", "jpg", "gif", "bmp", "wmf", "emf", "tif"):
            return '<w:p><w:r><w:t xml:space="preserve">[%s picture saved as images/%s]</w:t></w:r></w:p>' % (
                ext.upper(), xesc(name))
        self.n_pic += 1
        if img.index not in self.media_rid:
            media_name = "image%d.%s" % (len(self.media) + 1, "jpeg" if ext == "jpg" else ext)
            self.media[media_name] = img.data
            self.media_rid[img.index] = self.rel(
                "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image", "media/" + media_name)
        rid = self.media_rid[img.index]
        max_w, max_h = self.usable
        if width_in and height_in:
            w_in, h_in = width_in, height_in
        else:
            w_in = width_in or (img.width / 96 if img.width else 3)
            h_in = w_in * img.height / img.width if img.width and img.height else w_in * 0.75
        scale = min(1.0, max_w / w_in if w_in else 1, max_h / h_in if h_in else 1)
        w_in, h_in = max(0.2, w_in * scale), max(0.2, h_in * scale)
        cx, cy = int(w_in * EMU), int(h_in * EMU)
        n = self.n_pic
        return ('<w:p><w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
                '<wp:extent cx="%d" cy="%d"/><wp:docPr id="%d" name="Picture %d" descr="%s"/>'
                '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                '<pic:nvPicPr><pic:cNvPr id="%d" name="%s"/><pic:cNvPicPr/></pic:nvPicPr>'
                '<pic:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData>'
                '</a:graphic></wp:inline></w:drawing></w:r></w:p>' % (
                    cx, cy, n, n, xesc(name, {'"': "&quot;"}), n, xesc(name, {'"': "&quot;"}), rid, cx, cy))

    def table(self, grid):
        cols = max((len(r) for r in grid), default=1)
        tw = int(self.usable[0] * 1440 / cols)
        rows = []
        for row in grid:
            cells = []
            for cell in row:
                inner = "".join(self.para(p) for p in cell) or "<w:p/>"
                cells.append('<w:tc><w:tcPr><w:tcW w:w="%d" w:type="dxa"/></w:tcPr>%s</w:tc>' % (tw, inner))
            rows.append("<w:tr>%s</w:tr>" % "".join(cells))
        borders = "".join('<w:%s w:val="single" w:sz="4" w:space="0" w:color="999999"/>' % b
                          for b in ("top", "left", "bottom", "right", "insideH", "insideV"))
        return ('<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>%s</w:tblBorders></w:tblPr>'
                '<w:tblGrid>%s</w:tblGrid>%s</w:tbl><w:p/>' % (borders, ('<w:gridCol w:w="%d"/>' % tw) * cols,
                                                              "".join(rows)))

    def build(self, title):
        doc = self.doc
        cur = object()
        first = True
        for page, kind, payload in reading_items(doc):
            if page != cur:
                if not first:
                    self.body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
                if page is None:
                    self.body.append(self.para(pubfile.Paragraph([pubfile.Span("Text not placed on a page", {"bold": True})])))
                first = False
                cur = page
            if kind == "story":
                self.body.extend(self.para(p) for p in payload.paragraphs)
                self.body.append("<w:p/>")
            elif kind == "table":
                self.body.append(self.table(table_grid(*payload)))
            else:
                img, sh = payload
                ok = sh.w and sh.h and sh.w > 0.2 and sh.h > 0.2
                self.body.append(self.picture(img, sh.w if ok else None, sh.h if ok else None))
        if not self.body:
            self.body.append("<w:p/>")
        w = int(min(max(doc.width, 1), 22) * 1440)
        h = int(min(max(doc.height, 1), 22) * 1440)
        orient = ' w:orient="landscape"' if w > h else ""
        margin = int(self.margin_in * 1440)
        sect = ('<w:sectPr><w:pgSz w:w="%d" w:h="%d"%s/><w:pgMar w:top="%d" w:right="%d" w:bottom="%d" '
                'w:left="%d" w:header="360" w:footer="360" w:gutter="0"/></w:sectPr>' % (
                    w, h, orient, margin, margin, margin, margin))
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
                '<w:body>%s%s</w:body></w:document>' % ("".join(self.body), sect))


def write_docx(doc, names, path, title):
    d = Docx(doc, names)
    document = d.build(title)
    rels = ['<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>']
    for rid, rtype, target, external in d.rels:
        rels.append('<Relationship Id="%s" Type="%s" Target="%s"%s/>' % (
            rid, rtype, xesc(target, {'"': "&quot;"}), ' TargetMode="External"' if external else ""))
    exts = {n.rsplit(".", 1)[1] for n in d.media}
    ctypes = {"png": "image/png", "jpeg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp",
              "wmf": "image/x-wmf", "emf": "image/x-emf", "tif": "image/tiff"}
    body_font = default_font(doc) or "Times New Roman"
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
              '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="%s" w:hAnsi="%s" w:cs="%s"/>'
              '<w:sz w:val="20"/></w:rPr></w:rPrDefault></w:docDefaults>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
              '</w:styles>' % ((xesc(body_font, {'"': "&quot;"}),) * 3))
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>%s</dc:title></cp:coreProperties>' % xesc(title))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>%s'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                   '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
                   '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                   '</Types>' % "".join('<Default Extension="%s" ContentType="%s"/>' % (e, ctypes[e]) for e in sorted(exts)))
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                   '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                   '</Relationships>')
        z.writestr("docProps/core.xml", core)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", styles)
        z.writestr("word/_rels/document.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">%s'
                   '</Relationships>' % "".join(rels))
        for n, data in d.media.items():
            z.writestr("word/media/" + n, data)
    return d.n_pic
