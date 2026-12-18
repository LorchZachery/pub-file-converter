"""Read Microsoft Publisher (.pub) files with the Python standard library.

Publisher 2002 and later (2003, 2007, 2010, 2013, 2016, 2019, 2021, Microsoft 365) keep text in
Quill/QuillSub/CONTENTS, page layout in Contents and pictures in Escher/EscherDelayStm. Publisher 2000
and 98 use an older Contents layout; Publisher 97 keeps its text inside Contents. Format notes follow
the public reverse engineering in libmspub and Apache POI (HPBF); this is an independent reader.

Everything here only reads bytes. Damaged or unknown parts become warnings, never crashes.
"""
import re
import struct
import zlib
from datetime import datetime, timedelta, timezone

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
EMU_PER_INCH = 914400
EMU_PER_PT = 12700
MAX_ITEMS = 200000  # loop guard for damaged files


class PubError(Exception):
    """The file can't be read as a Publisher file; the message says why in plain words."""


def sniff_reason(data, name=""):
    """Why a file that isn't an OLE2 compound file can't be a .pub, in plain words."""
    head = data[:16]
    if not data:
        return "the file is empty (0 bytes)"
    if head.startswith(b"PK"):
        return "it is a zip file, not a Publisher file (if it came zipped, unzip it first or pass the .zip)"
    if head.startswith(b"%PDF"):
        return "it is already a PDF"
    if head.startswith(b"-----BEGIN") or head.startswith(b"ssh-") or head.startswith(b"ecdsa-"):
        return "it is a public key file (.pub is also used for SSH/PGP keys), not a Microsoft Publisher file"
    if head[:4] in (b"\x89PNG", b"GIF8") or head[:3] == b"\xff\xd8\xff":
        return "it is a picture, not a Publisher file"
    if b"<html" in data[:512].lower():
        return "it is a web page (often a download or sign-in page saved by mistake), not a Publisher file"
    return ("it is not a Microsoft Publisher file (Publisher 97 to 365 files start with the OLE2 signature); "
            "it may be damaged, cut short, or a Publisher 1.0-2.0 file, which this reader doesn't support")


# ============================================================================ OLE2 compound file

FREESECT, ENDOFCHAIN = 0xFFFFFFFF, 0xFFFFFFFE
NOSTREAM = 0xFFFFFFFF


