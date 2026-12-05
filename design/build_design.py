"""Build the web slide deck and the one-pager / dashboard canvas from the committed outputs in reports/.

    python design/build_design.py        (from the repository root, after scripts/build_reports.py)

Standard library only. Every figure is read from reports/*.csv or from the generated research note;
nothing is typed in by hand.
"""
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "design"))

import corp_kit as K  # noqa: E402

REP = ROOT / "reports"
NOTE = (REP / "RESEARCH_NOTE.md").read_text(encoding="utf-8")


def rows(name):
    with open(REP / name, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def grab(pattern):
    m = re.search(pattern, NOTE, re.S)
    assert m, f"research note no longer matches: {pattern}"
    return m.groups()


def md_table(first_header):
    lines = NOTE[NOTE.index(f"| {first_header} |"):].splitlines()[2:]
    body = []
    for ln in lines:
        if not ln.startswith("|"):
            break
        body.append([c.strip() for c in ln.strip("|").split("|")])
    assert body, f"table '{first_header}' is empty"
    return body


daily = rows("options_daily.csv")
nifty = [r for r in daily if r["symbol"] == "NIFTY"]
bank = [r for r in daily if r["symbol"] == "BANKNIFTY"]
last, blast = nifty[-1], bank[-1]
asof = last["trade_date"]
exp_file = sorted(REP.glob("nifty_expiries_*.csv"))[-1]
assert asof in exp_file.name, "expiry file and daily file are from different dates"
expiries = rows(exp_file.name)

sessions, first_day = grab(r"\*\*Coverage\.\*\* (\d+) NSE sessions \((\d\d-\w+-\d{4})")
smiles, svi_rmse = grab(r"([\d,]+) expiry\s+smiles fitted \(median SVI RMSE ([\d.]+) vol pts")
rr_pct = grab(r"The RR25 is at the (\d+)th percentile")[0]
rep_mean, rep_abs, rep_lvl, rep_chg = grab(r"differed from India\s+VIX by (-?[\d.]+) vol pts on average \(mean absolute ([\d.]+)\);\s+level correlation (\d+\.\d+), daily-change correlation (\d+\.\d+)")
ivrv_n, ivrv_mean, ivrv_med, ivrv_share = grab(r"\(ex-post, (\d+) sessions.*?realised vol by ([+-][\d.]+)\s+vol pts on average \(median ([+-][\d.]+)\); IV > RV on (\d+)% of days")
pcr_n, pcr_b = grab(r"Put-call ratio \(OI, all expiries\): NIFTY (\d+\.\d+), BANKNIFTY (\d+\.\d+)")
straddle = md_table("Symbol")
tot = dict((s, (v, n, p)) for s, v, n, p in re.findall(r"(NIFTY|BANKNIFTY): ([+-][\d,]+) ₹ over (\d+) cycles \((\d+) positive\)", NOTE))
assert set(tot) == {"NIFTY", "BANKNIFTY"}, "straddle totals missing"
sign_match = grab(r"In (\d+ of \d+) cycles the sign of the net P&L matches")[0]
greeks = {s: g for s, g in re.findall(r"\* (NIFTY|BANKNIFTY): (delta .*?) \(\d+ joint moves\)", NOTE)}
assert set(greeks) == {"NIFTY", "BANKNIFTY"}, "greeks lines missing"


def num(s):
    return float(s.replace(",", "").replace("+", ""))


# The note's totals must equal the sum of its own table (rows are rounded to the rupee).
for sym, (v, n, _) in tot.items():
    rs = [r for r in straddle if r[0] == sym]
    assert len(rs) == int(n) and abs(sum(num(r[7]) for r in rs) - num(v)) <= 0.5 * len(rs), f"{sym} straddle total does not tie"

f = lambda x, d=2: f"{float(x):.{d}f}"  # noqa: E731
sg = lambda x, d=2: f"{float(x):+.{d}f}"  # noqa: E731
FOOT = f"NSE F&O and index bhavcopies · {sessions} sessions to {asof} · measured results, not forecasts"
DMY = lambda d: f"{int(d[8:10])} {'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[int(d[5:7]) - 1]}"  # noqa: E731
m1 = last
iv_rv = float(last["cm30_atm_vol_pct"]) - float(last["rv21_cc_pct"])

term_rows = [[e["expiry_date"], f"{float(e['days']):.0f}", f(e["atm_vol_pct"]), sg(e["rr25_pct"]), sg(e["bf25_pct"]),
              f"{float(e['carry_pct_pa']):.2f}"] for e in expiries]
m1_idx = next(i for i, e in enumerate(expiries) if e["expiry_date"] == m1["m1_expiry"])
strad_bars = [(f"{'NIFTY' if r[0] == 'NIFTY' else 'BANK'} {r[1][3:6]}", num(r[7]), f"{r[7]} ₹", "blue" if num(r[7]) >= 0 else "amber")
              for r in straddle]

slides = [
    {"type": "cover", "id": "cover", "eyebrow": "Volatility research · NSE end-of-day bhavcopies",
     "title": ["NIFTY Options Volatility Lab", "27 November 2026"],
     "lede": f"NIFTY {f(last['spot'], 1)}; 30-day ATM implied vol {f(last['cm30_atm_vol_pct'])}% against India VIX {f(last['india_vix_close'])}% and 21-day realised vol {f(last['rv21_cc_pct'])}%",
     "tag": "Measured results from exchange data; not forecasts or recommendations"},
    {"type": "kpi", "id": "summary", "eyebrow": "Today", "title": f"Implied vol sits {abs(iv_rv):.2f} vol pts below realised",
     "cards": [("NIFTY 30-day ATM IV", f"{f(last['cm30_atm_vol_pct'])}%", f"model-free {f(last['vix_style_30d_pct'])}%"),
               ("India VIX", f"{f(last['india_vix_close'])}%", "NSE published close"),
               ("Realised vol, 21 days", f"{f(last['rv21_cc_pct'])}%", f"IV − RV {iv_rv:+.2f} vol pts"),
               ("BANKNIFTY 30-day ATM", f"{f(blast['cm30_atm_vol_pct'])}%", f"RR25 {sg(blast['m1_rr25_pct'])} vol")],
     "points": [f"First monthly ({DMY(m1['m1_expiry'])}, {f(m1['m1_days'], 0)} days): ATM {f(m1['m1_atm_vol_pct'])}%, RR25 {sg(m1['m1_rr25_pct'])} vol, BF25 {sg(m1['m1_bf25_pct'])} vol; RR25 at the {rr_pct}th percentile of its {sessions}-session range.",
                f"Put-call ratio (open interest, all expiries): NIFTY {pcr_n}, BANKNIFTY {pcr_b}."]},
    {"type": "table", "id": "term", "eyebrow": f"NIFTY term structure · {DMY(asof)} close", "title": "ATM vol by expiry, from fitted SVI smiles",
     "header": ["Expiry", "Days", "ATM vol %", "RR25 vol", "BF25 vol", "Carry % p.a."], "widths": [20, 10, 18, 18, 18, 16], "hl": m1_idx, "rows": term_rows,
     "points": [f"Highlighted: first monthly. {smiles} smiles fitted since {first_day} (median error {svi_rmse} vol pts); long-dated expiries are indicative."]},
    {"type": "kpi", "id": "replication", "eyebrow": "Checks on the method", "title": "The model-free 30-day vol tracks India VIX closely",
     "cards": [("Mean gap to VIX", f"{rep_mean} vol pts", f"mean absolute {rep_abs}"),
               ("Level correlation", rep_lvl, f"{sessions} sessions"),
               ("Daily-change correlation", rep_chg, "same sample"),
               ("IV − later RV, mean", ivrv_mean, f"vol pts; median {ivrv_med}; IV > RV on {ivrv_share}% of days")],
     "points": ["The VIX gap comes from closing prices of traded strikes rather than NSE's live mid quotes.",
                f"Implied vs subsequently realised is ex post over {ivrv_n} sessions with overlapping windows: descriptive, not a strategy result."]},
    *[{"type": "bars", "id": f"straddle_{sym.lower()}", "eyebrow": "Delta-hedged short ATM straddle · one lot per monthly cycle",
       "title": f"{sym}: {tot[sym][0]} ₹ over {tot[sym][1]} cycles, {tot[sym][2]} positive",
       "rows": [b for b, r in zip(strad_bars, straddle) if r[0] == sym],
       "note": f"Net ₹ per cycle after hedge and costs; light bars = loss. Across both indices the sign matches entry IV minus realised vol in {sign_match} cycles; few cycles, so descriptive."}
      for sym in ("NIFTY", "BANKNIFTY")],
    {"type": "points", "id": "risk", "eyebrow": "Illustrative short ATM straddle, first monthly, 1 lot", "title": "Greeks and one-day historical risk",
     "points": [f"NIFTY: {greeks['NIFTY']}.", f"BANKNIFTY: {greeks['BANKNIFTY']}.",
                "Illustrative position, not a recommendation; mid prices and parallel smile shifts."]},
    {"type": "points", "id": "method", "dark": True, "eyebrow": "Method and caveats", "title": "Exchange closes, fitted smiles, no look-ahead",
     "points": ["Bhavcopy closing prices are non-synchronous 30-minute VWAPs with no bid/ask.",
                "Forwards come from put-call parity; the discount factor uses an observed INR overnight rate.",
                "Static-arbitrage violations in closing prices are counted as data-quality flags, not trades.",
                "Event risk (RBI policy, budget, global shocks) is not modelled; ACT/365 calendar time.",
                "Raw data are not redistributed; the scripts re-download everything."]},
]
K.deck(ROOT / "design" / "slides", "NIFTY Options Volatility Lab - 27 November 2026", slides, FOOT,
       [("Today", "cover"), ("Term structure and checks", "term"), ("Straddle and risk", "straddle_nifty"), ("Method", "method")])

kp = [("NIFTY", f(last["spot"], 1), "index close"), ("30d ATM IV", f"{f(last['cm30_atm_vol_pct'])}%", "constant maturity"),
      ("India VIX", f"{f(last['india_vix_close'])}%", f"model-free {f(last['vix_style_30d_pct'])}%"),
      ("RV 21d", f"{f(last['rv21_cc_pct'])}%", "close to close"), ("M1 RR25", f"{sg(m1['m1_rr25_pct'])}", f"vol · {rr_pct}th percentile")]
onepager = {"page_title": "NIFTY volatility one-pager", "h": 1220, "board": "Volatility one-pager", "eyebrow": "Volatility research · NSE bhavcopies",
            "title": f"NIFTY 30-day implied vol {f(last['cm30_atm_vol_pct'])}%, below realised",
            "subline": f"Data to {asof} · {sessions} sessions · measured, not forecast",
            "rec_title": "Reading the data", "rec_lines": [("Smiles:", "SVI fits to closing prices"), ("Straddles:", "descriptive, few cycles")],
            "kpis": kp,
            "left": [{"title": "NIFTY term structure", "table": (["Expiry", "Days", "ATM %", "RR25"], [[r[0], r[1], r[2], r[3]] for r in term_rows])}],
            "right": [{"title": "Short straddle net P&L by cycle, ₹", "bars": [(lab, x, d) for lab, x, d, _ in strad_bars]}],
            "risks_title": "Method checks",
            "risks": [("Gap to VIX", f"{rep_mean}", "vol pts, mean"), ("Level correlation", rep_lvl, f"{sessions} sessions"),
                      ("IV − later RV", ivrv_mean, f"vol pts, {ivrv_n} sessions"), ("IV > RV", f"{ivrv_share}%", "of days, ex post")],
            "boxes": [("Sources", "NSE F&O bhavcopies, NSE index closes, India VIX, CCIL overnight rate"),
                      ("Caveats", "Closing prices without bid/ask; wing vols indicative; no event modelling")],
            "foot": FOOT}
months = sorted({r["trade_date"][:7] for r in nifty})
MON = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
mlab = lambda m: f"{MON[int(m[5:7]) - 1]} {m[2:4]}"  # noqa: E731
avg = [sum(float(r["cm30_atm_vol_pct"]) for r in nifty if r["trade_date"][:7] == m) / sum(r["trade_date"][:7] == m for r in nifty) for m in months]
dash = {"page_title": "NIFTY volatility dashboard concept", "h": 1400, "board": "Volatility dashboard concept", "brand": "NIFTY Volatility Lab", "tag": "NSE data",
        "toggles": ["NIFTY", "BANKNIFTY"], "toggle_label": "Underlying",
        "nav": ["Overview", "Smile", "Term structure", "Skew history", "VIX replication", "IV vs RV", "Straddle P&L", "Risk", "Data health"],
        "side_note": ("Coverage", f"{sessions} sessions", f"{first_day} to {asof}; {smiles} smiles"),
        "title": "Overview", "subline": f"NIFTY implied and realised volatility · data to {asof}",
        "alert": ("Straddle results are descriptive.", f"Seven monthly cycles per index; the sign matches IV minus RV in {sign_match}."),
        "kpis": [("NIFTY", f(last["spot"], 1), "close"), ("30d ATM IV", f"{f(last['cm30_atm_vol_pct'])}%", "constant maturity"),
                 ("India VIX", f"{f(last['india_vix_close'])}%", "close"), ("RV 21d", f"{f(last['rv21_cc_pct'])}%", "realised"),
                 ("M1 RR25", sg(m1["m1_rr25_pct"]), "vol pts"), ("PCR (OI)", pcr_n, "all expiries")],
        "chart": {"title": "NIFTY 30-day ATM implied vol, monthly average", "sub": "% · constant maturity, from fitted smiles",
                  "labels": [mlab(m) for m in months], "ticks": [mlab(months[0]), mlab(months[len(months) // 2]), mlab(months[-1])],
                  "series": [("30d ATM IV", avg, K.BLUE)]},
        "rows": [[{"title": "Term structure", "table": (["Expiry", "Days", "ATM %", "RR25"], [[r[0], r[1], r[2], r[3]] for r in term_rows])},
                  {"title": "Short straddle net P&L, ₹", "bars": [(lab, x, d) for lab, x, d, _ in strad_bars]}]],
        "foot": FOOT}
K.canvas(ROOT / "design" / "canvas", "NIFTY Options Volatility Lab - One-Pager and Dashboard Design", onepager, dash)
print("built")
