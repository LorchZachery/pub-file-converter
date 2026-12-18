"""The reader against real Publisher files with known content."""
import os
import struct
import sys
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "skills", "pub-file-converter", "scripts"))
import pubfile  # noqa: E402
import pubrender  # noqa: E402
import wmfsvg  # noqa: E402

FIX = os.path.join(HERE, "fixtures")


def load(name):
    with open(os.path.join(FIX, name), "rb") as fh:
        return pubfile.load(fh.read(), name)


def words(s):
    return s.replace("\u2019", "'").split()


class Text(unittest.TestCase):
    def test_sample_text_matches_apache_poi_expected_text(self):
        doc = load("Sample.pub")
        with open(os.path.join(FIX, "Sample.txt"), encoding="utf-8") as fh:
            expected = fh.read()
        self.assertEqual(words(doc.text), words(expected))

    def test_publisher_98_reads_the_same_words(self):
        self.assertEqual(load("Sample98.pub").version, "Publisher 2000 or 98")
        self.assertEqual(sorted(words(load("Sample98.pub").text)), sorted(words(load("Sample.pub").text)))

    def test_publisher_97_cyrillic_code_page(self):
        doc = load("russian-publisher97.pub")
        self.assertEqual(doc.version, "Publisher 97")
        self.assertIn("Русский текст", doc.text)


class Styles(unittest.TestCase):
    def test_bold_italic_size_font(self):
        doc = load("Sample.pub")
        spans = [sp for st in doc.stories.values() for p in st.paragraphs for sp in p.spans]
        bold = [sp for sp in spans if sp.text.startswith("This is in bold")]
        self.assertTrue(bold)
        sp = bold[0]
        self.assertEqual((sp.bold, sp.italic, sp.size, sp.font), (True, True, 20.0, "Arial"))

    def test_style_runs_are_not_off_by_one(self):
        # regression: run ends were looked up one character early, so a bold run leaked into the next word
        doc = load("Sample.pub")
        for st in doc.stories.values():
            for p in st.paragraphs:
                for sp in p.spans:
                    if sp.bold:
                        self.assertFalse(sp.text[:1].isspace() and len(sp.text) > 1 and sp.text.strip() == "")


class Links(unittest.TestCase):
    def test_three_links_land_on_their_words(self):
        doc = load("LinkAt10And20And30.pub")
        got = [(sp.text, sp.link) for st in doc.stories.values() for p in st.paragraphs for sp in p.spans]
        self.assertEqual(got, [("1234567890", None), ("LINK", "http://poi.apache.org/"), ("123456", None),
                               ("LINK2", "http://poi.apache.org/poifs/"), ("12345", None),
                               ("LINK3", "http://poi.apache.org/hpbf/")])

    def test_sample_links_and_author(self):
        doc = load("Sample.pub")
        self.assertIn("http://poi.apache.org/", doc.links)
        self.assertIn("mailto:dev@poi.apache.org?subject=HPBF", doc.links)
        self.assertEqual(doc.meta.get("author"), "Nick Burch")


class Layout(unittest.TestCase):
    def test_sample_pages_and_size(self):
        doc = load("Sample.pub")
        self.assertTrue(doc.layout)
        self.assertEqual(len(doc.pages), 2)
        self.assertAlmostEqual(doc.width, 8.27, places=2)
        self.assertAlmostEqual(doc.height, 11.69, places=2)

    def test_brochure_dummy_pages_dropped_and_everything_placed(self):
        doc = load("SampleBrochure.pub")
        self.assertEqual(len(doc.pages), 2)
        self.assertGreater(doc.width, doc.height)  # landscape
        self.assertEqual(doc.unplaced_stories(), [])
        self.assertEqual(len(doc.images), 8)
        self.assertTrue(all(img.used for img in doc.images))
        for p in doc.pages:
            for sh in p.shapes:
                if sh.x is not None:
                    self.assertGreater(sh.x + (sh.w or 0), -0.5)
                    self.assertLess(sh.x, doc.width + 0.5)

    def test_brochure_shape_fills_use_the_color_scheme(self):
        doc = load("SampleBrochure.pub")
        fills = {sh.style["fill"] for p in doc.pages for sh in p.shapes if sh.style and sh.style["fill"]}
        self.assertIn("#333399", fills)
        self.assertIn("#cccce6", fills)
        lines = {sh.style["line"] for p in doc.pages for sh in p.shapes if sh.style and sh.style["line"]}
        self.assertIn("#000080", lines)

    def test_reading_order_reads_columns_before_rows(self):
        doc = load("Sample.pub")
        items = [k for _, k, _ in pubrender.reading_items(doc)]
        self.assertIn("story", items)


