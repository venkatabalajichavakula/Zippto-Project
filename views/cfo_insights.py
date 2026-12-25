"""Page 9: CFO Insights, 4-Week Forecast (Bonus B), PDF Downloads (M6) & AI Judgment (M7)."""
from __future__ import annotations

import duckdb
import streamlit as st

from config import CFO_MEMO_PATH, FINAL_REPORT_PATH, REPORTS_DIR
from src.analytics import get_customer_behaviour_summary
from src.charts import make_forecast_chart
from src.experiment import run_experiment_analysis
from src.financials import FilterState, get_financial_summary, get_store_night_summary
from src.forecast import run_night_demand_forecast
from views.ui import fmt_inr, fmt_inr_exact, render_callout, render_kpi_card, render_page_header


@st.cache_data(show_spinner=False)
def _cached_cfo_exp(db_path: str) -> dict:
    with duckdb.connect(db_path, read_only=True) as c:
        return run_experiment_analysis(c, n_boot=1000)


def render(conn: duckdb.DuckDBPyConnection, filters: FilterState, db_path: str) -> None:
    render_page_header(
        "CFO Insights & Decision Memo",
        "Evidence-backed strategic recommendation, 4-week demand forecast, downloadable PDF reports, and AI Judgment record.",
        badge="M6 + M7 + BONUS B · BOARDROOM BRIEF",
    )

    by_period = get_financial_summary(conn, FilterState(since_launch_only=True), group_by=["period"])
    night_r = by_period[by_period["period"] == "Night"].iloc[0]
    day_r = by_period[by_period["period"] == "Day"].iloc[0]
    city_night = get_financial_summary(
        conn, FilterState(periods=("Night",), since_launch_only=True), group_by=["city"]
    ).sort_values("cm_per_order")
    sn_sum = get_store_night_summary(conn)
    exp = _cached_cfo_exp(db_path)
    nt = exp["novelty_trend"]
    sf = exp["summary_financials"]
    mdf = exp["metrics_df"]
    ce = exp["city_effects_df"]
    freq_row = mdf[mdf["metric"] == "Night Orders / Assigned User"].iloc[0]
    cm_user_row = mdf[mdf["metric"] == "Night Total CM / Assigned User (₹)"].iloc[0]
    cb = get_customer_behaviour_summary(conn, FilterState(since_launch_only=True))
    bs = cb["bonus_summary_df"]
    na_row = bs[bs["customer_type"] == "Night Active (1+ night)"].iloc[0]
    do_row = bs[bs["customer_type"] == "Day-Only Active"].iloc[0]

    worst_city = city_night.iloc[0]
    second_worst = city_night.iloc[1]
    blr_eff = ce[ce["city"] == "Bengaluru"].iloc[0]
    mum_eff = ce[ce["city"] == "Mumbai"].iloc[0]
    avg_be = float(sn_sum["breakeven_orders_per_night"].mean())
    avg_store_cost_po = float(night_r["night_store_cost"] / night_r["orders"])
    annual_savings_est = float(sf["fee_foregone_inr"] * (365.0 / 56.0))

    render_callout(
        "RECOMMENDATION: SELECTIVE CONTINUE — END FREE DELIVERY & RESTRUCTURE LOW-DENSITY CITIES",
        f"Do <b>NOT</b> shut down Zippto Night Owl nationwide, and do <b>NOT</b> continue blanket free delivery. "
        f"Instead: <b>(1)</b> Immediately reinstate the ₹25 night delivery fee across all cities (Bengaluru and Mumbai are already margin-positive at ₹25 fee). "
        f"<b>(2)</b> Consolidate fixed night-store hours in <b>{worst_city['city']}</b> ({fmt_inr_exact(worst_city['cm_per_order'])}/order) and "
        f"<b>{second_worst['city']}</b> ({fmt_inr_exact(second_worst['cm_per_order'])}/order) from 4 stores/city to 2–3 hubs until density exceeds ~{avg_be:.0f} orders/store-night. "
        f"<b>(3)</b> Re-evaluate night expansion after 60 days using store-night contribution margin as the gate.",
        tone="positive",
    )

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card(
            "Night CM (Official)",
            fmt_inr(night_r["contribution_margin"]),
            f"{fmt_inr_exact(night_r['cm_per_order'])}/order (vs {fmt_inr_exact(day_r['cm_per_order'])} Day)",
            "negative",
            f"Refund-adj: {fmt_inr_exact(night_r['cm_per_order_refund_adj'])}/ord",
        )
    with c2:
        render_kpi_card(
            "Free-Delivery Fee Drag",
            fmt_inr(sf["fee_foregone_inr"]),
            f"{sf['fd_night_orders']:,} orders × ₹25",
            "negative",
            f"W16 lift decayed to {nt['week16_lift_pct']:+.2f}%",
        )
    with c3:
        render_kpi_card(
            "Annualised Fee Run-Rate",
            fmt_inr(annual_savings_est),
            "56d → 365d linear projection",
            "positive",
            "Assumes steady demand volume",
        )
    with c4:
        render_kpi_card(
            "Avg Store Breakeven",
            f"~{avg_be:.0f} ord/night",
            f"BLR/MUM: ~{(city_night[city_night['city']=='Bengaluru']['orders'].iloc[0]/224):.0f} / ~{(city_night[city_night['city']=='Mumbai']['orders'].iloc[0]/224):.0f}",
            "warning",
            f"HYD/GUR: ~{(city_night[city_night['city']=='Hyderabad']['orders'].iloc[0]/224):.0f} / ~{(city_night[city_night['city']=='Gurugram']['orders'].iloc[0]/224):.0f}",
        )

    # Three strongest pieces of evidence (100% live values)
    st.subheader("Three Strongest Pieces of Evidence")
    e1, e2, e3 = st.columns(3)
    with e1:
        st.markdown(
            f"""
            **1. Unit Economics Gap**
            - Official Night CM: **{fmt_inr_exact(night_r['cm_per_order'])}/order** ({fmt_inr(night_r['contribution_margin'])} total)
            - Refund-Adj Night CM: **{fmt_inr_exact(night_r['cm_per_order_refund_adj'])}/order** (22% margin sensitivity)
            - Official Day CM: **{fmt_inr_exact(day_r['cm_per_order'])}/order** ({fmt_inr(day_r['contribution_margin'])} total)
            - Fixed night store cost adds **₹{avg_store_cost_po:,.2f}/order** atop ₹58 rider & ₹7 packaging.
            - **Nuance:** Bengaluru (**+₹{blr_eff['control_cm_per_user']:.2f}/user**) and Mumbai (**+₹{mum_eff['control_cm_per_user']:.2f}/user**) are **already profitable** in the ₹25-fee control arm.
            """
        )
    with e2:
        st.markdown(
            f"""
            **2. Free-Delivery Novelty Collapse**
            - Pooled lift (**{freq_row['rel_lift_pct']:+.2f}%**) hides steep weekly decay.
            - Lift falls from **{nt['week9_lift_pct']:+.2f}% (W9)** to **{nt['week16_lift_pct']:+.2f}% (W16)** (OLS slope **{nt['slope_pct_pts_per_week']:.2f} pp/wk**, *p* = {nt['slope_p_value']:.4f}, *R²* = {nt['r_squared']:.2f}).
            - Cost **{fmt_inr(sf['fee_foregone_inr'])}** in foregone fees and **₹{cm_user_row['abs_diff']:.2f} CM/assigned user** (*p* = {cm_user_row['p_value']:.2e}).
            """
        )
    with e3:
        st.markdown(
            f"""
            **3. No Daytime Retention Halo**
            - Growth hypothesized night orders lift daytime habits.
            - Night-active users placed **{na_row['avg_post_day_orders']:.2f}** day orders post-launch (pre: **{na_row['avg_pre_day_orders']:.2f}**) vs **{do_row['avg_post_day_orders']:.2f}** for day-only users.
            - High night repeat rate (**{cb['repeat_rate_pct']:.2f}%**) reflects habit *inside* the night window, not daytime spillover.
            """
        )

    # BONUS B: Four-Week Night Demand Forecast
    st.markdown("---")
    st.subheader("Bonus B: Four-Week Night Demand Forecast")
    with st.spinner("Fitting Holt-Winters damped seasonal model & backtesting..."):
        fc = run_night_demand_forecast(conn, cities=filters.cities or None)
    fm = fc["metrics"]
    rmse_delta_pct = (1.0 - fm["hw_rmse"] / fm["baseline_rmse"]) * 100.0 if fm["baseline_rmse"] else 0.0
    fc1, fc2, fc3, fc4 = st.columns(4)
    with fc1:
        render_kpi_card("4-Week Forecast Total", f"{fm['forecast_4w_total']:,.0f}", f"Avg {fm['avg_daily_forecast']:.1f}/night", "neutral", f"95% PI: {fm['ci_4w_low']:,.0f}–{fm['ci_4w_high']:,.0f}")
    with fc2:
        render_kpi_card("Holt-Winters MAE", f"{fm['hw_mae']:.2f}", f"Baseline: {fm['baseline_mae']:.2f}", "positive" if fm["hw_mae"] <= fm["baseline_mae"] else "warning", f"Holdout: last {fm['test_days']} days")
    with fc3:
        render_kpi_card("Holt-Winters RMSE", f"{fm['hw_rmse']:.2f}", f"Baseline: {fm['baseline_rmse']:.2f}", "positive" if fm["hw_rmse"] <= fm["baseline_rmse"] else "warning", f"{rmse_delta_pct:.1f}% lower RMSE vs naive")
    with fc4:
        render_kpi_card("Selected Model", "HW Damped", "Period = 7 days", "neutral", f"Train: {fm['train_days']}d · Test: {fm['test_days']}d")

    st.plotly_chart(make_forecast_chart(fc["history_df"], fc["eval_df"], fc["forecast_df"]), use_container_width=True)
    st.caption(
        "*Forecast limitation:* Based on 56 post-launch days (8 weeks); assumes stationary pricing, SLA, and macro demand. "
        "Re-calibrating fee policy (ending free delivery) may reduce short-term night volume below the statistical baseline — treat as scenario guidance, not a guaranteed outcome."
    )

    with st.expander("🔍 Hourly Disaggregated 4-Week Night Forecast & Backtest Table"):
        st.dataframe(fc["hourly_forecast_df"].style.format({"share": "{:.2%}", "forecast_4w_orders": "{:,.0f}", "avg_nightly_orders": "{:.1f}"}), use_container_width=True, hide_index=True)
        st.dataframe(fc["eval_df"].style.format({"actual": "{:.0f}", "baseline_pred": "{:.1f}", "model_pred": "{:.1f}"}), use_container_width=True, hide_index=True)

    # PDF Report Downloads (M6)
    st.markdown("---")
    st.subheader("M6: Generated PDF Executive Deliverables")
    d1, d2 = st.columns(2)
    with d1:
        if CFO_MEMO_PATH.exists():
            st.download_button(
                "📄 Download 1-Page CFO Memo (PDF)",
                CFO_MEMO_PATH.read_bytes(),
                file_name="Zippto_Night_Owl_CFO_Memo.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
        else:
            st.warning("CFO Memo PDF not generated yet.")
    with d2:
        if FINAL_REPORT_PATH.exists():
            st.download_button(
                "📘 Download Full Technical Analysis Report (PDF)",
                FINAL_REPORT_PATH.read_bytes(),
                file_name="Zippto_Night_Owl_Final_Report.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
        else:
            st.warning("Final Report PDF not generated yet.")

    # M7 AI Judgment preview
    ai_j_path = REPORTS_DIR / "ai_judgment.md"
    if ai_j_path.exists():
        with st.expander("🤖 M7: AI Judgment, Verification Process & Documented Mistake"):
            st.markdown(ai_j_path.read_text(encoding="utf-8"))
