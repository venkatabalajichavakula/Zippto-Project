"""Page 6: Experiment Lab (M4)."""
from __future__ import annotations

import duckdb
import plotly.graph_objects as go
import streamlit as st

from config import THEME
from src.charts import apply_dark_theme, make_novelty_chart
from src.experiment import run_experiment_analysis
from src.financials import FilterState
from views.ui import fmt_inr, fmt_inr_exact, render_callout, render_kpi_card, render_page_header


@st.cache_data(show_spinner=False)
def _cached_experiment(db_path: str, cities: tuple[str, ...]) -> dict:
    with duckdb.connect(db_path, read_only=True) as c:
        return run_experiment_analysis(c, cities=cities or None, n_boot=2000)


def render(conn: duckdb.DuckDBPyConnection, filters: FilterState, db_path: str) -> None:
    render_page_header(
        "Free-Delivery Experiment Lab",
        "User-level A/B test evaluation across all 42,000 assigned users (randomisation unit = customer_id; incl. zero-order users).",
        badge="M4 · CAUSAL INFERENCE",
    )

    with st.spinner("Running statistical tests & 2,000-rep user-level bootstrap CIs..."):
        res = _cached_experiment(db_path, filters.cities)

    bal = res["balance"]
    mdf = res["metrics_df"]
    wdf = res["weekly_df"]
    nt = res["novelty_trend"]
    sf = res["summary_financials"]

    # Headline KPI cards
    freq_row = mdf[mdf["metric"] == "Night Orders / Assigned User"].iloc[0]
    conv_row = mdf[mdf["metric"] == "Night Conversion Rate (%)"].iloc[0]
    cm_row = mdf[mdf["metric"] == "Night Total CM / Assigned User (₹)"].iloc[0]

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card(
            "Pooled Night Orders Lift",
            f"{freq_row['rel_lift_pct']:+.2f}%",
            f"p = {freq_row['p_value']:.2e}",
            "warning",
            f"95% CI: [{freq_row['ci_low']:+.3f}, {freq_row['ci_high']:+.3f}] ord/user",
        )
    with c2:
        render_kpi_card(
            "Week 16 Steady-State Lift",
            f"{nt['week16_lift_pct']:+.2f}%",
            f"Down from {nt['week9_lift_pct']:+.1f}% in W9",
            "negative",
            f"Decay: {nt['slope_pct_pts_per_week']:.2f} pp/wk (p={nt['slope_p_value']:.4f})",
        )
    with c3:
        render_kpi_card(
            "CM Impact / Assigned User",
            fmt_inr_exact(cm_row["abs_diff"]),
            f"p = {cm_row['p_value']:.2e}",
            "negative",
            f"Foregone fees: {fmt_inr(sf['fee_foregone_inr'])}",
        )
    with c4:
        render_kpi_card(
            "Randomisation (SRM)",
            "PASS" if bal["srm_pass"] else "CHECK",
            f"p = {bal['srm_p_value']:.4f} (χ²={bal['srm_chi2']:.2f})",
            "positive" if bal["srm_pass"] else "warning",
            f"FD: {bal['n_free_delivery']:,} | Ctrl: {bal['n_control']:,}",
        )

    render_callout(
        "Statistical Significance vs Business Significance — Recommendation: END Free Delivery",
        f"Pooled over 8 weeks, free delivery shows a statistically significant <b>+{freq_row['rel_lift_pct']:.2f}%</b> lift in night orders/user "
        f"(and <b>{conv_row['abs_diff']:+.2f} pp</b> conversion lift). However, this masks a dramatic <b>novelty decay</b>: "
        f"lift plunges from <b>{nt['week9_lift_pct']:+.1f}%</b> in Week 9 to <b>{nt['week16_lift_pct']:+.1f}%</b> in Week 16 "
        f"(R²={nt['r_squared']:.2f}). Permanently waiving the ₹25 fee foregoes <b>{fmt_inr(sf['fee_foregone_inr'])}</b> and reduces night CM by "
        f"<b>₹{abs(cm_row['abs_diff']):.2f}/assigned user</b> (<b>{fmt_inr(sf['cm_diff_total'])}</b> total). "
        "<b>Verdict: Discontinue blanket free delivery; test narrow time-limited promos only if margin-accretive.</b>",
        tone="negative",
    )

    tab1, tab2, tab3, tab4 = st.tabs([
        "📈 Novelty Effect (Weekly)",
        "📊 Primary & Secondary Metrics",
        "⚖ Randomisation Balance",
        "🏙 City & Segment Effects",
    ])

    with tab1:
        st.plotly_chart(make_novelty_chart(wdf), use_container_width=True)
        col_a, col_b = st.columns(2)
        with col_a:
            fig_ord = go.Figure()
            fig_ord.add_trace(go.Scatter(x=wdf["week_label"], y=wdf["free_delivery_rate"], mode="lines+markers", name="Free Delivery (₹0)", line=dict(color=THEME["emerald"], width=2.5)))
            fig_ord.add_trace(go.Scatter(x=wdf["week_label"], y=wdf["control_rate"], mode="lines+markers", name="Control (₹25)", line=dict(color=THEME["blue"], width=2.5)))
            st.plotly_chart(apply_dark_theme(fig_ord, "Weekly Night Orders per Assigned User", 340, "Week", "Orders / User"), use_container_width=True)
        with col_b:
            fig_cm = go.Figure()
            fig_cm.add_trace(go.Bar(x=wdf["week_label"], y=wdf["free_delivery_cm"], name="Free Delivery CM", marker_color=THEME["red"]))
            fig_cm.add_trace(go.Bar(x=wdf["week_label"], y=wdf["control_cm"], name="Control CM", marker_color=THEME["emerald"]))
            fig_cm.update_layout(barmode="group")
            fig_cm.add_hline(y=0, line_color=THEME["text_secondary"], line_width=1)
            st.plotly_chart(apply_dark_theme(fig_cm, "Weekly Total Night Contribution Margin (₹)", 340, "Week", "CM (₹)"), use_container_width=True)

        st.dataframe(
            wdf.style.format({
                "free_delivery_rate": "{:.4f}", "control_rate": "{:.4f}",
                "lift_pct": "{:+.2f}%", "lift_ci_low": "{:+.2f}%", "lift_ci_high": "{:+.2f}%",
                "free_delivery_cm": "₹{:,.0f}", "control_cm": "₹{:,.0f}",
            }),
            use_container_width=True,
            hide_index=True,
        )

    with tab2:
        st.caption(
            "*Note: `Var. CM` excludes fixed store-night cost; `Total CM` includes allocated store-night cost. "
            "Ratio metrics (`AOV`, `CM/Order`) use **cluster-robust user-level bootstrap** (resampling assigned users, NOT treating orders as i.i.d.)."
        )
        st.dataframe(
            mdf.style.format({
                "free_delivery": "{:,.4f}", "control": "{:,.4f}", "abs_diff": "{:+,.4f}",
                "rel_lift_pct": "{:+.2f}%", "ci_low": "{:+,.4f}", "ci_high": "{:+,.4f}",
                "p_value": "{:.4g}", "effect_size": "{:+.4f}",
            }),
            use_container_width=True,
            hide_index=True,
        )

        # Explicitly distinguish Intention-to-Treat (all assigned users) vs Purchaser-Only (conditioned on buying)
        st.subheader("Intention-to-Treat (ITT) vs Purchaser-Only Comparison")
        st.caption(
            "**Causal rule:** Only **ITT** (all assigned users, including zero-order users) preserves randomisation. "
            "Purchaser-only metrics are shown solely for descriptive context because treatment affects *who* buys."
        )
        city_clause = ""
        po_params = []
        if filters.cities:
            ph = ", ".join(["?"] * len(filters.cities))
            city_clause = f"AND city IN ({ph})"
            po_params.extend(filters.cities)
        purchaser_df = conn.execute(f"""
            WITH cust_n AS (
                SELECT
                    experiment_group,
                    customer_id,
                    COUNT(*) AS n_ord,
                    SUM(gmv) AS gmv,
                    SUM(contribution_margin) AS cm
                FROM fact_orders
                WHERE is_since_launch = TRUE AND is_night = TRUE {city_clause}
                GROUP BY experiment_group, customer_id
            )
            SELECT
                experiment_group,
                COUNT(*) AS night_purchasers,
                AVG(n_ord) AS orders_per_purchaser,
                AVG(gmv) AS gmv_per_purchaser,
                AVG(cm) AS cm_per_purchaser
            FROM cust_n
            GROUP BY experiment_group
            ORDER BY experiment_group DESC
        """, po_params).df()
        itt_df = __import__("pandas").DataFrame([
            {"experiment_group": "free_delivery", "assigned_users": bal["n_free_delivery"], "itt_orders_per_user": freq_row["free_delivery"], "itt_cm_per_user": cm_row["free_delivery"]},
            {"experiment_group": "control", "assigned_users": bal["n_control"], "itt_orders_per_user": freq_row["control"], "itt_cm_per_user": cm_row["control"]},
        ])
        comp_itt = itt_df.merge(purchaser_df, on="experiment_group", how="left")
        st.dataframe(
            comp_itt.style.format({
                "assigned_users": "{:,}", "itt_orders_per_user": "{:.4f}", "itt_cm_per_user": "₹{:,.2f}",
                "night_purchasers": "{:,}", "orders_per_purchaser": "{:.3f}",
                "gmv_per_purchaser": "₹{:,.0f}", "cm_per_purchaser": "₹{:,.2f}",
            }),
            use_container_width=True,
            hide_index=True,
        )

        st.download_button(
            "⬇ Download Experiment Statistical Results (CSV)",
            mdf.to_csv(index=False).encode("utf-8"),
            file_name="zippto_experiment_results.csv",
            mime="text/csv",
        )

    with tab3:
        st.markdown(f"**Sample Ratio Mismatch (SRM):** χ² = `{bal['srm_chi2']:.4f}`, p = `{bal['srm_p_value']:.4f}` → **{'PASS' if bal['srm_pass'] else 'CHECK'}**")
        st.markdown(f"**City Distribution Independence:** χ² = `{bal['city_chi2']:.4f}`, p = `{bal['city_p_value']:.4f}`")
        st.subheader("Pre-Experiment Covariate Balance")
        st.dataframe(
            bal["covariates_df"].style.format({
                "free_delivery_mean": "{:.4f}", "control_mean": "{:.4f}",
                "diff": "{:+.4f}", "smd": "{:+.4f}", "p_value": "{:.4f}",
            }),
            use_container_width=True,
            hide_index=True,
        )
        st.subheader("City Assignment Balance")
        st.dataframe(
            bal["city_balance_df"].style.format({
                "free_delivery": "{:,}", "control": "{:,}",
                "free_delivery_pct": "{:.2f}%", "control_pct": "{:.2f}%",
            }),
            use_container_width=True,
            hide_index=True,
        )

    with tab4:
        st.subheader("Heterogeneous Treatment Effects by City")
        ce = res["city_effects_df"]
        fig_ce = go.Figure()
        fig_ce.add_trace(go.Bar(x=ce["city"], y=ce["free_cm_per_user"], name="Free Delivery CM/User", marker_color=THEME["red"]))
        fig_ce.add_trace(go.Bar(x=ce["city"], y=ce["control_cm_per_user"], name="Control CM/User (₹25 Fee)", marker_color=THEME["emerald"]))
        fig_ce.update_layout(barmode="group")
        fig_ce.add_hline(y=0, line_color=THEME["text_secondary"], line_width=1)
        st.plotly_chart(apply_dark_theme(fig_ce, "Night CM per Assigned User by City (₹)", 360, "City", "CM / User (₹)"), use_container_width=True)
        st.dataframe(
            ce.style.format({
                "free_orders_per_user": "{:.3f}", "control_orders_per_user": "{:.3f}",
                "lift_pct": "{:+.2f}%", "free_cm_per_user": "₹{:,.2f}",
                "control_cm_per_user": "₹{:,.2f}", "cm_diff_per_user": "₹{:+,.2f}", "p_value": "{:.4g}",
            }),
            use_container_width=True,
            hide_index=True,
        )

        st.subheader("Heterogeneous Treatment Effects by Pre-Experiment Frequency Segment")
        se = res["segment_effects_df"]
        st.dataframe(
            se.style.format({
                "n_users": "{:,}", "free_orders_per_user": "{:.3f}", "control_orders_per_user": "{:.3f}",
                "lift_pct": "{:+.2f}%", "free_cm_per_user": "₹{:,.2f}",
                "control_cm_per_user": "₹{:,.2f}", "cm_diff_per_user": "₹{:+,.2f}", "p_value": "{:.4g}",
            }),
            use_container_width=True,
            hide_index=True,
        )
