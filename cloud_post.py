"""Один запуск в GitHub Actions:
  1. статистика прошлых роликов → веса форматов (канал делает больше того, что лучше смотрят);
  2. комментарии → заказы дуэлей от зрителей («Azerbaijan vs Turkey!»);
  3. выбор и рендер ролика → Reels → Stories → первый комментарий → ответ заказчикам.

Состояние хранится в data/*.json и коммитится обратно в репозиторий.
  python cloud_post.py            — сделать и опубликовать
  python cloud_post.py --dry-run  — только сделать ролик (проверка без публикации)
"""
import argparse, datetime, json, os, random, sys

from catalog import ACCENTS, BASE
from formats import next_item, pick_kind, make_duel, next_neutral
import instagram, insights, requests_q, analyze, replies
import render, race, duel, twists, tournament, fans, worldmap

USED = os.path.join(BASE, "data", "used_cloud.json")
HISTORY = os.path.join(BASE, "data", "history_cloud.json")
QUEUE = os.path.join(BASE, "data", "requests.json")
FIRST_COMMENT = {"duel": "Which 2 countries should battle next? Comment below ⚔️👇",
                 "default": "Drop your country's flag 👇 Every comment lights up your country on our world map 🌍 First one gets their name on it forever!"}


def load(path, default):
    return json.load(open(path)) if os.path.exists(path) else default


def save(path, obj, indent=1):
    json.dump(obj, open(path, "w"), ensure_ascii=False, indent=indent)


