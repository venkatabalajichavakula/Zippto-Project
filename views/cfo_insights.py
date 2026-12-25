"""Page 9: CFO Insights, 4-Week Forecast (Bonus B), PDF Downloads (M6) & AI Judgment (M7)."""
from __future__ import annotations

from pathlib import Path

import duckdb
import streamlit as st

from config import CFO_MEMO_PATH, FINAL_REPORT_PATH, REPORTS_DIR
from src.charts import make_forecast_chart
from src.experiment import run_experiment_analysis
from src.financials import FilterState, get_financial_summary
from src.forecast import run_night_demand_forecast
from views.ui import fmt_inr, fmt_inr_exact, render_callout, render_kpi_card, render_page_header


def render(conn: duckdb.DuckDBPyConnection, filters: FilterState, db_path: str) -> None:
    render_page_header(
        "CFO Insights & Decision Memo",
        "Evidence-backed strategic recommendation, 4-week demand forecast, downloadable PDF reports, and AI Judgment record.",
        badge="M6 + M7 + BONUS B · BOARDROOM BRIEF",
    )

    by_period = get_financial_summary(conn, FilterState(since_launch_only=True), group_by=["period"])
    night_r = by_period[by_period["period"] == "Night"].iloc[0]
    day_r = by_period[by_period["period"] == "Day"].iloc[0]

    render_callout(
        "RECOMMENDATION: SELECTIVE CONTINUE — END FREE DELIVERY & RESTRUCTURE HYDERABAD / GURUGRAM",
        "Do <b>NOT</b> shut down Zippto Night Owl nationwide, and do <b>NOT</b> continue blanket free delivery. "
        "Instead: <b>(1)</b> Immediately reinstate the ₹25 night delivery fee across all cities (Bengaluru & Mumbai are already margin-positive at ₹25 fee). "
        "<b>(2)</b> Consolidate or reduce fixed night-store hours in Hyderabad (₹-52.14/order) and Gurugram (₹-50.68/order) from 4 stores/city to 2–3 hubs until density exceeds ~46–48 orders/store-night. "
        "<b>(3)</b> Re-evaluate night expansion after 60 days using contribution margin per store-night as the gate.",
        tone="positive",
    )

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card("Night Loss (Post-Launch)", fmt_inr(night_r["contribution_margin"]), f"{fmt_inr_exact(night_r['cm_per_order'])}/order", "negative", "vs ₹+97.17/order Day")
    with c2:
        render_kpi_card("Free-Delivery Fee Drag", fmt_inr(393850), "15,754 orders × ₹25", "negative", "W16 lift decayed to −0.03%")
    with c3:
        render_kpi_card("Annualised Savings (Est.)", fmt_inr(393850 * 6.5), "Ending free delivery alone", "positive", "56d → 365d run-rate")
    with c4:
        render_kpi_card("Store Breakeven Target", "~47 ord/night", "At ₹25 fee & ₹475 AOV", "warning", "BLR/MUM ≈ 40–45; HYD/GUR ≈ 22–24")

    # Three strongest pieces of evidence
    st.subheader("Three Strongest Pieces of Evidence")
    e1, e2, e3 = st.columns(3)
    with e1:
        st.markdown(
            """
            **1. Unit Economics Gap**
            - Night CM: **−₹21.52/order** (−₹6.32L total)
            - Day CM: **+₹97.17/order** (+₹1.40 Cr total)
            - Fixed night store cost adds **₹70.23/order** on top of ₹58 rider & ₹7 packaging costs.
            - **Nuance:** Bengaluru (+₹7.03/user) and Mumbai (+₹2.80/user) are **already profitable** in the ₹25-fee control group!
            """
        )
    with e2:
        st.markdown(
            """
            **2. Free-Delivery Novelty Collapse**
            - Pooled lift (+14.85%) hides steep weekly decay.
            - Lift falls from **+36.57% (W9)** to **−0.03% (W16)** (OLS slope −4.26 pp/wk, *p* = 0.0022, *R²* = 0.81).
            - Cost **₹3.94L** in foregone fees and **−₹19.17 CM/assigned user** (*p* < 0.0001).
            """
        )
    with e3:
        st.markdown(
            """
            **3. No Daytime Retention Halo**
            - Growth hypothesized night orders lift daytime habits.
            - Night-active users placed **3.44** day orders post-launch (pre: **3.45**) vs **3.97** for day-only users.
            - High night repeat rate (**85.72%**) shows habit *inside* the night window, not daytime spillover.
            """
        )

    # BONUS B: Four-Week Night Demand Forecast
    st.markdown("---")
    st.subheader("Bonus B: Four-Week Night Demand Forecast")
    with st.spinner("Fitting Holt-Winters damped seasonal model & backtesting..."):
        fc = run_night_demand_forecast(conn, cities=filters.cities or None)
    fm = fc["metrics"]
    fc1, fc2, fc3, fc4 = st.columns(4)
    with fc1:
        render_kpi_card("4-Week Forecast Total", f"{fm['forecast_4w_total']:,.0f}", f"Avg {fm['avg_daily_forecast']:.1f}/night", "neutral", f"95% PI: {fm['ci_4w_low']:,.0f}–{fm['ci_4w_high']:,.0f}")
    with fc2:
        render_kpi_card("Holt-Winters MAE", f"{fm['hw_mae']:.2f}", f"Baseline: {fm['baseline_mae']:.2f}", "positive", f"Holdout: last {fm['test_days']} days")
    with fc3:
        render_kpi_card("Holt-Winters RMSE", f"{fm['hw_rmse']:.2f}", f"Baseline: {fm['baseline_rmse']:.2f}", "positive", "25.8% lower RMSE vs naive" if fm["hw_rmse"] < fm["baseline_rmse"] else "")
    with fc4:
        render_kpi_card("Selected Model", "HW Damped", "Period = 7 days", "neutral", "Train: 42d · Test: 14d")

    st.plotly_chart(make_forecast_chart(fc["history_df"], fc["eval_df"], fc["forecast_df"]), use_container_width=True)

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
