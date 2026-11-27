"""Shared Streamlit building blocks: page chrome, KPI strip, freshness banner, data-quality
and methodology sections, exports. Layout only — no calculations happen here."""

from __future__ import annotations

import html
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from nifty_vol_lab.calendars import IST, now_ist

_CSS = """
<style>
.block-container {padding-top: 1.2rem; padding-bottom: 2rem; max-width: 1500px;}
h1 {font-size: 1.35rem !important; font-weight: 600 !important; margin-bottom: 0 !important;}
h2 {font-size: 1.05rem !important; font-weight: 600 !important; margin-top: 0.6rem !important;}
h3 {font-size: 0.95rem !important; font-weight: 600 !important;}
.mdl-sub {color: rgba(140,150,160,1); font-size: 0.82rem; margin-bottom: 0.4rem;}
.mdl-fresh {font-size: 0.80rem; padding: 6px 10px; border-left: 3px solid #4C9BE8;
            background: rgba(76,155,232,0.08); margin: 4px 0 10px 0;
            font-variant-numeric: tabular-nums;}
.mdl-fresh.stale {border-left-color: #E69F00; background: rgba(230,159,0,0.10);}
.mdl-kpis {display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
           gap: 1px; background: rgba(128,128,128,0.25); border: 1px solid rgba(128,128,128,0.25);
           margin-bottom: 10px;}
.mdl-kpi {background: var(--background-color, #0e1117); padding: 6px 9px;}
.mdl-kpi .l {font-size: 0.70rem; color: rgba(140,150,160,1); text-transform: uppercase;
             letter-spacing: 0.03em; white-space: nowrap; overflow: hidden;
             text-overflow: ellipsis;}
.mdl-kpi .v {font-size: 1.02rem; font-weight: 600; font-variant-numeric: tabular-nums;}
.mdl-kpi .d {font-size: 0.72rem; font-variant-numeric: tabular-nums; color: rgba(140,150,160,1);}
.mdl-kpi .d.pos {color: #56B4A9;} .mdl-kpi .d.neg {color: #D55E00;}
.mdl-note {font-size: 0.78rem; color: rgba(140,150,160,1);}
div[data-testid="stDataFrame"] {font-variant-numeric: tabular-nums;}
</style>
"""


@dataclass(frozen=True)
class KPI:
    label: str
    value: str
    delta: str = ""
    sign: int = 0  # +1 green, −1 red, 0 neutral
    help: str = ""


def page_setup(title: str, subtitle: str) -> None:
    st.set_page_config(page_title=title, layout="wide", initial_sidebar_state="collapsed")
    st.markdown(_CSS, unsafe_allow_html=True)
    st.markdown(f"# {html.escape(title)}")
    st.markdown(f"<div class='mdl-sub'>{html.escape(subtitle)}</div>", unsafe_allow_html=True)


def kpi_strip(items: Sequence[KPI]) -> None:
    cells = []
    for k in items:
        cls = "pos" if k.sign > 0 else ("neg" if k.sign < 0 else "")
        title = f" title='{html.escape(k.help)}'" if k.help else ""
        cells.append(
            f"<div class='mdl-kpi'{title}><div class='l'>{html.escape(k.label)}</div>"
            f"<div class='v'>{html.escape(k.value)}</div>"
            f"<div class='d {cls}'>{html.escape(k.delta)}</div></div>"
        )
    st.markdown(f"<div class='mdl-kpis'>{''.join(cells)}</div>", unsafe_allow_html=True)


def freshness_banner(
    rows: Sequence[tuple[str, date | None, datetime | None]], stale_after_days: int = 4
) -> None:
    """One line per source: last observation date and last successful retrieval (IST).

    This is end-of-day / snapshot data. There is deliberately no 'live' indicator.
    """
    today = now_ist().date()
    parts, stale = [], False
    for name, last_obs, last_ret in rows:
        if last_obs is None:
            parts.append(f"<b>{html.escape(name)}</b>: no data loaded")
            stale = True
            continue
        age = (today - last_obs).days
        stale |= age > stale_after_days
        ret = (
            last_ret.astimezone(IST).strftime("%d-%b %H:%M IST") if last_ret is not None else "n/a"
        )
        parts.append(
            f"<b>{html.escape(name)}</b>: data as of {last_obs:%d-%b-%Y} "
            f"({age}d old) · retrieved {ret}"
        )
    cls = "mdl-fresh stale" if stale else "mdl-fresh"
    st.markdown(
        f"<div class='{cls}'>End-of-day research data — not a live feed. "
        f"{' &nbsp;|&nbsp; '.join(parts)}</div>",
        unsafe_allow_html=True,
    )


def note(text: str) -> None:
    st.markdown(f"<div class='mdl-note'>{html.escape(text)}</div>", unsafe_allow_html=True)


def chart(fig: object, key: str | None = None) -> None:
    st.plotly_chart(
        fig,
        theme="streamlit",
        width="stretch",
        key=key,
        config={"displaylogo": False, "toImageButtonOptions": {"format": "png", "scale": 2}},
    )


def download_csv(df: pd.DataFrame, label: str, filename: str, key: str | None = None) -> None:
    st.download_button(
        label,
        df.to_csv(index=True).encode("utf-8"),
        file_name=filename,
        mime="text/csv",
        key=key or filename,
    )


def markdown_file(path: Path, missing: str = "Document not found.") -> None:
    if path.is_file():
        st.markdown(path.read_text(encoding="utf-8"))
    else:
        st.info(missing)


def data_quality_section(
    fetch_summary: pd.DataFrame,
    validation: pd.DataFrame,
    freshness: pd.DataFrame,
    raw_files: pd.DataFrame,
) -> None:
    """Standard data-quality / provenance panel."""
    c1, c2 = st.columns([1, 1])
    with c1:
        st.markdown("### Fetch outcomes by dataset")
        st.dataframe(fetch_summary, width="stretch", hide_index=True)
        note(
            "not_published = the source had no file for that weekday (exchange holiday or "
            "not yet released). These dates are excluded from the trading calendar."
        )
    with c2:
        st.markdown("### Validation issues (latest load per check)")
        if validation.empty:
            st.success("No validation issues recorded.")
        else:
            st.dataframe(validation, width="stretch", hide_index=True, height=260)
    st.markdown("### Series freshness")
    st.dataframe(freshness, width="stretch", hide_index=True, height=240)
    with st.expander("Raw source files (immutable, content-addressed)"):
        st.dataframe(raw_files, width="stretch", hide_index=True, height=300)
