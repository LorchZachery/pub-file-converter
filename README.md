# PUB File Converter: Open Microsoft Publisher Files Without Publisher, Convert PUB to PDF and Word

An open-source **AI agent skill** that opens and converts Microsoft Publisher `.pub` files. Give your AI assistant a flyer, newsletter, brochure, card or menu made in Publisher and ask in plain words: open this .pub on my Mac, turn it into a PDF, convert it to Word so I can edit it, get the pictures out, convert every Publisher file in this folder.

Microsoft is retiring Publisher: after October 2026 it's no longer part of Microsoft 365 and no longer supported, and it never ran on a Mac or Chromebook. A .pub is a binary file a chat assistant can't read, and uploading your files to an online converter isn't always an option. This skill gives your assistant **tested Python scripts** that run on your computer, read the real file and report exactly what was converted.

Works with **Claude Code, Claude.ai, ChatGPT, OpenAI Codex, Cursor, GitHub Copilot, Gemini CLI** and any agent that supports the open [Agent Skills](https://agentskills.io) format. The scripts are plain Python 3.9+ with no dependencies, need no Publisher, and work offline.

**Guide and FAQ:** [lorchlabs.com/skills/pub-file-converter](https://lorchlabs.com/skills/pub-file-converter)

## What you get

One command (`convert.py "Spring Newsletter.pub" -o converted`) makes a folder with:

- **`Spring Newsletter.pdf`**: the pages at their real size, with text boxes, pictures, tables, colored boxes and lines where Publisher put them.
- **`Spring Newsletter.docx`**: an editable Word file (also opens in Google Docs, Pages and LibreOffice) with the text, fonts, bold and italic, links, tables and pictures.
- **`Spring Newsletter.html`**: opens in any browser, offline. A page view that looks like the publication and a reading view with all the text in order.
- **`Spring Newsletter.txt`**: all the text in reading order.
- **`images/`**: every picture at full quality, plus SVG copies of old Windows clip art (WMF) that most apps can't open anymore.

Plus Markdown and JSON with `--to all`, and a `conversion-report.csv` when you convert many files at once.

## Questions it answers

### How do I open a .pub file without Publisher?
`convert.py flyer.pub -o converted` turns it into a PDF, a Word file and a web page you can open anywhere. Or just ask your assistant to open it: it runs `info.py` first and tells you what's inside (pages, words, pictures, fonts, which Publisher version made it).

### How do I open a Publisher file on a Mac?
Publisher never had a Mac version. The skill runs on macOS with any Python 3.9+: ask your assistant to open the file, or run `convert.py FILE.pub -o out` and open the PDF in Preview or the .docx in Pages or Word.

### How do I convert PUB to PDF?
`convert.py FILE.pub -o out --to pdf`. With Chrome, Edge, Chromium or Brave installed, the PDF looks like the pages: positions, colors, pictures and clip art. Without one it uses LibreOffice if you have it, and otherwise writes a text-only PDF and says so.

### How do I convert Publisher to Word?
`convert.py FILE.pub -o out --to docx`. The Word file keeps the text, styles, links, tables and pictures in reading order with a page break per page and the publication's page size, so it's easy to edit. It doesn't keep Publisher's floating text boxes; for the exact look, use the PDF.

### What happens to my Publisher files after Publisher is retired?
They stay on your disk but nothing in Microsoft 365 opens them. Convert them now: `convert.py ~/Documents -o converted` finds every .pub in a folder and its subfolders (and inside .zip files) and writes a PDF and Word file for each, with a report listing anything that failed and why.

### How do I get the pictures out of a .pub file?
`convert.py FILE.pub -o out --to images` saves every picture in its original format and quality, named by page (`page-02-picture-1.jpg`). Old Windows clip art (.wmf) also gets an .svg copy you can open in a browser or design app.

### Which Publisher versions does it read?
Publisher 2002 and 2003 through 2024 and Microsoft 365 (they share one format), Publisher 2000 and 98, and Publisher 97, including non-English text in old code pages. Not Publisher 1.0 to 95 (1991-1995).

### Is it safe? Do my files get uploaded?
No upload. The scripts run on your computer (or in your AI tool's sandbox) and make no network requests. The HTML file embeds its pictures and its security policy blocks network requests. The original .pub is only read, never changed.

A free **PUB to PDF converter**, **Publisher to Word converter**, **.pub file viewer** and **Publisher picture extractor** your AI assistant can run, with no upload and no Publisher.

## Example output

`info.py SampleBrochure.pub`:

```text
# Publisher files: 1 read, 0 unreadable

## SampleBrochure.pub
- Made with: Publisher 2002 or later
- Pages: 2 (11.69 x 8.27 in, landscape)
- Words: 664 in 20 text boxes
- Pictures: 8 (1 JPG, 2 PNG, 5 WMF); 5 are Windows clip art (WMF/EMF) that browsers can't show; the converter makes SVG copies
- Fonts: Garamond, Arial, Georgia, Arial Narrow, Gill Sans MT
```

## Install

### Claude Code

```text
/plugin marketplace add LorchZachery/pub-file-converter
/plugin install pub-file-converter@pub-file-converter
```

### Codex, Cursor, GitHub Copilot, Gemini CLI and other agents

```bash
npx skills add LorchZachery/pub-file-converter
```

This uses the open-source [`skills`](https://github.com/vercel-labs/skills) installer (needs Node.js) and asks which agents to install for.

### Claude.ai and the Claude desktop app

1. Download `pub-file-converter.zip` from this repo's [Releases](https://github.com/LorchZachery/pub-file-converter/releases) page.
2. In Claude, open **Customize > Skills** (on some plans and versions this is under **Settings**), choose **Add**, then **Upload skill**, and select the zip.
3. Turn the skill on. Skills need code execution enabled; on Team and Enterprise plans an admin may need to allow uploads.

### ChatGPT

1. Download `pub-file-converter.zip` from [Releases](https://github.com/LorchZachery/pub-file-converter/releases).
2. In ChatGPT, open **Skills** (at the time of writing: **Plugins** in the sidebar, then the **Skills** tab), choose **Add**, then **Upload from your computer**.
3. Skills in ChatGPT are currently available on Business, Enterprise, Healthcare and Edu workspaces, and a workspace admin may need to enable skill uploads. Menu names change; check OpenAI's help center if yours differ.

In cloud chat apps the PDF is text-only unless the sandbox has a browser or LibreOffice; the Word, HTML and picture outputs are complete everywhere.

### Remote MCP server: ChatGPT, Claude and other apps, nothing to install

The same scripts also run as a free remote MCP server. No account, no sign-in:

```text
https://pub-mcp.lorchlabs.com/mcp
```

- **ChatGPT**: open **Plugins**, choose **+**, then **Add custom MCP server**, paste the URL and pick **No authentication**.
- **Claude**: **Customize > Connectors > Add custom connector**, paste the URL, choose **No sign-in**.
- **Claude Code**: `claude mcp add --transport http pub-file-converter https://pub-mcp.lorchlabs.com/mcp`
- **Codex**: `codex mcp add pub-file-converter --url https://pub-mcp.lorchlabs.com/mcp`

Files are processed in memory and deleted when the tool finishes. Setup for VS Code, Cursor and other clients: [lorchlabs.com/mcp](https://lorchlabs.com/mcp).

### Manual install

Copy the `skills/pub-file-converter` folder into your agent's skills folder (for example `~/.claude/skills/` for Claude Code).

## How to use it

Point to your file and just ask, for example:

- "I have a .pub file from the school and I'm on a Mac. What does it say?"
- "Convert this Publisher newsletter to PDF."
- "Turn the menu.pub into a Word document so I can change the prices."
- "Publisher is going away. Convert every .pub in my Documents folder to PDF and Word."
- "Get the logo out of this business card .pub."

## The scripts

All in `skills/pub-file-converter/scripts/`, Python 3.9+ standard library only, each with `--help`, a markdown report by default and `--json`:

| Script | What it does |
|---|---|
| `info.py` | Inspect files: Publisher version, pages and size, words, text boxes, tables, pictures, fonts, links, author, problems; `--text` prints all the text |
| `convert.py` | Write PDF, Word, HTML, text, Markdown, JSON and pictures; `--to` picks formats, `--pdf-engine` picks how PDFs are made |

Inputs: `.pub` files, folders and `.zip` files. The files are only read, never changed, and `convert.py` won't overwrite earlier results unless you pass `--overwrite`, which replaces only files the tool made itself.

Run the tests with `python3 -m pytest -q tests` (or `python3 -m unittest discover -s tests`). They use real Publisher files from the Apache POI and LibreOffice test suites (see `tests/fixtures/README.md`) and check the text word for word against Apache POI's expected output, styles, links, page layout, scheme colors, pictures and clip art, damaged and non-Publisher files, and every output format.

## FAQ

**Does the PDF look exactly like Publisher?**
Close, not exact. Text boxes, pictures, tables, colored boxes and lines are where Publisher put them, but fonts your computer doesn't have are replaced by similar ones, so lines can wrap a little differently. WordArt, BorderArt, gradients, picture fills, shadows and picture cropping aren't drawn by the page view; `--pdf-engine libreoffice` draws some of them.

**Is any text lost?**
No. Even when a damaged file's layout can't be read, every word is in the Word, text and HTML outputs. Text on Publisher's scratch area is listed at the end under "Text not placed on a page".

**Can it save back to .pub?**
No. It reads .pub files; for editing, use the Word file.

**Is my .pub file a Publisher file?**
`.pub` is also the extension of SSH and PGP public keys. `info.py` tells you which one you have.

**Does it change my files?**
No. Everything is written to a new output folder.

## License

[MIT](LICENSE)

More free skills from Lorch Labs: [MSG file viewer (open .msg, PST and OLM without Outlook)](https://github.com/LorchZachery/msg-file-viewer) · [MBOX viewer (Gmail Takeout, convert MBOX to PDF)](https://github.com/LorchZachery/mbox-viewer) · [CSV to ICS converter](https://github.com/LorchZachery/csv-to-ics-converter) · [Wrapped for any app](https://github.com/LorchZachery/wrapped-anything) · [Photo date fixer (Google Takeout photo dates)](https://github.com/LorchZachery/photo-date-fixer) · [VCF contacts converter (CSV to VCF, merge duplicates)](https://github.com/LorchZachery/vcf-contacts-converter) · [Spotify all-time stats](https://github.com/LorchZachery/spotify-all-time-stats) · [GPX file fixer (merge, convert, reduce points)](https://github.com/LorchZachery/gpx-file-fixer) · [Printable topo map (GPX to PDF map)](https://github.com/LorchZachery/printable-topo-map) · [Backcountry trip planner (hiking time calculator)](https://github.com/LorchZachery/backcountry-trip-planner) · [App store age verification (Texas SB 2420, California AB 1043)](https://github.com/LorchZachery/app-store-age-verification) · [App business review (legal review and launch checklist)](https://github.com/LorchZachery/app-business-review) · [Android developer verification (package name and signing key)](https://github.com/LorchZachery/android-developer-verification)

<sub>Made by Lorch Labs LLC · [lorchlabs.com](https://lorchlabs.com) · [admin@lorchlabs.com](mailto:admin@lorchlabs.com)</sub>
