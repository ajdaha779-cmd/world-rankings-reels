"""30.11: проверка плашки «Follow» в конце роликов YouTube — 3 формата в preview/."""
import os, sys, random
os.environ["REELS_PLATFORM"] = "youtube"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import formats
os.makedirs("preview", exist_ok=True)
for key in ["h2h:CN-US", "race:pop:asia", "pop:world"]:
    it = formats.item_by_key(key, set())
    print(key, it and it["title"])
    if it:
        it["render"](f"preview/{key.replace(':', '_')}.mp4", 0, (255, 200, 60))
