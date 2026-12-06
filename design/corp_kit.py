"""Presentation kit in investment-banking pitchbook style: writes a web slide deck and a design canvas
(tear sheet + dashboard) from a plain spec.

deck(root, title, slides, foot, sections)   -> root/project/{deck.json, deck.css, slides/*.html}
canvas(root, title, onepager, dashboard)    -> root/project/{canvas.json, Main.dc.html, Dashboard.dc.html}
All figures come from the caller's spec; nothing here invents numbers. The kit only formats them
(negatives shown in parentheses in tables and bar labels, numeric columns right-aligned).
"""
import json
import re
import shutil
from datetime import UTC, datetime
from html import escape as e
from pathlib import Path

KIT = Path(__file__).parent
NAVY, BLUE, STEEL, LIGHT, PALE, RULE, BODY, MUTED = "#0A2540", "#1F5AA6", "#7F9CC2", "#A9C1E0", "#EEF2F7", "#D0D7E1", "#1F2A37", "#5E6878"
TINT, ZEBRA = "#E4ECF6", "#F5F7FA"
HL, NC = ' class="hl"', ' class="n"'
FONT_HREF = "https://fonts.googleapis.com/css2?family=Arimo:wght@400;700&display=swap"
DISCLAIMER = "For discussion purposes only"
CONF = "Strictly private and confidential"
NOTICE = (
    "These materials are an independent analysis prepared from the sources cited on each page. They were not prepared "
    "by or on behalf of any bank, adviser or company named in them, and no company named in them has reviewed them.",
    "Forecasts, scenarios and other forward-looking figures are illustrative analyst assumptions, not company guidance "
    "or agreed transaction terms. Actual results may differ materially.",
    "Nothing here is an offer, solicitation or recommendation to buy or sell any security, or investment, legal, tax "
    "or accounting advice.",
    "No representation or warranty is given as to accuracy or completeness. Figures may not sum because of rounding.",
)

_NEG = re.compile(r"^[−-]\s?((?:US\$|HK\$|SAR |Rs |RMB |₹|\$|€|£)?[\d,]*\.?\d+(?:\s?(?:%|x|bp|pp|cr|mn|bn|m|₹|vol pts))?)$")


def neg(s):
    """Banking convention: a bare negative figure is shown in parentheses."""
    s = str(s)
    m = _NEG.match(s.strip())
    return f"({m.group(1)})" if m else s


def _num(c):
    s = str(c).strip()
    return bool(s) and (s[0].isdigit() or s[0] in "-−+(.$₹~€£" or s.startswith(("USD", "US$", "Rs", "INR", "RMB", "HK", "SAR", "n/a", "n.m."))) and len(s) < 18


_BLANK = {"", "–", "—", "-", "n/a", "n.a.", "n.m.", "nm", "not elapsed", "pending"}


def _numcols(rows, ncol):
    """A column is numeric when at least half of its non-blank cells are figures."""
    out = []
    for i in range(ncol):
        cells = [str(r[i]).strip() for r in rows if i < len(r) and str(r[i]).strip().lower() not in _BLANK]
        out.append(i > 0 and bool(cells) and sum(_num(c) for c in cells) * 2 >= len(cells))
    return out


# ---------------------------------------------------------------- deck
def _foot(foot, prefix="Source: "):
    return f'<div class="foot"><p class="src">{prefix}{e(foot)}</p><p class="conf">Confidential</p><p class="pg"></p></div>'


def _hdr(label, sections, current):
    boxes = "".join(f'<p class="tk{" on" if i == current else ""}">{i + 1}</p>' for i in range(len(sections)))
    name = e(sections[current][0]) if current is not None else ""
    return (f'<div class="hdr"><p class="hlab">{e(label)}</p>'
            f'<div class="tracker">{boxes}<p class="tname">{name}</p></div></div>\n')


def _head(s):
    sub = f'<p class="subhead">{e(s["eyebrow"])}</p>\n' if s.get("eyebrow") else ""
    return f'<h2>{e(s["title"])}</h2>\n{sub}'


def _points(items, cls="points"):
    return f'<ul class="{cls}">' + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul>\n" if items else ""


def _cards(cards, start=0):
    style = f' style="grid-template-columns:repeat({len(cards)},1fr)"'
    return f'<div class="cards"{style}>' + "".join(
        f'<div class="card rise" style="--i:{start + i}"><p class="label">{e(a)}</p><p class="num">{e(b)}</p><p class="sub">{e(c)}</p></div>'
        for i, (a, b, c) in enumerate(cards)) + "</div>\n"


