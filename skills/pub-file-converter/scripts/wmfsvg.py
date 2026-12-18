"""Turn Windows Metafile (.wmf) pictures into SVG so browsers can show them.

Publisher clip art and many inserted drawings are WMF, which no browser displays. This covers the
records clip art uses (pens, brushes, polygons, lines, rectangles, ellipses, text and embedded
bitmaps). Anything it doesn't know is skipped, so the result can miss small details; the original
.wmf is always saved next to it.
"""
import base64
import struct
import heapq
import os
import sys
from html import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pubfile import dib_to_bmp  # noqa: E402

PLACEABLE = b"\xd7\xcd\xc6\x9a"


def _rgb(c):
    return "#%02x%02x%02x" % (c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF)


def wmf_to_svg(data, max_records=200000):
    """Return SVG text for WMF bytes, or None if it isn't a WMF."""
    off = 0
    bbox = None
    if data[:4] == PLACEABLE:
        l, t, r, b = struct.unpack_from("<hhhh", data, 6)
        bbox = (l, t, r, b)
        off = 22
    if len(data) < off + 18:
        return None
    mtype, hsize = struct.unpack_from("<HH", data, off)
    if mtype not in (1, 2) or hsize != 9:
        return None
    p = off + hsize * 2
    objects = {}
    sel = {"pen": {"color": "#000000", "width": 1, "none": False},
           "brush": {"color": "#ffffff", "none": False},
           "font": {"height": 12, "weight": 400, "italic": False, "face": "Arial", "escapement": 0}}
    state = {"text": "#000000", "fill_rule": "evenodd", "cur": (0, 0), "align": 0, "bkmode": 2}
    win = [0, 0, None, None]  # org x, org y, ext x, ext y
    stack = []
    out = []
    pts_seen = []
    n = 0

    free = []  # freed object slots, smallest first; WMF reuses the lowest free slot
    top = [0]

    def new_index():
        while free and free[0] in objects:
            heapq.heappop(free)
        if free:
            return heapq.heappop(free)
        while top[0] in objects:
            top[0] += 1
        top[0] += 1
        return top[0] - 1

    def style(fill=True):
        pen, br = sel["pen"], sel["brush"]
        f = "none" if (not fill or br["none"]) else br["color"]
        s = "none" if pen["none"] else pen["color"]
        w = max(pen["width"], 1)
        return 'fill="%s" fill-rule="%s" stroke="%s" stroke-width="%s"' % (f, state["fill_rule"], s, w)

    def pts(buf, start, count):
        vals = struct.unpack_from("<%dh" % (count * 2), buf, start)
        out_pts = list(zip(vals[0::2], vals[1::2]))
        pts_seen.extend(out_pts)
        return out_pts

    while p + 6 <= len(data) and n < max_records:
        size, fn = struct.unpack_from("<IH", data, p)
        if size < 3:
            break
        rec = data[p + 6:p + size * 2]
        p += size * 2
        n += 1
        try:
            if fn == 0x0000:
                break
            elif fn == 0x020B:  # SetWindowOrg
                win[1], win[0] = struct.unpack_from("<hh", rec)
            elif fn == 0x020C:  # SetWindowExt
                win[3], win[2] = struct.unpack_from("<hh", rec)
            elif fn == 0x02FA:  # CreatePenIndirect
                pstyle, wx, _wy, color = struct.unpack_from("<HhhI", rec)
                objects[new_index()] = ("pen", {"color": _rgb(color), "width": abs(wx),
                                                "none": (pstyle & 0xF) == 5})
            elif fn == 0x02FC:  # CreateBrushIndirect
                bstyle, color = struct.unpack_from("<HI", rec)
                objects[new_index()] = ("brush", {"color": _rgb(color), "none": bstyle == 1})
            elif fn == 0x02FB:  # CreateFontIndirect
                h, _w, esc, _o, weight = struct.unpack_from("<hhhhh", rec)
                italic = rec[10] if len(rec) > 10 else 0
                face = rec[18:50].split(b"\0")[0].decode("latin-1", "replace") or "Arial"
                objects[new_index()] = ("font", {"height": abs(h) or 12, "weight": weight or 400,
                                                 "italic": bool(italic), "face": face, "escapement": esc})
            elif fn in (0x00F7, 0x0142, 0x01F9, 0x06FF):  # palette / pattern brush / region: placeholders
                objects[new_index()] = ("other", {})
            elif fn == 0x012D:  # SelectObject
                i = struct.unpack_from("<H", rec)[0]
                if i in objects and objects[i][0] in sel:
                    sel[objects[i][0]] = objects[i][1]
            elif fn == 0x01F0:  # DeleteObject
                gone = struct.unpack_from("<H", rec)[0]
                if objects.pop(gone, None) is not None:
                    heapq.heappush(free, gone)
            elif fn == 0x0106:  # SetPolyFillMode
                state["fill_rule"] = "evenodd" if struct.unpack_from("<H", rec)[0] == 1 else "nonzero"
            elif fn == 0x0209:  # SetTextColor
                state["text"] = _rgb(struct.unpack_from("<I", rec)[0])
            elif fn == 0x012E:  # SetTextAlign
                state["align"] = struct.unpack_from("<H", rec)[0]
            elif fn == 0x001E:  # SaveDC
                stack.append((dict(sel), dict(state)))
            elif fn == 0x0127:  # RestoreDC
                if stack:
                    s1, s2 = stack.pop()
                    sel.update(s1)
                    state.update(s2)
            elif fn == 0x0214:  # MoveTo
                y, x = struct.unpack_from("<hh", rec)
                state["cur"] = (x, y)
            elif fn == 0x0213:  # LineTo
                y, x = struct.unpack_from("<hh", rec)
                x0, y0 = state["cur"]
                pts_seen.extend([(x0, y0), (x, y)])
                out.append('<line x1="%d" y1="%d" x2="%d" y2="%d" %s/>' % (x0, y0, x, y, style(False)))
                state["cur"] = (x, y)
            elif fn in (0x0324, 0x0325):  # Polygon / Polyline
                cnt = struct.unpack_from("<H", rec)[0]
                ps = pts(rec, 2, cnt)
                tag = "polygon" if fn == 0x0324 else "polyline"
                out.append('<%s points="%s" %s/>' % (tag, " ".join("%d,%d" % q for q in ps),
                                                    style(fn == 0x0324)))
            elif fn == 0x0538:  # PolyPolygon
                npoly = struct.unpack_from("<H", rec)[0]
                counts = struct.unpack_from("<%dH" % npoly, rec, 2)
                at = 2 + 2 * npoly
                d = []
                for c in counts:
                    ps = pts(rec, at, c)
                    at += 4 * c
                    if ps:
                        d.append("M" + " L".join("%d %d" % q for q in ps) + " Z")
                out.append('<path d="%s" %s/>' % (" ".join(d), style()))
            elif fn == 0x041B:  # Rectangle
                b_, r, t, l = struct.unpack_from("<hhhh", rec)
                pts_seen.extend([(l, t), (r, b_)])
                out.append('<rect x="%d" y="%d" width="%d" height="%d" %s/>' % (
                    min(l, r), min(t, b_), abs(r - l), abs(b_ - t), style()))
            elif fn == 0x061C:  # RoundRect
                h, w, b_, r, t, l = struct.unpack_from("<hhhhhh", rec)
                pts_seen.extend([(l, t), (r, b_)])
                out.append('<rect x="%d" y="%d" width="%d" height="%d" rx="%d" ry="%d" %s/>' % (
                    min(l, r), min(t, b_), abs(r - l), abs(b_ - t), abs(w) // 2, abs(h) // 2, style()))
            elif fn in (0x0418, 0x0817, 0x081A, 0x0830):  # Ellipse, Arc, Pie, Chord (drawn as ellipse)
                at = 0 if fn == 0x0418 else 8
                b_, r, t, l = struct.unpack_from("<hhhh", rec, at)
                pts_seen.extend([(l, t), (r, b_)])
                out.append('<ellipse cx="%g" cy="%g" rx="%g" ry="%g" %s/>' % (
                    (l + r) / 2, (t + b_) / 2, abs(r - l) / 2, abs(b_ - t) / 2, style(fn != 0x0817)))
            elif fn == 0x0521:  # TextOut
                ln = struct.unpack_from("<H", rec)[0]
                txt = rec[2:2 + ln].decode("cp1252", "replace")
                at = 2 + ln + (ln & 1)
                y, x = struct.unpack_from("<hh", rec, at)
                out.append(_text(x, y, txt, sel["font"], state))
                pts_seen.append((x, y))
            elif fn == 0x0A32:  # ExtTextOut
                y, x, ln, opts = struct.unpack_from("<hhhH", rec)
                at = 8 + (8 if opts & 0x6 else 0)
                txt = rec[at:at + ln].decode("cp1252", "replace")
                out.append(_text(x, y, txt, sel["font"], state))
                pts_seen.append((x, y))
            elif fn in (0x0F43, 0x0B41, 0x0940):  # StretchDIBits, DIBStretchBlt, DIBBitBlt
                if fn == 0x0F43:
                    _rop, _sh, _sw, _sy, _sx, dh, dw, dy, dx = struct.unpack_from("<Ihhhhhhhh", rec, 2)
                    dib = rec[22:]
                elif fn == 0x0B41:
                    _rop, _sh, _sw, _sy, _sx, dh, dw, dy, dx = struct.unpack_from("<Ihhhhhhhh", rec)
                    dib = rec[20:]
                else:
                    _rop, _sy, _sx, dh, dw, dy, dx = struct.unpack_from("<Ihhhhhh", rec)
                    dib = rec[16:]
                bmp = dib_to_bmp(dib) if len(dib) > 40 else None
                if bmp:
                    pts_seen.extend([(dx, dy), (dx + dw, dy + dh)])
                    out.append('<image x="%d" y="%d" width="%d" height="%d" preserveAspectRatio="none" '
                               'href="data:image/bmp;base64,%s"/>' % (
                                   min(dx, dx + dw), min(dy, dy + dh), abs(dw), abs(dh),
                                   base64.b64encode(bmp).decode()))
            elif fn == 0x061D:  # PatBlt: fills with the brush
                _rop, h, w, y, x = struct.unpack_from("<Ihhhh", rec)
                if not sel["brush"]["none"]:
                    out.append('<rect x="%d" y="%d" width="%d" height="%d" fill="%s"/>' % (
                        min(x, x + w), min(y, y + h), abs(w), abs(h), sel["brush"]["color"]))
        except struct.error:
            continue
    if not out:
        return None
    if win[2] and win[3]:
        vb = (win[0], win[1], win[2], win[3])
    elif bbox:
        vb = (bbox[0], bbox[1], bbox[2] - bbox[0], bbox[3] - bbox[1])
    elif pts_seen:
        xs = [q[0] for q in pts_seen]
        ys = [q[1] for q in pts_seen]
        vb = (min(xs), min(ys), max(xs) - min(xs) or 1, max(ys) - min(ys) or 1)
    else:
        return None
    x0, y0, w, h = vb
    tf = ""
    if w < 0 or h < 0:  # flipped window
        tf = ' transform="scale(%d %d)"' % (-1 if w < 0 else 1, -1 if h < 0 else 1)
        x0, w = (-x0, -w) if w < 0 else (x0, w)
        y0, h = (-y0, -h) if h < 0 else (y0, h)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="%d %d %d %d" preserveAspectRatio="none">'
            '<g%s>%s</g></svg>' % (x0, y0, w or 1, h or 1, tf, "".join(out)))


def _text(x, y, txt, font, state):
    anchor = {0: "start", 6: "middle", 2: "end"}.get(state["align"] & 6, "start")
    baseline = state["align"] & 24
    dy = ' dominant-baseline="hanging"' if baseline == 0 else ""
    return ('<text x="%d" y="%d" font-family="%s" font-size="%d" font-weight="%d"%s fill="%s" '
            'text-anchor="%s"%s>%s</text>' % (x, y, escape(font["face"], True), font["height"], font["weight"],
                                              ' font-style="italic"' if font["italic"] else "", state["text"],
                                              anchor, dy, escape(txt)))