class Ole:
    """Minimal reader for OLE2 / Compound File Binary files."""

    def __init__(self, data):
        if data[:8] != OLE_MAGIC:
            raise PubError(sniff_reason(data))
        if len(data) < 1536:
            raise PubError("the file is cut short (damaged or not fully downloaded)")
        self.data = data
        sec_shift, mini_shift = struct.unpack_from("<HH", data, 0x1E)
        if sec_shift not in (9, 12) or mini_shift != 6:
            raise PubError("the file is damaged (its header has an impossible sector size)")
        self.sec_size = 1 << sec_shift
        self.mini_size = 64
        (n_dir, n_fat, first_dir, _sig, self.cutoff, first_minifat, n_minifat, first_difat, n_difat) = \
            struct.unpack_from("<IIIIIIIII", data, 0x28)
        self.n_sectors = (len(data) - self.sec_size) // self.sec_size + 1
        difat = list(struct.unpack_from("<109I", data, 0x4C))
        sec, guard, per = first_difat, 0, self.sec_size // 4 - 1
        while sec < 0xFFFFFFFA and guard < 10000:
            vals = struct.unpack_from("<%dI" % (per + 1), self._sector(sec))
            difat.extend(vals[:per])
            sec = vals[per]
            guard += 1
        fat = []
        for s in [s for s in difat if s < 0xFFFFFFFA][:n_fat or None]:
            if s >= self.n_sectors:
                continue
            fat.extend(struct.unpack("<%dI" % (self.sec_size // 4), self._sector(s)))
        if not fat:
            raise PubError("the file is damaged (its allocation table is missing)")
        self.fat = fat
        mf = self._chain(first_minifat) if first_minifat < 0xFFFFFFFA else b""
        self.minifat = list(struct.unpack("<%dI" % (len(mf) // 4), mf[: len(mf) // 4 * 4]))
        dir_bytes = self._chain(first_dir)
        self.entries = []
        for off in range(0, len(dir_bytes) - 127, 128):
            e = dir_bytes[off:off + 128]
            name_len = struct.unpack_from("<H", e, 64)[0]
            name = e[:max(0, min(name_len, 64) - 2)].decode("utf-16-le", "replace")
            left, right, child = struct.unpack_from("<III", e, 68)
            start = struct.unpack_from("<I", e, 116)[0]
            size = struct.unpack_from("<Q", e, 120)[0]
            if self.sec_size == 512:
                size &= 0xFFFFFFFF
            self.entries.append({"name": name, "type": e[66], "left": left, "right": right,
                                 "child": child, "start": start, "size": size})
        if not self.entries or self.entries[0]["type"] != 5:
            raise PubError("the file is damaged (its directory is missing)")
        root = self.entries[0]
        self.ministream = self._chain(root["start"], root["size"]) if root["start"] < 0xFFFFFFFA else b""
        self._kids = {}

    def _sector(self, n):
        off = (n + 1) * self.sec_size
        chunk = self.data[off:off + self.sec_size]
        if len(chunk) < self.sec_size:
            if not chunk:
                raise PubError("the file is damaged or cut short (a part points past the end of the file)")
            chunk += b"\0" * (self.sec_size - len(chunk))
        return chunk

    def _chain(self, start, size=None):
        out, sec, seen = [], start, set()
        while sec < 0xFFFFFFFA and sec not in seen and sec < len(self.fat):
            seen.add(sec)
            out.append(self._sector(sec))
            if size is not None and len(out) * self.sec_size >= size:
                break
            sec = self.fat[sec]
        data = b"".join(out)
        return data if size is None else data[:size]

    def _mini(self, start, size):
        out, sec, seen = [], start, set()
        while sec < 0xFFFFFFFA and sec not in seen and sec < len(self.minifat):
            seen.add(sec)
            off = sec * 64
            out.append(self.ministream[off:off + 64])
            sec = self.minifat[sec]
        return b"".join(out)[:size]

    def children(self, idx):
        if idx in self._kids:
            return self._kids[idx]
        out, stack, seen = {}, [self.entries[idx]["child"]], set()
        while stack:
            i = stack.pop()
            if i == NOSTREAM or i >= len(self.entries) or i in seen:
                continue
            seen.add(i)
            e = self.entries[i]
            out[e["name"]] = i
            stack.extend((e["left"], e["right"]))
        self._kids[idx] = out
        return out

    def find(self, path):
        """Index of a stream or storage by path like 'Quill/QuillSub/CONTENTS' (case-insensitive), or None."""
        idx = 0
        for part in path.split("/"):
            kids = {k.lower(): v for k, v in self.children(idx).items()}
            if part.lower() not in kids:
                return None
            idx = kids[part.lower()]
        return idx

    def read(self, path):
        idx = self.find(path)
        if idx is None:
            return None
        e = self.entries[idx]
        if e["type"] != 2:
            return None
        if e["size"] < self.cutoff:
            return self._mini(e["start"], e["size"])
        return self._chain(e["start"], e["size"])


# ============================================================================ small readers

def u8(b, o):
    return b[o] if 0 <= o < len(b) else 0


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0] if 0 <= o and o + 2 <= len(b) else 0


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0] if 0 <= o and o + 4 <= len(b) else 0


def s32(b, o):
    return struct.unpack_from("<i", b, o)[0] if 0 <= o and o + 4 <= len(b) else 0


# Contents "blocks": 1 byte id, 1 byte type, then data whose length depends on the type.
GENERAL_CONTAINER, STRING_CONTAINER, TRAILER_DIRECTORY, SHAPE_SEQNUM = 0x88, 0xC0, 0x90, 0x70
_FIXED = {0x05: 0, 0x08: 0, 0x0A: 0, 0x78: 0, 0x10: 2, 0x12: 2, 0x18: 2, 0x1A: 2, 0x07: 2,
          0x20: 4, 0x22: 4, 0x58: 4, 0x68: 4, 0x70: 4, 0xB8: 4, 0x28: 8, 0x38: 16, 0x48: 24}
_VAR = {0x80, 0x82, 0x88, 0x8A, 0x90, 0x98, 0xA0, 0xC0}


class Block:
    __slots__ = ("id", "type", "start", "data_off", "length", "value", "end")


def read_block(b, pos):
    """Parse one block at pos. .end is where the next sibling starts; children of a container start
    at data_off + 4."""
    blk = Block()
    blk.start = pos
    blk.id, blk.type = u8(b, pos), u8(b, pos + 1)
    blk.data_off = pos + 2
    if blk.type in _VAR:
        blk.length = u32(b, blk.data_off)
        blk.value = 0
    else:
        blk.length = _FIXED.get(blk.type, 0)
        blk.value = {2: u16, 4: u32}.get(blk.length, lambda *_: 0)(b, blk.data_off)
    blk.end = blk.data_off + max(blk.length, 0)
    if blk.type in _VAR and blk.length < 4:
        blk.end = blk.data_off + 4  # damaged length; step over it
    return blk


def iter_blocks(b, start, end):
    """Sibling blocks from start up to end."""
    pos, n = start, 0
    end = min(end, len(b))
    while pos + 2 <= end and n < MAX_ITEMS:
        blk = read_block(b, pos)
        if blk.end <= pos:
            break
        yield blk
        pos = blk.end
        n += 1


def children(b, blk):
    return iter_blocks(b, blk.data_off + 4, blk.end)


# ============================================================================ text model

class Span:
    __slots__ = ("text", "bold", "italic", "underline", "size", "font", "color", "sup", "sub", "caps",
                 "small_caps", "link", "start")

    def __init__(self, text, style=None, link=None, start=0):
        self.text = text
        self.start = start
        s = style or {}
        self.bold = s.get("bold", False)
        self.italic = s.get("italic", False)
        self.underline = s.get("underline", False)
        self.size = s.get("size")
        self.font = s.get("font")
        self.color = s.get("color")
        self.sup = s.get("sup", False)
        self.sub = s.get("sub", False)
        self.caps = s.get("caps", False)
        self.small_caps = s.get("small_caps", False)
        self.link = link

    def to_dict(self):
        d = {"text": self.text}
        for k in ("bold", "italic", "underline", "sup", "sub", "caps", "small_caps"):
            if getattr(self, k):
                d[k] = True
        for k in ("size", "font", "color", "link"):
            if getattr(self, k):
                d[k] = getattr(self, k)
        return d


class Paragraph:
    __slots__ = ("spans", "align", "bullet", "numbered", "space_before", "space_after", "indent_left",
                 "indent_first")

    def __init__(self, spans, style=None):
        self.spans = spans
        s = style or {}
        self.align = s.get("align", "left")
        self.bullet = s.get("bullet")
        self.numbered = s.get("numbered", False)
        self.space_before = s.get("space_before", 0)
        self.space_after = s.get("space_after", 0)
        self.indent_left = s.get("indent_left", 0)
        self.indent_first = s.get("indent_first", 0)

    @property
    def text(self):
        return "".join(s.text for s in self.spans)

    def to_dict(self):
        d = {"text": self.text, "align": self.align, "spans": [s.to_dict() for s in self.spans]}
        if self.bullet:
            d["bullet"] = self.bullet
        if self.numbered:
            d["numbered"] = True
        return d


class Story:
    """One text box's text (a 'story' can flow through linked boxes; table text holds every cell)."""

    def __init__(self, sid, paragraphs, cell_ends=None):
        self.id = sid
        self.paragraphs = paragraphs
        self.cell_ends = cell_ends  # character offsets where table cells end, if this is table text

    @property
    def text(self):
        return "\n".join(p.text for p in self.paragraphs)

    def cells(self):
        """Table cell texts in order (list of paragraph lists)."""
        if not self.cell_ends:
            return None
        out, cur, pos, ends, i = [], [], 0, list(self.cell_ends), 0
        for p in self.paragraphs:
            cur.append(p)
            pos += len(p.text) + 1
            while i < len(ends) and pos >= ends[i]:
                out.append(cur)
                cur = []
                i += 1
        if cur:
            out.append(cur)
        return out


# Quill special characters
_QUILL_MAP = {"\x0b": "\n", "\x1e": "-", "\x1f": "", "\x0c": "", "\x00": "", "\x0e": "", "\x07": ""}


def clean_quill_text(t):
    t = "".join(_QUILL_MAP.get(c, c) for c in t)
    return re.sub(r"[\x01-\x06\x08\x10-\x1d]", "", t)


# ============================================================================ document

class Shape:
    __slots__ = ("seq", "page", "x", "y", "w", "h", "text_id", "image", "kind", "table", "order", "group",
                 "on_master", "style", "rotation")

    def __init__(self, seq):
        self.seq = seq
        self.page = None
        self.x = self.y = self.w = self.h = None  # inches from the page's top-left corner
        self.text_id = None
        self.image = None  # index into Document.images
        self.kind = "shape"
        self.table = None  # (rows, cols, [cell dicts]) for tables
        self.order = 10 ** 9
        self.group = None
        self.on_master = False
        self.rotation = 0  # degrees clockwise
        self.style = None  # {"geom", "fill", "fill_opacity", "line", "line_w_pt", "flip_h", "flip_v"} or None


class Image:
    __slots__ = ("index", "ext", "data", "kind", "note", "width", "height", "used", "svg_cache")

    def __init__(self, index, ext, data, kind, note=""):
        self.index, self.ext, self.data, self.kind, self.note = index, ext, data, kind, note
        self.width, self.height = image_size(ext, data)
        self.used = False

    @property
    def browser_ok(self):
        return self.ext in ("png", "jpg", "gif", "bmp")


class Page:
    def __init__(self, seq, number):
        self.seq = seq
        self.number = number
        self.shapes = []
        self.master = None
        self.is_master = False


class Document:
    def __init__(self):
        self.version = "unknown"
        self.pages = []
        self.masters = {}
        self.stories = {}       # text id -> Story
        self.story_order = []   # text ids in file order
        self.images = []
        self.shapes = {}
        self.fonts = []
        self.width = 8.5
        self.height = 11.0
        self.meta = {}
        self.thumbnail = None   # (ext, bytes)
        self.warnings = []
        self.layout = False     # True when pages and positions were read
        self.group_parent = {}  # child shape seq -> group shape seq
        self.links = []         # every hyperlink address, in file order
        self.palette = []       # scheme colors that shape fills and lines refer to
        self.fill_pictures = set()  # picture indexes used only as pattern/texture fills

    # convenience ----------------------------------------------------------------
    @property
    def text(self):
        return "\n\n".join(self.stories[i].text for i in self.story_order if i in self.stories)

    def word_count(self):
        return len(re.findall(r"\w+", self.text))

    def placed_story_ids(self):
        return {s.text_id for p in self.pages for s in p.shapes if s.text_id is not None}

    def unplaced_stories(self):
        placed = self.placed_story_ids()
        used = {id(p.master) for p in self.pages if p.master}
        masters = {s.text_id for m in self.masters.values() if id(m) in used for s in m.shapes
                   if s.text_id is not None}
        return [self.stories[i] for i in self.story_order
                if i in self.stories and i not in placed and i not in masters and self.stories[i].text.strip()]


# ============================================================================ Quill (text)

def _quill_index(q, warn):
    """Chunk references of the Quill stream: name -> list of (id, offset, length)."""
    refs = []
    pos, seen = 0x18, set()
    while pos != 0xFFFFFFFF and pos not in seen and len(seen) < 1000 and pos + 8 <= len(q):
        seen.add(pos)
        n = u16(q, pos + 2)
        nxt = u32(q, pos + 4)
        for i in range(n):
            o = pos + 8 + i * 24
            if o + 24 > len(q):
                warn("the text index is cut short")
                break
            name = q[o + 2:o + 6].decode("latin-1")
            cid = u16(q, o + 6)
            refs.append((name, cid, u32(q, o + 16), u32(q, o + 20)))
        pos = nxt
    return refs


def _style_blocks(q, start):
    """The blocks of one style record (u32 length, then blocks)."""
    ln = u32(q, start)
    return list(iter_blocks(q, start + 4, start + ln)), ln


def _char_style(q, start, fonts, colors):
    st = {}
    blocks, _ = _style_blocks(q, start)
    for b in blocks:
        if b.id == 0x02:
            st["bold"] = True
        elif b.id == 0x03:
            st["italic"] = True
        elif b.id == 0x1E:
            st["underline"] = (b.value & 0xFF) != 0
        elif b.id == 0x0C and b.value:
            st["size"] = round(b.value / EMU_PER_PT, 1)
        elif b.id == 0x0F:
            if b.value == 1:
                st["sup"] = True
            elif b.value == 2:
                st["sub"] = True
        elif b.id == 0x13:
            st["small_caps"] = True
        elif b.id == 0x14:
            st["caps"] = True
        elif b.id in (0x2E, 0x44):
            idx = b.value if b.id == 0x2E else _first_sub(q, b, 0x00)
            if idx is not None and 0 <= idx < len(colors) and colors[idx] is not None:
                st["color"] = colors[idx]
        elif b.id == 0x24:
            fi = _font_index(q, b)
            if fi is not None and 0 <= fi < len(fonts):
                st["font"] = fonts[fi]
    return st


def _first_sub(q, blk, want_id):
    if blk.type not in _VAR:
        return None
    for s in children(q, blk):
        if s.id == want_id:
            return s.value
    return None


def _font_index(q, blk):
    if blk.type not in _VAR:
        return None
    for s in children(q, blk):
        if s.type == GENERAL_CONTAINER:
            for ss in children(q, s):
                return ss.value
    return None


_ALIGN = {0: "left", 1: "right", 2: "center", 6: "justify"}


def _para_style(q, start):
    st = {}
    blocks, _ = _style_blocks(q, start)
    for b in blocks:
        if b.id == 0x04:
            st["align"] = _ALIGN.get(b.value & 0xFF, "left")
        elif b.id == 0x12:
            st["space_before"] = b.value
        elif b.id == 0x13:
            st["space_after"] = b.value
        elif b.id == 0x0D:
            st["indent_left"] = b.value
        elif b.id == 0x0C:
            st["indent_first"] = s32(q, b.data_off) if b.length == 4 else b.value
        elif b.id == 0x19 and b.type not in _VAR:
            st["default_char"] = b.value
        elif b.id == 0x57 and b.type in _VAR:
            bullet = None
            for s in children(q, b):
                if s.id == 0x01 and s.value:
                    bullet = s.value
            if bullet and 32 <= bullet < 0x110000:
                st["bullet"] = chr(bullet)
            else:
                st["numbered"] = True
    return st


def _fdp(q, off, length, parse):
    """FDPC/FDPP page: u16 count, 6 bytes, count u32 text offsets, count u16 style offsets."""
    n = u16(q, off)
    if n == 0 or off + 8 + n * 6 > off + max(length, 0) + 8 or n > 4096:
        return []
    ends = [u32(q, off + 8 + 4 * i) for i in range(n)]
    sty = [u16(q, off + 8 + 4 * n + 2 * i) for i in range(n)]
    out = []
    for e, so in zip(ends, sty):
        out.append((e, parse(off + so) if so else {}))
    return out


def _parse_colors(q, off):
    n = u32(q, off)
    pos = off + 12
    out = []
    for _ in range(min(n, 4096)):
        ln = u32(q, pos)
        col = None
        for b in iter_blocks(q, pos + 4, pos + ln):
            if b.id == 0x01:
                col = b.value  # raw color reference; resolved once the scheme palette is known
        out.append(col)
        if ln <= 0:
            break
        pos += ln
    return out


def _resolve_text_colors(doc):
    """Text colors are references like shape colors (RGB or a scheme palette slot); make them #rrggbb."""
    for st in doc.stories.values():
        for para in st.paragraphs:
            for sp in para.spans:
                if isinstance(sp.color, int):
                    c = escher_color(sp.color, doc.palette)
                    sp.color = None if c in (None, "#000000") else c


def _rgb(v):
    if (v >> 24) & 0xFF:
        return None  # scheme / palette colour; not resolved here
    return "#%02x%02x%02x" % (v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)


def _parse_fonts(q, off):
    n = u32(q, off + 4)
    pos = off + 8 + 12 + 4 * n
    out = []
    for _ in range(min(n, 2048)):
        ln = u16(q, pos)
        name = q[pos + 2:pos + 2 + ln * 2].decode("utf-16-le", "replace").rstrip("\0")
        out.append(name)
        pos += 2 + ln * 2 + 4
        if pos > len(q):
            break
    return out


def parse_quill(q, doc):
    warn = doc.warnings.append
    if q[:8] != b"CHNKINK ":
        warn("the text part doesn't start the usual way; text may be missing")
    refs = _quill_index(q, warn)
    by = {}
    for name, cid, off, ln in refs:
        by.setdefault(name, []).append((cid, off, ln))
    text_refs = by.get("TEXT", [])
    if not text_refs:
        warn("no text found in this publication")
        return
    t_cid, t_off, t_len = text_refs[0]
    raw = q[t_off:t_off + t_len]
    total_chars = len(raw) // 2

    fonts = []
    for _, off, _ln in by.get("FONT", [])[:1]:
        fonts = _parse_fonts(q, off)
    doc.fonts = [f for f in fonts if f]
    colors = []
    for _, off, _ln in by.get("PL  ", [])[:1]:
        colors = _parse_colors(q, off)

    # default character styles (second STSH chunk): text with no font, size or color of its own uses them
    default_chars = []
    stsh = by.get("STSH", [])
    if len(stsh) >= 2:
        _, off, ln = stsh[1]
        try:
            n = min(u32(q, off + 4), 2000)
            offs = [u32(q, off + 20 + 4 * i) for i in range(n)]
            for i, o in enumerate(offs):
                if i % 2 == 0 and off + 20 + o + 6 <= len(q):
                    default_chars.append(_char_style(q, off + 20 + o + 2, fonts, colors))
        except (struct.error, IndexError):
            default_chars = []

    # story lengths (STRS) and ids (SYID)
    lengths, ids = [], []
    for _, off, ln in by.get("STRS", [])[:1]:
        n = u32(q, off)
        start = off + 4 + u32(q, off + 4)
        lengths = [u32(q, start + 4 * i) for i in range(min(n, 100000))]
    for _, off, ln in by.get("SYID", [])[:1]:
        n = u32(q, off + 4)
        ids = [u32(q, off + 8 + 4 * i) for i in range(min(n, 100000))]
    if not lengths or sum(lengths) > total_chars + 8:
        if lengths:
            warn("the text-box boundaries look damaged; text is kept as one block")
        lengths = [total_chars]
    if len(ids) < len(lengths):
        ids = ids + list(range(100000, 100000 + len(lengths) - len(ids)))

    # character and paragraph runs (absolute stream offsets of each run's last byte)
    spans = []
    for _, off, ln in by.get("FDPC", []):
        spans.extend(_fdp(q, off, ln, lambda p: _char_style(q, p, fonts, colors)))
    paras = []
    for _, off, ln in by.get("FDPP", []):
        paras.extend(_fdp(q, off, ln, lambda p: _para_style(q, p)))
    spans.sort(key=lambda x: x[0])
    paras.sort(key=lambda x: x[0])

    def style_at(runs, byte_pos):
        # first run whose end offset is >= this byte
        lo, hi = 0, len(runs)
        while lo < hi:
            mid = (lo + hi) // 2
            if runs[mid][0] < byte_pos:
                lo = mid + 1
            else:
                hi = mid
        return runs[lo][1] if lo < len(runs) else {}

    # table cell ends (TCD, keyed by story index)
    tcd = {}
    for cid, off, ln in by.get("TCD ", []):
        n = u32(q, off) + 1
        vals = [u32(q, off + 0xC + 4 * i) for i in range(min(n, 10000))]
        tcd[cid] = [v + 2 if i != len(vals) - 1 else v for i, v in enumerate(vals)]

    links = {}
    for cid, off, ln in by.get("TOKN", []):
        got = _parse_links(q[off:off + ln])
        if got:
            links[cid] = got
            doc.links.extend(u for _, u in got if u)

    pos = 0
    for si, (n_chars, sid) in enumerate(zip(lengths, ids)):
        chars = raw[pos * 2:(pos + n_chars) * 2].decode("utf-16-le", "replace")
        base = t_off + pos * 2
        pars, cur_spans, cur_text, cur_style, para_start = [], [], [], None, 0
        span_start = [0]

        def flush_span():
            if cur_text:
                cur_spans.append(Span(clean_quill_text("".join(cur_text)), cur_style, start=span_start[0]))
                cur_text.clear()

        for k, ch in enumerate(chars):
            if not cur_text:
                span_start[0] = k
            byte = base + 2 * k + 2  # runs store the offset just past their last character
            st = style_at(spans, byte)
            if st is not cur_style:
                flush_span()
                cur_style = st
                span_start[0] = k
            if ch == "\r":
                flush_span()
                pst = style_at(paras, byte)
                _apply_default_char(cur_spans, pst, default_chars)
                pars.append(Paragraph([s for s in cur_spans if s.text], pst))
                cur_spans = []
                para_start = k + 1
            else:
                cur_text.append(ch)
        flush_span()
        if cur_spans:
            pst = style_at(paras, base + 2 * len(chars))
            _apply_default_char(cur_spans, pst, default_chars)
            pars.append(Paragraph([s for s in cur_spans if s.text], pst))
        cell_ends = None
        if si in tcd:
            cell_ends = [v // 2 if v > n_chars * 1.5 else v for v in tcd[si]]
        if si in links:
            _apply_links(pars, links[si])
            _drop_link_markers(pars)
        doc.stories[sid] = Story(sid, pars, cell_ends)
        doc.story_order.append(sid)
        pos += n_chars
    if pos < total_chars - 1:
        warn("%d characters after the last text box were not assigned to a box" % (total_chars - pos))


_URL_START = re.compile(r"^(https?://|mailto:|ftp://|file:|www\.|[A-Za-z]:\\|\\\\|#)", re.I)


def _parse_links(b):
    """Hyperlinks in a TOKN chunk: [(character offset in the story, address)]."""
    n = u32(b, 0)
    if not 0 < n < 5000 or 12 + 4 * (n + 1) > len(b):
        return []
    starts = [u32(b, 12 + 4 * i) for i in range(n)]
    urls, i = [], 12 + 4 * (n + 1)
    while i + 2 < len(b) and len(urls) < n:
        ln = u16(b, i)
        if 0 < ln < 4096 and i + 2 + ln * 2 <= len(b):
            try:
                t = b[i + 2:i + 2 + ln * 2].decode("utf-16-le")
            except UnicodeDecodeError:
                t = ""
            if t and t.isprintable() and (_URL_START.match(t) or "://" in t or "@" in t):
                urls.append(t)
                i += 2 + ln * 2
                continue
        i += 1
    return [(st, urls[k] if k < len(urls) else None) for k, st in enumerate(starts)]


def _apply_default_char(spans, para_style, default_chars):
    """Fill in what a span leaves out from the paragraph's default character style (bold/italic toggle)."""
    if not default_chars:
        return
    idx = para_style.get("default_char", 0) if para_style else 0
    if not 0 <= idx < len(default_chars):
        idx = 0
    d = default_chars[idx]
    if not d:
        return
    for sp in spans:
        if sp.font is None and d.get("font"):
            sp.font = d["font"]
        if sp.size is None and d.get("size"):
            sp.size = d["size"]
        if sp.color is None and d.get("color") is not None:
            sp.color = d["color"]
        if not sp.underline and d.get("underline"):
            sp.underline = True
        if d.get("bold"):
            sp.bold = not sp.bold
        if d.get("italic"):
            sp.italic = not sp.italic
        if d.get("caps") and not sp.caps:
            sp.caps = True


def _drop_link_markers(paragraphs):
    """Publisher puts a lone '#' field marker before some link text; Publisher itself doesn't show it."""
    for p in paragraphs:
        keep = []
        for i, sp in enumerate(p.spans):
            nxt = p.spans[i + 1] if i + 1 < len(p.spans) else None
            if sp.text == "#" and sp.link and nxt is not None and nxt.link == sp.link:
                continue
            keep.append(sp)
        p.spans = keep


def _apply_links(paragraphs, links):
    starts = sorted(s for s, _ in links)
    pos = 0
    flat = []
    for p in paragraphs:
        for sp in p.spans:
            flat.append(sp)
    for start, url in links:
        if not url:
            continue
        nxt = min([s for s in starts if s > start] + [10 ** 9])
        hit = False
        for sp in flat:
            if sp.start + len(sp.text) <= start or sp.start >= nxt:
                if hit and sp.start >= nxt:
                    break
                continue
            if not hit or sp.underline:
                sp.link = url
                hit = True
            else:
                break


# ============================================================================ Contents (pages, shapes), Publisher 2002+

DUMMY_PAGES_2K2 = {0x10D, 0x110, 0x113, 0x117}


def parse_contents_2k2(c, doc):
    trailer = u32(c, 0x1A)
    if not trailer or trailer + 4 > len(c):
        doc.warnings.append("the page layout part is damaged; text is listed without page positions")
        return {}
    tlen = u32(c, trailer)
    chunks = []  # (type, offset, seq, parent)
    seq = 0
    for part in list(iter_blocks(c, trailer + 4, trailer + tlen))[:3]:
        if part.type != TRAILER_DIRECTORY:
            continue
        for blk in children(c, part):
            if blk.type == GENERAL_CONTAINER:
                ctype = coff = parent = None
                for s in children(c, blk):
                    if s.id == 0x02:
                        ctype = s.value
                    elif s.id == 0x04:
                        coff = s.value
                    elif s.id == 0x05:
                        parent = s.value
                if ctype is not None and coff is not None:
                    chunks.append((ctype, coff, seq, parent))
            seq += 1
    pages_order = []
    page_info = {}
    for ctype, off, sq, parent in chunks:
        ln = u32(c, off)
        if ctype == 0x44:  # document
            for b in iter_blocks(c, off + 4, off + ln):
                if b.id == 0x12 and b.type in _VAR:
                    for s in children(c, b):
                        if s.id == 0x01 and s.value:
                            doc.width = s.value / EMU_PER_INCH
                        elif s.id == 0x02 and s.value:
                            doc.height = s.value / EMU_PER_INCH
                elif b.id == 0x02 and b.type in _VAR:
                    for s in children(c, b):
                        if s.id == 0 and s.type in (0x68, 0x70, 0x20, 0x22, 0x58, 0xB8):
                            pages_order.append(s.value)
        elif ctype == 0x5C:  # color palette (scheme colors)
            for b in iter_blocks(c, off + 4, off + ln):
                if b.type != 0xA0:
                    continue
                for e in children(c, b):
                    if e.type == GENERAL_CONTAINER:
                        col = None
                        for s in children(c, e):
                            if s.id == 0x01 and s.type not in _VAR:
                                col = "#%02x%02x%02x" % (s.value & 0xFF, (s.value >> 8) & 0xFF, (s.value >> 16) & 0xFF)
                        doc.palette.append(col)
                    elif e.type == 0x78:  # empty palette slot: black
                        doc.palette.append("#000000")
        elif ctype == 0x43:  # page
            info = {"shapes": [], "master_name": False, "applied_master": None}
            for b in iter_blocks(c, off + 4, off + ln):
                if b.id == 0x02 and b.type in _VAR:
                    info["shapes"] = [s.value for s in children(c, b) if s.type == SHAPE_SEQNUM]
                elif b.id == 0x0E and b.type == STRING_CONTAINER:
                    info["master_name"] = any(c[b.data_off + 4:b.end])
                elif b.id == 0x0D and b.type not in _VAR:
                    info["applied_master"] = b.value
            page_info[sq] = info
        elif ctype in (0x01, 0x20, 0x30, 0x31, 0x10):
            sh = doc.shapes.setdefault(sq, Shape(sq))
            if ctype in (0x30, 0x31):
                sh.kind = "group"
            elif ctype == 0x10:
                sh.kind = "table"
            rows = cols = None
            for b in iter_blocks(c, off + 4, off + ln):
                if b.id == 0x27 and b.type not in _VAR:
                    sh.text_id = b.value
                elif ctype == 0x10 and b.id == 0x66:
                    rows = b.value
                elif ctype == 0x10 and b.id == 0x67:
                    cols = b.value
            if ctype == 0x10 and rows and cols:
                sh.table = (rows, cols)
            if sh.text_id is not None and sh.kind == "shape":
                sh.kind = "text"
    # masters and pages
    masters = {sq for sq, i in page_info.items() if i["master_name"]}
    for sq in masters:
        m = Page(sq, 0)
        m.is_master = True
        doc.masters[sq] = m
        for shseq in page_info[sq]["shapes"]:
            sh = doc.shapes.setdefault(shseq, Shape(shseq))
            sh.page = sq
            sh.on_master = True
            m.shapes.append(sh)
    order = [p for p in pages_order if p in page_info and p not in masters and p not in DUMMY_PAGES_2K2]
    if not order:
        order = sorted(p for p in page_info if p not in masters and p not in DUMMY_PAGES_2K2)
    for n, sq in enumerate(order, 1):
        p = Page(sq, n)
        am = page_info[sq]["applied_master"]
        p.master = doc.masters.get(am) if am is not None else None
        if p.master is None and len(doc.masters) == 1:
            p.master = next(iter(doc.masters.values()))
        for shseq in page_info[sq]["shapes"]:
            sh = doc.shapes.setdefault(shseq, Shape(shseq))
            sh.page = sq
            p.shapes.append(sh)
        doc.pages.append(p)
    doc.layout = bool(doc.pages)
    return page_info


# ============================================================================ Escher (pictures and positions)

BLIP_TYPES = {0xF01A: "emf", 0xF01B: "wmf", 0xF01C: "pict", 0xF01D: "jpg", 0xF01E: "png", 0xF01F: "dib",
              0xF029: "tif", 0xF02A: "jpg"}
_ONE_UID = {"wmf": (0x216,), "emf": (0x3D4,), "png": (0x6E0,), "jpg": (0x46A, 0x6E2, 0x46B, 0x6E3),
            "dib": (0x7A8,), "tif": (0x6E4,), "pict": (0x542,)}


def _rec(b, pos):
    if pos + 8 > len(b):
        return None
    ver_inst, rtype, ln = struct.unpack_from("<HHI", b, pos)
    return ver_inst, rtype, pos + 8, ln


def decode_blip(rtype, inst_word, body):
    """Return (ext, bytes, note) for one picture record body."""
    ext = BLIP_TYPES.get(rtype)
    inst = inst_word >> 4
    if ext is None:
        return None
    one = inst in _ONE_UID.get(ext, ())
    if ext in ("wmf", "emf", "pict"):
        off = 16 + (0 if one else 16) + 34
        hdr = body[off - 34:off]
        data = body[off:]
        compressed = len(hdr) == 34 and hdr[32] == 0
        if compressed:
            try:
                data = zlib.decompress(data)
            except zlib.error:
                try:
                    data = zlib.decompressobj().decompress(data)
                except zlib.error:
                    return ext, data, "damaged picture"
        if ext == "wmf" and data[:4] != b"\xd7\xcd\xc6\x9a":
            # add a placeable header so other programs know the size
            pass
        if ext == "pict":
            data = b"\0" * 512 + data
        return ext, data, ""
    off = 16 + (0 if one else 16) + 1
    if ext == "jpg" and inst in (0x46B, 0x6E3):
        off += 4  # CMYK JPEG has an extra tag
    data = body[off:]
    if ext == "dib":
        data = dib_to_bmp(data)
        ext = "bmp"
    if ext == "jpg" and data[:2] != b"\xff\xd8":
        i = data.find(b"\xff\xd8\xff")
        if 0 <= i < 64:
            data = data[i:]
    if ext == "png" and data[:4] != b"\x89PNG":
        i = data.find(b"\x89PNG")
        if 0 <= i < 64:
            data = data[i:]
    return ext, data, ""


def dib_to_bmp(dib):
    if len(dib) < 40:
        return dib
    bpp = u16(dib, 14)
    ncol = u32(dib, 32)
    hdr = u32(dib, 0)
    if ncol == 0 and bpp <= 8:
        ncol = 1 << bpp
    off = 14 + hdr + 4 * ncol
    return b"BM" + struct.pack("<IHHI", len(dib) + 14, 0, 0, off) + dib


def parse_escher(esc, delay, doc):
    """Read pictures and shape positions. Returns {shape seq: (x, y, w, h) in inches}."""
    warn = doc.warnings.append
    # 1. pictures from the delay stream, in order
    delay_imgs = {}   # offset in delay stream -> Image index
    pos, n = 0, 0
    while delay and pos + 8 <= len(delay) and n < MAX_ITEMS:
        r = _rec(delay, pos)
        if r is None:
            break
        vi, rt, body, ln = r
        if ln > len(delay) - body:
            ln = len(delay) - body
        if rt in BLIP_TYPES:
            got = decode_blip(rt, vi, delay[body:body + ln])
            if got:
                ext, data, note = got
                img = Image(len(doc.images) + 1, ext, data, "picture", note)
                doc.images.append(img)
                delay_imgs[pos] = img.index
        pos = body + ln
        n += 1
    # 2. blip store (BSE records) -> which delay picture each picture id means
    pxid_to_img = {}
    positions = {}
    styles = {}
    rotations = {}
    fill_pxids = set()
    group_parent = {}
    doc.group_parent = group_parent
    if not esc:
        return positions
    bse_list = []

    def walk(start, end, depth, group_ctx):
        p = start
        k = 0
        while p + 8 <= end and k < MAX_ITEMS:
            r = _rec(esc, p)
            if r is None:
                break
            vi, rt, body, ln = r
            if ln > end - body:
                ln = max(0, end - body)
            if rt == 0xF007:  # BSE
                foDelay = u32(esc, body + 28)
                size = u32(esc, body + 20)
                btype = esc[body] if body < len(esc) else 0
                inner = None
                if ln > 36 + 8:  # picture stored inside the BSE
                    rr = _rec(esc, body + 36)
                    if rr and rr[1] in BLIP_TYPES:
                        got = decode_blip(rr[1], rr[0], esc[rr[2]:rr[2] + rr[3]])
                        if got:
                            img = Image(len(doc.images) + 1, got[0], got[1], "picture", got[2])
                            doc.images.append(img)
                            inner = img.index
                bse_list.append(inner if inner else delay_imgs.get(foDelay) if size else None)
            elif rt in (0xF000, 0xF001, 0xF002):
                walk(body, body + ln, depth + 1, group_ctx)
                if rt in (0xF000, 0xF002):
                    ln += 4  # Publisher adds 4 trailing bytes after these containers
            elif rt == 0xF003 and depth < 50:
                walk_group(body, body + ln, group_ctx)
            p = body + ln
            k += 1

    def shape_info(start, end):
        info = {"id": None, "anchor": None, "child": None, "pxid": None, "group_rect": None, "leader": False,
                "props": {}, "geom": 0, "flags": 0}
        p, k = start, 0
        while p + 8 <= end and k < 1000:
            r = _rec(esc, p)
            if r is None:
                break
            vi, rt, body, ln = r
            ln = min(ln, max(0, end - body))
            if rt == 0xF009:
                info["group_rect"] = struct.unpack_from("<iiii", esc, body) if body + 16 <= len(esc) else None
            elif rt == 0xF00A:
                info["leader"] = bool(u32(esc, body + 4) & 0x1)
                info["geom"] = vi >> 4
                info["flags"] = u32(esc, body + 4)
            elif rt == 0xF00B:
                nprop = vi >> 4
                cpos = body + nprop * 6  # complex property data follows the fixed table, in order
                for i in range(nprop):
                    o = body + i * 6
                    if o + 6 > body + ln:
                        break
                    raw_id = u16(esc, o)
                    pid = raw_id & 0x3FFF
                    val = u32(esc, o + 2)
                    if raw_id & 0x8000:  # complex: value is the byte length of its data
                        if pid in (0x145, 0x146) and cpos + val <= body + ln:
                            info["props"][pid] = esc[cpos:cpos + val]
                        cpos += val
                        continue
                    if pid == 0x104:
                        info["pxid"] = val
                    elif pid in _STYLE_PROPS:
                        info["props"][pid] = val
            elif rt == 0xF011:
                vals = _escher_values(esc, body + 4, body + ln)
                info["id"] = vals.get(0x6801)
            elif rt == 0xF010:
                vals = _escher_values(esc, body + 4, body + ln)
                info["anchor"] = client_anchor(vals)
            elif rt == 0xF00F:
                if body + 16 <= len(esc):
                    info["child"] = struct.unpack_from("<iiii", esc, body)
            p = body + ln
            k += 1
        return info

    def walk_group(start, end, ctx, depth=0, parent=None):
        """ctx: (coord system rect, absolute rect) of the enclosing group; parent: its shape id."""
        p, k = start, 0
        first = True
        group_abs = None
        group_sys = None
        leader = None
        local_ctx = None
        while p + 8 <= end and k < MAX_ITEMS:
            r = _rec(esc, p)
            if r is None:
                break
            vi, rt, body, ln = r
            ln = min(ln, max(0, end - body))
            if rt == 0xF004:
                info = shape_info(body, body + ln)
                rect = None
                if info["anchor"]:
                    rect = info["anchor"]
                elif info["child"] and (local_ctx or ctx) and (local_ctx or ctx)[1]:
                    sys_r, abs_r = (ctx if first else (local_ctx or ctx))
                    sw = (sys_r[2] - sys_r[0]) or 1
                    shh = (sys_r[3] - sys_r[1]) or 1
                    sx = (abs_r[2] - abs_r[0]) / sw
                    sy = (abs_r[3] - abs_r[1]) / shh
                    cx = info["child"]
                    rect = (abs_r[0] + (cx[0] - sys_r[0]) * sx, abs_r[1] + (cx[1] - sys_r[1]) * sy,
                            abs_r[0] + (cx[2] - sys_r[0]) * sx, abs_r[1] + (cx[3] - sys_r[1]) * sy)
                if first and info["group_rect"]:
                    group_sys = info["group_rect"]
                    group_abs = rect
                    leader = info["id"]
                    if group_sys and group_abs:
                        local_ctx = (group_sys, group_abs)
                elif info["id"] is not None and (leader if leader is not None else parent) is not None:
                    group_parent[info["id"]] = leader if leader is not None else parent
                if info["id"] is not None:
                    if rect:
                        positions[info["id"]] = rect
                    st = _shape_style(info, doc.palette)
                    if st:
                        styles[info["id"]] = st
                    rot = info["props"].get(0x04)
                    if rot:
                        deg = (_signed(rot) / 65536.0) % 360
                        if deg:
                            rotations[info["id"]] = deg
                    if info["props"].get(0x180, 0) in (1, 2, 3) and info["props"].get(0x186):
                        fill_pxids.add(info["props"][0x186])  # pattern/texture/picture fill, not a picture
                    if info["pxid"]:
                        pxid_to_img[info["id"]] = info["pxid"]
                first = False
            elif rt == 0xF003 and depth < 50:
                walk_group(body, body + ln, local_ctx or ctx, depth + 1, leader if leader is not None else parent)
            p = body + ln
            k += 1

    walk(0, len(esc), 0, None)
    for sid, st in styles.items():
        if sid in doc.shapes:
            doc.shapes[sid].style = st
    for sid, deg in rotations.items():
        if sid in doc.shapes:
            doc.shapes[sid].rotation = deg
    doc.fill_pictures = {bse_list[px - 1] for px in fill_pxids if 0 < px <= len(bse_list) and bse_list[px - 1]}
    # attach pictures and positions to shapes
    for sid, pxid in pxid_to_img.items():
        if 0 < pxid <= len(bse_list) and bse_list[pxid - 1]:
            sh = doc.shapes.setdefault(sid, Shape(sid))
            sh.image = bse_list[pxid - 1]
            if sh.kind in ("shape",):
                sh.kind = "picture"
    return positions


# Escher shape properties used for fills and outlines
_STYLE_PROPS = {0x17F, 0x180, 0x181, 0x182, 0x1BF, 0x1C0, 0x1CB, 0x1FF, 0x142, 0x143, 0x04, 0x186}
# Escher shape types drawn as outlines/fills: rectangle, round rectangle, ellipse, line, text box
_GEOMS = {0: "path", 1: "rect", 2: "roundrect", 3: "ellipse", 20: "line", 202: "rect", 75: "rect", 12: "star",
          4: "diamond", 5: "triangle", 6: "rtriangle", 9: "hexagon", 56: "pentagon", 10: "octagon"}


def _msoarray(b):
    """An Escher IMsoArray: (count, element size, data)."""
    if not b or len(b) < 6:
        return 0, 0, b""
    n, cb = u16(b, 0), u16(b, 4)
    if cb == 0xFFF0:
        cb = 4
    return n, cb, b[6:]


def freeform_path(props):
    """Freeform shape outline as subpaths of (command, points) in 0..1 coordinates, or None."""
    n, cb, data = _msoarray(props.get(0x145))
    if not n or cb not in (4, 8) or len(data) < n * cb:
        return None
    pts = []
    for i in range(n):
        if cb == 4:
            pts.append(struct.unpack_from("<hh", data, i * 4))
        else:
            pts.append(struct.unpack_from("<ii", data, i * 8))
    w = props.get(0x142, 21600) or 21600
    h = props.get(0x143, 21600) or 21600
    pts = [(x / w, y / h) for x, y in pts]
    sn, scb, sdata = _msoarray(props.get(0x146))
    cmds = []
    k = 0
    if not sn:
        return [("M", [pts[0]])] + [("L", [q]) for q in pts[1:]] + [("Z", [])]
    for i in range(min(sn, len(sdata) // 2)):
        seg = u16(sdata, i * 2)
        kind, cnt = seg >> 13, seg & 0x1FFF
        if kind == 0:  # line to
            for _ in range(max(cnt, 1)):
                if k < len(pts):
                    cmds.append(("L" if cmds else "M", [pts[k]]))
                    k += 1
        elif kind == 1:  # curve to (3 points each)
            for _ in range(max(cnt, 1)):
                if k + 3 <= len(pts):
                    cmds.append(("C", pts[k:k + 3]))
                    k += 3
        elif kind == 2:  # move to
            if k < len(pts):
                cmds.append(("M", [pts[k]]))
                k += 1
        elif kind == 3:  # close
            cmds.append(("Z", []))
        elif kind == 4:  # end
            continue
        else:  # escapes: skip, they consume no points we use
            continue
    return cmds if len(cmds) > 1 else None



def escher_color(v, palette):
    """Escher color: 0x00BBGGRR, or 0x08xxxxxx = scheme palette index. None if unknown."""
    kind = (v >> 24) & 0xFF
    if kind == 0x08:
        i = v & 0xFFFFFF
        return palette[i] if 0 <= i < len(palette) else None
    if kind in (0x00, 0x02):
        return "#%02x%02x%02x" % (v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)
    return None


def _shape_style(info, palette):
    """Fill and outline of a plain shape or text box (None when it draws nothing)."""
    pr = info["props"]
    geom = _GEOMS.get(info["geom"])
    if not geom or not pr:
        return None
    st = {"geom": geom, "fill": None, "fill_opacity": 1.0, "line": None, "line_w_pt": 0,
          "flip_h": bool(info["flags"] & 0x40), "flip_v": bool(info["flags"] & 0x80), "path": None}
    if geom == "path":
        st["path"] = freeform_path(pr)
        if not st["path"]:
            return None
    fill_type = pr.get(0x180, 0)
    field = pr.get(0x1BF)
    if fill_type == 0 and 0x181 in pr and not (field is not None and (field & 0xF0) == 0) and geom != "line":
        st["fill"] = escher_color(pr[0x181], palette)
        if 0x182 in pr:
            st["fill_opacity"] = max(0.0, min(1.0, pr[0x182] / 65536))
    lf, gf = pr.get(0x1FF), pr.get(0x17F)
    use_line = (lf is not None and not ((lf & (1 << 19)) and not (lf & (1 << 3)))
                and (gf is None or not (gf & (1 << 12)) or (gf & (1 << 28))))
    if use_line and 0x1C0 in pr:
        st["line"] = escher_color(pr[0x1C0], palette)
        st["line_w_pt"] = round(pr.get(0x1CB, 9525) / 12700, 2)
    if not st["fill"] and not st["line"]:
        return None
    return st


def client_anchor(vals):
    """Publisher's shape box (EMU from the page center), or None. A side at exactly 0 (the page's
    center line) is left out of the record, so a missing value means 0, not "no box"."""
    keys = (0x2001, 0x2002, 0x2003, 0x2004)
    if not any(k in vals for k in keys):
        return None
    return tuple(_signed(vals.get(k, 0)) for k in keys)


def _signed(v):
    return v - (1 << 32) if v >= 1 << 31 else v


def _escher_values(b, start, end):
    out = {}
    p = start
    while p + 6 <= end and len(out) < 1000:
        k = u16(b, p)
        out[k] = u32(b, p + 2)
        p += 6
    return out


# ============================================================================ Publisher 2000 / 98 layout

def parse_contents_2k(c, doc, is97=False):
    trailer = u32(c, 0x16)
    if not trailer or trailer + 2 > len(c):
        doc.warnings.append("the page layout part is damaged; text is listed without page positions")
        return
    n = u16(c, trailer)
    pos = trailer + 2
    chunks = []
    for _ in range(min(n, 50000)):
        cid, parent, off = u16(c, pos + 2), u16(c, pos + 4), u32(c, pos + 6)
        pos += 10
        chunks.append((cid, parent, off, u16(c, off)))
    kids = {}
    for cid, parent, off, marker in chunks:
        kids.setdefault(parent, []).append((cid, off, marker))
    doc_chunk = [ch for ch in chunks if ch[3] == 0x15]
    if doc_chunk:
        off = doc_chunk[0][2]
        w, h = u32(c, off + 0x14), u32(c, off + 0x18)
        if w and h:
            doc.width, doc.height = w / EMU_PER_INCH, h / EMU_PER_INCH
    dummy = {0x116, 0x108, 0x10B, 0x10D, 0x119, 0x109}
    page_ids = [cid for cid, parent, off, m in chunks if m == 0x14 and cid not in dummy]
    img_data = [(cid, parent, off) for cid, parent, off, m in chunks if m == 0x21]
    img_index_by_parent = {}
    for cid, parent, off in img_data:
        size = u32(c, off + 4)
        data = c[off + 8:off + 8 + size]
        img = Image(len(doc.images) + 1, "wmf", data, "picture")
        doc.images.append(img)
        img_index_by_parent.setdefault(parent, img.index)
    shift = (25 * EMU_PER_INCH) if is97 else 0
    text_marker, text_off = (0x0000, 0x46) if is97 else (0x0008, 0x58)

    def add_shape(cid, off, marker, page, depth=0):
        if depth > 20:
            return
        sh = doc.shapes.setdefault(("2k", cid), Shape(cid))
        sh.page = page.seq
        xs, ys, xe, ye = (s32(c, off + 6 + 4 * i) - shift for i in range(4))
        sh.x, sh.y = xs / EMU_PER_INCH + doc.width / 2, ys / EMU_PER_INCH + doc.height / 2
        sh.w, sh.h = (xe - xs) / EMU_PER_INCH, (ye - ys) / EMU_PER_INCH
        if marker == 0x0F:
            sh.kind = "group"
            for kcid, koff, km in kids.get(cid, []):
                if km in (0x00, 0x04, 0x05, 0x06, 0x07, 0x08, 0x02, 0x0F):
                    add_shape(kcid, koff, km, page, depth + 1)
            return
        if marker == 0x02:
            sh.kind = "picture"
            sh.image = img_index_by_parent.get(cid)
        elif marker == text_marker:
            sh.kind = "text"
            sh.text_id = u16(c, off + text_off)
        page.shapes.append(sh)

    for n_, pid in enumerate(page_ids, 1):
        p = Page(pid, n_)
        for cid, off, marker in kids.get(pid, []):
            if marker in (0x00, 0x04, 0x05, 0x06, 0x07, 0x08, 0x02, 0x0F):
                add_shape(cid, off, marker, p)
        doc.pages.append(p)
    doc.layout = bool(doc.pages)


def parse_text_97(c, doc):
    """Publisher 97: text lives in Contents as single-byte characters; 0x0C ends a text box."""
    pos = u32(c, 0x12)
    start, end = u32(c, pos + 14), u32(c, pos + 18)
    if not (0 < start < end <= len(c)):
        doc.warnings.append("no text found in this Publisher 97 file")
        return
    raw_b = c[start:end]
    codec = "cp1252"
    for tag, cp in ((b" Cyr", "cp1251"), (b" CE", "cp1250"), (b" Greek", "cp1253"), (b" Tur", "cp1254"),
                    (b" Baltic", "cp1257")):
        if re.search(re.escape(tag) + rb"\x00", c):
            # use it only if the text looks like that script (mostly high-bit letters)
            hi = sum(1 for ch in raw_b if ch >= 0xC0)
            if hi > len(raw_b) * 0.2:
                codec = cp
                break
    raw = raw_b.decode(codec, "replace")
    boxes = raw.split("\x0c")
    for i, box in enumerate(boxes):
        if not box.strip("\r\n"):
            continue
        paras = [Paragraph([Span(p.replace("\x0b", "\n"))]) for p in box.replace("\r\n", "\r").split("\r")]
        while paras and not paras[-1].text:
            paras.pop()
        doc.stories[i] = Story(i, paras)
        doc.story_order.append(i)


# ============================================================================ metadata

def _filetime(v):
    if not v or v > 0x7FFFFFFFFFFFFFFF:
        return None
    try:
        return (datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=v // 10)).isoformat(
            timespec="seconds")
    except (OverflowError, ValueError):
        return None


def parse_summary(si, doc):
    if not si or len(si) < 48:
        return
    off = u32(si, 44)
    n = u32(si, off + 4)
    cp = 1252
    props = {}
    for i in range(min(n, 200)):
        pid, poff = u32(si, off + 8 + i * 8), u32(si, off + 12 + i * 8)
        props[pid] = off + poff
    if 1 in props:
        cp = u16(si, props[1] + 4) or 1252
    codec = "utf-16-le" if cp == 1200 else ("cp%d" % cp)
    names = {2: "title", 3: "subject", 4: "author", 5: "keywords", 6: "comments", 8: "last_saved_by",
             18: "application"}
    for pid, p in props.items():
        t = u32(si, p)
        if t == 0x1E and pid in names:
            ln = u32(si, p + 4)
            try:
                s = si[p + 8:p + 8 + ln].decode(codec, "replace").rstrip("\0").strip()
            except LookupError:
                s = si[p + 8:p + 8 + ln].decode("cp1252", "replace").rstrip("\0").strip()
            if s:
                doc.meta[names[pid]] = s
        elif t == 0x40 and pid in (12, 13, 11):
            v = struct.unpack_from("<Q", si, p + 4)[0] if p + 12 <= len(si) else 0
            iso = _filetime(v)
            if iso and not iso.startswith("1601"):
                doc.meta[{12: "created", 13: "last_saved", 11: "last_printed"}[pid]] = iso
        elif t == 0x47 and pid == 17:
            size = u32(si, p + 4)
            fmt_tag = s32(si, p + 8)
            body = si[p + 12:p + 8 + size]
            if fmt_tag == -1 and len(body) > 4:
                cf = u32(body, 0)
                if cf == 3:   # CF_METAFILEPICT: 8-byte header then a WMF
                    doc.thumbnail = ("wmf", body[12:])
                elif cf == 14:
                    doc.thumbnail = ("emf", body[4:])
                elif cf == 8:
                    doc.thumbnail = ("bmp", dib_to_bmp(body[4:]))


# ============================================================================ image helpers

def image_size(ext, data):
    try:
        if ext == "png" and data[:4] == b"\x89PNG":
            return struct.unpack(">II", data[16:24])
        if ext == "gif":
            return struct.unpack("<HH", data[6:10])
        if ext == "bmp" and data[:2] == b"BM":
            w, h = struct.unpack("<ii", data[18:26])
            return abs(w), abs(h)
        if ext == "jpg":
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                m = data[i + 1]
                if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return w, h
                ln = struct.unpack(">H", data[i + 2:i + 4])[0]
                i += 2 + ln
        if ext == "emf" and len(data) > 24:
            l, t, r, b = struct.unpack_from("<iiii", data, 8)
            return max(r - l, 1), max(b - t, 1)
        if ext == "wmf" and data[:4] == b"\xd7\xcd\xc6\x9a":
            l, t, r, b = struct.unpack_from("<hhhh", data, 6)
            return max(abs(r - l), 1), max(abs(b - t), 1)
    except struct.error:
        pass
    return None, None


# ============================================================================ main entry

VERSION_NAMES = {0x2C: "Publisher 2002 or later", 0x22: "Publisher 2000 or 98"}


def load(data, name=""):
    """Parse .pub bytes into a Document. Raises PubError when it can't be read at all."""
    ole = Ole(data)
    doc = Document()
    contents = ole.read("Contents")
    quill = ole.read("Quill/QuillSub/CONTENTS")
    comp = ole.read("\x01CompObj") or b""
    m = re.search(rb"Microsoft Publisher ([0-9.]+)", comp)
    if contents is None and quill is None:
        if ole.find("WordDocument") is not None:
            raise PubError("it is a Word document with a .pub name; open it in Word or rename it to .doc")
        if ole.find("Workbook") is not None or ole.find("Book") is not None:
            raise PubError("it is an Excel workbook with a .pub name")
        if ole.find("PowerPoint Document") is not None:
            raise PubError("it is a PowerPoint file with a .pub name")
        if m or any(ole.find(n) is not None for n in ("Contents", "Quill", "Escher", "Envelope")) \
                or len(data) % 512:
            raise PubError("the Publisher file is cut short or damaged: its text and page parts are missing "
                           "(try another copy of the file)")
        raise PubError("it is an Office-style file but has no Publisher parts (not a Publisher file, or badly damaged)")
    magic = contents[:4] if contents else b""
    vb = magic[2] if len(magic) >= 4 and magic[:2] == b"\xe8\xac" else None
    if quill is None:
        doc.version = "Publisher 97" if vb == 0x22 else ("Microsoft Publisher " + m.group(1).decode()
                                                           if m else "an older Publisher")
    else:
        doc.version = VERSION_NAMES.get(vb, "Publisher (unknown version)")
        if vb == 0x22 and ole.find("Escher") is not None and not ole.read("Escher/EscherStm"):
            doc.version = "Publisher 2000 or 98"
    parse_summary(ole.read("\x05SummaryInformation"), doc)
    if quill is not None:
        try:
            parse_quill(quill, doc)
        except (struct.error, IndexError, ValueError) as e:
            doc.warnings.append("part of the text couldn't be read (%s)" % e.__class__.__name__)
    elif contents is not None and vb == 0x22:
        try:
            parse_text_97(contents, doc)
        except (struct.error, IndexError, ValueError):
            doc.warnings.append("the text of this Publisher 97 file couldn't be read")
    else:
        doc.warnings.append("this is %s, older than Publisher 97; only pictures (if any) can be recovered. "
                            "LibreOffice may open it" % doc.version)
    if contents is not None:
        try:
            if vb == 0x2C:
                parse_contents_2k2(contents, doc)
                positions = parse_escher(ole.read("Escher/EscherStm") or b"",
                                         ole.read("Escher/EscherDelayStm") or b"", doc)
                for sid, (xs, ys, xe, ye) in positions.items():
                    sh = doc.shapes.get(sid)
                    if sh is None:
                        continue
                    sh.x = xs / EMU_PER_INCH + doc.width / 2
                    sh.y = ys / EMU_PER_INCH + doc.height / 2
                    sh.w = (xe - xs) / EMU_PER_INCH
                    sh.h = (ye - ys) / EMU_PER_INCH
                    r = sh.rotation % 180
                    if 45 <= r < 135:  # the anchor of a quarter-turned shape holds its turned bounding box
                        cx, cy = sh.x + sh.w / 2, sh.y + sh.h / 2
                        sh.w, sh.h = sh.h, sh.w
                        sh.x, sh.y = cx - sh.w / 2, cy - sh.h / 2
                _attach_group_children(doc)
                # positions in document order help reading order
                for i, sid in enumerate(positions):
                    if sid in doc.shapes:
                        doc.shapes[sid].order = i
            elif vb == 0x22:
                parse_contents_2k(contents, doc, is97=quill is None)
        except (struct.error, IndexError, ValueError, ZeroDivisionError, OverflowError) as e:
            doc.warnings.append("the page layout couldn't be fully read (%s); text is still complete"
                                % e.__class__.__name__)
    _resolve_text_colors(doc)
    _tidy_pages(doc)
    _drop_fill_pictures(doc)
    # pictures that no page uses
    used = {s.image for p in doc.pages for s in p.shapes if s.image}
    used |= {s.image for m_ in doc.masters.values() for s in m_.shapes if s.image}
    for img in doc.images:
        img.used = img.index in used
    if doc.pages:
        for p in list(doc.pages) + list(doc.masters.values()):
            p.shapes.sort(key=lambda s: (s.order, s.seq if isinstance(s.seq, int) else 0))
    return doc


def _drop_fill_pictures(doc):
    """Tiny pattern and texture tiles used as shape fills aren't pictures; renumber the rest."""
    used = {s.image for s in doc.shapes.values() if s.image}
    drop = {i for i in doc.fill_pictures if i not in used}
    if not drop:
        return
    keep = [img for img in doc.images if img.index not in drop]
    remap = {}
    for n, img in enumerate(keep, 1):
        remap[img.index] = n
        img.index = n
    doc.images = keep
    for s in doc.shapes.values():
        if s.image:
            s.image = remap.get(s.image)


def _attach_group_children(doc):
    """Shapes inside a group aren't in the page's shape list; put them on the group's page."""
    where = {}
    for p in list(doc.pages) + list(doc.masters.values()):
        for sh in p.shapes:
            where[sh.seq] = p
    for _ in range(3):  # nested groups
        for child, parent in doc.group_parent.items():
            if child in where or parent not in where:
                continue
            p = where[parent]
            sh = doc.shapes.setdefault(child, Shape(child))
            sh.page = p.seq
            sh.on_master = p.is_master
            sh.group = parent
            p.shapes.append(sh)
            where[child] = p


def _tidy_pages(doc):
    """Drop helper pages Publisher keeps (empty pages after the last real one, zero-size junk)."""
    def real(sh):
        return (sh.w or 0) > 0.01 or (sh.h or 0) > 0.01 or (sh.text_id in doc.stories and doc.stories[sh.text_id].text.strip())

    for p in doc.pages:
        off = [sh for sh in p.shapes if sh.x is not None and (sh.x + (sh.w or 0) < -1 or sh.x > doc.width + 1
                                                               or sh.y + (sh.h or 0) < -1 or sh.y > doc.height + 1)]
        for sh in off:  # far outside the page: Publisher's scratch area, or bad coordinates
            sh.kind = sh.kind if sh.text_id is None else "text"
            sh.x = sh.y = None
    keep = [p for p in doc.pages if any(real(sh) for sh in p.shapes)]
    if keep:
        first, last = doc.pages.index(keep[0]), doc.pages.index(keep[-1])
        doc.pages = [p for i, p in enumerate(doc.pages) if first <= i <= last and (p in keep or True)]
    else:
        doc.pages = []
    for n, p in enumerate(doc.pages, 1):
        p.number = n
    doc.layout = bool(doc.pages)


def reading_order(shapes):
    """Text and picture shapes in reading order: an XY-cut that splits the page into bands, then
    columns, then bands again, so multi-column newsletters read column by column. Shapes without
    a position go last, in file order."""
    items = [s for s in shapes if s.x is not None and (s.text_id is not None or s.image)]
    rest = [s for s in shapes if s.x is None and (s.text_id is not None or s.image)]

    def cut(group, horizontal, depth=0):
        if len(group) <= 1 or depth > 40:
            return list(group)
        lo = (lambda s: s.y) if horizontal else (lambda s: s.x)
        hi = (lambda s: s.y + max(s.h or 0, 0)) if horizontal else (lambda s: s.x + max(s.w or 0, 0))
        g = sorted(group, key=lo)
        parts, cur, reach = [], [g[0]], hi(g[0])
        for s in g[1:]:
            if lo(s) >= reach - 0.03:
                parts.append(cur)
                cur, reach = [s], hi(s)
            else:
                cur.append(s)
                reach = max(reach, hi(s))
        parts.append(cur)
        if len(parts) == 1:
            if depth and parts[0] is not None:
                other = cut_once(group, not horizontal)
                if len(other) > 1:
                    return [x for part in other for x in cut(part, horizontal, depth + 1)]
            return sorted(group, key=lambda s: (round(s.y, 1), s.x))
        return [x for part in parts for x in cut(part, not horizontal, depth + 1)]

    def cut_once(group, horizontal):
        lo = (lambda s: s.y) if horizontal else (lambda s: s.x)
        hi = (lambda s: s.y + max(s.h or 0, 0)) if horizontal else (lambda s: s.x + max(s.w or 0, 0))
        g = sorted(group, key=lo)
        parts, cur, reach = [], [g[0]], hi(g[0])
        for s in g[1:]:
            if lo(s) >= reach - 0.03:
                parts.append(cur)
                cur, reach = [s], hi(s)
            else:
                cur.append(s)
                reach = max(reach, hi(s))
        parts.append(cur)
        return parts

    first = cut_once(items, True) if items else []
    if len(first) > 1:
        ordered = [x for part in first for x in cut(part, False, 1)]
    elif items:
        cols = cut_once(items, False)
        ordered = [x for part in cols for x in cut(part, True, 1)] if len(cols) > 1 else \
            sorted(items, key=lambda s: (round(s.y, 1), s.x))
    else:
        ordered = []
    return ordered + rest
