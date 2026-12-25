"""Reusable enterprise dark-theme Plotly chart builders for Zippto Night Owl."""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from config import THEME


def apply_dark_theme(
    fig: go.Figure,
    title: str = "",
    height: int = 380,
    xaxis_title: str = "",
    yaxis_title: str = "",
    show_legend: bool = True,
) -> go.Figure:
    """Apply consistent navy/charcoal executive BI styling to any Plotly figure."""
    fig.update_layout(
        title=dict(text=title, font=dict(size=15, color=THEME["text_primary"], family="Inter, sans-serif"), x=0.01, xanchor="left") if title else None,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor=THEME["bg_secondary"],
        font=dict(color=THEME["text_secondary"], size=12, family="Inter, sans-serif"),
        height=height,
        margin=dict(l=48, r=24, t=48 if title else 24, b=44),
        showlegend=show_legend,
        legend=dict(
            bgcolor="rgba(0,0,0,0)",
            bordercolor="rgba(0,0,0,0)",
            font=dict(color=THEME["text_secondary"], size=11),
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1.0,
        ),
        hoverlabel=dict(
            bgcolor=THEME["bg_card"],
            bordercolor=THEME["border"],
            font=dict(color=THEME["text_primary"], size=12),
        ),
    )
    fig.update_xaxes(
        title_text=xaxis_title,
        gridcolor="rgba(36, 53, 84, 0.45)",
        zerolinecolor=THEME["border"],
        linecolor=THEME["border"],
        tickfont=dict(color=THEME["text_secondary"]),
    )
    fig.update_yaxes(
        title_text=yaxis_title,
        gridcolor="rgba(36, 53, 84, 0.45)",
        zerolinecolor=THEME["border"],
        linecolor=THEME["border"],
        tickfont=dict(color=THEME["text_secondary"]),
    )
    return fig


def make_waterfall_chart(wf_df: pd.DataFrame, title: str = "GMV to Contribution Margin Waterfall (₹)") -> go.Figure:
    """Create executive financial waterfall chart."""
    fig = go.Figure(
        go.Waterfall(
            orientation="v",
            measure=wf_df["measure"].tolist(),
            x=wf_df["step"].tolist(),
            y=wf_df["amount"].tolist(),
            text=[f"₹{v/1e5:,.1f}L" if abs(v) >= 1e5 else f"₹{v:,.0f}" for v in wf_df["amount"]],
            textposition="outside",
            textfont=dict(color=THEME["text_primary"], size=11),
            connector=dict(line=dict(color=THEME["border"], width=1.2, dash="dot")),
            increasing=dict(marker=dict(color=THEME["emerald"])),
            decreasing=dict(marker=dict(color=THEME["red"])),
            totals=dict(marker=dict(color=THEME["blue"])),
            hovertemplate="<b>%{x}</b><br>Amount: ₹%{y:,.0f}<extra></extra>",
        )
    )
    return apply_dark_theme(fig, title=title, height=430, yaxis_title="INR (₹)", show_legend=False)


def make_hourly_cm_chart(hourly_df: pd.DataFrame, title: str = "Contribution Margin per Order by Hour (IST)") -> go.Figure:
    """Bar chart of CM/order by hour, colored green (positive) vs red (negative)."""
    colors = [THEME["emerald"] if v >= 0 else THEME["red"] for v in hourly_df["cm_per_order"]]
    fig = go.Figure(
        go.Bar(
            x=[f"{int(h):02d}:00" for h in hourly_df["hour"]],
            y=hourly_df["cm_per_order"],
            marker_color=colors,
            text=[f"₹{v:,.0f}" for v in hourly_df["cm_per_order"]],
            textposition="outside",
            textfont=dict(size=10, color=THEME["text_primary"]),
            customdata=np.stack(
                [hourly_df["period"], hourly_df["orders"], hourly_df["avg_net_revenue"], hourly_df["avg_rider_cost"], hourly_df["avg_store_cost"]],
                axis=-1,
            ),
            hovertemplate=(
                "<b>%{x} IST (%{customdata[0]})</b><br>"
                "CM/Order: ₹%{y:,.2f}<br>"
                "Orders: %{customdata[1]:,}<br>"
                "Avg Net Rev: ₹%{customdata[2]:,.2f}<br>"
                "Avg Rider Cost: ₹%{customdata[3]:,.2f}<br>"
                "Avg Store Cost: ₹%{customdata[4]:,.2f}<extra></extra>"
            ),
        )
    )
    fig.add_hline(y=0, line_color=THEME["text_secondary"], line_width=1.2)
    return apply_dark_theme(fig, title=title, height=400, xaxis_title="Hour of Day (IST)", yaxis_title="CM per Order (₹)", show_legend=False)


