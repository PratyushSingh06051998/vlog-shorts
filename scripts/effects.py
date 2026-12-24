"""Transitions and montage clips. A transition only changes the pictures just before and after a cut: the length, the sound and the
captions stay exactly as they are, so it can never cut a voice."""
import cv2
import numpy as np
from PIL import Image

import media as M

W, H = M.W, M.H
KINDS = {"whip-left": (-1, 0), "whip-right": (1, 0), "whip-up": (0, -1), "whip-down": (0, 1), "reveal": None}
OUT, IN, POP = 0.17, 0.27, 0.40  # seconds: whip before the cut, whip after it, cut-out before the cut


def slide(fr, dx, dy, blur):
    """the picture pushed aside; its mirror image fills the gap, with blur along the way"""
    if abs(dx) + abs(dy) < 0.5:
        return fr
    fr = cv2.warpAffine(fr, np.float32([[1, 0, dx], [0, 1, dy]]), (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    k = int(blur) | 1
    return cv2.blur(fr, (k, 1) if dx else (1, k)) if k > 2 else fr


def before(fr, left, kind, fps, art):
    """a frame with `left` more frames until the cut"""
    if kind == "reveal":
        n = round(POP * fps)
        if art is None or left >= n:
            return fr
        return pop(fr, art, (n - left - 1) / max(1, n - 1))
    n = round(OUT * fps)
    if left >= n:
        return fr
    x, y = KINDS[kind]
    p, q = ((n - left) / n) ** 2.2, ((n - left - 1) / n) ** 2.2  # speeds up
    d = 0.75 * (W if x else H)
    return slide(fr, x * d * p, y * d * p, (p - q) * d * 0.8)


def after(fr, j, kind, fps):
    """frame j after the cut"""
    if kind == "reveal":
        return fr
    n = round(IN * fps)
    if j >= n:
        return fr
    x, y = KINDS[kind]
    p, q = (1 - (j + 1) / n) ** 3, (1 - j / n) ** 3  # slows down
    d = 0.75 * (W if x else H)
    return slide(fr, -x * d * p, -y * d * p, (q - p) * d * 0.8)


def traced(fr, box):
    """the thing inside a box (0-1: left, top, right, bottom) cut from its surroundings by colour; for food on a tray and the like"""
    x0, y0, x1, y1 = [round(v * k / 4) for v, k in zip(box, (W, H, W, H))]
    sm = cv2.resize(fr, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    m = np.full(sm.shape[:2], cv2.GC_BGD, np.uint8)
    mid, half = ((x0 + x1) // 2, (y0 + y1) // 2), ((x1 - x0) // 2, (y1 - y0) // 2)
    cv2.ellipse(m, mid, half, 0, 0, 360, cv2.GC_PR_FGD, -1)
    cv2.ellipse(m, mid, (int(half[0] * 0.8), int(half[1] * 0.8)), 0, 0, 360, cv2.GC_FGD, -1)
    cv2.grabCut(cv2.cvtColor(sm, cv2.COLOR_RGB2BGR), m, None, np.zeros((1, 65)), np.zeros((1, 65)), 4, cv2.GC_INIT_WITH_MASK)
    a = np.isin(m, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8) * 255
    a = cv2.morphologyEx(a, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))
    if a.any():  # a clean outline: no bites where the colours are alike
        parts, _ = cv2.findContours(a, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        a[:] = 0
        cv2.fillPoly(a, [cv2.convexHull(max(parts, key=cv2.contourArea))], 255)
        a = (cv2.GaussianBlur(a, (0, 0), 9) > 127).astype(np.uint8) * 255
    a = cv2.resize(cv2.GaussianBlur(a, (0, 0), 3), (W, H), interpolation=cv2.INTER_CUBIC)
    a = np.clip((a.astype(np.float32) - 110) * 8, 0, 255).astype(np.uint8)
    o = Image.fromarray(np.dstack([fr, a]))
    b = o.getchannel("A").getbbox()
    return (o.crop(b), b[:2]) if b else None


def cut_art(fr, box=None):
    """the next clip's subject, in its place, with a white edge -> RGBA, and its middle"""
    import thumb
    o = traced(fr, box) if box else thumb.cut_out(Image.fromarray(fr), box=True)
    if not o:
        return None
    o, (x, y) = o
    if not 0.03 < np.asarray(o.getchannel("A")).mean() / 255 * o.width * o.height / (W * H) < 0.8:
        return None  # a crumb, or nearly the whole picture: no reveal in that
    e, p = thumb.edge(o, 9)
    lay = Image.new("RGBA", (W, H))
    lay.paste(e, (x - p, y - p))
    return np.asarray(lay), (x + o.width / 2, y + o.height / 2)


def pop(fr, art, u):
    """u 0..1: a white shape jumps in a little too big, takes its colours, and settles exactly where the next clip shows it"""
    im, (cx, cy) = art
    s = 0.6 + 0.48 * min(1, u / 0.45) if u < 0.45 else 1.08 - 0.08 * min(1, (u - 0.45) / 0.4)
    im = cv2.warpAffine(im, np.float32([[s, 0, (1 - s) * cx], [0, s, (1 - s) * cy]]), (W, H), flags=cv2.INTER_LINEAR)
    a = im[..., 3:].astype(np.float32) / 255
    white = float(np.clip(1.25 - u * 2.2, 0, 1))
    rgb = im[..., :3].astype(np.float32) * (1 - white) + 255 * white
    return (rgb * a + fr * (1 - a)).astype(np.uint8)


def jumps(pics):
    """is there a camera cut inside these small pictures?"""
    return any(np.abs(a.astype(np.int16) - b).mean() > 38 for a, b in zip(pics[:-1], pics[1:]))


def split(meta, c, fps, back, notes):
    """two or three whole-width pictures on top of each other, sliding in one after another over the last picture of the clip before"""
    n, parts, gap = c["n"], c["split"], 12
    h = (H - gap * (len(parts) - 1)) // len(parts) // 2 * 2
    sw, sh = meta["w"], meta["h"]
    cw, ch = min(sw, sh * W / h), min(sh, sw * h / W)
    rd = []
    for p in parts:
        x = np.clip(p.get("frame", 0.5) * sw - cw / 2, 0, sw - cw)
        y = np.clip(p.get("y", 0.5) * sh - ch / 2, 0, sh - ch)
        rd.append(M.reader(meta, p["from"], n, round(fps / p.get("speed", 1)), [f"crop={int(cw) // 2 * 2}:{int(ch) // 2 * 2}:{int(x) // 2 * 2}:{int(y) // 2 * 2}"], W, h))
    small = [[] for _ in parts]
    for j in range(n):
        full = j + 1 >= (0.27 + 0.1 * len(parts)) * fps
        out = np.full((H, W, 3), 255, np.uint8) if full or back is None else back.copy()
        for i, r in enumerate(rd):
            fr = next(r)
            small[i].append(cv2.resize(fr, (32, 18), interpolation=cv2.INTER_AREA))
            u = np.clip((j + 1 - i * 0.1 * fps) / (0.27 * fps), 0, 1)
            off = round(W * (1 - u) ** 3) * (1 if i % 2 else -1)
            y = i * (h + gap)
            if abs(off) < W:
                a, b = max(0, off), min(W, W + off)
                out[max(0, y - gap):y + h + gap, a:b] = 255  # the white frame comes along
                out[y:y + h, a:b] = fr[:, a - off:b - off]
        yield out
    for i, q in enumerate(small):
        if jumps(q):
            notes.append(f"WARNING: picture {i + 1} of the split screen runs into another scene; start it earlier or use a lower speed")


def flash(meta, c, fps, track, notes):
    """short pictures one after another while the clip's own sound goes on; the last one stays to the end"""
    each, left = round(c.get("each", 0.4) * fps), c["n"]
    for i, p in enumerate(c["flash"]):
        n = left if i == len(c["flash"]) - 1 else min(each, left)
        if n <= 0:
            return
        path, _, _ = track.follow(meta, p["from"], n, fps, p.get("frame", 0.5), [])
        small = []
        for fr in track.frames(meta, {"from": p["from"], "n": n, "path": path}, fps):
            small.append(cv2.resize(fr, (18, 32), interpolation=cv2.INTER_AREA))
            yield fr
        if jumps(small):
            notes.append(f"WARNING: picture {i + 1} of the fast opening runs into another scene")
        left -= n
