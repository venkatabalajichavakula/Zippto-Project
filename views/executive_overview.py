"""Page 1: Executive Overview."""
from __future__ import annotations

import duckdb
import streamlit as st

from src.analytics import get_customer_behaviour_summary, get_weekly_performance
from src.charts import make_city_comparison_bar, make_weekly_trend_chart
from src.financials import FilterState, get_financial_summary
from views.ui import fmt_inr, fmt_inr_exact, render_callout, render_empty_state, render_kpi_card, render_page_header


def render(conn: duckdb.DuckDBPyConnection, filters: FilterState) -> None:
    render_page_header(
        "Executive Overview",
        "High-level business health, unit economics, and strategic trajectory for Zippto Night Owl.",
        badge="EXECUTIVE SUMMARY · LIVE DUCKDB",
    )

    overall = get_financial_summary(conn, filters=filters)
    if overall.empty or int(overall["orders"].iloc[0]) == 0:
        render_empty_state()
        return

    r = overall.iloc[0]
    by_period = get_financial_summary(conn, filters=filters, group_by=["period"])
    night_row = by_period[by_period["period"] == "Night"]
    day_row = by_period[by_period["period"] == "Day"]

    total_orders = int(r["orders"])
    night_orders = int(night_row["orders"].iloc[0]) if not night_row.empty else 0
    night_share = (night_orders / total_orders * 100.0) if total_orders else 0.0

    # Night repeat rate (respecting current filters)
    cb = get_customer_behaviour_summary(conn, filters=filters)
    night_repeat = float(cb["repeat_rate_pct"])

    # Row 1 KPIs
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card("Delivered Orders", f"{total_orders:,}", f"Night share: {night_share:.2f}%", "neutral", f"{night_orders:,} night orders")
    with c2:
        render_kpi_card("Net GMV", fmt_inr(r["net_gmv"]), f"Gross: {fmt_inr(r['gmv'])}", "positive", f"Refunds: {fmt_inr(r['refunds'])}")
    with c3:
        render_kpi_card("Average Order Value", fmt_inr_exact(r["aov"]), "Gross GMV / order", "neutral")
    with c4:
        cm_po = float(r["cm_per_order"])
        render_kpi_card(
            "CM / Order",
            fmt_inr_exact(cm_po),
            f"Total: {fmt_inr(r['contribution_margin'])}",
            "positive" if cm_po >= 0 else "negative",
            "Incl. store-night fixed cost",
        )

    st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)

    # Row 2 KPIs
    c5, c6, c7, c8 = st.columns(4)
    with c5:
        render_kpi_card("Night Order Share", f"{night_share:.2f}%", "00:00–03:59 IST", "neutral")
    with c6:
        render_kpi_card("Night Repeat Rate", f"{night_repeat:.2f}%", f"{cb['repeat_night_customers']:,} / {cb['total_night_customers']:,} users", "positive" if night_repeat >= 50 else "warning", "2+ night orders")
    with c7:
        ot = float(r["on_time_pct"])
        render_kpi_card("On-Time Delivery", f"{ot:.2f}%", f"Avg {r['avg_delivered_minutes']:.1f} min", "positive" if ot >= 75 else "warning")
    with c8:
        rr = float(r["refund_rate_pct"])
        render_kpi_card("Refund Rate", f"{rr:.2f}%", "Refunded / Gross GMV", "warning" if rr >= 2.0 else "positive")

    # Key executive verdict strip
    if not night_row.empty and not day_row.empty:
        n_cm = float(night_row["cm_per_order"].iloc[0])
        d_cm = float(day_row["cm_per_order"].iloc[0])
        n_tot = float(night_row["contribution_margin"].iloc[0])
        tone = "negative" if n_cm < 0 else "positive"
        render_callout(
            "Executive Verdict Snapshot — Selective Continue, End Free Delivery",
            f"Night operations generate <b>{fmt_inr_exact(n_cm)}/order</b> (total <b>{fmt_inr(n_tot)}</b>) versus "
            f"<b>{fmt_inr_exact(d_cm)}/order</b> during daytime. However, city-level and experiment evidence shows "
            f"Bengaluru and Mumbai are already <b>margin-positive under the ₹25 delivery fee</b>, while the free-delivery "
            f"lift decays from <b>+36.6% (W9) to ~0% (W16)</b>. Recommend ending free delivery immediately and restructuring "
            f"low-density Hyderabad/Gurugram dark stores.",
            tone=tone,
        )

    # Night vs Day executive comparison table + charts
    col_l, col_r = st.columns([1.35, 1])
    with col_l:
        weekly = get_weekly_performance(conn, filters=FilterState(
            cities=filters.cities,
            weeks=filters.weeks,
            hours=filters.hours,
            periods=filters.periods,
            experiment_groups=filters.experiment_groups,
            since_launch_only=False,
        ))
        metric_choice = st.selectbox(
            "Weekly Trend Metric",
            [("orders", "Delivered Orders"), ("net_gmv", "Net GMV (₹)"), ("contribution_margin", "Contribution Margin (₹)"), ("cm_per_order", "CM per Order (₹)")],
            format_func=lambda x: x[1],
            key="exec_weekly_metric",
        )
        st.plotly_chart(
            make_weekly_trend_chart(weekly, metric=metric_choice[0], title=f"16-Week Trend: {metric_choice[1]} (Night vs Day)"),
            use_container_width=True,
        )

    with col_r:
        by_city = get_financial_summary(conn, filters=filters, group_by=["city"]).sort_values("net_gmv", ascending=False)
        st.plotly_chart(
            make_city_comparison_bar(by_city, "net_gmv", "Net GMV by City (₹)", "Net GMV (₹)", text_fmt="₹{:,.0f}"),
            use_container_width=True,
        )

    # Night vs Day side-by-side table
    st.subheader("Night vs Day Performance Summary")
    disp = by_period[[
        "period", "orders", "gmv", "refunds", "net_gmv", "net_revenue",
        "rider_cost", "packaging_cost", "night_store_cost", "contribution_margin",
        "cm_per_order", "aov", "on_time_pct", "refund_rate_pct",
    ]].copy()
    disp.columns = [
        "Period", "Orders", "Gross GMV (₹)", "Refunds (₹)", "Net GMV (₹)", "Net Rev (₹)",
        "Rider Cost (₹)", "Packaging (₹)", "Store Cost (₹)", "Total CM (₹)",
        "CM/Order (₹)", "AOV (₹)", "On-Time (%)", "Refund Rate (%)",
    ]
    st.dataframe(
        disp.style.format({
            "Orders": "{:,.0f}", "Gross GMV (₹)": "₹{:,.0f}", "Refunds (₹)": "₹{:,.0f}",
            "Net GMV (₹)": "₹{:,.0f}", "Net Rev (₹)": "₹{:,.0f}", "Rider Cost (₹)": "₹{:,.0f}",
            "Packaging (₹)": "₹{:,.0f}", "Store Cost (₹)": "₹{:,.0f}", "Total CM (₹)": "₹{:,.0f}",
            "CM/Order (₹)": "₹{:,.2f}", "AOV (₹)": "₹{:,.2f}", "On-Time (%)": "{:.2f}%",
            "Refund Rate (%)": "{:.2f}%",
        }),
        use_container_width=True,
        hide_index=True,
    )

    st.download_button(
        "⬇ Download Night vs Day Summary (CSV)",
        disp.to_csv(index=False).encode("utf-8"),
        file_name="zippto_night_vs_day_summary.csv",
        mime="text/csv",
    )
