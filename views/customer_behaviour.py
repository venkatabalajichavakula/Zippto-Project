"""Page 5: Customer Behaviour & Bonus A (Night Customer Daytime Behaviour)."""
from __future__ import annotations

import duckdb
import plotly.graph_objects as go
import streamlit as st

from config import THEME
from src.analytics import get_customer_behaviour_summary
from src.charts import apply_dark_theme, make_cohort_heatmap
from src.financials import FilterState
from views.ui import fmt_inr_exact, render_callout, render_empty_state, render_kpi_card, render_page_header


def render(conn: duckdb.DuckDBPyConnection, filters: FilterState) -> None:
    render_page_header(
        "Customer Behaviour & Retention",
        "Night repeat rates, weekly cohort retention, order frequency distribution, and daytime spillover analysis.",
        badge="M5 + BONUS A · RETENTION",
    )

    cb = get_customer_behaviour_summary(conn, filters=filters)
    if cb["total_night_customers"] == 0:
        render_empty_state("No night customers match the current global filters.")
        return

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card("Unique Night Customers", f"{cb['total_night_customers']:,}", "≥1 night order", "neutral")
    with c2:
        render_kpi_card("Repeat Night Customers", f"{cb['repeat_night_customers']:,}", "≥2 night orders", "positive")
    with c3:
        rr = float(cb["repeat_rate_pct"])
        render_kpi_card("Night Repeat Rate (Q8)", f"{rr:.2f}%", "Habitual late-night usage", "positive" if rr >= 50 else "warning")
    with c4:
        avg_freq = cb["city_repeat_df"]["avg_night_orders"].mean() if not cb["city_repeat_df"].empty else 0.0
        render_kpi_card("Avg Night Orders / User", f"{avg_freq:.2f}", "Among night-active users", "neutral")

    col_l, col_r = st.columns([1, 1.3])
    with col_l:
        freq_df = cb["freq_df"]
        fig_f = go.Figure(
            go.Bar(
                x=freq_df["night_order_bucket"].astype(str),
                y=freq_df["customers"],
                marker_color=THEME["violet"],
                text=[f"{s:.1f}%" for s in freq_df["share_pct"]],
                textposition="outside",
                hovertemplate="<b>%{x}</b><br>Customers: %{y:,}<extra></extra>",
            )
        )
        st.plotly_chart(apply_dark_theme(fig_f, "Night Order Frequency Distribution", 360, "Orders per Night Customer", "Customers", False), use_container_width=True)

    with col_r:
        if not cb["cohort_retention"].empty:
            st.plotly_chart(make_cohort_heatmap(cb["cohort_retention"]), use_container_width=True)

    st.subheader("Night Repeat Rate by City")
    cr = cb["city_repeat_df"].sort_values("repeat_rate_pct", ascending=False)
    st.dataframe(
        cr.style.format({"avg_night_orders": "{:.2f}", "repeat_rate_pct": "{:.2f}%"}),
        use_container_width=True,
        hide_index=True,
    )

    # BONUS A SECTION
    st.markdown("---")
    st.subheader("Bonus A: Do Night Customers Order More During Daytime?")
    bs = cb["bonus_summary_df"]
    bt = cb["bonus_tests"]
    if bt:
        render_callout(
            "Observational Finding — No Daytime Spillover Boost (Association ≠ Causation)",
            f"Night-active customers (n={bt['night_active_n']:,}) averaged <b>{bt['post_day_diff']:+.2f} fewer</b> post-launch day orders "
            f"than day-only active customers (n={bt['day_only_n']:,}, p={bt['post_day_p']:.2e}). Even pre-launch, night-active users ordered "
            f"<b>{bt['pre_day_diff']:+.2f} fewer</b> daytime orders (p={bt['pre_day_p']:.2e}). Difference-in-differences estimate: "
            f"<b>{bt['did_estimate_day_orders']:+.2f} day orders/user</b>. This challenges Growth's claim that night delivery drives incremental daytime retention. "
            "<i>Note: observational comparison is subject to self-selection bias and should not be interpreted as causal proof.</i>",
            tone="warning",
        )

    st.dataframe(
        bs.style.format({
            "customers": "{:,.0f}", "avg_pre_day_orders": "{:.2f}", "avg_pre_day_gmv": "₹{:,.0f}",
            "avg_post_day_orders": "{:.2f}", "avg_post_day_gmv": "₹{:,.0f}", "avg_post_day_cm": "₹{:,.2f}",
            "avg_post_total_gmv": "₹{:,.0f}", "avg_post_total_cm": "₹{:,.2f}",
            "day_repeat_rate_pct": "{:.2f}%", "order_change_vs_pre": "{:+.2f}",
        }),
        use_container_width=True,
        hide_index=True,
    )

    with st.expander("🔍 Top 50 Night Power-Users"):
        top_df = cb["top_customers_df"]
        st.dataframe(
            top_df.style.format({"night_gmv": "₹{:,.0f}", "night_cm": "₹{:,.2f}"}),
            use_container_width=True,
            hide_index=True,
        )
        st.download_button(
            "⬇ Download Top Night Customers (CSV)",
            top_df.to_csv(index=False).encode("utf-8"),
            file_name="zippto_top_night_customers.csv",
            mime="text/csv",
        )