def loudness_safe(path):
    """Громкость по стандарту соцсетей (−14 LUFS, пик ≤ −1,5 dBTP). 13.11: Instagram отклонял карту с пиком −0,7 dBTP
    (ProcessingFailedError при загрузке); видео не перекодируется."""
    import subprocess
    from engine import FF
    fixed = path.replace(".mp4", "_ln.mp4")
    r = subprocess.run([FF, "-loglevel", "error", "-y", "-i", path, "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                        "-ar", "44100", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", fixed])
    return fixed if r.returncode == 0 and os.path.exists(fixed) else path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--mode", default="main", help="main — основной ролик; map — ролик-карта сверх основных")
    args = ap.parse_args()

    used = set(load(USED, []))
    history = load(HISTORY, [])
    queue = load(QUEUE, {})
    n = len(history)
    rng = random.Random(n * 7919 + datetime.date.today().toordinal())
    conf = instagram.conf() if (os.environ.get("IG_TOKEN") or os.path.exists(instagram.CONF)) else None

    weights = None
    if conf:
        analyze.run(conf, history, save=False)  # разбор каждого ролика → лог и data/АНАЛИЗ.md
        if any(h.get("stats") for h in history):
            weights = insights.kind_weights(history)
            print(f"веса форматов по статистике: {weights}")
        requests_q.collect(conf, history, queue)

    # 16.12, пользователь: «не делай то, что плохо работает» — последние 60: рейтинги 281, карты 159, дуэли 185, гонки 161
    kind = "ranking"
    # хит-темы почти исчерпаны по регионам → хит в том же регионе можно повторить через 3 недели (аудитория в основном новая)
    from formats import IG_TOPICS
    old = datetime.datetime.utcnow() - datetime.timedelta(days=21)
    last = {}
    for h in history:
        if h.get("at") and h.get("key"):
            last[h["key"]] = max(last.get(h["key"], ""), h["at"])
    again = {k for k, at in last.items() if k.split(":")[0] in IG_TOPICS and at < old.isoformat()}
    used -= again
    item, req = None, None
    cup = tournament.load()
    if False and conf and args.mode != "map":  # 16.11: турнир выключен — ~150 просмотров, 1 голос за матч; турнир: итоги голосования под прошлым матчем и, если пора, следующий матч — вне очереди
        try:
            tournament.tally(conf, cup)
            m = tournament.next_match(cup)
            item = tournament.make_item(cup, m) if m else None
        except Exception as e:
            print(f"турнир пропущен: {str(e)[:200]}")
            item = None
    fan = fans.load()
    if conf:  # очки стран за комментарии и ники для строки «Thanks for commenting»
        try:
            me = instagram.http("GET", f"{conf['api']}/{conf['user_id']}", {"fields": "username", "access_token": conf["token"]})
            fans.collect(conf, fan, history, me.get("username"))
            render.SHOUTS = fans.shoutouts(fan, 4)
            if args.mode == "map":  # карта — отдельный запуск раз в сутки, сверх основных (due.py)
                recent = instagram.http("GET", f"{conf['api']}/{conf['user_id']}/media",
                                        {"fields": "caption,timestamp", "limit": 5, "access_token": conf["token"]}).get("data", [])
                fresh = any("Light Up the World" in (r.get("caption") or "") and
                            datetime.datetime.utcnow() - datetime.datetime.strptime(r["timestamp"][:19], "%Y-%m-%dT%H:%M:%S")
                            < datetime.timedelta(hours=20) for r in recent)  # 13.11: защита от дубля карты
                if fans.map_due(fan) and not fresh:
                    fans.check_mentions(conf, fan, history[-1]["media_id"])  # не отмечаемых — с карты долой
                item = fans.make_map_item(fan) if fans.map_due(fan) and not fresh else None
                if not item:
                    print("карта: нет новых людей или уже выходила сегодня")
                    sys.exit(0)  # 20.11: не ошибка — не красить запуск в красный
        except Exception as e:
            print(f"фанаты пропущены: {str(e)[:200]}")
    if not item and args.mode != "map" and requests_q.top_request(queue, used) and \
            not any(h.get("requested") for h in history[-2:]):
        kind = "duel"  # 16.11: заказ зрителя — вне очереди (Mongolia vs South Korea по заказу: 484 просмотра)
    if kind == "duel" and not item:
        req = requests_q.top_request(queue, used)
        if req:
            item = make_duel(req["a"], req["b"], by=req["users"])
            print(f"дуэль по заказу зрителей ({req['votes']} голосов)")
    if kind in ("duel", "twist") and not item:  # 23.11: обычные дуэли в Instagram — 0 из 15 ≥500; только по заказу
        kind = "ranking" if rng.random() < 0.7 else "race"
    if not item and args.mode != "map" and n % 3 == 0:  # 23.11: разведка новой темы (16.12: пользователь «пробуй ещё всякие темы» — снова каждый 3-й)
        from formats import test_item
        item = test_item(used, rng)
        if item:
            print(f"разведка новой темы: {item['key']}")
    item = item or next_item(n, used, rng, avoid={h["topic"] for h in history[-2:]}, kind=kind)
    if not item:
        sys.exit("Ролики закончились — добавь темы в catalog.py")

    out = os.path.join(BASE, "work", f"{item['slug']}.mp4")
    item["render"](out, n, ACCENTS[n % len(ACCENTS)])
    timeline = {"ranking": render, "race": race, "duel": duel, "twist": twists, "fans": fans, "map": worldmap}[item["kind"]].LAST
    if item.get("topic") == "h2h":
        import h2h
        timeline = h2h.LAST
    print(f"ролик [{item['kind']}]: {out}\n{item['title']}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"video={out}\n")
    if args.dry_run:
        return

    out = loudness_safe(out)
    m = {"path": out, "key": item["key"], "title": item["title"], "caption_tiktok_instagram": item["short"]}
    try:
        media_id = instagram.publish(conf, m)
    except RuntimeError as e:
        if item["kind"] != "map" or "ProcessingFailed" not in str(e):
            raise
        # 13.11: Instagram отклонил карту с @отметками в подписи — повторяем без отметок (люди узнают из ответов бота)
        print(f"повтор без отметок: {str(e)[:120]}")
        m["caption_tiktok_instagram"] = "\n".join(l for l in item["short"].splitlines() if "@" not in l)
        media_id = instagram.publish(conf, m)
    story_id = None
    try:
        story_id = instagram.publish_story(conf, out)
    except Exception as e:  # история — бонус, Reels уже вышел
        print(f"история не опубликована: {str(e)[:200]}")
    if item.get("neutral"):
        requests_q.first_comment(conf, media_id, "Data only — no winners here. Please keep it respectful 🙏")
    else:
        requests_q.first_comment(conf, media_id, item.get("first_comment") or FIRST_COMMENT.get(item["kind"], FIRST_COMMENT["default"]))
    if req:
        requests_q.reply_all(conf, req, "Your battle is out! Check our latest reel 🔥⚔️")

    if item.get("cup_match"):
        tournament.posted(cup, item["cup_match"], media_id, datetime.datetime.utcnow().isoformat() + "Z")
    tournament.save(cup)
    if item["kind"] == "fans":
        fans.posted(fan, datetime.datetime.utcnow().isoformat() + "Z")
    if item["kind"] == "map":
        fans.map_posted(fan, item["lit_now"], item["tagged"], datetime.datetime.utcnow().isoformat() + "Z")
        fans.map_comment(conf, media_id, item["tagged"], fan)
        fans.notify(conf, fan, item["tagged"])
    fans.save(fan)
    used.add(item["key"])
    history.append({"kind": item["kind"], "topic": item["topic"], "key": item["key"], "title": item["title"],
                    "description": item["description"], "media_id": media_id, "story_id": story_id,
                    "requested": bool(req), "dur": timeline.get("dur"), "moments": timeline.get("moments"),
                    "at": datetime.datetime.utcnow().isoformat() + "Z"})
    save(USED, sorted(used), indent=0)
    save(HISTORY, history)
    save(QUEUE, queue)
    try:
        replies.run(conf, history, queue)
    except Exception as e:
        print(f"ответы на комментарии не отправлены: {e}")
    try:
        analyze.run(conf, history, save=True)
    except Exception as e:
        print(f"отчёт не обновлён: {e}")


if __name__ == "__main__":
    main()
