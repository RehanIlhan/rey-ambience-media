"""Publish guard: refuse a post whose painting is already on that platform.

  python3 scripts/dup_check.py <platform> <slug>
platform: youtube | instagram | tiktok
Exit 0 = OK to post, exit 1 = DUPLICATE (prints what it collides with).
Same slug or same Met painting (met_id) on the same platform counts as a duplicate.
"""
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def met_ids():
    out = {}
    for f in glob.glob(os.path.join(ROOT, "stories/*.json")) + glob.glob(os.path.join(ROOT, "shorts/src/*.json")):
        if f.endswith(".meta.json"):
            continue
        d = json.load(open(f))
        out[d.get("slug", os.path.basename(f)[:-5])] = d.get("met_id")
    # early rain Shorts made by render.py from playlist index 0 (Canaletto)
    out.setdefault("venice-rain-calm-01", 438100)
    out.setdefault("venice-rain-heavy-01", 438100)
    return out


def main():
    platform, slug = sys.argv[1], sys.argv[2]
    posted = json.load(open(os.path.join(ROOT, "posted.json"))).get(platform, {})
    ids = met_ids()
    mine = ids.get(slug)
    hits = []
    for s, v in posted.items():
        if re.search(r"cancel|deleted", str(v), re.I):
            continue
        if s == slug or (mine is not None and ids.get(s) == mine):
            hits.append(f"{s}: {v}")
    if hits:
        print(f"DUPLICATE on {platform}: {slug} (met {mine}) collides with:")
        print("\n".join("  " + h for h in hits))
        sys.exit(1)
    print(f"OK {platform} {slug} (met {mine}) not posted yet")


if __name__ == "__main__":
    main()
