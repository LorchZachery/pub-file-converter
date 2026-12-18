"""info.py and convert.py end to end, on real Publisher files."""
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from xml.dom import minidom

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "skills", "pub-file-converter", "scripts")
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, SCRIPTS)
import pubkit  # noqa: E402


def run(script, *args, env=None):
    e = dict(os.environ)
    e.update(env or {})
    p = subprocess.run([sys.executable, os.path.join(SCRIPTS, script)] + list(args), capture_output=True,
                       text=True, env=e, timeout=600)
    return p.returncode, p.stdout, p.stderr


def fx(name):
    return os.path.join(FIX, name)


NO_TOOLS = {"PUB_CONVERTER_BROWSER": "/nonexistent/browser", "PUB_CONVERTER_SOFFICE": "/nonexistent/soffice"}


class Info(unittest.TestCase):
    def test_markdown_summary(self):
        code, out, err = run("info.py", fx("SampleBrochure.pub"))
        self.assertEqual(code, 0, err)
        self.assertIn("Publisher 2002 or later", out)
        self.assertIn("Pages: 2 (11.69 x 8.27 in, landscape)", out)
        self.assertIn("5 WMF", out)

    def test_json_and_text(self):
        code, out, _ = run("info.py", fx("Sample.pub"), "--json", "--text")
        self.assertEqual(code, 0)
        f = json.loads(out)["files"][0]
        self.assertEqual(f["pages"], 2)
        self.assertEqual(f["fonts"][0], "Times New Roman")  # the default font counts as used
        self.assertIn("=== Page 1 ===", f["text"])

    def test_partial_and_failed_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = os.path.join(tmp, "id_ed25519.pub")
            with open(key, "w") as fh:
                fh.write("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5 someone@laptop\n")
            code, out, _ = run("info.py", fx("Sample.pub"), key)
            self.assertEqual(code, 3)
            self.assertIn("public key", out)
            code, _, _ = run("info.py", key)
            self.assertEqual(code, 1)
        code, _, err = run("info.py", "/no/such/file.pub")
        self.assertEqual(code, 1)
        self.assertIn("doesn't exist", err)

    def test_zip_and_folder_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            z = os.path.join(tmp, "old.zip")
            with zipfile.ZipFile(z, "w") as zf:
                zf.write(fx("Sample.pub"), "flyers/Sample.pub")
                zf.writestr("__MACOSX/flyers/._Sample.pub", b"junk")
            sub = os.path.join(tmp, "folder", "inner")
            os.makedirs(sub)
            with open(fx("Sample98.pub"), "rb") as a, open(os.path.join(sub, "Old.PUB"), "wb") as b:
                b.write(a.read())
            code, out, err = run("info.py", z, os.path.join(tmp, "folder"), "--json")
            self.assertEqual(code, 0, err)
            names = [f["file"] for f in json.loads(out)["files"]]
            self.assertEqual(len(names), 2, names)


