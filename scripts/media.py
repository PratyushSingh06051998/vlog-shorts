"""ffmpeg in and out, audio mixing, transcription, HDR conversion"""
import json, os, re, subprocess, sys, tempfile, wave
from pathlib import Path

import numpy as np

SR = 48000
W, H = 1080, 1920


def run(cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True)
    if r.returncode:
        sys.exit("ERROR: ffmpeg failed: " + r.stderr.decode(errors="replace")[-600:])
    return r


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"ERROR: cannot read {path}: {r.stderr[-200:]}")
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    if not v:
        sys.exit(f"ERROR: no video in {path}")
    w, h = v["width"], v["height"]
    rot = next((abs(int(float(x["rotation"]))) for x in v.get("side_data_list", []) if "rotation" in x), 0)
    if rot % 180 == 90:
        w, h = h, w
    n, q = v.get("avg_frame_rate", "30/1").split("/")
    fps = float(n) / float(q) if float(q) else 30.0
    trc = v.get("color_transfer", "")
    return {"path": str(path), "size": os.path.getsize(path), "w": w, "h": h, "fps": round(fps, 2),
            "out_fps": 30 if fps > 27.5 or fps < 10 else round(fps), "dur": float(d["format"]["duration"]),
            "audio": any(s["codec_type"] == "audio" for s in d["streams"]),
            "hdr": {"arib-std-b67": "hlg", "smpte2084": "pq"}.get(trc, ""), "bt601": v.get("color_space") in ("smpte170m", "bt470bg")}


# ---------------------------------------------------------------- pictures

def lut(kind):
    """HLG / PQ (BT.2020) -> ordinary BT.709 video, as a 3D table that any ffmpeg can apply"""
    p = Path(tempfile.gettempdir()) / f"vlog-shorts-{kind}-1.cube"
    if p.exists():
        return p
    n = 33
    g = np.linspace(0, 1, n)
    b, gr, r = np.meshgrid(g, g, g, indexing="ij")  # red changes fastest
    x = np.stack([r, gr, b], -1).reshape(-1, 3)
    if kind == "hlg":
        a, bb, c = 0.17883277, 0.28466892, 0.55991073
        lin = np.where(x <= 0.5, x ** 2 / 3, (np.exp((x - c) / a) + bb) / 12)
        y = lin @ [0.2627, 0.6780, 0.0593]
        nits = 1000 * lin * np.maximum(y, 1e-6)[:, None] ** 0.2
    else:
        m1, m2, c1, c2, c3 = 0.1593017578, 78.84375, 0.8359375, 18.8515625, 18.6875
        e = x ** (1 / m2)
        nits = 10000 * (np.maximum(e - c1, 0) / (c2 - c3 * e)) ** (1 / m1)
    v = nits / 203  # 203 nits = paper white
    rgb = v @ np.array([[1.6605, -0.5876, -0.0728], [-0.1246, 1.1329, -0.0083], [-0.0182, -0.1006, 1.1187]]).T
    rgb = np.maximum(rgb, 0)
    peak = rgb.max(1, keepdims=True)
    knee, top = 0.75, 1000 / 203  # leave the picture alone up to the knee, roll highlights off above it
    s = np.clip((peak - knee) / (top - knee), 0, 1)
    roll = knee + (1 - knee) * (1 - (1 - s) ** 3.2)
    rgb = np.clip(np.where(peak > knee, rgb / np.maximum(peak, 1e-6) * roll, rgb), 0, 1) ** (1 / 2.2)
    tmp = p.with_suffix(f".{os.getpid()}")
    with open(tmp, "w") as f:
        f.write(f"LUT_3D_SIZE {n}\n")
        np.savetxt(f, rgb, "%.5f")
    os.replace(tmp, p)
    return p


def reader(meta, start, n, fps, vf, w, h, colour=True):
    """yield n rgb frames; repeats the last one if the file ends early"""
    f = [f"fps={fps}"] + vf
    mtx = "bt2020" if meta["hdr"] else "smpte170m" if meta["bt601"] else "bt709"
    f.append(f"scale={w}:{h}:flags=lanczos:in_color_matrix={mtx}" if colour else f"scale={w}:{h}:flags=bilinear")
    if meta["hdr"] and colour:
        f += ["format=gbrp10le", f"lut3d=file='{lut(meta['hdr'])}'"]
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{start:.4f}", "-i", meta["path"], "-t", f"{n / fps + 0.5:.3f}", "-an", "-sn",
                          "-vf", ",".join(f), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size, last = w * h * 3, None
    try:
        for _ in range(n):
            b = p.stdout.read(size)
            if len(b) == size:
                last = np.frombuffer(b, np.uint8).reshape(h, w, 3)
            elif last is None:
                sys.exit(f"ERROR: could not decode the video at {start:.1f} s")
            yield last
    finally:
        p.stdout.close()
        p.kill()
        p.wait()


