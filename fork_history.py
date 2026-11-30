# -*- coding: utf-8 -*-
"""拉取 GitHub 仓库的全部 fork，按 fork 创建日期聚合成累计曲线，生成 fork-history.svg。

样式对齐 star-history.com：800x533.333、xkcd 手绘字体 + 抖动滤镜、白底、
红色累计曲线、左上角仓库图例、年份 X 轴。
由每日打卡 workflow 自动运行；生成的 SVG 会被第 4 步的 git add -A 一起提交。
"""
import datetime
import math
import os

import requests

REPO = os.environ.get("GITHUB_REPOSITORY") or "zimo0o0omiz/suying666-clock-in"
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE_DIR, "fork-history.svg")
FONT_PATH = os.path.join(BASE_DIR, "xkcd-font.data")
API = "https://api.github.com"
MAX_PAGES = 100  # 最多 1 万个 fork，足够

LINE_COLOR = "#dd4528"
X_FILTER = (
    '<filter id="xkcdify" width="100%" height="100%" x="-5" y="-5" '
    'filterUnits="userSpaceOnUse">'
    '<feTurbulence baseFrequency=".05" result="noise" type="fractalNoise"/>'
    '<feDisplacementMap in="SourceGraphic" in2="noise" scale="5" '
    'xChannelSelector="R" yChannelSelector="G"/></filter>'
)


def _headers():
    h = {"Accept": "application/vnd.github+json", "User-Agent": "fork-history-svg"}
    if TOKEN:
        h["Authorization"] = "Bearer " + TOKEN
    return h


def _get(url, params=None):
    r = requests.get(url, params=params, headers=_headers(), timeout=30)
    r.raise_for_status()
    return r.json()


def fetch_forks(repo):
    """分页拉取全部 fork。"""
    forks = []
    page = 1
    while page <= MAX_PAGES:
        batch = _get(
            "{}/repos/{}/forks".format(API, repo),
            {"per_page": 100, "page": page, "sort": "newest"},
        )
        if not isinstance(batch, list) or not batch:
            break
        forks.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return forks


def daily_series(forks):
    """按 UTC 日期聚合 fork 的 created_at，返回累计曲线的关键点 [(date, total)]。

    只在累计数发生变化时记录，末尾补最后一个日期；线性连接后与逐日点等价。
    """
    counts = {}
    for f in forks:
        ts = f.get("created_at")
        if not ts:
            continue
        d = datetime.datetime.strptime(ts[:10], "%Y-%m-%d").date()
        counts[d] = counts.get(d, 0) + 1
    if not counts:
        return []
    start = min(counts)
    end = max(max(counts), datetime.date.today())
    series, total, cur = [], 0, start
    one_day = datetime.timedelta(days=1)
    while cur <= end:
        new_total = total + counts.get(cur, 0)
        if new_total != total or cur == start:
            series.append((cur, new_total))
        total = new_total
        cur += one_day
    if series[-1][0] != end:
        series.append((end, total))
    return series


def _axis_ticks(max_value, target=5):
    """返回 (刻度上限, 刻度列表)，把 Y 轴整理成 5 段左右的整齐刻度。"""
    if max_value <= 0:
        return 1, [0, 1]
    raw = max_value / float(target)
    mag = 10 ** int(math.floor(math.log10(raw)))
    step = mag * 10
    for m in (1, 2, 5, 10):
        if m * mag >= raw:
            step = m * mag
            break
    top = int(math.ceil(max_value / float(step)) * step)
    return top, list(range(0, top + 1, int(step)))


def _font_css():
    if not os.path.exists(FONT_PATH):
        return ""
    return "<style>%s</style>" % open(FONT_PATH, encoding="utf-8").read().strip()


