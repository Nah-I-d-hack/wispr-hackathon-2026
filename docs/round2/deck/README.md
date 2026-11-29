# Round 2 deck build

The slide text lives in `docs/round2/DECK.md` (slide 7 is Kanishk's). Edit that file, then rebuild everything in one
command from the repo root:

```
python docs/round2/deck/build.py
```

It writes:

| file | what |
|---|---|
| `docs/round2/deck/deck.html` | self-contained 16:9 slides (1280 x 720 px, one per printed page); open it in a browser to preview |
| `docs/round2/deck/SPEAKER_NOTES.md` | the speaker notes, kept off the slides |
| `docs/round2/Bolo_Round2_Deck.pdf` | the PDF to submit, printed by headless Chrome (or Edge) |
| `docs/round2/deck/build_manifest.json` | input hash, git sha, browser, page count, size |

The script then checks the PDF with `pypdf`: page count must equal slide count, and the last words of every bullet,
table cell and footnote must appear on their page (so nothing was cut off). It exits non-zero if not. Dense slides
shrink their own text to fit; nothing is clipped silently.

- `--no-pdf`: HTML and speaker notes only.
- No Chrome or Edge in the usual place: `DECK_BROWSER="path/to/chrome" python docs/round2/deck/build.py`.

**Filling in the v2 numbers (slide 6):** replace the `TBD` cells in the slide 6 table of `DECK.md` and drop the
"TBD 29 Nov." text from the row labels, then run the command above. Every `TBD` is drawn with an amber dashed box,
so a missed one is visible on the slide.

Markdown supported in slide text: `- ` bullets (wrapped lines continue the bullet), `|` tables, `**bold**`, `*italic*`,
`` `code` ``. Slide 1 becomes the cover ("Bolo" as the brand, the rest of its title as the tagline).
