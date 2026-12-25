"""Page 3: Unit Economics (M2)."""
from __future__ import annotations

import duckdb
import plotly.graph_objects as go
import streamlit as st

from config import THEME
from src.charts import apply_dark_theme, make_city_comparison_bar, make_hourly_cm_chart, make_waterfall_chart
from src.financials import (
    FilterState,
    get_financial_summary,
    get_hourly_economics,
    get_store_night_daily,
    get_store_night_summary,
    get_waterfall_components,
)
from views.ui import fmt_inr, fmt_inr_exact, render_callout, render_empty_state, render_kpi_card, render_page_header


def render(conn: duckdb.DuckDBPyConnection, filters: FilterState) -> None:
    render_page_header(
        "Unit Economics & Contribution Margin",
        "Auditable P&L engine built on cost_sheet.json, hourly rider payouts, and full store-night fixed cost allocation.",
        badge="M2 · FINANCIAL ENGINE",
    )

    overall = get_financial_summary(conn, filters=filters)
    if overall.empty or int(overall["orders"].iloc[0]) == 0:
        render_empty_state()
        return

    r = overall.iloc[0]
    by_period = get_financial_summary(conn, filters=filters, group_by=["period"])

    # KPI row
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card("Net Revenue (Official)", fmt_inr(r["net_revenue"]), f"{fmt_inr_exact(r['net_revenue']/r['orders'])}/order", "neutral", "22%×(GMV−Disc)+Fee")
    with c2:
        render_kpi_card("Rider + Packaging Cost", fmt_inr(r["rider_cost"] + r["packaging_cost"]), f"Rider: {fmt_inr(r['rider_cost'])}", "warning", f"Pkg: {fmt_inr(r['packaging_cost'])}")
    with c3:
        render_kpi_card("Night Store Fixed Cost", fmt_inr(r["night_store_cost"]), "₹2,300 / store-night", "warning", "Full spine incl. 0-order nights")
    with c4:
        cm = float(r["contribution_margin"])
        render_kpi_card("Total Contribution Margin", fmt_inr(cm), f"{fmt_inr_exact(r['cm_per_order'])}/order", "positive" if cm >= 0 else "negative")

    # Official vs Refund Sensitivity Selector
    wf_mode = st.radio(
        "Waterfall View Scope",
        ["Current Global Filter", "Night Only (00:00–03:59 IST)", "Day Only (06:00–23:59 IST)"],
        horizontal=True,
    )
    include_ref_adj = st.checkbox("Include refund margin impact (22% × refunded GMV sensitivity)", value=False)

    wf_filter = filters
    if wf_mode.startswith("Night"):
        wf_filter = FilterState(
            cities=filters.cities, weeks=filters.weeks, hours=tuple(h for h in (filters.hours or (0, 1, 2, 3)) if h < 4) or (0, 1, 2, 3),
            periods=("Night",), experiment_groups=filters.experiment_groups, since_launch_only=filters.since_launch_only,
        )
    elif wf_mode.startswith("Day"):
        wf_filter = FilterState(
            cities=filters.cities, weeks=filters.weeks, hours=tuple(h for h in filters.hours if h >= 4) if filters.hours else (),
            periods=("Day",), experiment_groups=filters.experiment_groups, since_launch_only=filters.since_launch_only,
        )

    wf_df = get_waterfall_components(conn, filters=wf_filter, include_refund_margin_adj=include_ref_adj)
    if not wf_df.empty:
        st.plotly_chart(make_waterfall_chart(wf_df, f"GMV → Contribution Margin Waterfall ({wf_mode})"), use_container_width=True)

    render_callout(
        "Refund Treatment Transparency — Official Formula vs Refund-Adjusted Sensitivity",
        "<b>View A (Official cost_sheet.json):</b> <code>Net Revenue = 22% × (GMV − discount) + delivery_fee</code>. Refunds are tracked separately in <code>clean_refunds</code> (never double-subtracted).<br>"
        "<b>View B (Refund-Adjusted Sensitivity):</b> Adjusts goods margin for linked refunds using <code>22% × max(GMV − refund − discount, 0) + delivery_fee</code> (moderate) and full refunded GMV deduction (conservative floor). "
        "Below is the exact side-by-side comparison for the current global filter.",
        tone="info",
    )

    if not by_period.empty:
        comp_rows = []
        for _, pr in by_period.sort_values("period", ascending=False).iterrows():
            comp_rows.append({
                "Period": pr["period"],
                "Orders": int(pr["orders"]),
                "View A: Official CM (₹)": float(pr["contribution_margin"]),
                "View A: Official CM/Order (₹)": float(pr["cm_per_order"]),
                "View B1: Refund-Margin Adj CM (₹)": float(pr["cm_post_refund_margin_adj"]),
                "View B1: Refund-Margin Adj/Order (₹)": float(pr["cm_per_order_refund_adj"]),
                "View B2: Full-Refund CM (₹)": float(pr["cm_full_refund_deducted"]),
                "View B2: Full-Refund/Order (₹)": float(pr["cm_per_order_full_refund"]),
            })
        comp_df = __import__("pandas").DataFrame(comp_rows)
        st.dataframe(
            comp_df.style.format({
                "Orders": "{:,}",
                "View A: Official CM (₹)": "₹{:,.0f}",
                "View A: Official CM/Order (₹)": "₹{:,.2f}",
                "View B1: Refund-Margin Adj CM (₹)": "₹{:,.0f}",
                "View B1: Refund-Margin Adj/Order (₹)": "₹{:,.2f}",
                "View B2: Full-Refund CM (₹)": "₹{:,.0f}",
                "View B2: Full-Refund/Order (₹)": "₹{:,.2f}",
            }),
            use_container_width=True,
            hide_index=True,
        )

    col_a, col_b = st.columns(2)
    with col_a:
        hourly = get_hourly_economics(conn, filters=filters)
        st.plotly_chart(make_hourly_cm_chart(hourly, "Hourly Contribution Margin / Order (₹)"), use_container_width=True)
    with col_b:
        city_fin = get_financial_summary(conn, filters=filters, group_by=["city"]).sort_values("cm_per_order")
        st.plotly_chart(
            make_city_comparison_bar(city_fin, "cm_per_order", "CM per Order by City (₹)", "CM/Order (₹)", color_by_sign=True, text_fmt="₹{:,.2f}"),
            use_container_width=True,
        )

    # Store-Night Fixed Cost Allocation Ledger
    st.subheader("Night-Enabled Store Profitability & Breakeven Analysis")
    sn_sum = get_store_night_summary(conn, filters=filters)
    if not sn_sum.empty:
        fig_st = go.Figure()
        fig_st.add_trace(
            go.Bar(
                x=sn_sum["store_id"],
                y=sn_sum["cm_per_order"],
                marker_color=[THEME["emerald"] if v >= 0 else THEME["red"] for v in sn_sum["cm_per_order"]],
                text=[f"₹{v:,.0f}" for v in sn_sum["cm_per_order"]],
                textposition="outside",
                textfont=dict(size=10, color=THEME["text_primary"]),
                hovertemplate="<b>%{x}</b><br>CM/Order: ₹%{y:,.2f}<extra></extra>",
            )
        )
        fig_st.add_hline(y=0, line_color=THEME["text_secondary"], line_width=1)
        st.plotly_chart(apply_dark_theme(fig_st, "Store-Level Night Contribution Margin / Order (₹)", 370, "Night-Enabled Store ID", "CM/Order (₹)", False), use_container_width=True)

        st.dataframe(
            sn_sum.style.format({
                "avg_orders_per_night": "{:.1f}",
                "gmv": "₹{:,.0f}", "refunds": "₹{:,.0f}", "net_revenue": "₹{:,.0f}",
                "rider_cost": "₹{:,.0f}", "packaging_cost": "₹{:,.0f}",
                "store_night_cost": "₹{:,.0f}", "contribution_margin": "₹{:,.0f}",
                "cm_per_order": "₹{:,.2f}", "store_cost_per_order": "₹{:,.2f}",
                "breakeven_orders_per_night": "{:.1f}",
            }),
            use_container_width=True,
            hide_index=True,
        )

        with st.expander("🔍 Drill-Down: Daily Store-Night Cost Allocation Ledger (896 total spine rows)"):
            daily_sn = get_store_night_daily(conn, filters=filters)
            zero_cnt = int(daily_sn["is_zero_order_store_night"].sum())
            st.caption(
                f"Showing **{len(daily_sn):,}** store-nights (zero-order store-nights included & charged ₹2,300: **{zero_cnt}**). "
                "Even though every night-enabled store recorded ≥10 orders/night in this dataset, the Cartesian spine guarantees zero-order nights are never dropped."
            )
            st.dataframe(daily_sn.head(200), use_container_width=True, hide_index=True)
            st.download_button(
                "⬇ Download Complete Store-Night Ledger (CSV)",
                daily_sn.to_csv(index=False).encode("utf-8"),
                file_name="zippto_store_night_ledger.csv",
                mime="text/csv",
            )
