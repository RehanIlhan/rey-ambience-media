"""Find real field recordings on Wikimedia Commons with commercial-safe licenses
(CC0, public domain, CC BY - no share-alike, no NC). Saves metadata, 20 s mp3 previews
and spectrograms of the best candidates per sound type."""
import json, os, re, subprocess, sys, urllib.parse, urllib.request
sys.path.insert(0, "scripts")
from sound_research import stats, lufs

UA = "RainOldMastersSoundBot/1.0 (GitHub Actions; ambience research)"
API = "https://commons.wikimedia.org/w/api.php"
QUERIES = {
    "storm": ["intitle:thunderstorm", "intitle:thunder intitle:rain"],
    "stream": ["intitle:stream intitle:water", "intitle:brook", "intitle:creek", "intitle:river intitle:water"],
    "water": ["intitle:waterfall", "intitle:fountain", "intitle:water intitle:flowing"],
    "fire": ["intitle:fire intitle:crackling", "intitle:campfire", "intitle:fireplace", "intitle:bonfire"],
    "birds": ["intitle:dawn intitle:chorus", "intitle:birdsong", "intitle:birds intitle:forest", "intitle:birds intitle:singing"],
    "waves": ["intitle:waves intitle:ocean", "intitle:waves intitle:sea", "intitle:surf", "intitle:waves intitle:beach"],
    "wind": ["intitle:wind intitle:trees", "intitle:wind intitle:blowing", "intitle:wind intitle:forest"],
    "rain": ["intitle:rain intitle:roof", "intitle:rainfall", "intitle:rain intitle:forest"],
}
SKIP = re.compile(r"music|song by|podcast|interview|lecture|band|ISRC|speech|radio|episode|BioAcoustica|insect|cricket|frog", re.I)
import time
def fetch(url, fn):
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=180) as r, open(fn, "wb") as f:
                f.write(r.read())
            time.sleep(8)
            return True
        except urllib.error.HTTPError as e:
            if e.code != 429: raise
            wait = int(e.headers.get("Retry-After") or 0) or 30 * (attempt + 1)
            print("429, waiting", wait); time.sleep(min(wait, 120))
    return False
OK = re.compile(r"^(cc0|public domain|pd|cc by \d|cc-by-\d|cc by-\d)", re.I)
BAD = re.compile(r"sa|nc|nd", re.I)
OUT = "research/commons"

def get(params):
    q = API + "?" + urllib.parse.urlencode({**params, "format": "json"})
    return json.load(urllib.request.urlopen(urllib.request.Request(q, headers={"User-Agent": UA}), timeout=60))

def search(q):
    r = get(dict(action="query", generator="search", gsrnamespace=6, gsrlimit=50,
                 gsrsearch=f"filetype:audio {q}", prop="imageinfo",
                 iiprop="url|size|mime|extmetadata", iiextmetadatafilter="LicenseShortName|Artist|ObjectName|ImageDescription"))
    out = []
    for p in (r.get("query", {}).get("pages", {}) or {}).values():
        ii = (p.get("imageinfo") or [{}])[0]
        md = ii.get("extmetadata", {})
        lic = md.get("LicenseShortName", {}).get("value", "")
        lic_clean = lic.replace("-", " ").lower()
        if not OK.match(lic.strip()) or ("by" in lic_clean and BAD.search(lic_clean.split("by", 1)[1])):
            continue
        artist = re.sub("<[^>]+>", "", md.get("Artist", {}).get("value", "")).strip()
        out.append(dict(title=p["title"], url=ii.get("url"), size=ii.get("size", 0), mime=ii.get("mime"),
                        license=lic, artist=artist[:120], page="https://commons.wikimedia.org/wiki/" + urllib.parse.quote(p["title"].replace(" ", "_"))))
    return out

def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=channels,sample_rate",
                        "-of", "json", path], capture_output=True, text=True)
    j = json.loads(r.stdout or "{}")
    s = (j.get("streams") or [{}])[0]
    return float(j.get("format", {}).get("duration", 0)), int(s.get("channels", 0)), int(s.get("sample_rate", 0) or 0)

def main():
    os.makedirs(f"{OUT}/preview", exist_ok=True)
    report = {}
    for key, qs in QUERIES.items():
        seen, cands = set(), []
        for q in qs:
            try:
                for c in search(q):
                    if c["title"] not in seen and 300_000 < c["size"] < 150_000_000 and not SKIP.search(c["title"]):
                        seen.add(c["title"]); cands.append(c)
            except Exception as ex:
                print(key, q, "search error", ex)
            time.sleep(2)
        cands.sort(key=lambda c: -c["size"])
        good = []
        for c in cands[:9]:
            fn = f"/tmp/c-{len(good)}-{key}" + os.path.splitext(c["url"])[1]
            try:
                if not fetch(c["url"], fn):
                    print("gave up", c["title"]); continue
            except Exception as ex:
                print("dl fail", c["title"], ex); continue
            dur, ch, sr = probe(fn)
            c.update(duration_s=round(dur), channels=ch, sample_rate=sr)
            if dur < 45:
                os.remove(fn); continue
            w = fn + ".wav"
            start = max(0, dur / 2 - 30)
            subprocess.run(["ffmpeg", "-y", "-ss", str(start), "-t", "60", "-i", fn, "-ar", "44100", "-ac", "2", w], capture_output=True)
            try:
                c["audio"] = stats(w); c["audio"]["lufs"] = lufs(w)
            except Exception as ex:
                c["audio_error"] = str(ex)
            slug = f"{key}-{len(good)+1}"
            c["preview"] = f"{OUT}/preview/{slug}.mp3"
            subprocess.run(["ffmpeg", "-y", "-ss", "5", "-t", "20", "-i", w, "-af", "afade=t=in:d=1,afade=t=out:st=19:d=1,loudnorm=I=-20:TP=-2",
                            "-b:a", "128k", c["preview"]], capture_output=True)
            subprocess.run(["ffmpeg", "-y", "-i", w, "-lavfi", "showspectrumpic=s=800x300:legend=1:scale=log",
                            f"{OUT}/preview/{slug}.png"], capture_output=True)
            os.remove(fn); os.remove(w)
            good.append(c); print(key, c["duration_s"], c["license"], c["title"])
            if len(good) >= 4:
                break
        report[key] = dict(found=len(cands), candidates=good)
    json.dump(report, open(f"{OUT}/candidates2.json", "w"), indent=1, ensure_ascii=False)

if __name__ == "__main__":
    main()
