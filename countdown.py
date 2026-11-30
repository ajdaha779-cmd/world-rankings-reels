"""Длинное видео YouTube 16:9: обратный отсчёт «Топ-10» по карте мира (30.11).

Первая версия длинного видео (гонка 3,7 мин) — «очень скучно»: столбики медленно ползут, истории нет.
Здесь у каждой страны своя сцена, и на каждую фразу голоса — свой визуал:
  #N на весь экран → камера летит по карте к стране, страна загорается флагом → крупная цифра со сравнением
  с миром → график с 2000 года → факт (население, сколько живут). Перед №1 — пауза «угадай в комментариях».
Длительность сцен берётся из длины реплик (сначала озвучка, потом кадры). Данные — только World Bank.

  python countdown.py rich world            — preview/countdown_rich_world.mp4
  python countdown.py rich world --sample   — только вступление, №10 и №1 (быстрая проверка)
"""
import json, math, os, sys, urllib.request
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import engine
from engine import font, flag, text, mix_color, clamp, ease_out, ease_back, FPS, SR, OUT
from catalog import FMT, COUNTRIES, GROUPS, TOPICS
import data, tts
import worldmap as wm
from longform import LongVideo, _fit_w, _ord, LW, LH
from sound import beat, place, impact, whoosh, riser, bell, mix_voice, master, stereo, reverb, KEYS, bpm_for

# микрогосударства, которых нет в контурах 1:110m — ставим булавку по координатам
PINS = {"MC": (7.42, 43.74), "LI": (9.55, 47.16), "SG": (103.82, 1.35), "BH": (50.56, 26.07), "MT": (14.38, 35.94),
        "HK": (114.17, 22.32), "MO": (113.54, 22.2), "BM": (-64.78, 32.3), "SM": (12.46, 43.94), "AD": (1.52, 42.51)}
ACC = (255, 196, 46)


def world_value(ind):
    """Среднее по миру (агрегат WLD) — последнее значение."""
    path = os.path.join(data.CACHE, f"wld_{ind}.json")
    if not os.path.exists(path):
        url = f"https://api.worldbank.org/v2/country/WLD/indicator/{ind}?format=json&mrnev=1"
        with urllib.request.urlopen(url, timeout=60, context=data.SSL) as r:
            json.dump(json.load(r), open(path, "w"))
    rows = [r for r in json.load(open(path))[1] or [] if r["value"] is not None]
    return float(rows[0]["value"]) if rows else None


def _spoken_money(v):
    if v >= 1e6:
        return f"{v / 1e6:.1f} million dollars"
    return f"{round(v / 1000):,} thousand dollars" if v >= 10000 else f"{v:,.0f} dollars"


def _spoken_people(v):
    return f"{v / 1e9:.1f} billion" if v >= 1e9 else f"{v / 1e6:.1f} million" if v >= 1e6 else f"{round(v / 1000):,} thousand"


def _times(a, b):
    r = a / b
    return f"{r:.0f}" if r >= 3 else f"{r:.1f}"


MK = 2  # карта в двойном разрешении: при приближении контуры остаются чёткими


def hi_map(lit):
    from PIL import ImageFilter as _IF
    W2, H2 = wm.MW * MK, wm.MH * MK
    im = Image.new("RGB", (W2, H2), wm.OCEAN)
    d = ImageDraw.Draw(im)
    for gy in range(0, H2, 54 * MK):
        for gx in range(0, W2, 54 * MK):
            d.ellipse((gx - 2, gy - 2, gx + 2, gy + 2), fill=(28, 34, 60))
    geo = wm.shapes()
    for iso, g in geo.items():
        for pl in g["polys"]:
            d.polygon([(x * MK, y * MK) for x, y in pl], fill=wm.LAND)
            d.line([(x * MK, y * MK) for x, y in pl + [pl[0]]], fill=wm.BORDER, width=2)
    for iso in lit:
        g = geo.get(iso)
        if not g:
            continue
        x0, y0, x1, y1 = (int(v * MK) for v in g["bbox"])
        w, h = max(1, x1 - x0 + 2), max(1, y1 - y0 + 2)
        mask = Image.new("L", (w, h), 0)
        md = ImageDraw.Draw(mask)
        for pl in g["polys"]:
            md.polygon([(x * MK - x0, y * MK - y0) for x, y in pl], fill=255)
        mx0, my0, mx1, my1 = (int(v * MK) for v in g["main"])
        fl = wm._flag_fill(iso, max(1, mx1 - mx0 + 2), max(1, my1 - my0 + 2))
        fill = Image.new("RGB", (w, h), fl.resize((1, 1), Image.BOX).getpixel((0, 0)))
        fill.paste(fl, (mx0 - x0, my0 - y0))
        glow = mask.filter(_IF.GaussianBlur(18))
        im.paste(Image.new("RGB", (w, h), (255, 230, 150)), (x0, y0), glow.point(lambda q: int(q * 0.5)))
        im.paste(fill, (x0, y0), mask)
        for pl in g["polys"]:
            d.line([(x * MK, y * MK) for x, y in pl + [pl[0]]], fill=(255, 255, 255), width=4)
    return im