def make_weekly_trend_chart(weekly_df: pd.DataFrame, metric: str = "orders", title: str = "Weekly Orders: Night vs Day") -> go.Figure:
    """Stacked/grouped line chart of weekly business performance."""
    fig = go.Figure()
    color_map = {"Day": THEME["blue"], "Night": THEME["violet"]}
    for period in ["Day", "Night"]:
        sub = weekly_df[weekly_df["period"] == period].sort_values("week_num")
        if sub.empty:
            continue
        fig.add_trace(
            go.Scatter(
                x=[f"W{int(w)}" for w in sub["week_num"]],
                y=sub[metric],
                mode="lines+markers",
                name=period,
                line=dict(color=color_map[period], width=2.8),
                marker=dict(size=7),
                hovertemplate=f"<b>%{{x}} ({period})</b><br>{metric}: %{{y:,.2f}}<extra></extra>",
            )
        )
    # Mark night delivery launch at W9 if pre-launch and post-launch weeks are both visible.
    # Use add_shape + add_annotation instead of add_vline so categorical string x-axes never raise TypeError.
    if weekly_df["week_num"].min() <= 8 and weekly_df["week_num"].max() >= 9:
        fig.add_shape(
            type="line",
            x0="W9",
            x1="W9",
            y0=0,
            y1=1,
            yref="paper",
            line=dict(color=THEME["amber"], width=1.6, dash="dash"),
        )
        fig.add_annotation(
            x="W9",
            y=1.0,
            yref="paper",
            text="Night Launch (Sep 28)",
            showarrow=False,
            xanchor="left",
            yanchor="bottom",
            xshift=4,
            font=dict(color=THEME["amber"], size=11),
        )
    return apply_dark_theme(fig, title=title, height=370, xaxis_title="Week")


def make_city_comparison_bar(
    df: pd.DataFrame,
    y_col: str,
    title: str,
    yaxis_title: str = "",
    color_by_sign: bool = False,
    text_fmt: str = "{:,.2f}",
) -> go.Figure:
    """Horizontal or vertical bar chart comparing the four cities."""
    if color_by_sign:
        colors = [THEME["emerald"] if v >= 0 else THEME["red"] for v in df[y_col]]
    else:
        palette = [THEME["blue"], THEME["cyan"], THEME["violet"], THEME["amber"]]
        colors = [palette[i % len(palette)] for i in range(len(df))]
    fig = go.Figure(
        go.Bar(
            x=df["city"],
            y=df[y_col],
            marker_color=colors,
            text=[text_fmt.format(v) for v in df[y_col]],
            textposition="outside",
            textfont=dict(color=THEME["text_primary"], size=11),
            hovertemplate="<b>%{x}</b><br>" + yaxis_title + ": %{y:,.2f}<extra></extra>",
        )
    )
    if color_by_sign:
        fig.add_hline(y=0, line_color=THEME["text_secondary"], line_width=1)
    return apply_dark_theme(fig, title=title, height=360, yaxis_title=yaxis_title, show_legend=False)


