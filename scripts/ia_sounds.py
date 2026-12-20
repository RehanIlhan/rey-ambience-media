"""Find long real nature recordings on Internet Archive (CC0 / public domain / CC BY).
Samples 60 s from the middle of each file over HTTP, saves stats, a 20 s preview and a spectrogram."""
import json, os, re, subprocess, sys, time, urllib.parse, urllib.request
sys.path.insert(0, "scripts")
from sound_research import stats, lufs

UA = "RainOldMastersSoundBot/1.0 (GitHub Actions; ambience research)"
Q = {
    "rain": '"rain sounds" OR "rain ambience" OR rainfall OR "nature sounds"',
    "storm": 'thunderstorm OR "thunder and rain" OR "thunder storm" OR "nature sounds"',
    "stream": '"forest stream" OR "babbling brook" OR creek OR "river sounds" OR "nature sounds"',
    "water": 'waterfall OR "water fountain" OR "running water" OR "nature sounds"',
    "fire": 'fireplace OR campfire OR "crackling fire" OR "fire sounds"',
    "birds": 'birdsong OR "dawn chorus" OR "forest birds" OR "birds singing" OR "nature sounds"',
    "waves": '"ocean waves" OR "sea waves" OR "surf sounds" OR "beach waves" OR "nature sounds"',
    "wind": '"wind sounds" OR "howling wind" OR blizzard OR "wind in trees" OR "nature sounds"',
}
KW = {
    "rain": re.compile(r"rain(?!bow)", re.I), "storm": re.compile(r"thunder|storm", re.I),
    "stream": re.compile(r"stream|brook|creek|river", re.I), "water": re.compile(r"waterfall|fountain|water", re.I),
    "fire": re.compile(r"fire|campfire|crackl", re.I), "birds": re.compile(r"bird|chorus|forest|morning", re.I),
    "waves": re.compile(r"wave|ocean|sea|surf|beach", re.I), "wind": re.compile(r"wind|blizzard|gale", re.I),
}
BADTITLE = re.compile(r"music|podcast|episode|radio|song|album|remix|chapter|collection \d|vol\. ?\d|poetry|novel|meditation guided", re.I)
OUT = "research/ia"

def lic_ok(u):
    u = (u or "").lower()
    return "publicdomain" in u or "/zero/" in u or bool(re.search(r"/licenses/by/\d", u))

def j(url):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60))

def length(f):
    try:
        v = str(f["length"])
        return float(v) if ":" not in v else sum(float(x) * 60 ** i for i, x in enumerate(v.split(":")[::-1]))
    except Exception:
        return 0

def sample(key, d, f, good, seen):
    if f["name"] in seen: return
    seen.add(f["name"])
    L = length(f)
    furl = f"https://archive.org/download/{d['identifier']}/{urllib.parse.quote(f['name'])}"
    w = f"/tmp/ia-{key}.wav"
    r = subprocess.run(["ffmpeg", "-y", "-user_agent", UA, "-ss", str(int(max(0, L / 2 - 30))), "-t", "60", "-i", furl,
                        "-ar", "44100", "-ac", "2", w], capture_output=True, text=True, timeout=300)
    if r.returncode or not os.path.exists(w):
        print("sample fail", d["identifier"], f["name"], r.stderr[-200:]); return
    c = dict(identifier=d["identifier"], title=d.get("title"), creator=d.get("creator"), license=d.get("licenseurl"),
             file=f["name"], duration_s=round(L), url=furl, page=f"https://archive.org/details/{d['identifier']}")
    try:
        c["audio"] = stats(w); c["audio"]["lufs"] = lufs(w)
    except Exception as ex:
        c["audio_error"] = str(ex)
    slug = f"{key}-{len(good) + 1}"
    c["preview"] = f"{OUT}/preview/{slug}.mp3"
    subprocess.run(["ffmpeg", "-y", "-ss", "5", "-t", "20", "-i", w, "-af",
                    "afade=t=in:d=1,afade=t=out:st=19:d=1,loudnorm=I=-20:TP=-2", "-b:a", "128k", c["preview"]], capture_output=True)
    subprocess.run(["ffmpeg", "-y", "-i", w, "-lavfi", "showspectrumpic=s=800x300:legend=1:scale=log",
                    f"{OUT}/preview/{slug}.png"], capture_output=True)
    os.remove(w); good.append(c); print(key, c["duration_s"], c["license"], c["title"], "|", c["file"]); time.sleep(1)

def main():
    os.makedirs(f"{OUT}/preview", exist_ok=True)
    for p in os.listdir(f"{OUT}/preview"):
        os.remove(f"{OUT}/preview/{p}")
    rep, metas = {}, {}
    for key, q in Q.items():
        query = (f"({q}) AND mediatype:audio AND licenseurl:[* TO *] AND -collection:librivoxaudio "
                 "AND -collection:oldtimeradio AND -collection:audio_bookspoetry")
        url = "https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(
            [("q", query), ("fl[]", "identifier"), ("fl[]", "title"), ("fl[]", "licenseurl"), ("fl[]", "creator"),
             ("sort[]", "downloads desc"), ("rows", "120"), ("output", "json")])
        try:
            resp = j(url)
            docs = resp["response"]["docs"]
        except Exception as ex:
            rep[key] = {"error": str(ex)}; print(key, "search error", ex); continue
        docs = [d for d in docs if lic_ok(d.get("licenseurl")) and not BADTITLE.search(str(d.get("title")))]
        good, seen = [], set()
        for d in docs:
            if len(good) >= 6: break
            try:
                meta = metas.get(d["identifier"]) or j(f"https://archive.org/metadata/{d['identifier']}")
                metas[d["identifier"]] = meta
            except Exception:
                continue
            files = [f for f in meta.get("files", []) if re.search(r"\.(mp3|flac|ogg|wav)$", f["name"], re.I)
                     and length(f) >= 300 and KW[key].search(f["name"] + " " + str(d.get("title")))]
            files = [f for f in files if KW[key].search(f["name"])] or files[:1]
            for f in sorted(files, key=length, reverse=True)[:3]:
                if len(good) >= 6: break
                sample(key, d, f, good, seen)
        rep[key] = dict(found=len(docs), candidates=good)
    json.dump(rep, open(f"{OUT}/candidates.json", "w"), indent=1, ensure_ascii=False)

if __name__ == "__main__":
    main()
