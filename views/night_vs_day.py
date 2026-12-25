"""Page 2: Night vs Day Analytics."""
from __future__ import annotations

import duckdb
import plotly.graph_objects as go
import streamlit as st

from config import THEME
from src.analytics import get_day_of_week_profile
from src.charts import apply_dark_theme, make_hourly_cm_chart
from src.financials import FilterState, get_financial_summary, get_hourly_economics
from views.ui import fmt_inr_exact, render_empty_state, render_kpi_card, render_page_header


def render(conn: duckdb.DuckDBPyConnection, filters: FilterState) -> None:
    render_page_header(
        "Night vs Day Analytics",
        "Granular hourly operating profile comparing Midnight–4 AM IST against daytime hours (06:00–23:59 IST).",
        badge="OPERATIONAL & HOURLY INTELLIGENCE",
    )

    hourly = get_hourly_economics(conn, filters=filters)
    if hourly.empty:
        render_empty_state()
        return

    by_period = get_financial_summary(conn, filters=filters, group_by=["period"])
    night_r = by_period[by_period["period"] == "Night"]
    day_r = by_period[by_period["period"] == "Day"]

    cols = st.columns(4)
    with cols[0]:
        v = fmt_inr_exact(night_r["aov"].iloc[0]) if not night_r.empty else "—"
        d = f"Day: {fmt_inr_exact(day_r['aov'].iloc[0])}" if not day_r.empty else None
        render_kpi_card("Night AOV", v, d, "warning")
    with cols[1]:
        v = f"{night_r['on_time_pct'].iloc[0]:.2f}%" if not night_r.empty else "—"
        d = f"Day: {day_r['on_time_pct'].iloc[0]:.2f}%" if not day_r.empty else None
        render_kpi_card("Night On-Time SLA", v, d, "positive", "15m night / 10m day")
    with cols[2]:
        v = f"{night_r['refund_rate_pct'].iloc[0]:.2f}%" if not night_r.empty else "—"
        d = f"Day: {day_r['refund_rate_pct'].iloc[0]:.2f}%" if not day_r.empty else None
        render_kpi_card("Night Refund Rate", v, d, "negative")
    with cols[3]:
        v = fmt_inr_exact(night_r["cm_per_order"].iloc[0]) if not night_r.empty else "—"
        d = f"Day: {fmt_inr_exact(day_r['cm_per_order'].iloc[0])}" if not day_r.empty else None
        render_kpi_card("Night CM / Order", v, d, "negative" if (not night_r.empty and night_r["cm_per_order"].iloc[0] < 0) else "positive")

    st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)

    # Hourly CM bar chart
    st.plotly_chart(make_hourly_cm_chart(hourly), use_container_width=True)

    c1, c2 = st.columns(2)
    with c1:
        colors = [THEME["violet"] if p == "Night" else THEME["blue"] for p in hourly["period"]]
        fig_ord = go.Figure(
            go.Bar(
                x=[f"{int(h):02d}:00" for h in hourly["hour"]],
                y=hourly["orders"],
                marker_color=colors,
                hovertemplate="<b>%{x} IST</b><br>Orders: %{y:,}<extra></extra>",
            )
        )
        st.plotly_chart(apply_dark_theme(fig_ord, "Hourly Order Distribution (IST)", 340, "Hour (IST)", "Orders", False), use_container_width=True)

    with c2:
        fig_aov = go.Figure(
            go.Scatter(
                x=[f"{int(h):02d}:00" for h in hourly["hour"]],
                y=hourly["aov"],
                mode="lines+markers",
                line=dict(color=THEME["cyan"], width=2.5),
                marker=dict(size=7),
                hovertemplate="<b>%{x} IST</b><br>AOV: ₹%{y:,.2f}<extra></extra>",
            )
        )
        st.plotly_chart(apply_dark_theme(fig_aov, "Hourly Average Order Value (₹)", 340, "Hour (IST)", "AOV (₹)", False), use_container_width=True)

    c3, c4 = st.columns(2)
    with c3:
        fig_ot = go.Figure(
            go.Scatter(
                x=[f"{int(h):02d}:00" for h in hourly["hour"]],
                y=hourly["on_time_pct"],
                mode="lines+markers",
                line=dict(color=THEME["emerald"], width=2.5),
                marker=dict(size=7),
                hovertemplate="<b>%{x} IST</b><br>On-Time: %{y:.2f}%<extra></extra>",
            )
        )
        st.plotly_chart(apply_dark_theme(fig_ot, "Hourly On-Time Delivery %", 340, "Hour (IST)", "On-Time (%)", False), use_container_width=True)

    with c4:
        fig_ref = go.Figure(
            go.Bar(
                x=[f"{int(h):02d}:00" for h in hourly["hour"]],
                y=hourly["refund_rate_pct"],
                marker_color=[THEME["red"] if p == "Night" else THEME["amber"] for p in hourly["period"]],
                hovertemplate="<b>%{x} IST</b><br>Refund Rate: %{y:.2f}%<extra></extra>",
            )
        )
        st.plotly_chart(apply_dark_theme(fig_ref, "Hourly Refund Rate (% of GMV)", 340, "Hour (IST)", "Refund Rate (%)", False), use_container_width=True)

    # Day of week comparison
    dow = get_day_of_week_profile(conn, filters=filters)
    if not dow.empty:
        fig_dow = go.Figure()
        for period, clr in [("Day", THEME["blue"]), ("Night", THEME["violet"])]:
            sub = dow[dow["period"] == period].sort_values("dow_num")
            if sub.empty:
                continue
            fig_dow.add_trace(go.Bar(x=sub["day_of_week"], y=sub["orders"], name=period, marker_color=clr))
        fig_dow.update_layout(barmode="group")
        st.plotly_chart(apply_dark_theme(fig_dow, "Day-of-Week Order Volume (Night vs Day)", 340, "Day of Week", "Orders"), use_container_width=True)

    st.subheader("Hourly Metrics Data Table")
    st.dataframe(
        hourly.style.format({
            "gmv": "₹{:,.0f}", "refunds": "₹{:,.0f}", "aov": "₹{:,.2f}",
            "avg_discount": "₹{:,.2f}", "avg_delivery_fee": "₹{:,.2f}",
            "avg_net_revenue": "₹{:,.2f}", "avg_rider_cost": "₹{:,.2f}",
            "avg_packaging_cost": "₹{:,.2f}", "avg_store_cost": "₹{:,.2f}",
            "cm_per_order": "₹{:,.2f}", "total_cm": "₹{:,.0f}",
            "on_time_pct": "{:.2f}%", "refund_rate_pct": "{:.2f}%",
            "avg_delivered_minutes": "{:.2f}",
        }),
        use_container_width=True,
        hide_index=True,
    )
    st.download_button(
        "⬇ Download Hourly Metrics (CSV)",
        hourly.to_csv(index=False).encode("utf-8"),
        file_name="zippto_hourly_metrics.csv",
        mime="text/csv",
    )
