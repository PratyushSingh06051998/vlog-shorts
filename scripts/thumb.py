"""Thumbnails, 1080x1920: a background, tilted photo tiles, cut-out people or food with a white edge, and a big title.
All pictures come from the vlog itself. The cut-out is done by macOS (scripts/cutout.swift); nothing is downloaded."""
import subprocess, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import media as M

HERE = Path(__file__).resolve().parent
W, H = 1080, 1920
TOOL = Path.home() / ".vlog-shorts" / "cutout"
YELLOW, RED = (255, 224, 38), (226, 24, 34)


def still(meta, t, size=None):
    """the sharpest of a few frames around t"""
    w, h = size or (meta["w"], meta["h"])
    fr = list(M.reader(meta, max(0, t - 0.1), 5, 15, [], w, h))
    return max(fr, key=lambda f: cv2.Laplacian(cv2.resize(cv2.cvtColor(f, cv2.COLOR_RGB2GRAY), (640, 360)), cv2.CV_64F).var()).copy()


def crop(fr, c):
    h, w = fr.shape[:2]
    x0, y0, x1, y1 = c or (0, 0, 1, 1)
    return fr[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]


def vivid(im, amount=1.0):
    """a little more light, contrast and colour, weak colours first, so skin stays natural"""
    a = np.asarray(im.convert("RGB")).astype(np.float32) / 255
    g = float(np.clip(0.46 / max(float(np.median(a)), 0.05), 1.0, 1.45))
    a = a ** (1 / (1 + (g - 1) * amount))
    a = a + amount * 0.10 * np.sin((a - 0.5) * 2 * np.pi) * 0.5
    grey = a.mean(2, keepdims=True)
    sat = a.max(2, keepdims=True) - a.min(2, keepdims=True)
    a = grey + (a - grey) * (1 + amount * 0.45 * (1 - sat))
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


def cover(im, w, h, x=0.5, y=0.5):
    s = max(w / im.width, h / im.height)
    im = im.resize((max(w, round(im.width * s)), max(h, round(im.height * s))), Image.LANCZOS)
    p, q = int((im.width - w) * x), int((im.height - h) * y)
    return im.crop((p, q, p + w, q + h))


def tool():
    if not TOOL.exists() or TOOL.stat().st_mtime < (HERE / "cutout.swift").stat().st_mtime:
        r = subprocess.run(["swiftc", "-O", str(HERE / "cutout.swift"), "-o", str(TOOL)], capture_output=True, text=True)
        if r.returncode:
            return None
    return TOOL


def cut_out(im, box=False):
    """the subject on a transparent ground, with box=True also its place; None if the Mac finds nothing"""
    t = tool()
    if not t:
        print("WARNING: no cut-outs on this Mac (needs macOS 14 and Apple's command line tools)")
        return None
    with tempfile.TemporaryDirectory() as d:
        im.save(f"{d}/a.png")
        if subprocess.run([str(t), f"{d}/a.png", f"{d}/b.png"], capture_output=True).returncode:
            return None
        o = Image.open(f"{d}/b.png").convert("RGBA")
        o.load()
    a = np.asarray(o.getchannel("A")).copy()
    n, lab, st, _ = cv2.connectedComponentsWithStats((a > 100).astype(np.uint8))
    if n > 1:  # crumbs away
        big = st[1:, 4].max()
        keep = np.isin(lab, [i for i in range(1, n) if st[i, 4] > big * 0.06])
        a[~cv2.dilate(keep.astype(np.uint8), np.ones((9, 9))).astype(bool)] = 0
    o.putalpha(Image.fromarray(a))
    b = o.getchannel("A").point(lambda v: 255 if v > 100 else 0).getbbox()
    if not b:
        return None
    return (o.crop(b), b[:2]) if box else o.crop(b)


def edge(o, px=11):
    """white line and soft shadow round a cut-out"""
    p = px * 5
    big = Image.new("RGBA", (o.width + 2 * p, o.height + 2 * p))
    big.paste(o, (p, p))
    a = np.asarray(big.getchannel("A"))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1,) * 2)
    line = Image.fromarray(cv2.GaussianBlur(cv2.dilate(a, k), (0, 0), 1.3))
    out = Image.new("RGBA", big.size)
    out.paste((0, 0, 0, 150), (0, 0), line.filter(ImageFilter.GaussianBlur(px * 1.6)).point(lambda v: v * 0.62))
    white = Image.new("RGBA", big.size, (255, 255, 255, 0))
    white.putalpha(line)
    return Image.alpha_composite(Image.alpha_composite(out, white), big), p


