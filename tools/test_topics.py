"""16.12: пробный рендер новых тем разведки (Instagram) — в preview/."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import formats
formats.TEST_MODE[0] = True  # новые темы проходят только в режиме разведки
os.makedirs("preview", exist_ok=True)
for key in sys.argv[1:] or ["mengap:europe", "birthrisk:world"]:
    it = formats.item_by_key(key, set())
    print(key, it and it["title"], flush=True)
    if it:
        it["render"](f"preview/{key.replace(':', '_')}.mp4", 0, (255, 200, 60))
