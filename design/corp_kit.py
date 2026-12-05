"""Corporate presentation kit: writes a web slide deck and a design canvas (one-pager + dashboard) from a plain spec.

deck(root, title, slides, foot, sections)   -> root/project/{deck.json, deck.css, slides/*.html}
canvas(root, title, onepager, dashboard)    -> root/project/{canvas.json, Main.dc.html, Dashboard.dc.html}
All figures come from the caller's spec; nothing here invents numbers.
"""
import json
import shutil
from datetime import UTC, datetime
from html import escape as e
from pathlib import Path

KIT = Path(__file__).parent
NAVY, BLUE, STEEL, LIGHT, PALE, RULE, BODY, MUTED = "#0A2540", "#1F5AA6", "#7F9CC2", "#A9C1E0", "#EEF2F7", "#D0D7E1", "#3F4A5A", "#5E6878"
FONT_HREF = "https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&display=swap"


# ---------------------------------------------------------------- deck
def _foot(foot):
    return f'<div class="foot"><p>{e(foot)}</p><p class="pg"></p></div>'


def _head(s):
    return f'<p class="eyebrow">{e(s["eyebrow"])}</p>\n<h2>{e(s["title"])}</h2>\n'


def _points(items, cls="points"):
    return f'<ul class="{cls}">' + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul>\n" if items else ""


def _cards(cards, start=0):
    n = {2: "two", 3: "three"}.get(len(cards), "four")
    style = "" if n == "four" else f' style="grid-template-columns:repeat({len(cards)},1fr)"'
    return f'<div class="cards four"{style}>' + "".join(
        f'<div class="card rise" style="--i:{start + i}"><p class="label">{e(a)}</p><p class="num">{e(b)}</p><p class="sub">{e(c)}</p></div>'
        for i, (a, b, c) in enumerate(cards)) + "</div>\n"


