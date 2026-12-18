"""Shared helpers for the scripts: finding .pub files in folders and zips, loading them safely, and
finding LibreOffice or a Chromium browser for PDFs."""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pubfile  # noqa: E402

MAX_FILE = 512 * 1024 * 1024  # 512 MB: bigger than any real .pub


class InputError(Exception):
    """Bad input; the message says why in plain words."""


class Source:
    """One input file: a path on disk or a member of a zip."""

    def __init__(self, label, data_fn, size):
        self.label = label
        self._data_fn = data_fn
        self.size = size

    def read(self):
        return self._data_fn()


def _is_pub_name(name):
    return name.lower().endswith(".pub")


def collect(inputs, recursive=True):
    """Expand paths (files, folders, .zip files) into Sources. Returns (sources, skipped notes)."""
    out, notes = [], []
    for raw in inputs:
        path = os.path.expanduser(raw)
        if not os.path.exists(path):
            raise InputError("%s doesn't exist (check the path; wrap it in quotes if it has spaces)" % raw)
        if os.path.isdir(path):
            found = 0
            for root, dirs, files in os.walk(path):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for f in sorted(files):
                    full = os.path.join(root, f)
                    if _is_pub_name(f):
                        out.append(_file_source(full, os.path.relpath(full, path)))
                        found += 1
                    elif f.lower().endswith(".zip"):
                        got = _zip_sources(full, notes)
                        out.extend(got)
                        found += len(got)
                if not recursive:
                    break
            if not found:
                notes.append("no .pub files in %s" % raw)
        elif path.lower().endswith(".zip"):
            got = _zip_sources(path, notes)
            if not got:
                notes.append("no .pub files inside %s" % raw)
            out.extend(got)
        else:
            out.append(_file_source(path, os.path.basename(path)))
    return out, notes


def _file_source(path, label):
    size = os.path.getsize(path)

    def read():
        if size > MAX_FILE:
            raise pubfile.PubError("it is %d MB, far bigger than any Publisher file" % (size // (1 << 20)))
        with open(path, "rb") as fh:
            return fh.read()
    s = Source(label, read, size)
    s.path = path
    return s


def _zip_sources(path, notes):
    out = []
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        notes.append("%s is not a readable zip file" % os.path.basename(path))
        return out
    for info in z.infolist():
        if "__MACOSX" in info.filename or info.is_dir():
            continue
        if info.filename.lower().endswith(".zip"):
            notes.append("%s inside %s is a zip in a zip; unzip it and pass it again" % (
                info.filename, os.path.basename(path)))
            continue
        if not _is_pub_name(info.filename):
            continue
        if info.file_size > MAX_FILE:
            notes.append("%s in %s is too big to be a Publisher file; skipped" % (info.filename, os.path.basename(path)))
            continue
        label = "%s/%s" % (os.path.basename(path), info.filename)
        s = Source(label, (lambda z=z, n=info.filename: z.read(n)), info.file_size)
        s.path = None
        out.append(s)
    return out


def load(source):
    """(Document, None) or (None, reason)."""
    try:
        data = source.read()
    except (OSError, zipfile.BadZipFile, RuntimeError) as e:
        return None, "couldn't read it (%s)" % e
    except pubfile.PubError as e:
        return None, str(e)
    try:
        return pubfile.load(data, source.label), None
    except pubfile.PubError as e:
        return None, str(e)
    except (MemoryError, RecursionError):
        return None, "it is too damaged to read"


def safe_stem(label, used):
    base = os.path.splitext(os.path.basename(label))[0] or "publication"
    base = "".join(c if c.isalnum() or c in " ._-()&,+" else "_" for c in base).strip(" .") or "publication"
    stem, n = base, 2
    while stem.lower() in used:
        stem = "%s (%d)" % (base, n)
        n += 1
    used.add(stem.lower())
    return stem


# ----------------------------------------------------------------------------- PDF engines

def find_libreoffice():
    env = os.environ.get("PUB_CONVERTER_SOFFICE")
    if env:
        return env if os.path.exists(env) else shutil.which(env)
    cands = ["/Applications/LibreOffice.app/Contents/MacOS/soffice"]
    for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)")):
        if base:
            cands.append(os.path.join(base, "LibreOffice", "program", "soffice.exe"))
    for c in cands:
        if os.path.exists(c):
            return c
    for name in ("soffice", "libreoffice"):
        p = shutil.which(name)
        if p:
            return p
    return None


def find_browser():
    env = os.environ.get("PUB_CONVERTER_BROWSER")
    if env:
        return env if os.path.exists(env) else shutil.which(env)
    cands = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    ]
    for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")):
        if base:
            cands += [os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"),
                      os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe")]
    for c in cands:
        if os.path.exists(c):
            return c
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
                 "brave-browser", "chrome", "msedge"):
        p = shutil.which(name)
        if p:
            return p
    return None


def libreoffice_pdf(soffice, pub_bytes, pdf_path, timeout=180):
    """Convert with LibreOffice (its own Publisher import). True on success."""
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "input.pub")
        with open(src, "wb") as fh:
            fh.write(pub_bytes)
        prof = os.path.join(tmp, "profile")
        cmd = [soffice, "-env:UserInstallation=" + pathlib.Path(prof).as_uri(),
               "--headless", "--norestore", "--convert-to", "pdf", "--outdir", tmp, src]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return False
        out = os.path.join(tmp, "input.pdf")
        if os.path.exists(out) and os.path.getsize(out) > 0:
            shutil.copyfile(out, pdf_path)
            return True
    return False


def browser_pdf(browser, html_path, pdf_path):
    cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions",
           "--disable-background-networking", "--disable-component-update", "--disable-sync",
           "--no-default-browser-check", "--no-pdf-header-footer", "--print-to-pdf=" + pdf_path,
           pathlib.Path(os.path.abspath(html_path)).as_uri()]
    if os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() == 0:
        cmd.insert(1, "--no-sandbox")  # Chrome refuses to run as root without it (containers)
    with tempfile.TemporaryDirectory() as prof:
        cmd.insert(1, "--user-data-dir=" + prof)
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return False
    return os.path.exists(pdf_path) and os.path.getsize(pdf_path) > 0