class Convert(unittest.TestCase):
    def test_default_outputs_with_builtin_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            code, md, err = run("convert.py", fx("SampleBrochure.pub"), "-o", out, env=NO_TOOLS)
            self.assertEqual(code, 0, err)
            d = os.path.join(out, "SampleBrochure")
            for ext in ("pdf", "docx", "html", "txt"):
                self.assertTrue(os.path.getsize(os.path.join(d, "SampleBrochure." + ext)) > 100, ext)
            imgs = sorted(os.listdir(os.path.join(d, "images")))
            self.assertEqual(len([i for i in imgs if i.endswith(".svg")]), 5)
            self.assertIn("page-01-picture-1.wmf", imgs)
            with open(os.path.join(d, "SampleBrochure.pdf"), "rb") as fh:
                self.assertTrue(fh.read(5) == b"%PDF-")
            self.assertIn("builtin", md)
            self.assertIn("text only", md)
            with open(os.path.join(out, "conversion-report.csv"), encoding="utf-8-sig") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(rows[0]["status"], "converted")
            self.assertEqual(rows[0]["pdf_engine"], "builtin")

    def test_docx_is_valid_and_has_pictures_links_and_page_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = run("convert.py", fx("Sample.pub"), fx("SampleBrochure.pub"), "-o", tmp, "--to", "docx")
            self.assertEqual(code, 0, err)
            with zipfile.ZipFile(os.path.join(tmp, "SampleBrochure", "SampleBrochure.docx")) as z:
                for n in z.namelist():
                    if n.endswith(".xml") or n.endswith(".rels"):
                        minidom.parseString(z.read(n))
                doc = z.read("word/document.xml").decode()
                media = [n for n in z.namelist() if n.startswith("word/media/")]
            self.assertEqual(len(media), 8)  # each picture stored once
            self.assertIn('w:orient="landscape"', doc)
            self.assertIn("Lisa Baker", doc)
            with zipfile.ZipFile(os.path.join(tmp, "Sample", "Sample.docx")) as z:
                rels = z.read("word/_rels/document.xml.rels").decode()
            self.assertIn("http://poi.apache.org/", rels)
            self.assertNotIn("C:\\Documents", rels)  # local file paths are not turned into links

    def test_html_is_self_contained_and_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            run("convert.py", fx("SampleBrochure.pub"), "-o", tmp, "--to", "html")
            with open(os.path.join(tmp, "SampleBrochure", "SampleBrochure.html"), encoding="utf-8") as fh:
                h = fh.read()
            self.assertIn("default-src 'none'", h)
            self.assertNotRegex(h, r'(src|href)="https?://')
            self.assertIn("Page view", h)
            self.assertIn("Reading view", h)
            self.assertIn('fill="#333399"', h)  # scheme-colored box drawn

    def test_pictures_belong_to_their_own_file_in_one_run(self):
        # regression: a cache keyed by id() handed one file's clip art to the next file
        with tempfile.TemporaryDirectory() as tmp:
            code, _, err = run("convert.py", fx("SampleBrochure.pub"), fx("Sample.pub"), fx("SampleBrochure.pub"),
                               "-o", tmp, "--to", "html")
            self.assertEqual(code, 0, err)
            pages = []
            for stem in ("SampleBrochure", "SampleBrochure (2)"):
                with open(os.path.join(tmp, stem, "SampleBrochure.html" if stem == "SampleBrochure"
                                       else "SampleBrochure (2).html"), encoding="utf-8") as fh:
                    pages.append(fh.read())
            self.assertEqual(pages[0].replace("SampleBrochure (2)", "SampleBrochure"),
                             pages[1].replace("SampleBrochure (2)", "SampleBrochure"))

    def test_refuses_to_overwrite_then_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run("convert.py", fx("Sample.pub"), "-o", tmp, "--to", "txt")[0], 0)
            code, _, err = run("convert.py", fx("Sample.pub"), "-o", tmp, "--to", "txt")
            self.assertEqual(code, 1)
            self.assertIn("--overwrite", err)
            mine = os.path.join(tmp, "Sample", "my notes.txt")
            with open(mine, "w") as fh:
                fh.write("keep me")
            code, _, err = run("convert.py", fx("Sample.pub"), "-o", tmp, "--to", "txt", "--overwrite")
            self.assertEqual(code, 1)
            self.assertIn("won't delete", err)
            self.assertTrue(os.path.exists(mine))
            os.remove(mine)
            self.assertEqual(run("convert.py", fx("Sample.pub"), "-o", tmp, "--to", "txt", "--overwrite")[0], 0)
            self.assertTrue(os.path.exists(os.path.join(tmp, "Sample", "Sample.txt")))

    def test_overwrite_never_touches_a_folder_it_did_not_make(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "Sample"))
            mine = os.path.join(tmp, "Sample", "taxes.xlsx")
            with open(mine, "w") as fh:
                fh.write("keep me")
            code, _, err = run("convert.py", fx("Sample.pub"), "-o", tmp, "--overwrite")
            self.assertEqual(code, 1)
            self.assertTrue(os.path.exists(mine))

    def test_images_only_on_a_file_without_pictures(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = run("convert.py", fx("Sample.pub"), "-o", tmp, "--to", "images", "--json")
            self.assertEqual(code, 0, err)
            row = json.loads(out)["files"][0]
            self.assertEqual(row["status"], "no pictures")
            self.assertIn("no pictures in this file", row["notes"])

    def test_builtin_pdf_names_this_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run("convert.py", fx("Sample.pub"), "-o", tmp, "--to", "pdf",
                                 "--pdf-engine", "builtin")[0], 0)
            with open(os.path.join(tmp, "Sample", "Sample.pdf"), "rb") as fh:
                pdf = fh.read()
            self.assertIn(b"pub-file-converter", pdf)
            self.assertNotIn(b"msg-file-viewer", pdf)

    def test_bad_format_is_a_usage_error(self):
        code, _, err = run("convert.py", fx("Sample.pub"), "-o", "x", "--to", "pptx")
        self.assertEqual(code, 2)
        self.assertIn("unknown format", err)

    def test_text_md_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run("convert.py", fx("Sample.pub"), "-o", tmp, "--to", "txt,md,json", "--json")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["files"][0]["written"], "txt, md, json")
            d = os.path.join(tmp, "Sample")
            with open(os.path.join(d, "Sample.txt"), encoding="utf-8") as fh:
                txt = fh.read()
            self.assertTrue(txt.startswith("=== Page 1 ==="))
            self.assertNotIn("#This is a link", txt)
            with open(os.path.join(d, "Sample.md"), encoding="utf-8") as fh:
                self.assertIn("](http://poi.apache.org/)", fh.read())
            with open(os.path.join(d, "Sample.json"), encoding="utf-8") as fh:
                j = json.load(fh)
            self.assertEqual(len(j["pages"]), 2)
            self.assertTrue(all("box_in" in it for p in j["pages"] for it in p["items"]))

    def test_report_keeps_earlier_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            run("convert.py", fx("Sample.pub"), "-o", tmp, "--to", "txt")
            run("convert.py", fx("Sample98.pub"), "-o", tmp, "--to", "txt")
            with open(os.path.join(tmp, "conversion-report.csv"), encoding="utf-8-sig") as fh:
                files = [r["file"] for r in csv.DictReader(fh)]
            self.assertEqual(files, ["Sample.pub", "Sample98.pub"])

    def test_cut_short_publisher_file_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            cut = os.path.join(tmp, "cut.pub")
            with open(fx("easter-egg-hunt-flyer.pub"), "rb") as a, open(cut, "wb") as b:
                b.write(a.read()[:40000])
            code, out, _ = run("info.py", cut)
            self.assertEqual(code, 1)
            self.assertIn("cut short", out)

    def test_report_neutralizes_formula_like_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "=cmd.pub")
            with open(fx("Sample.pub"), "rb") as a, open(src, "wb") as b:
                b.write(a.read())
            run("convert.py", src, "-o", os.path.join(tmp, "o"), "--to", "txt")
            with open(os.path.join(tmp, "o", "conversion-report.csv"), encoding="utf-8-sig") as fh:
                self.assertIn("'=cmd.pub", fh.read())


@unittest.skipUnless(pubkit.find_browser(), "no Chrome/Edge/Chromium installed")
class BrowserPdf(unittest.TestCase):
    def test_browser_pdf_has_publication_page_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = run("convert.py", fx("SampleBrochure.pub"), "-o", tmp, "--to", "pdf",
                                 "--pdf-engine", "browser")
            self.assertEqual(code, 0, err)
            with open(os.path.join(tmp, "SampleBrochure", "SampleBrochure.pdf"), "rb") as fh:
                pdf = fh.read()
            boxes = re.findall(rb"/MediaBox\s*\[\s*0 0 ([\d.]+) ([\d.]+)", pdf)
            self.assertEqual(len(boxes), 2)
            w, h = float(boxes[0][0]), float(boxes[0][1])
            self.assertAlmostEqual(w / 72, 11.69, delta=0.05)
            self.assertAlmostEqual(h / 72, 8.27, delta=0.05)


if __name__ == "__main__":
    unittest.main()
