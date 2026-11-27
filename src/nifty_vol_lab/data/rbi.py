"""RBI public pages: press-release RSS, Money Market Operations release, homepage policy rates."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

from lxml import etree
from lxml import html as lxml_html

from nifty_vol_lab.calendars import IST
from nifty_vol_lab.data.ccil import html_tables
from nifty_vol_lab.errors import ParseError

_MMO_TITLE = re.compile(r"Money Market Operations as on (?P<d>[A-Za-z]+ \d{1,2}, \d{4})")


@dataclass(frozen=True)
class RssItem:
    title: str
    link: str
    published_at: datetime | None


def parse_rss(data: bytes) -> list[RssItem]:
    try:
        root = etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False,
                                                             no_network=True))
    except etree.XMLSyntaxError as exc:
        raise ParseError(f"bad RSS: {exc}") from exc
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = (it.findtext("pubDate") or "").strip()
        ts: datetime | None = None
        if pub:
            # RBI emits e.g. "Fri, 27 Nov 2026 09:00:00" with no offset; RBI times are IST.
            for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S"):
                try:
                    ts = datetime.strptime(pub, fmt)
                    break
                except ValueError:
                    continue
            if ts is not None and ts.tzinfo is None:
                ts = ts.replace(tzinfo=IST)
        items.append(RssItem(title=title, link=link, published_at=ts))
    return items


def mmo_items(items: list[RssItem]) -> list[tuple[date, RssItem]]:
    out = []
    for it in items:
        m = _MMO_TITLE.search(it.title)
        if m:
            out.append((datetime.strptime(m.group("d"), "%B %d, %Y").date(), it))
    return out


def _f(text: str) -> float:
    t = text.replace(",", "").strip()
    if t in {"", "-"}:
        return float("nan")
    return float(t)


def _range(text: str) -> tuple[float, float]:
    m = re.match(r"^\s*([\d.]+)\s*-\s*([\d.]+)\s*$", text)
    return (float(m.group(1)), float(m.group(2))) if m else (float("nan"), float("nan"))


MMO_SEGMENTS = {
    "A. Overnight Segment (I+II+III+IV)": "OVERNIGHT_TOTAL",
    "I. Call Money": "CALL",
    "II. Triparty Repo": "TREPS",
    "III. Market Repo": "MARKET_REPO",
    "IV. Repo in Corporate Bond": "CORP_BOND_REPO",
}


def parse_mmo(data: bytes) -> dict[str, object]:
    """Extract the overnight money-market block and LAF / liquidity lines.

    Returns a dict with ``as_on`` (date), ``segments`` {slug: {volume_inr_cr, wavg_pct,
    low_pct, high_pct}}, ``msf_rate_pct``, ``sdf_rate_pct``, ``msf_amount_inr_cr``,
    ``sdf_amount_inr_cr``, ``net_liquidity_today_inr_cr``, ``net_liquidity_total_inr_cr``,
    ``net_durable_liquidity`` (value, as_of date). Missing items are absent, never guessed.
    """
    tree = lxml_html.fromstring(data)
    title_text = " ".join(tree.text_content().split())
    m = _MMO_TITLE.search(title_text)
    if not m:
        raise ParseError("not a Money Market Operations release")
    out: dict[str, object] = {"as_on": datetime.strptime(m.group("d"), "%B %d, %Y").date()}
    segments: dict[str, dict[str, float]] = {}
    in_term = False
    seen_rows: set[tuple[str, ...]] = set()
    for rows in html_tables(data):
        for r in rows:
            key = tuple(r)
            if key in seen_rows:
                continue
            seen_rows.add(key)
            label = r[0]
            if label.startswith("B. Term Segment"):
                in_term = True
            if label.startswith("A. Overnight"):
                in_term = False
            if not in_term and label in MMO_SEGMENTS and len(r) == 4:
                lo, hi = _range(r[3])
                segments[MMO_SEGMENTS[label]] = {"volume_inr_cr": _f(r[1]), "wavg_pct": _f(r[2]),
                                                 "low_pct": lo, "high_pct": hi}
            elif label.startswith("3. MSF") and len(r) == 6 and r[4]:
                out.setdefault("msf_amount_inr_cr", _f(r[4]))
                out.setdefault("msf_rate_pct", _f(r[5]))
            elif label.startswith("4. SDF") and len(r) == 6 and r[4]:
                out.setdefault("sdf_amount_inr_cr", _f(r[4]))
                out.setdefault("sdf_rate_pct", _f(r[5]))
            elif label.startswith("5. Net liquidity injected from today"):
                vals = [c for c in r[1:] if c]
                if vals:
                    out["net_liquidity_today_inr_cr"] = _f(vals[-1])
            elif label.startswith("F. Net liquidity injected (outstanding including today"):
                vals = [c for c in r[1:] if c]
                if vals:
                    out["net_liquidity_total_inr_cr"] = _f(vals[-1])
            elif label.startswith("I. Net durable liquidity") and len(r) >= 3:
                try:
                    as_of = datetime.strptime(r[1], "%B %d, %Y").date()
                except ValueError:
                    as_of = None
                out["net_durable_liquidity"] = (_f(r[2]), as_of)
    out["segments"] = segments
    if not segments:
        raise ParseError("MMO release parsed but no overnight segment rows found")
    return out


_RATE_LINE = re.compile(r"(Policy Repo Rate|Standing Deposit Facility Rate|"
                        r"Marginal Standing Facility Rate|Bank Rate|Fixed Reverse Repo Rate)"
                        r"\s*:\s*([\d.]+)\s*%")

POLICY_SLUGS = {
    "Policy Repo Rate": "REPO",
    "Standing Deposit Facility Rate": "SDF",
    "Marginal Standing Facility Rate": "MSF",
    "Bank Rate": "BANK_RATE",
    "Fixed Reverse Repo Rate": "FIXED_REVERSE_REPO",
}


def parse_homepage_policy_rates(data: bytes) -> dict[str, float]:
    """Policy rates from the 'Current Rates' panel of rbi.org.in (rates in force when fetched)."""
    tree = lxml_html.fromstring(data)
    for bad in tree.xpath("//script|//style"):
        bad.drop_tree()
    text = " ".join(tree.text_content().split())
    found = {POLICY_SLUGS[k]: float(v) for k, v in _RATE_LINE.findall(text)}
    if "REPO" not in found:
        raise ParseError("Policy Repo Rate not found on RBI homepage")
    return found
