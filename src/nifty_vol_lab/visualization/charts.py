"""Plotly chart builders with one restrained house style.

Charts are rendered with ``st.plotly_chart(fig, theme="streamlit")`` so they follow the
dashboard's light / dark theme; the colourway and typography below are theme-neutral.
Every axis title carries its unit.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd
import plotly.graph_objects as go

# Corporate palette: navy and blue first; amber and red also differ in lightness, not hue alone.
PALETTE = ["#1F5AA6", "#D97706", "#0A2540", "#7F9CC2", "#B42318", "#5E6878", "#A9C1E0", "#2F855A"]
POS = "#1F5AA6"
NEG = "#B42318"
GRID = "rgba(128,128,128,0.18)"


def base_layout(
    fig: go.Figure,
    title: str | None = None,
    y_title: str | None = None,
    x_title: str | None = None,
    height: int = 340,
    legend: bool = True,
) -> go.Figure:
    """House style: legend below the plot, title anchored to the plot area."""
    many = len(fig.data) > 4
    # Legend always below the plot: dashboard columns are narrow, and a top legend collides
    # with the title even with two entries.
    legend_cfg = {"orientation": "h", "yanchor": "top", "y": -0.16, "xanchor": "left", "x": 0}
    fig.update_layout(
        title={"text": title, "x": 0, "xref": "paper", "xanchor": "left", "font": {"size": 13}}
        if title
        else None,
        height=height + ((40 if many else 20) if legend else 0),
        margin={"l": 8, "r": 8, "t": 36 if title else 8, "b": 8},
        colorway=PALETTE,
        font={"family": "Inter, Segoe UI, Roboto, sans-serif", "size": 11},
        hovermode="x unified",
        showlegend=legend,
        legend={**legend_cfg, "font": {"size": 10}, "bgcolor": "rgba(0,0,0,0)"},
    )
    fig.update_xaxes(
        title_text=x_title, showgrid=True, gridcolor=GRID, zeroline=False, title_font={"size": 11}
    )
    fig.update_yaxes(
        title_text=y_title, showgrid=True, gridcolor=GRID, zeroline=False, title_font={"size": 11}
    )
    return fig


def lines(
    df: pd.DataFrame,
    title: str | None,
    y_title: str,
    columns: Sequence[str] | None = None,
    names: dict[str, str] | None = None,
    height: int = 320,
    hover_fmt: str = ".2f",
    x_title: str | None = None,
) -> go.Figure:
    fig = go.Figure()
    cols = list(columns or df.columns)
    for c in cols:
        fig.add_trace(
            go.Scatter(
                x=df.index,
                y=df[c],
                mode="lines",
                name=(names or {}).get(c, c),
                hovertemplate=f"%{{y:{hover_fmt}}}",
                connectgaps=False,
                line={"width": 1.6},
            )
        )
    return base_layout(fig, title, y_title, x_title, height)


def bars(
    x: Sequence[object],
    y: Sequence[float],
    title: str | None,
    y_title: str,
    signed_colors: bool = True,
    height: int = 300,
    x_title: str | None = None,
    hover_fmt: str = ",.0f",
) -> go.Figure:
    yv = np.asarray(y, dtype=float)
    colors = [POS if v >= 0 else NEG for v in yv] if signed_colors else PALETTE[0]
    fig = go.Figure(
        go.Bar(
            x=list(x), y=yv, marker_color=colors, hovertemplate=f"%{{y:{hover_fmt}}}<extra></extra>"
        )
    )
    return base_layout(fig, title, y_title, x_title, height, legend=False)


def curve(
    tenors: Sequence[float],
    series: dict[str, Sequence[float]],
    title: str | None,
    y_title: str = "Yield (%)",
    markers: dict[str, pd.DataFrame] | None = None,
    height: int = 360,
) -> go.Figure:
    """Yield-curve plot: smooth model curves plus optional market points (x = years)."""
    fig = go.Figure()
    for name, ys in series.items():
        fig.add_trace(
            go.Scatter(
                x=list(tenors),
                y=list(ys),
                mode="lines",
                name=name,
                line={"width": 2},
                hovertemplate="%{x:.2f}y: %{y:.3f}%",
            )
        )
    for name, pts in (markers or {}).items():
        fig.add_trace(
            go.Scatter(
                x=pts["x"],
                y=pts["y"],
                mode="markers",
                name=name,
                text=pts.get("label"),
                marker={"size": 8, "symbol": "diamond"},
                hovertemplate="%{text}<br>%{x:.2f}y: %{y:.3f}%<extra></extra>",
            )
        )
    fig = base_layout(fig, title, y_title, "Maturity (years)", height)
    fig.update_layout(hovermode="closest")
    return fig


def smile(
    points: pd.DataFrame,
    fitted: dict[str, tuple[np.ndarray, np.ndarray]] | None,
    title: str | None,
    x: str = "log_moneyness",
    height: int = 380,
) -> go.Figure:
    """Implied-vol smile: market points per expiry + fitted SVI lines (vol in %)."""
    fig = go.Figure()
    for i, (label, g) in enumerate(points.groupby("label", sort=False)):
        col = PALETTE[i % len(PALETTE)]
        fig.add_trace(
            go.Scatter(
                x=g[x],
                y=g["iv"] * 100,
                mode="markers",
                name=str(label),
                legendgroup=str(label),
                marker={"size": 5, "color": col, "opacity": 0.75},
                customdata=np.column_stack(
                    [g["strike"], g["option_type"], g["price"], g["volume_contracts"]]
                ),
                hovertemplate="K=%{customdata[0]:,.0f} %{customdata[1]}<br>px=%{customdata[2]:.2f}"
                "<br>IV=%{y:.2f}%<br>vol=%{customdata[3]:,.0f} ctr<extra></extra>",
            )
        )
        if fitted and str(label) in fitted:
            kx, vy = fitted[str(label)]
            fig.add_trace(
                go.Scatter(
                    x=kx,
                    y=vy,
                    mode="lines",
                    legendgroup=str(label),
                    showlegend=False,
                    line={"color": col, "width": 1.6},
                    hoverinfo="skip",
                )
            )
    xt = "Log-moneyness ln(K/F)" if x == "log_moneyness" else "Forward delta"
    fig = base_layout(fig, title, "Implied volatility (% p.a.)", xt, height)
    fig.update_layout(hovermode="closest")
    return fig


def heatmap(
    z: pd.DataFrame,
    title: str | None,
    z_title: str,
    x_title: str,
    y_title: str,
    height: int = 360,
    fmt: str = ".2f",
    diverging: bool = False,
) -> go.Figure:
    fig = go.Figure(
        go.Heatmap(
            z=z.to_numpy(),
            x=[str(c) for c in z.columns],
            y=[str(i) for i in z.index],
            colorscale="RdBu_r" if diverging else "Viridis",
            zmid=0 if diverging else None,
            colorbar={"title": {"text": z_title, "side": "right"}, "thickness": 10},
            hovertemplate=f"%{{y}} / %{{x}}: %{{z:{fmt}}}<extra></extra>",
        )
    )
    return base_layout(fig, title, y_title, x_title, height, legend=False)


def surface3d(
    k: np.ndarray, days: np.ndarray, vol_pct: np.ndarray, title: str | None, height: int = 460
) -> go.Figure:
    fig = go.Figure(
        go.Surface(
            x=k,
            y=days,
            z=vol_pct,
            colorscale="Viridis",
            showscale=True,
            colorbar={"title": {"text": "IV %"}, "thickness": 10},
            hovertemplate="k=%{x:.3f}<br>%{y:.0f}d<br>IV=%{z:.2f}%<extra></extra>",
        )
    )
    fig.update_layout(
        scene={
            "xaxis_title": "ln(K/F)",
            "yaxis_title": "Days to expiry",
            "zaxis_title": "IV (% p.a.)",
        },
        height=height,
        margin={"l": 0, "r": 0, "t": 30 if title else 0, "b": 0},
        title={"text": title, "x": 0, "font": {"size": 13}} if title else None,
    )
    return fig


def add_hline(fig: go.Figure, y: float, label: str, dash: str = "dot") -> go.Figure:
    fig.add_hline(
        y=y,
        line_dash=dash,
        line_width=1,
        line_color="#5E6878",
        annotation_text=label,
        annotation_position="top left",
        annotation_font_size=10,
    )
    return fig
