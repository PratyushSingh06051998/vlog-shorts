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
            out.append({"a": round(g[0]["a"], 3), "b": round(b, 3), "words": [{"t": z["t"], "a": round(z["a"], 3), "strong": z["strong"]} for z in g]})
    return out


def place(groups, boxes, fps, st):
    """keep the captions off the face: one height per run of captions"""
    half = 0.055
    prev = None
    for g in groups:
        fb = [b for b in boxes[int(g["a"] * fps):int(g["b"] * fps) + 1] if b]
        opts = [st["caption_y"], 0.75, 0.62, 0.17]
        if prev and (not groups or g["a"] - prev[1] < 0.8):
            opts.insert(0, prev[0])

        def hit(y):  # share of frames where the text band touches the face (chin included)
            return np.mean([y - half < b[1] + 0.56 * b[2] and y + half > b[1] - 0.6 * b[2] for b in fb]) if fb else 0

        y = min(opts, key=lambda y: (round(hit(y), 1), opts.index(y)))
        g["y"] = y
        prev = (y, g["b"])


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

    def draw(self, fr, groups, t):
        g = next((g for g in groups if g["a"] <= t < g["b"]), None)
        if not g:
            return fr
        im = self.image(g["words"], max((i for i, w in enumerate(g["words"]) if w["a"] <= t + 1e-3), default=0))
        u = min(1.0, (t - g["a"]) / 0.13)  # small pop as a group arrives
        k = 0.82 + 0.18 * (1 - (1 - u) ** 3)
        if k < 0.995:
            im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        h, w = im.shape[:2]
        H, W = fr.shape[:2]
        x, y = (W - w) // 2, int(g["y"] * H - h / 2)
        x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
        im = im[y0 - y:y1 - y, x0 - x:x1 - x]
        out = fr.copy()
        a = im[..., 3:].astype(np.uint16)
        out[y0:y1, x0:x1] = ((im[..., :3] * a + out[y0:y1, x0:x1] * (255 - a) + 127) // 255).astype(np.uint8)
        return out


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