def _table(header, rows, cls="t24", widths=None, hl=None, on_dark=False):
    ws = widths or [round(100 / len(header))] * len(header)
    nc = _numcols(rows, len(header))
    hls = set(hl if isinstance(hl, (list, tuple)) else [hl]) if hl is not None else set()
    h = "<tr>" + "".join(f'<th class="{"n" if nc[i] else ""}" style="width:{w}%">{e(c)}</th>'
                         for i, (c, w) in enumerate(zip(header, ws, strict=False))) + "</tr>"
    body = "".join(f'<tr{HL if i in hls else ""}>'
                   + "".join(f'<td class="{"n" if j < len(nc) and nc[j] else ""}">{e(neg(c))}</td>' for j, c in enumerate(r)) + "</tr>"
                   for i, r in enumerate(rows))
    return f'<table class="{cls}">\n{h}\n{body}\n</table>\n'


def _bars(rows, kind="hbars"):
    """rows: (label, value, display, colour in navy|blue|amber). Widths scale to the largest |value|; labels sit at the bar end."""
    top = max(abs(r[1]) for r in rows) or 1
    cls = "hbars" if kind == "hbars" else "hbars tight"
    return f'<div class="{cls}">' + "".join(
        f'<div class="hrow rise" style="--i:{i}"><p class="hl-label">{e(lab)}</p><div class="track">'
        f'<div class="bar {c}" style="width:{abs(v) / top * 80:.1f}%"></div><p class="bv">{e(neg(d))}</p></div></div>'
        for i, (lab, v, d, c) in enumerate(rows)) + "</div>\n"


# ---------------------------------------------------------------- density
# Slides are 1920x1080. A light slide's content runs from y=150 to the footer rule; the kit sizes tables, bars,
# cards and bullets at the largest of four steps whose estimated height still fits, so short content no longer
# leaves the lower half empty. The step sizes mirror corp_deck.css (section.f1-f3); the estimates are conservative,
# and the rendered slides are checked for overflow before publishing.
BUDGET = 790  # px from the top padding to just above the footer
_TBL = [(24, 10, 12), (26, 13, 14), (28, 16, 16), (30, 19, 18)]  # font, cell padding, header padding
_BAR = [(44, 18, 26), (50, 22, 27), (56, 26, 28), (62, 30, 30)]  # row height, gap, font
_CARD = [(28, 54, 24), (32, 58, 25), (36, 62, 26), (40, 66, 27)]  # padding, figure, label/sub font
_PTS = [(30, 26), (31, 27), (32, 28), (33, 29)]  # bullet font, small bullet font
_STAT = [(22, 54, 24), (26, 58, 25), (30, 62, 26), (34, 66, 27)]  # padding, figure, sub font


