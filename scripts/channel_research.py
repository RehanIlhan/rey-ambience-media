"""Research YouTube channels that explain paintings in long videos (metadata only, no media)."""
import json, os, statistics, subprocess, collections

QUERIES = [
    "painting analysis explained", "art history documentary painting", "great art explained",
    "the story behind the painting", "hidden details in famous paintings", "masterpiece explained",
    "art history deep dive", "secrets of famous paintings", "old masters painting documentary",
    "how to look at a painting", "renaissance painting explained", "baroque painting explained",
    "the hidden meaning of the painting", "art history video essay",
]
OUT = "research/channels"

def ytj(args, timeout=600):
    r = subprocess.run(["yt-dlp", "--flat-playlist", "-J", "--no-warnings", *args], capture_output=True, text=True, timeout=timeout)
    if r.returncode:
        print("ERR", args[-1], r.stderr[-300:]); return {}
    return json.loads(r.stdout)

def main():
    os.makedirs(OUT, exist_ok=True)
    vids = {}
    for q in QUERIES:
        for e in ytj([f"ytsearch50:{q}"]).get("entries", []) or []:
            if (e.get("duration") or 0) >= 480 and e.get("view_count"):
                vids[e["id"]] = dict(id=e["id"], title=e.get("title"), channel=e.get("channel") or e.get("uploader"),
                                     channel_id=e.get("channel_id"), views=e["view_count"], minutes=round(e["duration"] / 60), query=q)
    ch = collections.defaultdict(lambda: dict(views=0, hits=0, name=None))
    for v in vids.values():
        if not v["channel_id"]: continue
        c = ch[v["channel_id"]]; c["views"] += v["views"]; c["hits"] += 1; c["name"] = v["channel"]
    top = sorted(ch.items(), key=lambda kv: -kv[1]["views"])[:20]
    channels = []
    for cid, c in top:
        j = ytj([f"https://www.youtube.com/channel/{cid}/videos", "--playlist-end", "80"])
        ents = [e for e in (j.get("entries") or []) if e.get("view_count") is not None]
        views = [e["view_count"] for e in ents]
        durs = [round((e.get("duration") or 0) / 60) for e in ents if e.get("duration")]
        best = sorted(ents, key=lambda e: -e["view_count"])[:12]
        channels.append(dict(
            channel=c["name"], channel_id=cid, url=f"https://www.youtube.com/channel/{cid}",
            subscribers=j.get("channel_follower_count"), description=(j.get("description") or "")[:400],
            search_hits=c["hits"], search_views=c["views"], recent_videos_sampled=len(ents),
            median_views=int(statistics.median(views)) if views else None,
            mean_views=int(statistics.mean(views)) if views else None,
            median_minutes=statistics.median(durs) if durs else None,
            top_videos=[dict(title=e.get("title"), views=e["view_count"], minutes=round((e.get("duration") or 0) / 60), id=e["id"]) for e in best],
            latest_titles=[e.get("title") for e in ents[:10]],
        ))
        print(c["name"], j.get("channel_follower_count"), len(ents))
    top_vids = sorted(vids.values(), key=lambda v: -v["views"])[:60]
    json.dump(dict(channels=channels, top_videos=top_vids), open(f"{OUT}/painting_explainers.json", "w"), indent=1, ensure_ascii=False)

if __name__ == "__main__":
    main()
