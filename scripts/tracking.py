"""find the person who is speaking and keep them inside a vertical crop"""
import os
import subprocess
from pathlib import Path

os.environ.setdefault("GLOG_minloglevel", "3")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
import cv2
import numpy as np

import media as M


def thumb(fr):
    return cv2.cvtColor(cv2.resize(fr, (64, 36), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY).astype(np.int16)


def cut_frames(th):
    """frame numbers where a new camera shot starts"""
    if len(th) < 3:
        return []
    d = np.array([0.0] + [np.abs(a - b).mean() for a, b in zip(th[1:], th[:-1])])
    out = []
    for i in range(1, len(d)):
        near = np.concatenate([d[max(1, i - 8):i], d[i + 1:i + 9]])
        if d[i] > 14 and d[i] > 3.5 * (np.median(near) + 0.5) and (not out or i - out[-1] > 4):
            out.append(i)
    return out


def count_cuts(path, meta):
    m = {**meta}
    return len(cut_frames([thumb(f) for f in M.reader(m, 0, int(m["dur"] * 15), 15, [], 160, 90, colour=False)]))


_open = []


def close():
    while _open:
        _open.pop().close()


class Tracker:
    STEP = 2  # look for faces on every second frame

    def __init__(self, models):
        self.models = Path(models)
        self.det = self.lm = None

    def _load(self):
        import mediapipe as mp
        from mediapipe.tasks import python as mpp
        from mediapipe.tasks.python import vision
        self.mp = mp
        self.det = cv2.FaceDetectorYN.create(str(self.models / "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.7)
        # the file is handed over as bytes: a path with a space or an accent in it is then no problem
        self.lm = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=mpp.BaseOptions(model_asset_buffer=(self.models / "face_landmarker.task").read_bytes()), num_faces=1,
            min_face_detection_confidence=0.3, min_face_presence_confidence=0.3))
        _open.append(self.lm)

    def mouth(self, fr, x, y, w, h):
        """how open the mouth is, relative to the face; None when it cannot be seen"""
        s = 0.9 * max(w, h)
        cx, cy = x + w / 2, y + h / 2
        a, b = max(0, int(cx - s)), max(0, int(cy - s))
        crop = fr[b:int(cy + s), a:int(cx + s)]
        if min(crop.shape[:2]) < 24:
            return None
        k = 256 / max(crop.shape[:2])
        crop = np.ascontiguousarray(cv2.resize(crop, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC))
        r = self.lm.detect(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=crop)).face_landmarks
        if not r:
            return None
        p = r[0]
        q = lambda i: np.array([p[i].x * crop.shape[1], p[i].y * crop.shape[0]])
        return float(np.linalg.norm(q(13) - q(14)) / max(1e-6, np.linalg.norm(q(10) - q(152))))

    def scan(self, meta, start, n, fps):
        """-> face tracks {i, x, y, w, h, m} in 0-1 units, and the shot starts"""
        if self.det is None:
            self._load()
        dw = min(1920, meta["w"]) if meta["w"] >= meta["h"] else min(1080, meta["w"])
        dw -= dw % 2
        dh = 2 * round(dw * meta["h"] / meta["w"] / 2)
        k = min(1.0, 960 / max(dw, dh))
        sw, sh = round(dw * k), round(dh * k)
        self.det.setInputSize((sw, sh))
        thumbs, found = [], []
        for i, fr in enumerate(M.reader(meta, start, n, fps, [], dw, dh, colour=False)):
            thumbs.append(thumb(fr))
            if i % self.STEP:
                continue
            small = cv2.cvtColor(cv2.resize(fr, (sw, sh), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2BGR)
            _, faces = self.det.detect(small)
            faces = [] if faces is None else sorted((f[:4] / k for f in faces), key=lambda f: -f[3])[:5]
            for x, y, w, h in faces:
                found.append({"i": i, "x": (x + w / 2) / dw, "y": (y + h / 2) / dh, "w": w / dw, "h": h / dh,
                              "m": self.mouth(fr, x, y, w, h) if h >= 0.05 * dh else None})
        shots = [0] + cut_frames(thumbs) + [n]
        asp = meta["w"] / meta["h"]
        tracks = []
        for f in found:
            shot = np.searchsorted(shots, f["i"], "right")
            best = None
            for t in tracks:
                l = t[-1]
                if l["shot"] != shot or l["i"] == f["i"] or f["i"] - l["i"] > fps:
                    continue
                dist = np.hypot((f["x"] - l["x"]) * asp, f["y"] - l["y"]) / max(l["h"], f["h"])
                if dist < 0.9 and 0.5 < f["h"] / l["h"] < 2 and (best is None or dist < best[0]):
                    best = (dist, t)
            f["shot"] = shot
            best[1].append(f) if best else tracks.append([f])
        return [t for t in tracks if len(t) * self.STEP >= 0.3 * fps], shots

    def follow(self, meta, start, n, fps, frame, said):
        """-> per-frame crop centre x (0-1), per-frame face box in the output (cx, cy, h) or None, a note"""
        cw = min(1.0, meta["h"] * 9 / 16 / meta["w"])  # crop width as a share of the picture
        fixed = frame if isinstance(frame, (int, float)) else {"left": cw / 2, "right": 1 - cw / 2, "center": 0.5}.get(str(frame))
        clamp = lambda v: np.clip(v, cw / 2, 1 - cw / 2)
        if isinstance(frame, list):  # [[second, x], ...]: glide from one subject to the next
            t = np.arange(n) / fps
            p = np.full(n, float(frame[0][1]))
            for (_, x0), (t1, x1) in zip(frame[:-1], frame[1:]):
                u = np.clip((t - t1) / 0.7 + 0.5, 0, 1)
                p += (x1 - x0) * u * u * (3 - 2 * u)
            return clamp(p).tolist(), [None] * n, "moved as planned"
        none = [None] * n
        if frame == "fit":
            return "fit", none, "whole picture on a blurred background"
        if frame in ("pan-left", "pan-right"):
            u = np.linspace(0, 1, n)
            u = u * u * (3 - 2 * u)
            reach = min(0.5 - cw / 2, 0.22)
            p = 0.5 + reach * (2 * u - 1) * (1 if frame == "pan-right" else -1)
            return p.tolist(), none, frame
        if fixed is not None:
            return [float(clamp(fixed))] * n, none, f"fixed on {frame}"
        tracks, shots = self.scan(meta, start, n, fps)
        path, boxes, inside, seen, people, scenery = np.full(n, 0.5), [None] * n, 0, 0, 0, 0
        talk = np.zeros(n, bool)
        for a, b in said:
            talk[max(0, int((a - 0.1) * fps)):max(0, int((b + 0.1) * fps))] = True
        for s0, s1 in zip(shots[:-1], shots[1:]):
            mine = [t for t in tracks if s0 <= t[0]["i"] < s1]
            ln = s1 - s0
            cols = []
            for t in mine:
                i = np.array([f["i"] - s0 for f in t])
                fr = np.arange(ln)
                g = {c: np.interp(fr, i, [f[c] for f in t]) for c in "xywh"}
                near = np.abs(fr[:, None] - i[None]).min(1) <= 0.5 * fps
                mi = [(q, f["m"]) for q, f in zip(i, t) if f["m"] is not None]
                act = np.zeros(ln)
                if len(mi) > 4:  # moving lips = the opening keeps changing
                    mm = np.interp(fr, [q for q, _ in mi], [v for _, v in mi])
                    act = np.convolve(np.abs(np.gradient(mm)), np.ones(fps) / fps)[(fps - 1) // 2:][:ln]  # "same" is too long for shots under a second
                cols.append({**g, "on": near, "act": act, "size": float(np.median(g["h"][near]))})
            # strangers in the background of a view are not the subject
            cols = [c for c in cols if c["size"] >= 0.11 or (c["size"] >= 0.055 and (c["act"] * talk[s0:s1]).max(initial=0) > 0.004)]
            if frame in ("face-left", "face-right") and cols:
                cols = [sorted(cols, key=lambda c: c["x"][c["on"]].mean())[0 if frame == "face-left" else -1]]
            if not cols:
                scenery += ln
                continue
            who = self.speaker(cols, talk[s0:s1], fps)
            people = max(people, len(set(who)))
            tx = np.array([cols[w]["x"][j] for j, w in enumerate(who)])
            fw = np.array([cols[w]["w"][j] for j, w in enumerate(who)])
            # a change of speaker is a clean jump when the two sit far apart
            brk = [0] + [j for j in range(1, ln) if who[j] != who[j - 1] and abs(tx[j] - tx[j - 1]) > 0.3 * cw] + [ln]
            for a, b in zip(brk[:-1], brk[1:]):
                path[s0 + a:s0 + b] = self.camera(tx[a:b], fw[a:b], cw, fps)
            for j, w in enumerate(who):
                c, k = cols[w], s0 + j
                if c["on"][j]:
                    seen += 1
                    ox = (c["x"][j] - path[k]) / cw + 0.5
                    inside += 0.0 < ox - c["w"][j] / cw / 2 + 0.03 and ox + c["w"][j] / cw / 2 - 0.03 < 1.0
                    boxes[k] = [round(float(ox), 3), round(float(c["y"][j]), 3), round(float(c["h"][j]), 3)]
        path = clamp(path)
        if not seen:
            return path.tolist(), none, "no face, centred"
        note = f"face followed, inside the frame {100 * inside / seen:.0f}% of the time it is visible"
        if people > 1:
            note += f", switches between {people} speakers"
        if scenery > 0.3 * n:
            note += f", {100 * scenery / n:.0f}% scenery"
        return path.tolist(), boxes, note

    @staticmethod
    def speaker(cols, talk, fps):
        """best sequence of speakers: moving lips while someone talks, no nervous switching"""
        if len(cols) == 1:
            return [0] * len(talk)
        act = np.stack([c["act"] for c in cols], 1)
        size = np.array([c["size"] for c in cols])
        share = act / (act.sum(1, keepdims=True) + 0.002)
        score = share * talk[:, None] + 0.25 * size / size.sum() - 0.8 * ~np.stack([c["on"] for c in cols], 1)
        pay = 0.45 * fps
        best, back = score[0].copy(), []
        for r in score[1:]:
            j = int(best.argmax())
            stay = best >= best[j] - pay
            back.append(np.where(stay, np.arange(len(best)), j))
            best = np.where(stay, best, best[j] - pay) + r
        k = int(best.argmax())
        out = [k]
        for b in reversed(back):
            k = int(b[k])
            out.append(k)
        return out[::-1]

    @staticmethod
    def camera(x, fw, cw, fps):
        """calm operator: hold still for small moves, glide after big ones, never lose the face"""
        dead = 0.09 * cw
        p = np.empty(len(x))
        cur = float(np.median(x[: max(1, fps // 2)]))
        for i, v in enumerate(x):
            cur = min(max(cur, v - dead), v + dead)
            p[i] = cur
        s = 0.3 * fps
        r = int(3 * s)
        k = np.exp(-0.5 * (np.arange(-r, r + 1) / s) ** 2)
        p = np.convolve(np.pad(p, r, mode="edge"), k / k.sum(), "valid")
        room = np.maximum(cw / 2 - fw / 2 - 0.02 * cw, 0)  # as far as the crop may sit from the face
        return np.clip(np.clip(p, x - room, x + room), cw / 2, 1 - cw / 2)

    def frames(self, meta, c, fps):
        """the clip as 1080x1920 frames, from the full-quality source"""
        W, H, n = M.W, M.H, c["n"]
        sw, sh = meta["w"], meta["h"]
        if c["path"] == "fit":
            fh = 2 * round(W * sh / sw / 2)
            if fh >= H:
                fh = H
            for fr in M.reader(meta, c["from"], n, fps, [], W, fh):
                bg = cv2.resize(fr, (int(H * W / fh) // 8 + 1, H // 8), interpolation=cv2.INTER_AREA)
                x = (bg.shape[1] - W // 8) // 2
                bg = cv2.resize(cv2.GaussianBlur(bg[:, x:x + W // 8], (0, 0), 9), (W, H), interpolation=cv2.INTER_LINEAR)
                bg = cv2.convertScaleAbs(bg, alpha=0.6)
                y = (H - fh) // 2
                bg[y:y + fh] = fr
                yield bg
            return
        path = np.array(c["path"])
        cw = min(sw, sh * 9 / 16)
        ch = min(sh, cw * 16 / 9)  # a source taller than 9:16 keeps its middle
        k = H / ch
        lo = max(0, int((path.min() * sw - cw / 2)) - 4) // 2 * 2
        hi = min(sw, int((path.max() * sw + cw / 2)) + 6) // 2 * 2
        rw = 2 * round((hi - lo) * k / 2)
        kx = rw / (hi - lo)
        vf = [f"crop={hi - lo}:{int(ch) // 2 * 2}:{lo}:{int((sh - ch) / 2) // 2 * 2}"]
        for fr, x in zip(M.reader(meta, c["from"], n, fps, vf, max(rw, W), H), path):
            off = float(np.clip((x * sw - cw / 2 - lo) * kx, 0, max(rw, W) - W))
            if abs(off - round(off)) < 0.02:
                yield fr[:, round(off):round(off) + W]
            else:  # sub-pixel, so slow moves do not stutter
                yield cv2.warpAffine(fr, np.float32([[1, 0, -off], [0, 1, 0]]), (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