def _lines(text, font, width, em=0.52):
    return max(1, -(-int(len(str(text)) * font * em) // max(int(width), 1)))


def _h_table(header, rows, width, widths, k):
    fs, pad, hpad = _TBL[k]
    ws = [w / 100 * width for w in (widths or [100 / len(header)] * len(header))]
    hh = max(_lines(c, fs, w - 2 * pad, 0.58) for c, w in zip(header, ws, strict=False)) * fs * 1.15 + 2 * hpad
    body = sum(max(_lines(c, fs, w - 2 * pad) for c, w in zip(r, ws, strict=False)) * fs * 1.15 + 2 * pad + 1 for r in rows)
    return hh + body


def _h_points(items, width, k, small=False):
    fs = _PTS[k][1 if small else 0]
    return sum(_lines(i, fs, width - 40) * fs * 1.4 + 14 for i in items or [])


def _h_cards(cards, k):
    pad, num, fs = _CARD[k]
    w = 1664 / max(len(cards), 1) - 2 * pad
    if any(len(str(b)) * num * 0.5 > w for _, b, _ in cards):  # a key figure must stay on one line
        return 10_000
    return 7 + max(2 * pad + _lines(a, fs, w, 0.66) * fs * 1.25 + 16 + num * 1.1 + _lines(c, fs, w) * fs * 1.3 for a, _, c in cards)


def _h_bars(rows, k):
    row, gap, fs = _BAR[k]
    return sum(max(row, _lines(r[0], fs, 460) * fs * 1.2) for r in rows) + gap * (len(rows) - 1)


def _h_stats(stats, width, k):
    pad, num, fs = _STAT[k]
    return 6 + sum(2 * pad + num * 1.1 + 4 + _lines(a, fs, width) * fs * 1.3 + 1 for a, _ in stats)


def _fit(s):
    """Largest density step (0-3) whose estimated content height fits the slide; raw and hero slides keep step 0."""
    t = s["type"]
    if t in ("raw", "hero", "cover"):
        return 0
    room = BUDGET - (_lines(s["title"], 48, 1664, 0.55) * 55 + 21) - (56 if s.get("eyebrow") else 0) - 32
    gap = 32
    for k in (3, 2, 1, 0):
        if t == "kpi":
            pts = s.get("points")
            need = _h_cards(s["cards"], k) + (gap + _h_points(pts, 1664, k) if pts else 0)
        elif t == "table":
            pts = s.get("points")
            need = _h_table(s["header"], s["rows"], 1664, s.get("widths"), k) + (gap + _h_points(pts, 1664, k, True) if pts else 0)
        elif t == "bars":
            need = _h_bars(s["rows"], k) + (gap + _h_cards(s["cards"], k) if s.get("cards") else 0)
            need += gap + _lines(s["note"], 24, 1664, 0.5) * 24 * 1.4 if s.get("note") else 0
        elif t == "split":
            left = _h_table(s["header"], s["rows"], 1080, s.get("widths"), k)
            right = _h_stats(s["side_cards"], 520, k) if s.get("side_cards") else _h_points(s.get("points"), 520, k, True)
            need = max(left, right)
        elif t == "recs":
            fs = _PTS[k][0] - 2
            need = max(62 + 40 + sum(_lines(i, fs, 760 - 90) * fs * 1.4 + 14 for i in items) for _, items in s["boxes"])
        elif t == "points":
            need = _h_points(s["points"], 1664, k)
        else:
            return 0
        if need <= room:
            return k
    return 0


def _slide_html(s, foot, label, sections, current):
    t, sid = s["type"], s["id"]
    if t == "cover":
        inner = (f'<div class="topbar" aria-hidden="true"></div>\n<p class="conf-top">{CONF}</p>\n'
                 f'<p class="kicker">{e(s["eyebrow"])}</p>\n<h1>{"<br>".join(e(x) for x in s["title"])}</h1>\n'
                 f'<p class="lede">{e(s["lede"])}</p>\n<p class="cdate">{datetime.now(UTC):%B %Y}</p>\n'
                 f'<div class="coverband"><p class="cb-l">Discussion materials · {e(s["tag"])}</p><p class="cb-r">{DISCLAIMER}</p></div>\n')
        return f'<section id="{sid}" class="cover">\n{inner}</section>\n'
    body = _hdr(label, sections, current) + (_head(s) if t != "raw" else "")
    if t == "kpi":
        body += _cards(s["cards"]) + _points(s.get("points"))
    elif t == "table":
        body += _table(s["header"], s["rows"], s.get("cls", "t24"), s.get("widths"), s.get("hl")) + _points(s.get("points"), "points small")
    elif t == "bars":
        body += _bars(s["rows"], s.get("kind", "hbars"))
        if s.get("cards"):
            body += _cards(s["cards"], len(s["rows"]))
        if s.get("note"):
            body += f'<p class="note">Note: {e(s["note"])}</p>\n'
    elif t == "split":  # left: table, right: points or key figures
        right = _points(s.get("points"), "points small") if s.get("points") else ""
        if s.get("side_cards"):
            right = '<div class="col-r stats">' + "".join(
                f'<div class="stat"><p class="num">{e(b)}</p><p class="sub">{e(a)}</p></div>' for a, b in s["side_cards"]) + "</div>"
        body += (f'<div class="split"><div class="col-l">{_table(s["header"], s["rows"], s.get("cls", "t24"), s.get("widths"), s.get("hl"))}</div>'
                 f'<div class="col-r">{right}</div></div>\n')
    elif t == "hero":
        body += (f'<div class="split even"><div class="col-l big"><p class="hero">{e(s["hero"])}</p><p class="sub">{e(s["sub"])}</p></div>'
                 f'<div class="col-r">{_table(s["header"], s["rows"], "t24", s.get("widths"))}</div></div>\n')
    elif t == "recs":
        body += '<div class="split even">' + "".join(
            f'<div class="rec"><h3>{e(h)}</h3><ul>' + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul></div>"
            for h, items in s["boxes"]) + "</div>\n"
    elif t == "points":
        body += _points(s["points"], "points")
    elif t == "raw":  # caller-built body (already has its h2); the kit adds header, footer and notes
        body = _hdr(label, sections, current) + s["body"] + "\n"
    notes = f'\n<aside>{e(s["notes"])}</aside>' if s.get("notes") else ""
    k = _fit(s)
    return f'<section id="{sid}" class="light{f" f{k}" if k else ""}">\n{body}{_foot(foot)}{notes}\n</section>\n'


def _contents(label, sections, starts):
    rows = "".join(f'<div class="toc-row rise" style="--i:{i}"><p class="toc-n">{i + 1}</p><p class="toc-t">{e(d)}</p><p class="toc-p">{starts[i]}</p></div>'
                   for i, (d, _) in enumerate(sections))
    return (f'<section id="contents" class="light">\n{_hdr(label, sections, None)}<h2>Table of contents</h2>\n'
            f'<div class="toc">{rows}</div>\n{_foot(DISCLAIMER, "")}\n</section>\n')


def _notice(label, sections):
    paras = "".join(f"<p>{e(t)}</p>" for t in NOTICE)
    return (f'<section id="notice" class="light">\n{_hdr(label, sections, None)}<h2>Important notice</h2>\n'
            f'<div class="notice">{paras}</div>\n{_foot(DISCLAIMER, "")}\n</section>\n')


def deck(root, title, slides, foot, sections):
    p = Path(root) / "project"
    (p / "slides").mkdir(parents=True, exist_ok=True)
    for old in (p / "slides").glob("*.html"):
        old.unlink()
    shutil.copy(KIT / "corp_deck.css", p / "deck.css")
    label = title.split(" - ")[0]
    ids = [s["id"] for s in slides]
    starts = {st: ids.index(st) for _, st in sections}
    order = [ids[0], "contents"] + ids[1:] + ["notice"]
    page = {sid: order.index(sid) + 1 for sid in ids}
    sec_of = {}
    for k, (_, st) in enumerate(sections):
        for sid in ids[starts[st]:]:
            sec_of[sid] = k
    for s in slides:
        (p / "slides" / f'{s["id"]}.html').write_text(_slide_html(s, foot, label, sections, sec_of.get(s["id"])), encoding="utf-8")
    first_body = [st if st != ids[0] else (ids[1] if len(ids) > 1 else st) for _, st in sections]
    (p / "slides" / "contents.html").write_text(_contents(label, sections, [page[x] for x in first_body]), encoding="utf-8")
    (p / "slides" / "notice.html").write_text(_notice(label, sections), encoding="utf-8")
    secs = {f"s{i + 1}": {"description": d_, "start": st} for i, (d_, st) in enumerate(sections)}
    d = {"v": 5, "createdOnFiles": {"v": 1, "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}, "lists": "css",
         "format": {"v": 1, "shared": ["project/deck.css"]}, "title": title, "order": order, "cover": order[0],
         "sections": secs, "faces": {"arimo": {"family": "Arimo", "href": FONT_HREF}}, "designSystems": []}
    (p / "deck.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return [f"project/slides/{i}.html" for i in order]


# ---------------------------------------------------------------- canvas
_HELMET = f'''<helmet>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="{FONT_HREF.replace("&", "&amp;")}">
<style>
body{{margin:0}}
a{{color:{BLUE}}}a:hover{{color:{NAVY}}}
.t{{width:100%;border-collapse:collapse;font-size:13px;color:{BODY}}}
.t th{{font-size:11px;font-weight:700;color:{NAVY};text-align:left;padding:5px 8px;background:{ZEBRA};border-bottom:1.5px solid {NAVY}}}
.t td{{padding:5px 8px;border-bottom:1px solid #E3E8EF}}
.t .n{{text-align:right;font-variant-numeric:tabular-nums}}
.t tr.tot td{{font-weight:700;color:{NAVY};border-bottom:none;border-top:1.5px solid {NAVY}}}
</style>
</helmet>'''
F = "font-family: Arial, 'Arimo', Helvetica, sans-serif"
CAPS = "text-transform: uppercase; letter-spacing: 0.8px"
P = lambda size=13, color=BODY, extra="": f'style="margin: 0; font-size: {size}px; line-height: 1.45; color: {color}{extra}"'


def _bar_head(title):
    return (f'<div style="background: {NAVY}; padding: 6px 10px"><h2 style="margin: 0; {F}; font-size: 12px; font-weight: 700; {CAPS}; color: #FFFFFF">'
            f'{e(title)}</h2></div>')


def _dc(title, body, props, w, h):
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{e(title)}</title>
<script src="./support.js"></script>
</head>
<body>
<x-dc>
{_HELMET}
{body}
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{json.dumps({**props, "$preview": {"width": w, "height": h}})}'>
class Component extends DCLogic {{
renderVals() {{
return {{ accent: this.props.accent ?? '{LIGHT}' }};
}}
}}
</script>
</body>
</html>
'''


def _ctable(header, rows, total_last=False):
    nc = _numcols(rows, len(header))
    h = "<tr>" + "".join(f'<th{NC if nc[i] else ""}>{e(c)}</th>' for i, c in enumerate(header)) + "</tr>"
    b = ""
    for k, r in enumerate(rows):
        cls = ' class="tot"' if total_last and k == len(rows) - 1 else ""
        b += f"<tr{cls}>" + "".join(f'<td{NC if i < len(nc) and nc[i] else ""}>{e(neg(c))}</td>' for i, c in enumerate(r)) + "</tr>"
    return f'<div style="overflow-x: auto"><table class="t">{h}{b}</table></div>'


def _stack(parts):
    """parts: (label, pct, colour). Text is dark on light fills."""
    out = '<div style="display: flex; height: 34px; overflow: hidden">'
    for label, pct, col in parts:
        txt = NAVY if col in (LIGHT, STEEL, "{{accent}}", PALE) else "#FFFFFF"
        out += (f'<div style="width: {pct}%; background: {col}; display: flex; align-items: center; padding: 0 10px; min-width: 0">'
                f'<p style="margin: 0; font-size: 12px; font-weight: 700; color: {txt}; white-space: nowrap; overflow: hidden">{e(label)}</p></div>')
    return out + "</div>"


def _hbars(bars, label_w=170):
    top = max(abs(v) for _, v, _ in bars) or 1
    return ('<div style="display: flex; flex-direction: column; gap: 6px">' + "".join(
        f'<div style="display: flex; align-items: center; gap: 10px"><p style="margin: 0; flex: 0 0 {label_w}px; font-size: 12px; color: {BODY}">{e(lab)}</p>'
        f'<div style="flex: 1; display: flex; align-items: center; gap: 6px; border-left: 1px solid {MUTED}; min-height: 18px">'
        f'<div style="height: 14px; width: {abs(v) / top * 78:.0f}%; background: {NAVY if v >= 0 else STEEL}"></div>'
        f'<p style="margin: 0; font-size: 12px; font-weight: 700; color: {NAVY}; white-space: nowrap">{e(neg(d))}</p></div></div>'
        for lab, v, d in bars) + "</div>")


def _block(b, pad=0):
    out = (f'<div style="display: flex; flex-direction: column; gap: 8px">\n{_bar_head(b["title"])}\n'
           f'<div style="padding: 0 {pad}px; display: flex; flex-direction: column; gap: 8px">')
    if b.get("stack"):
        out += _stack(b["stack"])
    if b.get("table"):
        out += _ctable(*b["table"], total_last=b.get("total", False))
    if b.get("bars"):
        out += _hbars(b["bars"])
    if b.get("text"):
        out += f"<p {P(12)}>{e(b['text'])}</p>"
    return out + "</div>\n</div>\n"


def _stat_strip(kpis):
    return (f'<div style="display: grid; grid-template-columns: repeat({len(kpis)}, minmax(0, 1fr)); border: 1px solid {RULE}; border-top: 3px solid {NAVY}">' + "".join(
        f'<div style="padding: 10px 14px; display: flex; flex-direction: column; gap: 3px; {"border-left: 1px solid " + RULE if i else ""}">'
        f'<p style="margin: 0; font-size: 10px; font-weight: 700; {CAPS}; color: {MUTED}">{e(a)}</p>'
        f'<p style="margin: 0; {F}; font-size: 22px; font-weight: 700; color: {NAVY}">{e(b)}</p>'
        f'<p style="margin: 0; font-size: 11px; color: {BODY}">{e(c)}</p></div>' for i, (a, b, c) in enumerate(kpis)) + "</div>\n")


def onepager_html(o):
    head = (f'<div style="background: {NAVY}; padding: 26px 40px; display: flex; justify-content: space-between; align-items: stretch; gap: 32px">'
            f'<div style="display: flex; flex-direction: column; gap: 8px; justify-content: center">'
            f'<p style="margin: 0; font-size: 11px; font-weight: 700; {CAPS}; color: {{{{accent}}}}">{e(o["eyebrow"])} · Tear sheet</p>'
            f'<h1 style="margin: 0; {F}; font-size: 28px; line-height: 1.2; font-weight: 700; color: #FFFFFF">{e(o["title"])}</h1>'
            f'<p style="margin: 0; font-size: 13px; line-height: 1.45; color: #C9D3DF">{e(o["subline"])}</p></div>'
            f'<div style="flex: 0 0 290px; border: 1px solid #2A4466; background: #12335E; padding: 12px 14px; display: flex; flex-direction: column; gap: 6px">'
            f'<p style="margin: 0; font-size: 10px; font-weight: 700; {CAPS}; color: {{{{accent}}}}">{e(o["rec_title"])}</p>'
            + "".join(f'<p style="margin: 0; font-size: 12px; line-height: 1.4; color: #FFFFFF"><b>{e(a)}</b> {e(b)}</p>' for a, b in o["rec_lines"])
            + "</div></div>\n")
    cols = '<div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 28px">' + "".join(
        f'<div style="display: flex; flex-direction: column; gap: 18px">{"".join(_block(b) for b in side)}</div>' for side in (o["left"], o["right"])) + "</div>\n"
    risks = ""
    if o.get("risks"):
        risks = (f'<div style="display: flex; flex-direction: column; gap: 8px">{_bar_head(o["risks_title"])}'
                 f'<div style="display: grid; grid-template-columns: repeat({len(o["risks"])}, minmax(0, 1fr)); border: 1px solid {RULE}">' + "".join(
                     f'<div style="padding: 10px 12px; display: flex; flex-direction: column; gap: 3px; {"border-left: 1px solid " + RULE if i else ""}">'
                     f'<p style="margin: 0; font-size: 11px; color: {MUTED}">{e(a)}</p><p style="margin: 0; {F}; font-size: 18px; font-weight: 700; color: {NAVY}">{e(neg(b))}</p>'
                     f'<p style="margin: 0; font-size: 11px; color: {BODY}">{e(c)}</p></div>' for i, (a, b, c) in enumerate(o["risks"])) + "</div></div>\n")
    notes = ""
    if o.get("boxes"):
        notes = ('<div style="display: flex; flex-direction: column; gap: 4px">' + "".join(
            f'<p style="margin: 0; font-size: 11px; line-height: 1.45; color: {BODY}"><b style="color: {NAVY}">{e(a)}:</b> {e(b)}</p>' for a, b in o["boxes"]) + "</div>\n")
    foot = (f'<div style="display: flex; justify-content: space-between; gap: 24px; padding-top: 8px; border-top: 1px solid {RULE}">'
            f'<p style="margin: 0; font-size: 10px; line-height: 1.45; color: {MUTED}">Source: {e(o["foot"])}</p>'
            f'<p style="margin: 0; font-size: 10px; color: {MUTED}; white-space: nowrap">{CONF} · {DISCLAIMER}</p></div>\n')
    body = (f'<div style="width: 1200px; min-height: {o["h"]}px; box-sizing: border-box; background: #FFFFFF; {F}; color: {BODY}; display: flex; flex-direction: column">\n'
            + head + '<div style="padding: 24px 40px 24px; display: flex; flex-direction: column; gap: 20px">\n'
            + _stat_strip(o["kpis"]) + cols + risks + notes + foot + "</div></div>")
    props = {"accent": {"editor": "color", "default": LIGHT, "options": [LIGHT, STEEL, "#C9D3DF"]}}
    return _dc(o["page_title"], body, props, 1200, o["h"])


def _fmt(v):
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:.1f}"


def dashboard_html(d):
    btn = lambda label, on: (f'<button style="font: 700 13px Arial, Helvetica, sans-serif; color: {NAVY if on else "#C9D3DF"}; '
                             f'background: {"#FFFFFF" if on else "transparent"}; border: 1px solid {"#FFFFFF" if on else "#2A4466"}; border-radius: 0; padding: 0 16px; '
                             f'min-height: 44px; cursor: pointer" aria-pressed="{str(on).lower()}">{e(label)}</button>')
    top = (f'<div style="background: {NAVY}; padding: 12px 28px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 16px; border-bottom: 3px solid {BLUE}">'
           f'<div style="display: flex; align-items: center; gap: 12px">'
           f'<p style="margin: 0; {F}; font-size: 17px; font-weight: 700; color: #FFFFFF">{e(d["brand"])}</p>'
           f'<p style="margin: 0; font-size: 10px; font-weight: 700; {CAPS}; color: {NAVY}; background: {LIGHT}; padding: 4px 8px">{e(d["tag"])}</p></div>'
           f'<div style="display: flex; flex-wrap: wrap; gap: 0" role="group" aria-label="{e(d.get("toggle_label", "View"))}">'
           + "".join(btn(t, i == 0) for i, t in enumerate(d["toggles"])) + "</div></div>\n")
    nav = (f'<nav style="flex: 1 1 200px; max-width: 230px; display: flex; flex-direction: column; gap: 0; border: 1px solid {RULE}; background: #FFFFFF; align-self: flex-start" aria-label="Sections">'
           f'<p style="margin: 0; padding: 10px 14px; font-size: 10px; font-weight: 700; {CAPS}; color: #FFFFFF; background: {NAVY}">Sections</p>'
           + "".join(f'<a href="#" style="display: block; padding: 11px 14px; border-top: 1px solid #E3E8EF; {"background: " + TINT + "; color: " + NAVY + "; font-weight: 700; border-left: 3px solid " + NAVY if i == 0 else "color: " + BODY}; font-size: 13px; text-decoration: none">{e(n)}</a>'
                     for i, n in enumerate(d["nav"]))
           + (f'<div style="padding: 12px 14px; border-top: 1px solid {RULE}; background: {ZEBRA}; display: flex; flex-direction: column; gap: 4px">'
              f'<p style="margin: 0; font-size: 10px; font-weight: 700; {CAPS}; color: {MUTED}">{e(d["side_note"][0])}</p>'
              f'<p style="margin: 0; font-size: 13px; font-weight: 700; color: {NAVY}">{e(d["side_note"][1])}</p>'
              f'<p style="margin: 0; font-size: 11px; line-height: 1.4; color: {BODY}">{e(d["side_note"][2])}</p></div>' if d.get("side_note") else "")
           + "</nav>\n")
    alert = (f'<div style="padding: 10px 14px; background: {ZEBRA}; border: 1px solid {RULE}; border-left: 4px solid {NAVY}">'
             f'<p {P(13, NAVY)}><b>{e(d["alert"][0])}</b> {e(d["alert"][1])}</p></div>\n') if d.get("alert") else ""
    panel = lambda inner: f'<section style="background: #FFFFFF; border: 1px solid {RULE}; padding: 0 0 14px; display: flex; flex-direction: column; gap: 10px">{inner}</section>'
    chart = ""
    if d.get("chart"):
        c = d["chart"]
        series = c["series"]
        n = len(c["labels"])
        totals = [sum(max(s[1][i], 0) for s in series) for i in range(n)]
        top_v = max(totals) or 1
        cols_ = ""
        for i in range(n):
            segs = "".join(f'<div style="height: {max(s[1][i], 0) / top_v * 190:.1f}px; background: {s[2]}"></div>' for s in reversed(series))
            lab = f'<p style="margin: 0 0 3px; font-size: 10px; font-weight: 700; color: {NAVY}; text-align: center">{_fmt(totals[i])}</p>' if n <= 16 else ""
            cols_ += f'<div style="flex: 1; display: flex; flex-direction: column; justify-content: flex-end; height: 100%" title="{e(c["labels"][i])}">{lab}{segs}</div>'
        ticks = c.get("ticks") or [c["labels"][0], c["labels"][n // 2], c["labels"][-1]]
        legend = "".join(f'<div style="display: flex; align-items: center; gap: 6px"><div style="width: 12px; height: 12px; background: {s[2]}"></div><p style="margin: 0; font-size: 11px; color: {NAVY}">{e(s[0])}</p></div>' for s in series)
        chart = panel(f'{_bar_head(c["title"])}<div style="padding: 0 16px; display: flex; flex-wrap: wrap; justify-content: space-between; gap: 12px">'
                      f'<p {P(12, MUTED)}>{e(c["sub"])}</p><div style="display: flex; gap: 16px; align-items: center">{legend}</div></div>'
                      f'<div style="overflow-x: auto; padding: 0 16px"><div style="display: flex; align-items: flex-end; gap: {4 if n > 12 else 12}px; height: 214px; min-width: 560px; border-bottom: 1px solid {MUTED}">{cols_}</div>'
                      f'<div style="display: flex; justify-content: space-between; min-width: 560px; padding-top: 6px">'
                      + "".join(f'<p style="margin: 0; font-size: 11px; color: {MUTED}">{e(t)}</p>' for t in ticks) + "</div></div>") + "\n"
    cards = ""
    for row in d["rows"]:
        cards += '<div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 18px">' + "".join(
            f'<section style="background: #FFFFFF; border: 1px solid {RULE}; padding: 0 0 14px">{_block(b, 14)}</section>'
            for b in row) + "</div>\n"
    main = (f'<main style="flex: 999 1 560px; min-width: 0; display: flex; flex-direction: column; gap: 18px">'
            f'<div style="display: flex; flex-direction: column; gap: 4px; padding-bottom: 10px; border-bottom: 2px solid {NAVY}">'
            f'<h1 style="margin: 0; {F}; font-size: 26px; font-weight: 700; color: {NAVY}">{e(d["title"])}</h1><p {P(13, MUTED)}>{e(d["subline"])}</p></div>\n'
            + alert + _stat_strip(d["kpis"]) + chart + cards
            + f'<div style="display: flex; justify-content: space-between; gap: 24px; padding: 10px 0 8px; border-top: 1px solid {RULE}">'
              f'<p style="margin: 0; font-size: 11px; line-height: 1.5; color: {MUTED}">Source: {e(d["foot"])}</p>'
              f'<p style="margin: 0; font-size: 11px; color: {MUTED}; white-space: nowrap">{CONF} · {DISCLAIMER}</p></div></main>\n')
    body = (f'<div style="min-height: 100vh; background: #F3F5F8; {F}; color: {BODY}">\n{top}'
            f'<div style="display: flex; flex-wrap: wrap; gap: 24px; max-width: 1440px; margin: 0 auto; padding: 24px 28px; box-sizing: border-box">\n{nav}{main}</div>\n</div>')
    return _dc(d["page_title"], body, {}, 1440, d["h"])


def canvas(root, title, onepager, dashboard):
    p = Path(root) / "project"
    p.mkdir(parents=True, exist_ok=True)
    idx = {"v": 3, "createdOnFiles": {"v": 1, "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}, "title": title,
           "launch": {"view": "canvas"}, "pages": [],
           "boards": {"Main.dc.html": {"x": 0, "y": 0, "w": 1200, "h": onepager["h"], "title": onepager.get("board", "Tear sheet")},
                      "Dashboard.dc.html": {"x": 1280, "y": 0, "w": 1440, "h": dashboard["h"], "title": dashboard.get("board", "Dashboard redesign"), "expand": "fill"}},
           "order": ["Main.dc.html", "Dashboard.dc.html"], "notes": {}, "designSystems": []}
    (p / "canvas.json").write_text(json.dumps(idx), encoding="utf-8")
    (p / "Main.dc.html").write_text(onepager_html(onepager), encoding="utf-8")
    (p / "Dashboard.dc.html").write_text(dashboard_html(dashboard), encoding="utf-8")


if __name__ == "__main__":  # self-check of the formatting rules
    assert neg("-3,388") == "(3,388)" and neg("−₹35,962 cr") == "(₹35,962 cr)" and neg("-0.55") == "(0.55)"
    assert neg("−US$16,385 mn") == "(US$16,385 mn)" and neg("-3,388 ₹") == "(3,388 ₹)" and neg("-6.6%") == "(6.6%)"
    assert neg("2026-12-01") == "2026-12-01" and neg("−3.4% at SAR 77.30") == "−3.4% at SAR 77.30" and neg("+1.0") == "+1.0"
    assert _numcols([["a", "+1%", "–"], ["b", "not elapsed", "–"], ["c", "−0.3%", "2"]], 3) == [False, True, True]
    print("kit ok")
