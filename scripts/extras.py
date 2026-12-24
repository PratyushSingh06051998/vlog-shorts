"""music, sounds and motion on a finished Short, using only what the first render saved.
No transcript, no face tracking, no source video: the clean picture, the voice and the saved timings are enough."""
import json
import re
from pathlib import Path

import cv2
import numpy as np

import captions as C
import media as M

AUDIO = {".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg"}
MOODS = {  # words Claude or the user may use -> words in the track list
    "travel": ["upbeat", "bright", "groovy", "happy"], "adventure": ["driving", "cinematic", "upbeat"], "food": ["groovy", "fun", "warm", "happy"],
    "fun": ["playful", "fun", "quirky"], "calm": ["relaxed", "soft", "warm", "chill"], "scenic": ["spacious", "cinematic", "hopeful", "atmospheric"],
    "emotional": ["hopeful", "piano", "strings"], "night": ["night", "city"], "chill": ["lo-fi", "chill"]}


def find_music(want, mood, skill, root, used, sid):
    own = [p for p in sorted((root / "music").rglob("*")) if p.suffix.lower() in AUDIO] if (root / "music").exists() else []
    lib = json.loads((skill / "assets/music/tracks.json").read_text())
    if want not in ("auto", "") and Path(want).suffix.lower() in AUDIO:
        hit = [p for p in [Path(want).expanduser(), root / want] + [q for q in own if q.name == Path(want).name] if p.is_file()]
        return (hit[0], "") if hit else (None, f"music file not found: {want}")
    w = (mood if want in ("auto", "") else want).lower()
    keys = set(re.findall(r"[a-z\-]+", w))
    keys |= {k for m in list(keys) for k in MOODS.get(m, [])}
    pool = [(p, set(re.findall(r"[a-z\-]+", str(p.relative_to(root / "music")).lower()))) for p in own]
    pool += [(skill / "assets/music" / t["file"], set(t["mood"])) for t in lib if (skill / "assets/music" / t["file"]).exists()]
    if not pool:
        return None, "no music installed: put a track in music/ or run setup.sh again"
    score = lambda x: (len(keys & x[1]) - 5 * (str(x[0]) in used), x[0] in own)
    top = max(map(score, pool))
    best = [p for p, m in pool if score((p, m)) == top]
    p = best[sid % len(best)]
    used.append(str(p))
    return p, ""


