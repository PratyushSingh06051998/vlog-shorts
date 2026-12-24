#!/usr/bin/env python3
"""vlog-shorts engine. Everything here runs on this computer; nothing is uploaded.

  vs init                          make input/ example/ output/ music/ in the current folder
  vs prep input/vlog.mp4           transcript + snapshot sheets
  vs examples                      one sheet per NEW example Short
  vs render [--shorts 1,3]         plan.json -> finished Shorts (no music, no motion)
  vs check [--shorts 1,3]          one picture with a few frames of each Short
  vs extras --shorts all --music auto --motion gentle --sfx light
                                   music / motion on finished Shorts, from saved data only
  vs status                        what exists so far
"""
import argparse, json, os, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import media as M
import captions as C
import tracking as T

SKILL = Path(__file__).resolve().parent.parent
ROOT = Path.cwd()
WORK = ROOT / "work"
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}


def die(msg):
    sys.exit("ERROR: " + msg)


def load(p, default=None):
    p = Path(p)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        die(f"{p} is not valid JSON: {e}")


def save(p, d):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def clock(t):
    return f"{int(t // 60):02d}:{t % 60:04.1f}"


def current():
    """the vlog prepared last"""
    c = load(WORK / "current.json")
    if not c:
        die("no vlog prepared yet: run `vs prep input/<video>` first")
    return WORK / c["name"]


def pick(arg, plan):
    ids = [s["id"] for s in plan["shorts"]]
    if arg in (None, "all"):
        return ids
    want = [int(x) for x in re.findall(r"\d+", arg)]
    bad = [x for x in want if x not in ids]
    if bad or not want:
        die(f"no Short with id {bad or arg}; the plan has {ids}")
    return want


# ------------------------------------------------------------------ init / prep

