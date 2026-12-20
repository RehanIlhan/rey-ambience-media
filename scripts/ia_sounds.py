"""Find long real nature recordings on Internet Archive with CC0 / public domain / CC BY licenses.
Samples 60 s from the middle over HTTP (no full download), saves stats, 20 s preview and spectrogram."""
import json, os, re, subprocess, sys, time, urllib.parse, urllib.request
sys.path.insert(0, "scripts")
from sound_research import stats, lufs

UA = "RainOldMastersSoundBot/1.0 (GitHub Actions; ambience research)"
Q = {
    "rain": '("rain sounds" OR "rain ambience" OR "rainfall") ',
    "storm": '("thunderstorm" OR "thunder and rain" OR "thunder storm") ',
    "stream": '("forest stream" OR "babbling brook" OR "creek" OR "river sounds") ',
    "water": '("waterfall" OR "water fountain" OR "running water") ',
    "fire": '("fireplace" OR "campfire" OR "crackling fire") ',
    "birds": '("birdsong" OR "dawn chorus" OR "forest birds" OR "birds singing") ',
    "waves": '("ocean waves" OR "sea waves" OR "surf sounds" OR "beach waves") ',
    "wind": '("wind sounds" OR "howling wind" OR "blizzard" OR "wind in trees") ',
}
OUT = "research/ia"

def lic_ok(u):
    u = (u or "").lower()
    if "publicdomain" in u or "/zero/" in u: return True
    return bool(re.search(r"/licenses/by/\d", u))

def j(url):
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60))

def main():
    os.makedirs(f"{OUT}/preview", exist_ok=True)
    rep = {}
    for key, q in Q.items():
        query = f"({q}) AND mediatype:audio AND licenseurl:[* TO *]"
        url = "https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(
            [("q", query), ("fl[]", "identifier"), ("fl[]", "title"), ("fl[]", "licenseurl"), ("fl[]", "creator"),
             ("fl[]", "downloads"), ("sort[]", "downloads desc"), ("rows", "150"), ("output", "json")])
        try:
            resp = j(url)
            if "response" not in resp:
                print(key, "bad response", str(resp)[:400]); rep[key] = {"error": str(resp)[:400]}; continue
            docs = resp["response"]["docs"]
        except Exception as ex:
            rep[key] = {"error": str(ex)}; continue
        docs = [d for d in docs if lic_ok(d.get("licenseurl")) and not re.search(r"music|podcast|episode|radio|song|album|remix|ambient music", str(d.get("title")), re.I)]
        good = []
        for d in docs:
            if len(good) >= 4: break
            try:
                meta = j(f"https://archive.org/metadata/{d['identifier']}")
            except Exception:
                continue
            files = [f for f in meta.get("files", []) if re.search(r"\.(mp3|flac|ogg|wav)$", f["name"], re.I) and f.get("length")]
            def L(f):
                try:
                    v = f["length"]; return float(v) if ":" not in v else sum(float(x) * 60 ** i for i, x in enumerate(v.split(":")[::-1]))
                except Exception: return 0
            files = [f for f in files if L(f) >= 300]
            if not files: continue
            f = max(files, key=L)
            furl = f"https://archive.org/download/{d['identifier']}/{urllib.parse.quote(f['name'])}"
            w = f"/tmp/ia-{key}.wav"
            mid = max(0, L(f) / 2 - 30)
            r = subprocess.run(["ffmpeg", "-y", "-user_agent", UA, "-ss", str(int(mid)), "-t", "60", "-i", furl, "-ar", "44100", "-ac", "2", w],
                               capture_output=True, text=True, timeout=300)
            if r.returncode or not os.path.exists(w):
                print("sample fail", d["identifier"], r.stderr[-200:]); continue
            c = dict(identifier=d["identifier"], title=d.get("title"), creator=d.get("creator"), license=d.get("licenseurl"),
                     downloads=d.get("downloads"), file=f["name"], duration_s=round(L(f)), url=furl,
                     page=f"https://archive.org/details/{d['identifier']}")
            try:
                c["audio"] = stats(w); c["audio"]["lufs"] = lufs(w)
            except Exception as ex:
                c["audio_error"] = str(ex)
            slug = f"{key}-{len(good)+1}"
            c["preview"] = f"{OUT}/preview/{slug}.mp3"
            subprocess.run(["ffmpeg", "-y", "-ss", "5", "-t", "20", "-i", w, "-af", "afade=t=in:d=1,afade=t=out:st=19:d=1,loudnorm=I=-20:TP=-2",
                            "-b:a", "128k", c["preview"]], capture_output=True)
            subprocess.run(["ffmpeg", "-y", "-i", w, "-lavfi", "showspectrumpic=s=800x300:legend=1:scale=log", f"{OUT}/preview/{slug}.png"], capture_output=True)
            os.remove(w); good.append(c); print(key, c["duration_s"], c["license"], c["title"]); time.sleep(2)
        rep[key] = dict(found=len(docs), candidates=good)
    json.dump(rep, open(f"{OUT}/candidates.json", "w"), indent=1, ensure_ascii=False)

if __name__ == "__main__":
    main()
