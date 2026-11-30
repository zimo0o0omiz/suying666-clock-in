# -*- coding: utf-8 -*-
"""极验 v3（slide.7.9.3）纯协议求解模块。

对外接口：
    solve(session, gt, challenge, login_t) -> (new_challenge, validate)
其中 session 需已通过站点的 ge_ua 安全验证（保持登录页的 cookie）。
"""
import io
import json
import os
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import execjs
import numpy as np
from PIL import Image

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
JS_DIR = os.path.join(BASE_DIR, "geetest_js")
TPL_PATH = os.path.join(BASE_DIR, "templates.jsonl")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0")
CH = '"Chromium";v="158", "Not.A/Brand";v="24", "Microsoft Edge";v="158"'
GT_HEADERS = {
    "User-Agent": UA, "Accept": "*/*", "Sec-Fetch-Site": "cross-site",
    "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "script",
    "Sec-Fetch-Storage-Access": "active", "Referer": "https://suying98.xyz/",
    "Accept-Encoding": "gzip, deflate", "Accept-Language": "zh-CN",
    "sec-ch-ua": CH, "sec-ch-ua-mobile": "?0", "sec-ch-ua-platform": '"Windows"',
}

_JS_CACHE = {}


def load_js(name):
    if name in _JS_CACHE:
        return _JS_CACHE[name]
    raw = open(os.path.join(JS_DIR, name), "rb").read()
    for enc in ("utf-8", "gbk"):
        try:
            js = execjs.compile(raw.decode(enc))
            _JS_CACHE[name] = js
            return js
        except UnicodeDecodeError:
            continue
    raise RuntimeError("cannot decode " + name)


def gt_get(s, url, params):
    p = dict(params)
    p["callback"] = "geetest_%d" % (int(time.time() * 1000) + random.randint(0, 99))
    r = s.get(url, params=p, headers=GT_HEADERS, timeout=30)
    m = re.search(r"geetest_\d+\((.*)\)", r.text, re.S)
    return json.loads(m.group(1)) if m else {"raw": r.text[:300]}


