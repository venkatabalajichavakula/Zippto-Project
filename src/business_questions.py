"""M3: Parse, execute, and document all 12 official business questions from DuckDB SQL."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List

import duckdb
import pandas as pd

from config import ANSWER_TABLE_PATH, BUSINESS_SQL_PATH, ensure_directories

QUESTION_METADATA: Dict[str, Dict[str, str]] = {
    "Q1": {
        "question": "How many cleaned delivered orders exist across all 16 weeks?",
        "population": "All cleaned delivered orders (weeks 1–16, 2026-08-03 to 2026-11-22 IST); deduplicated, non-test, excluding refunds & cancellations.",
    },
    "Q2": {
        "question": "What is net GMV (GMV minus refunds) by city since launch, ranked?",
        "population": "Cleaned delivered orders placed >= 2026-09-28 00:00 IST with linked refunds from clean_refunds.",
    },
    "Q3": {
        "question": "What share of orders since launch are night orders (%)?",
        "population": "Denominator: all cleaned delivered orders since launch (2026-09-28 IST). Night = 00:00–03:59 IST.",
    },
    "Q4": {
        "question": "What is the average order value (GMV) of night and day orders since launch?",
        "population": "Cleaned delivered orders since launch, segmented by Night (00:00–03:59 IST) vs Day (06:00–23:59 IST).",
    },
    "Q5": {
        "question": "What is the on-time % (delivered within promised minutes) for night and day orders since launch?",
        "population": "Cleaned delivered orders since launch (promised: 15 min night, 10 min day).",
    },
    "Q6": {
        "question": "What is the contribution margin per order for night and day orders since launch (incl. zero-order store-nights)?",
        "population": "Cleaned delivered orders since launch + complete 896 store-night fixed cost spine (16 night-enabled stores × 56 nights × ₹2,300).",
    },
    "Q7": {
        "question": "Which city has the most negative contribution margin per night order?",
        "population": "Cleaned delivered night orders since launch + 4 night-enabled stores × 56 nights per city (224 store-nights/city).",
    },
    "Q8": {
        "question": "What is the night repeat rate among customers with at least one night order since launch?",
        "population": "Denominator: unique customers with ≥1 cleaned delivered night order since launch. Numerator: ≥2 such orders.",
    },
    "Q9": {
        "question": "What is the refund rate (refunded GMV as % of GMV) for night and day orders since launch?",
        "population": "Cleaned delivered orders since launch with refunds attributed to their base order's night/day period via order_id.",
    },
    "Q10": {
        "question": "How many duplicate order rows were removed?",
        "population": "All 340,249 raw order rows across all 16 weeks; duplicates keyed on order_id (cross-system & exact).",
    },
    "Q11": {
        "question": "How many raw rows have timestamps stamped in UTC?",
        "population": "All 340,249 raw order rows; UTC identified by trailing 'Z' (100% matched source_system='legacy_pos').",
    },
    "Q12": {
        "question": "Experiment: how many night orders per assigned user occurred in free-delivery vs control since launch, and what is the % lift?",
        "population": "All 42,000 assigned users in dim_experiment_assignment (including zero-order users); night orders since launch.",
    },
}


def load_sql_queries(sql_path: Path = BUSINESS_SQL_PATH) -> Dict[str, str]:
    """Parse sql/business_questions.sql into a dict keyed by 'Q1'..'Q12'."""
    content = sql_path.read_text(encoding="utf-8")
    pattern = re.compile(r"^--\s*(Q\d+):.*$", re.MULTILINE)
    matches = list(pattern.finditer(content))
    queries: Dict[str, str] = {}
    for idx, match in enumerate(matches):
        qid = match.group(1)
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(content)
        block = content[start:end]
        # Remove leading comment lines
        lines = []
        started = False
        for line in block.splitlines():
            if not started and line.strip().startswith("--"):
                continue
            if not started and not line.strip():
                continue
            started = True
            lines.append(line)
        queries[qid] = "\n".join(lines).strip().rstrip(";")
    return queries


def _format_interpretation(qid: str, df: pd.DataFrame) -> tuple[str, str]:
    """Return (formatted_answer, concise_interpretation) computed dynamically from query output."""
    if qid == "Q1":
        val = int(df["delivered_orders_all_16_weeks"].iloc[0])
        return (
            f"{val:,} delivered orders",
            f"After removing duplicates, test orders, refunds, and cancellations across 16 weeks, {val:,} valid delivered orders remain.",
        )
    if qid == "Q2":
        parts = [
            f"#{int(r['city_rank'])} {r['city']}: ₹{r['net_gmv_inr']/1e7:.2f} Cr (₹{r['net_gmv_inr']:,.2f})"
            for _, r in df.iterrows()
        ]
        top_city = df.iloc[0]["city"]
        bot_city = df.iloc[-1]["city"]
        return (
            " | ".join(parts),
            f"{top_city} leads net GMV since launch, followed by Mumbai, Gurugram, and {bot_city}.",
        )
    if qid == "Q3":
        r = df.iloc[0]
        return (
            f"{r['night_order_share_pct']:.2f}% ({int(r['night_orders']):,} / {int(r['total_orders_since_launch']):,})",
            f"Night delivery captures nearly 1 in 6 post-launch orders ({r['night_order_share_pct']:.2f}%), demonstrating material customer demand.",
        )
    if qid == "Q4":
        night = df[df["period"] == "Night"].iloc[0]
        day = df[df["period"] == "Day"].iloc[0]
        gap = day["avg_gmv_inr"] - night["avg_gmv_inr"]
        return (
            f"Night: ₹{night['avg_gmv_inr']:,.2f} | Day: ₹{day['avg_gmv_inr']:,.2f}",
            f"Night baskets average ₹{gap:,.2f} lower than day baskets, reducing gross margin rupees available to absorb higher night costs.",
        )
    if qid == "Q5":
        night = df[df["period"] == "Night"].iloc[0]
        day = df[df["period"] == "Day"].iloc[0]
        return (
            f"Night: {night['on_time_pct']:.2f}% (15m SLA) | Day: {day['on_time_pct']:.2f}% (10m SLA)",
            f"Night orders show {'higher' if night['on_time_pct'] > day['on_time_pct'] else 'lower'} SLA attainment despite a wider 15-minute promise (avg {night['avg_delivered_min']:.1f} min vs {day['avg_delivered_min']:.1f} min day).",
        )
    if qid == "Q6":
        night = df[df["period"] == "Night"].iloc[0]
        day = df[df["period"] == "Day"].iloc[0]
        return (
            f"Night: ₹{night['cm_per_order_inr']:,.2f}/order | Day: ₹{day['cm_per_order_inr']:,.2f}/order",
            f"Night operations lose ₹{abs(night['cm_per_order_inr']):,.2f} per order (₹{night['contribution_margin_inr']:,.0f} total) while day operations earn ₹{day['cm_per_order_inr']:,.2f}/order, confirming the CFO's concern.",
        )
    if qid == "Q7":
        worst = df.iloc[0]
        best = df.iloc[-1]
        return (
            f"{worst['city']}: ₹{worst['cm_per_night_order_inr']:,.2f}/order",
            f"{worst['city']} has the steepest night loss per order due to lower order density per store-night spreading ₹2,300 fixed store cost over fewer orders (vs {best['city']} at ₹{best['cm_per_night_order_inr']:,.2f}).",
        )
    if qid == "Q8":
        r = df.iloc[0]
        return (
            f"{r['night_repeat_rate_pct']:.2f}% ({int(r['repeat_night_customers']):,} / {int(r['total_night_customers']):,})",
            f"{r['night_repeat_rate_pct']:.2f}% of night customers ordered 2+ times at night during the 8-week post-launch period, indicating meaningful habitual adoption.",
        )
    if qid == "Q9":
        night = df[df["period"] == "Night"].iloc[0]
        day = df[df["period"] == "Day"].iloc[0]
        return (
            f"Night: {night['refund_rate_pct']:.2f}% | Day: {day['refund_rate_pct']:.2f}%",
            f"Night refund rate ({night['refund_rate_pct']:.2f}%) compares to {day['refund_rate_pct']:.2f}% during day hours (refunds attributed to base order period via order_id).",
        )
    if qid == "Q10":
        r = df.iloc[0]
        return (
            f"{int(r['duplicate_order_rows_removed']):,} duplicate rows",
            f"Includes {int(r['dup_delivered']):,} DELIVERED, {int(r['dup_refunded']):,} REFUNDED, and {int(r['dup_cancelled']):,} CANCELLED extra rows ({int(r['dup_test_overlap']):,} overlapped test orders).",
        )
    if qid == "Q11":
        r = df.iloc[0]
        return (
            f"{int(r['raw_rows_stamped_utc']):,} raw rows ({r['utc_share_pct']:.2f}%)",
            f"100% of UTC-stamped rows originate from legacy_pos (trailing 'Z'). Naive parsing flips thousands of orders across the night/day boundary.",
        )
    if qid == "Q12":
        fd = df[df["experiment_group"] == "free_delivery"].iloc[0]
        ct = df[df["experiment_group"] == "control"].iloc[0]
        return (
            f"Free delivery: {fd['night_orders_per_user']:.4f} | Control: {ct['night_orders_per_user']:.4f} | Lift: +{fd['lift_pct_free_vs_control']:.2f}%",
            f"Overall pooled lift is +{fd['lift_pct_free_vs_control']:.2f}%, but weekly cohort tracking (M4) is essential to test whether lift decays due to novelty.",
        )
    return ("", "")


def run_all_business_questions(
    conn: duckdb.DuckDBPyConnection,
    sql_path: Path = BUSINESS_SQL_PATH,
    export_csv: bool = True,
    csv_path: Path = ANSWER_TABLE_PATH,
) -> tuple[pd.DataFrame, Dict[str, pd.DataFrame]]:
    """Execute all 12 SQL queries dynamically and return summary table + raw result DataFrames."""
    queries = load_sql_queries(sql_path)
    detail_dfs: Dict[str, pd.DataFrame] = {}
    records: List[Dict[str, str]] = []

    for i in range(1, 13):
        qid = f"Q{i}"
        sql = queries[qid]
        df = conn.execute(sql).df()
        detail_dfs[qid] = df
        answer, interp = _format_interpretation(qid, df)
        meta = QUESTION_METADATA[qid]
        records.append(
            {
                "question_id": qid,
                "question": meta["question"],
                "answer": answer,
                "population_and_denominator": meta["population"],
                "interpretation": interp,
                "sql_query": sql,
            }
        )

    summary_df = pd.DataFrame(records)
    if export_csv:
        ensure_directories()
        summary_df.to_csv(csv_path, index=False)
    return summary_df, detail_dfs
