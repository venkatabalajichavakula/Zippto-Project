"""Page 7: Data Quality & Cleaning Audit (M1)."""
from __future__ import annotations

import duckdb
import plotly.graph_objects as go
import streamlit as st

from config import THEME
from src.charts import apply_dark_theme
from src.cleaning import (
    generate_data_quality_audit,
    get_city_spelling_breakdown,
    get_row_waterfall,
    get_utc_impact_summary,
)
from views.ui import render_callout, render_kpi_card, render_page_header


def render(conn: duckdb.DuckDBPyConnection) -> None:
    render_page_header(
        "Data Quality & Cleaning Audit",
        "Complete M1 forensic audit of every planted data issue, overlapping vs unique removals, timezone impact, and validation status.",
        badge="M1 · DATA ENGINEERING AUDIT",
    )

    dq_df = generate_data_quality_audit(conn, export_csv=False)
    wf_df = get_row_waterfall(conn)
    utc = get_utc_impact_summary(conn)
    city_map_df = get_city_spelling_breakdown(conn)

    raw_cnt = int(wf_df.iloc[0]["row_delta"])
    final_cnt = int(wf_df.iloc[-1]["row_delta"])
    dups_removed = abs(int(wf_df.iloc[1]["row_delta"]))
    test_unique_removed = abs(int(wf_df.iloc[2]["row_delta"]))
    refunds_sep = abs(int(wf_df.iloc[3]["row_delta"]))
    cancelled_sep = abs(int(wf_df.iloc[4]["row_delta"]))
    all_pass = (dq_df["validation_status"] == "PASS").all()

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_kpi_card("Raw Order Rows", f"{raw_cnt:,}", "orders.csv untouched", "neutral")
    with c2:
        render_kpi_card("Cleaned Delivered Orders", f"{final_cnt:,}", f"Retained {final_cnt/raw_cnt*100:.1f}%", "positive")
    with c3:
        render_kpi_card("Unique Dups / Tests Removed", f"{dups_removed:,} / {test_unique_removed:,}", f"Refunds: {refunds_sep:,} · Canc: {cancelled_sep:,}", "warning")
    with c4:
        render_kpi_card("Validation Checks", f"{(dq_df['validation_status']=='PASS').sum()}/{len(dq_df)} PASS", "Zero integrity failures" if all_pass else "Check failures", "positive" if all_pass else "negative")

    render_callout(
        f"Why Timezone Conversion Matters — {utc['flipped_night_day']:,} Orders Flip Between Night & Day",
        f"Out of <b>{utc['legacy_pos_delivered']:,}</b> cleaned delivered <code>legacy_pos</code> orders stamped in UTC (trailing <code>'Z'</code>), "
        f"naive parsing without converting to <b>Asia/Kolkata (IST, +05:30)</b> misclassifies <b>{utc['misclassified_as_day_if_naive']:,}</b> night orders as daytime "
        f"and <b>{utc['misclassified_as_night_if_naive']:,}</b> morning orders as night, plus flips <b>{utc['flipped_launch_cutoff']:,}</b> orders across the Sep 28 launch cutoff.",
        tone="warning",
    )

    col_l, col_r = st.columns([1.25, 1])
    with col_l:
        measures = ["absolute"] + ["relative"] * (len(wf_df) - 2) + ["total"]
        fig_wf = go.Figure(
            go.Waterfall(
                orientation="v",
                measure=measures,
                x=wf_df["stage"].tolist(),
                y=wf_df["row_delta"].tolist(),
                text=[f"{int(v):,}" for v in wf_df["row_delta"]],
                textposition="outside",
                increasing=dict(marker=dict(color=THEME["emerald"])),
                decreasing=dict(marker=dict(color=THEME["amber"])),
                totals=dict(marker=dict(color=THEME["blue"])),
            )
        )
        st.plotly_chart(apply_dark_theme(fig_wf, "Unique Row Reconciliation: Raw → Cleaned Delivered", 390, "", "Row Count", False), use_container_width=True)

    with col_r:
        fig_city = go.Figure(
            go.Bar(
                y=city_map_df["raw_city"],
                x=city_map_df["raw_rows"],
                orientation="h",
                marker_color=[THEME["amber"] if n > 0 else THEME["emerald"] for n in city_map_df["normalised_rows"]],
                text=[f"{int(v):,}" for v in city_map_df["raw_rows"]],
                textposition="outside",
            )
        )
        st.plotly_chart(apply_dark_theme(fig_city, "13 Raw City Spellings → 4 Canonical Cities", 390, "Raw Rows", "", False), use_container_width=True)

    st.subheader("Full Data Quality Audit Table")
    st.caption(
        "**Important:** Issue counts below can **overlap** (e.g. 17 duplicate `order_id` rows also carried `is_test = TRUE`). "
        "See the waterfall above for exact non-overlapping row dispositions."
    )
    st.dataframe(dq_df, use_container_width=True, hide_index=True)

    st.download_button(
        "⬇ Download Data Quality Audit (CSV)",
        dq_df.to_csv(index=False).encode("utf-8"),
        file_name="data_quality_audit.csv",
        mime="text/csv",
    )

    with st.expander("🔍 Inspect UTC vs IST Hour Shift Evidence"):
        shift_df = conn.execute("""
            SELECT
                EXTRACT(HOUR FROM (created_at_ist - INTERVAL '5 hours 30 minutes'))::INTEGER AS raw_utc_hour,
                COUNT(*) AS raw_utc_rows,
                order_hour_ist AS converted_ist_hour
            FROM clean_orders_delivered
            WHERE is_utc_timestamp = TRUE
            GROUP BY raw_utc_hour, converted_ist_hour
            ORDER BY raw_utc_hour, converted_ist_hour
        """).df()
        st.dataframe(shift_df, use_container_width=True, hide_index=True)