def quiet():
    """library chatter goes to work/log.txt, not to the reader; real errors still show"""
    if not ROOT.is_dir():
        return
    WORK.mkdir(exist_ok=True)
    keep = os.fdopen(os.dup(2), "w", buffering=1)
    fd = os.open(WORK / "log.txt", os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    os.dup2(fd, 2)
    sys.stderr = keep


def cmd_init(a):
    for d in ("input", "example", "output", "music"):
        (ROOT / d).mkdir(exist_ok=True)
    print(f"ready: {ROOT}\nput the vlog in input/, Shorts you like in example/ (optional notes.txt), own music in music/ (optional)")


def cmd_prep(a):
    src = Path(a.video).expanduser().resolve()
    if not src.exists():
        die(f"file not found: {a.video}")
    name = re.sub(r"[^A-Za-z0-9]+", "-", src.stem).strip("-").lower() or "vlog"
    w = WORK / name
    w.mkdir(parents=True, exist_ok=True)
    meta = M.probe(src)
    old = load(w / "meta.json")
    if old and (old["path"], old["size"]) != (meta["path"], meta["size"]):
        old = None  # another file with the same name: start over
        for f in w.glob("*.json"):
            f.unlink()
    save(w / "meta.json", meta)
    save(WORK / "current.json", {"name": name})
    style = C.style(ROOT)
    t0 = time.time()
    if a.redo or not (w / "lines.json").exists():
        lines = M.transcribe(src, w, a.model, a.language or style["language"], meta)
        save(w / "lines.json", lines)
    lines = load(w / "lines.json")
    with open(w / "transcript.txt", "w", encoding="utf-8") as f:
        for l in lines:
            f.write(f"{l['id']} {l['a']:.1f}-{l['b']:.1f} {l['text'] if a.original_script else C.roman(l['text'])}\n")
    if a.redo or not list(w.glob("sheet_*.jpg")):
        for f in w.glob("sheet_*.jpg"):
            f.unlink()
        snapshots(src, w, meta)
    sheets = sorted(w.glob("sheet_*.jpg"))
    print(f"{src.name}: {clock(meta['dur'])}, {meta['w']}x{meta['h']}, {meta['fps']} fps{', HDR (converted to normal colour)' if meta['hdr'] else ''}"
          f"  [{time.time() - t0:.0f} s]")
    print(f"read: {w / 'transcript.txt'} ({len(lines)} lines)")
    for s in sheets:
        print(f"look: {s}")
    print(f"write the plan to: {w / 'plan.json'}")
    if min(meta["w"], meta["h"]) < 1080:
        print("WARNING: small source, the vertical crop will look soft")
    if not lines:
        print("NOTE: no speech found; plan from the snapshots")


def snapshots(src, w, meta):
    step = max(4.0, meta["dur"] / 200)
    times = np.arange(min(1.0, meta["dur"] / 2), meta["dur"], step)
    tw, th = (300, 2 * round(300 * meta["h"] / meta["w"] / 2)) if meta["w"] >= meta["h"] else (150, 266)

    def grab(t):
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1", "-an", "-vf", f"scale={tw}:{th}",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
        return np.frombuffer(r.stdout, np.uint8).reshape(th, tw, 3) if len(r.stdout) == tw * th * 3 else None

    with ThreadPoolExecutor(4) as ex:
        shots = [(t, f) for t, f in zip(times, ex.map(grab, times)) if f is not None]
    kept, last, last_t = [], None, -99
    for t, f in shots:  # a picture that has not changed is not worth looking at twice
        small = cv2.resize(f, (32, 18), interpolation=cv2.INTER_AREA).astype(np.int16)
        if last is None or np.abs(small - last).mean() > 7 or t - last_t >= 12:
            kept.append((clock(t), f))
            last, last_t = small, t
    cols = 1500 // tw
    per = cols * max(1, 1400 // th)
    for i in range(0, len(kept), per):
        C.sheet(kept[i:i + per], cols, tw, th, w / f"sheet_{i // per + 1}.jpg")


def cmd_examples(a):
    ex = ROOT / "example"
    done = load(WORK / "examples.json", [])
    new = [p for p in sorted(ex.glob("*")) if p.suffix.lower() in VIDEO_EXT and p.name not in done] if ex.exists() else []
    notes = ex / "notes.txt"
    if notes.exists():
        print("notes.txt:", notes.read_text(encoding="utf-8", errors="replace").strip()[:1500])
    if (ex / "learned.md").exists():
        print(f"read: {ex / 'learned.md'}")
    if not new:
        print("no new examples")
        return
    for p in new[: a.max]:
        m = M.probe(p)
        n, tw = 12, 180
        th = 2 * round(tw * m["h"] / m["w"] / 2)
        fr = []
        for i in range(n):
            t = m["dur"] * (i + 0.5) / n
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(p), "-frames:v", "1", "-an", "-vf", f"scale={tw}:{th}",
                                "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
            if len(r.stdout) == tw * th * 3:
                fr.append((clock(t), np.frombuffer(r.stdout, np.uint8).reshape(th, tw, 3)))
        cuts = T.count_cuts(p, m)
        out = WORK / "examples" / (re.sub(r"[^A-Za-z0-9]+", "-", p.stem) + ".jpg")
        out.parent.mkdir(parents=True, exist_ok=True)
        C.sheet(fr, 6, tw, th, out)
        print(f"look: {out}  ({p.name}: {m['dur']:.0f} s, {cuts} cuts, a shot lasts {m['dur'] / (cuts + 1):.1f} s on average)")
        done.append(p.name)
    save(WORK / "examples.json", done)
    print(f"then write what they have in common to: {ex / 'learned.md'}")


# ------------------------------------------------------------------ render

FRAMES = {"auto", "left", "center", "right", "fit", "pan-left", "pan-right", "face-left", "face-right"}


def validate(plan, meta, lines):
    ids = {l["id"] for l in lines}
    seen, errs = set(), []
    for s in plan.get("shorts") or die("the plan has no shorts"):
        tag = f"Short {s.get('id')}"
        if not isinstance(s.get("id"), int) or s["id"] in seen:
            errs.append(f"{tag}: every Short needs its own whole-number id")
        seen.add(s.get("id"))
        if not s.get("clips"):
            errs.append(f"{tag}: no clips")
        for i, c in enumerate(s.get("clips", []) + s.get("voice", [])):
            try:
                c["from"], c["to"] = float(c["from"]), float(c["to"])
            except (KeyError, TypeError, ValueError):
                errs.append(f"{tag} item {i + 1}: from / to must be seconds")
                continue
            if not 0 <= c["from"] < c["to"] <= meta["dur"] + 0.5:
                errs.append(f"{tag} item {i + 1}: {c['from']}-{c['to']} is outside the video (0-{meta['dur']:.1f})")
            f = c.get("frame", "auto")
            if not (f in FRAMES if isinstance(f, str) else isinstance(f, (int, float)) and 0 <= f <= 1):
                errs.append(f"{tag} clip {i + 1}: frame {f!r} is not one of {sorted(FRAMES)} or 0-1")
            if c.get("sound", "own") not in ("own", "low", "mute"):
                errs.append(f"{tag} clip {i + 1}: sound must be own, low or mute")
        for k, v in s.get("captions", {}).items():
            if k not in ids:
                errs.append(f"{tag}: caption line {k} is not in the transcript")
            if bad := C.unsupported(v):
                errs.append(f"{tag} caption {k}: write it in English letters, the font has no {bad!r}")
    if errs:
        die("plan.json\n  " + "\n  ".join(errs))


def snap(a, b, words, dur):
    """never start or end inside a word"""
    for w in words:
        if w["a"] + 0.04 < a < w["b"] - 0.04:
            a = w["a"] - 0.06 if a - w["a"] < 0.6 * (w["b"] - w["a"]) else w["b"] + 0.01
        if w["a"] + 0.04 < b < w["b"] + 0.08:
            b = w["b"] + 0.12 if b - w["a"] > 0.4 * (w["b"] - w["a"]) else w["a"] - 0.01
    nxt = [w["a"] for w in words if w["a"] >= b - 0.12 and w["a"] > a + 0.2]
    if nxt and b > min(nxt) > b - 0.12:
        b = min(nxt) - 0.01
    return max(0.0, a), min(dur, b)


def cmd_render(a):
    w = current()
    meta, lines, plan = load(w / "meta.json"), load(w / "lines.json"), load(w / "plan.json") or die(f"write {w / 'plan.json'} first")
    if not Path(meta["path"]).exists():
        die(f"the vlog has moved: {meta['path']}")
    validate(plan, meta, lines)
    st = C.style(ROOT)
    out = ROOT / "output" / w.name
    out.mkdir(parents=True, exist_ok=True)
    track = T.Tracker(SKILL / "assets" / "models")
    for sid in pick(a.shorts, plan):
        t0 = time.time()
        s = next(x for x in plan["shorts"] if x["id"] == sid)
        render_one(s, meta, lines, st, track, w / f"s{sid:02d}", out / f"{fname(s)}.mp4", t0)
    write_titles(plan, out)


def fname(s):
    return f"short_{s['id']:02d}_" + (re.sub(r"[^A-Za-z0-9]+", "-", s.get("name") or s.get("title") or "clip").strip("-").lower()[:40] or "clip")


def write_titles(plan, out):
    with open(out / "titles.txt", "w", encoding="utf-8") as f:
        for s in plan["shorts"]:
            f.write(f"{fname(s)}.mp4\nTitle: {s.get('title', '')}\nDescription: {s.get('description', '')}\n"
                    f"Hashtags: {' '.join('#' + h.lstrip('#') for h in s.get('hashtags', []))}\n\n")
    print(f"titles and hashtags: {out / 'titles.txt'}")


def render_one(s, meta, lines, st, track, d, final, t0):
    d.mkdir(parents=True, exist_ok=True)
    fps = meta["out_fps"]
    words = [x for l in lines for x in l["words"]]
    clips, notes, at = [], [], 0
    for i, c in enumerate(s["clips"]):
        x, y = snap(c["from"], c["to"], words, meta["dur"]) if c.get("sound", "own") == "own" else (c["from"], c["to"])
        n = max(1, round((y - x) * fps))
        clips.append({**c, "from": x, "n": n, "at": at})
        at += n
    total = at
    # follow the speaker, clip by clip
    boxes = [None] * total
    for i, c in enumerate(clips):
        said = [(q["a"] - c["from"], q["b"] - c["from"]) for q in words if q["b"] > c["from"] and q["a"] < c["from"] + c["n"] / fps]
        c["path"], fb, note = track.follow(meta, c["from"], c["n"], fps, c.get("frame", "auto"), said)
        boxes[c["at"]:c["at"] + c["n"]] = fb
        notes.append(f"clip {i + 1}: {note}")
    # sound: the clips' own audio, plus speech laid over from elsewhere in the vlog
    mix = np.zeros((round(total / fps * M.SR), 2), np.float32)
    spoken = []  # (source from, source to, output start)
    voice = []
    for v in s.get("voice", []):
        x, y = snap(v["from"], v["to"], words, meta["dur"])
        voice.append((x, y, float(v.get("at", 0))))
    for c in clips:
        o = c["at"] / fps
        snd = M.audio(meta["path"], c["from"], c["n"] / fps, meta)
        g = np.full(len(snd), {"own": 1.0, "low": 0.12, "mute": 0.0}[c.get("sound", "own")], np.float32)
        for x, y, vo in voice:
            p, q = round((vo - o) * M.SR), round((vo + y - x - o) * M.SR)
            if q > 0 and p < len(g):
                g[max(0, p):q] = np.minimum(g[max(0, p):q], 0.1)
        M.add(mix, snd * M.smooth(g)[:, None], o)
        if c.get("sound", "own") == "own":
            spoken.append((c["from"], c["from"] + c["n"] / fps, o))
    for x, y, vo in voice:
        M.add(mix, M.audio(meta["path"], x, y - x, meta), vo)
        spoken = [z for sp in spoken for z in C.cut_out(sp, vo, vo + y - x)] + [(x, y, vo)]
        if vo + y - x > total / fps + 0.15:
            notes.append(f"WARNING: the voice from {x:.1f} runs past the end of the pictures; add a clip or shorten it")
    M.write_wav(d / "mix.wav", mix)
    M.loudness(d / "mix.wav", d / "audio.wav", -14)
    groups = C.timeline(spoken, lines, s.get("captions", {}), st, total / fps)
    speech = sorted((vo + q["a"] - x, vo + q["b"] - x) for x, y, vo in spoken for q in words if q["a"] < y and q["b"] > x)
    C.place(groups, boxes, fps, st)
    # one pass writes the clean picture (kept for music / motion later) and the captioned one
    painter = C.Painter(st, SKILL)
    clean, capt = M.Writer(d / "clean.mp4", fps, 15), M.Writer(d / "video.mp4", fps, 18)
    k = 0
    for c in clips:
        for fr in track.frames(meta, c, fps):
            clean.write(fr)
            capt.write(painter.draw(fr, groups, k / fps))
            k += 1
    clean.close()
    capt.close()
    M.mux(d / "video.mp4", d / "audio.wav", final)
    save(d / "state.json", {"fps": fps, "n": total, "joins": [c["at"] for c in clips[1:]], "starts": [c["at"] for c in clips],
                            "boxes": boxes, "groups": groups, "speech": speech, "mood": s.get("mood", ""), "file": final.name})
    dur = total / fps
    print(f"Short {s['id']}: {final}  ({dur:.1f} s, {len(clips)} clips, made in {time.time() - t0:.0f} s)")
    for q in notes:
        print("   " + q)
    if dur > 180:
        print("   WARNING: longer than 3 minutes, YouTube will not treat it as a Short")
    if not groups and s.get("captions"):
        print("   WARNING: none of the caption lines are spoken in this Short")


def cmd_check(a):
    w = current()
    plan = load(w / "plan.json")
    rows, tw, th = [], 200, 356
    for sid in pick(a.shorts, plan):
        st = load(w / f"s{sid:02d}" / "state.json") or die(f"Short {sid} is not rendered yet")
        f = ROOT / "output" / w.name / st["file"]
        dur = st["n"] / st["fps"]
        # a frame inside each clip first, then even spacing
        ends = st["joins"] + [st["n"]]
        ts = [(p + q) / 2 / st["fps"] for p, q in zip(st["starts"], ends)]
        if len(ts) > 6:
            ts = [ts[round(i * (len(ts) - 1) / 5)] for i in range(6)]
        grid = np.linspace(0.02 * dur, 0.97 * dur, 60)
        while len(ts) < 6:  # fill up with the moments farthest from the ones already shown
            ts.append(float(max(grid, key=lambda g: min(abs(g - t) for t in ts))))
        ts.sort()
        for t in ts:
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(f), "-frames:v", "1", "-an", "-vf", f"scale={tw}:{th}",
                                "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
            fr = np.frombuffer(r.stdout, np.uint8).reshape(th, tw, 3) if len(r.stdout) == tw * th * 3 else np.zeros((th, tw, 3), np.uint8)
            rows.append((f"#{sid} {t:.1f}s", fr))
    for i in range(0, len(rows), 24):
        p = w / f"check_{i // 24 + 1}.jpg"
        C.sheet(rows[i:i + 24], 6, tw, th, p)
        print(f"look: {p}")


# ------------------------------------------------------------------ music and motion, from saved data only

def cmd_extras(a):
    import extras
    w = current()
    plan = load(w / "plan.json")
    st = C.style(ROOT)
    used = []
    for sid in pick(a.shorts, plan):
        d = w / f"s{sid:02d}"
        state = load(d / "state.json")
        if not state:
            print(f"Short {sid}: not rendered yet, skipped")
            continue
        out = ROOT / "output" / w.name / (Path(state["file"]).stem + "_plus.mp4")
        print(extras.make(sid, d, state, out, a, st, SKILL, ROOT, used))


def cmd_status(a):
    w = current()
    print(f"vlog: {w.name}")
    plan = load(w / "plan.json")
    if not plan:
        return print("no plan yet")
    for s in plan["shorts"]:
        sd = load(w / f"s{s['id']:02d}" / "state.json")
        done = sd and (ROOT / "output" / w.name / sd["file"]).exists()
        plus = sd and (ROOT / "output" / w.name / (Path(sd["file"]).stem + "_plus.mp4")).exists()
        print(f"{s['id']}. {s.get('title', '')}  {'%.0f s' % (sd['n'] / sd['fps']) if done else 'not rendered'}{'  + music/motion' if plus else ''}  mood: {s.get('mood', '-')}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").set_defaults(f=cmd_init)
    q = sub.add_parser("prep"); q.set_defaults(f=cmd_prep)
    q.add_argument("video"); q.add_argument("--model", default="large-v3-turbo"); q.add_argument("--language")
    q.add_argument("--redo", action="store_true"); q.add_argument("--original-script", action="store_true")
    q = sub.add_parser("examples"); q.set_defaults(f=cmd_examples); q.add_argument("--max", type=int, default=5)
    for n, f in (("render", cmd_render), ("check", cmd_check)):
        q = sub.add_parser(n); q.set_defaults(f=f); q.add_argument("--shorts", default="all")
    q = sub.add_parser("extras"); q.set_defaults(f=cmd_extras)
    q.add_argument("--shorts", default="all"); q.add_argument("--music", default="auto")
    q.add_argument("--motion", default="gentle", choices=["none", "gentle", "lively"])
    q.add_argument("--sfx", default="none", choices=["none", "light"])
    q.add_argument("--add", action="append", default=[], help="one sound by hand: <short>:<sound>@<second>")
    sub.add_parser("status").set_defaults(f=cmd_status)
    a = p.parse_args()
    quiet()
    try:
        a.f(a)
    finally:
        T.close()


if __name__ == "__main__":
    main()
