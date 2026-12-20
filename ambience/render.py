"""Turn a public-domain painting + a procedural soundscape into videos.

    python3 ambience/render.py long  painting.jpg audio.wav out.mp4 --seconds 3600
    python3 ambience/render.py short painting.jpg audio.wav out.mp4 --hook "POV: ..."

long : 16:9 1080p, slow breathing camera move over the painting, soft animated
       rain, vignette. A 60 s seamless loop is rendered once and then repeated
       without re-encoding, so a 1 h video takes minutes and stays under ~100 MB.
short: 9:16 1080x1920, 20 s, same look plus an on-screen hook line.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import tempfile

import numpy as np

FPS = 24
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def rain_layer(path: str, w: int, h: int, seconds: int = 2, seed: int = 1) -> None:
    """Seamlessly looping grey rain streaks (black background, used with screen blend)."""
    rng = np.random.default_rng(seed)
    n_frames = seconds * FPS
    n = int(w * h / 900)
    x0 = rng.uniform(0, w, n)
    y0 = rng.uniform(0, h, n)
    # each drop falls a whole number of screen heights per loop -> seamless
    speed = rng.integers(2, 5, n) * h / n_frames
    length = rng.uniform(h * 0.02, h * 0.05, n)
    bright = rng.uniform(40, 110, n)
    slant = 0.12
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "gray",
         "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-", "-vf", "gblur=sigma=0.7",
         "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", path],
        stdin=subprocess.PIPE)
    steps = 6
    for f in range(n_frames):
        img = np.zeros((h, w), np.float32)
        y = (y0 + speed * f) % h
        for s in range(steps):
            yy = (y + length * s / steps).astype(int) % h
            xx = (x0 + slant * (y + length * s / steps)).astype(int) % w
            np.maximum.at(img, (yy, xx), bright * (s + 1) / steps)
        proc.stdin.write(np.clip(img, 0, 255).astype(np.uint8).tobytes())
    proc.stdin.close()
    proc.wait()


def visual_loop(image: str, out: str, w: int, h: int, seconds: int, rain: str,
                rain_opacity: float, extra_vf: str = "", grain: int = 4,
                vbits: str = "900k") -> None:
    frames = seconds * FPS
    # Breathing zoom + gentle drift; sin over the whole loop -> first frame == last frame.
    z = f"1.10+0.06*sin(2*PI*on/{frames})"
    x = f"(iw-iw/zoom)/2+(iw-iw/zoom)/2*0.6*sin(2*PI*on/{frames}+1.3)"
    y = f"(ih-ih/zoom)/2+(ih-ih/zoom)/2*0.4*cos(2*PI*on/{frames})"
    base = (
        f"[0:v]scale={w*3}:{h*3}:force_original_aspect_ratio=increase,"
        f"crop={w*3}:{h*3},"
        f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps={FPS},"
        f"eq=brightness=-0.10:saturation=0.70:gamma=0.90,"
        f"colorbalance=bs=0.08:bm=0.05:rh=-0.04,vignette=PI/4.5{extra_vf},format=gbrp[bg];"
        f"[1:v]scale={w}:{h},format=gbrp[r];"
        f"[bg][r]blend=all_mode=screen:all_opacity={rain_opacity},"
        + (f"noise=alls={grain}:allf=t," if grain else "") + "format=yuv420p[v]"
    )
    run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", image,
         "-stream_loop", "-1", "-i", rain, "-filter_complex", base, "-map", "[v]",
         "-frames:v", str(frames), "-c:v", "libx264", "-preset", "slow",
         "-b:v", vbits, "-maxrate", vbits, "-bufsize", str(int(vbits[:-1]) * 3) + "k",
         "-g", str(FPS * 10), "-pix_fmt", "yuv420p", out])


def caption_vf(textfile: str, start: float = 4.0, end: float = 34.0) -> str:
    a = f"min(1,min((t-{start})/1.5,({end}-t)/1.5))"
    return (f",drawtext=fontfile={FONT}:textfile='{textfile}':fontcolor=white:fontsize=46:"
            f"line_spacing=14:x=(w-text_w)/2:y=h*0.80-text_h/2:"
            f"box=1:boxcolor=black@0.38:boxborderw=26:"
            f"shadowcolor=black@0.6:shadowx=2:shadowy=2:"
            f"enable='between(t,{start},{end})':alpha='{a}'")


def long_video(image: str, audio: str, out: str, seconds: int, loop_s: int = 60,
               captions: list[str] | None = None, rain: bool = True) -> None:
    """A 60 s loop repeated; minutes that carry a story caption use a captioned
    copy of the same loop, so the hour is still assembled by stream copy."""
    import textwrap
    captions = captions or []
    with tempfile.TemporaryDirectory() as td:
        rain_v = os.path.join(td, "rain.mp4")
        rain_layer(rain_v, 960, 540)
        op = 0.12 if rain else 0.0
        loop = os.path.join(td, "loop.mp4")
        visual_loop(image, loop, 1920, 1080, loop_s, rain_v, op, grain=0, vbits="150k")
        minutes = max(1, seconds // loop_s)
        spacing = max(1, minutes // max(1, len(captions))) if captions else 0
        cap_at = {}
        for k, text in enumerate(captions):
            m = k * spacing
            if m >= minutes:
                break
            tf = os.path.join(td, f"cap{k}.txt")
            with open(tf, "w") as f:
                f.write(textwrap.fill(text, 52))
            cl = os.path.join(td, f"loop_cap{k}.mp4")
            visual_loop(image, cl, 1920, 1080, loop_s, rain_v, op, grain=0, vbits="150k",
                        extra_vf=caption_vf(tf))
            cap_at[m] = cl
        lst = os.path.join(td, "list.txt")
        with open(lst, "w") as f:
            for m in range(minutes + 1):
                f.write(f"file '{cap_at.get(m, loop)}'\n")
        run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst,
             "-i", audio, "-map", "0:v", "-map", "1:a", "-t", str(seconds),
             "-c:v", "copy", "-af", "loudnorm=I=-22:TP=-2:LRA=11",
             "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out])


def esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\u2019")


def short_video(image: str, audio: str, out: str, hook: str, cta: str,
                seconds: int = 20) -> None:
    with tempfile.TemporaryDirectory() as td:
        rain = os.path.join(td, "rain.mp4")
        loop = os.path.join(td, "loop.mp4")
        rain_layer(rain, 540, 960, seed=2)
        text = (
            f",drawtext=fontfile={FONT}:text='{esc(hook)}':fontcolor=white:fontsize=58:"
            f"x=(w-text_w)/2:y=h*0.16:shadowcolor=black@0.7:shadowx=2:shadowy=2:"
            f"alpha='min(1,t/1.2)'"
            f",drawtext=fontfile={FONT}:text='{esc(cta)}':fontcolor=white@0.85:fontsize=38:"
            f"x=(w-text_w)/2:y=h*0.80:shadowcolor=black@0.7:shadowx=2:shadowy=2:"
            f"enable='gte(t,{seconds-8})'"
        )
        visual_loop(image, loop, 1080, 1920, seconds * 2, rain, 0.35, extra_vf=text)
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", loop, "-i", audio,
             "-map", "0:v", "-map", "1:a", "-t", str(seconds), "-c:v", "libx264",
             "-crf", "20", "-preset", "medium", "-pix_fmt", "yuv420p",
             "-af", f"afade=in:d=0.5,afade=out:st={seconds-1}:d=1",
             "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["long", "short"])
    ap.add_argument("image")
    ap.add_argument("audio")
    ap.add_argument("out")
    ap.add_argument("--seconds", type=int)
    ap.add_argument("--hook", default="")
    ap.add_argument("--cta", default="full hour on YouTube")
    ap.add_argument("--captions", default="", help="JSON file with a list of story lines")
    ap.add_argument("--no-rain", action="store_true", help="no rain streaks (non-rain sounds)")
    a = ap.parse_args()
    if a.kind == "long":
        import json
        caps = json.load(open(a.captions)) if a.captions else []
        long_video(a.image, a.audio, a.out, a.seconds or 3600, captions=caps, rain=not a.no_rain)
    else:
        short_video(a.image, a.audio, a.out, a.hook, a.cta, a.seconds or 20)


if __name__ == "__main__":
    main()