def where_xy(iso):
    g = wm.shapes().get(iso)
    if g:
        x0, y0, x1, y1 = g["main"]
        return (x0 + x1) / 2 * MK, (y0 + y1) / 2 * MK, max(x1 - x0, (y1 - y0) * 1.6) * MK
    lon, lat = PINS.get(iso, (0, 20))
    x, y = wm._xy(lon, lat)
    return x * MK, y * MK, 0


def build_facts(topic, grp, n=10):
    rows = data.ranking(topic, grp, top_n=n)[:n]
    hist = data.history(topic["ind"])
    pop, life = data.indicator("SP.POP.TOTL"), data.indicator("SP.DYN.LE00.IN")
    wld = world_value(topic["ind"])
    fmt = FMT[topic["fmt"]]
    out = []
    for rank, (iso, name, val, year) in reversed(list(enumerate(rows, 1))):
        h = hist.get(iso, {})
        ys = sorted(y for y in h if y >= 2000 and h[y] is not None)
        f = {"iso": iso, "name": name, "rank": rank, "val": val, "year": year, "fmt": fmt(val),
             "pop": pop.get(iso, (None,))[0], "life": life.get(iso, (None,))[0],
             "trend": [(y, h[y]) for y in ys]}
        lines = [f"Number {rank}: {name}."]
        if wld:
            lines.append(f"G.D.P. per person: about {_spoken_money(val)} a year. "
                         f"That's {_times(val, wld)} times the world average." if topic["id"] == "rich" else
                         f"{fmt(val)}. That's {_times(val, wld)} times the world average.")
        else:
            lines.append(f"{fmt(val)}.")
        if len(f["trend"]) >= 5:
            (ya, a), (yb, b) = f["trend"][0], f["trend"][-1]
            ch = b / a if a else 0
            lines.append(f"In {ya} it was {_spoken_money(a)}. Since then, it grew {_times(b, a)} times." if ch >= 1.15 else
                         f"Back in {ya} it was {_spoken_money(a)} — almost the same as today." if ch > 0.87 else
                         f"In {ya} it was {_spoken_money(a)}. It has actually fallen since then.")
            f["change"] = ch
        else:
            lines.append("")
        fact = []
        if f["pop"]:
            fact.append(f"Only {_spoken_people(f['pop'])} people live here" if f["pop"] < 1e7 else
                        f"{_spoken_people(f['pop'])} people live here")
        if f["life"]:
            fact.append(f"and they live to {f['life']:.0f} on average")
        lines.append((", ".join(fact) + ".") if fact else "")
        f["lines"] = lines
        f["wld"] = wld
        out.append(f)
    return out


def _voice(textv, voice):
    if not textv:
        return None
    if tts.available():
        try:
            return tts.say(tts.spoken(textv), voice)
        except Exception as e:
            print("озвучка:", e)
    return np.zeros(int(len(textv.split()) * 0.36 * SR))


