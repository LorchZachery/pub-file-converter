"""A small text-only PDF writer (standard library only), used when no browser is available to print HTML to PDF.

It uses the built-in Helvetica fonts, so it covers Western European text (Windows-1252). Characters outside
that set (Chinese, Arabic, emoji...) print as "?" and are counted, so the caller can say so and suggest the
browser route. Attachments can be embedded in the PDF as file attachments.
"""
import zlib

_W = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + \
     [278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722,
      778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500,
      556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500,
      500, 500, 334, 260, 334, 584]
PAGE_SIZES = {"letter": (612, 792), "a4": (595, 842)}

# Common characters cp1252 lacks, mapped to close equivalents before falling back to "?".
_SUBST = {"\u2212": "-", "\u2010": "-", "\u2011": "-", "\u2043": "-", "\u00ad": "", "\u200b": "", "\u200c": "",
          "\u200d": "", "\ufeff": "", "\u2002": " ", "\u2003": " ", "\u2009": " ", "\u202f": " ", "\u2007": " ",
          "\u2192": "->", "\u2190": "<-", "\u2264": "<=", "\u2265": ">=", "\u2713": "v", "\u2714": "v", "\u25cf": "*",
          "\u25aa": "*", "\u2122": "(TM)", "\t": "    "}


def _width(s, size, bold=False):
    w = 0
    for ch in s:
        o = ord(ch)
        w += _W[o - 32] if 32 <= o <= 126 else 556
    return w * size / 1000 * (1.05 if bold else 1.0)


class TextPDF:
    def __init__(self, page="letter", margin=54, title=""):
        self.pw, self.ph = PAGE_SIZES.get(page, PAGE_SIZES["letter"])
        self.m = margin
        self.title = title
        self.pages, self.ops = [], []
        self.y = self.ph - self.m
        self.unprintable = 0
        self.files = []

    # -- text encoding
    def _enc(self, s):
        out = bytearray()
        for ch in s:
            ch = _SUBST.get(ch, ch)
            for c in ch:
                try:
                    out += c.encode("cp1252")
                except UnicodeEncodeError:
                    if c.isspace():
                        out += b" "
                    else:
                        self.unprintable += 1
                        out += b"?"
        return bytes(out)

    @staticmethod
    def _lit(b):
        out = bytearray(b"(")
        for x in b:
            if x in (0x28, 0x29, 0x5C):
                out += b"\\" + bytes([x])
            elif x < 32 or x > 126:
                out += b"\\%03o" % x
            else:
                out.append(x)
        return bytes(out + b")")

    # -- layout
    def _new_page(self):
        if self.ops:
            self.pages.append(b"\n".join(self.ops))
        self.ops = []
        self.y = self.ph - self.m

    def _need(self, h):
        if self.y - h < self.m:
            self._new_page()

    def _wrap(self, text, size, bold, width):
        lines = []
        for para in text.split("\n"):
            if para == "":
                lines.append("")
                continue
            cur = ""
            for word in para.split(" "):
                cand = word if not cur else cur + " " + word
                if _width(cand, size, bold) <= width:
                    cur = cand
                    continue
                if cur:
                    lines.append(cur)
                cur = ""
                if _width(word, size, bold) > width:  # a long URL or token: hard-break it
                    # start each cut near one line's worth (2x the average), so a huge token costs O(n), not O(n^2)
                    guess = max(8, int(2 * width / max(_width("abcdefghij", size, bold) / 10, 0.1)))
                    while True:
                        cut = min(len(word), guess)
                        while cut > 1 and _width(word[:cut], size, bold) > width:
                            cut = max(1, int(cut * 0.8))
                        if cut >= len(word):
                            break
                        lines.append(word[:cut])
                        word = word[cut:]
                cur = word
            lines.append(cur)
        return lines

    def text(self, s, size=10, bold=False, indent=0, gap=2, gray=False):
        font = b"/F2" if bold else b"/F1"
        lh = size * 1.3
        for line in self._wrap(s, size, bold, self.pw - 2 * self.m - indent):
            self._need(lh)
            self.y -= lh
            if line:
                color = b"0.35 g " if gray else b"0 g "
                self.ops.append(color + b"BT " + font + b" %d Tf %.2f %.2f Td " % (size, self.m + indent, self.y) + self._lit(self._enc(line)) + b" Tj ET")
        self.y -= gap

    def rule(self, gap=6):
        self._need(gap * 2)
        self.y -= gap
        self.ops.append(b"0.75 G 0.5 w %.2f %.2f m %.2f %.2f l S" % (self.m, self.y, self.pw - self.m, self.y))
        self.y -= gap

    def page_break(self):
        if self.ops:
            self._new_page()

    def attach(self, name, data):
        self.files.append((name, data))

    @classmethod
    def _text_key(cls, name):
        try:
            return cls._lit(name.encode("ascii"))
        except UnicodeEncodeError:
            return b"<FEFF" + name.encode("utf-16-be").hex().upper().encode() + b">"

    # -- output
    def save(self, path):
        if self.ops or not self.pages:
            self.pages.append(b"\n".join(self.ops))
            self.ops = []
        objs = []  # index i holds object number i+1

        def add(body):
            objs.append(body)
            return len(objs)

        catalog = add(None)
        pages_id = add(None)
        f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        kids = []
        for content in self.pages:
            data = zlib.compress(content)
            cid = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream")
            kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] /Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> /Contents %d 0 R >>"
                            % (pages_id, self.pw, self.ph, f1, f2, cid)))
        objs[pages_id - 1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)
        names = b""
        if self.files:
            entries, used = [], set()
            for i, (name, data) in enumerate(self.files):
                key, n = name, 2
                while key in used:  # two attachments with the same name
                    stem, dot, ext = name.rpartition(".")
                    key = f"{stem} ({n}).{ext}" if dot else f"{name} ({n})"
                    n += 1
                used.add(key)
                name = key
                comp = zlib.compress(data)
                sid = add(b"<< /Type /EmbeddedFile /Length %d /Filter /FlateDecode /Params << /Size %d >> >>\nstream\n" % (len(comp), len(data)) + comp + b"\nendstream")
                uf = b"<FEFF" + name.encode("utf-16-be").hex().upper().encode() + b">"
                ascii_name = name.encode("ascii", "replace").replace(b"?", b"_")
                fs = add(b"<< /Type /Filespec /F " + self._lit(ascii_name) + b" /UF " + uf + b" /EF << /F %d 0 R >> >>" % sid)
                entries.append((self._text_key(name), fs))
            entries.sort()  # name-tree keys must be in byte order
            names = (b" /Names << /EmbeddedFiles << /Names [" + b" ".join(k + b" %d 0 R" % fs for k, fs in entries)
                     + b"] >> >> /PageMode /UseAttachments")
        objs[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R" % pages_id + names + b" >>"
        info = add(b"<< /Producer (msg-file-viewer by Lorch Labs) /Title <FEFF" + self.title.encode("utf-16-be").hex().upper().encode() + b"> >>")
        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(objs, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        for off in offsets:
            out += b"%010d 00000 n \n" % off
        out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, info, xref)
        with open(path, "wb") as f:
            f.write(out)
        return len(self.pages)
