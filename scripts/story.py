"""Render a narrated "story inside a painting" video from a story JSON.

Free, open pipeline, CPU only:
  - painting: The Met Open Access (CC0)
  - depth for 2.5D parallax: Depth Anything V2 Small (Apache-2.0)
  - narration: Kokoro-82M (Apache-2.0)
  - ambience: scripts/soundscape.py (procedural, original)

    python3 scripts/story.py stories/death-of-socrates.json out/
    python3 scripts/story.py stories/x.json out/ --fake   # no models (layout test)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
import wave

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
SR = 24000            # Kokoro output rate
LEAD, PAD, OV = 0.35, 0.75, 0.6   # s before speech, after speech, crossfade
FONT_DIR = "/usr/share/fonts/truetype/dejavu"
HERE = os.path.dirname(os.path.abspath(__file__))


def font(name, size):
    return ImageFont.truetype(os.path.join(FONT_DIR, name), size)


# ---------------------------------------------------------------- inputs
def fetch_painting(met_id, cache, crop=None):
    path = os.path.join(cache, f"{met_id}.jpg")
    if not os.path.exists(path):
        meta = json.load(urllib.request.urlopen(
            f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{met_id}"))
        if not meta.get("isPublicDomain"):
            sys.exit(f"{met_id} is not public domain")
        urllib.request.urlretrieve(meta["primaryImage"], path)
    img = cv2.cvtColor(cv2.imread(path), cv2.COLOR_BGR2RGB)
    if crop:  # [x0, y0, x1, y1] fractions: trims frames / colour targets
        h, w = img.shape[:2]
        img = img[int(crop[1] * h):int(crop[3] * h), int(crop[0] * w):int(crop[2] * w)].copy()
    return img


def depth_map(img, fake):
    small = cv2.resize(img, (1600, int(1600 * img.shape[0] / img.shape[1])),
                       interpolation=cv2.INTER_AREA)
    if fake:
        d = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), (0, 0), 25)
    else:
        from transformers import pipeline
        dp = pipeline("depth-estimation", model="depth-anything/Depth-Anything-V2-Small-hf")
        d = np.array(dp(Image.fromarray(small))["depth"])
    d = cv2.GaussianBlur(d.astype(np.float32), (0, 0), 3)
    d = (d - d.min()) / (d.max() - d.min() + 1e-6)          # 1 = near
    return cv2.resize(d, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_LINEAR)


def narrate(story, fake):
    """Return per scene: (audio float32 @SR, [(text, seconds), ...])."""
    out = []
    if story.get("ambient"):
        # no voice: each scene lasts its "dur"; its text is shown as captions
        for s in story["scenes"]:
            n = max(s["dur"] - LEAD - PAD, 0.5)
            out.append((np.zeros(int(SR * n), np.float32), [(s["text"], n)]))
        return out
    if fake:
        for s in story["scenes"]:
            segs = [(t.strip() + ".", 0.36 * len(t.split()))
                    for t in s["text"].split(".") if t.strip()]
            out.append((np.zeros(int(SR * sum(d for _, d in segs)), np.float32), segs))
        return out
    from kokoro import KPipeline
    pipe = KPipeline(lang_code=story.get("lang", "a"))
    for s in story["scenes"]:
        auds, segs = [], []
        for gs, _ps, audio in pipe(s["text"], voice=story["voice"],
                                   speed=story.get("speed", 1.0), split_pattern=r"(?<=[.!?:])\s+"):
            a = np.asarray(audio, dtype=np.float32)
            a = np.concatenate([a, np.zeros(int(SR * 0.18), np.float32)])
            auds.append(a)
            segs.append((gs.strip(), len(a) / SR))
        out.append((np.concatenate(auds), segs))
    return out


# ---------------------------------------------------------------- visuals
def ease(t):
    return 0.5 - 0.5 * np.cos(np.pi * min(max(t, 0.0), 1.0))


class Frames:
    def __init__(self, img, depth, story):
        self.img = img.astype(np.float32)
        self.depth = depth
        self.IH, self.IW = img.shape[:2]
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        self.u = xx / W - 0.5
        self.v = yy / H - 0.5
        r = np.sqrt((self.u * 1.0) ** 2 + (self.v * 0.75) ** 2)
        self.vig = np.clip(1.15 - 1.1 * r ** 1.6, 0.35, 1.0)[..., None].astype(np.float32)
        rng = np.random.default_rng(7)
        self.grain = [rng.normal(0, 2.5, (H, W, 1)).astype(np.float32) for _ in range(6)]
        # letterboxed "full" layout
        fw = W
        fh = int(self.IH * fw / self.IW)
        self.full_fg = cv2.resize(img, (fw, fh), interpolation=cv2.INTER_AREA).astype(np.float32)
        k = max(H / self.IH, W / self.IW)  # cover the whole frame, also for tall paintings
        bg = cv2.resize(img, (int(self.IW * k) + 1, int(self.IH * k) + 1), interpolation=cv2.INTER_AREA)
        x0 = (bg.shape[1] - W) // 2; y0 = (bg.shape[0] - H) // 2
        bg = cv2.GaussianBlur(bg[y0:y0 + H, x0:x0 + W], (0, 0), 40).astype(np.float32) * 0.35
        self.full_bg = bg

    def crop_scene(self, s, t):
        e = ease(t)
        z = s["zoom"][0] + (s["zoom"][1] - s["zoom"][0]) * e
        ch = s["h"] * self.IH
        cw = ch * W / H
        cx = s["cx"] * self.IW + s["pan"][0] * cw * e
        cy = s["cy"] * self.IH + s["pan"][1] * ch * e
        sx = (cx + self.u * cw / z).astype(np.float32)
        sy = (cy + self.v * ch / z).astype(np.float32)
        d = cv2.remap(self.depth, sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        amp = s.get("par", 0.02) * cw * (2 * e - 1)
        mx = (sx + amp * (d - 0.5)).astype(np.float32)
        my = (sy + 0.3 * amp * (d - 0.5)).astype(np.float32)
        return cv2.remap(self.img, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)

    def full_scene(self, s, t):
        e = ease(t)
        z = s["zoom"][0] + (s["zoom"][1] - s["zoom"][0]) * e
        frame = self.full_bg.copy()
        fg = cv2.resize(self.full_fg, None, fx=z, fy=z, interpolation=cv2.INTER_LINEAR)
        fh, fw = fg.shape[:2]
        maxh = H - 160
        if fh > maxh:  # tall painting: fit to height, centre on the blurred background
            k = maxh / fh
            fg = cv2.resize(fg, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
            fh, fw = fg.shape[:2]
            fw = min(fw, W); fg = fg[:, :fw]
            y0 = max((H - fh) // 2 - 60, 0); x0 = (W - fw) // 2
            frame[y0:y0 + fh, x0:x0 + fw] = fg
            return frame
        x0 = (fw - W) // 2
        fg = fg[:, x0:x0 + W]
        y0 = (H - fh) // 2 - 60
        frame[y0:y0 + fh] = fg
        return frame

    def render(self, s, t):
        return self.full_scene(s, t) if s.get("type") == "full" else self.crop_scene(s, t)

    def finish(self, f, i):
        flick = 1.0 + 0.025 * np.sin(i * 0.37) * np.sin(i * 0.071)
        f = f * self.vig * flick
        f[..., 0] *= 1.03
        f[..., 2] *= 0.95
        f += self.grain[i % len(self.grain)]
        return np.clip(f, 0, 255)


def text_layer(lines, fnt, y, fill=(255, 255, 255), stroke=6, spacing=10):
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    for ln in lines:
        w = d.textlength(ln, font=fnt)
        d.text(((W - w) / 2, y), ln, font=fnt, fill=fill + (255,),
               stroke_width=stroke, stroke_fill=(0, 0, 0, 200))
        y += fnt.size + spacing
    a = np.asarray(lay).astype(np.float32)
    return a[..., :3], a[..., 3:] / 255.0


def wrap(text, fnt, maxw):
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=fnt) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


def caption_chunks(segs, start):
    """Split each spoken segment into short on-screen chunks with times."""
    out, t = [], start
    for text, dur in segs:
        words = text.split()
        groups, cur = [], []
        for w in words:
            cur.append(w)
            if len(cur) >= 5 or w.endswith((",", ".", "?", "!", ":")) and len(cur) >= 2:
                groups.append(cur)
                cur = []
        if cur:
            groups.append(cur)
        speech = max(dur - 0.18, 0.1)
        total = sum(len(" ".join(g)) for g in groups) or 1
        for g in groups:
            gd = speech * len(" ".join(g)) / total
            out.append((t, t + gd, " ".join(g)))
            t += gd
        t += dur - speech
    return out


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("story")
    ap.add_argument("outdir")
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--cache", default="/tmp/story-cache")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    os.makedirs(a.cache, exist_ok=True)
    story = json.load(open(a.story))
    slug = story["slug"]

    img = fetch_painting(story["met_id"], a.cache, story.get("crop"))
    print("depth...", flush=True)
    depth = depth_map(img, a.fake)
    print("voice...", flush=True)
    voice = narrate(story, a.fake)
    ambient = bool(story.get("ambient"))

    # timeline
    hook = story.get("hook")
    leads = [0.05 if (hook and k == 0) else LEAD for k in range(len(voice))]
    starts, durs, t = [], [], 0.0
    for k, (audio, _) in enumerate(voice):
        d = leads[k] + len(audio) / SR + PAD
        starts.append(t)
        durs.append(d)
        t += d - OV
    total = starts[-1] + durs[-1]
    nfr = int(total * FPS)

    # narration track
    narr = np.zeros(int(total * SR) + SR, np.float32)
    caps = []
    for k, ((audio, segs), st) in enumerate(zip(voice, starts)):
        LD = leads[k]
        i0 = int((st + LD) * SR)
        narr[i0:i0 + len(audio)] += audio
        if ambient:  # whole line on screen for the scene; first one from frame 0
            caps.append((st + (0.25 if st else 0.0), st + LD + len(audio) / SR + PAD - OV * 0.5,
                         segs[0][0]))
        else:
            caps += caption_chunks(segs, st + LD)
    peak = np.abs(narr).max() or 1
    narr = narr / peak * 0.9
    narr_path = os.path.join(a.outdir, "narration.wav")
    with wave.open(narr_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((narr * 32767).astype("<i2").tobytes())

    # bed: procedural rain + low drone
    rain_path = os.path.join(a.outdir, "rain.wav")
    subprocess.run([sys.executable, os.path.join(HERE, "soundscape.py"), rain_path,
                    "--seconds", str(int(total) + 2), "--seed", "11",
                    "--preset", story.get("rain_preset", "rain_calm")], check=True)
    dsr = 44100
    tt = np.arange(int((total + 1) * dsr)) / dsr
    lfo = 0.6 + 0.4 * np.sin(2 * np.pi * tt / 9.0)
    drone = (np.sin(2 * np.pi * 55 * tt) + 0.5 * np.sin(2 * np.pi * 82.4 * tt)
             + 0.25 * np.sin(2 * np.pi * 110.3 * tt)) * lfo
    fade = np.minimum(1, np.minimum(tt / 3, (tt[-1] - tt) / 3))
    drone = (drone * fade / 1.75 * 0.5).astype(np.float32)
    drone_path = os.path.join(a.outdir, "drone.wav")
    with wave.open(drone_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(dsr)
        w.writeframes((drone * 32767).astype("<i2").tobytes())

    # text layers
    cap_font = font("DejaVuSans-Bold.ttf", 76 if ambient else 64)
    cap_cache = {}
    series = text_layer([story["series"]], font("DejaVuSans.ttf", 34), 150,
                        fill=(235, 225, 205), stroke=3)
    fw_h = int(img.shape[0] * W / img.shape[1])
    top = (H - fw_h) // 2 - 60
    tsize = 66
    while tsize > 36 and font("DejaVuSerif-Bold.ttf", tsize).getlength(story["title"]) > W - 120:
        tsize -= 2
    ty = max(top - 210, 40)
    title = text_layer([story["title"]], font("DejaVuSerif-Bold.ttf", tsize), ty,
                       fill=(240, 230, 210), stroke=4)
    credit = text_layer([story["credit"]], font("DejaVuSerif.ttf", 36), ty + 95,
                        fill=(210, 200, 180), stroke=3)

    hook_layer = None
    if hook:
        hf = font("DejaVuSans-Bold.ttf", 88)
        hook_layer = text_layer(wrap(hook.upper(), hf, W - 120), hf, int(H * 0.14),
                                fill=(255, 222, 70), stroke=8)
    fr = Frames(img, depth, story)
    video_path = os.path.join(a.outdir, "video.mp4")
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo",
                           "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                           "-c:v", "libx264", "-preset", "medium", "-crf", "21",
                           "-maxrate", "4M", "-bufsize", "8M",
                           "-pix_fmt", "yuv420p", video_path], stdin=subprocess.PIPE)
    scenes = story["scenes"]
    first_full = next((i for i, s in enumerate(scenes) if s.get("type") == "full"), None)
    for i in range(nfr):
        T = i / FPS
        f, wsum = None, 0.0
        for k, s in enumerate(scenes):
            st, d = starts[k], durs[k]
            if st <= T < st + d:
                w = min(1.0, (T - st) / OV) if k else 1.0
                img_k = fr.render(s, (T - st) / d)
                f = img_k if f is None else f * (1 - w) + img_k * w
        if f is None:
            f = fr.render(scenes[-1], 1.0)
        if T > total - 1.0:
            f = f * max(0.0, total - T)
        if hook and T < 0.7:  # fast punch-in on the first frames
            zf = 1.0 + 0.5 * (1.0 - T / 0.7) ** 3
            cw, ch = int(W / zf), int(H / zf)
            x0, y0 = (W - cw) // 2, (H - ch) // 2
            f = cv2.resize(np.ascontiguousarray(f[y0:y0 + ch, x0:x0 + cw]), (W, H),
                           interpolation=cv2.INTER_LINEAR)
        f = fr.finish(f, i)

        def over(layer, alpha=1.0):
            nonlocal f
            rgb, al = layer
            f = f * (1 - al * alpha) + rgb * al * alpha
        if hook_layer is not None:
            if T < durs[0]:
                over(hook_layer, min(1.0, (durs[0] - T) / 0.4))
        elif T < durs[0]:
            over(series, min(1.0, T / 0.8, (durs[0] - T) / 0.8))
        if first_full is not None and T >= starts[first_full]:
            al = min(1.0, (T - starts[first_full]) / 1.0)
            over(title, al)
            over(credit, al)
        for c0, c1, txt in caps:
            if c0 <= T < c1:
                if txt not in cap_cache:
                    lines = wrap(txt, cap_font, W - 160)
                    cap_cache[txt] = text_layer(lines, cap_font, int(H * (0.62 if ambient else 0.70)))
                over(cap_cache[txt])
                break
        if hook:  # thin progress bar
            f[H - 14:H - 4, :int(W * T / total)] = (255, 222, 70)
        ff.stdin.write(np.clip(f, 0, 255).astype(np.uint8).tobytes())
        if i % 300 == 0:
            print(f"frame {i}/{nfr}", flush=True)
    ff.stdin.close()
    ff.wait()

    out = os.path.join(a.outdir, f"{slug}.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video_path, "-i", narr_path,
                    "-i", rain_path, "-i", drone_path, "-filter_complex",
                    "[1:a]aresample=48000,volume=1.0[n];"
                    f"[2:a]aresample=48000,volume={1.0 if ambient else 0.35}[r];"
                    f"[3:a]aresample=48000,volume={0.06 if ambient else 0.10}[d];"
                    "[n][r][d]amix=inputs=3:normalize=0:duration=first,"
                    f"loudnorm=I={-16 if ambient else -14}:TP=-1.5:LRA=11[a]",
                    "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                    "-movflags", "+faststart", "-shortest", out], check=True)
    for p in (video_path, narr_path, rain_path, drone_path):
        os.remove(p)
    print(f"done {out} {total:.1f}s")


if __name__ == "__main__":
    main()