def font(size):
    for f in ("/System/Library/Fonts/Supplemental/Impact.ttf", HERE.parent / "assets/fonts/Montserrat-Bold.ttf"):
        if Path(f).exists():
            return ImageFont.truetype(str(f), size)


def line_image(text, width, most, box=None):
    """one title line as wide as allowed; *yellow* words; box = red or yellow strip behind it"""
    parts = [(t, i % 2) for i, t in enumerate(text.split("*")) if t]
    full = "".join(t for t, _ in parts)
    size = most
    while font(size).getlength(full) > width - (70 if box else 30) and size > 40:
        size -= 4
    f, s = font(size), max(6, size // 13)
    up, down = f.getbbox("H")[1], f.getbbox("H")[3]
    pad = (34, 22) if box else (s + 4, s + 4)
    im = Image.new("RGBA", (round(f.getlength(full)) + 2 * pad[0], down - up + 2 * pad[1]))
    d = ImageDraw.Draw(im)
    if box:
        d.rounded_rectangle((0, 0, im.width - 1, im.height - 1), 16, fill=RED if box == "red" else YELLOW)
    x = pad[0]
    for t, hot in parts:
        col = YELLOW if hot else (255, 255, 255)
        if box == "yellow":
            col = RED if hot else (15, 15, 15)
        d.text((x, pad[1] - up), t, font=f, fill=col, stroke_width=0 if box else s, stroke_fill=(8, 8, 8))
        x += f.getlength(t)
    return im


def paste(base, im, cx, cy, tilt=0):
    if tilt:
        im = im.rotate(tilt, expand=True, resample=Image.BICUBIC)
    lay = Image.new("RGBA", base.size)
    lay.paste(im, (round(cx - im.width / 2), round(cy - im.height / 2)))
    return Image.alpha_composite(base, lay)


def make(t, meta, dst):
    """t: {"back": {at, x, blur?, dark?}, "tiles": [{at, crop, to, w, tilt, shape?}], "cut": [{at, crop, to, h, tilt?}], "title": [...], "title_y"?}"""
    tiles, cuts = t.get("tiles", []), t.get("cut", [])
    want = [t["back"], *tiles, *cuts]
    with ThreadPoolExecutor(3) as ex:
        frames = dict(zip([q["at"] for q in want], ex.map(lambda q: still(meta, q["at"]), want)))
    b = t["back"]
    im = cover(vivid(Image.fromarray(crop(frames[b["at"]], b.get("crop")))), W, H, b.get("x", 0.5), b.get("y", 0.5))
    im = im.filter(ImageFilter.GaussianBlur(b.get("blur", 0)))
    yy = np.linspace(0, 1, H)[:, None, None]
    shade = 1 - b.get("dark", 0.12) - 0.42 * np.clip(1 - yy / 0.36, 0, 1) - 0.25 * np.clip((yy - 0.8) / 0.2, 0, 1)
    im = Image.fromarray((np.asarray(im) * np.clip(shade, 0.2, 1)).astype(np.uint8)).convert("RGBA")
    for q in tiles:
        w = round(q["w"] * W)
        h = round(w * q.get("shape", 1.0))
        p = cover(vivid(Image.fromarray(crop(frames[q["at"]], q.get("crop")))), w, h)
        fr = Image.new("RGBA", (w + 28, h + 28), (255, 255, 255, 255))
        fr.paste(p, (14, 14))
        sh = Image.new("RGBA", (fr.width + 80, fr.height + 80))
        sh.paste((0, 0, 0, 170), (40, 48, 40 + fr.width, 48 + fr.height))
        sh = sh.filter(ImageFilter.GaussianBlur(16))
        sh.paste(fr, (40, 40))
        im = paste(im, sh, q["to"][0] * W, q["to"][1] * H, q.get("tilt", 0))
    top = None
    for q in cuts:
        o = cut_out(vivid(Image.fromarray(crop(frames[q["at"]], q.get("crop"))), 0.85))
        if o is None:
            print(f"WARNING: nothing to cut out at {q['at']} s; choose another moment")
            continue
        s = q["h"] * H / o.height
        o, p = edge(o.resize((round(o.width * s), round(o.height * s)), Image.LANCZOS))
        # "to" is the middle of the bottom edge
        im = paste(im, o, q["to"][0] * W, q["to"][1] * H - (o.height - 2 * p) / 2, q.get("tilt", 0))
    y = t.get("title_y", 0.09) * H
    for i, l in enumerate(t["title"]):
        l = l if isinstance(l, dict) else {"text": l}
        g = line_image(l["text"], W * 0.92, l.get("size", 250), l.get("box"))
        im = paste(im, g, W / 2, y + g.height / 2, l.get("tilt", 0))
        y += g.height + 8
    im.convert("RGB").save(dst, quality=93)
    return dst
