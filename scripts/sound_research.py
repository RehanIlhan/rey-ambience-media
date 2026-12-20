"""Study the most-viewed long ambience videos per sound type.
Saves metadata + audio statistics + spectrograms (no third-party audio is kept)."""
import json, subprocess, sys, os, glob
import numpy as np

QUERIES = {
    "rain": "rain sounds for sleeping",
    "storm": "thunderstorm sounds for sleeping",
    "stream": "forest stream sounds for sleeping",
    "water": "running water sounds relaxing",
    "fire": "crackling fireplace sounds",
    "birds": "birds chirping nature sounds forest",
    "waves": "ocean waves sounds for sleeping",
    "wind": "wind sounds for sleeping",
}
OUT = "research"
TOP = int(os.environ.get("TOP", "4"))

def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)

def stats(wav):
    import scipy.io.wavfile as wf
    sr, x = wf.read(wav)
    x = x.astype(np.float32) / 32768
    st = None
    if x.ndim == 2:
        l, r = x[:, 0], x[:, 1]
        st = float(np.corrcoef(l, r)[0, 1]) if l.std() > 0 and r.std() > 0 else 1.0
        x = x.mean(1)
    n = 4096
    frames = np.lib.stride_tricks.sliding_window_view(x, n)[::n // 2]
    spec = np.abs(np.fft.rfft(frames * np.hanning(n), axis=1)) ** 2
    f = np.fft.rfftfreq(n, 1 / sr)
    tot = spec.sum()
    bands = [(0, 150), (150, 500), (500, 2000), (2000, 6000), (6000, sr / 2)]
    share = {f"{a}-{int(b)}": round(float(spec[:, (f >= a) & (f < b)].sum() / tot), 3) for a, b in bands}
    cent = float((spec.sum(0) * f).sum() / tot)
    flat = float(np.exp(np.mean(np.log(spec.mean(0) + 1e-12))) / spec.mean(0).mean())
    env = np.sqrt((frames ** 2).mean(1))
    db = 20 * np.log10(env + 1e-9)
    flux = np.maximum(np.diff(np.log(spec + 1e-9), axis=0), 0).mean(1)
    thr = flux.mean() + 2.5 * flux.std()
    onsets = int(((flux[1:-1] > thr) & (flux[1:-1] > flux[:-2]) & (flux[1:-1] > flux[2:])).sum())
    dur = len(x) / sr
    return dict(centroid_hz=round(cent), band_energy=share, flatness=round(flat, 4),
                level_spread_db=round(float(np.percentile(db, 95) - np.percentile(db, 5)), 1),
                onsets_per_sec=round(onsets / dur, 2), stereo_corr=None if st is None else round(st, 3))

def lufs(wav):
    r = sh(["ffmpeg", "-i", wav, "-af", "ebur128", "-f", "null", "-"])
    for line in r.stderr.splitlines()[::-1]:
        if line.strip().startswith("I:"):
            return float(line.split()[1])

def main():
    os.makedirs(f"{OUT}/spec", exist_ok=True)
    report = {}
    for key, q in QUERIES.items():
        r = sh(["yt-dlp", f"ytsearch25:{q}", "--flat-playlist", "-J", "--no-warnings"])
        if r.returncode:
            report[key] = {"error": r.stderr[-500:]}; print(key, "search failed", r.stderr[-300:]); continue
        ents = json.loads(r.stdout).get("entries", [])
        ents = [e for e in ents if (e.get("duration") or 0) >= 1800 and e.get("view_count")]
        ents.sort(key=lambda e: -e["view_count"])
        vids = []
        for e in ents[:TOP]:
            vid = e["id"]
            info = dict(id=vid, title=e.get("title"), channel=e.get("channel") or e.get("uploader"),
                        views=e.get("view_count"), duration_min=round((e.get("duration") or 0) / 60))
            base = f"/tmp/{key}-{vid}"
            d = sh(["yt-dlp", "-f", "bestaudio", "--download-sections", "*600-660", "-x", "--audio-format", "wav",
                    "-o", base + ".%(ext)s", "--no-warnings", f"https://www.youtube.com/watch?v={vid}"])
            wavs = glob.glob(base + "*.wav")
            if wavs:
                w = base + "-44.wav"
                sh(["ffmpeg", "-y", "-i", wavs[0], "-ar", "44100", "-ac", "2", w])
                try:
                    info["audio"] = stats(w); info["audio"]["lufs"] = lufs(w)
                except Exception as ex:
                    info["audio_error"] = str(ex)
                sh(["ffmpeg", "-y", "-i", w, "-lavfi", "showspectrumpic=s=800x300:legend=1:scale=log",
                    f"{OUT}/spec/{key}-{vid}.png"])
                for p in glob.glob(base + "*"):
                    os.remove(p)
            else:
                info["audio_error"] = d.stderr[-300:]
            vids.append(info); print(key, info.get("views"), info.get("title"))
        report[key] = {"query": q, "top": vids}
    # our own generators for comparison
    ours = {}
    sys.path.insert(0, "ambience")
    for key in QUERIES:
        p = f"/tmp/ours-{key}.wav"
        if key in ("rain", "storm"):
            r = sh([sys.executable, "ambience/soundscape.py", "--preset", "rain_calm" if key == "rain" else "storm", "--seconds", "60", p])
        else:
            r = sh([sys.executable, "ambience/nature.py", "--preset", key, "--seconds", "60", p])
        if os.path.exists(p):
            ours[key] = stats(p); ours[key]["lufs"] = lufs(p)
            sh(["ffmpeg", "-y", "-i", p, "-lavfi", "showspectrumpic=s=800x300:legend=1:scale=log", f"{OUT}/spec/OURS-{key}.png"])
        else:
            ours[key] = {"error": (r.stderr or r.stdout)[-300:]}
    report["_ours"] = ours
    json.dump(report, open(f"{OUT}/top_ambience.json", "w"), indent=1, ensure_ascii=False)

if __name__ == "__main__":
    main()
