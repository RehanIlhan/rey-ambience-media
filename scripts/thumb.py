"""Make YouTube thumbnails (JPEG, under 2 MB).

  python3 scripts/thumb.py long --index N --hours 1 --out thumb.jpg
      1280x720 from the playlist painting (The Met CC0) with title text.
  python3 scripts/thumb.py frame --video file.mp4 --at 1.0 --out thumb.jpg
      a still from a vertical Short/story (its hook caption is already on it).
"""
import argparse
import io
import json
import os
import random
import subprocess
import urllib.request

import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ambience"))
from sounds import label  # noqa: E402
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

FD = "/usr/share/fonts/truetype/dejavu/"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def font(name, size):
    return ImageFont.truetype(FD + name, size)


def met(met_id):
    url = f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{met_id}"
    with urllib.request.urlopen(url, timeout=60) as r:
        meta = json.load(r)
    with urllib.request.urlopen(meta["primaryImage"], timeout=120) as r:
        return Image.open(io.BytesIO(r.read())).convert("RGB")


def cover(img, w, h):
    s = max(w / img.width, h / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def long_thumb(index, hours, out):
    p = json.load(open(os.path.join(ROOT, "ambience/playlist.json")))[index]
    lab = label(p.get("long_sound", p.get("preset")))
    W, H = 1280, 720
    src = met(p["met"])
    m = 0.04  # trim scan borders / frame edges
    src = src.crop((int(src.width * m), int(src.height * m), int(src.width * (1 - m)), int(src.height * (1 - m))))
    img = cover(src, W, H)
    img = ImageEnhance.Contrast(ImageEnhance.Color(img).enhance(0.85)).enhance(1.08)
    # cool rainy tint
    img = Image.blend(img, Image.new("RGB", (W, H), (90, 50, 20) if lab[0] == "Crackling fire" else (40, 60, 85)), 0.18 if lab[5] else 0.1)
    # rain streaks
    rain = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(rain)
    rnd = random.Random(index)
    for _ in range(900 if lab[5] else 0):
        x, y, ln = rnd.uniform(-60, W), rnd.uniform(-40, H), rnd.uniform(14, 40)
        d.line([(x, y), (x + ln * 0.18, y + ln)], fill=(220, 230, 240, rnd.randint(40, 110)), width=1)
    rain = rain.filter(ImageFilter.GaussianBlur(0.6))
    img = Image.alpha_composite(img.convert("RGBA"), rain)
    # bottom gradient for text
    grad = Image.new("L", (1, H))
    for y in range(H):
        grad.putpixel((0, y), int(max(0, (y - H * 0.38) / (H * 0.62)) ** 1.4 * 235))
    shade = Image.new("RGBA", (W, H), (5, 8, 14, 255))
    shade.putalpha(grad.resize((W, H)))
    img = Image.alpha_composite(img, shade)
    d = ImageDraw.Draw(img)
    h = f"{hours} HOUR" if hours == 1 else f"{hours} HOURS"
    tag = f"{h}  ·  {lab[2]}"
    f1 = font("DejaVuSans-Bold.ttf", 34)
    tw = d.textlength(tag, font=f1)
    d.rounded_rectangle([56, 52, 56 + tw + 40, 52 + 60], 12, fill=(15, 20, 30, 200))
    d.text((76, 60), tag, font=f1, fill=(255, 214, 120))
    word = {"Calm rain": "Rain", "Soft rain": "Rain"}.get(lab[0], lab[0])
    big = f"{word} in {p['place']}, {p['year']}"
    size = 104
    while d.textlength(big, font=font("DejaVuSerif-Bold.ttf", size)) > W - 120:
        size -= 4
    d.text((60, H - 230), big, font=font("DejaVuSerif-Bold.ttf", size), fill=(250, 245, 235),
           stroke_width=3, stroke_fill=(0, 0, 0))
    sub = f"inside a {p['artist']} painting  ·  sleep · study · relax"
    d.text((64, H - 100), sub, font=font("DejaVuSans.ttf", 36), fill=(215, 222, 232),
           stroke_width=2, stroke_fill=(0, 0, 0))
    img.convert("RGB").save(out, "JPEG", quality=90)


def frame_thumb(video, at, out):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(at), "-i", video, "-frames:v", "1",
                    "-vf", "scale=720:1280", "-q:v", "2", out], check=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["long", "frame"])
    ap.add_argument("--index", type=int)
    ap.add_argument("--hours", type=int, default=1)
    ap.add_argument("--video")
    ap.add_argument("--at", type=float, default=1.0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.mode == "long":
        long_thumb(a.index, a.hours, a.out)
    else:
        frame_thumb(a.video, a.at, a.out)
    print(a.out, os.path.getsize(a.out), "bytes")
