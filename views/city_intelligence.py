"""Page 4: City Intelligence."""
from __future__ import annotations

import duckdb
import plotly.graph_objects as go
import streamlit as st

from config import THEME
from src.charts import apply_dark_theme, make_city_comparison_bar
from src.financials import FilterState, get_financial_summary
from views.ui import fmt_inr, fmt_inr_exact, render_empty_state, render_kpi_card, render_page_header


def render(conn: duckdb.DuckDBPyConnection, filters: FilterState) -> None:
    render_page_header(
        "City Intelligence",
        "Four-city benchmarking across net GMV, night profitability, SLA attainment, refund rate, and store-night density.",
        badge="REGIONAL BENCHMARKING",
    )

    city_all = get_financial_summary(conn, filters=filters, group_by=["city"]).sort_values("net_gmv", ascending=False)
    if city_all.empty:
        render_empty_state()
        return

    night_f = FilterState(
        cities=filters.cities, weeks=filters.weeks, hours=tuple(h for h in filters.hours if h < 4) if filters.hours else (0, 1, 2, 3),
        periods=("Night",), experiment_groups=filters.experiment_groups, since_launch_only=filters.since_launch_only,
    )
    city_night = get_financial_summary(conn, filters=night_f, group_by=["city"]).sort_values("cm_per_order", ascending=False)

    # Top city snapshot cards
    cards = st.columns(min(len(city_all), 4))
    for idx, (_, row) in enumerate(city_all.iterrows()):
        n_match = city_night[city_night["city"] == row["city"]]
        n_cm = float(n_match["cm_per_order"].iloc[0]) if not n_match.empty else None
        n_share = (float(n_match["orders"].iloc[0]) / float(row["orders"]) * 100.0) if (not n_match.empty and row["orders"] > 0) else 0.0
        tone = "negative" if (n_cm is not None and n_cm < -20) else ("warning" if (n_cm is not None and n_cm < 0) else "positive")
        with cards[idx % len(cards)]:
            render_kpi_card(
                f"#{idx+1} {row['city']}",
                fmt_inr(row["net_gmv"]),
                f"Night CM: {fmt_inr_exact(n_cm)}/ord" if n_cm is not None else "No night orders",
                tone,
                f"Night share: {n_share:.1f}% · SLA: {row['on_time_pct']:.1f}%",
            )

    st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)

    c1, c2 = st.columns(2)
    with c1:
        st.plotly_chart(
            make_city_comparison_bar(city_all, "net_gmv", "Net GMV Ranking by City (₹)", "Net GMV (₹)", text_fmt="₹{:,.0f}"),
            use_container_width=True,
        )
    with c2:
        if not city_night.empty:
            st.plotly_chart(
                make_city_comparison_bar(city_night, "cm_per_order", "Night Contribution Margin / Order (₹)", "Night CM/Order (₹)", color_by_sign=True, text_fmt="₹{:,.2f}"),
                use_container_width=True,
            )

    c3, c4 = st.columns(2)
    with c3:
        st.plotly_chart(
            make_city_comparison_bar(city_all, "on_time_pct", "On-Time Delivery Rate by City (%)", "On-Time (%)", text_fmt="{:.2f}%"),
            use_container_width=True,
        )
    with c4:
        st.plotly_chart(
            make_city_comparison_bar(city_all, "refund_rate_pct", "Refund Rate by City (% of GMV)", "Refund Rate (%)", text_fmt="{:.2f}%"),
            use_container_width=True,
        )

    # Side-by-side Night vs Day city matrix (fee group breakdown!)
    st.subheader("City × Experiment Group Night Profitability (Why Bengaluru & Mumbai Work)")
    city_exp_sql_where, params = night_f.build_where()
    ce = conn.execute(f"""
        SELECT
            city,
            experiment_group,
            COUNT(*) AS night_orders,
            ROUND(AVG(gmv), 2) AS avg_gmv,
            ROUND(AVG(delivery_fee), 2) AS avg_fee,
            ROUND(AVG(contribution_margin), 2) AS cm_per_order,
            ROUND(SUM(contribution_margin), 2) AS total_cm
        FROM fact_orders
        {city_exp_sql_where}
        GROUP BY city, experiment_group
        ORDER BY city, experiment_group DESC
    """, params).df()

    if not ce.empty:
        fig_ce = go.Figure()
        for grp, clr in [("control", THEME["emerald"]), ("free_delivery", THEME["red"])]:
            sub = ce[ce["experiment_group"] == grp]
            if sub.empty:
                continue
            label = "Control (₹25 Fee)" if grp == "control" else "Free Delivery (₹0 Fee)"
            fig_ce.add_trace(
                go.Bar(
                    x=sub["city"],
                    y=sub["cm_per_order"],
                    name=label,
                    marker_color=clr,
                    text=[f"₹{v:,.2f}" for v in sub["cm_per_order"]],
                    textposition="outside",
                )
            )
        fig_ce.update_layout(barmode="group")
        fig_ce.add_hline(y=0, line_color=THEME["text_secondary"], line_width=1.2)
        st.plotly_chart(apply_dark_theme(fig_ce, "Night CM/Order by City: Paying ₹25 Fee vs Free Delivery", 380, "City", "CM/Order (₹)"), use_container_width=True)

    st.subheader("City Scorecard Table")
    score = city_all[["city", "orders", "gmv", "refunds", "net_gmv", "contribution_margin", "cm_per_order", "aov", "on_time_pct", "refund_rate_pct"]].copy()
    if not city_night.empty:
        score = score.merge(
            city_night[["city", "orders", "cm_per_order", "contribution_margin"]].rename(
                columns={"orders": "night_orders", "cm_per_order": "night_cm_per_order", "contribution_margin": "night_total_cm"}
            ),
            on="city", how="left",
        )
        score["night_share_pct"] = 100.0 * score["night_orders"].fillna(0) / score["orders"]
    st.dataframe(
        score.style.format({
            "gmv": "₹{:,.0f}", "refunds": "₹{:,.0f}", "net_gmv": "₹{:,.0f}",
            "contribution_margin": "₹{:,.0f}", "cm_per_order": "₹{:,.2f}", "aov": "₹{:,.2f}",
            "on_time_pct": "{:.2f}%", "refund_rate_pct": "{:.2f}%",
            "night_cm_per_order": "₹{:,.2f}", "night_total_cm": "₹{:,.0f}",
            "night_share_pct": "{:.2f}%",
        }),
        use_container_width=True,
        hide_index=True,
    )
    st.download_button(
        "⬇ Download City Scorecard (CSV)",
        score.to_csv(index=False).encode("utf-8"),
        file_name="zippto_city_scorecard.csv",
        mime="text/csv",
    )
