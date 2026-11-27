"""SYNTHETIC TEST FIXTURES — never market data.

Every generator here produces bytes in the *layout* of an official source file, with values
computed from known parameters so tests can check that parsers and analytics recover them.
They are generated on the fly inside tests (nothing is written to ``data/``), and every row
loaded from them carries ``source = "SYNTHETIC_TEST_FIXTURE"``.
"""

from __future__ import annotations

import io
import math
import zipfile
from datetime import date, timedelta

import numpy as np

from nifty_vol_lab.pricing import reference as bs

MARKER = "SYNTHETIC TEST FIXTURE - NOT MARKET DATA"

UDIFF_HEADER = (
    "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,"
    "FininstrmActlXpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,"
    "PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,"
    "TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4"
)

#: Known parameters used to generate the synthetic option chain.
SPOT = 20000.0
CARRY = 0.05  # forward = spot * exp(CARRY * T)
RATE = 0.06  # discount rate used to price the fixtures
LOT = 50


def smile_vol(k: float) -> float:
    """Synthetic smile: σ(k) = 0.16 − 0.10 k + 0.40 k²  (k = ln K/F)."""
    return 0.16 - 0.10 * k + 0.40 * k * k


def _zip(name: str, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(name, text)
    return buf.getvalue()


def fo_bhavcopy(
    trade_date: date,
    expiries_days: tuple[int, ...] = (7, 28, 63),
    symbol: str = "NIFTY",
    spot: float = SPOT,
) -> bytes:
    """Index options + futures priced with Black-76 on the synthetic smile."""
    rows = []
    td = trade_date.isoformat()
    for days in expiries_days:
        exp = trade_date + timedelta(days=days)
        T = days / 365
        F = spot * math.exp(CARRY * T)
        df = math.exp(-RATE * T)
        rows.append(
            f"{td},{td},FO,NSE,IDF,1,,{symbol},,{exp},{exp},,,{symbol}FUT,0,0,0,"
            f"{F:.2f},{F:.2f},{F:.2f},{spot:.2f},{F:.2f},{LOT * 1000},0,500,1,10,F1,{LOT},"
            ",,,,"
        )
        for K in np.arange(round(spot * 0.85, -2), spot * 1.15, 100.0):
            k = math.log(K / F)
            sig = smile_vol(k)
            for cp, ot in ((1, "CE"), (-1, "PE")):
                px = float(bs.black76_price(F, K, T, sig, df, cp))
                if px < 0.05:
                    continue
                vol = 100
                rows.append(
                    f"{td},{td},FO,NSE,IDO,2,,{symbol},,{exp},{exp},{K:.2f},{ot},"
                    f"{symbol}{ot},{px:.4f},{px:.4f},{px:.4f},{px:.4f},{px:.4f},{px:.4f},"
                    f"{spot:.2f},{px:.4f},{LOT * 20},0,{vol},1,5,F1,{LOT},,,,,"
                )
    # one untraded far strike with a theoretical settlement price
    exp = trade_date + timedelta(days=expiries_days[0])
    rows.append(
        f"{td},{td},FO,NSE,IDO,3,,{symbol},,{exp},{exp},{spot * 1.5:.2f},CE,X,0,0,0,"
        f"0.05,0.05,0.05,{spot:.2f},0.01,{LOT},0,0,0,0,F1,{LOT},,,,,"
    )
    return _zip(f"SYNTHETIC_FO_{trade_date:%Y%m%d}.csv", "\n".join([UDIFF_HEADER, *rows]) + "\n")


def index_close(
    trade_date: date, nifty: float = SPOT, vix: float = 15.0, gsec: float = 2500.0
) -> bytes:
    d = trade_date.strftime("%d-%m-%Y")
    hdr = (
        "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,"
        "Closing Index Value,Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,"
        "Div Yield"
    )
    lines = [
        hdr,
        f"Nifty 50,{d},{nifty:.2f},{nifty * 1.01:.2f},{nifty * 0.99:.2f},{nifty:.2f},0,0,1,1,"
        "20,3,1.2",
        f"Nifty 50,{d},{nifty:.2f},{nifty * 1.01:.2f},{nifty * 0.99:.2f},{nifty:.2f},0,0,1,1,"
        "20,3,1.2",  # exact duplicate row (the parser must deduplicate and report it)
        f"Nifty Bank,{d},{nifty * 2:.2f},{nifty * 2.02:.2f},{nifty * 1.98:.2f},{nifty * 2:.2f},"
        "0,0,1,1,15,2,1",
        f"India VIX,{d},{vix:.2f},{vix + 1:.2f},{vix - 1:.2f},{vix:.2f},0,0,-,-,-,-,-",
        f"Nifty 4-8 yr G-Sec Index,{d},{gsec:.2f},{gsec:.2f},{gsec:.2f},{gsec:.2f},0,0,-,-,-,-,-",
        f"Nifty 15 yr and above G-Sec Index,{d},{gsec:.2f},{gsec:.2f},{gsec:.2f},{gsec:.2f},0,0,"
        "-,-,-,-,-",
    ]
    return ("\n".join(lines) + "\n").encode()


def _html_table(header: list[str], rows: list[list[str]]) -> str:
    th = "".join(f"<th>{h}</th>" for h in header)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{th}</tr>{body}</table>"


def _page(inner: str) -> bytes:
    return f"<!doctype html><html><body><!-- {MARKER} -->{inner}</body></html>".encode()


#: Synthetic NSS parameters (percent / years).
NSS = {"beta0": 7.0, "beta1": -1.5, "beta2": 2.0, "beta3": 1.0, "tau1": 5.0, "tau2": 1.5}


def ccil_zcyc(d1: date, d0: date, dash_dates: bool = False) -> bytes:
    def fmt(d: date) -> str:
        return d.strftime("%d-%m-%Y") if dash_dates else f"{d.isoformat()} 00:00:00.0"

    rows = [
        [fmt(d1), "7.0100", "-1.5000", "2.0000", "1.0000", "5.0000", "1.5000"],
        [fmt(d0), "7.0000", "-1.5000", "2.0000", "1.0000", "5.0000", "1.5000"],
    ]
    return _page(_html_table(["Date", "ß0", "ß1", "ß2", "ß3", "tau1", "tau2"], rows))


def ccil_tenor(d: date) -> bytes:
    ds = f"{d.isoformat()} 00:00:00.0"
    mat = (d + timedelta(days=91)).strftime("%d/%m/%Y")
    rows = [
        [ds, "91D", f"91 DTB ({mat})", "5.9000"],
        [ds, "9Y-10Y", f"7.00% GS {d.year + 10}", "7.1000"],
        [ds, "10Y", f"7.50% SYNTHETICSTATE SGS {d.year + 10}", "7.5500"],
    ]
    return _page(_html_table(["Date", "Tenor Bucket", "Security", "YTM (%)"], rows))


def ccil_money_market(d: date) -> bytes:
    ds = f"{d.isoformat()} 00:00:00.0"
    rows = [
        ["1", ds, "Call", "5.5", "5.6", "5.4", "5.5", "5.5000", "10000.00"],
        ["2", ds, "TREP", "5.4", "5.5", "5.3", "5.4", "5.4000", "500000.00"],
    ]
    return _page(
        _html_table(
            [
                "SR NO",
                "Date",
                "Type",
                "Open",
                "High",
                "Low",
                "Last Trade",
                "Wtd Avg",
                "Volume('Cr.)",
            ],
            rows,
        )
    )


def rbi_mmo(as_on: date) -> bytes:
    title = f"Money Market Operations as on {as_on:%B} {as_on.day}, {as_on.year}"
    mm = _html_table(
        ["Money Markets@", "Volume (One Leg)", "Weighted Average Rate", "Range"],
        [
            ["A. Overnight Segment (I+II+III+IV)", "6,00,000.00", "5.45", "5.00-5.80"],
            ["I. Call Money", "10,000.00", "5.55", "5.00-5.80"],
            ["II. Triparty Repo", "4,00,000.00", "5.40", "5.10-5.60"],
            ["III. Market Repo", "1,90,000.00", "5.50", "5.20-5.70"],
            ["IV. Repo in Corporate Bond", "0.00", "-", "-"],
        ],
    )
    laf = _html_table(
        [
            "RBI Operations@",
            "Auction Date",
            "Tenor (Days)",
            "Maturity Date",
            "Amount",
            "Current Rate / Cut off Rate",
        ],
        [
            ["3. MSF#", "x", "1", "y", "1,000.00", "5.75"],
            ["4. SDFΔ#", "x", "1", "y", "1,00,000.00", "5.25"],
            [
                "5. Net liquidity injected from today's operations [injection (+)/absorption (-)]*",
                "",
                "",
                "",
                "-99,000.00",
                "",
            ],
        ],
    )
    tail = _html_table(
        ["Reserve Position@", "Date", "Amount"],
        [
            [
                "F. Net liquidity injected (outstanding including today's operations) "
                "[injection (+)/absorption (-)]*",
                "",
                "-50,000.00",
            ],
            [
                "I. Net durable liquidity [surplus (+)/deficit (-)] as on",
                f"{as_on:%B} 1, {as_on.year}",
                "3,00,000.00",
            ],
        ],
    )
    return _page(f"<p>{title}</p>{mm}{laf}{tail}")


def rbi_home() -> bytes:
    return _page(
        "<div>Policy Repo Rate : 5.50% Standing Deposit Facility Rate : 5.25% "
        "Marginal Standing Facility Rate : 5.75% Bank Rate : 5.75%</div>"
    )