def make_novelty_chart(weekly_exp_df: pd.DataFrame) -> go.Figure:
    """Plot weekly free-delivery lift % with 95% confidence band showing novelty decay."""
    fig = go.Figure()
    x_vals = weekly_exp_df["week_label"].tolist()
    fig.add_trace(
        go.Scatter(
            x=x_vals + x_vals[::-1],
            y=weekly_exp_df["lift_ci_high"].tolist() + weekly_exp_df["lift_ci_low"].tolist()[::-1],
            fill="toself",
            fillcolor="rgba(16, 185, 129, 0.16)",
            line=dict(color="rgba(0,0,0,0)"),
            name="95% CI Band",
            hoverinfo="skip",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=x_vals,
            y=weekly_exp_df["lift_pct"],
            mode="lines+markers+text",
            name="Weekly Lift (%)",
            text=[f"{v:+.1f}%" for v in weekly_exp_df["lift_pct"]],
            textposition="top center",
            textfont=dict(color=THEME["text_primary"], size=11),
            line=dict(color=THEME["emerald"], width=3),
            marker=dict(size=8, color=THEME["emerald"]),
            hovertemplate=(
                "<b>%{x}</b><br>Lift vs Control: %{y:+.2f}%<extra></extra>"
            ),
        )
    )
    fig.add_hline(y=0, line_dash="dash", line_color=THEME["red"], annotation_text="Zero Lift", annotation_font=dict(color=THEME["red"]))
    return apply_dark_theme(fig, title="Weekly Free-Delivery Lift Decay (Novelty Effect, 95% CI)", height=390, xaxis_title="Post-Launch Week", yaxis_title="Lift in Night Orders / User (%)")


def make_cohort_heatmap(cohort_retention: pd.DataFrame) -> go.Figure:
    """Create cohort retention heatmap for weekly night cohorts."""
    fig = go.Figure(
        data=go.Heatmap(
            z=cohort_retention.values,
            x=[f"Wk +{int(c)}" for c in cohort_retention.columns],
            y=[f"Cohort W{int(r)}" for r in cohort_retention.index],
            colorscale=[[0.0, "#111B2E"], [0.35, "#1D4ED8"], [0.7, "#06B6D4"], [1.0, "#10B981"]],
            text=[[f"{v:.1f}%" if pd.notna(v) and v > 0 else "" for v in row] for row in cohort_retention.values],
            texttemplate="%{text}",
            textfont=dict(size=10, color="#F8FAFC"),
            hovertemplate="<b>%{y} — %{x}</b><br>Retention: %{z:.1f}%<extra></extra>",
            colorbar=dict(title="Retention %", tickfont=dict(color=THEME["text_secondary"])),
        )
    )
    return apply_dark_theme(fig, title="Weekly Night Customer Cohort Retention (%)", height=360, show_legend=False)


def make_forecast_chart(history_df: pd.DataFrame, eval_df: pd.DataFrame, forecast_df: pd.DataFrame) -> go.Figure:
    """Plot historical night orders, holdout test predictions, and 4-week forecast with 95% PI."""
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=history_df["ds"],
            y=history_df["night_orders"],
            mode="lines+markers",
            name="Actual Night Orders",
            line=dict(color=THEME["blue"], width=2.2),
            marker=dict(size=4),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=eval_df["ds"],
            y=eval_df["model_pred"],
            mode="lines",
            name="Backtest (Holt-Winters)",
            line=dict(color=THEME["amber"], width=2, dash="dot"),
        )
    )
    # 95% prediction interval band
    fx = forecast_df["ds"].tolist()
    fig.add_trace(
        go.Scatter(
            x=fx + fx[::-1],
            y=forecast_df["ci_high"].tolist() + forecast_df["ci_low"].tolist()[::-1],
            fill="toself",
            fillcolor="rgba(16, 185, 129, 0.18)",
            line=dict(color="rgba(0,0,0,0)"),
            name="95% Prediction Interval",
            hoverinfo="skip",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=forecast_df["ds"],
            y=forecast_df["model_pred"],
            mode="lines+markers",
            name="4-Week Forecast (HW)",
            line=dict(color=THEME["emerald"], width=2.6),
            marker=dict(size=4),
        )
    )
    fig.add_trace(
        go.Scatter(
            x=forecast_df["ds"],
            y=forecast_df["baseline_pred"],
            mode="lines",
            name="Baseline (Seasonal Naive)",
            line=dict(color=THEME["text_secondary"], width=1.6, dash="dash"),
        )
    )
    return apply_dark_theme(fig, title="Daily Night Demand: History, Backtest & 4-Week Forecast", height=420, xaxis_title="Date (IST)", yaxis_title="Delivered Night Orders")