# ---------- 图片还原（52 块置换） ----------
def _build_ut():
    seq = [int(x) for x in "6_11_7_10_4_12_3_1_0_5_2_9_8".split("_")]
    out = []
    for r in range(52):
        t = seq[(r % 26) // 2] * 2 + r % 2
        if (r // 2) % 2 == 0:
            t += -1 if r % 2 else 1
        if r < 26:
            t += 26
        out.append(t)
    return out


_UT = _build_ut()


def restore_image(img):
    w, h = img.size
    half = h // 2
    out = Image.new("RGB", (260, h))
    for idx, u in enumerate(_UT):
        c = u % 26 * 12 + 1
        y = half if u > 25 else 0
        out.paste(img.crop((c, y, c + 10, y + half)), (idx % 26 * 10, half if idx > 25 else 0))
    return out


def _col_segment(mask):
    best = (0, 0, 0)
    start = None
    for i, v in enumerate(mask):
        if v and start is None:
            start = i
        if (not v) and start is not None:
            if i - start > best[0]:
                best = (i - start, start, i)
            start = None
    if start is not None and len(mask) - start > best[0]:
        best = (len(mask) - start, start, len(mask))
    return best


def _dark_gap(img):
    g = np.asarray(img.convert("L")).astype(np.uint8)
    med = cv2.medianBlur(g, 31).astype(int)
    dark = med - g.astype(int)
    for thr in (40, 30, 22, 15):
        mask = (dark > thr).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        best_area, best = 0, None
        for i in range(1, n):
            x, y, w_, h_, area = stats[i]
            if 200 < area < 2600 and 25 <= h_ <= 75 and 25 <= w_ <= 75:
                if area > best_area:
                    best_area, best = area, int(x)
        if best is not None:
            return best
    return None


def identify_gap(fullbg_bytes, bg_bytes, slice_bytes):
    full_img = restore_image(Image.open(io.BytesIO(fullbg_bytes)).convert("RGB"))
    bg_img = restore_image(Image.open(io.BytesIO(bg_bytes)).convert("RGB"))
    ss = Image.open(io.BytesIO(slice_bytes)).convert("RGBA")
    sw, sh = ss.size
    fn = np.asarray(full_img).astype(int)
    bn = np.asarray(bg_img).astype(int)
    diff = np.abs(fn - bn).sum(axis=2)
    gap = None
    for thr in (80, 60, 45, 30):
        mask = (diff > thr).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        best = None
        for i in range(1, n):
            x, y, w_, h_, area = stats[i]
            if area > 300 and abs(w_ - sw) <= 8 and abs(h_ - sh) <= 8:
                if best is None or area > best[0]:
                    best = (area, int(x))
        if best is not None:
            gap = best[1]
            break
    diff_x = gap
    slice_x, score = None, 0.0
    try:
        full_cv = cv2.cvtColor(np.asarray(full_img), cv2.COLOR_RGB2BGR)
        sl_cv = cv2.cvtColor(np.asarray(ss.convert("RGB")), cv2.COLOR_RGB2BGR)
        a = np.asarray(ss)[:, :, 3]
        _, mx, _, loc = cv2.minMaxLoc(cv2.matchTemplate(full_cv, sl_cv, cv2.TM_CCOEFF_NORMED, mask=a))
        slice_x, score = int(loc[0]), float(mx)
    except Exception:
        pass
    dg = _dark_gap(bg_img)
    if score >= 0.45 and slice_x is not None:
        gap = slice_x
    elif dg is not None and diff_x is not None and abs(dg - diff_x) <= 25:
        gap = dg
    elif diff_x is not None:
        gap = diff_x
    elif dg is not None:
        gap = dg
    else:
        gap = slice_x if slice_x is not None else 0
    return gap, sw, sh


# ---------- 真实轨迹模板 ----------
_TPL = None


def _templates():
    global _TPL
    if _TPL is None:
        _TPL = []
        if os.path.exists(TPL_PATH):
            for line in open(TPL_PATH, encoding="utf-8"):
                line = line.strip()
                if line:
                    _TPL.append(json.loads(line))
    return _TPL


def make_track(distance):
    tpls = _templates()
    if not tpls:
        raise RuntimeError("templates.jsonl missing")
    best = min(tpls, key=lambda r: abs(r["distance"] - distance))
    track = [[int(p[0]), int(p[1]), int(p[2])] for p in best["track"]]
    if len(track) > 1:
        first = track[1][0]
        eff = track[-1][0] - first
        if eff > 0:
            scale = distance / float(eff)
            track = [[int(round(x * scale)), y, t] for x, y, t in track]
    if not (track and track[0][0] < 0):
        track = [[-32, -26, 0]] + track
    return track


def bb_el(t, c, s):
    if not c or not s:
        return t
    o = t
    n = len(t)
    s0, a, _ = c[0], c[2], c[4]
    i = 0
    while i < len(s):
        r = s[i:i + 2]
        i += 2
        if len(r) < 2:
            break
        cv = int(r, 16)
        pos = (s0 * cv * cv + a * cv + _) % n
        o = o[:pos] + chr(cv) + o[pos:]
    return o


def _key16():
    def seg():
        return hex(int((1 + random.random()) * 65536))[3:]
    k = seg() + seg() + seg() + seg()
    while len(k) != 16:
        k = seg() + seg() + seg() + seg()
    return k


def solve(s, gt, ch, login_t, log=None):
    """完成极验流程，返回 (new_challenge, validate)。失败抛异常或返回 (None, None)。"""
    log = log or (lambda *a: None)
    u_js = load_js("u_params.js")
    enc_js = load_js("encrypt.js")
    a_js = load_js("slide_a.js")

    d1 = gt_get(s, "https://api.geetest.com/gettype.php", {"gt": gt})
    cfg = d1.get("data", {})
    key1 = _key16()
    ehwd = {
        "gt": gt, "challenge": ch, "offline": False, "product": "embed",
        "width": "100%", "api_server": "api.geevisit.com", "https": True,
        "protocol": "https://", "type": "fullpage",
        "fullpage": cfg.get("fullpage"), "click": cfg.get("click"),
        "slide": cfg.get("slide"), "geetest": cfg.get("geetest"),
        "static_servers": cfg.get("static_servers"),
        "aspect_radio": cfg.get("aspect_radio"),
        "cc": 4, "ww": True, "i": "0!!0",
    }
    w1 = enc_js.call("_encrypt", ehwd, key1) + a_js.call("get_a", key1)
    d2 = gt_get(s, "https://api.geetest.com/get.php",
                {"gt": gt, "challenge": ch, "lang": "zh-cn", "pt": "0", "client_type": "web", "w": w1})
    d3 = gt_get(s, "https://api.geevisit.com/ajax.php",
                {"gt": gt, "challenge": ch, "lang": "zh-cn", "pt": "0", "client_type": "web", "w": ""})
    if d2.get("status") != "success":
        log("get.php failed:", d2)
        return None, None
    d4 = gt_get(s, "https://api.geevisit.com/get.php", {
        "is_next": "true", "type": "slide3", "gt": gt, "challenge": ch + "dh",
        "lang": "zh-cn", "https": "false", "protocol": "https://", "offline": "0",
        "product": "embed", "api_server": "api.geevisit.com", "isPC": "true",
        "autoReset": "true", "width": "100%"})
    if not d4.get("challenge"):
        log("is_next failed:", d4)
        return None, None
    new_ch = d4["challenge"]
    sv = d4["s"]
    img_base = "https://static.geetest.com/"
    with ThreadPoolExecutor(3) as ex:
        f_full = ex.submit(s.get, img_base + d4["fullbg"], headers=GT_HEADERS, timeout=30)
        f_bg = ex.submit(s.get, img_base + d4["bg"], headers=GT_HEADERS, timeout=30)
        f_sl = ex.submit(s.get, img_base + d4["slice"], headers=GT_HEADERS, timeout=30)
        fullbg = f_full.result().content
        bgimg = f_bg.result().content
        sl = f_sl.result().content
    gap, sw, sh = identify_gap(fullbg, bgimg, sl)
    log("gap", gap)
    track = make_track(gap)
    passtime = track[-1][2]
    userresponse = u_js.call("getUserResponse", gap, new_ch)
    aa = bb_el(u_js.call("mouse_encrypt", track), d4.get("c") or d2.get("data", {}).get("c"), sv)
    aes_key = _key16()
    a0 = int(login_t * 1000)
    now = int(time.time() * 1000)
    tm_obj = {
        "a": a0, "b": a0 + 295, "c": a0 + 295, "d": 0, "e": 0, "f": a0 + 22,
        "g": a0 + 22, "h": a0 + 22, "i": a0 + 22, "j": a0 + 22, "k": 0, "l": a0 + 23,
        "m": a0 + 292, "n": a0 + 296, "o": a0 + 298, "p": a0 + 954, "q": a0 + 954,
        "r": a0 + 955, "s": now - 2000, "t": now - 2000, "u": now - 2000,
    }
    u_obj = {
        "lang": "zh-cn", "userresponse": userresponse, "passtime": passtime,
        "imgload": random.randint(64, 115), "aa": aa,
        "ep": {"v": "7.9.3", "$_BIT": False, "me": True, "tm": tm_obj, "td": -1},
        "rp": u_js.call("lmWn", gt + new_ch[0:32] + str(passtime)),
        "h9s9": "1816378497",
    }
    w = enc_js.call("_encrypt", u_obj, aes_key) + a_js.call("get_a", aes_key)
    d5 = gt_get(s, "https://api.geevisit.com/ajax.php", {
        "gt": gt, "challenge": new_ch, "lang": "zh-cn", "$_BCm": "0",
        "client_type": "web", "w": w})
    log("final:", d5)
    if isinstance(d5, dict) and d5.get("success") == 1:
        return new_ch, d5.get("validate")
    return None, None