def bed(track, dur, speech):
    """the track, quiet, and quieter still under every spoken word"""
    x = M.audio(track, 0, min(dur + 40, 400))
    x = x[: len(x) - next((i for i in range(0, len(x), M.SR) if np.abs(x[len(x) - i - M.SR:len(x) - i]).max(initial=0) > 1e-4), 0)]
    n = round(dur * M.SR)
    q = M.SR // 4
    r = np.sqrt((x[: len(x) // q * q].reshape(-1, q, 2) ** 2).mean((1, 2)))
    if len(r):  # skip a slow intro
        x = x[min(int((r > 0.6 * np.median(r[r > 0]) if (r > 0).any() else r >= 0).argmax()) * q, max(0, 30 * M.SR)):]
    if len(x) < M.SR:
        return np.zeros((n, 2), np.float32)
    x = np.tile(x, (n // len(x) + 1, 1))[:n].copy()
    rms = np.sqrt((x ** 2).mean()) + 1e-9
    g = np.full(n, 10 ** (-23 / 20), np.float32)
    for a, b in speech:
        g[max(0, int((a - 0.25) * M.SR)):int((b + 0.35) * M.SR)] = 10 ** (-32 / 20)
    g = M.smooth(g, 350) / rms
    f = min(int(0.3 * M.SR), n)
    g[:f] *= np.linspace(0, 1, f)
    f = min(int(1.2 * M.SR), n)
    g[n - f:] *= np.linspace(1, 0, f)
    return x * g[:, None]


def zoom_path(st, amount):
    """scale per frame: slow pushes that alternate per clip, and a small punch on the *key words*"""
    n, fps = st["n"], st["fps"]
    push, punch = {"gentle": (0.05, 0.05), "lively": (0.09, 0.09)}[amount]
    z = np.ones(n)
    ends = st["starts"][1:] + [n]
    for i, (a, b) in enumerate(zip(st["starts"], ends)):
        u = np.linspace(0, 1, b - a)
        z[a:b] += push * (u if i % 2 == 0 else 1 - u)
        if amount == "lively" and i:  # lands with a short settle after each join
            k = min(8, b - a)
            z[a:a + k] += 0.10 * (1 - np.arange(k) / k) ** 3
    last = -9
    for g in st["groups"]:
        t = next((w["a"] for w in g["words"] if w["strong"]), None)
        if t is None or t - last < 2.5:
            continue
        last = t
        a, b = int(t * fps), min(n, int((g["b"] + 0.5) * fps))
        nx = min([e for e in ends if e > a] or [n])
        b = min(b, nx)
        m = b - a
        if m > 8:
            env = np.minimum(1, np.minimum(np.arange(m) / 4, (m - np.arange(m)) / 8 if b != nx else 9))
            z[a:b] += punch * env * (2 - env)
    return z


def make(sid, d, st, out, a, style, skill, root, used):
    fps, n = st["fps"], st["n"]
    dur = n / fps
    did, warn = [], []
    voice = M.audio(d / "audio.wav", 0, dur)
    mix = voice.copy()
    if a.music != "none":
        track, why = find_music(a.music, st["mood"], skill, root, used, sid)
        if track:
            mix += bed(track, dur, st["speech"])
            did.append(f"music: {track.stem}")
        else:
            warn.append(why)
    hits = []
    if a.sfx == "light":
        last = -9
        for j in st["joins"]:
            if j / fps - last >= 4:
                last = j / fps
                hits.append(("whoosh", last - 0.22))
        last = -9
        for g in st["groups"]:
            for w in g["words"]:
                if w["strong"] and w["a"] - last >= 5:
                    last = w["a"]
                    hits.append(("pop", last))
    for h in a.add:
        m = re.fullmatch(r"(\d+):([\w-]+)@([\d.]+)", h)
        if not m:
            warn.append(f"cannot read --add {h}, use <short>:<sound>@<second>")
        elif int(m[1]) == sid:
            hits.append((m[2], float(m[3])))
    ok = 0
    for name, t in hits:
        p = skill / "assets/sfx" / f"{name}.wav"
        if not p.exists():
            warn.append(f"no sound called {name}; there are: {', '.join(sorted(q.stem for q in p.parent.glob('*.wav')))}")
            continue
        r = M.audio(p, 0, min(M.probe_audio(p), max(0.05, dur - t)))
        M.add(mix, r / (np.abs(r).max() + 1e-6) * 10 ** ({"whoosh": -19, "pop": -17}.get(name, -13) / 20), t)
        ok += 1
    if ok:
        did.append(f"{ok} sound effects")
    video = d / "video.mp4"
    if a.motion != "none":
        did.append(f"{a.motion} motion")
        z = zoom_path(st, a.motion)
        ax, ay = np.full(n, 0.5), np.full(n, 0.45)  # zoom towards the face when there is one
        ends = st["starts"][1:] + [n]
        for p, q in zip(st["starts"], ends):
            b = [x for x in st["boxes"][p:q] if x]
            if b:
                ax[p:q], ay[p:q] = np.clip(np.median([[x[0], x[1]] for x in b], 0), 0.1, 0.9)
        paint = C.Painter(style, skill)
        w = M.Writer(d / "plus.mp4", fps, 18)
        meta = {"path": str(d / "clean.mp4"), "hdr": "", "bt601": False}
        for i, fr in enumerate(M.reader(meta, 0, n, fps, [], M.W, M.H)):
            s = z[i]
            if s > 1.0005:
                fr = cv2.warpAffine(fr, np.float32([[s, 0, (1 - s) * ax[i] * M.W], [0, s, (1 - s) * ay[i] * M.H]]), (M.W, M.H), flags=cv2.INTER_CUBIC,
                                    borderMode=cv2.BORDER_REPLICATE)
            w.write(paint.draw(fr, st["groups"], i / fps))
        w.close()
        video = d / "plus.mp4"
    if not did:
        return f"Short {sid}: nothing added" + "".join(f"\n   {w}" for w in warn)
    M.write_wav(d / "plus_mix.wav", mix * 0.84)
    M.loudness(d / "plus_mix.wav", d / "plus.wav", -14)
    M.mux(video, d / "plus.wav", out)
    return f"Short {sid}: {out}  ({', '.join(did)})" + "".join(f"\n   NOTE: {w}" for w in warn)
