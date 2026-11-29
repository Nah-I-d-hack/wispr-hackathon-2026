"""[R] Build the Round 2 pitch deck from docs/round2/DECK.md.

    python docs/round2/deck/build.py            # DECK.md -> deck.html + SPEAKER_NOTES.md -> PDF, then check it
    python docs/round2/deck/build.py --no-pdf   # HTML and speaker notes only

Outputs (all next to DECK.md):
    deck/deck.html            self-contained 16:9 slides, one per printed page (1280 x 720 px)
    deck/SPEAKER_NOTES.md     the speaker notes, one section per slide
    Bolo_Round2_Deck.pdf      rendered by headless Chrome or Edge
    deck/build_manifest.json  inputs, git sha, browser, page count, size

Only the "## Slide N. Title" sections of DECK.md are used; everything from "## Open items" on is ignored.
Stdlib only, plus pypdf (optional) for the page-count and text check.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROUND2 = HERE.parent
REPO = ROUND2.parent.parent
DECK_MD = ROUND2 / "DECK.md"
HTML_OUT = HERE / "deck.html"
NOTES_OUT = HERE / "SPEAKER_NOTES.md"
PDF_OUT = ROUND2 / "Bolo_Round2_Deck.pdf"
MANIFEST = HERE / "build_manifest.json"
FOOTER = "Bolo · India Runs on Voice (Scaler × Wispr) · Healthcare track · Round 2"

BROWSERS = [
    os.environ.get("DECK_BROWSER", ""),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "google-chrome", "chromium", "chromium-browser", "msedge",
]


# ---------------------------------------------------------------- parse DECK.md

def parse(md: str) -> list[dict]:
    md = md.split("\n## Open items", 1)[0]
    parts = re.split(r"^## Slide (\d+)\. (.+)$", md, flags=re.M)
    slides = []
    for i in range(1, len(parts), 3):
        num, title, body = int(parts[i]), parts[i + 1].strip(), parts[i + 2]
        body = body.split("\n---", 1)[0]
        note = ""
        m = re.search(r"^\*Speaker note:\*\s*(.*)", body, flags=re.M | re.S)
        if m:
            note = " ".join(m.group(1).split())
            body = body[: m.start()]
        blocks = []  # ("bullets", [str]) | ("table", [[str]]) | ("foot", str)
        for chunk in re.split(r"\n\s*\n", body.strip()):
            lines = chunk.splitlines()
            if not lines:
                continue
            if lines[0].lstrip().startswith("|"):
                rows = []
                for ln in lines:
                    cells = [c.strip() for c in ln.strip().strip("|").split("|")]
                    if all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                        continue
                    rows.append(cells)
                blocks.append(("table", rows))
            elif lines[0].startswith("- "):
                items = []
                for ln in lines:
                    if ln.startswith("- "):
                        items.append(ln[2:].strip())
                    else:
                        items[-1] += " " + ln.strip()
                blocks.append(("bullets", items))
            else:
                blocks.append(("foot", " ".join(l.strip() for l in lines)))
        slides.append({"num": num, "title": title, "blocks": blocks, "note": note})
    return slides


def inline(s: str) -> str:
    s = s.replace("\\*", "\x00")
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", s)
    s = s.replace("\x00", "*")
    # make TBD placeholders impossible to miss
    s = re.sub(r"\bTBD( \(?29 Nov\)?)?", lambda m: f'<span class="tbd">{m.group(0)}</span>', s)
    return s


def plain(s: str) -> str:
    """Text as it should appear in the PDF (markdown stripped), for the cut-off check."""
    s = s.replace("\\*", "*")
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", s)
    return s


# ---------------------------------------------------------------- render HTML

CSS = """
:root{--ink:#0f172a;--muted:#475569;--line:#cbd5e1;--accent:#0f766e;--accent-soft:#e6f4f1;--red:#b91c1c;
--tbd-bg:#fef3c7;--tbd-ink:#92400e;--tbd-line:#d97706;--paper:#ffffff;}
@page{size:1280px 720px;margin:0}
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:var(--paper);color:var(--ink);
font-family:"Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,"Noto Sans","Noto Sans Devanagari","Noto Sans Bengali","Nirmala UI",sans-serif;
-webkit-print-color-adjust:exact;print-color-adjust:exact}
.slide{width:1280px;height:720px;position:relative;overflow:hidden;page-break-after:always;break-after:page;
display:flex;flex-direction:column;padding:44px 64px 52px 64px;background:var(--paper)}
.slide:last-child{page-break-after:auto;break-after:auto}
.slide::before{content:"";position:absolute;left:0;top:0;bottom:0;width:14px;background:var(--accent)}
.slide h1{margin:0 0 16px 0;font-size:40px;line-height:1.12;font-weight:700;letter-spacing:-.01em;color:var(--ink)}
.slide h1 .num{color:var(--accent);margin-right:.35em;font-weight:800}
.body{flex:1;min-height:0;font-size:var(--fs,27px);line-height:1.32;display:flex;flex-direction:column;gap:.55em}
ul{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:.5em}
li{position:relative;padding-left:1.05em}
li::before{content:"";position:absolute;left:0;top:.5em;width:.42em;height:.42em;border-radius:2px;background:var(--accent)}
strong{font-weight:700;color:var(--ink)}
code{font-family:Consolas,"Cascadia Mono",Menlo,monospace;font-size:.88em;background:#f1f5f9;padding:0 .2em;border-radius:3px}
table{border-collapse:collapse;width:100%;font-size:.86em;line-height:1.22}
th,td{border-bottom:1px solid var(--line);padding:.32em .5em;text-align:left;vertical-align:top}
thead th{background:var(--ink);color:#fff;font-weight:700;border-bottom:none}
thead th strong{color:#fff}
tbody tr:nth-child(even) td{background:#f8fafc}
td.tbdrow{background:var(--tbd-bg)!important}
.numtable td:not(:first-child),.numtable th:not(:first-child){text-align:center;white-space:nowrap}
.foot{font-size:.7em;color:var(--muted);margin-top:-.2em}
.tbd{background:var(--tbd-bg);color:var(--tbd-ink);border:2px dashed var(--tbd-line);border-radius:4px;padding:0 .25em;font-weight:700;white-space:nowrap}
.footer{position:absolute;left:64px;right:64px;bottom:16px;display:flex;justify-content:space-between;
font-size:15px;color:var(--muted);border-top:1px solid var(--line);padding-top:8px}
/* cover */
.cover{justify-content:center;padding-left:96px;padding-right:96px}
.cover::before{width:100%;height:12px;bottom:auto}
.cover .brand{font-size:120px;font-weight:800;color:var(--accent);letter-spacing:-.03em;line-height:1;margin:0}
.cover h1{font-size:46px;font-weight:600;margin:8px 0 34px 0}
.cover .body{flex:0 0 auto;font-size:30px}
.cover .tag{margin-top:40px;font-size:20px;color:var(--muted)}
@media screen{body{background:#e2e8f0}.slide{margin:24px auto;box-shadow:0 2px 12px rgba(15,23,42,.18)}}
"""

AUTOFIT_JS = """
// Shrink a slide's body text until nothing overflows (dense slides like the tables).
(function(){
  document.querySelectorAll('.slide').forEach(function(s){
    var b=s.querySelector('.body'); if(!b) return;
    var fs=parseFloat(getComputedStyle(b).fontSize);
    var over=function(){return b.scrollHeight>b.clientHeight+1 || b.scrollWidth>b.clientWidth+1;};
    while(over() && fs>13){ fs-=0.5; b.style.setProperty('--fs', fs+'px'); b.style.fontSize=fs+'px'; }
    s.setAttribute('data-fs', fs);
    if(over()) s.setAttribute('data-overflow','1');
  });
  document.body.setAttribute('data-fitted','1');
})();
"""


def table_html(rows: list[list[str]]) -> str:
    head, body = rows[0], rows[1:]
    numeric = all(len(r) == 4 for r in rows) and any("%" in c for r in body for c in r)
    out = [f'<table class="{"numtable" if numeric else ""}"><thead><tr>']
    out += [f"<th>{inline(c)}</th>" for c in head]
    out.append("</tr></thead><tbody>")
    for r in body:
        tbd = any("TBD" in c for c in r)
        cls = ' class="tbdrow"' if tbd else ""
        out.append("<tr>" + "".join(f"<td{cls}>{inline(c)}</td>" for c in r) + "</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def slide_html(s: dict, total: int) -> str:
    parts = []
    for kind, val in s["blocks"]:
        if kind == "bullets":
            parts.append("<ul>" + "".join(f"<li>{inline(x)}</li>" for x in val) + "</ul>")
        elif kind == "table":
            parts.append(table_html(val))
        else:
            parts.append(f'<div class="foot">{inline(val)}</div>')
    body = "".join(parts)
    footer = f'<div class="footer"><span>{html.escape(FOOTER)}</span><span>{s["num"]} / {total}</span></div>'
    if s["num"] == 1:
        brand, _, rest = s["title"].partition(":")
        return (f'<section class="slide cover" id="s1"><p class="brand">{html.escape(brand)}</p>'
                f'<h1>{inline((rest.strip()[:1].upper() + rest.strip()[1:]) if rest else s["title"])}</h1>'
                f'<div class="body">{body}</div>'
                f'<div class="tag">India Runs on Voice (Scaler × Wispr) · Healthcare track · Round 2</div></section>')
    title = re.sub(r"^\s*", "", s["title"])
    return (f'<section class="slide" id="s{s["num"]}"><h1><span class="num">{s["num"]}</span>{inline(title)}</h1>'
            f'<div class="body">{body}</div>{footer}</section>')


def build_html(slides: list[dict]) -> str:
    total = len(slides)
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=1280\"><title>Bolo Round 2 Deck</title>"
            f"<style>{CSS}</style></head><body>"
            + "".join(slide_html(s, total) for s in slides)
            + f"<script>{AUTOFIT_JS}</script></body></html>")


def build_notes(slides: list[dict]) -> str:
    out = ["# Bolo Round 2 deck: speaker notes", "",
           "*Generated by `docs/round2/deck/build.py` from `docs/round2/DECK.md`. Edit DECK.md, not this file.*", ""]
    for s in slides:
        out += [f"## Slide {s['num']}. {s['title']}", "", s["note"] or "(no note)", ""]
    return "\n".join(out)


# ---------------------------------------------------------------- PDF

def find_browser() -> str | None:
    for b in BROWSERS:
        if not b:
            continue
        if Path(b).is_file():
            return b
        w = shutil.which(b)
        if w:
            return w
    return None


def render_pdf(browser: str) -> None:
    PDF_OUT.unlink(missing_ok=True)
    cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
           "--run-all-compositor-stages-before-draw", "--virtual-time-budget=5000",
           f"--print-to-pdf={PDF_OUT}", "--no-pdf-header-footer", "--print-to-pdf-no-header",
           HTML_OUT.as_uri()]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    if not PDF_OUT.is_file():
        sys.exit("PDF was not written; set DECK_BROWSER to a Chrome/Edge path")


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9%]+", "", s.lower())


def check_pdf(slides: list[dict]) -> dict:
    try:
        from pypdf import PdfReader
    except ImportError:
        print("pypdf not installed: skipping the page and text check")
        return {}
    r = PdfReader(str(PDF_OUT))
    pages = [norm(p.extract_text() or "") for p in r.pages]
    problems = []
    if len(pages) != len(slides):
        problems.append(f"page count {len(pages)} != slide count {len(slides)}")
    for s, text in zip(slides, pages):
        snippets = []
        for kind, val in s["blocks"]:
            items = val if kind == "bullets" else [val] if kind == "foot" else [c for row in val for c in row]
            for it in items:
                words = plain(it).split()
                if words:
                    snippets.append(" ".join(words[-4:]))  # the end of each item: proves it wasn't cut off
        missing = [x for x in snippets if norm(x) and norm(x) not in text]
        if missing:
            problems.append(f"slide {s['num']}: missing text {missing[:3]}")
    w, h = float(r.pages[0].mediabox.width), float(r.pages[0].mediabox.height)
    return {"pages": len(pages), "page_size_pt": [round(w), round(h)], "problems": problems}


def git_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-pdf", action="store_true", help="write deck.html and SPEAKER_NOTES.md only")
    args = ap.parse_args()

    md = DECK_MD.read_text(encoding="utf-8")
    slides = parse(md)
    HTML_OUT.write_text(build_html(slides), encoding="utf-8")
    NOTES_OUT.write_text(build_notes(slides), encoding="utf-8")
    print(f"{len(slides)} slides -> {HTML_OUT.relative_to(REPO)}, {NOTES_OUT.relative_to(REPO)}")
    if args.no_pdf:
        return

    browser = find_browser()
    if not browser:
        sys.exit("No Chrome/Edge found; set DECK_BROWSER")
    render_pdf(browser)
    size = PDF_OUT.stat().st_size
    check = check_pdf(slides)
    MANIFEST.write_text(json.dumps({
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_sha": git_sha(),
        "input": {"path": "docs/round2/DECK.md", "sha256": hashlib.sha256(md.encode("utf-8")).hexdigest()},
        "browser": Path(browser).name,
        "outputs": {"html": "docs/round2/deck/deck.html", "notes": "docs/round2/deck/SPEAKER_NOTES.md",
                    "pdf": "docs/round2/Bolo_Round2_Deck.pdf"},
        "slides": len(slides), "pdf_bytes": size, **check,
    }, indent=2) + "\n", encoding="utf-8")
    print(f"PDF {PDF_OUT.relative_to(REPO)}: {check.get('pages', '?')} pages, {size / 1024:.0f} KB")
    if size > 5 * 1024 * 1024:
        print("WARNING: PDF is over 5 MB")
    for p in check.get("problems", []):
        print("PROBLEM:", p)
    if check.get("problems"):
        sys.exit(1)


if __name__ == "__main__":
    main()
