"""Make the next day's videos and their texts, ready for upload.

    python3 ambience/daily.py --media /home/user/rey-ambience-media [--index N] [--hours 1]

Reads `state.json` in the media repo to pick the next painting from
playlist.json, renders a long 16:9 video and a 20 s 9:16 Short into the media
repo, writes `posts/<slug>.json` with titles, descriptions, tags and the public
URLs, and advances the state. It does not commit, push or post: the caller
does that, so nothing goes public without a deliberate step.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from sounds import label  # noqa: E402
RAW = "https://raw.githubusercontent.com/RehanIlhan/rey-ambience-media/main/"
MOOD = {
    "rain_calm": ("Calm rain", "🌧️"),
    "rain_soft": ("Soft rain", "🌧️"),
    "rain_city": ("Rain", "🌧️"),
    "rain_heavy": ("Heavy rain shower", "⛈️"),
}
HASHTAGS = ("#rain #rainsounds #rainshower #relaxingsounds #sleepsounds #asmr "
            "#studyambience #arthistory")


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40]


def met_image(met_id: int, dest: str) -> dict:
    meta = json.load(urllib.request.urlopen(
        f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{met_id}", timeout=60))
    if not meta.get("isPublicDomain"):
        sys.exit(f"Met {met_id} is not public domain; skip it")
    urllib.request.urlretrieve(meta["primaryImage"], dest)
    return meta


def texts(p: dict, hours: int, long_url: str, short_url: str, story: list | None = None) -> dict:
    mood, icon = MOOD[p["preset"]]
    lmood, licon, _tag, noun, ltags, _rain = label(p.get("long_sound", p["preset"]))
    place_tag = "#" + re.sub(r"[^A-Za-z]", "", p["place"].split(",")[0]).lower()
    artist_tag = "#" + re.sub(r"[^A-Za-z]", "", p["artist"].split()[-1]).lower()
    credit = (f'Painting: {p["artist"]}, "{p["work"]}" ({p["year"]}), The Metropolitan '
              f"Museum of Art, Open Access (public domain, CC0, object {p['met']}).\n"
              "Sound: original rain soundscape, synthesised for this video.")
    lcredit = credit.replace("original rain soundscape", f"original {noun} soundscape")
    h = f"{hours} hour" + ("s" if hours > 1 else "")
    story_txt = ("\n\nThe story on screen:\n" + "\n".join("- " + s for s in story)) if story else ""
    return {
        "youtube_long": {
            "title": f"{lmood} in {p['place']}, {p['year']} {licon} {h} inside a {p['artist']} painting | sleep, study, relax"[:100],
            "description": (f"{h} of {lmood.lower()} inside {p['artist']}'s {p['work']} "
                            f"({p['year']}). No talking: the painting's story appears as short "
                            f"captions every few minutes. Leave it on for sleep, focus, reading or study."
                            f"{story_txt}\n\n"
                            f"{lcredit}\n\n{ltags} #relaxingsounds #sleepsounds #studyambience #arthistory {place_tag} {artist_tag}"),
            "tags": [f"{noun} sounds", f"{noun} for sleep", "relaxing sounds",
                     "study ambience", "sleep sounds", "art history", p["place"],
                     p["artist"], f"{h} {noun}"],
            "video_url": long_url,
        },
        "youtube_short": {
            "title": f"{mood} over {p['place']}, {p['year']} {icon} #shorts #rainsounds"[:100],
            "description": f"{credit}\n\n{HASHTAGS} {place_tag} {artist_tag} #shorts",
            "tags": ["rain sounds", "rain shower", "relaxing", p["place"], p["artist"]],
            "video_url": short_url,
        },
        "reel_caption": (f"{mood} over {p['place']}, {p['year']} {icon} {p['artist']}, to relax, "
                         f"study or sleep. The full {h} is on YouTube.\n\n"
                         f"Painting: {p['artist']}, The Met Open Access (public domain). "
                         f"Sound: original, synthesised.\n\n{HASHTAGS} {place_tag} {artist_tag}"),
        "short_url": short_url,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--media", required=True)
    ap.add_argument("--index", type=int)
    ap.add_argument("--hours", type=int, default=1)
    a = ap.parse_args()

    playlist = json.load(open(os.path.join(HERE, "playlist.json")))
    state_path = os.path.join(a.media, "state.json")
    state = json.load(open(state_path)) if os.path.exists(state_path) else {"next": 0, "made": []}
    idx = a.index if a.index is not None else state["next"]
    p = playlist[idx % len(playlist)]
    rnd = idx // len(playlist)  # later rounds: new seed, so new audio
    seed = 1000 * rnd + idx + 1
    slug = f"{idx:03d}-{slugify(p['place'])}-{slugify(p['artist'])}"

    os.makedirs(os.path.join(a.media, "long"), exist_ok=True)
    os.makedirs(os.path.join(a.media, "shorts"), exist_ok=True)
    os.makedirs(os.path.join(a.media, "posts"), exist_ok=True)
    long_rel, short_rel = f"long/{slug}.mp4", f"shorts/{slug}.mp4"

    with tempfile.TemporaryDirectory() as td:
        img = os.path.join(td, "art.jpg")
        met_image(p["met"], img)
        secs = a.hours * 3600
        snd_long = os.path.join(td, "long.wav")
        snd_short = os.path.join(td, "short.wav")
        py = sys.executable
        ls = p.get("long_sound", p["preset"])
        gen = "nature.py" if not label(ls)[5] else "soundscape.py"
        subprocess.run([py, os.path.join(HERE, gen), "--seconds", str(secs),
                        "--seed", str(seed), "--preset", ls, snd_long], check=True)
        stories = json.load(open(os.path.join(HERE, "long_stories.json")))
        story = stories.get(str(idx % len(playlist)), [])
        caps = os.path.join(td, "caps.json")
        json.dump(story, open(caps, "w"))
        subprocess.run([py, os.path.join(HERE, "soundscape.py"), "--seconds", "20",
                        "--seed", str(seed + 500), "--preset", p["preset"], snd_short], check=True)
        hook = f"POV: {MOOD[p['preset']][0].lower()} in {p['place']}, {p['year']}"
        subprocess.run([py, os.path.join(HERE, "render.py"), "long", img, snd_long,
                        os.path.join(a.media, long_rel), "--seconds", str(secs),
                        "--captions", caps] + ([] if label(ls)[5] else ["--no-rain"]), check=True)
        subprocess.run([py, os.path.join(HERE, "render.py"), "short", img, snd_short,
                        os.path.join(a.media, short_rel), "--hook", hook,
                        "--cta", f"full {a.hours} hour on YouTube"], check=True)

    size = os.path.getsize(os.path.join(a.media, long_rel)) / 1e6
    if size > 95:
        sys.exit(f"{long_rel} is {size:.0f} MB, over the 100 MB upload limit")
    post = {"index": idx, "slug": slug, "painting": p,
            **texts(p, a.hours, RAW + long_rel, RAW + short_rel, story)}
    json.dump(post, open(os.path.join(a.media, "posts", f"{slug}.json"), "w"),
              indent=2, ensure_ascii=False)
    if a.index is None:
        state["next"] = idx + 1
    state["made"].append(slug)
    json.dump(state, open(state_path, "w"), indent=2)
    print(json.dumps({"slug": slug, "long_mb": round(size, 1)}))


if __name__ == "__main__":
    main()
