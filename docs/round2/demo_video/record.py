"""[R] S5: record the fallback Round 2 demo video from the REAL running app (docs/round2/DEMO_SCRIPT.md).

What is real: the app (docker compose), the intake agent (with Gemini when GEMINI_API_KEY is set), server-side
speech recognition (Whisper on the /call screen), the desk view and its emergency alert.
What is synthetic: the patient voices (edge-tts, make_audio.py), lines written by the team. Bolo's voice is
re-synthesised with gTTS: the browser's speechSynthesis can't be recorded, so for the recording the page's
speechSynthesis is replaced by a shim that plays gTTS audio of exactly the text the app asked it to speak.

How audio reaches the app: an init script replaces navigator.mediaDevices.getUserMedia with a MediaStream fed by a
WebAudio graph; the recorder plays each patient WAV into it when the call screen says it is listening. The app's own
AudioWorklet then streams it to the server (/ws/call) exactly as it would a microphone, and Whisper transcribes it.
(The main screen `/` uses the browser's Web Speech API without a Wispr key; Google's recogniser returned no results
for fake-microphone audio in an automated Chrome, so all scenes use /call, whose speech path is on our server.)

    docker compose up --build -d                      # with GEMINI_API_KEY in .env
    python docs/round2/demo_video/make_audio.py
    python docs/round2/demo_video/record.py           # record all scenes, then build the MP4
    python docs/round2/demo_video/record.py --scenes 3 --no-build   # dry run of one scene, prints the dialogue
    python docs/round2/demo_video/record.py --build-only            # re-edit from the last recording
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "outputs" / "demo"
AUDIO = OUT / "audio"
RUN = OUT / "run"
TTS_CACHE = OUT / "bolo_tts"
BASE = "http://localhost:8000"
W, H, PH = 1280, 720, 600        # frame, frame height, page height (the rest is the caption band)
FINAL = OUT / "Bolo_Round2_demo_fallback.mp4"
DISCLOSURE = "Real app, recorded automatically. Patient voices are synthetic (text-to-speech), lines written by the team."
DISCLOSURE2 = "Bolo's voice re-synthesised for the recording (gTTS, played at 1.2x) from the exact text the app spoke."

# Scenes: language on /call, and how the patient answers each of Bolo's questions. Bolo's question is recognised by
# which fixed line of agent/lines.json it contains; the patient's answer is a line id from make_audio.py ("stop" ends).
# Answering by question (not by a fixed order) keeps the scene honest when the agent asks in a different order.
SCENES = {
    1: {"lang": "hi", "who": "Daughter", "title": "Scene 1 · A daughter calls about her mother (Hindi)",
        "answers": {"greet": "s1_open", "d_I_chakkar": "s1_spin", "q_age": "s1_age", "unclear_age": "s1_age",
                    "q_duration": "s1_dur", "unclear_duration": "s1_dur", "q_fix": "s1_fix",
                    "q_other": "s1_no", "q_conditions": "s1_no", "q_medicines": "s1_no",
                    "readback": ["s1_corr", "s1_yes"], "done": "stop"}},
    2: {"lang": "bn", "who": "Caregiver (son)", "title": "Scene 2 · Same app, Bengali",
        "answers": {"greet": "s2_open", "q_age": "s2_age", "unclear_age": "s2_age",
                    "q_other": "s2_no", "q_conditions": "s2_no", "q_medicines": "s2_no",
                    "readback": ["s2_yes"], "done": "stop"}},
    3: {"lang": "hi", "who": "Son", "title": "Scene 3 · A phone-style call, and an emergency",
        "answers": {"greet": "s3_gas", "d_I_gas": "s3_sweat", "esc_": "stop"}},
}
MAX_TURNS = 14
BOLO_RATE = 1.2   # gTTS Hindi/Bengali is slow; played 1.2x (pitch kept) in the page and in the mix


INIT_JS = r"""
(() => {
  const ev = (o) => { try { window.__ev && window.__ev(Object.assign({t: Date.now(), page: location.pathname}, o)); } catch (e) {} };
  // ---- microphone: a MediaStream the recorder plays patient WAVs into (nothing goes to the speakers) ----
  let mctx = null, mdest = null;
  const ensure = () => { if (!mctx) { mctx = new AudioContext({ sampleRate: 48000 }); mdest = mctx.createMediaStreamDestination(); } };
  if (navigator.mediaDevices) navigator.mediaDevices.getUserMedia = async () => { ensure(); await mctx.resume(); return mdest.stream; };
  window.__mic = async (url, id) => {
    ensure(); await mctx.resume();
    const ab = await mctx.decodeAudioData(await (await fetch(url)).arrayBuffer());
    const s = mctx.createBufferSource(); s.buffer = ab; s.connect(mdest);
    s.start(); ev({ k: "mic_start", id, dur: ab.duration });
    return ab.duration;
  };
  // ---- speech out: speechSynthesis shim that plays gTTS audio of the exact text (recordable) ----
  class Utt { constructor(t) { this.text = t; this.lang = ""; this.voice = null; this.rate = 1; this.pitch = 1;
                               this.onstart = null; this.onend = null; this.onerror = null; } }
  window.SpeechSynthesisUtterance = Utt;
  const voices = [{ name: "gTTS hi", lang: "hi-IN" }, { name: "gTTS bn", lang: "bn-IN" }, { name: "gTTS en", lang: "en-IN" }];
  let cur = null;
  const synth = {
    speaking: false, pending: false, paused: false, onvoiceschanged: null, getVoices: () => voices,
    addEventListener() {}, removeEventListener() {}, pause() {}, resume() {},
    cancel() { if (cur) { const c = cur; cur = null; c.a.pause(); ev({ k: "tts_end", id: c.id, cancelled: true }); c.u.onend && c.u.onend(); } },
    speak(u) {
      if (cur) this.cancel();
      const id = Math.random().toString(36).slice(2, 10);
      const a = new Audio("/__tts?" + new URLSearchParams({ text: u.text, lang: u.lang || "hi-IN" }));
      a.playbackRate = __RATE__; a.preservesPitch = true;
      const me = { a, u, id }; cur = me;
      // onstart fires at once, as a local browser voice would; the audio itself starts when gTTS has answered.
      ev({ k: "tts_req", id, text: u.text, lang: u.lang });
      u.onstart && u.onstart();
      let started = false;
      a.onplaying = () => { if (started) return; started = true; ev({ k: "tts_start", id, text: u.text, lang: u.lang }); };
      a.onended = () => { if (cur === me) { cur = null; ev({ k: "tts_end", id }); u.onend && u.onend(); } };
      a.onerror = () => { if (cur === me) { cur = null; ev({ k: "tts_err", id }); u.onerror && u.onerror(); } };
      a.play().catch(() => {});
    },
  };
  Object.defineProperty(window, "speechSynthesis", { value: synth, configurable: true });
  // ---- desk: note when an emergency card starts flashing ----
  if (location.pathname.startsWith("/desk")) {
    const seen = new Set();
    const obs = () => new MutationObserver(() => {
      document.querySelectorAll(".pt.emergency.new").forEach((c) => {
        const k = c.querySelector(".meta") ? c.querySelector(".meta").textContent.slice(0, 8) : "x";
        if (!seen.has(k)) { seen.add(k); ev({ k: "desk_flash", sid: k }); }
      });
    }).observe(document.body, { childList: true, subtree: true });
    if (document.body) obs(); else document.addEventListener("DOMContentLoaded", obs);
  }
})();
"""


# ------------------------------------------------------------------ Bolo voice (gTTS)
def bolo_tts(text: str, lang: str) -> Path:
    from gtts import gTTS
    l = (lang or "hi").split("-")[0]
    l = l if l in ("hi", "bn", "en") else "hi"
    p = TTS_CACHE / f"{hashlib.sha1(f'{l}|{text}'.encode()).hexdigest()[:16]}.mp3"
    if not p.exists():
        TTS_CACHE.mkdir(parents=True, exist_ok=True)
        for attempt in range(3):
            try:
                gTTS(text, lang=l, tld="co.in").save(str(p))
                break
            except Exception:
                time.sleep(1 + attempt)
    return p


# ------------------------------------------------------------------ helpers
def roman(text: str) -> str:
    """Romanise Devanagari/Bengali for terminal output and captions (never print Indic script)."""
    from indic_transliteration import sanscript
    t = sanscript.transliterate(text, sanscript.DEVANAGARI, sanscript.ITRANS)
    t = sanscript.transliterate(t, sanscript.BENGALI, sanscript.ITRANS)
    return t.encode("ascii", "replace").decode()


def http_json(path: str, data: dict | None = None):
    req = urllib.request.Request(BASE + path, data=json.dumps(data).encode() if data else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def session_log(sid: str) -> list[dict]:
    r = subprocess.run(["docker", "compose", "exec", "-T", "bolo", "cat", f"/bolo/outputs/sessions/{sid}.jsonl"],
                       cwd=ROOT, capture_output=True, timeout=30)
    return [json.loads(l) for l in r.stdout.decode("utf-8").splitlines() if l.strip()]


def wav_dur(p: Path) -> float:
    with wave.open(str(p)) as w:
        return w.getnframes() / w.getframerate()


def ffprobe_dur(p: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


# ------------------------------------------------------------------ recording
def record_scene(pw, n: int, scene4: bool = False) -> dict:
    """Record one scene: /call (left) + /desk (right), each 640x600. Returns the scene log."""
    d = RUN / (f"scene{n}" if not scene4 else "scene4")
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    events: list[dict] = []
    lock = threading.Lock()

    browser = pw.chromium.launch(channel="chrome", headless=True, args=["--autoplay-policy=no-user-gesture-required"])
    pw_w = W if scene4 else W // 2
    ctx = browser.new_context(viewport={"width": pw_w, "height": PH}, record_video_dir=str(d),
                              record_video_size={"width": pw_w, "height": PH}, device_scale_factor=1)
    ctx.add_init_script(INIT_JS.replace("__RATE__", str(BOLO_RATE)))

    def on_ev(o):
        with lock:
            events.append(o)
    ctx.expose_function("__ev", on_ev)

    def tts_route(route):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(route.request.url).query)
        p = bolo_tts(q.get("text", [""])[0], q.get("lang", ["hi-IN"])[0])
        route.fulfill(path=str(p), content_type="audio/mpeg") if p.exists() else route.abort()
    ctx.route("**/__tts?*", tts_route)
    ctx.route("**/__mic/*", lambda route: route.fulfill(path=str(AUDIO / route.request.url.rsplit("/", 1)[1]),
                                                         content_type="audio/wav"))
    log = {"scene": n if not scene4 else 4, "pages": {}, "events": events}

    if scene4:
        desk = ctx.new_page(); log["pages"]["desk"] = {"t0": time.time() * 1000}
        desk.goto(BASE + "/desk"); desk.wait_for_timeout(6500)
        desk.mouse.wheel(0, 400); desk.wait_for_timeout(4500)
        log["t_end"] = time.time() * 1000
        vids = {"desk": desk.video}
        ctx.close(); browser.close()
        log["videos"] = {k: str(Path(v.path()).name) for k, v in vids.items()}
        (d / "log.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
        return log

    sc = SCENES[n]
    call = ctx.new_page(); log["pages"]["call"] = {"t0": time.time() * 1000}
    desk = ctx.new_page(); log["pages"]["desk"] = {"t0": time.time() * 1000}
    desk.goto(BASE + "/desk")
    call.goto(BASE + "/call")
    call.click(f'.langs button[data-lang="{sc["lang"]}"]')
    call.click("#cc")                                    # show the call's own captions
    call.wait_for_timeout(1500)
    t_start = time.time() * 1000
    events.append({"t": t_start, "k": "call_click"})
    call.click("#callbtn")

    def state():
        return call.evaluate("document.getElementById('phone').dataset.state")

    def wait_listening(timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            if state() == "listening":
                return True
            if state() == "ended":
                return False
            call.wait_for_timeout(100)
        return False

    n_readback, prev_lid = 0, None
    for _ in range(MAX_TURNS):
        if not wait_listening():
            print(f"[R] scene {n}: call not listening (state {state()})", flush=True)
            break
        said = [e for e in events if e.get("k") == "tts_req"]
        last = said[-1]["text"] if said else ""
        keys = [k for _p, k, _en in match_lines(last)]
        lid = None
        for k in reversed(keys):                       # the question is usually the last line in a reply
            for prefix, ans in sc["answers"].items():
                if k.startswith(prefix):
                    if isinstance(ans, list):
                        ans = ans[min(n_readback, len(ans) - 1)]; n_readback += 1
                    lid = ans
                    break
            if lid:
                break
        if lid is None and not keys and prev_lid:
            lid = prev_lid    # the app's own "sorry, please say that again" (agent slow/unreachable): say it again
        if lid is None:
            print(f"[R] scene {n}: no scripted answer for Bolo's line {keys} '{roman(last)[:80]}'", flush=True)
            break
        if lid == "stop":
            break
        events.append({"t": time.time() * 1000, "k": "answer", "id": lid, "to": keys})
        prev_lid = lid
        call.wait_for_timeout(700)
        call.evaluate("([u, id]) => window.__mic(u, id)", [f"/__mic/{lid}.wav", lid])
        call.wait_for_timeout(int(wav_dur(AUDIO / f"{lid}.wav") * 1000))
        end = time.time() + 30                           # wait for the server to finish the turn
        while time.time() < end and state() == "listening":
            call.wait_for_timeout(100)
    # let the last reply play out (and the desk alert flash), then acknowledge an emergency on the desk
    if n == 3:
        end = time.time() + 60
        while time.time() < end and not any(e.get("k") == "tts_end" and not e.get("cancelled") and
                                            e.get("t", 0) > max([x["t"] for x in events if x.get("k") == "mic_start"], default=0)
                                            for e in events):
            call.wait_for_timeout(200)
        call.wait_for_timeout(1500)
        btn = desk.locator(".pt.emergency.new button").first
        if btn.count():
            events.append({"t": time.time() * 1000, "k": "desk_ack"})
            btn.click()
        call.wait_for_timeout(2500)
    else:
        call.wait_for_timeout(2500)
    log["t_end"] = time.time() * 1000
    log["call_captions"] = call.evaluate("Array.from(document.querySelectorAll('#captions .cap')).map(c => [c.className, c.firstChild ? c.firstChild.textContent : ''])")
    try:
        rows = http_json("/api/desk")["sessions"]
        mine = [r for r in rows if r["started"] * 1000 >= t_start - 2000]
        log["session_id"] = mine[0]["session_id"] if mine else None
    except Exception as e:
        log["session_id"] = None
        print(f"[R] desk read failed: {e}")
    vids = {"call": call.video, "desk": desk.video}
    ctx.close(); browser.close()
    log["videos"] = {k: str(Path(v.path()).name) for k, v in vids.items()}
    if log["session_id"]:
        log["turns"] = session_log(log["session_id"])
    (d / "log.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    return log


def print_dialogue(log: dict) -> None:
    print(f"\n[R] ---- scene {log['scene']} session {log.get('session_id')}")
    for t in log.get("turns", []):
        rq, rs = t["request"], t["response"]
        if rq.get("transcript"):
            print(f"  heard : {roman(rq['transcript'].get('text', ''))}   ({rq['transcript'].get('stt_engine')})")
        esc = rs.get("escalation") or {}
        print(f"  bolo  : [{rs.get('action')}] {rs['say'].get('text_roman') or roman(rs['say'].get('text', ''))}"
              + (f"   ESCALATION {esc.get('level')} {[(f.get('id')) for f in rs.get('red_flags') or []]}" if esc else ""))
    flashes = [e for e in log["events"] if e.get("k") == "desk_flash"]
    print(f"  desk flashes: {len(flashes)}; agent ms: {[t.get('agent_ms') for t in log.get('turns', [])]}")


def _skel(t: str) -> str:
    t = t.lower().replace("chh", "ch").replace("sh", "s").replace("kh", "k").replace("ph", "f").replace("w", "v")
    return re.sub(r"[aeiouy]", "", re.sub(r"[^a-z]", "", t))


def check_take(log: dict) -> list[str]:
    """Problems that make a take unusable. Found in dry runs: the agent's Gemini read-back sometimes has a garbled
    native-script summary (spoken and shown) while its text_roman is fine. The video captions use text_roman, so
    such a take would show a sensible caption over nonsense speech: retake instead (and see the report)."""
    from difflib import SequenceMatcher
    probs = []
    for t in log.get("turns", []):
        rs = t["response"]
        if rs.get("action") != "confirm":
            continue
        nat, rom = roman(rs["say"].get("text", "")), rs["say"].get("text_roman") or ""
        part = lambda x: x.split(":", 1)[-1].rsplit("?", 1)[0]
        score = SequenceMatcher(None, _skel(part(nat)), _skel(part(rom))).ratio()
        if score < 0.7:
            probs.append(f"scene {log['scene']} turn {rs.get('turn')}: read-back native text doesn't match its "
                         f"romanised copy (similarity {score:.2f}): '{nat[:80]}' vs '{rom[:80]}'")
    flow = {1: "done", 2: "done", 3: "escalate"}.get(log["scene"])
    if flow and not any(t["response"].get("action") == flow for t in log.get("turns", [])):
        probs.append(f"scene {log['scene']}: never reached '{flow}'")
    return probs


def restart_app() -> None:
    subprocess.run(["docker", "compose", "restart", "bolo"], cwd=ROOT, capture_output=True, timeout=180)
    for _ in range(90):
        try:
            http_json("/v1/health"); break
        except Exception:
            time.sleep(2)
    time.sleep(25)     # Whisper warms up in the background after start


# ------------------------------------------------------------------ build
_LINES = None


def lines_index() -> list[tuple[re.Pattern, str, str]]:
    """(regex of the native text, key, English) for every fixed line in agent/lines.json (hi and bn)."""
    global _LINES
    if _LINES is None:
        lines = json.loads((ROOT / "agent" / "lines.json").read_text(encoding="utf-8"))
        _LINES = []
        for k, v in lines.items():
            if not isinstance(v, dict) or "en" not in v:
                continue
            for l in ("hi", "bn"):
                nat = v.get(l)
                if isinstance(nat, str) and nat.strip():
                    nat = re.sub(r"(?<=\d) (?=\d)", "", nat)
                    pat = re.sub(r"\\{[a-z_]+\\}", "(.+?)", re.escape(nat.strip()))
                    _LINES.append((re.compile(pat, re.S), k, re.sub(r"\{[a-z_]+\}", "...", v["en"])))
    return _LINES


def match_lines(text: str) -> list[tuple[int, str, str]]:
    """Fixed lines found in a reply, in order: [(position, key, English)]."""
    found = []
    text = re.sub(r"(?<=\d) (?=\d)", "", text or "")   # "1 1 2" (spaced for speech) -> "112"
    cands = []
    for pat, k, en in lines_index():
        m = pat.search(text)
        if m:
            cands.append((m.start(), len(m.group(0)), k, en))
    for c in sorted(cands, key=lambda c: -c[1]):       # longest first; drop lines nested inside a longer one
        if not any(c[0] < p + n and p < c[0] + c[1] for p, n, *_ in found):
            found.append(c)
    return [(p, k, en) for p, _n, k, en in sorted(found)]


def load_lines_gloss():
    return None


def gloss_for(text: str, _unused=None) -> str | None:
    ms = match_lines(text)
    return " ".join(en for _p, _k, en in ms) if ms else None


def ass_time(s: float) -> str:
    s = max(0.0, s)
    return f"{int(s // 3600)}:{int(s % 3600 // 60):02d}:{s % 60:05.2f}"


def ass_escape(t: str) -> str:
    return t.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def build(scenes: list[int]) -> None:
    import numpy as np
    glosses = load_lines_gloss()
    meta_lines = json.loads((AUDIO / "lines.json").read_text(encoding="utf-8"))
    work = OUT / "build"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    SR = 48000
    parts = []          # (video mp4 path) in order
    manifest_scenes = []

    def mix_into(buf, t, path, max_len=None, gain=1.0, tempo=1.0):
        af = ["-af", f"atempo={tempo}"] if tempo != 1.0 else []
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), *af, "-f", "f32le", "-ac", "1", "-ar", str(SR), "pipe:1"],
                           capture_output=True, check=True)
        a = np.frombuffer(r.stdout, dtype=np.float32) * gain
        if max_len is not None:
            a = a[: int(max_len * SR)]
        i = int(t * SR)
        if i < 0:
            a, i = a[-i:], 0
        j = min(len(buf), i + len(a))
        if j > i:
            buf[i:j] += a[: j - i]

    def write_wav(buf, p):
        b = np.clip(buf, -1, 1)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "pipe:0",
                        "-c:a", "pcm_s16le", str(p)], input=b.astype(np.float32).tobytes(), check=True)

    # ---- title cards (narration is synthetic too: edge-tts) ----
    def card(name, lines_txt, narration, min_dur, voice="en-IN-NeerjaNeural"):
        nar = work / f"{name}_nar.mp3"
        import edge_tts
        asyncio.run(edge_tts.Communicate(narration, voice).save(str(nar)))
        dur = max(min_dur, ffprobe_dur(nar) + 1.5)
        txt = work / f"{name}.ass"
        ev = []
        y = 250
        for (size, colour, s) in lines_txt:
            ev.append(f"Dialogue: 0,{ass_time(0)},{ass_time(dur)},Card,,0,0,0,,{{\\an8\\pos({W // 2},{y})\\fs{size}\\c&H{colour}&}}{ass_escape(s)}")
            y += int(size * 1.6)
        ev.append(f"Dialogue: 0,{ass_time(0)},{ass_time(dur)},Card,,0,0,0,,{{\\an2\\pos({W // 2},{H - 30})\\fs20\\c&HBBBBBB&}}{ass_escape(DISCLOSURE)}")
        txt.write_text(ASS_HEAD + "\n".join(ev) + "\n", encoding="utf-8")
        out = work / f"{name}.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x0b3d30:s={W}x{H}:r=30:d={dur:.2f}",
                        "-i", str(nar), "-filter_complex", f"[0]ass={txt.name}[v];[1]adelay=600,apad,aresample={SR}[a]",
                        "-map", "[v]", "-map", "[a]", "-t", f"{dur:.2f}", *ENC, str(out)], cwd=work, check=True)
        return out, dur

    hook, hook_d = card("hook", [(46, "FFFFFF", "Bolo"),
                                 (30, "DDDDDD", "A 62-year-old says he has 'gas' in his chest and he's sweating."),
                                 (30, "DDDDDD", "At a busy desk that goes down as acidity."),
                                 (30, "9FE3C8", "Bolo takes the history first, in the patient's own words and language.")],
                        "A sixty-two-year-old says he has gas in his chest, and he's sweating. At a busy desk, that goes "
                        "down as acidity. Bolo is a voice agent that takes the history first, in the patient's own words "
                        "and language.", 12)
    parts.append(hook)
    t_out = hook_d

    for n in scenes:
        d = RUN / f"scene{n}"
        log = json.loads((d / "log.json").read_text(encoding="utf-8"))
        ev = log["events"]
        sc = SCENES.get(n, {"who": "", "title": "Scene 4 · What the clinic gets"})
        # scene clock: 0 = call page's video start (desk page started a few ms later; offset applied)
        t0c = log["pages"]["call" if n != 4 else "desk"]["t0"]
        if n != 4:
            t0d = log["pages"]["desk"]["t0"]
            start = (next(e["t"] for e in ev if e["k"] == "call_click") - t0c) / 1000 - 1.0
        else:
            t0d, start = t0c, 0.5
        end = (log["t_end"] - t0c) / 1000
        L = end
        buf = np.zeros(int((L + 2) * SR), dtype=np.float32)
        subs = []        # (t_start, t_end, top, bottom)
        # patient audio
        for e in ev:
            if e["k"] == "mic_start":
                t = (e["t"] - t0c) / 1000
                mix_into(buf, t, AUDIO / f"{e['id']}.wav", gain=0.9)
                m = meta_lines[e["id"]]
                subs.append((t, t + e["dur"] + 0.6, f"{sc['who']}:  {m['romanised']}", m["gloss"]))
        # Bolo audio: from audio start to its end (or cancel)
        ends = {e["id"]: (e["t"] - t0c) / 1000 for e in ev if e["k"] == "tts_end"}
        roman_of = {}
        for t in log.get("turns", []):
            s = t["response"]["say"]
            roman_of[s.get("text", "").strip()] = s.get("text_roman") or ""
        for e in ev:
            if e["k"] == "tts_start":
                t = (e["t"] - t0c) / 1000
                p = bolo_tts(e["text"], e.get("lang") or "hi-IN")
                te = ends.get(e["id"], end)
                mix_into(buf, t, p, max_len=max(0.1, te - t), tempo=BOLO_RATE)
                rom = roman_of.get(e["text"].strip()) or roman(e["text"])
                g = gloss_for(e["text"], glosses) or ""
                subs.append((t, max(te, t + 1.5), f"Bolo:  {rom}", g))
        # desk beep (the desk's own 880 Hz tone, re-created: browser audio isn't recorded)
        for e in ev:
            if e["k"] == "desk_flash":
                t = (e["t"] - t0c) / 1000 + 0.3
                for k in range(3 if n == 3 else 1):
                    i = int((t + k * 0.6) * SR); m = int(0.35 * SR)
                    if i + m < len(buf):
                        buf[i:i + m] += 0.15 * np.sin(2 * np.pi * 880 * np.arange(m) / SR).astype(np.float32)
        wav = work / f"s{n}.wav"
        write_wav(buf[: int(L * SR)], wav)

        # ---- edit: keep segments (a, b, speed) on the scene clock ----
        segs = scene_segments(n, ev, t0c, start, end, log)
        # ---- video: tile call | desk, add caption band ----
        vfiles = log["videos"]
        if n != 4:
            off = (t0d - t0c) / 1000
            tiled = work / f"s{n}_tiled.mp4"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(d / vfiles["call"]), "-itsoffset", f"{off:.3f}",
                            "-i", str(d / vfiles["desk"]), "-filter_complex",
                            f"[0]fps=30,scale={W // 2}:{PH}[a];[1]fps=30,scale={W // 2}:{PH}[b];[a][b]hstack,pad={W}:{H}:0:0:black[v]",
                            "-map", "[v]", "-t", f"{L:.2f}", "-an", *ENC_V, str(tiled)], check=True)
        else:
            tiled = work / "s4_tiled.mp4"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(d / vfiles["desk"]), "-vf",
                            f"fps=30,scale={W}:{PH},pad={W}:{H}:0:0:black", "-t", f"{L:.2f}", "-an", *ENC_V, str(tiled)],
                           check=True)
        # scene-level captions (title + pointers) on the scene clock
        notes = scene_notes(n, ev, t0c, log, glosses)
        # map scene clock -> output clock through the segments
        def mapt(t):
            acc = 0.0
            for a, b, sp in segs:
                if t < a:
                    return acc
                if t <= b:
                    return acc + (t - a) / sp
                acc += (b - a) / sp
            return acc
        seg_total = sum((b - a) / sp for a, b, sp in segs)
        ass = []
        ass.append(f"Dialogue: 1,{ass_time(0)},{ass_time(seg_total)},Title,,0,0,0,,{ass_escape(sc['title'])}")
        for (a, b, top, bot) in subs:
            ma, mb = mapt(a), mapt(b)
            if mb - ma < 0.3:
                continue
            txt = ass_escape(top) + (r"\N{\fs22\c&H9FE3FF&}" + ass_escape(bot) if bot else "")
            ass.append(f"Dialogue: 0,{ass_time(ma)},{ass_time(mb)},Cap,,0,0,0,,{txt}")
        for (a, b, txt) in notes:
            ass.append(f"Dialogue: 2,{ass_time(mapt(a))},{ass_time(mapt(b))},Note,,0,0,0,,{ass_escape(txt)}")
        for i, (a, b, sp) in enumerate(segs):
            if sp == 2:
                ass.append(f"Dialogue: 2,{ass_time(mapt(a))},{ass_time(mapt(b))},Speed,,0,0,0,,2x speed")
            elif sp == 4:
                ass.append(f"Dialogue: 2,{ass_time(mapt(a))},{ass_time(mapt(b))},Speed,,0,0,0,,wait shown at 4x")
            if i and segs[i - 1][1] < a - 0.05:
                ass.append(f"Dialogue: 2,{ass_time(mapt(a))},{ass_time(mapt(a) + 2.0)},Speed,,0,0,0,,skipped ahead")
        (work / f"s{n}.ass").write_text(ASS_HEAD + "\n".join(ass) + "\n", encoding="utf-8")
        # cut + speed each segment, then concat, then burn captions
        fc, vl = [], []
        for i, (a, b, sp) in enumerate(segs):
            fc.append(f"[0:v]trim={a:.3f}:{b:.3f},setpts=(PTS-STARTPTS)/{sp}[v{i}]")
            at = ",".join(["atempo=2.0"] * {2: 1, 4: 2}[sp]) if sp != 1 else "anull"
            fc.append(f"[1:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS,{at}[a{i}]")
            vl.append(f"[v{i}][a{i}]")
        fc.append("".join(vl) + f"concat=n={len(segs)}:v=1:a=1[vc][ac]")
        fc.append(f"[vc]ass=s{n}.ass[v]")
        out = work / f"s{n}.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", tiled.name, "-i", wav.name, "-filter_complex", ";".join(fc),
                        "-map", "[v]", "-map", "[ac]", *ENC, out.name], cwd=work, check=True)
        dur = ffprobe_dur(out)
        manifest_scenes.append({"scene": n, "out_start_s": round(t_out, 2), "out_dur_s": round(dur, 2),
                                "session_id": log.get("session_id"),
                                "segments_scene_clock": [[round(a, 2), round(b, 2), sp] for a, b, sp in segs]})
        t_out += dur
        parts.append(out)

    close, close_d = card("close", [(46, "FFFFFF", "Bolo"),
                                    (30, "DDDDDD", "Starts with one command and no API keys:"),
                                    (30, "9FE3C8", "docker compose up"),
                                    (30, "DDDDDD", "Next: a phone number anyone can dial."),
                                    (22, "BBBBBB", DISCLOSURE2),
                                    (22, "BBBBBB", "India Runs on Voice · Healthcare track · Round 2")],
                          "Bolo starts with one command and no API keys. Next: a phone number anyone can dial.", 9)
    parts.append(close)
    lst = work / "concat.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst.name, "-c:v", "libx264",
                    "-preset", "medium", "-crf", "22", "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "160k",
                    "-ar", "48000", "-movflags", "+faststart", str(FINAL)], cwd=work, check=True)
    total = ffprobe_dur(FINAL)
    print(f"[R] wrote {FINAL} ({total:.1f} s, {FINAL.stat().st_size / 1e6:.1f} MB)")
    write_manifest(manifest_scenes, hook_d, close_d, total)


def scene_segments(n, ev, t0c, start, end, log):
    """What to keep from each scene (scene clock, seconds) as (from, to, speed). Every edit is labelled on screen:
    - silent waits longer than 1.5 s (speech-to-text + agent thinking) play at 4x; the call screen keeps showing the
      real "speech end -> Bolo speaking" latency;
    - scene 1: from the age question to the read-back (age + the three 'nahi' answers) at 2x, as DEMO_SCRIPT asks;
    - scene 2: from the caregiver's first line; jump-cut from the first follow-up to the read-back and 'hya';
    - scene 3: real time apart from the 4x waits."""
    T = lambda e: (e["t"] - t0c) / 1000
    mics = [e for e in ev if e["k"] == "mic_start"]
    says = [e for e in ev if e["k"] == "tts_start"]
    ends = {e["id"]: T(e) for e in ev if e["k"] == "tts_end"}
    keys_of = lambda e: [k for _p, k, _en in match_lines(e["text"])]
    # 1. base plan: [(a, b, speed)] with jump cuts as gaps
    cancelled = {e["id"] for e in ev if e["k"] == "tts_end" and e.get("cancelled")}
    base = [(start, end, 1)]
    if n == 1:
        q = [e for e in says if any(k.startswith(("q_age", "q_other", "q_conditions", "q_medicines")) for k in keys_of(e))]
        rb = [e for e in says if any(k.startswith("readback") for k in keys_of(e))]
        if q and rb:
            a, b = T(q[0]) - 0.2, T(rb[0]) - 0.3
            s1 = T(mics[0]) - 0.8 if mics else start          # scene 3 shows the greeting; start at her first line
            base = [(s1, a, 1), (a, b, 2), (b, end, 1)]
    if n == 2:
        rb = [e for e in says if any(k.startswith("readback") for k in keys_of(e))]
        if len(mics) >= 2 and rb:
            q1 = [e for e in says if T(e) > T(mics[0]) and e["id"] not in cancelled][0]  # first follow-up (not a filler)
            yes = [e for e in mics if T(e) > T(rb[0])]
            base = [(T(mics[0]) - 0.8, ends.get(q1["id"], T(q1) + 6) + 0.4, 1),
                    (T(rb[0]) - 0.6, (T(yes[0]) + yes[0]["dur"] - 0.4) if yes else end, 1)]
    # 2. busy intervals: someone is speaking (patient clip without its trailing silence, or Bolo's audio)
    busy = [(T(e), T(e) + max(0.5, e["dur"] - 0.9)) for e in mics]
    busy += [(T(e), ends.get(e["id"], end)) for e in says]
    busy.sort()
    merged = []
    for a, b in busy:
        if merged and a <= merged[-1][1] + 0.05:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    dead = []
    if n == 4:                                     # the desk tour has no speech: real time
        merged = [(start, end)]
    prev = start
    for a, b in merged + [(end, end)]:
        if a - prev > 1.2:
            dead.append((prev + 0.3, a - 0.3))
        prev = max(prev, b)
    # 3. split base segments by the dead intervals (4x there)
    out = []
    for a, b, sp in base:
        cur = a
        for da, db in dead:
            if db <= cur or da >= b:
                continue
            da, db = max(da, cur), min(db, b)
            if da > cur:
                out.append((cur, da, sp))
            out.append((da, db, 4))
            cur = db
        if b > cur:
            out.append((cur, b, sp))
    return [(a, b, sp) for a, b, sp in out if b - a > 0.05]


def scene_notes(n, ev, t0c, log, glosses):
    """On-screen pointers from DEMO_SCRIPT, placed at the matching moment."""
    T = lambda e: (e["t"] - t0c) / 1000
    notes = []
    says = [e for e in ev if e["k"] == "tts_start"]
    if n == 1:
        for e in says:
            if "Kamra" in (gloss_for(e["text"], glosses) or "") or "room spin" in (gloss_for(e["text"], glosses) or ""):
                notes.append((T(e), T(e) + 7, "One question tells two meanings of 'chakkar' apart: same word, different urgency"))
                break
        mics = [e for e in ev if e["k"] == "mic_start"]
        if len(mics) >= 7:
            pass
        corr = [e for e in mics if e["id"] == "s1_corr"]
        if corr:
            notes.append((T(corr[0]), T(corr[0]) + 8, "A spoken correction: 'since the day before yesterday' -> 3 days, read back again"))
        rb = [e for e in says if "understood" in (gloss_for(e["text"], glosses) or "")]
        if rb:
            notes.append((T(rb[0]), T(rb[0]) + 5, "The read-back is the safety step"))
    if n == 2:
        notes.append((T(says[0]) if says else 2, (T(says[0]) if says else 2) + 7,
                      "Hindi, Bengali, English, or a mix. Nothing to read, nothing to type."))
    if n == 3:
        mics = [e for e in ev if e["k"] == "mic_start"]
        if says and len(says) > 1:
            notes.append((T(says[1]), T(says[1]) + 6, "The word 'gas' again: Bolo asks, it doesn't assume"))
        esc = [e for e in says if any((t["response"].get("action") == "escalate" and
                                       t["response"]["say"].get("text", "").strip() == e["text"].strip())
                                      for t in log.get("turns", []))]
        if esc:
            notes.append((T(esc[0]), T(esc[0]) + 9, "Red flags run on fixed rules: no AI, no internet needed"))
        fl = [e for e in ev if e["k"] == "desk_flash"]
        if fl:
            notes.append((T(fl[0]), T(fl[0]) + 6, "Right: the front desk flashes EMERGENCY before the family walks up"))
    if n == 4:
        notes.append((0.5, 5.5, "What the clinic gets: emergencies on top, each intake in English beside the patient's own words"))
        notes.append((5.5, 11, "Bolo never diagnoses and never names a medicine. It takes the history and escalates."))
    return notes


ENC_V = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-r", "30"]
ENC = ENC_V + ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
ASS_HEAD = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Arial,25,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,30,30,14,1
Style: Title,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00000000,&HAA0B3D30,1,0,0,0,100,100,0,0,3,6,0,7,12,12,10,1
Style: Note,Arial,24,&H0000E1FF,&H00FFFFFF,&H00000000,&HC0000000,1,0,0,0,100,100,0,0,3,8,0,8,40,40,60,1
Style: Speed,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00000000,&H400000C0,1,0,0,0,100,100,0,0,3,5,0,3,14,14,10,1
Style: Card,Arial,30,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,8,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def git_sha() -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def write_manifest(scenes, hook_d, close_d, total) -> None:
    try:
        health = http_json("/v1/health")
    except Exception:
        health = None
    models = set()
    stt = set()
    for s in scenes:
        p = RUN / f"scene{s['scene']}" / "log.json"
        if p.exists():
            for t in json.loads(p.read_text(encoding="utf-8")).get("turns", []):
                models.add((t["response"].get("debug") or {}).get("model"))
                if t["request"].get("transcript"):
                    stt.add(t["request"]["transcript"].get("stt_engine"))
    m = {
        "file": str(FINAL.relative_to(ROOT)), "duration_s": round(total, 2), "size_bytes": FINAL.stat().st_size,
        "built": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "git_sha": git_sha(), "server_health_at_build": health,
        "agent_models": sorted(x for x in models if x), "speech_to_text": sorted(x for x in stt if x),
        "patient_voices": json.loads((AUDIO / "lines.json").read_text(encoding="utf-8")),
        "bolo_voice": "gTTS (Google Translate TTS, free) re-synthesis of the exact text the app passed to speechSynthesis",
        "narration": "edge-tts en-IN-NeerjaNeural (title cards)",
        "real": ["app (docker compose, /call, /desk)", "intake agent replies, escalation and desk alert",
                 "speech recognition (server Whisper on the patient audio streamed by the call page)"],
        "synthetic": ["patient voices (edge-tts, lines written by the team)", "narration on the title cards",
                      "Bolo's voice (re-synthesised with gTTS)", "desk beep (re-created 880 Hz tone; browser audio isn't recorded)"],
        "edits": "scene 1: three 'nahi' answers at 2x; scene 2: jump-cut to the read-back; otherwise real time",
        "deviation": "all scenes on /call, not '/': Chrome's Web Speech API returned no transcripts for fake-microphone "
                     "audio, and there is no Wispr key, so '/' had no real audio path in automation",
        "takes": json.loads((OUT / "takes.json").read_text(encoding="utf-8")) if (OUT / "takes.json").exists() else None,
        "hook_s": round(hook_d, 2), "close_s": round(close_d, 2), "scenes": scenes,
    }
    (OUT / "manifest.json").write_text(json.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"[R] wrote {OUT / 'manifest.json'}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenes", default="1,2,3,4")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--build-only", action="store_true")
    ap.add_argument("--takes", type=int, default=4, help="retakes (fresh container each) if a take fails its check")
    ap.add_argument("--no-restart", action="store_true", help="don't restart the container before a take")
    a = ap.parse_args()
    scenes = [int(x) for x in a.scenes.split(",")]
    takes = []
    if not a.build_only:
        http_json("/v1/health")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            for take in range(1, a.takes + 1):
                if not a.no_restart:
                    restart_app()        # fresh desk: only this take's calls appear on it
                probs = []
                for n in scenes:
                    log = record_scene(pw, n, scene4=(n == 4))
                    if n != 4:
                        print_dialogue(log)
                        probs += check_take(log)
                        if probs:
                            break
                takes.append({"take": take, "problems": probs})
                print(f"[R] take {take}: {'OK' if not probs else probs}", flush=True)
                if not probs:
                    break
        (OUT / "takes.json").write_text(json.dumps(takes, indent=1), encoding="utf-8")
        if takes and takes[-1]["problems"]:
            print("[R] no clean take; not building"); return 1
    if not a.no_build:
        build(scenes)


if __name__ == "__main__":
    sys.exit(main())