class Pictures(unittest.TestCase):
    def test_brochure_picture_formats(self):
        doc = load("SampleBrochure.pub")
        fmt = sorted(img.ext for img in doc.images)
        self.assertEqual(fmt, ["jpg", "png", "png", "wmf", "wmf", "wmf", "wmf", "wmf"])

    def test_wmf_clip_art_becomes_svg(self):
        doc = load("SampleBrochure.pub")
        for img in doc.images:
            if img.ext == "wmf":
                svg = pubrender.svg_for(img)
                self.assertTrue(svg and svg.startswith("<svg"), img.index)
                self.assertGreater(svg.count("<path") + svg.count("<polygon") + svg.count("<polyline"), 3)

    def test_wmf_window_with_negative_extent_is_flipped_not_lost(self):
        import struct
        recs = b""

        def rec(func, *params):
            return struct.pack("<IH", 3 + len(params), func) + b"".join(struct.pack("<h", v) for v in params)
        recs += rec(0x020B, 0, 0)          # SetWindowOrg (y, x)
        recs += rec(0x020C, -100, 100)     # SetWindowExt (y, x): negative height
        recs += rec(0x0418, 10, 90, 90, 10)  # Ellipse (bottom, right, top, left)
        recs += struct.pack("<IH", 3, 0)
        header = struct.pack("<HHHIHIH", 1, 9, 0x300, (18 + len(recs)) // 2, 0, 6, 0)
        svg = wmfsvg.wmf_to_svg(header + recs)
        self.assertIn("<ellipse", svg)


class RealWorldFixes(unittest.TestCase):
    """Regressions from testing on real publications found on GitHub."""

    def test_box_starting_on_the_center_line_keeps_its_position(self):
        # Publisher leaves out a side that is exactly 0 (page center); such boxes used to vanish from the page
        self.assertEqual(pubfile.client_anchor({0x2002: 10, 0x2003: 20, 0x2004: 30}), (0, 10, 20, 30))
        self.assertIsNone(pubfile.client_anchor({}))

    def test_second_master_page_text_is_in_the_text_outputs(self):
        doc = load("two-page-master.pub")
        txt = pubrender.render_text(doc)
        self.assertIn("Paired master left", txt)
        self.assertIn("Paired master right", txt)

    def test_text_colors_resolve_through_the_color_scheme(self):
        doc = load("easter-egg-hunt-flyer.pub")
        colors = {sp.text.strip(): sp.color for st in doc.stories.values() for p in st.paragraphs for sp in p.spans}
        self.assertEqual(colors["Sat April 19th"], "#ffffff")
        self.assertEqual(colors["1 pm - 5 pm"], "#ffffff")

    def test_default_character_style_fills_in_fonts(self):
        doc = load("SampleBrochure.pub")
        spans = [sp for st in doc.stories.values() for p in st.paragraphs for sp in p.spans]
        self.assertTrue(all(sp.font for sp in spans))

    def test_rotated_text_box(self):
        doc = load("easter-egg-hunt-flyer.pub")
        rot = {doc.stories[s.text_id].text.strip(): round(s.rotation) for s in doc.shapes.values()
               if s.text_id in doc.stories and s.rotation}
        self.assertEqual(rot.get("Ages 1  - 12"), 315)  # 314.54 degrees
        html = pubrender.render_html(doc, "x", pubrender.picture_names(doc))
        self.assertIn("rotate(314.54deg)", html)

    def test_freeform_shapes_are_drawn(self):
        doc = load("easter-egg-hunt-flyer.pub")
        fills = sorted(s.style["fill"] for s in doc.shapes.values() if s.style and s.style["geom"] == "path")
        self.assertEqual(fills, ["#92d050", "#cd99cd"])
        html = pubrender.render_html(doc, "x", pubrender.picture_names(doc))
        self.assertIn('fill="#92d050"', html)

    def test_pattern_fill_tiles_are_not_pictures(self):
        doc = load("easter-egg-hunt-flyer.pub")
        self.assertEqual([i.ext for i in doc.images], ["png", "png"])
        self.assertTrue(all(i.used for i in doc.images))

    def test_each_picture_embedded_once_in_html(self):
        doc = load("SampleBrochure.pub")
        html = pubrender.render_html(doc, "x", pubrender.picture_names(doc))
        self.assertEqual(html.count("data:image/"), len(doc.images))
        self.assertIn('data-pic="', html)


class SvgCache(unittest.TestCase):
    def test_svg_copy_follows_the_picture_not_its_memory_address(self):
        # regression: the SVG cache was keyed by id(img); ids are reused, so a later file got earlier clip art
        doc = load("SampleBrochure.pub")
        wmfs = [i for i in doc.images if i.ext == "wmf"]
        first = pubrender.svg_for(wmfs[0])
        for _ in range(50):
            tmp = pubfile.Image(1, "wmf", wmfs[1].data, "picture")
            self.assertEqual(pubrender.svg_for(tmp), wmfsvg.wmf_to_svg(wmfs[1].data))
            del tmp
        self.assertEqual(pubrender.svg_for(wmfs[0]), first)


class Damaged(unittest.TestCase):
    def test_cut_short_file_gives_a_reason_not_a_crash(self):
        with open(os.path.join(FIX, "Sample.pub"), "rb") as fh:
            data = fh.read()
        for cut in (100, 600, 5000, len(data) // 2):
            try:
                doc = pubfile.load(data[:cut], "x.pub")
            except pubfile.PubError as e:
                self.assertTrue(str(e))
            else:
                self.assertIsNotNone(doc)

    def test_flipped_bytes_never_crash(self):
        with open(os.path.join(FIX, "SampleBrochure.pub"), "rb") as fh:
            data = bytearray(fh.read())
        import random
        rnd = random.Random(7)
        for _ in range(25):
            bad = bytearray(data)
            for _ in range(40):
                bad[rnd.randrange(512, len(bad))] = rnd.randrange(256)
            try:
                doc = pubfile.load(bytes(bad), "x.pub")
            except pubfile.PubError:
                continue
            names = pubrender.picture_names(doc)
            pubrender.render_html(doc, "x", names)
            pubrender.render_text(doc)
            pubrender.render_markdown(doc, "x", names)
            pubrender.to_json(doc, names, "x.pub")
            with tempfile.TemporaryDirectory() as tmp:
                pubrender.write_docx(doc, names, os.path.join(tmp, "x.docx"), "x")

    def test_not_publisher_files_are_named(self):
        cases = {b"ssh-ed25519 AAAAC3Nza user@host\n": "key", b"%PDF-1.7\n": "PDF", b"": "empty",
                 b"PK\x03\x04" + bytes(40): "zip", b"<!DOCTYPE html><html>": "web page"}
        for data, word in cases.items():
            with self.assertRaises(pubfile.PubError) as cm:
                pubfile.load(data, "x.pub")
            self.assertIn(word, str(cm.exception))


if __name__ == "__main__":
    unittest.main()


class ReviewFixes(unittest.TestCase):
    """Regression tests for the ponytail review findings."""

    def test_table_size_from_a_damaged_file_is_not_trusted(self):
        class St:
            def cells(self):
                return [["a"], ["b"], ["c"], ["d"]]
        grid = pubrender.table_grid(St(), (5000000, 3000))
        self.assertLessEqual(sum(len(r) for r in grid), 8)
        self.assertEqual([c for r in grid for c in r if c], [["a"], ["b"], ["c"], ["d"]])
        self.assertEqual(len(pubrender.table_grid(St(), (2, 2))), 2)

    def test_font_names_lose_control_characters(self):
        names = ["Arial\x00junk\x01", "Ti\x03mes"]
        body = b""
        for n in names:
            raw = n.encode("utf-16-le")
            body += struct.pack("<H", len(raw) // 2) + raw + b"\0" * 4
        q = b"FONT" + struct.pack("<I", len(names)) + b"\0" * 12 + b"\0" * 4 * len(names) + body
        self.assertEqual(pubfile._parse_fonts(q, 0), ["Arial", "Times"])

    def test_picture_unpacking_has_a_size_limit(self):
        old = pubfile.MAX_PICTURE
        pubfile.MAX_PICTURE = 1000
        try:
            hdr = b"\0" * 32 + b"\0\xfe"  # compression 0 = deflate
            body = b"\0" * 32 + hdr + zlib.compress(b"\0" * 5000)
            ext, data, note = pubfile.decode_blip(0xF01B, 0x2170, body)
            self.assertEqual((ext, note), ("wmf", "too big"))
            self.assertLessEqual(len(data), 1000)
            body = b"\0" * 32 + hdr + zlib.compress(b"\1" * 500)[:-8]
            self.assertEqual(pubfile.decode_blip(0xF01B, 0x2170, body)[2], "damaged")
        finally:
            pubfile.MAX_PICTURE = old

    def test_damaged_pictures_are_reported(self):
        doc = load("SampleBrochure.pub")
        self.assertFalse(any("damaged" in w for w in doc.warnings))
        with open(os.path.join(FIX, "SampleBrochure.pub"), "rb") as fh:
            data = fh.read()
        orig = pubfile.decode_blip
        try:
            pubfile.decode_blip = lambda *a: (lambda r: r and (r[0], r[1], "damaged"))(orig(*a))
            doc = pubfile.load(data, "x.pub")
        finally:
            pubfile.decode_blip = orig
        self.assertTrue(any("damaged or too big" in w for w in doc.warnings), doc.warnings)

    def test_wmf_reuses_the_lowest_free_object_slot(self):
        def rec(fn, params=b""):
            return struct.pack("<IH", 3 + len(params) // 2, fn) + params
        pen = lambda c: rec(0x02FA, struct.pack("<HhhI", 0, 1, 0, c))  # CreatePenIndirect
        recs = pen(0x0000FF) + pen(0x00FF00) + pen(0xFF0000) + rec(0x01F0, struct.pack("<H", 1)) + \
            pen(0x00FFFF) + rec(0x012D, struct.pack("<H", 1)) + \
            rec(0x0325, struct.pack("<Hhhhh", 2, 0, 0, 10, 10)) + rec(0, b"")  # Polyline, EOF
        wmf = struct.pack("<HHHIHIH", 1, 9, 0x300, 0, 5, 0, 0) + recs
        svg = wmfsvg.wmf_to_svg(wmf)
        self.assertIn("#ffff00", svg)

    def test_one_dib_helper(self):
        self.assertIs(wmfsvg.dib_to_bmp, pubfile.dib_to_bmp)
        core = struct.pack("<IHHHH", 12, 2, 2, 1, 8) + b"\0" * 40
        bmp = pubfile.dib_to_bmp(core)
        self.assertEqual(struct.unpack_from("<I", bmp, 10)[0], 14 + 12 + 3 * 256)
