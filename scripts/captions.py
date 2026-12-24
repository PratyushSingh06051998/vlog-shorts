"""captions in English letters, timed to the spoken words, and contact sheets"""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Montserrat-Bold.ttf"
STYLE = {"language": "hi", "caption_size": 88, "caption_y": 0.70, "accent": "#FFD93D", "uppercase": False, "max_words": 3}


def style(root):
    p = Path(root) / "style.json"
    return {**STYLE, **(json.loads(p.read_text(encoding="utf-8")) if p.exists() else {})}


# ---------------------------------------------------------------- Hindi script -> English letters (for reading only)

_C = {"क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n", "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh",
      "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l",
      "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h", "ळ": "l"}
_N = {"क": "q", "ख": "kh", "ग": "g", "ज": "z", "ड": "d", "ढ": "dh", "फ": "f"}  # with a dot below
_V = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e"}
_M = {"ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "e"}


def _word(w):
    out = []  # [text, has a silent-able 'a']
    for ch in unicodedata.normalize("NFD", w):
        if ch in _C:
            out.append([_C[ch], True, ch])
        elif ch == "़" and out:
            out[-1][0] = _N.get(out[-1][2], out[-1][0])
        elif ch in _M and out:
            out[-1][0] += _M[ch]
            out[-1][1] = False
        elif ch == "्" and out:
            out[-1][1] = False
        elif ch in _V:
            out.append([_V[ch], False, ""])
        elif ch in "ंँ" and out:
            if out[-1][1]:
                out[-1][0] += "a"
                out[-1][1] = False
            out.append(["n", False, ""])
        elif ch == "।":
            out.append([".", False, ""])
        elif "०" <= ch <= "९":
            out.append([str(ord(ch) - ord("०")), False, ""])
        elif ch not in "ः\u200c\u200d":
            out.append([ch, False, ""])
    letters = [i for i, o in enumerate(out) if o[0][-1:].isalpha()]
    vowel = lambda o: o[1] or o[0][-1] in "aeiou"
    for i in reversed(range(len(out))):  # drop the unspoken 'a': at the end, and between two sounded syllables
        if not out[i][1]:
            continue
        end = letters and i == letters[-1] and len(letters) > 1
        mid = 0 < i < len(out) - 1 and vowel(out[i - 1]) and vowel(out[i + 1]) and not end and out[i + 1][2]
        if not (end or mid):
            out[i][0] += "a"
        out[i][1] = not (end or mid)
    return "".join(o[0] for o in out)


def roman(text):
    return " ".join(_word(w) if re.search("[\u0900-\u097f]", w) else w for w in text.split())


# ---------------------------------------------------------------- timing

@lru_cache(None)
def font(size):
    return ImageFont.truetype(str(FONT), size)


@lru_cache(None)
def _has():
    f = font(40)
    miss = bytes(f.getmask("\uffff"))
    return lambda ch: ch.isspace() or bytes(f.getmask(ch)) != miss


def unsupported(text):
    return next((ch for ch in text if not _has()(ch)), None)


def cut_out(sp, p, q):
    """remove output time p..q from a spoken piece (source from, source to, output start)"""
    x, y, o = sp
    e = o + y - x
    if q <= o or p >= e:
        return [sp]
    return ([(x, x + p - o, o)] if p - o > 0.05 else []) + ([(x + q - o, y, q)] if e - q > 0.05 else [])


def timeline(spoken, lines, texts, st, dur):
    """caption groups [{a, b, words: [{t, a, strong}]}] in output time; only lines that have a caption text"""
    toks = []
    for x, y, o in spoken:
        for l in lines:
            if l["id"] not in texts or l["b"] <= x or l["a"] >= y:
                continue
            src = l["words"]
            strong, out = False, []
            for w in texts[l["id"]].split():
                on = strong or w.startswith("*")
                strong = (strong or w.startswith("*")) and not re.search(r"\*\W*$", w[1:] if w.startswith("*") else w)
                out.append((w.replace("*", ""), on))
            out = [z for z in out if z[0]]
            edges = [s["a"] for s in src] + [src[-1]["b"]]  # same number of words: one to one; otherwise spread evenly
            pos = np.linspace(0, len(src), len(out) + 1)
            t = np.interp(pos, np.arange(len(edges)), edges)
            for (w, on), a, b in zip(out, t[:-1], t[1:]):
                if x - 0.05 <= (a + min(b, a + 0.3)) / 2 <= y:
                    toks.append({"t": w.upper() if st["uppercase"] else w, "a": o + max(a, x) - x, "e": o + min(b, y) - x, "strong": on, "line": (l["id"], o)})
    toks.sort(key=lambda z: z["a"])
    groups = []
    for z in toks:
        g = groups[-1] if groups else None
        if (not g or g[-1]["line"] != z["line"] or len(g) >= st["max_words"] or len(" ".join(q["t"] for q in g)) + len(z["t"]) > 17
                or z["a"] - g[-1]["e"] > 0.6 or g[-1]["t"][-1] in ".?!,"):
            groups.append([z])
        else:
            g.append(z)
    out = []
    for i, g in enumerate(groups):
        nxt = groups[i + 1][0]["a"] if i + 1 < len(groups) else dur
        b = min(max(g[-1]["e"] + 0.25, g[0]["a"] + 0.45), nxt, dur)
        if b > g[0]["a"]:
            out.append({"a": round(g[0]["a"], 3), "b": round(b, 3), "said": round(g[-1]["e"], 3), "words": [{"t": z["t"], "a": round(z["a"], 3), "strong": z["strong"]} for z in g]})
    return out


def place(groups, boxes, fps, st, texts=()):
    """keep the captions off the face: one height per run of captions"""
    half = 0.055
    prev = None
    for g in groups:
        fb = [b for b in boxes[int(g["a"] * fps):int(g["b"] * fps) + 1] if b]
        opts = [st["caption_y"], 0.75, 0.62, 0.17]
        if prev and (not groups or g["a"] - prev[1] < 0.8):
            opts.insert(0, prev[0])
        busy = [c["y"] for c in texts if c["a"] < g["b"] and c["b"] > g["a"]]
        opts = [y for y in opts if all(abs(y - q) > 0.13 for q in busy)] or opts

        def hit(y):  # share of frames where the text band touches the face (chin included)
            return np.mean([y - half < b[1] + 0.56 * b[2] and y + half > b[1] - 0.6 * b[2] for b in fb]) if fb else 0

        y = min(opts, key=lambda y: (round(hit(y), 1), opts.index(y)))
        g["y"] = y
        prev = (y, g["b"])


def timed(texts):
    """caption keys like "200.4-204.6": your own wording for a stretch of speech -> made-up transcript lines"""
    out = []
    for k, v in texts.items():
        m = re.fullmatch(r"([\d.]+)-([\d.]+)", k)
        if not m:
            continue
        a, b = float(m[1]), float(m[2])
        ws = v.replace("*", "").split()
        t = np.cumsum([0] + [len(x) + 2 for x in ws]) / max(1, sum(len(x) + 2 for x in ws)) * (b - a) + a
        out.append({"id": k, "a": a, "b": b, "words": [{"a": p, "b": q, "w": x} for x, p, q in zip(ws, t[:-1], t[1:])]})
    return out


def cards(clips, boxes, fps):
    """on-screen text that sets the scene: [{a, b, t, y}], clear of the face"""
    out = []
    for c in clips:
        if not c.get("text"):
            continue
        n = min(c["n"], round(float(c.get("text_for", 99)) * fps))
        fb = [b for b in boxes[c["at"]:c["at"] + n] if b]
        hit = lambda y: round(float(np.mean([y - 0.07 < b[1] + 0.5 * b[2] and y + 0.07 > b[1] - 0.55 * b[2] for b in fb])), 1) if fb else 0
        opts = {"top": [0.15, 0.24, 0.80], "middle": [0.5], "bottom": [0.80]}[c.get("text_at", "top")]
        if "split" in c and "text_at" not in c:
            opts = [1 / len(c["split"])]  # on the seam, where it hides least
        y = min(opts, key=lambda v: (hit(v), opts.index(v)))
        if out and out[-1]["t"] == c["text"] and abs(out[-1]["b"] - c["at"] / fps) < 0.05:
            out[-1]["b"] = (c["at"] + n) / fps  # the same text simply stays
        else:
            out.append({"a": c["at"] / fps, "b": (c["at"] + n) / fps, "t": c["text"], "y": y})
    return out


def zoom(starts, groups, n, fps, amount):
    """scale per frame: slow pushes that alternate per clip, a small punch on the *key words*"""
    push, punch = {"gentle": (0.05, 0.05), "lively": (0.09, 0.09)}.get(amount, (0, 0))
    z = np.ones(n)
    ends = starts[1:] + [n]
    for i, (a, b) in enumerate(zip(starts, ends)):
        u = np.linspace(0, 1, b - a)
        z[a:b] += push * (u if i % 2 == 0 else 1 - u)
    last = -9
    for g in groups:
        t = next((w["a"] for w in g["words"] if w["strong"]), None)
        if not punch or t is None or t - last < 2.5:
            continue
        last = t
        a = int(t * fps)
        nx = min([e for e in ends if e > a] or [n])
        b = min(n, nx, int((g["b"] + 0.5) * fps))
        m = b - a
        if m > 8:
            env = np.minimum(1, np.minimum(np.arange(m) / 4, (m - np.arange(m)) / 8 if b != nx else 9))
            z[a:b] += punch * env * (2 - env)
    return z


# ---------------------------------------------------------------- drawing

class Painter:
    def __init__(self, st, skill=None):
        self.st = st
        self.cache = {}
        h = st["accent"].lstrip("#")
        self.accent = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

    def image(self, words, active):
        key = (tuple((w["t"], w["strong"]) for w in words), active)
        if key in self.cache:
            return self.cache[key]
        size = self.st["caption_size"]
        while True:
            fs = [font(round(size * (1.16 if w["strong"] else 1))) for w in words]
            ws = [f.getlength(w["t"]) for f, w in zip(fs, words)]
            gap = size * 0.27
            total = sum(ws) + gap * (len(ws) - 1)
            if total <= 900 or size < 40:
                break
            size = int(size * 0.93)
        pad = round(size * 0.4)
        im = Image.new("RGBA", (int(total) + 2 * pad, round(size * 1.35) + 2 * pad))
        sh = Image.new("RGBA", im.size)
        d, ds = ImageDraw.Draw(im), ImageDraw.Draw(sh)
        x, base, sw = pad, pad + size, round(size * 0.1)
        for i, (w, f, l) in enumerate(zip(words, fs, ws)):
            col = self.accent if w["strong"] or i == active else (255, 255, 255)
            ds.text((x, base + size * 0.05), w["t"], font=f, fill=(0, 0, 0, 170), anchor="ls", stroke_width=sw, stroke_fill=(0, 0, 0, 170))
            d.text((x, base), w["t"], font=f, fill=col + (255,), anchor="ls", stroke_width=sw, stroke_fill=(12, 12, 12, 255))
            x += l + gap
        a = np.array(Image.alpha_composite(sh.filter(ImageFilter.GaussianBlur(size * 0.08)), im))
        if len(self.cache) > 60:
            self.cache.clear()
        self.cache[key] = a
        return a

    def card(self, text):
        """white words on a dark rounded plate, up to three lines, *key words* in the accent colour"""
        if ("card", text) in self.cache:
            return self.cache["card", text]
        words, strong = [], False
        for w in text.split():
            on = strong or w.startswith("*")
            strong = on and not re.search(r"\*\W*$", w[1:] if w.startswith("*") else w)
            words.append((w.replace("*", ""), on))
        for size in (74, 66, 58, 50, 44):
            f = font(size)
            gap = f.getlength(" ")
            full = sum(f.getlength(w[0]) + gap for w in words)
            for room in [860] if full <= 860 else [full / k * s for k in (2, 3) for s in (1.0, 1.1, 1.25) if full / k * s <= 860] + [860]:  # even rows, no lonely word
                rows = [[]]
                for w in words:
                    if rows[-1] and sum(f.getlength(q[0]) + gap for q in rows[-1]) + f.getlength(w[0]) > room:
                        rows.append([])
                    rows[-1].append(w)
                if len(rows) <= max(1, int(np.ceil(full / 860))) + (0 if full <= 1600 else 1):
                    break
            if len(rows) <= 3:
                break
        wide = [sum(f.getlength(q[0]) for q in r) + gap * (len(r) - 1) for r in rows]
        px, py, lh = 38, 26, round(size * 1.22)
        im = Image.new("RGBA", (int(max(wide)) + 2 * px, lh * len(rows) + 2 * py))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([0, 0, im.width - 1, im.height - 1], 30, fill=(12, 12, 14, 205))
        for i, (r, l) in enumerate(zip(rows, wide)):
            x = (im.width - l) / 2
            for w, on in r:
                d.text((x, py + lh * i + size * 0.98), w, font=f, fill=(self.accent if on else (255, 255, 255)) + (255,), anchor="ls")
                x += f.getlength(w) + gap
        self.cache["card", text] = a = np.array(im)
        return a

    def paint(self, fr, im, y):
        h, w = im.shape[:2]
        H, W = fr.shape[:2]
        x, y = (W - w) // 2, int(y * H - h / 2)
        x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
        im = im[y0 - y:y1 - y, x0 - x:x1 - x]
        out = fr.copy()
        a = im[..., 3:].astype(np.uint16)
        out[y0:y1, x0:x1] = ((im[..., :3] * a + out[y0:y1, x0:x1] * (255 - a) + 127) // 255).astype(np.uint8)
        return out

    def draw(self, fr, groups, t, texts=()):
        for c in texts:
            if c["a"] <= t < c["b"]:
                fr = self.paint(fr, self.card(c["t"]), c["y"])
        g = next((g for g in groups if g["a"] <= t < g["b"]), None)
        if not g:
            return fr
        im = self.image(g["words"], max((i for i, w in enumerate(g["words"]) if w["a"] <= t + 1e-3), default=0))
        u = min(1.0, (t - g["a"]) / 0.13)  # small pop as a group arrives
        k = 0.82 + 0.18 * (1 - (1 - u) ** 3)
        if k < 0.995:
            im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        return self.paint(fr, im, g["y"])


def sheet(items, cols, tw, th, path):
    rows = (len(items) + cols - 1) // cols
    im = Image.new("RGB", (cols * tw, rows * th))
    d = ImageDraw.Draw(im)
    f = font(17)
    for i, (label, fr) in enumerate(items):
        x, y = i % cols * tw, i // cols * th
        im.paste(Image.fromarray(fr), (x, y))
        d.rectangle([x, y, x + d.textlength(label, font=f) + 8, y + 23], fill=(0, 0, 0))
        d.text((x + 4, y + 2), label, font=f, fill=(255, 255, 90))
    im.save(path, quality=82)
