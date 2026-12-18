# Troubleshooting

## "not a Microsoft Publisher file"

- **SSH or PGP key**: `.pub` is also the extension of public keys. Nothing to convert.
- **Publisher 1.0 to 95** (1991-1995): not supported. Try LibreOffice Draw (File > Open), which has its own importer.
- **A download page or sign-in page saved with a .pub name**: download the file again from the original place.
- **Cut short or damaged** (copied from an old floppy, CD or failing disk): try another copy. A file cut short usually can't be opened at all (the message says so); when a damaged file does open, every word that can be read is in the outputs and the notes say what was damaged.

## Text is in the wrong place or overlaps

Publisher wraps text with its own font metrics. When the computer lacks the font, a similar font is used and lines break differently. Fixes: install the font (many come with Microsoft Office), use the Word file for editing, or try `--pdf-engine libreoffice` for a second rendering. The reading view and .txt always have the full text in order.

## Text "not placed on a page"

Text boxes on Publisher's scratch area (beside the page) or whose page couldn't be worked out are listed at the end of every output under "Text not placed on a page". Publisher 2000/98 tables appear there too. Nothing is dropped.

## Missing or odd pictures

- **Pictures that were linked, not embedded**: Publisher only stored a preview, which is what's saved.
- **Clip art looks slightly different**: old WMF clip art is redrawn as SVG; fills with hatching or bitmap patterns are approximated. The original `.wmf` is kept next to it.
- **"unplaced-picture"** files were stored in the publication but not on any page.
- **WordArt, BorderArt, gradients, shadows, 3-D**: not drawn by the page view. `--pdf-engine libreoffice` draws some of them.

## Garbled characters

Publisher 97 and some old files store text in a Windows code page. The reader picks the code page from the fonts (for example `Cyr` fonts mean Russian). If text still looks wrong, the report and `info.py` show the fonts; the text-only PDF writer can only draw Western European characters, so use the browser or LibreOffice engine for other languages.

## No PDF, or a text-only PDF

`convert.py` needs Chrome, Edge, Chromium, Brave or LibreOffice for a PDF that looks like the pages. Install one (all are free), or set `PUB_CONVERTER_BROWSER` / `PUB_CONVERTER_SOFFICE` to the program's path if it is installed somewhere unusual. Opening the `.html` and printing to PDF works too.

## What the notes mean

| Note | Meaning |
|---|---|
| the page layout part is damaged; text is listed without page positions | Layout unreadable; all text is still in every output, in file order |
| the text index is cut short / text-box boundaries look damaged | Some boxes' text is joined into one block |
| N text boxes weren't on any page | See "not placed on a page" above |
| N text boxes had no position | Their text is in the reading view, Word and text files but not drawn on the page |
| LibreOffice can garble non-English text ... Publisher 97 | Use the default engine for Publisher 97 files |
| PDF: text only (...) | No browser or LibreOffice was found; reasons in brackets |
| PDF: page layout unreadable, printed the reading view | The browser printed the reading view instead of pages |
| N characters outside Western European text show as ? | Only in the built-in text PDF |
| no pictures in this file | `--to images` found no pictures; status "no pictures" is not an error |
| picture N is damaged or too big to unpack; saved as found | That picture is broken in the file; the rest converted |
| already has a folder named X with other files in it | The output folder holds files this tool didn't make; it never deletes those, so pick another `-o` |
