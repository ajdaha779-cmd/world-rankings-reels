"""Длинные видео YouTube 16:9 на 3–5 минут (30.11, пользователь: «делать ещё и видео на 3–5 минут»).

Большая гонка графиков за 60+ лет: топ-12 стран год за годом, лента обгонов справа,
голос на ключевых моментах (смена лидера, обгоны в тройке, новые в топ-10, десятилетия),
в конце — итог и «самый большой взлёт». Данные — только World Bank.

  python longform.py pop world            — отрендерить в preview/
  python longform.py pop world --upload   — и загрузить на YouTube (публично сразу)
"""
import math, os, subprocess, sys
import numpy as np
from PIL import Image, ImageDraw

import engine
from engine import font, flag, text, mix_color, clamp, ease_out, ease_back, FPS, SR, OUT, FF
from catalog import FMT, COUNTRIES, GROUPS, RACE_TOPICS
import data, tts
from sound import race_track
from race import _color

LW, LH = 1920, 1080
TOP = 12
INTRO, OUTRO = 7.0, 16.0


class LongVideo(engine.Video):
    def __init__(self, name, duration, out_path):
        self.name, self.duration, self.out_path = name, duration, out_path
        self.n = int(round(duration * FPS))
        self.events = []
        self.tmp = os.path.join(OUT, f"_{name}_v.mp4")
        self.p = subprocess.Popen(
            [FF, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{LW}x{LH}",
             "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
             "-pix_fmt", "yuv420p", self.tmp], stdin=subprocess.PIPE)

    def write(self, img):
        self.p.stdin.write(img.tobytes())


def _bg(accent):
    y, x = np.mgrid[0:LH, 0:LW]
    t = (y / LH)[:, :, None]
    arr = np.array((20, 22, 38))[None, None, :] * (1 - t) + np.array((7, 8, 15))[None, None, :] * t
    for cx, cy, r, col in ((0.15, 0.2, 0.5, accent), (0.85, 0.85, 0.45, (64, 120, 255))):
        d = np.sqrt(((x / LW - cx) * 1.7) ** 2 + (y / LH - cy) ** 2)
        arr += np.array(col)[None, None, :] * (0.10 * np.clip(1 - d / r, 0, 1) ** 2)[:, :, None]
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8))


