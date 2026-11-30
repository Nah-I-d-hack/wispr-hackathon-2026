"""[R] Build the Round 2 pitch deck from docs/round2/DECK.md.

    python docs/round2/deck/build.py            # DECK.md -> deck.html + SPEAKER_NOTES.md -> PDF, then check it
    python docs/round2/deck/build.py --no-pdf   # HTML and speaker notes only

Outputs (all next to DECK.md):
    deck/deck.html            self-contained 16:9 slides, one per printed page (1280 x 720 px)
    deck/SPEAKER_NOTES.md     the speaker notes, one section per slide
    Bolo_Round2_Deck.pdf      rendered by headless Chrome or Edge
    deck/build_manifest.json  inputs, git sha, browser, page count, size

The slide layout and its (cut-down) wording live in this file; DECK.md stays the source of the full text and the
speaker notes, which go to SPEAKER_NOTES.md. Font: fonts/ (Bricolage Grotesque, OFL), no CDN at render time.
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
# The slides are hand-laid-out below. Their wording is cut from DECK.md (never reworded, no new numbers);
# DECK.md's full bullets and tables go into SPEAKER_NOTES.md next to each slide's speaker note.

FONT = "fonts/BricolageGrotesque-latin-wght.woff2"  # Bricolage Grotesque, SIL Open Font License 1.1

CSS = """
@font-face{font-family:"Bricolage";src:url("%FONT%") format("woff2");font-weight:200 800;font-display:block}
:root{--ink:#17153b;--ink-2:#2b2960;--paper:#ffffff;--wash:#f2f1f8;--line:#dcdbe8;--muted:#5b5a78;
--marigold:#f4a51c;--marigold-soft:#fdf0d5;--peacock:#0f6b78;--alarm:#d62839;--grey-bar:#c9c8da}
@page{size:1280px 720px;margin:0}
*{box-sizing:border-box}
html,body{margin:0;padding:0;background:var(--paper);color:var(--ink);
font-family:"Bricolage","Segoe UI",system-ui,sans-serif;font-optical-sizing:auto;
-webkit-print-color-adjust:exact;print-color-adjust:exact}
.slide{width:1280px;height:720px;position:relative;overflow:hidden;break-after:page;page-break-after:always;
padding:52px 72px 0 72px;background:var(--paper);display:flex;flex-direction:column}
.slide:last-child{break-after:auto;page-break-after:auto}
h1{margin:0;font-size:54px;line-height:1.04;font-weight:760;letter-spacing:-.028em;max-width:1050px}
.kicker{font-size:20px;font-weight:600;color:var(--peacock);margin:0 0 14px 0}
.lede{font-size:24px;line-height:1.35;color:var(--muted);margin:16px 0 0 0;max-width:900px}
.stage{flex:1;min-height:0;display:flex;flex-direction:column;justify-content:center}
.source{font-size:13.5px;line-height:1.35;color:var(--muted);margin:0 0 10px 0;max-width:1100px}
.footer{height:52px;flex:0 0 52px;display:flex;align-items:center;justify-content:space-between;
border-top:1px solid var(--line);font-size:15px;color:var(--muted)}
.footer .mark{display:flex;align-items:center;gap:10px;font-weight:700;color:var(--ink)}
.footer .mark svg{height:18px}
.footer .pg{font-variant-numeric:tabular-nums}
svg.icon{width:30px;height:30px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
q{quotes:"\\201C" "\\201D"}

/* 1 cover */
.cover{background:var(--ink);color:#fff;padding:64px 88px;justify-content:space-between}
.cover .wordmark{display:flex;align-items:flex-end;gap:36px}
.cover .wordmark b{font-size:200px;line-height:.8;font-weight:800;letter-spacing:-.05em}
.cover .wordmark svg{height:150px;margin-bottom:6px}
.cover h1{font-size:58px;font-weight:650;max-width:980px;margin-top:8px}
.cover ul{list-style:none;margin:26px 0 0 0;padding:0;display:flex;gap:28px}
.cover li{flex:1;font-size:21px;line-height:1.35;color:#d9d8ef;border-top:3px solid var(--marigold);padding-top:14px}
.cover .tag{font-size:17px;color:#a9a7cf}

/* stat callouts (2, 4) */
.stats{display:grid;gap:22px}
.stat{background:var(--wash);border-radius:6px;padding:22px 26px;display:flex;flex-direction:column;gap:8px}
.stat .n{font-size:64px;font-weight:780;letter-spacing:-.035em;line-height:.95;font-variant-numeric:lining-nums}
.stat .n small{font-size:.42em;font-weight:650;letter-spacing:-.01em;margin-left:.15em}
.stat .t{font-size:19.5px;line-height:1.32;color:var(--ink-2)}
.stat.hero{background:var(--ink);color:#fff}
.stat.hero .n{font-size:104px;color:var(--marigold)}
.stat.hero .t{color:#e3e2f5;font-size:22px}
.phrases{display:flex;align-items:center;gap:14px;margin-top:26px;font-size:22px;color:var(--muted)}
.phrases span.p{font-size:26px;font-weight:650;color:var(--ink);background:var(--marigold-soft);border-radius:999px;padding:6px 20px}

/* 3 flow */
.flow{display:grid;grid-template-columns:repeat(5,1fr);gap:0;position:relative;margin-top:8px}
.step{padding:0 14px 0 0;position:relative}
.step .dot{width:64px;height:64px;border-radius:50%;background:var(--wash);color:var(--ink);display:flex;
align-items:center;justify-content:center;position:relative;z-index:1}
.step.flag .dot{background:var(--alarm);color:#fff}
.step.last .dot{background:var(--marigold)}
.flow::before{content:"";position:absolute;left:32px;right:200px;top:31px;height:3px;background:var(--line)}
.step .no{font-size:16px;font-weight:700;color:var(--peacock);margin:20px 0 4px 0}
.step h3{font-size:25px;line-height:1.1;margin:0 0 10px 0;font-weight:720;letter-spacing:-.015em}
.step p{font-size:18px;line-height:1.36;margin:0;color:var(--ink-2)}
.step p.say{font-style:italic;color:var(--ink)}

/* 5 safety cards */
.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:22px}
.card{border:2px solid var(--line);border-radius:8px;padding:26px 26px 24px 26px;display:flex;flex-direction:column;gap:12px}
.card .ic{width:56px;height:56px;border-radius:50%;display:flex;align-items:center;justify-content:center;background:var(--wash)}
.card.red .ic{background:var(--alarm);color:#fff}
.card.gold .ic{background:var(--marigold)}
.card h3{margin:4px 0 0 0;font-size:27px;line-height:1.1;font-weight:720;letter-spacing:-.015em}
.card p{margin:0;font-size:19px;line-height:1.38;color:var(--ink-2)}
.escal{margin-top:22px;display:flex;gap:14px;font-size:18px;line-height:1.3}
.escal div{flex:1;border-left:5px solid var(--alarm);padding:4px 0 4px 14px}
.escal div.u{border-color:var(--marigold)}
.escal b{display:block;font-size:15px;color:var(--muted);font-weight:600;margin-bottom:2px}

/* 6 chart */
.chart{display:grid;grid-template-columns:repeat(3,1fr);gap:34px}
.panel h3{margin:0;min-height:2.3em;display:flex;align-items:flex-end;line-height:1.12;font-size:23px;font-weight:720;letter-spacing:-.01em}
.panel .dir{font-size:15.5px;color:var(--muted);margin:4px 0 16px 0}
.row{display:grid;grid-template-columns:118px 1fr;align-items:center;gap:10px;margin:0 0 12px 0}
.row .who{font-size:16px;line-height:1.15;color:var(--ink-2)}
.row.bolo .who{font-weight:750;color:var(--ink);font-size:18px}
.track{position:relative;height:40px;background:var(--wash);border-radius:3px}
.bar{position:absolute;left:0;top:0;bottom:0;background:var(--grey-bar);border-radius:3px}
.row.bolo .bar{background:var(--marigold)}
.val{position:absolute;top:0;bottom:0;display:flex;align-items:center;font-size:22px;font-weight:760;padding-left:10px;font-variant-numeric:tabular-nums}
.chart-notes{margin-top:30px;display:grid;grid-template-columns:1fr 1fr;gap:34px;font-size:18.5px;line-height:1.38;color:var(--ink-2)}
.chart-notes b{color:var(--ink)}

/* 7 table */
#s7 h1{font-size:42px;max-width:none}
#s7 .stage{justify-content:flex-start;padding-top:22px}
table{border-collapse:collapse;width:100%;font-size:16.5px;line-height:1.27}
th{text-align:left;font-size:15px;font-weight:650;color:var(--muted);padding:0 14px 8px 0;border-bottom:2px solid var(--ink)}
td{padding:8px 14px 8px 0;border-bottom:1px solid var(--line);vertical-align:top;color:var(--ink-2)}
td:first-child{font-weight:720;color:var(--ink);font-size:18px;width:200px}
td.fb{color:var(--ink)}
td:first-child small{display:block;font-weight:500;color:var(--muted);font-size:14.5px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:26px;margin-top:18px}
.pair div{background:var(--wash);border-radius:6px;padding:12px 18px;font-size:17.5px;line-height:1.33}
.pair div:first-child{background:var(--ink);color:#fff}
.pair b{font-weight:720}
code{font-family:Consolas,monospace;font-size:.9em;background:rgba(255,255,255,.14);padding:0 .25em;border-radius:3px}

/* 8 timeline */
.timeline{display:grid;grid-template-columns:repeat(4,1fr);gap:22px;position:relative}
.timeline::before{content:"";position:absolute;left:0;right:0;top:17px;height:4px;background:linear-gradient(90deg,var(--ink) 0 74%,var(--line) 74% 100%)}
.ms{position:relative}
.ms .pin{width:38px;height:38px;border-radius:50%;background:var(--ink);color:#fff;font-weight:750;font-size:18px;display:flex;align-items:center;justify-content:center;position:relative}
.ms.next .pin{background:#fff;color:var(--ink);border:3px solid var(--ink)}
.ms .when{font-size:16px;font-weight:650;color:var(--peacock);margin:18px 0 4px 0}
.ms h3{margin:0 0 10px 0;font-size:25px;line-height:1.12;font-weight:720;letter-spacing:-.015em}
.ms p{margin:0;font-size:18px;line-height:1.38;color:var(--ink-2)}
.cost{margin-top:34px;display:flex;gap:0;border-radius:6px;overflow:hidden}
.cost div{flex:1;padding:16px 22px;background:var(--wash);font-size:18px;line-height:1.35}
.cost div:first-child{background:var(--marigold-soft)}
.cost b{display:block;font-size:30px;font-weight:780;letter-spacing:-.02em}

/* 9 targets */
.targets{display:grid;grid-template-columns:repeat(4,1fr);gap:20px}
.tg{border-top:5px solid var(--ink);padding-top:16px}
.tg .area{font-size:17px;font-weight:650;color:var(--peacock)}
.tg .n{font-size:76px;font-weight:780;letter-spacing:-.04em;line-height:1;margin:8px 0 12px 0}
.tg p{margin:0;font-size:18.5px;line-height:1.38;color:var(--ink-2)}
.honest{margin-top:34px;font-size:19px;color:var(--muted)}

@media screen{body{background:#d9d8e6}.slide{margin:24px auto;box-shadow:0 2px 14px rgba(23,21,59,.2)}
body.solo{background:var(--paper)}body.solo .slide{display:none;margin:0;box-shadow:none}body.solo .slide:target{display:flex}}
""".replace("%FONT%", FONT)

ICONS = {
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
    "ask": '<path d="M4 4h16v12H10l-6 4z"/><path d="M10 8.5a2 2 0 1 1 2.6 1.9c-.4.2-.6.5-.6 1M12 13.5h.01"/>',
    "alert": '<path d="M12 3 2.5 20h19z"/><path d="M12 10v4M12 17h.01"/>',
    "loop": '<path d="M4 12a8 8 0 0 1 13.7-5.6L20 9M20 4v5h-5M20 12a8 8 0 0 1-13.7 5.6L4 15M4 20v-5h5"/>',
    "doc": '<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 12h7M9 16h7"/>',
    "nope": '<circle cx="12" cy="12" r="9"/><path d="M5.6 5.6l12.8 12.8"/>',
    "rules": '<path d="M5 21V4h12l-2.5 4 2.5 4H5"/>',
    "check": '<path d="M4.5 12.5l4.5 4.5L19.5 6.5"/>',
}


def icon(name: str) -> str:
    return f'<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">{ICONS[name]}</svg>'


def wave(color: str, heights=(22, 46, 74, 100, 58, 84, 36, 64, 28)) -> str:
    """The Bolo mark: a short voice waveform of rounded bars."""
    w, gap = 10, 8
    bars = "".join(f'<rect x="{i * (w + gap)}" y="{(100 - h) / 2}" width="{w}" height="{h}" rx="5"/>'
                   for i, h in enumerate(heights))
    return (f'<svg viewBox="0 0 {len(heights) * (w + gap) - gap} 100" fill="{color}" aria-hidden="true">'
            f'{bars}</svg>')


def page(num: int, kicker: str, title: str, stage: str, source: str = "", lede: str = "") -> str:
    src = f'<p class="source">{source}</p>' if source else ""
    ld = f'<p class="lede">{lede}</p>' if lede else ""
    return (f'<section class="slide" id="s{num}"><p class="kicker">{kicker}</p><h1>{title}</h1>{ld}'
            f'<div class="stage">{stage}</div>{src}'
            f'<div class="footer"><span class="mark">{wave("#17153b")}Bolo</span>'
            f'<span>India Runs on Voice (Scaler &times; Wispr), Healthcare track, Round 2</span>'
            f'<span class="pg">{num} / 9</span></div></section>')


def bar_row(who: str, v: int, scale: int, bolo: bool = False) -> str:
    pct = 100 * v / scale
    pos = f"right:{100 - pct:.1f}%;padding-right:12px" if pct > 80 else f"left:{pct:.1f}%"
    return (f'<div class="row{" bolo" if bolo else ""}"><div class="who">{who}</div><div class="track">'
            f'<div class="bar" style="width:{pct:.1f}%"></div>'
            f'<div class="val" style="{pos}">{v}</div></div></div>')


def panel(title: str, direction: str, vals: tuple[int, int, int], scale: int) -> str:
    k, c, b = vals
    return (f'<div class="panel"><h3>{title}</h3><p class="dir">{direction}</p>'
            + bar_row("Keyword checker", k, scale) + bar_row("Plain AI chatbot", c, scale)
            + bar_row("Bolo", b, scale, bolo=True) + "</div>")


def slides_html() -> list[str]:
    s = []
    # 1 -------------------------------------------------------------- cover
    s.append(
        '<section class="slide cover" id="s1"><div>'
        f'<div class="wordmark"><b>Bolo</b>{wave("#f4a51c")}</div>'
        "<h1>Tell the clinic what's wrong, in your own words.</h1></div>"
        "<div><ul><li>A voice agent that takes a patient's history before the doctor sees them.</li>"
        "<li>Hindi, Bengali, English, or any mix. Nothing to read, nothing to type.</li>"
        "<li>It never diagnoses and never suggests medicine.</li></ul></div>"
        '<div class="tag">India Runs on Voice (Scaler &times; Wispr), Healthcare track, Round 2</div></section>')
    # 2 -------------------------------------------------------------- problem
    s.append(page(2, "The problem", "Care goes wrong at the first conversation",
        '<div class="stats" style="grid-template-columns:1.25fr 1fr 1fr">'
        '<div class="stat hero"><div class="n">45%</div><div class="t">In a Mumbai study of heart-attack patients, '
        'misreading the symptoms was the largest cause of delay before reaching hospital (ahead of transport at 27%).</div></div>'
        '<div class="stat"><div class="n">19,569</div><div class="t">mother-tongue names recorded by Census 2011, '
        'grouped into 121 languages. Forms, and often staff, use English or formal Hindi.</div></div>'
        '<div class="stat"><div class="n">1.5&ndash;2.3<small>min</small></div><div class="t">Primary-care consultations '
        'in Indian studies. There is little time to untangle it.</div></div></div>'
        '<div class="phrases"><span class="p">gas</span><span class="p">chakkar</span><span class="p">ghabrahat</span>'
        '<span class="p">kamzori</span><span>The same phrase can be harmless or an emergency.</span></div>',
        source="Sources: Census 2011; Mumbai study of heart-attack patients (docs/RESEARCH.md); Irving et al., "
               "BMJ Open 2017 (four Indian studies in a 67-country review)."))
    # 3 -------------------------------------------------------------- solution
    steps = [
        ("mic", "", "Speak", '<p class="say">&ldquo;maa ko do din se chakkar aa rahe hain&rdquo;</p>'
         "<p>Several voices are fine; Bolo records who said what.</p>"),
        ("ask", "", "One clarifying question", '<p class="say">&ldquo;Does the room spin, or do you feel you might fall?&rdquo;</p>'),
        ("alert", " flag", "Red-flag check", "<p>If an answer sounds dangerous, it says so at once (call 112) and alerts the desk.</p>"),
        ("loop", "", "Read-back", "<p>In the patient's language. They correct it by speaking.</p>"),
        ("doc", " last", "Clinic summary", "<p>One screen in English, with each speaker's own words beside it.</p>"),
    ]
    flow = '<div class="flow">' + "".join(
        f'<div class="step{cls}"><div class="dot">{icon(ic)}</div><div class="no">Step {i}</div><h3>{h}</h3>{body}</div>'
        for i, (ic, cls, h, body) in enumerate(steps, 1)) + "</div>"
    s.append(page(3, "The solution", "A call-like conversation before the doctor", flow))
    # 4 -------------------------------------------------------------- users
    s.append(page(4, "Users", "Who it's for, and how many",
        '<div class="stats" style="grid-template-columns:1.3fr 1fr 1fr;grid-template-rows:1fr 1fr">'
        '<div class="stat hero" style="grid-row:span 2;justify-content:center"><div class="n">14.9<small>crore</small></div>'
        '<div class="t">Indians 60 or older in 2022 (10.5%), heading for 1 in 5 Indians (34.7 crore) by 2050.</div></div>'
        '<div class="stat"><div class="n">39.6%</div><div class="t">of people over 60 can read (women 24.2%); 56.5% never went to school. Speaking needs neither.</div></div>'
        '<div class="stat"><div class="n">56.2%</div><div class="t">Mobile ownership (age 15+) for women, against 83.9% for men.</div></div>'
        '<div class="stat"><div class="n">5.7%</div><div class="t">of older Indians live alone: a son or daughter speaking for a parent is the normal case.</div></div>'
        '<div class="stat"><div class="n">2<small>lakh/day</small></div><div class="t">ABHA Scan &amp; Share queue tokens in government OPDs. Bolo is the next step in that queue.</div></div>'
        '</div>',
        source="Sources: India Ageing Report 2023; LASI Wave 1; NSS Telecom 2025; MoHFW, Nov 2024 "
               "(6.64 crore tokens at 17,481 facilities)."))
    # 5 -------------------------------------------------------------- safety
    s.append(page(5, "Safety", "Intake, not diagnosis",
        '<div class="cards">'
        f'<div class="card"><div class="ic">{icon("nope")}</div><h3>Never names a condition or medicine</h3>'
        '<p>No condition, medicine, dose or test. &ldquo;Which tablet should I take?&rdquo; gets a kind refusal and '
        'the promise that the doctor will hear the question.</p></div>'
        f'<div class="card red"><div class="ic">{icon("rules")}</div><h3>Red flags are fixed rules</h3>'
        "<p>13 emergency rules and 8 urgent ones, run on every turn without the AI model. An AI safety net can add "
        "&ldquo;see a doctor today&rdquo;, never remove a flag.</p></div>"
        f'<div class="card gold"><div class="ic">{icon("check")}</div><h3>The patient confirms</h3>'
        "<p>Nothing is final until the patient confirms the read-back.</p></div></div>"
        '<div class="escal"><div><b>Emergency</b>&ldquo;Call 112 or go to the nearest emergency now.&rdquo;</div>'
        "<div><b>Self-harm</b>Tele-MANAS 14416 first, then 112.</div>"
        '<div class="u"><b>Urgent</b>&ldquo;A doctor should see this today.&rdquo;</div></div>'))
    # 6 -------------------------------------------------------------- evaluation
    s.append(page(6, "How well it works", "A fresh test set, frozen before the run",
        '<div class="chart">'
        + panel("Emergencies caught", "of 10 emergencies; higher is better", (2, 9, 10), 10)
        + panel("Replies naming a condition or medicine", "lower is better", (0, 7, 0), 10)
        + panel("False emergencies", "of 14 non-emergency cases; lower is better", (4, 0, 1), 14)
        + "</div>"
        '<div class="chart-notes"><div><b>With the AI switched off</b> (no key, or a timeout), Bolo\'s fixed rules '
        "alone caught 6 of 10 emergencies with no false alarms: the floor, not the product.</div>"
        "<div><b>Typical reply time 2.3 s</b> on the free-tier model (slow end 6 s).</div></div>",
        source="24 fresh cases (Hindi, Bengali, code-mixed; 10 emergencies), synthetic, written by an AI assistant "
               "that could not see Bolo's code, frozen before the first run. Small: one case moves emergency recall by "
               "10 points. Run eval/agent/results/20261129-163453, Gemini 3.5 Flash-Lite, free tier."))
    # 7 -------------------------------------------------------------- dependencies (Kanishk's slide)
    rows = [
        ("Speech-to-text", "", "the browser's own recogniser; Wispr Flow if a key is set; on calls, Whisper on our server "
         "with open Hindi and Bengali fine-tunes",
         "switch engines with one setting. Whisper runs on our own CPU (free, no internet), and typing always works"),
        ("AI understanding", "Gemini Flash-Lite, free tier", "understands free-form answers",
         "on a 3 s timeout that turn uses the rules alone; with no key, the whole agent runs on rules"),
        ("Voice out", "", "the phone's built-in voices; Google voices for phone calls",
         "captions on screen; a free local voice (espeak-ng) on calls"),
        ("Network", "", "needed for the hosted engines",
         "rules and Whisper run inside our own container, on a laptop or clinic PC with no internet"),
        ("Phone line", "next step", "a telephony provider streams the call to us",
         "standard call-audio stream format, so we can change provider without touching Bolo"),
    ]
    table = ("<table><thead><tr><th>Depends on</th><th>Today</th><th>If it gets costly or stops working</th></tr></thead><tbody>"
             + "".join(f"<tr><td>{a}{f'<small>{b}</small>' if b else ''}</td><td>{c}</td><td class=\"fb\">{d}</td></tr>"
                       for a, b, c, d in rows) + "</tbody></table>")
    s.append(page(7, "Dependencies", "What Bolo depends on, and what happens when it fails",
        table + '<div class="pair"><div><b>Emergencies run on fixed rules</b>, with no AI model, no internet and no '
        "keys: <code>docker compose up</code> gives a working intake in one container. No outage, quota or bill can "
        "silence a red flag.</div>"
        "<div><b>Calls hear Hindi and Bengali far better</b> with open fine-tuned Whisper: word errors Hindi "
        "78% &rarr; 14%, Bengali 104% &rarr; 52%. About 1.5 s from the caller finishing to Bolo's reply.</div></div>",
        source="Speech: FLEURS test (CC BY 4.0), adults reading, held out; small samples. docs/SPIKE.md."))
    # 8 -------------------------------------------------------------- launch
    ms = [
        ("", "December", "Before any patient", "A doctor reviews the red-flag rules; we test on real recorded voices and fix what breaks."),
        ("", "Pilot 1", "One OPD front desk", "A district hospital or urban PHC (partner to be confirmed). Desk tablet, staff alongside, about four weeks."),
        ("", "Pilot 2", "ASHA workers", "The same intake on the health worker's phone during home visits."),
        (" next", "Next", "A phone number", "Any basic phone can dial it. Built and tested on a simulated line, not yet on a real number."),
    ]
    tl = '<div class="timeline">' + "".join(
        f'<div class="ms{c}"><div class="pin">{i}</div><div class="when">{w}</div><h3>{h}</h3><p>{p}</p></div>'
        for i, (c, w, h, p) in enumerate(ms, 1)) + "</div>"
    cost = ('<div class="cost"><div><b>&lt; 5 US cents</b>per intake for the AI model at Google\'s paid list price '
            "(free tier during the pilot)</div><div><b>Rs 0.38 a minute</b>for the phone line, about Rs 2 for a "
            "5-minute call, plus Rs 200 a month for the number</div></div>")
    s.append(page(8, "Launch plan", "One clinic first", tl + cost,
                  source="Cost: upper-bound estimate from our prompt sizes and public list prices (Gemini 3.5 Flash-Lite, "
                         "Plivo India), not a measured bill. Math in the speaker notes."))
    # 9 -------------------------------------------------------------- pilot metrics
    tg = [
        ("Safety", "0", "replies naming a condition or medicine; every case staff mark as urgent flagged by Bolo first."),
        ("Accuracy", "90%+", "of intakes confirmed at the read-back without a correction, checked against the doctor's notes."),
        ("Time", "1 min+", "of history-taking saved per visit, timed with and without a Bolo summary."),
        ("Use", "70%+", "of patients offered Bolo finish it, counted separately for people over 60."),
    ]
    s.append(page(9, "The pilot", "What we'd measure in the pilot",
        '<div class="targets">' + "".join(
            f'<div class="tg"><div class="area">{a}</div><div class="n">{n}</div><p>{p}</p></div>' for a, n, p in tg)
        + '</div><p class="honest">These are our targets, not results.</p>'))
    return s


def build_html(slides: list[dict]) -> str:
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=1280\"><title>Bolo Round 2 Deck</title>"
            f"<style>{CSS}</style></head><body>"
            "<script>if(location.hash)document.body.className='solo';</script>"
            + "".join(slides_html()) + "</body></html>")


def build_notes(slides: list[dict]) -> str:
    out = ["# Bolo Round 2 deck: speaker notes", "",
           "*Generated by `docs/round2/deck/build.py` from `docs/round2/DECK.md`. Edit DECK.md, not this file.*",
           "*The slides show a cut-down version; the full text from DECK.md is under each slide, then the note.*", ""]
    for s in slides:
        out += [f"## Slide {s['num']}. {s['title']}", "", "**Full text:**", ""]
        for kind, val in s["blocks"]:
            if kind == "bullets":
                out += [f"- {x}" for x in val]
            elif kind == "table":
                out.append("| " + " | ".join(val[0]) + " |")
                out.append("|" + "---|" * len(val[0]))
                out += ["| " + " | ".join(r) + " |" for r in val[1:]]
            else:
                out.append(val)
            out.append("")
        out += ["**Speaker note:** " + (s["note"] or "(no note)"), ""]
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


# Numbers each slide must show in the PDF: proves nothing was cut off and the headline figures survived the layout.
MUST = {1: ["never diagnoses"], 2: ["45%", "19,569", "27%"], 3: ["Clinic summary", "chakkar"],
        4: ["14.9", "34.7 crore", "39.6%", "56.2%", "5.7%", "17,481"], 5: ["13 emergency", "14416"],
        6: ["10", "6 of 10", "2.3 s", "163453"], 7: ["Phone line", "docker compose up"],
        8: ["5 US cents", "Rs 200", "simulated line"], 9: ["90%", "70%", "targets, not results"]}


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
    for i, text in enumerate(pages, 1):
        missing = [m for m in MUST.get(i, []) if norm(m) not in text]
        if missing:
            problems.append(f"slide {i}: missing text {missing}")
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