def _table(header, rows, cls="t24", widths=None, hl=None, on_dark=False):
    ws = widths or [round(100 / len(header))] * len(header)
    h = "<tr>" + "".join(f'<th style="width:{w}%">{e(c)}</th>' for c, w in zip(header, ws, strict=False)) + "</tr>"
    body = "".join(f'<tr{" class=\"hl\"" if hl is not None and i in (hl if isinstance(hl, (list, tuple)) else [hl]) else ""}>'
                   + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>" for i, r in enumerate(rows))
    return f'<table class="{cls}{" onDark" if on_dark else ""}">\n{h}\n{body}\n</table>\n'


def _bars(rows, kind="hbars"):
    """rows: (label, value, display, colour in navy|blue|amber). Widths scale to the largest |value|."""
    top = max(abs(r[1]) for r in rows) or 1
    if kind == "hbars":
        return '<div class="hbars">' + "".join(
            f'<div class="hrow rise" style="--i:{i}"><p class="hl-label">{e(lab)}</p><div class="track"><div class="bar {c}" style="width:{abs(v) / top * 100:.1f}%"></div></div><p class="hval">{e(d)}</p></div>'
            for i, (lab, v, d, c) in enumerate(rows)) + "</div>\n"
    return '<div class="trows">' + "".join(
        f'<div class="trow"><p class="tl">{e(lab)}</p><div class="track"><div class="bar {c}" style="width:{abs(v) / top * 100:.1f}%"></div></div><p class="tv">{e(d)}</p></div>'
        for lab, v, d, c in rows) + "</div>\n"


def _slide_html(s, foot):
    t, sid = s["type"], s["id"]
    if t == "cover":
        inner = ('<div class="band" aria-hidden="true"></div>\n<div class="rule" aria-hidden="true"></div>\n'
                 f'<p class="eyebrow">{e(s["eyebrow"])}</p>\n<h1>{"<br>".join(e(x) for x in s["title"])}</h1>\n'
                 f'<p class="lede">{e(s["lede"])}</p>\n<p class="pill">{e(s["tag"])}</p>\n')
        return f'<section id="{sid}" class="dark cover">\n{inner}\n</section>\n'
    body = _head(s)
    if t == "kpi":
        body += _cards(s["cards"]) + _points(s.get("points"))
    elif t == "table":
        body += _table(s["header"], s["rows"], s.get("cls", "t24"), s.get("widths"), s.get("hl")) + _points(s.get("points"), "points small")
    elif t == "bars":
        body += _bars(s["rows"], s.get("kind", "hbars"))
        if s.get("cards"):
            body += _cards(s["cards"], len(s["rows"]))
        if s.get("note"):
            body += f'<p class="note">{e(s["note"])}</p>\n'
    elif t == "split":  # left: table, right: points or cards
        right = _points(s.get("points"), "points small") if s.get("points") else ""
        if s.get("side_cards"):
            right = '<div class="col-r stats">' + "".join(
                f'<div class="stat"><p class="num">{e(b)}</p><p class="sub">{e(a)}</p></div>' for a, b in s["side_cards"]) + "</div>"
        body += (f'<div class="split"><div class="col-l">{_table(s["header"], s["rows"], s.get("cls", "t24"), s.get("widths"), s.get("hl"))}</div>'
                 f'<div class="col-r">{right}</div></div>\n')
    elif t == "hero":
        body += (f'<div class="split even"><div class="col-l big"><p class="hero">{e(s["hero"])}</p><p class="sub">{e(s["sub"])}</p></div>'
                 f'<div class="col-r">{_table(s["header"], s["rows"], "t28", s.get("widths"), on_dark=True)}</div></div>\n')
    elif t == "recs":
        body += '<div class="split even">' + "".join(
            f'<div class="rec"><h3>{e(h)}</h3><ul>' + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul></div>"
            for h, items in s["boxes"]) + "</div>\n"
    elif t == "points":
        body += _points(s["points"], "points onDark" if s.get("dark") else "points")
    cls = {"hero": "dark", "recs": "accent"}.get(t, "dark" if s.get("dark") else "light")
    return f'<section id="{sid}" class="{cls}">\n{body}{_foot(foot)}\n</section>\n'


def deck(root, title, slides, foot, sections):
    p = Path(root) / "project"
    (p / "slides").mkdir(parents=True, exist_ok=True)
    shutil.copy(KIT / "corp_deck.css", p / "deck.css")
    for s in slides:
        (p / "slides" / f'{s["id"]}.html').write_text(_slide_html(s, foot), encoding="utf-8")
    order = [s["id"] for s in slides]
    d = {"v": 5, "createdOnFiles": {"v": 1, "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}, "lists": "css",
         "format": {"v": 1, "shared": ["project/deck.css"]}, "title": title, "order": order, "cover": order[0],
         "sections": {f"s{i + 1}": {"description": d_, "start": st} for i, (d_, st) in enumerate(sections)},
         "faces": {"plex": {"family": "IBM Plex Sans", "href": FONT_HREF}}, "designSystems": []}
    (p / "deck.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return [f"project/slides/{i}.html" for i in order]


# ---------------------------------------------------------------- canvas
_HELMET = f'''<helmet>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="{FONT_HREF.replace("&", "&amp;")}">
<style>
body{{margin:0}}
a{{color:{BLUE}}}a:hover{{color:{NAVY}}}
.t{{width:100%;border-collapse:collapse;font-size:14px;color:{NAVY}}}
.t th{{font-size:12px;font-weight:600;color:{MUTED};text-align:left;padding:6px 8px;border-bottom:1px solid {RULE}}}
.t td{{padding:6px 8px;border-bottom:1px solid #E3E8EF}}
.t .n{{text-align:right;font-variant-numeric:tabular-nums}}
.t tr.tot td{{font-weight:700;border-bottom:none;border-top:2px solid {NAVY}}}
</style>
</helmet>'''
F = "font-family: 'IBM Plex Sans', Arial, sans-serif"
H2 = f'style="margin: 0; {F}; font-size: 20px; font-weight: 600; color: {NAVY}"'
P = lambda size=14, color=BODY, extra="": f'style="margin: 0; font-size: {size}px; line-height: 1.5; color: {color}{extra}"'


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


def _num(c):
    s = str(c).strip()
    return bool(s) and (s[0].isdigit() or s[0] in "-−+(.$₹~" or s.startswith("USD") or s.startswith("Rs") or s.startswith("INR") or s.startswith("RMB") or s.startswith("HK") or s.startswith("SAR")) and len(s) < 16


def _ctable(header, rows, total_last=False):
    h = "<tr>" + "".join(f'<th{" class=\"n\"" if i else ""}>{e(c)}</th>' for i, c in enumerate(header)) + "</tr>"
    b = ""
    for k, r in enumerate(rows):
        cls = ' class="tot"' if total_last and k == len(rows) - 1 else ""
        b += f"<tr{cls}>" + "".join(f'<td{" class=\"n\"" if i and _num(c) else ""}>{e(str(c))}</td>' for i, c in enumerate(r)) + "</tr>"
    return f'<div style="overflow-x: auto"><table class="t">{h}{b}</table></div>'


def _stack(parts):
    """parts: (label, pct, colour). Text is dark on light fills."""
    out = '<div style="display: flex; height: 38px; border-radius: 3px; overflow: hidden">'
    for label, pct, col in parts:
        txt = NAVY if col in (LIGHT, STEEL, "{{accent}}", PALE) else "#FFFFFF"
        out += (f'<div style="width: {pct}%; background: {col}; display: flex; align-items: center; padding: 0 10px; min-width: 0">'
                f'<p style="margin: 0; font-size: 13px; font-weight: 600; color: {txt}; white-space: nowrap; overflow: hidden">{e(label)}</p></div>')
    return out + "</div>"


def _block(b):
    out = f'<div style="display: flex; flex-direction: column; gap: 8px">\n<h2 {H2}>{e(b["title"])}</h2>\n'
    if b.get("stack"):
        out += _stack(b["stack"])
    if b.get("table"):
        out += _ctable(*b["table"], total_last=b.get("total", False))
    if b.get("bars"):
        top = max(abs(v) for _, v, _ in b["bars"]) or 1
        out += '<div style="display: flex; flex-direction: column; gap: 8px">' + "".join(
            f'<div style="display: flex; align-items: center; gap: 10px"><p style="margin: 0; flex: 0 0 180px; font-size: 13px; color: {NAVY}">{e(lab)}</p>'
            f'<div style="flex: 1; height: 16px; background: {PALE}"><div style="height: 16px; width: {abs(v) / top * 100:.0f}%; background: {BLUE}"></div></div>'
            f'<p style="margin: 0; flex: 0 0 90px; text-align: right; font-size: 13px; font-weight: 600; color: {NAVY}">{e(d)}</p></div>'
            for lab, v, d in b["bars"]) + "</div>"
    if b.get("text"):
        out += f"<p {P(13)}>{e(b['text'])}</p>"
    return out + "\n</div>\n"


def _kpi_tiles(kpis, cols, accent_rule=True):
    rule = f"border-top: 3px solid {BLUE}; " if accent_rule else ""
    return (f'<div style="display: grid; grid-template-columns: repeat({cols}, minmax(0, 1fr)); gap: 12px">' + "".join(
        f'<div style="background: {PALE}; border-radius: 3px; padding: 14px 16px; display: flex; flex-direction: column; gap: 4px; {rule}">'
        f'<p style="margin: 0; font-size: 12px; font-weight: 600; color: {MUTED}">{e(a)}</p>'
        f'<p style="margin: 0; {F}; font-size: 26px; font-weight: 600; color: {NAVY}">{e(b)}</p>'
        f'<p style="margin: 0; font-size: 12px; color: {BODY}">{e(c)}</p></div>' for a, b, c in kpis) + "</div>\n")


def onepager_html(o):
    head = (f'<div style="display: flex; justify-content: space-between; align-items: flex-start; gap: 32px; padding-bottom: 22px; border-bottom: 2px solid {NAVY}">'
            f'<div style="display: flex; flex-direction: column; gap: 10px"><p style="margin: 0; font-size: 13px; font-weight: 600; letter-spacing: 2px; text-transform: uppercase; color: {BLUE}">{e(o["eyebrow"])}</p>'
            f'<h1 style="margin: 0; {F}; font-size: 36px; line-height: 1.15; font-weight: 600; color: {NAVY}">{e(o["title"])}</h1>'
            f'<p {P(15)}>{e(o["subline"])}</p></div>'
            f'<div style="flex: 0 0 260px; background: {NAVY}; border-radius: 3px; padding: 16px 18px; display: flex; flex-direction: column; gap: 8px">'
            f'<p style="margin: 0; font-size: 12px; font-weight: 600; letter-spacing: 1.5px; text-transform: uppercase; color: {{{{accent}}}}">{e(o["rec_title"])}</p>'
            + "".join(f'<p style="margin: 0; font-size: 14px; line-height: 1.45; color: #FFFFFF"><b>{e(a)}</b> {e(b)}</p>' for a, b in o["rec_lines"])
            + "</div></div>\n")
    cols = '<div style="display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 36px">' + "".join(
        f'<div style="display: flex; flex-direction: column; gap: 22px">{"".join(_block(b) for b in side)}</div>' for side in (o["left"], o["right"])) + "</div>\n"
    risks = ""
    if o.get("risks"):
        risks = (f'<div style="display: flex; flex-direction: column; gap: 10px"><h2 {H2}>{e(o["risks_title"])}</h2>'
                 f'<div style="display: grid; grid-template-columns: repeat({len(o["risks"])}, minmax(0, 1fr)); gap: 12px">' + "".join(
                     f'<div style="border: 1px solid {RULE}; border-radius: 3px; padding: 12px 14px; display: flex; flex-direction: column; gap: 4px">'
                     f'<p style="margin: 0; font-size: 13px; color: {NAVY}">{e(a)}</p><p style="margin: 0; {F}; font-size: 22px; font-weight: 600; color: {BLUE}">{e(b)}</p>'
                     f'<p style="margin: 0; font-size: 12px; color: {BODY}">{e(c)}</p></div>' for a, b, c in o["risks"]) + "</div></div>\n")
    boxes = ""
    if o.get("boxes"):
        boxes = (f'<div style="display: grid; grid-template-columns: repeat({len(o["boxes"])}, minmax(0, 1fr)); gap: 12px">' + "".join(
            f'<div style="background: {PALE}; border-radius: 3px; padding: 16px 18px; display: flex; flex-direction: column; gap: 6px">'
            f'<p style="margin: 0; font-size: 12px; font-weight: 600; letter-spacing: 1.5px; text-transform: uppercase; color: {BLUE}">{e(a)}</p>'
            f'<p style="margin: 0; font-size: 14px; line-height: 1.5; color: {NAVY}">{e(b)}</p></div>' for a, b in o["boxes"]) + "</div>\n")
    foot = f'<p style="margin: 0; padding-top: 14px; border-top: 1px solid {RULE}; font-size: 12px; line-height: 1.5; color: {MUTED}">{e(o["foot"])}</p>\n'
    body = (f'<div style="width: 1200px; min-height: {o["h"]}px; box-sizing: border-box; padding: 48px 56px; background: #FFFFFF; {F}; color: {BODY}; display: flex; flex-direction: column; gap: 26px">\n'
            + head + _kpi_tiles(o["kpis"], len(o["kpis"])) + cols + risks + boxes + foot + "</div>")
    props = {"accent": {"editor": "color", "default": LIGHT, "options": [LIGHT, STEEL, "#C9D3DF"]}}
    return _dc(o["page_title"], body, props, 1200, o["h"])


def dashboard_html(d):
    btn = lambda label, on: (f'<button style="font: {600 if on else 500} 14px \'IBM Plex Sans\', Arial, sans-serif; color: {NAVY if on else "#C9D3DF"}; '
                             f'background: {"#FFFFFF" if on else "transparent"}; border: {"none" if on else "1px solid #2A4466"}; border-radius: 3px; padding: 0 16px; '
                             f'min-height: 44px; cursor: pointer" aria-pressed="{str(on).lower()}">{e(label)}</button>')
    top = (f'<div style="background: {NAVY}; padding: 14px 28px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 16px">'
           f'<div style="display: flex; align-items: center; gap: 12px"><div style="width: 6px; height: 28px; background: {LIGHT}"></div>'
           f'<p style="margin: 0; {F}; font-size: 18px; font-weight: 600; color: #FFFFFF">{e(d["brand"])}</p>'
           f'<p style="margin: 0; font-size: 12px; font-weight: 600; color: {NAVY}; background: {LIGHT}; border-radius: 2px; padding: 4px 10px">{e(d["tag"])}</p></div>'
           f'<div style="display: flex; flex-wrap: wrap; gap: 6px" role="group" aria-label="{e(d.get("toggle_label", "View"))}">'
           + "".join(btn(t, i == 0) for i, t in enumerate(d["toggles"])) + "</div></div>\n")
    nav = (f'<nav style="flex: 1 1 200px; max-width: 240px; display: flex; flex-direction: column; gap: 2px" aria-label="Sections">'
           f'<p style="margin: 0 0 8px; font-size: 12px; font-weight: 600; letter-spacing: 1.5px; text-transform: uppercase; color: {MUTED}">Sections</p>'
           + "".join(f'<a href="#" style="display: block; padding: 11px 14px; border-radius: 3px; {"background: " + NAVY + "; color: #FFFFFF; font-weight: 600" if i == 0 else "color: " + NAVY}; font-size: 14px; text-decoration: none">{e(n)}</a>'
                     for i, n in enumerate(d["nav"]))
           + (f'<div style="margin-top: 16px; padding: 14px; border-radius: 3px; background: {PALE}; display: flex; flex-direction: column; gap: 6px">'
              f'<p style="margin: 0; font-size: 12px; font-weight: 600; color: {MUTED}">{e(d["side_note"][0])}</p>'
              f'<p style="margin: 0; font-size: 14px; font-weight: 600; color: {NAVY}">{e(d["side_note"][1])}</p>'
              f'<p style="margin: 0; font-size: 12px; line-height: 1.4; color: {BODY}">{e(d["side_note"][2])}</p></div>' if d.get("side_note") else "")
           + "</nav>\n")
    alert = (f'<div style="display: flex; align-items: center; gap: 12px; padding: 12px 16px; border-radius: 3px; background: {PALE}; border-left: 4px solid {BLUE}">'
             f'<p {P(14, NAVY)}><b>{e(d["alert"][0])}</b> {e(d["alert"][1])}</p></div>\n') if d.get("alert") else ""
    chart = ""
    if d.get("chart"):
        c = d["chart"]
        series = c["series"]
        n = len(c["labels"])
        top_v = max(sum(max(s[1][i], 0) for s in series) for i in range(n)) or 1
        cols_ = ""
        for i in range(n):
            segs = "".join(f'<div style="height: {max(s[1][i], 0) / top_v * 200:.1f}px; background: {s[2]}"></div>' for s in reversed(series))
            cols_ += f'<div style="flex: 1; display: flex; flex-direction: column; justify-content: flex-end; height: 100%" title="{e(c["labels"][i])}">{segs}</div>'
        ticks = c.get("ticks") or [c["labels"][0], c["labels"][n // 2], c["labels"][-1]]
        legend = "".join(f'<div style="display: flex; align-items: center; gap: 6px"><div style="width: 14px; height: 14px; background: {s[2]}"></div><p style="margin: 0; font-size: 12px; color: {NAVY}">{e(s[0])}</p></div>' for s in series)
        chart = (f'<section style="background: #FFFFFF; border: 1px solid #DDE3EB; border-radius: 4px; padding: 20px; display: flex; flex-direction: column; gap: 14px">'
                 f'<div style="display: flex; flex-wrap: wrap; justify-content: space-between; gap: 12px"><div style="display: flex; flex-direction: column; gap: 4px">'
                 f'<h2 style="margin: 0; {F}; font-size: 18px; font-weight: 600; color: {NAVY}">{e(c["title"])}</h2><p {P(13)}>{e(c["sub"])}</p></div>'
                 f'<div style="display: flex; gap: 16px; align-items: center">{legend}</div></div>'
                 f'<div style="overflow-x: auto"><div style="display: flex; align-items: flex-end; gap: {4 if n > 12 else 14}px; height: 210px; min-width: 560px; border-bottom: 1px solid {RULE}">{cols_}</div>'
                 f'<div style="display: flex; justify-content: space-between; min-width: 560px; padding-top: 6px">'
                 + "".join(f'<p style="margin: 0; font-size: 12px; color: {MUTED}">{e(t)}</p>' for t in ticks) + "</div></div></section>\n")
    cards = ""
    for row in d["rows"]:
        cards += '<div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 22px">' + "".join(
            f'<section style="background: #FFFFFF; border: 1px solid #DDE3EB; border-radius: 4px; padding: 20px; display: flex; flex-direction: column; gap: 12px">{_block(b)}</section>'
            for b in row) + "</div>\n"
    main = (f'<main style="flex: 999 1 560px; min-width: 0; display: flex; flex-direction: column; gap: 22px">'
            f'<div style="display: flex; flex-direction: column; gap: 6px"><h1 style="margin: 0; {F}; font-size: 30px; font-weight: 600; color: {NAVY}">{e(d["title"])}</h1><p {P(14)}>{e(d["subline"])}</p></div>\n'
            + alert + '<div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px">' + "".join(
                f'<div style="background: #FFFFFF; border: 1px solid #DDE3EB; border-top: 3px solid {BLUE}; border-radius: 3px; padding: 14px 16px; display: flex; flex-direction: column; gap: 4px">'
                f'<p style="margin: 0; font-size: 12px; font-weight: 600; color: {MUTED}">{e(a)}</p><p style="margin: 0; {F}; font-size: 26px; font-weight: 600; color: {NAVY}">{e(b)}</p>'
                f'<p style="margin: 0; font-size: 12px; color: {BODY}">{e(c)}</p></div>' for a, b, c in d["kpis"]) + "</div>\n"
            + chart + cards
            + f'<p style="margin: 0; padding: 12px 0 8px; border-top: 1px solid {RULE}; font-size: 12px; line-height: 1.5; color: {MUTED}">{e(d["foot"])}</p></main>\n')
    body = (f'<div style="min-height: 100vh; background: #F6F8FB; {F}; color: {BODY}">\n{top}'
            f'<div style="display: flex; flex-wrap: wrap; gap: 28px; max-width: 1440px; margin: 0 auto; padding: 28px; box-sizing: border-box">\n{nav}{main}</div>\n</div>')
    return _dc(d["page_title"], body, {}, 1440, d["h"])


def canvas(root, title, onepager, dashboard):
    p = Path(root) / "project"
    p.mkdir(parents=True, exist_ok=True)
    idx = {"v": 3, "createdOnFiles": {"v": 1, "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}, "title": title,
           "launch": {"view": "canvas"}, "pages": [],
           "boards": {"Main.dc.html": {"x": 0, "y": 0, "w": 1200, "h": onepager["h"], "title": onepager.get("board", "One-page summary")},
                      "Dashboard.dc.html": {"x": 1280, "y": 0, "w": 1440, "h": dashboard["h"], "title": dashboard.get("board", "Dashboard redesign"), "expand": "fill"}},
           "order": ["Main.dc.html", "Dashboard.dc.html"], "notes": {}, "designSystems": []}
    (p / "canvas.json").write_text(json.dumps(idx), encoding="utf-8")
    (p / "Main.dc.html").write_text(onepager_html(onepager), encoding="utf-8")
    (p / "Dashboard.dc.html").write_text(dashboard_html(dashboard), encoding="utf-8")