def _ord(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def plan_events(years, series):
    """События по годам: смена лидера, перестановки в тройке, новички топ-10 (для ленты и голоса)."""
    ev, prev = [], None
    for i, y in enumerate(years):
        ranked = [c for c in sorted(series, key=lambda c: -(series[c][i] or -1)) if series[c][i] is not None]
        if prev:
            if ranked[0] != prev[0]:
                ev.append((y, 3, f"{COUNTRIES[ranked[0]]} becomes #1", ranked[0],
                           f"{y}. {COUNTRIES[ranked[0]]} overtakes {COUNTRIES[prev[0]]} and becomes number one!"))
            else:
                for r in (1, 2):
                    c = ranked[r]
                    if c != prev[r] and prev.index(c) > r:
                        ev.append((y, 2, f"{COUNTRIES[c]} → #{r + 1}", c,
                                   f"{y}: {COUNTRIES[c]} climbs to number {r + 1}."))
                        break
            for r in range(3, 10):  # обгоны внутри топ-10 — для ленты (голос — только крупные)
                c = ranked[r]
                if c in prev[:10] and prev.index(c) > r and not any(e[0] == y and e[3] == c for e in ev):
                    o = next((x for x in prev[:prev.index(c)] if x in ranked and ranked.index(x) > r), prev[r])
                    ev.append((y, 0, f"{COUNTRIES[c]} passes {COUNTRIES[o]}", c, ""))
                    break
            new = [c for c in ranked[:10] if c not in prev[:10]]
            for c in new[:1]:
                ev.append((y, 1, f"{COUNTRIES[c]} enters the top 10", c, f"{COUNTRIES[c]} enters the top ten."))
        prev = ranked
    return ev


def render(tid="pop", grp="world", out_path=None, seed=7, accent=(255, 196, 46)):
    topic = next(t for t in RACE_TOPICS if t["id"] == tid)
    fmt = FMT[topic["fmt"]]
    fr = data.race_frames(topic["ind"], grp, top_n=TOP, min_pop=1e6 if tid in data.SMALL_NOISY else 0)
    years, series = fr
    ny = len(years)
    per_year = clamp(200.0 / (ny - 1), 2.4, 4.2)  # гонка ≈ 3,3 мин
    t0 = INTRO
    race_end = t0 + (ny - 1) * per_year
    dur = race_end + OUTRO
    codes = list(series)
    gname = GROUPS[grp][0]
    where = f"among {gname}" if "countries" in gname else f"in {gname}"
    y0, y1 = years[0], years[-1]
    title = topic["question"].format(g=where, y0=y0, y1=y1)

    def at(i):
        return {c: series[c][i] for c in codes if series[c][i] is not None}

    def values(t):
        f = clamp((t - t0) / per_year, 0, ny - 1)
        i = min(int(f), ny - 2)
        k = f - i
        k = k * k * (3 - 2 * k)  # плавно внутри года
        out = {}
        for c in codes:
            a, b = series[c][i], series[c][i + 1]
            if a is None and b is None:
                continue
            a, b = (b if a is None else a), (a if b is None else b)
            out[c] = a + (b - a) * k
        return out, years[0] + f

    events = plan_events(years, series)
    ev_t = [(t0 + (y - y0) * per_year, *rest) for y, *rest in events]

    # голос: вступление, события (не чаще раза в 7 с, важные — в приоритете), десятилетия, финал
    first = sorted(at(0), key=lambda c: -at(0)[c])
    last = sorted(at(ny - 1), key=lambda c: -at(ny - 1)[c])
    climb = max(last[:10], key=lambda c: (first.index(c) if c in first else len(first) + 3) - last.index(c))
    c_from = first.index(climb) + 1 if climb in first else None
    voice_plan = [(0.4, f"{title.split(',')[0]}. {y0} to {y1}. Watch who rises, and who falls."),
                  (t0 - 0.2, f"{y0}. {COUNTRIES[first[0]]} starts at number one.")]
    busy = t0 + 4
    chosen = []
    for t, prio, cap, c, line in ev_t:
        if prio == 0:
            continue
        if prio == 3 or all(abs(t - u) > 7 for u, *_ in chosen):
            chosen.append((t, prio, cap, c, line))
    chosen = [e for e in chosen if e[1] >= 2 or len([x for x in chosen if abs(x[0] - e[0]) < 7]) == 1]
    for t, prio, cap, c, line in chosen:
        if t > busy:
            voice_plan.append((t + 0.2, line))
            busy = t + 5
    for y in years:
        if y % 10 == 0 and y > y0:
            t = t0 + (y - y0) * per_year
            if all(abs(t - u) > 6 for u, _ in voice_plan):
                i = years.index(y)
                lead = max(at(i), key=lambda c: at(i)[c])
                voice_plan.append((t + 0.1, f"{y}. {COUNTRIES[lead]} leads with {fmt(at(i)[lead])}."))
    end_lines = [(race_end + 0.3, f"{y1}. {COUNTRIES[last[0]]} is number one, with {fmt(at(ny - 1)[last[0]])}."),
                 (race_end + 5.0, f"The biggest climber: {COUNTRIES[climb]}"
                  + (f", from {_ord(c_from)} to {_ord(last.index(climb) + 1)}." if c_from else
                     f", from outside the chart to {_ord(last.index(climb) + 1)}.")),
                 (race_end + 10.0, "Which countries should we race next? Tell us in the comments, and subscribe!")]
    voice_plan = sorted(voice_plan) + end_lines
    print(f"{title}: {ny} лет, {dur / 60:.1f} мин, событий {len(events)}, реплик {len(voice_plan)}", flush=True)

    out_path = out_path or os.path.join(OUT, f"long_{tid}_{grp}.mp4")
    v = LongVideo(f"long_{tid}_{grp}", dur, out_path)
    bg = _bg(accent)
    f_title, f_sub, f_name, f_val = font(54), font(28, False), font(30), font(30)
    f_year, f_feed, f_feed_y = font(210), font(28), font(24, False)
    x0, top_y, slot = 70, 190, 66
    bar_h = 54
    max_bw = 1230 - x0 - 230
    feed_x = 1250
    pos, feed = {}, []
    leader_changes, top3_changes, decades = [], [], []
    leader = top3 = None
    ev_iter = list(ev_t)
    for fi in range(v.n):
        t = fi / FPS
        vals, yf = values(t)
        ranked = sorted(vals, key=lambda c: -vals[c])
        for r, c in enumerate(ranked):
            target = r if r < TOP else TOP + 1
            pos[c] = target if c not in pos else pos[c] + (target - pos[c]) * 0.12
        if t0 <= t <= race_end:
            if leader and ranked[0] != leader:
                leader_changes.append(t)
            if top3 and tuple(ranked[:3]) != top3:
                top3_changes.append(t)
            leader, top3 = ranked[0], tuple(ranked[:3])
        while ev_iter and ev_iter[0][0] <= t:
            feed.insert(0, (ev_iter.pop(0), t))
            feed = feed[:7]

        im = bg.copy()
        d = ImageDraw.Draw(im)
        text(d, (x0, 70), title.split(",")[0].upper(), f_title, anchor="lm")
        text(d, (x0, 125), f"{topic['sub']} · {y0} → {y1} · Source: World Bank Open Data", f_sub,
             fill=(160, 165, 190), anchor="lm")
        yr = int(min(yf, y1))
        text(d, (1180, 960), str(yr), f_year, fill=(58, 62, 92), anchor="rm")
        top_val = vals[ranked[0]] if ranked else 1
        for c in sorted(pos, key=lambda c: -pos[c]):
            p = pos[c]
            if p > TOP + 0.5 or c not in vals:
                continue
            y = int(top_y + p * slot)
            bw = max(6, int(max_bw * abs(vals[c]) / (abs(top_val) or 1)))
            col = _color(c)
            d.rounded_rectangle((x0, y, x0 + bw, y + bar_h), 14, fill=col)
            fl = flag(c.lower(), 40)
            fx = x0 + bw - fl.width - 10 if bw > fl.width + 20 else x0 + bw + 10
            im.paste(fl, (fx, y + (bar_h - fl.height) // 2), fl)
            name = COUNTRIES[c]
            vx = max(fx + fl.width + 12, x0 + bw + 12)
            if bw - fl.width - 30 > f_name.getlength(name):
                text(d, (x0 + 14, y + bar_h // 2), name, f_name, anchor="lm", stroke=2,
                     stroke_fill=mix_color(col, (0, 0, 0), 0.45))
                text(d, (vx, y + bar_h // 2), fmt(vals[c]), f_val, anchor="lm")
            else:
                text(d, (vx, y + bar_h // 2), f"{name}  {fmt(vals[c])}", f_val, anchor="lm")
        # лента событий справа
        d.rounded_rectangle((feed_x, 190, LW - 60, 980), 28, fill=(16, 18, 30), outline=(45, 48, 72), width=2)
        text(d, (feed_x + 30, 230), "KEY MOMENTS", font(30), fill=accent, anchor="lm")
        for k, ((te, prio, cap, c, _), shown_at) in enumerate(feed):
            a = ease_out((t - shown_at) / 0.4)
            yy = int(290 + k * 98 - (1 - a) * 40)
            if yy > 940:
                break
            col = accent if prio == 3 else (235, 238, 250) if prio >= 1 else (170, 175, 200)
            fl = flag(c.lower(), 40)
            im.paste(fl, (feed_x + 30, yy), fl)
            text(d, (feed_x + 30 + fl.width + 16, yy + 2), str(int(y0 + (te - t0) / per_year)), f_feed_y,
                 fill=(130, 135, 160), anchor="lt")
            text(d, (feed_x + 30 + fl.width + 16, yy + 30), cap, _fit_w(cap, LW - 120 - feed_x - fl.width), fill=col,
                 anchor="lt")
        # прогресс
        d.rounded_rectangle((x0, 1010, LW - 60, 1018), 4, fill=(40, 43, 64))
        xe = x0 + int((LW - 60 - x0) * clamp((t - t0) / (race_end - t0)))
        if xe > x0 + 8:
            d.rounded_rectangle((x0, 1010, xe, 1018), 4, fill=accent)

        if t < INTRO:  # вступление: заголовок крупно поверх затемнённой первой картины
            a = 1 - ease_out((t - (INTRO - 0.8)) / 0.8) if t > INTRO - 0.8 else 1.0
            ov = Image.blend(im, Image.new("RGB", (LW, LH), (8, 9, 18)), 0.9 * a)
            d2 = ImageDraw.Draw(ov)
            if a > 0.05:
                k = ease_back(t / 0.6)
                text(d2, (LW // 2, int(400 - (1 - k) * 80)), title.split(",")[0].upper(), _fit_w(title.split(",")[0].upper(), LW - 200, 76),
                     fill=mix_color((8, 9, 18), (255, 255, 255), a))
                text(d2, (LW // 2, 520), f"{y0} → {y1}", font(110), fill=mix_color((8, 9, 18), accent, a))
                text(d2, (LW // 2, 640), "Watch who rises — and who falls", font(40, False),
                     fill=mix_color((8, 9, 18), (200, 205, 225), a))
                for j, c in enumerate(last[:5]):
                    fl = flag(c.lower(), 60)
                    im_x = LW // 2 - 5 * 70 + j * 140
                    if a > 0.5:
                        ov.paste(fl, (im_x, 740), fl)
            im = ov
        if t >= race_end + 0.2:  # финал: итог и самый большой взлёт
            a = ease_back((t - race_end - 0.2) / 0.5)
            cx, cy = feed_x, 190
            d.rounded_rectangle((cx, cy, LW - 60, 980), 28, fill=(20, 22, 36), outline=accent, width=4)
            text(d, (cx + 30, cy + 45), f"#1 IN {y1}", font(34), fill=accent, anchor="lm")
            fl = flag(last[0].lower(), 90)
            im.paste(fl, (cx + 30, cy + 90), fl)
            text(d, (cx + 50 + fl.width, cy + 135), COUNTRIES[last[0]], _fit_w(COUNTRIES[last[0]], 330, 50), anchor="lm")
            if t >= race_end + 4.8:
                text(d, (cx + 30, cy + 260), "BIGGEST CLIMBER", font(34), fill=accent, anchor="lm")
                fl = flag(climb.lower(), 90)
                im.paste(fl, (cx + 30, cy + 305), fl)
                text(d, (cx + 50 + fl.width, cy + 330), COUNTRIES[climb], _fit_w(COUNTRIES[climb], 330, 44), anchor="lm")
                text(d, (cx + 50 + fl.width, cy + 380),
                     f"#{c_from} → #{last.index(climb) + 1}" if c_from else f"new → #{last.index(climb) + 1}",
                     font(36), fill=(200, 205, 225), anchor="lm")
            if t >= race_end + 9.8:
                text(d, (cx + 30, cy + 520), "Which countries", font(40), anchor="lm")
                text(d, (cx + 30, cy + 572), "should race next?", font(40), anchor="lm")
                text(d, (cx + 30, cy + 630), "Tell us in the comments 👇".replace(" 👇", ""), font(30, False),
                     fill=(190, 195, 215), anchor="lm")
                d.rounded_rectangle((cx + 30, cy + 680, cx + 380, cy + 750), 35, fill=(255, 0, 51))
                text(d, (cx + 205, cy + 715), "SUBSCRIBE", font(36))
        v.write(im)

    decades = [t0 + (y - y0) * per_year for y in years if y % 10 == 0 and y > y0]
    voice = tts.lines(voice_plan, seed)
    track = race_track(dur, race_end, race_end + 10, decades=decades, leader_changes=leader_changes,
                       top3_changes=top3_changes[::3], seed=seed, voice=voice)
    v.finish(audio=track)
    tags = ["data", "statistics", "countries", "worldbank", "history", "barchartrace"] + topic["tags"].split()
    desc = (f"{title}. Every year from {y0} to {y1} — who rose, who fell, and who ends up #1.\n\n"
            f"Key moments:\n" + "\n".join(f"• {int(y0 + (t - t0) / per_year)} — {cap}" for t, p, cap, c, _ in chosen[:15])
            + f"\n\nSource: World Bank Open Data ({topic['sub']}).\n\nWhich countries should we race next? Comment below 👇\n"
            + " ".join("#" + x for x in tags[:8]))
    name = title.split(",")[0].title().replace(" In The ", " in the ").replace(" Of ", " of ")
    return {"path": out_path, "title": f"{name} {y0}–{y1} | Data Race 📊"[:100], "description": desc,
            "tags": tags, "dur": dur}


def _fit_w(s, max_w, size=28):
    f = font(size)
    while f.getlength(s) > max_w and size > 16:
        size -= 2
        f = font(size)
    return f


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    tid, grp = (a + ["pop", "world"])[:2]
    os.makedirs("preview", exist_ok=True)
    res = render(tid, grp, out_path=f"preview/long_{tid}_{grp}.mp4")
    print(res["title"], "\n", res["description"], flush=True)
    if "--upload" in sys.argv:
        import youtube
        youtube.upload(res["path"], res["title"], res["description"], res["tags"])
