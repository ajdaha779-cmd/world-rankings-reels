"""Недельная пачка роликов для ручной загрузки (YouTube / TikTok): форматы чередуются,
названия/описания и расписание публикаций пишутся рядом.

Запуск:  .venv/bin/python make_batch.py            — 14 роликов (2 в день на неделю)
         .venv/bin/python make_batch.py --count 3  — пробная пачка
"""
import argparse, datetime, json, os, random, shutil, subprocess, sys, time
from zoneinfo import ZoneInfo

from catalog import ACCENTS, BASE
from formats import next_item

NEXT = os.path.join(BASE, "data", "youtube_next.json")  # 20.11: с какого дня следующая автопачка
USED = os.path.join(BASE, "data", "used_youtube.json")  # своя очередь тем: YouTube не зависит от Instagram
OUTBOX = os.path.join(BASE, "к-публикации")
LOCAL = ZoneInfo("Asia/Baku")
AUDIENCE = ZoneInfo("America/New_York")
POST_TIMES = ["09:00", "13:00", "19:00"]  # по времени США (восток) — пик просмотров Shorts


def notify(msg):
    if not shutil.which("osascript"):  # не Mac (GitHub Actions)
        return
    subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "Рейтинги"'], check=False)


def slots(count, start_date):
    out, day = [], start_date
    while len(out) < count:
        for hm in POST_TIMES:
            hh, mm = map(int, hm.split(":"))
            out.append(datetime.datetime(day.year, day.month, day.day, hh, mm, tzinfo=AUDIENCE))
            if len(out) == count:
                break
        day += datetime.timedelta(days=1)
    return out



