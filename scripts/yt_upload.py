"""Upload one video to YouTube with the official Data API v3 (free quota).

Credentials come only from environment variables (GitHub Actions secrets):
  YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN
Nothing secret is read from or written to files.

Usage:
  python3 scripts/yt_upload.py video.mp4 meta.json [thumb.jpg]
  python3 scripts/yt_upload.py thumb VIDEO_ID thumb.jpg
meta.json: {"title": ..., "description": ..., "tags": [...],
            "privacy": "public", "category": "10", "made_for_kids": false}

Standard library only, so it runs on a bare GitHub Actions runner.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = ("https://www.googleapis.com/upload/youtube/v3/videos"
              "?uploadType=resumable&part=snippet,status")


def access_token():
    body = urllib.parse.urlencode({
        "client_id": os.environ["YT_CLIENT_ID"],
        "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }).encode()
    with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, body)) as r:
        return json.load(r)["access_token"]


def upload(path, meta):
    tok = access_token()
    size = os.path.getsize(path)
    resource = {
        "snippet": {
            "title": meta["title"][:100],
            "description": meta.get("description", "")[:5000],
            "tags": meta.get("tags", []),
            "categoryId": str(meta.get("category", "10")),
        },
        "status": {
            "privacyStatus": meta.get("privacy", "public"),
            "selfDeclaredMadeForKids": bool(meta.get("made_for_kids", False)),
            "containsSyntheticMedia": bool(meta.get("synthetic", False)),
        },
    }
    if meta.get("publish_at"):  # scheduled release: YouTube needs privacy private until then
        resource["status"]["privacyStatus"] = "private"
        resource["status"]["publishAt"] = meta["publish_at"]
    init = urllib.request.Request(
        UPLOAD_URL, json.dumps(resource).encode(), method="POST",
        headers={"Authorization": f"Bearer {tok}",
                 "Content-Type": "application/json; charset=UTF-8",
                 "X-Upload-Content-Type": "video/mp4",
                 "X-Upload-Content-Length": str(size)})
    with urllib.request.urlopen(init) as r:
        session = r.headers["Location"]
    with open(path, "rb") as f:
        put = urllib.request.Request(
            session, f.read(), method="PUT",
            headers={"Authorization": f"Bearer {tok}",
                     "Content-Type": "video/mp4"})
    with urllib.request.urlopen(put) as r:
        res = json.load(r)
    return res["id"], res["status"].get("privacyStatus")


def set_thumbnail(video_id, jpg):
    """thumbnails.set (allowed with the youtube.upload scope; channel must be verified)."""
    tok = access_token()
    with open(jpg, "rb") as f:
        req = urllib.request.Request(
            "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
            f"?videoId={video_id}&uploadType=media", f.read(), method="POST",
            headers={"Authorization": f"Bearer {tok}", "Content-Type": "image/jpeg"})
    try:
        with urllib.request.urlopen(req) as r:
            json.load(r)
        return "thumbnail set"
    except urllib.error.HTTPError as e:
        return f"thumbnail FAILED {e.code}: {e.read().decode()[:300]}"


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "thumb":
        print(sys.argv[2], set_thumbnail(sys.argv[2], sys.argv[3]))
        sys.exit(0)
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    with open(sys.argv[2], encoding="utf-8") as f:
        meta = json.load(f)
    try:
        vid, privacy = upload(sys.argv[1], meta)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        if e.code in (400, 403) and ("uploadLimitExceeded" in body or "quotaExceeded" in body):
            # daily YouTube limit: not a bug, so stop cleanly instead of failing the run
            print("UPLOAD LIMIT REACHED (daily YouTube limit) - retry tomorrow:", body[:300])
            sys.exit(0)
        print(f"UPLOAD FAILED {e.code}: {body[:800]}")
        raise
    print(f"https://youtu.be/{vid} ({privacy})")
    if len(sys.argv) == 4:
        print(set_thumbnail(vid, sys.argv[3]))