def render(tid="rich", grp="world", out_path=None, seed=4, sample=False):
    topic = next(t for t in TOPICS if t["id"] == tid)
    gname = GROUPS[grp][0]
    where = f"among {gname}" if "countries" in gname else f"in {gname}"
    facts = build_facts(topic, grp)
    if sample:
        facts = [facts[0], facts[-1]]
    vname = tts.voice_for(seed)
    head = f"TOP 10 {topic['hook'][0]} COUNTRIES"
    sub = f"{topic['sub']} · {where} · World Bank data"

    # ---------- сценарий: (сцена, длительность, реплика, данные) ----------
    scenes, voice = [], []
    t = 0.0

    def add(kind, line, min_d, **kw):
        nonlocal t
        a = _voice(line, vname)
        d = max(min_d, (len(a) / SR + 0.5) if a is not None else 0)
        if a is not None:
            voice.append((t + 0.25, a))
        scenes.append(dict(kind=kind, t0=t, t1=t + d, **kw))
        t += d

    nm = topic["question"].format(g=where).rstrip("?")
    add("intro", f"The top ten {topic['hook'][0].lower()} countries {where.replace('in the world', 'on Earth')}, "
                 f"{topic['sub'].replace('(USD)', '').strip().lower().replace('gdp', 'by G.D.P.')}. Number one might surprise you.", 6.0)
    prev = None
    for k, f in enumerate(facts):
        if f["rank"] == 1:
            add("guess", "Before we reveal number one — what's your guess? Write it in the comments.", 4.0)
        add("slam", None, 1.3, f=f)
        add("fly", f["lines"][0], 3.6, f=f, prev=prev)
        add("stat", f["lines"][1], 4.0, f=f)
        if f["lines"][2]:
            add("trend", f["lines"][2], 4.0, f=f)
        if f["lines"][3]:
            add("fact", f["lines"][3], 3.0, f=f)
        prev = f
    add("final", "That's the top ten. Which countdown should we do next? Tell us in the comments, and subscribe!", 9.0)
    dur = t + 0.6
    print(f"{nm}: {len(facts)} стран, {dur / 60:.1f} мин, сцен {len(scenes)}", flush=True)

    # ---------- картинка ----------
    lit_maps = {}
    out_path = out_path or os.path.join(OUT, f"countdown_{tid}_{grp}.mp4")
    v = LongVideo(f"cd_{tid}_{grp}", dur, out_path)
    revealed = []
    f_rank_big = font(330)
    world_c = (wm.MW * MK / 2, wm.MH * MK / 2 + 60 * MK, 0.75 / MK)

    def cam(cx, cy, s):
        vw, vh = LW / s, LH / s
        box = (int(cx - vw / 2), int(cy - vh / 2), int(cx + vw / 2), int(cy + vh / 2))
        return box

    def map_frame(m, cx, cy, s):
        box = cam(cx, cy, s)
        bg = Image.new("RGB", (box[2] - box[0], box[3] - box[1]), wm.OCEAN)
        sx0, sy0 = max(box[0], 0), max(box[1], 0)
        sx1, sy1 = min(box[2], wm.MW * MK), min(box[3], wm.MH * MK)
        if sx1 > sx0 and sy1 > sy0:
            bg.paste(m.crop((sx0, sy0, sx1, sy1)), (sx0 - box[0], sy0 - box[1]))
        return bg.resize((LW, LH), Image.BILINEAR), box

    def target(f):
        x, y, span = where_xy(f["iso"])
        s = clamp(LW * 0.3 / max(span, 60), 0.45, 1.6) if span else 1.1
        return x + (LW * 0.17) / s, y, s  # страна левее центра — справа место для карточек

    def board(im, d, upto_rank):
        """Табло слева: открытые места."""
        x, y0 = 40, 110
        d.rounded_rectangle((x, y0 - 20, x + 440, y0 + 10 * 84), 22, fill=(12, 14, 26))
        for r in range(10, 0, -1):
            y = y0 + (10 - r) * 84 + 10
            f = next((q for q in revealed if q["rank"] == r), None)
            cur = f is not None and f is (revealed[-1] if revealed else None)
            if cur:
                d.rounded_rectangle((x + 10, y - 6, x + 430, y + 62), 16, fill=(40, 36, 20), outline=ACC, width=3)
            text(d, (x + 30, y + 28), f"#{r}", font(36), fill=ACC if f else (90, 95, 120), anchor="lm")
            if f:
                fl = flag(f["iso"].lower(), 40)
                im.paste(fl, (x + 105, y + 28 - fl.height // 2), fl)
                text(d, (x + 117 + fl.width, y + 28), f["name"], _fit_w(f["name"], 250, 34), anchor="lm")
            else:
                text(d, (x + 105, y + 28), "?", font(36), fill=(70, 74, 100), anchor="lm")

    def lit(isos):
        key = tuple(sorted(isos))
        if key not in lit_maps:
            lit_maps.clear()
            lit_maps[key] = hi_map(set(i for i in isos if i in wm.shapes()))
        return lit_maps[key]

    def card(im, box, fill=(14, 16, 28)):
        x0, y0, x1, y1 = box
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle(box, 30, fill=(*fill, 235), outline=(70, 74, 110, 255), width=2)
        im.paste(sh, (0, 0), sh)

    sc_i = 0
    for fi in range(v.n):
        tt = fi / FPS
        while sc_i < len(scenes) - 1 and tt >= scenes[sc_i]["t1"]:
            sc_i += 1
            s_ = scenes[sc_i]
            if s_["kind"] == "fly" and s_["f"] not in revealed:
                revealed.append(s_["f"])
        sc = scenes[sc_i]
        p = clamp((tt - sc["t0"]) / (sc["t1"] - sc["t0"]))
        lt = tt - sc["t0"]
        kind = sc["kind"]
        f = sc.get("f")
        lit_now = [q["iso"] for q in revealed]
        m = lit(lit_now)
        # камера
        if kind == "intro":
            cx, cy, s = world_c[0] + 300 * MK * math.sin(lt * 0.15), world_c[1], world_c[2] * (1 + 0.05 * lt / 6)
        elif kind == "final" or kind == "guess":
            cx, cy, s = world_c[0], world_c[1], world_c[2] * 0.96
        elif kind == "slam":
            src = target(f) if False else (target(revealed[-1]) if revealed else world_c)
            cx, cy, s = src
        elif kind == "fly":
            a = target(sc["prev"]) if sc.get("prev") else world_c
            b = target(f)
            k = ease_out(clamp(lt / 2.2))
            zoom_out = math.sin(math.pi * k) * 0.5  # подъём над картой в середине перелёта
            cx, cy = a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k
            s = (a[2] + (b[2] - a[2]) * k) * (1 - zoom_out * 0.6)
        else:
            b = target(f)
            cx, cy, s = b[0], b[1], b[2] * (1 + 0.04 * lt)
        im, box = map_frame(m, cx, cy, s)
        d = ImageDraw.Draw(im)
        # булавка для микрогосударств и подсветка выбранной страны
        if f and kind in ("fly", "stat", "trend", "fact") and (kind != "fly" or lt > 2.0):
            x, y, span = where_xy(f["iso"])
            px, py = (x - box[0]) * LW / (box[2] - box[0]), (y - box[1]) * LH / (box[3] - box[1])
            if f["iso"] not in wm.shapes() or span < 40 * MK:  # крошечная страна (Люксембург) — ещё и метка
                r = 26 + 6 * math.sin(tt * 6)
                d.ellipse((px - r, py - r, px + r, py + r), outline=ACC, width=6)
                d.ellipse((px - 9, py - 9, px + 9, py + 9), fill=ACC)
            # подпись страны
            fl = flag(f["iso"].lower(), 64)
            label = f["name"].upper()
            fw = _fit_w(label, 700, 64)
            w = fl.width + 30 + fw.getlength(label) + 60
            lx, ly = int(clamp(px - w / 2, 470, LW - w - 40)), int(clamp(py + 70, 120, LH - 180))
            if kind == "fly":
                ly += int((1 - ease_back(clamp((lt - 2.0) / 0.5))) * 300)
            card(im, (lx, ly, lx + int(w), ly + 100))
            d = ImageDraw.Draw(im)
            im.paste(fl, (lx + 30, ly + 50 - fl.height // 2), fl)
            text(d, (lx + 50 + fl.width, ly + 52), label, fw, anchor="lm")

        if kind not in ("intro",):
            board(im, d, f["rank"] if f else 0)
        cx0, cy0, cx1, cy1 = 1180, 140, LW - 50, 640  # место для карточек справа
        if kind == "stat":
            card(im, (cx0, cy0, cx1, cy1))
            d = ImageDraw.Draw(im)
            k = ease_out(clamp(lt / 1.6))
            text(d, (cx0 + 40, cy0 + 50), f"#{f['rank']} · {topic['sub'].upper()}", font(26), fill=ACC, anchor="lm")
            text(d, (cx0 + 40, cy0 + 150), topic and FMT[topic["fmt"]](f["val"] * k), font(92), anchor="lm")
            text(d, (cx0 + 40, cy0 + 230), f"latest data: {f['year']}", font(26, False), fill=(150, 155, 180), anchor="lm")
            if f["wld"]:
                bars = [(f["name"], f["val"], _color_of(f["iso"])), ("World average", f["wld"], (120, 125, 150))]
                top = max(b[1] for b in bars)
                for j, (nmb, val, col) in enumerate(bars):
                    by = cy0 + 290 + j * 100
                    bw = int((cx1 - cx0 - 80) * clamp((lt - 0.6 - j * 0.3) / 0.8) * val / top)
                    text(d, (cx0 + 40, by), f"{nmb} · {FMT[topic['fmt']](val)}", font(26), fill=(220, 224, 240), anchor="lm")
                    d.rounded_rectangle((cx0 + 40, by + 22, cx0 + 40 + max(8, bw), by + 62), 12, fill=col)
                if lt > 1.8:
                    text(d, (cx1 - 40, cy0 + 50), f"×{_times(f['val'], f['wld'])} world", font(34), fill=ACC, anchor="rm")
        elif kind == "trend" and len(f["trend"]) >= 2:
            card(im, (cx0, cy0, cx1, cy1))
            d = ImageDraw.Draw(im)
            pts = f["trend"]
            ys = [q[1] for q in pts]
            lo, hi = min(ys) * 0.9, max(ys) * 1.05
            gx0, gy0, gx1, gy1 = cx0 + 60, cy0 + 120, cx1 - 60, cy1 - 70
            k = ease_out(clamp(lt / 2.2))
            nshow = max(2, int(len(pts) * k))
            xy = [(gx0 + (gx1 - gx0) * i / (len(pts) - 1), gy1 - (gy1 - gy0) * (pv - lo) / (hi - lo)) for i, (_, pv) in enumerate(pts)]
            d.line(xy[:nshow], fill=ACC, width=7, joint="curve")
            d.ellipse((xy[nshow - 1][0] - 10, xy[nshow - 1][1] - 10, xy[nshow - 1][0] + 10, xy[nshow - 1][1] + 10), fill=ACC)
            text(d, (cx0 + 40, cy0 + 50), f"{pts[0][0]} → {pts[nshow - 1][0]}", font(30), fill=ACC, anchor="lm")
            text(d, (gx0, gy1 + 35), str(pts[0][0]), font(24, False), fill=(150, 155, 180), anchor="lm")
            text(d, (gx1, gy1 + 35), str(pts[-1][0]), font(24, False), fill=(150, 155, 180), anchor="rm")
            text(d, (xy[0][0], xy[0][1] - 30), FMT[topic["fmt"]](pts[0][1]), font(26), anchor="lm")
            if k > 0.95:
                ch = f.get("change", 1)
                text(d, (cx1 - 40, cy0 + 50), (f"×{ch:.1f}" if ch >= 1 else f"{(ch - 1) * 100:.0f}%"), font(46),
                     fill=(46, 204, 113) if ch >= 1 else (255, 92, 120), anchor="rm")
        elif kind == "fact":
            card(im, (cx0, cy0, cx1, cy0 + 330))
            d = ImageDraw.Draw(im)
            yy = cy0 + 70
            if f["pop"]:
                text(d, (cx0 + 40, yy), "POPULATION", font(26), fill=ACC, anchor="lm")
                text(d, (cx0 + 40, yy + 60), FMT["people"](f["pop"]), font(64), anchor="lm")
                yy += 150
            if f["life"]:
                text(d, (cx0 + 40, yy), "LIFE EXPECTANCY", font(26), fill=ACC, anchor="lm")
                text(d, (cx0 + 40, yy + 60), f"{f['life']:.1f} years", font(64), anchor="lm")
        elif kind == "slam":
            im = Image.blend(im, Image.new("RGB", (LW, LH), (6, 7, 14)), 0.75)
            d = ImageDraw.Draw(im)
            k = ease_back(clamp(lt / 0.35))
            fs = max(40, int(330 * (1.6 - 0.6 * k)))
            text(d, (LW // 2 + 200, LH // 2), f"#{f['rank']}", font(min(fs, 420)), fill=ACC if f["rank"] == 1 else (255, 255, 255))
        elif kind == "guess":
            im = Image.blend(im, Image.new("RGB", (LW, LH), (6, 7, 14)), 0.7)
            d = ImageDraw.Draw(im)
            board(im, d, 1)
            text(d, (LW // 2 + 230, LH // 2 - 60), "WHO IS #1?", font(110), fill=ACC)
            text(d, (LW // 2 + 230, LH // 2 + 60), "Guess in the comments 👇".replace(" 👇", ""), font(48, False))
        elif kind == "intro":
            a = 1 - ease_out(clamp((lt - (sc["t1"] - sc["t0"] - 0.7)) / 0.7))
            im = Image.blend(im, Image.new("RGB", (LW, LH), (6, 7, 14)), 0.55 * a)
            d = ImageDraw.Draw(im)
            k = ease_back(clamp(lt / 0.6))
            text(d, (LW // 2, int(380 - (1 - k) * 80)), head, _fit_w(head, LW - 200, 96), fill=mix_color((6, 7, 14), (255, 255, 255), a))
            text(d, (LW // 2, 500), sub, _fit_w(sub, LW - 300, 40), fill=mix_color((6, 7, 14), (200, 205, 225), a))
            if lt > 2.5:
                text(d, (LW // 2, 640), "#1 might surprise you", font(56), fill=mix_color((6, 7, 14), ACC, a))
        elif kind == "final":
            im = Image.blend(im, Image.new("RGB", (LW, LH), (6, 7, 14)), 0.55)
            d = ImageDraw.Draw(im)
            board(im, d, 1)
            text(d, (1180, 380), "Which countdown", font(70))
            text(d, (1180, 470), "should we do next?", font(70))
            text(d, (1180, 560), "Tell us in the comments", font(40, False), fill=(200, 205, 225))
            d.rounded_rectangle((1000, 640, 1360, 720), 40, fill=(255, 0, 51))
            text(d, (1180, 680), "SUBSCRIBE", font(40))
        # прогресс отсчёта
        d.rounded_rectangle((40, LH - 40, LW - 40, LH - 32), 4, fill=(40, 43, 64))
        xe = 40 + int((LW - 80) * clamp(tt / dur))
        d.rounded_rectangle((40, LH - 40, max(48, xe), LH - 32), 4, fill=ACC)
        v.write(im)

    # ---------- звук ----------
    root = KEYS[seed % len(KEYS)]
    music, _ = beat(dur + 1, bpm_for(seed) - 14, root)
    N = int(dur * SR)
    music = music[:N] * 0.55
    fl_ = int(1.2 * SR)
    music[-fl_:] *= np.linspace(1, 0, fl_)[:, None]
    fx = np.zeros((N + SR, 2))
    sub_, crash = impact()
    for sc in scenes:
        if sc["kind"] == "slam":
            place(fx, sub_, sc["t0"], 0.7)
            place(fx, reverb(stereo(crash), 0.3), sc["t0"], 0.45 if sc["f"]["rank"] > 1 else 0.8)
        elif sc["kind"] == "fly":
            place(fx, whoosh(0.9), sc["t0"] + 0.1, 0.35, pan=0.2)
            place(fx, bell(root + 24, 1.2), sc["t0"] + 2.1, 0.25)
        elif sc["kind"] == "stat":
            place(fx, bell(root + 19, 1.0), sc["t0"] + 1.6, 0.25)
        elif sc["kind"] == "guess":
            place(fx, stereo(riser(sc["t1"] - sc["t0"])), sc["t0"], 0.45)
    fx = fx[:N]
    music, fx = mix_voice(music, fx, voice)
    v.finish(audio=master(music + fx))
    top = sorted(revealed, key=lambda q: q["rank"])
    title = f"Top 10 {topic['hook'][0].title()} Countries {where.replace('in the world', 'in the World')} " \
            f"({topic['sub'].replace(' (USD)', '')}) — #1 Will Surprise You"
    desc = (f"The top 10 {topic['hook'][0].lower()} countries {where}, counted down from #10 to #1 — "
            f"with each country's numbers, how it changed since 2000, and how it compares to the world.\n\n"
            + "\n".join(f"#{q['rank']} {q['name']} — {q['fmt']}" for q in top)
            + f"\n\nSource: World Bank Open Data ({topic['sub']}, latest available year).\n\n"
              "Which countdown should we do next? Comment below 👇\n#data #countries #top10 #worldbank #statistics")
    g = next((q for q in scenes if q["kind"] == "guess"), scenes[0])
    return {"path": out_path, "title": title[:100], "description": desc, "dur": dur,
            "thumb_t": (g["t0"] + g["t1"]) / 2,
            "tags": ["top 10", "countries", "data", "statistics", "world bank"] + topic["tags"].split()}


def _color_of(iso):
    from race import _color
    return _color(iso)


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    tid, grp = (a + ["rich", "world"])[:2]
    os.makedirs("preview", exist_ok=True)
    res = render(tid, grp, out_path=f"preview/countdown_{tid}_{grp}.mp4", sample="--sample" in sys.argv)
    print(res["title"], "\n", res["description"], flush=True)
