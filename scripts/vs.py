#!/usr/bin/env python3
"""vlog-shorts engine. Everything here runs on this computer; nothing is uploaded.

  vs init                          make input/ example/ output/ in the current folder
  vs prep input/vlog.mp4           transcript (two hearings) + snapshot sheets
  vs examples                      one sheet per NEW example Short
  vs look 240-257 541-556          close look at moments: a picture every second and what is said there
  vs lint [--shorts 1,3]           what is wrong with the plan, before any rendering
  vs render [--shorts 1,3]         plan.json -> finished Shorts, one file each
  vs check [--shorts 1,3]          pictures of every clip, and the finished Shorts listened to again
  vs still 208.4 533.4             big pictures with a 0-1 grid, for choosing thumbnail crops
  vs thumb [--shorts 1,3]          the "thumb" part of plan.json -> one thumbnail per Short
  vs titles                        write titles.txt again after changing title, description or hashtags
  vs clean                         delete working pictures and test copies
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
import effects as E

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
        return [s["id"] for s in plan["shorts"] if not s.get("test")]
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
    for d in ("input", "example", "output"):
        (ROOT / d).mkdir(exist_ok=True)
    print(f"ready: {ROOT}\nput the vlog in input/, Shorts you like in example/ (optional notes.txt)")


def heard(w, p, q):
    """both hearings of a stretch, in order of time"""
    row = [(l["a"], 0, f"{l['id']} {l['a']:.1f}-{l['b']:.1f} {C.roman(l['text'])}") for l in load(w / "lines.json", []) if l["b"] > p and l["a"] < q]
    row += [(m["a"], 1, f"   = {m['a']:.1f}-{m['b']:.1f} {'(unsure) ' if m['sure'] < -1 else ''}{m['text'][:240]}") for m in load(w / "means.json", []) if m["b"] > p and m["a"] < q]
    return [t for _, _, t in sorted(row)]


def cmd_look(a):
    w = current()
    meta = load(w / "meta.json")
    tw = 300 if meta["w"] >= meta["h"] else 150
    th = 2 * round(tw * meta["h"] / meta["w"] / 2)
    jobs = []
    for r in a.ranges:
        m = re.fullmatch(r"([\d.]+)-([\d.]+)", r) or die(f"write a moment as from-to in seconds, not {r}")
        p, q = float(m[1]), min(float(m[2]), meta["dur"])
        jobs += [float(t) for t in np.arange(p, q, max(0.5, a.every))]
        print(f"--- {r}\nspeech without a pause: " + (", ".join(f"{x:.1f}-{y:.1f}" for x, y in load(w / "runs.json", []) if y > p and x < q) or "none"))
        fr = [T.thumb(f) for f in M.reader(meta, p, int((q - p) * 15), 15, [], 160, 90, colour=False)]
        print("camera cuts: " + (", ".join(f"{p + i / 15:.1f}" for i in T.cut_frames(fr)) or "none"))
        print("\n".join(heard(w, p, q)))

    def grab(t):
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", meta["path"], "-frames:v", "1", "-an", "-vf", f"scale={tw}:{th}",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
        return np.frombuffer(r.stdout, np.uint8).reshape(th, tw, 3) if len(r.stdout) == tw * th * 3 else np.zeros((th, tw, 3), np.uint8)

    with ThreadPoolExecutor(4) as ex:
        items = [(f"{t:.1f}", f) for t, f in zip(jobs, ex.map(grab, jobs))]
    cols = 1500 // tw
    per = cols * (1500 // th)
    for f in w.glob("look_*.jpg"):
        f.unlink()
    for i in range(0, len(items), per):
        p = w / f"look_{i // per + 1}.jpg"
        C.sheet(items[i:i + per], cols, tw, th, p)
        print(f"look: {p}")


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
        lines, means, runs = M.transcribe(src, w, a.model, a.language or style["language"], meta)
        save(w / "lines.json", lines)
        save(w / "means.json", means)
        save(w / "runs.json", runs)
    lines = load(w / "lines.json")
    (w / "transcript.txt").write_text("\n".join(heard(w, 0, 1e9)) + "\n", encoding="utf-8")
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
            path = isinstance(f, list) and f and all(isinstance(k, list) and len(k) == 2 and 0 <= k[1] <= 1 for k in f)
            if not (path or (f in FRAMES if isinstance(f, str) else isinstance(f, (int, float)) and 0 <= f <= 1)):
                errs.append(f"{tag} clip {i + 1}: frame {f!r} is not one of {sorted(FRAMES)}, 0-1, or [[second, 0-1], ...]")
            if bad := C.unsupported(c.get("text", "")):
                errs.append(f"{tag} clip {i + 1} text: the font has no {bad!r}")
            if "hold_from" in c and not c["from"] < float(c["hold_from"]) < c["to"]:
                errs.append(f"{tag} clip {i + 1}: hold_from must lie inside the clip")
            if c.get("text_at", "top") not in ("top", "middle", "bottom"):
                errs.append(f"{tag} clip {i + 1}: text_at must be top, middle or bottom")
            if c.get("in") and (c["in"] not in E.KINDS or i in (0, len(s.get("clips", [])))):
                errs.append(f"{tag} clip {i + 1}: \"in\" must be one of {sorted(E.KINDS)}, and not on the first clip")
            for kind, least, most in (("split", 2, 3), ("flash", 2, 8)):
                parts = c.get(kind)
                if parts is not None and not (isinstance(parts, list) and least <= len(parts) <= most and all(isinstance(q, dict) and 0 <= float(q.get("from", -1)) < meta["dur"] - (c["to"] - c["from"]) for q in parts)):
                    errs.append(f"{tag} clip {i + 1}: {kind} needs {least} to {most} pictures with a \"from\" inside the video")
            if c.get("sound", "own") not in ("own", "low", "mute"):
                errs.append(f"{tag} clip {i + 1}: sound must be own, low or mute")
        for k, v in s.get("captions", {}).items():
            if k not in ids and not re.fullmatch(r"[\d.]+-[\d.]+", k):
                errs.append(f"{tag}: caption line {k} is not in the transcript")
            if bad := C.unsupported(v):
                errs.append(f"{tag} caption {k}: write it in English letters, the font has no {bad!r}")
    if errs:
        die("plan.json\n  " + "\n  ".join(errs))


def cuts(s, meta, runs):
    """every clip and voice of a Short with its cuts moved to pauses -> list, list, problems"""
    out, probs = [[], []], []
    for k, name in enumerate(("clips", "voice")):
        for i, c in enumerate(s.get(name, [])):
            loud = k or c.get("sound", "own") == "own"
            x, y, bad = M.whole(c["from"], c["to"], runs, meta["dur"]) if loud and not c.get("exact") else (c["from"], c["to"], [])
            out[k].append({**c, "from": x, "to": y})
            if not c.get("ok"):
                probs += [f"{name[:-1] if name == 'clips' else name} {i + 1} ({x:.1f}-{y:.1f}) {b}" for b in bad]
    return out[0], out[1], probs


def problems(s, meta, runs):
    """the mistakes that make a Short confusing; a clip with "ok": "<reason>" is left alone"""
    clips, voice, probs = cuts(s, meta, runs)
    at, own = 0.0, {str(k) for k in s.get("captions", {})}
    for i, c in enumerate(clips):
        d = c["to"] - c["from"]
        said = sum(max(0, min(q, c["to"]) - max(p, c["from"])) for p, q in runs)
        over = any(v.get("at", 0) < at + d - 0.3 and v.get("at", 0) + v["to"] - v["from"] > at + 0.3 for v in voice)
        tag = f"clip {i + 1} ({c['from']:.1f}-{c['to']:.1f})"
        if not c.get("ok"):
            if said > 0.6 and c.get("sound", "own") != "own":
                probs.append(f"{tag} silences {said:.1f} s of speech")
            elif said > 0.6 and over:
                probs.append(f"{tag} has speech of its own under the laid-over voice")
            if said < 0.5 and not over and not c.get("text"):
                probs.append(f"{tag} nobody speaks and there is no text: the viewer does not know why it is there")
            if d < 1.2:
                probs.append(f"{tag} is only {d:.1f} s: too short to understand")
        if "flash" in c and c.get("each", 0.4) < 0.34:
            probs.append(f"{tag} flashes faster than 3 pictures a second: hard to follow, and not safe for everybody's eyes")
        if c.get("in") == "reveal" and i and clips[i - 1]["to"] - clips[i - 1]["from"] < 1.2:
            probs.append(f"{tag} the clip before is too short for a reveal over it")
        at += d
    fancy = [i for i, c in enumerate(clips) if c.get("in")]
    if len(fancy) > max(2, len(clips) // 2):
        probs.append(f"{len(fancy)} transitions in {len(clips)} clips: keep them for a change of place or topic")
    if clips and not clips[0].get("text"):
        probs.append("the first clip has no text: say in a few words what the viewer is about to see")
    if clips and not s.get("ending"):
        probs.append('no "ending": write in a few words how the last clip closes the story')
    if at > 60:
        probs.append(f"{at:.0f} s long; fine only if every clip is needed")
    return probs, at


def cmd_lint(a):
    w = current()
    meta, lines, plan, runs = load(w / "meta.json"), load(w / "lines.json"), load(w / "plan.json") or die("no plan yet"), load(w / "runs.json", [])
    validate(plan, meta, lines)
    for sid in pick(a.shorts, plan):
        s = next(x for x in plan["shorts"] if x["id"] == sid)
        probs, dur = problems(s, meta, runs)
        print(f"Short {sid}: {dur:.1f} s, " + ("nothing to fix" if not probs else f"{len(probs)} to fix"))
        for p in probs:
            print("   " + p)
        if not any(c.get("in") or "split" in c or "flash" in c for c in s["clips"]):
            print("   hint: no transition or montage yet; is there a change of place, a dish to reveal, or a silent stretch that wants one?")
        t = 0.0
        for i, c in enumerate(cuts(s, meta, runs)[0]):
            print(f"   [{i + 1}] {t:.1f}s  vlog {c['from']:.1f}-{c['to']:.1f}")
            t += c["to"] - c["from"]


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
        to = out / "test" if s.get("test") else out
        to.mkdir(exist_ok=True)
        render_one(s, meta, lines, load(w / "runs.json", []), st, track, w / f"s{sid:02d}", to / f"{fname(s)}.mp4", t0)
    write_titles(plan, out)


def fname(s):
    return f"short_{s['id']:02d}_" + (re.sub(r"[^A-Za-z0-9]+", "-", s.get("name") or s.get("title") or "clip").strip("-").lower()[:40] or "clip")


def write_titles(plan, out):
    """one block per Short, ready to copy into YouTube"""
    with open(out / "titles.txt", "w", encoding="utf-8") as f:
        for s in plan["shorts"]:
            if s.get("test"):
                continue
            tags = " ".join("#" + h.lstrip("#") for h in s.get("hashtags", []))
            f.write(f"{'=' * 60}\nSHORT {s['id']}   video: {fname(s)}.mp4   thumbnail: {fname(s)}.jpg\n{'=' * 60}\n\n"
                    f"TITLE\n{s.get('title', '')}\n\nDESCRIPTION\n{s.get('description', '')}\n\n{tags}\n\n\n")
            if len(s.get("title", "")) > 100:
                print(f"WARNING: title {s['id']} is over YouTube's 100 characters")
    print(f"titles, descriptions, hashtags: {out / 'titles.txt'}")


def cmd_titles(a):
    w = current()
    write_titles(load(w / "plan.json"), ROOT / "output" / w.name)


def cmd_still(a):
    import thumb
    from PIL import Image, ImageDraw
    w = current()
    meta = load(w / "meta.json")
    tw, th = 760, round(760 * meta["h"] / meta["w"])
    with ThreadPoolExecutor(3) as ex:
        fr = list(ex.map(lambda t: thumb.still(meta, t, (tw, th)), a.at))
    rows = (len(fr) + 1) // 2
    im = Image.new("RGB", (tw * 2, th * rows))
    d = ImageDraw.Draw(im)
    for i, (t, f) in enumerate(zip(a.at, fr)):
        x, y = i % 2 * tw, i // 2 * th
        im.paste(Image.fromarray(f), (x, y))
        for k in range(1, 10):
            d.line((x + tw * k / 10, y, x + tw * k / 10, y + th), fill=(255, 255, 255) if k == 5 else (150, 150, 150))
            d.line((x, y + th * k / 10, x + tw, y + th * k / 10), fill=(255, 255, 255) if k == 5 else (150, 150, 150))
        d.rectangle((x, y, x + 74, y + 24), fill=(0, 0, 0))
        d.text((x + 5, y + 2), f"{t:g}", fill=(255, 230, 0), font=C.font(18))
    im.save(w / "stills.jpg", quality=88)
    print(f"look: {w / 'stills.jpg'}   (grid lines every 0.1 of the width and height)")


def cmd_thumb(a):
    import thumb
    w = current()
    plan, meta = load(w / "plan.json"), load(w / "meta.json")
    out = ROOT / "output" / w.name
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for sid in pick(a.shorts, plan):
        s = next(q for q in plan["shorts"] if q["id"] == sid)
        if not s.get("thumb"):
            print(f"Short {sid}: no \"thumb\" in plan.json")
            continue
        made.append((f"#{sid}", cv2.resize(np.asarray(thumb.Image.open(thumb.make(s["thumb"], meta, out / f"{fname(s)}.jpg"))), (360, 640), interpolation=cv2.INTER_AREA)))
        print(f"Short {sid}: {out / (fname(s) + '.jpg')}")
    if made:
        C.sheet(made, 5, 360, 640, w / "thumbs.jpg")
        print(f"look: {w / 'thumbs.jpg'}")


def held(frames, n):
    """the last picture stays when the sound goes on ("hold_from")"""
    k, fr = 0, None
    for k, fr in enumerate(frames, 1):
        yield fr
    for _ in range(n - k):
        yield fr


def render_one(s, meta, lines, runs, st, track, d, final, t0):
    d.mkdir(parents=True, exist_ok=True)
    fps = meta["out_fps"]
    words = [x for l in lines for x in l["words"]]  # tells the crop who may be talking
    clips, notes, at = [], [], 0
    cut, over, _ = cuts(s, meta, runs)
    for i, c in enumerate(cut):
        x, y = c["from"], c["to"]
        n = max(1, round((y - x) * fps))
        clips.append({**c, "from": x, "n": n, "at": at})
        at += n
    total = at
    # follow the speaker, clip by clip
    boxes = [None] * total
    for i, c in enumerate(clips):
        said = [(q["a"] - c["from"], q["b"] - c["from"]) for q in words if q["b"] > c["from"] and q["a"] < c["from"] + c["n"] / fps]
        c["live"] = min(c["n"], max(1, round((float(c["hold_from"]) - c["from"]) * fps))) if "hold_from" in c else c["n"]
        if "split" in c or "flash" in c:
            c["path"] = "split" if "split" in c else "flash"
            notes.append(f"clip {i + 1}: {len(c[c['path']])} pictures")
            continue
        c["path"], fb, note = track.follow(meta, c["from"], c["live"], fps, c.get("frame", "auto"), said)
        boxes[c["at"]:c["at"] + c["n"]] = list(fb) + [fb[-1]] * (c["n"] - c["live"])
        notes.append(f"clip {i + 1}: {note}")
    # sound: the clips' own audio, plus speech laid over from elsewhere in the vlog
    mix = np.zeros((round(total / fps * M.SR), 2), np.float32)
    spoken = []  # (source from, source to, output start)
    voice = []
    for v in over:
        voice.append((v["from"], v["to"], float(v.get("at", 0))))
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
    caps = s.get("captions", {})
    groups = C.timeline(spoken, lines + C.timed(caps), caps, st, total / fps)
    texts = C.cards(clips, boxes, fps)
    C.place(groups, boxes, fps, st, texts)
    starts = [c["at"] for c in clips]
    for g in groups:  # words already spoken do not hang over into the next clip
        for x in starts:
            if g["a"] + 0.2 < x / fps < g["b"] and g["said"] <= x / fps + 0.12:
                g["b"] = x / fps
    z = C.zoom(starts, groups, total, fps, s.get("motion", "gentle"))
    painter = C.Painter(st, SKILL)
    capt = M.Writer(d / "video.mp4", fps, 18)
    def shot(c, only=None):
        """the clip's finished pictures, before text; only=1: just the first one"""
        b = [q for q in boxes[c["at"]:c["at"] + c["n"]] if q]  # zoom towards the face when there is one
        ax, ay = np.clip(np.median([[q[0], q[1]] for q in b], 0), 0.1, 0.9) if b else (0.5, 0.45)
        if c["path"] == "split":
            src = E.split(meta, c, fps, last, notes)
        elif c["path"] == "flash":
            src = E.flash(meta, c, fps, track, notes)
        else:
            src = held(track.frames(meta, {**c, "n": c["live"]}, fps), c["n"])
        for k, fr in enumerate(src, c["at"]):
            if z[k] > 1.0005 and c["path"] not in ("fit", "split"):
                fr = cv2.warpAffine(fr, np.float32([[z[k], 0, (1 - z[k]) * ax * M.W], [0, z[k], (1 - z[k]) * ay * M.H]]), (M.W, M.H),
                                    flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
            yield fr
            if only:
                return

    k, last = 0, None
    for i, c in enumerate(clips):
        come, go, art = c.get("in"), clips[i + 1].get("in") if i + 1 < len(clips) else None, None
        if go == "reveal":
            art = E.cut_art(next(shot(clips[i + 1], 1)), clips[i + 1].get("subject"))
            if art is None:
                notes.append(f"WARNING: clip {i + 2} has no clear subject to reveal; plain cut used")
        tail = []
        for j, fr in enumerate(shot(c)):
            if go == "reveal" and c["n"] - j <= 14:
                tail.append(cv2.resize(fr, (18, 32), interpolation=cv2.INTER_AREA))
            if go:
                fr = E.before(fr, c["n"] - 1 - j, go, fps, art)
            if come:
                fr = E.after(fr, j, come, fps)
            capt.write(painter.draw(fr, groups, k / fps, texts))
            k += 1
        last = fr
        if go == "reveal" and E.jumps(tail):
            notes.append(f"WARNING: a camera cut lies in the last moments of clip {i + 1}, under the reveal; end it a little earlier")
    capt.close()
    M.mux(d / "video.mp4", d / "audio.wav", final)
    for f in ("video.mp4", "mix.wav", "audio.wav"):
        (d / f).unlink()
    save(d / "state.json", {"fps": fps, "n": total, "joins": [c["at"] for c in clips[1:]], "starts": [c["at"] for c in clips],
                            "file": final.name})
    dur = total / fps
    print(f"Short {s['id']}: {final}  ({dur:.1f} s, {len(clips)} clips, made in {time.time() - t0:.0f} s)")
    for q in notes:
        print("   " + q)
    if dur > 180:
        print("   WARNING: longer than 3 minutes, YouTube will not treat it as a Short")
    if not groups and s.get("captions"):
        print("   WARNING: none of the caption lines are spoken in this Short")


# what Whisper is known to make up when there is only noise
INVENTED = re.compile(r"subscribe|thank you|thanks for|bye.?bye|see you|next video|la la school", re.I)


def audit(s, w, meta, lines, runs, plan, dark, heard_now):
    """what a careful viewer would complain about in the finished Short, found by measuring"""
    clips, voice, _ = cuts(s, meta, runs)
    probs, _ = problems(s, meta, runs)
    words = [q for l in lines for q in l["words"]]
    means = load(w / "means.json", [])
    # sentences cut in two, also at cuts marked "exact"
    for name, items in (("clip", clips), ("voice", voice)):
        for i, c in enumerate(items):
            if c.get("ok") or (name == "clip" and c.get("sound", "own") != "own"):
                continue
            for side, t in (("starts", c["from"]), ("stops", c["to"])):
                near = [o for k, o in enumerate(clips + voice) if o is not c and abs((o["to"] if side == "starts" else o["from"]) - t) < 0.2]
                if near or not any(p + 0.15 < t < q - 0.25 for p, q in runs):
                    continue  # the speech simply goes on in another clip, or there is a pause here
                before = [q for q in words if q["b"] <= t + 0.1]
                after = [q for q in words if q["a"] >= t - 0.1]
                if before and after and after[0]["a"] - before[-1]["b"] < 0.25:
                    probs.append(f"{name} {i + 1} {side} inside a sentence at {t:.1f}: ...{C.roman(before[-1]['w'])} | {C.roman(after[0]['w'])}...")
    # speech that the viewer gets no caption for
    span = {l["id"]: (l["a"], l["b"]) for l in lines}
    caps = [span.get(k) or tuple(map(float, k.split("-"))) for k in s.get("captions", {})]
    at = 0.0
    for i, c in enumerate(clips):
        if c.get("sound", "own") == "own" and not c.get("ok"):
            for m in means:
                a, b = max(m["a"], c["from"]), min(m["b"], c["to"])
                got = sum(max(0, min(b, q) - max(a, p)) for p, q in caps)
                if b - a > 1.2 and got < 0.35 * (b - a):
                    probs.append(f"clip {i + 1} at {at + a - c['from']:.0f} s: {b - a:.1f} s of speech without a caption: {m['text'][:110]}")
        d = c["to"] - c["from"]
        if c.get("text"):
            show, need = min(d, float(c.get("text_for", 99))), 0.5 + 0.28 * len(c["text"].split())
            if show < need and not (i and clips[i - 1].get("text") == c["text"]) and not (i + 1 < len(clips) and clips[i + 1].get("text") == c["text"]):
                probs.append(f"clip {i + 1}: the text is up for {show:.1f} s, reading it takes {need:.1f} s")
        if i in dark and not c.get("ok"):
            probs.append(f"clip {i + 1} at {at:.0f} s is so dark that little can be seen")
        # words where nobody in the vlog speaks: a song under the picture
        if c.get("sound", "own") == "own" and not c.get("ok") and sum(max(0, min(q, c["to"]) - max(p, c["from"])) for p, q in runs) < 0.3:
            sung = [q["text"] for q in heard_now if min(q["b"], at + d) - max(q["a"], at) > 0.6 * (q["b"] - q["a"]) and len(q["text"].split()) > 3 and not INVENTED.search(q["text"])]
            if sung:
                probs.append(f"clip {i + 1} at {at:.0f} s: words but nobody speaks, probably a song (copyright, and it stops at the cut): {sung[0][:70]}")
        at += d
    # the same picture twice
    every = [(o["id"], i, c) for o in plan["shorts"] if o["id"] == s["id"] or not (o.get("test") or s.get("test")) for i, c in enumerate(cuts(o, meta, runs)[0])]
    for i, c in enumerate(clips):
        for oid, j, o in every:
            if not c.get("ok") and not o.get("ok") and (oid, j) > (s["id"], i) and min(c["to"], o["to"]) - max(c["from"], o["from"]) > 1.5:
                probs.append(f"clip {i + 1} is shown again in " + (f"clip {j + 1}" if oid == s["id"] else f"Short {oid}, clip {j + 1}"))
    return probs


def cmd_check(a):
    """the last step: every finished Short is measured, listened to and pictured"""
    w = current()
    plan = load(w / "plan.json")
    meta, lines, runs = load(w / "meta.json"), load(w / "lines.json"), load(w / "runs.json", [])
    model = None
    rows, moves, tw, th = [], [], 150, 266
    for sid in pick(a.shorts, plan):
        st = load(w / f"s{sid:02d}" / "state.json") or die(f"Short {sid} is not rendered yet")
        s = next(q for q in plan["shorts"] if q["id"] == sid)
        f = ROOT / "output" / w.name / ("test" if s.get("test") else "") / st["file"]
        ends = st["starts"][1:] + [st["n"]]
        ts = [((p + (q - p) * u) / st["fps"], i) for i, (p, q) in enumerate(zip(st["starts"], ends)) for u in (0.15, 0.85)]

        def grab(z):
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{z[0]:.2f}", "-i", str(f), "-frames:v", "1", "-an", "-vf", f"scale={tw}:{th}",
                                "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True)
            return np.frombuffer(r.stdout, np.uint8).reshape(th, tw, 3) if len(r.stdout) == tw * th * 3 else np.zeros((th, tw, 3), np.uint8)

        with ThreadPoolExecutor(4) as ex:
            shots = list(zip(ts, ex.map(grab, ts)))
        rows += [(f"#{sid}[{i + 1}] {t:.0f}s", fr) for (t, i), fr in shots]
        for i, c in enumerate(s["clips"]):  # every transition, picture by picture
            if not (c.get("in") or "split" in c or "flash" in c) or i >= len(st["starts"]):
                continue
            step = 1 if c.get("in") and c["in"] != "reveal" else 2
            first = st["starts"][i] - (10 * step if c.get("in") == "reveal" else 5 if c.get("in") else 0)
            n, step = (12, step) if c.get("in") else (12, max(1, (ends[i] - st["starts"][i]) // 12) if "flash" in c else 2)
            zs = [((first + q * step + 0.5) / st["fps"], i) for q in range(n) if 0 <= first + q * step < st["n"]]
            with ThreadPoolExecutor(4) as ex:
                moves += [(f"#{sid}[{i + 1}] {t:.2f}", fr) for (t, _), fr in zip(zs, ex.map(grab, zs))]
        light = {}
        for (_, i), fr in shots:  # the middle of the picture, away from our own text
            light[i] = max(light.get(i, 0), float(fr[60:170].mean()))
        now = []
        if not a.no_sound:
            model = model or M.load_model("large-v3-turbo")
            x = M.pcm16(f, w)
            print(f"Short {sid}, heard in the finished file (clips start at {', '.join(f'{p / st["fps"]:.1f}' for p in st['starts'])}):")
            dur = st["n"] / st["fps"]
            now = M.listen(model, x, [[p, min(dur, p + 14)] for p in np.arange(0, dur, 14)], "en", M.PROMPT)
            for q in now:
                print(f"   {q['a']:.1f}-{q['b']:.1f} {q['text'][:200]}")
        found = audit(s, w, meta, lines, runs, plan, {i for i, v in light.items() if v < 24}, now)
        print(f"Short {sid}: " + (f"{len(found)} TO FIX" if found else "measured, nothing to fix"))
        for q in found:
            print("   - " + q)
        save(w / f"s{sid:02d}" / "state.json", {**st, "checked": len(found) if not a.no_sound else None})
    (w / "transitions.jpg").unlink(missing_ok=True)
    if moves:
        C.sheet(moves, 12, tw, th, w / "transitions.jpg")
        print(f"look: {w / 'transitions.jpg'}   (each transition, one row)")
    for f in w.glob("check_*.jpg"):
        f.unlink()
    for i in range(0, len(rows), 50):
        p = w / f"check_{i // 50 + 1}.jpg"
        C.sheet(rows[i:i + 50], 10, tw, th, p)
        print(f"look: {p}")


def cmd_clean(a):
    """working pictures and test copies; the plan, the transcript and the finished files stay"""
    w = current()
    out = ROOT / "output" / w.name
    ids = {f"s{s['id']:02d}" for s in (load(w / "plan.json") or {"shorts": []})["shorts"]}
    old = [f for k in ("look_*.jpg", "check_*.jpg", "stills.jpg", "transitions.jpg", "thumbs.jpg") for f in w.glob(k)]
    old += [f for q in w.glob("s[0-9][0-9]") for f in q.iterdir() if q.name not in ids or f.name != "state.json"]
    old += list((out / "test").glob("short_*.mp4"))
    size = sum(f.stat().st_size for f in old)
    for f in old:
        f.unlink()
    for q in [*w.glob("s[0-9][0-9]"), out / "test"]:
        if q.is_dir() and not any(q.iterdir()):
            q.rmdir()
    print(f"deleted {len(old)} working files, {size / 1e6:.1f} MB")


def cmd_status(a):
    w = current()
    print(f"vlog: {w.name}")
    plan = load(w / "plan.json")
    if not plan:
        return print("no plan yet")
    for s in plan["shorts"]:
        sd = load(w / f"s{s['id']:02d}" / "state.json")
        done = sd and (ROOT / "output" / w.name / ("test" if s.get("test") else "") / sd["file"]).exists()
        print(f"{s['id']}. {'TEST ' if s.get('test') else ''}{s.get('title', '')}  {'%.0f s' % (sd['n'] / sd['fps']) if done else 'not rendered'}"
              + ("" if not done else "  NOT CHECKED YET" if sd.get("checked") is None else f"  checked, {sd['checked']} open" if sd["checked"] else "  checked, clean"))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").set_defaults(f=cmd_init)
    q = sub.add_parser("prep"); q.set_defaults(f=cmd_prep)
    q.add_argument("video"); q.add_argument("--model", default="large-v3-turbo"); q.add_argument("--language")
    q.add_argument("--redo", action="store_true")
    q = sub.add_parser("look"); q.set_defaults(f=cmd_look); q.add_argument("ranges", nargs="+"); q.add_argument("--every", type=float, default=1.0)
    q = sub.add_parser("examples"); q.set_defaults(f=cmd_examples); q.add_argument("--max", type=int, default=5)
    for n, f in (("lint", cmd_lint), ("render", cmd_render), ("check", cmd_check)):
        q = sub.add_parser(n); q.set_defaults(f=f); q.add_argument("--shorts", default="all")
    q.add_argument("--no-sound", action="store_true")
    q = sub.add_parser("still"); q.set_defaults(f=cmd_still); q.add_argument("at", nargs="+", type=float)
    q = sub.add_parser("thumb"); q.set_defaults(f=cmd_thumb); q.add_argument("--shorts", default="all")
    sub.add_parser("clean").set_defaults(f=cmd_clean)
    sub.add_parser("titles").set_defaults(f=cmd_titles)
    sub.add_parser("status").set_defaults(f=cmd_status)
    a = p.parse_args()
    quiet()
    try:
        a.f(a)
    finally:
        T.close()


if __name__ == "__main__":
    main()