class Writer:
    def __init__(self, path, fps, crf, size=(W, H)):
        self.path = path
        self.p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-",
                                   "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "fast", "-crf", str(crf),
                                   "-g", str(fps * 2), "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", str(path)],
                                  stdin=subprocess.PIPE)

    def write(self, fr):
        self.p.stdin.write(np.ascontiguousarray(fr).data)

    def close(self):
        self.p.stdin.close()
        if self.p.wait():
            sys.exit(f"ERROR: could not write {self.path}")


def mux(video, wav, out):
    run(["ffmpeg", "-v", "error", "-y", "-i", video, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
         "-shortest", "-movflags", "+faststart", out])


# ---------------------------------------------------------------- sound

def audio(path, start, dur, meta=None):
    n = round(dur * SR)
    out = np.zeros((n, 2), np.float32)
    if n <= 0 or (meta and not meta["audio"]):
        return out
    r = run(["ffmpeg", "-v", "error", "-ss", f"{start:.4f}", "-i", path, "-t", f"{dur + 0.05:.4f}", "-vn", "-af", "aresample=async=1:first_pts=0", "-ac", "2", "-ar", SR, "-f", "f32le", "-"])
    x = np.frombuffer(r.stdout, np.float32).reshape(-1, 2)[:n]
    out[: len(x)] = x
    k = min(int(0.012 * SR), n // 2)  # tiny fades, so a join never clicks
    ramp = np.linspace(0, 1, k, dtype=np.float32)[:, None]
    out[:k] *= ramp
    out[n - k:] *= ramp[::-1]
    return out


def smooth(g, ms=60):
    k = int(SR * ms / 1000)
    if len(g) < 2 or np.ptp(g) == 0:
        return g
    c = np.cumsum(np.pad(g, (k // 2 + 1, k - k // 2 - 1), mode="edge").astype(np.float64))
    return ((c[k - 1:] - np.concatenate([[0], c[: -k]])) / k)[: len(g)].astype(np.float32)


def add(mix, x, at):
    i = round(at * SR)
    if i < 0:
        x, i = x[-i:], 0
    m = min(len(x), len(mix) - i)
    if m > 0:
        mix[i:i + m] += x[:m]


def write_wav(p, x):
    with wave.open(str(p), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def lufs(p):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(p), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    return float(m[-1]) if m else -70.0


def loudness(src, dst, target):
    i = lufs(src)
    g = 0 if i < -55 else min(target - i, 24)
    run(["ffmpeg", "-v", "error", "-y", "-i", src, "-af", f"volume={g:.2f}dB,alimiter=limit=0.84:level=false:attack=3:release=60", "-ar", SR, dst])


# ---------------------------------------------------------------- words

PROMPT = "Bhai yahan snowfall ho rahi hai, gaadi phisal rahi hai, bahut tasty momos hain, chalo chalte hain, dhanyavaad."


def load_model(name):
    from faster_whisper import WhisperModel
    try:  # the graphics chip of an Apple Silicon Mac is several times faster
        return WhisperModel(name, device="mps", compute_type="default")
    except Exception:
        return WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=max(4, (os.cpu_count() or 4) - 2))


def pcm16(src, w, af=""):
    wav = w / "speech.wav"
    run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vn", "-ac", "1", "-ar", "16000"] + (["-af", af] if af else []) + [wav])
    # read the wav here: newer PyAV versions break faster-whisper's own file reader
    with wave.open(str(wav)) as f:
        x = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").astype(np.float32) / 32768
    wav.unlink()
    return x


def speech_runs(src, w):
    """[from, to] of every stretch of unbroken speech; between two of them there is a real pause"""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    x = pcm16(src, w, "highpass=f=110,lowpass=f=7500,afftdn=nr=12:nf=-35,dynaudnorm=f=250:g=11:m=12")
    r = get_speech_timestamps(x, VadOptions(threshold=0.3, min_silence_duration_ms=300, speech_pad_ms=120))
    return [[round(q["start"] / 16000, 2), round(q["end"] / 16000, 2)] for q in r]


def stuck(text):
    return bool(re.search(r"(\S+(?:\s+\S+){0,2})[\s,]*(?:\1[\s,]*){4,}", text))


def listen(m, x, chunks, language, prompt=None):
    """short pieces between pauses: noise in one place can then not spoil the rest"""
    out = []
    for a, b in chunks:
        p = max(0.0, a - 0.2)
        segs, _ = m.transcribe(x[int(p * 16000):int((b + 0.3) * 16000)], language=language, initial_prompt=prompt, word_timestamps=True,
                               condition_on_previous_text=False, beam_size=5, temperature=[0.0, 0.4], max_new_tokens=200)
        segs = list(segs)
        if any(stuck(s.text) for s in segs):  # noise sent it round in circles: once more, repeats forbidden
            segs, _ = m.transcribe(x[int(p * 16000):int((b + 0.3) * 16000)], language=language, initial_prompt=prompt, word_timestamps=True,
                                   condition_on_previous_text=False, beam_size=5, temperature=[0.2, 0.6], max_new_tokens=120, no_repeat_ngram_size=3)
            segs = [s for s in segs if not stuck(s.text)]
        for s in segs:
            out.append({"a": round(p + s.start, 2), "b": round(p + s.end, 2), "text": s.text.strip(), "sure": round(float(s.avg_logprob), 2),
                        "words": [{"a": float(p + q.start), "b": float(p + q.end), "w": q.word.strip()} for q in s.words or []]})
    return out


def transcribe(src, w, model, language, meta):
    """-> lines as spoken, a second hearing that gives the meaning, and the speech runs"""
    if not meta["audio"]:
        return [], [], []
    runs = speech_runs(src, w)
    chunks = []
    for a, b in runs:
        if chunks and a - chunks[-1][1] < 1.5 and b - chunks[-1][0] <= 14:
            chunks[-1][1] = b
        else:
            chunks.append([a, b])
    x = pcm16(src, w)
    print("listening twice on this computer: the words, then the meaning...", flush=True)
    m = load_model(model)
    first = listen(m, x, chunks, None if language == "auto" else language)
    second = [] if language == "en" else listen(m, x, chunks, "en", PROMPT)
    return to_lines([q for s in first for q in s["words"]]), [{k: s[k] for k in ("a", "b", "text", "sure")} for s in second], runs


def whole(a, b, runs, dur):
    """move a cut to a pause, so nobody is cut off mid-sentence -> from, to, what could not be repaired"""
    bad = []
    for p, q in runs:
        if p + 0.05 < a < q - 0.05:
            if a - p <= 1.5:
                a = p - 0.05
            elif q - a <= 0.4:
                a = q + 0.05
            else:
                bad.append(f"starts in the middle of speech; pauses at {p:.1f} and {q:.1f}")
            break
    for p, q in runs:
        if p + 0.05 < b < q + 0.1:
            if b - p <= 0.4 and p - 0.05 > a + 0.8:
                b = p - 0.05
            elif q - b <= 2.5:
                b = q + 0.12
            else:
                bad.append(f"stops in the middle of speech; pauses at {p:.1f} and {q:.1f}")
            break
    nxt = [p for p, _ in runs if p > a + 0.3 and b - 0.15 < p < b]
    return max(0.0, a), min(dur, nxt[0] - 0.01 if nxt else b), bad


def to_lines(words):
    """short lines (a sentence, a pause or 14 words), numbered L1, L2..."""
    lines, cur = [], []

    def flush():
        if cur:
            lines.append({"id": f"L{len(lines) + 1}", "a": round(cur[0]["a"], 2), "b": round(cur[-1]["b"], 2),
                          "text": " ".join(x["w"] for x in cur), "words": list(cur)})
            cur.clear()

    for x in words:
        if not x["w"]:
            continue
        if cur and (x["a"] - cur[-1]["b"] > 0.7 or len(cur) >= 14 or cur[-1]["w"][-1] in ".?!।"):
            flush()
        cur.append(x)
    flush()
    return lines


def probe_audio(p):
    with wave.open(str(p)) as w:
        return w.getnframes() / w.getframerate()