def render_svg(series, repo):
    W, H = 800.0, 533.333
    left, top, pw, ph = 70.0, 60.0, 700.0, 423.333
    bottom = top + ph  # 483.333

    font_css = _font_css()
    head = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="533.333" '
        'style="stroke-width:3;font-family:xkcd;background:#fff">'
        "<defs>{} {}</defs>"
        '<rect width="800" height="533.333" fill="#fff"/>'
    ).format(font_css, X_FILTER)

    title = (
        '<text x="50%" y="30" style="font-size:20px;font-weight:700;fill:#000" '
        'text-anchor="middle">Fork History</text>'
        '<text x="50%" y="523.333" style="font-size:17px;fill:#000" '
        'text-anchor="middle">Date</text>'
        '<text x="-217" y="24" dy=".75em" style="font-size:17px;fill:#000" '
        'text-anchor="end" transform="rotate(-90)">Forks</text>'
    )

    if not series:
        return (
            head
            + '<text x="50%" y="280" style="font-size:17px;fill:#666" '
              'text-anchor="middle">No forks yet</text>'
            + title
            + "</svg>"
        )

    start, end = series[0][0], series[-1][0]
    # X 轴起点对齐到整年（曲线前一段补 0），年份刻度间距更均匀
    axis_start = datetime.date(start.year, 1, 1)
    if axis_start > start:
        axis_start = start
    span = max(1, (end - axis_start).days)

    def x_at(d):
        return (d - axis_start).days / float(span) * pw

    points = list(series)
    if axis_start < start:
        points.insert(0, (axis_start, 0))

    values = [v for _, v in points]
    y_top, y_ticks = _axis_ticks(values[-1])

    def y_at(v):
        return ph - (v / float(y_top)) * ph

    # X 轴：每年 1 月 1 日一个刻度，首尾标签向内对齐，标签间距不足时跳过
    x_ticks = []
    last_x = None
    for year in range(axis_start.year, end.year + 1):
        d = max(datetime.date(year, 1, 1), axis_start)
        x = x_at(d)
        if last_x is not None and x - last_x < 45:
            continue
        anchor = "middle"
        if x < 20:
            anchor = "start"
            x += 4  # 避免压住 Y 轴线
        elif x > pw - 20:
            anchor = "end"
        x_ticks.append(
            '<text y="6" fill="currentColor" class="tick" dy=".71em" '
            'style="font-family:xkcd;font-size:16px;fill:#000" '
            'text-anchor="{}" transform="translate({:.3f} {:.3f})">{}</text>'
            .format(anchor, x, ph, year))
        last_x = x

    y_tick_svg = []
    for v in y_ticks:
        y = y_at(v)
        y_tick_svg.append(
            '<g class="tick"><path stroke="currentColor" d="M0 {:.3f}h-1"/>'
            '<text x="-7" fill="currentColor" dy=".32em" '
            'style="font-family:xkcd;font-size:16px;fill:#000" '
            'transform="translate(0 {:.3f})">{}</text></g>'.format(y, y, v))

    if len(points) == 1:
        line_svg = (
            '<circle cx="{:.3f}" cy="{:.3f}" r="3" fill="{}" '
            'filter="url(#xkcdify)"/>'.format(x_at(points[0][0]), y_at(points[0][1]),
                                              LINE_COLOR))
    else:
        d_line = "M " + " L ".join(
            "{:.3f} {:.3f}".format(x_at(d), y_at(v)) for d, v in points)
        line_svg = (
            '<path fill="none" stroke="{}" d="{}" class="xkcd-chart-xyline" '
            'filter="url(#xkcdify)"/>'.format(LINE_COLOR, d_line))

    legend_w = 30 + len(repo) * 7.0
    legend = (
        '<rect width="{:.3f}" height="32" fill-opacity=".85" stroke="#000" '
        'stroke-width="2" filter="url(#xkcdify)" rx="5" ry="5" '
        'style="fill:#fff" transform="translate(8 5)"/>'
        '<g transform="translate(8 5)">'
        '<rect width="8" height="8" x="7" y="12" filter="url(#xkcdify)" '
        'rx="2" ry="2" style="fill:{}"/>'
        '<text x="21" y="20" style="font-size:15px;fill:#000">{}</text></g>'
    ).format(legend_w, LINE_COLOR, repo)

    return (
        head
        + '<g pointer-events="all" transform="translate(70 60)">'
        '<g fill="none" class="xaxis" font-family="sans-serif" font-size="10" '
        'text-anchor="middle">'
        '<path stroke="currentColor" d="M.5.5h700" class="domain" '
        'filter="url(#xkcdify)" style="stroke:#000" '
        'transform="translate(0 423.333)"/>'
        + "".join(x_ticks)
        + "</g>"
        '<g fill="none" class="yaxis" font-family="sans-serif" font-size="10" '
        'text-anchor="end">'
        '<path stroke="currentColor" d="M-1 423.833H.5V.5H-1" class="domain" '
        'filter="url(#xkcdify)" style="stroke:#000"/>'
        + "".join(y_tick_svg)
        + "</g>"
        + line_svg
        + legend
        + "</g>"
        + title
        + "</svg>"
    )


def main():
    forks = fetch_forks(REPO)
    series = daily_series(forks)
    svg = render_svg(series, REPO)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(svg)
    print("fork-history.svg 已生成：{} 个 fork，{} 个关键点 -> {}".format(
        len(forks), len(series), OUT))


if __name__ == "__main__":
    main()
