# Getting .pub files

## What a .pub file is

A `.pub` file is a publication made in Microsoft Publisher: a flyer, newsletter, brochure, greeting card, menu, certificate, calendar, business card or sign. Inside it is a Windows compound (OLE) file holding the text, the page layout and the pictures.

Microsoft is ending Publisher: after October 2026 it is no longer included in Microsoft 365 and is no longer supported. People who still have .pub files (school newsletters, church bulletins, club flyers, business forms) need another way to open them. Publisher never ran on a Mac, iPad or Chromebook, so people on those have always needed a converter.

The same extension is used by SSH and PGP **public keys** (`id_rsa.pub`, `id_ed25519.pub`). Those are short text files, not publications; `info.py` says so.

## Which Publisher versions

| Made with | Reads | Notes |
|---|---|---|
| Publisher 2003, 2007, 2010, 2013, 2016, 2019, 2021, 2024, Microsoft 365 | Yes | Same file format since Publisher 2002 |
| Publisher 2002 (XP) | Yes | |
| Publisher 2000 and 98 | Yes | Tables are listed as text after the pages |
| Publisher 97 | Yes | Text in its code page (for example Russian), pages and text box positions |
| Publisher 1.0 to 95 | No | Very rare; LibreOffice may open them |

## Finding old .pub files

- **Windows**: search File Explorer for `*.pub`; Publisher's default folder is `Documents`. Templates people saved are often in `Documents\Custom Office Templates`.
- **Mac**: Spotlight `kind:pub` or Finder search for `.pub`. Files copied from an old PC are often in a `Documents` folder inside a backup.
- **OneDrive / Google Drive / Dropbox**: search `.pub`; download the file first (Drive can't preview it).
- **Email attachments**: save the attachment; if it arrived as `winmail.dat`, open that first with an Outlook-file tool.
- **Many files at once**: zip the folder, or pass the folder; `convert.py` handles both and writes one result folder per file.

## Which command answers what

| Request | Command |
|---|---|
| What is this file, how many pages, which version | `info.py FILE` |
| Read the text without converting | `info.py FILE --text` |
| Make a PDF | `convert.py FILE -o out --to pdf` |
| Make an editable Word file | `convert.py FILE -o out --to docx` |
| Everything (PDF, Word, HTML, text, pictures) | `convert.py FILE -o out` |
| A whole folder or zip | `convert.py FOLDER_OR_ZIP -o out` |
| Pictures only | `convert.py FILE -o out --to images` |
