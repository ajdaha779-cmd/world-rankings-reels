"""30.11: длинное видео YouTube (обратный отсчёт) — рендер, загрузка публично, обложка, запись в data/youtube_long.json.

  python tools/publish_long.py rich world
"""
import datetime, json, os, subprocess, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import countdown, youtube
from engine import FF

DONE = os.path.join(countdown.data.CACHE, "..", "youtube_long.json")
tid, grp = (sys.argv[1:] + ["rich", "world"])[:2]
os.makedirs("preview", exist_ok=True)
res = countdown.render(tid, grp, out_path=f"preview/countdown_{tid}_{grp}.mp4")
print(res["title"], flush=True)
token = youtube.access_token()
vid = youtube.upload(res["path"], res["title"], res["description"], res["tags"], token=token)
print(f"длинное видео: https://youtube.com/watch?v={vid}", flush=True)
thumb = "preview/thumb.jpg"
subprocess.run([FF, "-y", "-loglevel", "error", "-ss", f"{res['thumb_t']:.2f}", "-i", res["path"], "-frames:v", "1",
                "-vf", "scale=1280:720", "-q:v", "3", thumb], check=True)
try:  # обложка: для неё канал должен быть подтверждён по телефону; не вышло — YouTube выберет кадр сам
    req = urllib.request.Request(f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={vid}",
                                 data=open(thumb, "rb").read(), method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"})
    urllib.request.urlopen(req, context=youtube.SSL, timeout=120).read()
    print("обложка поставлена")
except Exception as e:
    print(f"обложка не поставлена: {str(e)[:200]}")
done = json.load(open(DONE)) if os.path.exists(DONE) else []
done.append({"key": f"{tid}:{grp}", "video": vid, "at": datetime.datetime.utcnow().isoformat() + "Z", "title": res["title"]})
json.dump(done, open(DONE, "w"), ensure_ascii=False, indent=1)