def _recent_countries(titles, n=2):
    """Страны из флагов-эмодзи в названиях последних n роликов (🇨🇳 → CN)."""
    out = set()
    for t in titles[-n:]:
        cps = [ord(ch) - 0x1F1E6 for ch in t if 0x1F1E6 <= ord(ch) <= 0x1F1FF]
        out |= {chr(65 + a) + chr(65 + b) for a, b in zip(cps[::2], cps[1::2])}
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=21)
    ap.add_argument("--start", help="первый день публикаций, ГГГГ-ММ-ДД (по умолчанию — после прошлой пачки или завтра)")
    ap.add_argument("--upload", action="store_true", help="сразу загрузить на YouTube с отложенной публикацией (API)")
    ap.add_argument("--daily", action="store_true",
                    help="20.11: 3 ролика на сегодня (по Нью-Йорку), темы — по свежей статистике; раз в день")
    ap.add_argument("--keys", help="20.11: список тем через запятую (по хитам) вместо автоподбора")
    args = ap.parse_args()
    keys = args.keys.split(",") if args.keys else None
    if keys:
        args.count = len(keys)
    if args.daily:  # пользователь 20.11: «никогда заранее на несколько дней — каждый день аналитика и подбор»
        today_ny = datetime.datetime.now(AUDIENCE).date()
        if os.path.exists(NEXT) and json.load(open(NEXT))["start"] > str(today_ny):
            print("сегодняшние ролики YouTube уже загружены")
            return
        args.start, args.count = str(today_ny), len(POST_TIMES)
    elif not args.start and os.path.exists(NEXT):
        if os.environ.get("GITHUB_EVENT_NAME") == "schedule" and json.load(open(NEXT))["start"] > str(datetime.date.today() + datetime.timedelta(days=3)):
            print("автопачка: запас роликов ещё есть, пропуск")  # запасной запуск расписания в понедельник
            return
        args.start = max(json.load(open(NEXT))["start"], str(datetime.date.today() + datetime.timedelta(days=1)))
    token = None
    if args.upload:
        import youtube
        token = youtube.access_token()
        try:  # 20.11: свежие просмотры канала → hits.py подбирает темы, которые залетают на YouTube
            print(f"статистика YouTube: {len(youtube.channel_stats(token))} роликов", flush=True)
            import hits
            hits.report()
        except Exception as e:
            print(f"статистика YouTube не получена: {str(e)[:200]}")

    used = set(json.load(open(USED))) if os.path.exists(USED) else set()
    today = datetime.date.today()
    rng = random.Random(today.toordinal())
    start = datetime.date.fromisoformat(args.start) if args.start else today + datetime.timedelta(days=1)
    folder = os.path.join(OUTBOX, f"{today:%Y-%m-%d}")
    os.makedirs(folder, exist_ok=True)
    plan, meta, recent = [], [], []
    # 20.12: страна не повторяется 3 ролика подряд (было: 5 из 8 — «X was richer than China until …», Марокко — 133)
    # 22.12: всё равно Китай в 5 из 11 (с Китаем 280–426, без — 800–1000) → страна не чаще 1 раза за 6 роликов (2 дня)
    try:
        recent_cc = [v["title"] for v in json.load(open(os.path.join(BASE, "data", "youtube_stats.json")))[-5:]]
    except (OSError, ValueError, KeyError):
        recent_cc = []
    now = datetime.datetime.now(AUDIENCE) + datetime.timedelta(minutes=40)
    for i, when in enumerate(w for w in slots(args.count, start) if w > now):  # прошедшие слоты дня — пропуск
        kind = None
        if args.daily:  # 20.11: формат — по статистике YouTube (h2h/гонки ×1.3–1.4, дуэли ×0.95), не по кругу
            import hits
            # 16.12, пользователь: «не делай то, что плохо работает». Последние 30: «X was bigger than Y until …» —
            # медиана 521, гонки 76, рейтинги 30, дуэли 44–139 → на YouTube только h2h (гонки — запас, если пары кончатся)
            kind = "race"
        item = None
        if keys:
            from formats import item_by_key
            item = item_by_key(keys[i], used)
            if not item:
                print(f"тема {keys[i]} недоступна — беру автоподбор", flush=True)
        req = None
        if args.daily and not item and not any(m.get("request") for m in meta):  # 25.11: заказ зрителя YouTube — первым
            import yt_requests
            req = yt_requests.top(used)
            if req:
                from formats import request_item
                item = request_item(req["a"], req["b"], used, by=req["users"])
                print(f"заказ зрителей YouTube: {req['a']}-{req['b']} ({req['votes']} голосов)", flush=True)
                if not item:
                    import data
                    if not data.OFFLINE:  # 06.12: при сбое World Bank заказ не списываем — сделаем в другой день
                        yt_requests.mark(req, None, None)
                    req = None
        item = item or next_item(i, used, rng, avoid=recent[-2:] + [f"cc:{c}" for c in _recent_countries(recent_cc, 5)],
                                 kind=kind)
        if not item:
            notify("Темы закончились — нужно добавить новые в catalog.py")
            break
        fname = f"{i + 1:02d}_{item['slug']}.mp4"
        t0 = time.time()
        item["render"](os.path.join(folder, fname), i, ACCENTS[i % len(ACCENTS)])
        print(f"[{i + 1}/{args.count}] {item['kind']:7s} {fname}  {time.time() - t0:.0f}s", flush=True)
        used.add(item["key"])
        recent.append(item["topic"])
        recent_cc.append(item["title"])
        json.dump(sorted(used), open(USED, "w"), ensure_ascii=False, indent=0)
        loc = when.astimezone(LOCAL)
        if args.upload:
            import re, youtube
            tags = [w[1:] for w in re.findall(r"#\w+", item["description"]) if w != "#shorts"]
            utc = when.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:00Z")
            for attempt in range(3):
                try:
                    item["video_id"] = youtube.upload(os.path.join(folder, fname), item["title"], item["description"],
                                                      tags, utc, token=youtube.access_token())
                    break
                except Exception as e:
                    print(f"загрузка не удалась ({attempt + 1}/3): {str(e)[:200]}", flush=True)
                    time.sleep(30)
        if req and item.get("video_id"):
            yt_requests.mark(req, item["video_id"], utc)
        meta.append({"request": bool(req), "file": fname, "kind": item["kind"], "publish_us_east": when.isoformat(),
                     "publish_baku": loc.isoformat(), "title": item["title"], "description": item["description"],
                     "caption_tiktok_instagram": item["short"], "video_id": item.get("video_id")})
        plan.append(f"── {i + 1:02d}. {fname}\n"
                    f"Публикация: {loc:%d.%m %A %H:%M} по Баку  (= {when:%H:%M} в Нью-Йорке)\n\n"
                    f"YouTube — название:\n{item['title']}\n\nYouTube — описание:\n{item['description']}\n\n"
                    f"TikTok / Instagram — подпись:\n{item['short']}\n")
    if not meta:
        if args.daily:
            json.dump({"start": str(start + datetime.timedelta(days=1))}, open(NEXT, "w"))
            print("на сегодня слотов не осталось")
            return
        sys.exit("нет свободных тем")
    json.dump(meta, open(os.path.join(folder, "metadata.json"), "w"), ensure_ascii=False, indent=2)
    last = datetime.datetime.fromisoformat(meta[-1]["publish_us_east"]).date()
    json.dump({"start": str(last + datetime.timedelta(days=1))}, open(NEXT, "w"))
    if args.upload and not all(m["video_id"] for m in meta):
        sys.exit(f"не загрузились: {[m['file'] for m in meta if not m['video_id']]} — файлы в артефакте, загрузить вручную")
    with open(os.path.join(folder, "РАСПИСАНИЕ.txt"), "w") as f:
        f.write(f"Пачка от {today:%d.%m.%Y}: {len(meta)} роликов, публикация с {start:%d.%m}.\n"
                "Как выложить — см. ИНСТРУКЦИЯ.txt в папке проекта.\n\n" + "\n".join(plan))
    notify(f"Готово: {len(meta)} роликов")
    print(folder)


if __name__ == "__main__":
    main()
