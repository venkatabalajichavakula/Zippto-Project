"""Reusable executive UI components: KPI cards, section headers, INR formatting."""
from __future__ import annotations

from typing import Optional

import pandas as pd
import streamlit as st

from config import THEME


def fmt_inr(val: float, decimals: int = 0) -> str:
    """Format INR values cleanly with Cr/L shorthand for large figures."""
    if pd.isna(val):
        return "—"
    sign = "-" if val < 0 else ""
    av = abs(val)
    if av >= 1e7:
        return f"{sign}₹{av / 1e7:.2f} Cr"
    if av >= 1e5:
        return f"{sign}₹{av / 1e5:.2f} L"
    return f"{sign}₹{av:,.{decimals}f}"


def fmt_inr_exact(val: float, decimals: int = 2) -> str:
    if pd.isna(val):
        return "—"
    sign = "-" if val < 0 else ""
    return f"{sign}₹{abs(val):,.{decimals}f}"


def render_kpi_card(
    label: str,
    value: str,
    delta: Optional[str] = None,
    tone: str = "neutral",  # 'positive', 'negative', 'warning', 'neutral'
    subtitle: Optional[str] = None,
) -> None:
    """Render a crisp dark executive KPI card."""
    accent_map = {
        "positive": THEME["emerald"],
        "negative": THEME["red"],
        "warning": THEME["amber"],
        "neutral": THEME["blue"],
    }
    accent = accent_map.get(tone, THEME["blue"])
    delta_html = (
        f"<div style='font-size:0.78rem;font-weight:600;color:{accent};margin-top:4px;'>{delta}</div>"
        if delta
        else ""
    )
    sub_html = (
        f"<div style='font-size:0.72rem;color:{THEME['text_secondary']};margin-top:2px;'>{subtitle}</div>"
        if subtitle
        else ""
    )
    st.markdown(
        f"""
        <div style="
            background: linear-gradient(145deg, #152238 0%, #101A2D 100%);
            border: 1px solid {THEME['border']};
            border-top: 3px solid {accent};
            border-radius: 10px;
            padding: 14px 16px;
            min-height: 102px;
            box-shadow: 0 4px 14px rgba(0,0,0,0.22);
        ">
            <div style="font-size:0.73rem;letter-spacing:0.06em;text-transform:uppercase;color:{THEME['text_secondary']};font-weight:600;">
                {label}
            </div>
            <div style="font-size:1.55rem;font-weight:700;color:{THEME['text_primary']};margin-top:6px;line-height:1.15;">
                {value}
            </div>
            {delta_html}
            {sub_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_page_header(title: str, subtitle: str, badge: Optional[str] = None) -> None:
    """Render executive page banner with optional milestone badge."""
    badge_html = (
        f"<span style='display:inline-block;padding:3px 10px;border-radius:999px;"
        f"background:rgba(16,185,129,0.14);border:1px solid {THEME['emerald']};"
        f"color:{THEME['emerald']};font-size:0.72rem;font-weight:700;letter-spacing:0.05em;margin-bottom:6px;'>"
        f"{badge}</span><br>"
        if badge
        else ""
    )
    st.markdown(
        f"""
        <div style="margin-bottom:18px;padding-bottom:12px;border-bottom:1px solid {THEME['border']};">
            {badge_html}
            <h1 style="margin:0;padding:0;font-size:1.85rem;font-weight:800;color:{THEME['text_primary']};letter-spacing:-0.02em;">
                {title}
            </h1>
            <p style="margin:4px 0 0 0;color:{THEME['text_secondary']};font-size:0.93rem;">
                {subtitle}
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_callout(title: str, body: str, tone: str = "warning") -> None:
    color_map = {
        "positive": THEME["emerald"],
        "negative": THEME["red"],
        "warning": THEME["amber"],
        "info": THEME["blue"],
    }
    bg_map = {
        "positive": "rgba(16,185,129,0.09)",
        "negative": "rgba(239,68,68,0.09)",
        "warning": "rgba(245,158,11,0.09)",
        "info": "rgba(59,130,246,0.09)",
    }
    c = color_map.get(tone, THEME["blue"])
    bg = bg_map.get(tone, "rgba(59,130,246,0.09)")
    st.markdown(
        f"""
        <div style="
            background:{bg};
            border-left:4px solid {c};
            border-radius:6px;
            padding:12px 16px;
            margin:12px 0;
        ">
            <div style="font-weight:700;color:{c};font-size:0.88rem;margin-bottom:3px;">{title}</div>
            <div style="color:{THEME['text_primary']};font-size:0.87rem;line-height:1.48;">{body}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_empty_state(message: str = "No orders match the current global filters.") -> None:
    st.info(f"ℹ️ {message} Adjust the City, Week, Hour Band, Period, or Experiment filters in the sidebar.")
