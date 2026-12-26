"""Fix a video that was filmed sideways: rotate it upright, re-upload, hide the sideways copies."""
import base64, json, os, re, subprocess, sys
from datetime import datetime, timedelta, timezone
import requests, yt_dlp
from googleapiclient.http import MediaFileUpload
from transfer import youtube_client, load, save, ydl_opts

OUT = sys.__stdout__          # short public summary (titles of public videos only)
import traceback
def _hook(t, v, tb):
    traceback.print_exception(t, v, tb, file=OUT); OUT.flush()
sys.excepthook = _hook
def say(*a):
    print(*a); print(*a, file=OUT, flush=True)

done, cat = load("uploaded.json", {}), {c["id"]: c for c in load("catalogue.json", [])}
WORDS = re.compile(r"make ?-?up|mua|tutorial|foundation|concealer|lash|grwm|get ready|beat face|contour|lipstick|blush", re.I)
recent = sorted([t for t, r in done.items() if r.get("youtube") and not r.get("removed")], key=int, reverse=True)[:12]
target = os.environ.get("PRIORITY", "").strip()
if not target:
    hits = []
    for t in recent:
        text = f"{done[t].get('title','')} {cat.get(t, {}).get('caption','')}"
        say(f"  recent {t}: {done[t].get('title','')[:70]}")
        if WORDS.search(text):
            hits.append(t)
    if len(hits) != 1:
        sys.exit(f"Found {len(hits)} makeup matches, not acting: {hits}")
    target = hits[0]
try:
    rec = done[target]
    say(f"Target TikTok {target}: {rec.get('title')}")

    os.makedirs("work", exist_ok=True)
    url = cat.get(target, {}).get("url") or f"https://www.tiktok.com/@charesagayle/video/{target}"
    with yt_dlp.YoutubeDL(ydl_opts({"outtmpl": "work/rot.%(ext)s", "format": "b[vcodec!=none][acodec!=none]/b"})) as y:
        info = y.extract_info(url, download=True)
    src = y.prepare_filename(info) if False else [f"work/{f}" for f in os.listdir("work") if f.startswith("rot.")][0]
    dur = float(info.get("duration") or 0)

    # which way is upright? show Claude the middle frame both ways
    def frame(vf, path):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(max(dur / 2, 1)), "-i", src, "-frames:v", "1",
                        "-vf", f"{vf},scale=640:-2", path], check=True)
        return base64.b64encode(open(path, "rb").read()).decode()
    imgs = {"A": frame("transpose=1", "work/a.jpg"), "B": frame("transpose=2", "work/b.jpg")}
    content = []
    for k, b in imgs.items():
        content += [{"type": "text", "text": f"Image {k}:"}, {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}}]
    content.append({"type": "text", "text": "One of these two images is the right way up (person's head at the top, upright). Reply with just A or B."})
    r = requests.post("https://api.anthropic.com/v1/messages", timeout=120, headers={
        "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": "claude-sonnet-5-5", "max_tokens": 5, "messages": [{"role": "user", "content": content}]})
    m = re.search(r"\b([AB])\b", r.json()["content"][0]["text"].upper())
    ans = m.group(1) if m else "B"
    tr = {"A": "transpose=1", "B": "transpose=2"}[ans]
    say(f"Upright direction: {'clockwise' if ans == 'A' else 'anticlockwise'}")

    full = "work/upright.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-vf", f"{tr},scale=1920:1080:force_original_aspect_ratio=decrease,"
                    "pad=1920:1080:(ow-iw)/2:(oh-ih)/2", "-metadata:s:v", "rotate=0", "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "20", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", full], check=True)

    yt = youtube_client()
    def meta(vid):
        it = yt.videos().list(part="snippet", id=vid).execute().get("items", [])
        return it[0]["snippet"] if it else None
    def put(path, sn, publish_at=None):
        status = {"privacyStatus": "private", "publishAt": publish_at, "selfDeclaredMadeForKids": False} if publish_at \
            else {"privacyStatus": "public", "selfDeclaredMadeForKids": False}
        body = {"snippet": {k: sn[k] for k in ("title", "description", "tags", "categoryId") if k in sn}, "status": status}
        req = yt.videos().insert(part="snippet,status", body=body, media_body=MediaFileUpload(path, resumable=True))
        resp = None
        while resp is None:
            _, resp = req.next_chunk()
        return resp["id"]

    old_long = rec.get("long") or rec.get("youtube")
    old_ids = list(dict.fromkeys([i for i in [old_long, rec.get("youtube")] + list(rec.get("clips", [])) if i]))
    sn = meta(old_long) or {"title": rec.get("title", "Makeup tutorial"), "description": ""}
    new_long = put(full, sn)
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(max(dur / 3, 1)), "-i", full, "-frames:v", "1", "work/thumb.jpg"], check=True)
        yt.thumbnails().set(videoId=new_long, media_body=MediaFileUpload("work/thumb.jpg")).execute()
    except Exception as e:
        print("thumbnail skipped:", e)
    say(f"New upright video: https://youtu.be/{new_long}")

    # Shorts: same moments as before, now upright, in a 9:16 frame with a blurred fill
    new_clips, ranges = [], list(rec.get("clip_ranges") or [])
    olds = list(rec.get("clips", []))
    while len(ranges) < len(olds):          # no saved range: take evenly spaced 45s moments
        k = len(ranges); a = dur * (k + 1) / (len(olds) + 1) - 22
        ranges.append([max(a, 0), min(a + 45, dur)])
    start_at = datetime.now(timezone.utc) + timedelta(hours=1)
    for n, (cid, rg) in enumerate(zip(olds, ranges)):
        a, b = (rg[0], rg[1]) if isinstance(rg, (list, tuple)) else (rg.get("start"), rg.get("end"))
        out = f"work/clip{n}.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(a), "-to", str(b), "-i", full, "-filter_complex",
                        "[0:v]split[x][y];[x]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=30:3[bg];"
                        "[y]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2", "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "21", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out], check=True)
        csn = meta(cid) or {"title": sn["title"][:90] + " #Shorts", "description": sn.get("description", "")}
        when = (start_at + timedelta(hours=2 * n)).isoformat(timespec="seconds").replace("+00:00", "Z")
        new_clips.append(put(out, csn, when))
        say(f"New upright Short {n + 1}: https://youtu.be/{new_clips[-1]}")

    deleted = []   # sideways copies are hidden (set private), not deleted, so nothing is lost
    for vid in old_ids:
        try:
            yt.videos().update(part="status", body={"id": vid, "status": {"privacyStatus": "private"}}).execute()
            deleted.append(vid)
        except Exception as e:
            print("could not hide", vid, e)
    say(f"Hid {len(deleted)} sideways copies (set to private).")

    rec.update({"youtube": new_long, "long": new_long, "clips": new_clips, "clip_ranges": ranges[:len(new_clips)], "rotated": ans,
                "clips_reviewed": True, "long_public": datetime.now(timezone.utc).isoformat(timespec="minutes")})
    rec.setdefault("clips_retired", []).extend(deleted)
    save("uploaded.json", done)

except Exception:
    traceback.print_exc(file=OUT); OUT.flush(); raise
