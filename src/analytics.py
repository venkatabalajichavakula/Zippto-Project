"""Shared analytical queries: weekly trends, customer behaviour, and Bonus A daytime comparison."""
from __future__ import annotations

from typing import Dict, Optional

import duckdb
import numpy as np
import pandas as pd
from scipy import stats

from src.financials import FilterState


def get_weekly_performance(
    conn: duckdb.DuckDBPyConnection,
    filters: Optional[FilterState] = None,
) -> pd.DataFrame:
    """Return weekly orders, GMV, net revenue, and contribution margin split by Night/Day."""
    f = filters or FilterState(since_launch_only=False)
    where_sql, params = f.build_where()
    return conn.execute(f"""
        SELECT
            week_num,
            MIN(order_date_ist) AS week_start,
            period,
            COUNT(*) AS orders,
            SUM(gmv) AS gmv,
            SUM(refund_amount) AS refunds,
            SUM(net_gmv) AS net_gmv,
            SUM(net_revenue) AS net_revenue,
            SUM(contribution_margin) AS contribution_margin,
            AVG(contribution_margin) AS cm_per_order,
            AVG(gmv) AS aov,
            AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) * 100.0 AS on_time_pct,
            (SUM(refund_amount) / NULLIF(SUM(gmv), 0)) * 100.0 AS refund_rate_pct
        FROM fact_orders
        {where_sql}
        GROUP BY week_num, period
        ORDER BY week_num, period
    """, params).df()


def get_customer_behaviour_summary(
    conn: duckdb.DuckDBPyConnection,
    filters: Optional[FilterState] = None,
) -> Dict[str, object]:
    """Compute night repeat rate, order frequency distribution, cohorts, and Bonus A daytime comparison."""
    f = filters or FilterState(since_launch_only=True)
    where_sql, params = f.build_where()

    # Night order frequency per customer (within filtered scope)
    cust_night_df = conn.execute(f"""
        SELECT
            customer_id,
            city,
            experiment_group,
            COUNT(*) AS night_orders,
            SUM(gmv) AS night_gmv,
            SUM(contribution_margin) AS night_cm,
            MIN(week_num) AS first_night_week
        FROM fact_orders
        {where_sql + ' AND ' if where_sql else 'WHERE '}is_night = TRUE
        GROUP BY customer_id, city, experiment_group
    """, params).df()

    total_night_cust = len(cust_night_df)
    repeat_night_cust = int((cust_night_df["night_orders"] >= 2).sum()) if total_night_cust else 0
    repeat_rate_pct = (repeat_night_cust / total_night_cust * 100.0) if total_night_cust else 0.0

    # Frequency buckets
    if total_night_cust:
        buckets = pd.cut(
            cust_night_df["night_orders"],
            bins=[0, 1, 2, 3, 4, 1000],
            labels=["1 order", "2 orders", "3 orders", "4 orders", "5+ orders"],
        )
        freq_df = (
            buckets.value_counts()
            .sort_index()
            .rename_axis("night_order_bucket")
            .reset_index(name="customers")
        )
        freq_df["share_pct"] = 100.0 * freq_df["customers"] / total_night_cust
    else:
        freq_df = pd.DataFrame(columns=["night_order_bucket", "customers", "share_pct"])

    # Repeat rate by city & experiment group
    city_repeat_df = (
        cust_night_df.groupby("city", as_index=False)
        .agg(
            night_customers=("customer_id", "count"),
            repeat_customers=("night_orders", lambda s: int((s >= 2).sum())),
            avg_night_orders=("night_orders", "mean"),
        )
        if total_night_cust
        else pd.DataFrame(columns=["city", "night_customers", "repeat_customers", "avg_night_orders"])
    )
    if not city_repeat_df.empty:
        city_repeat_df["repeat_rate_pct"] = (
            100.0 * city_repeat_df["repeat_customers"] / city_repeat_df["night_customers"]
        )

    # Cohort retention matrix: customers grouped by first night week (W9..W16)
    cohort_query = f"""
        WITH first_night AS (
            SELECT
                customer_id,
                MIN(week_num) AS cohort_week
            FROM fact_orders
            {where_sql + ' AND ' if where_sql else 'WHERE '}is_night = TRUE
            GROUP BY customer_id
        ),
        activity AS (
            SELECT
                f.cohort_week,
                o.week_num - f.cohort_week AS weeks_since_first,
                COUNT(DISTINCT o.customer_id) AS active_customers
            FROM first_night f
            JOIN fact_orders o
              ON f.customer_id = o.customer_id
             AND o.is_night = TRUE
            {where_sql.replace('WHERE ', 'AND ') if where_sql else ''}
            GROUP BY f.cohort_week, o.week_num - f.cohort_week
        )
        SELECT * FROM activity ORDER BY cohort_week, weeks_since_first
    """
    cohort_raw = conn.execute(cohort_query, params + params).df()
    if not cohort_raw.empty:
        cohort_pivot = cohort_raw.pivot(
            index="cohort_week", columns="weeks_since_first", values="active_customers"
        ).fillna(0)
        cohort_sizes = cohort_pivot[0].copy()
        cohort_retention = cohort_pivot.div(cohort_sizes, axis=0) * 100.0
    else:
        cohort_retention = pd.DataFrame()
        cohort_sizes = pd.Series(dtype=float)

    # BONUS A: Night customer daytime behaviour vs day-only customers (observational!)
    # Uses city filter only (not period filter) so both groups are fairly compared on identical post-launch window.
    city_filter_sql = ""
    b_params: list = []
    if f.cities:
        placeholders = ", ".join(["?"] * len(f.cities))
        city_filter_sql = f"AND c.city IN ({placeholders})"
        b_params.extend(f.cities)
    if f.experiment_groups:
        placeholders = ", ".join(["?"] * len(f.experiment_groups))
        city_filter_sql += f" AND e.experiment_group IN ({placeholders})"
        b_params.extend(f.experiment_groups)

    bonus_df = conn.execute(f"""
        WITH users AS (
            SELECT c.customer_id, c.city, e.experiment_group
            FROM dim_customers c
            JOIN dim_experiment_assignment e ON c.customer_id = e.customer_id
            WHERE 1=1 {city_filter_sql}
        ),
        post_stats AS (
            SELECT
                customer_id,
                COUNT(*) FILTER (WHERE is_night) AS post_night_orders,
                COUNT(*) FILTER (WHERE NOT is_night) AS post_day_orders,
                COALESCE(SUM(gmv) FILTER (WHERE NOT is_night), 0.0) AS post_day_gmv,
                COALESCE(SUM(contribution_margin) FILTER (WHERE NOT is_night), 0.0) AS post_day_cm,
                COALESCE(SUM(gmv), 0.0) AS post_total_gmv,
                COALESCE(SUM(contribution_margin), 0.0) AS post_total_cm
            FROM fact_orders
            WHERE is_since_launch = TRUE
            GROUP BY customer_id
        ),
        pre_stats AS (
            SELECT
                customer_id,
                COUNT(*) AS pre_day_orders,
                COALESCE(SUM(gmv), 0.0) AS pre_day_gmv
            FROM fact_orders
            WHERE is_since_launch = FALSE
            GROUP BY customer_id
        )
        SELECT
            u.customer_id,
            u.city,
            COALESCE(p.post_night_orders, 0) AS post_night_orders,
            COALESCE(p.post_day_orders, 0) AS post_day_orders,
            COALESCE(p.post_day_gmv, 0.0) AS post_day_gmv,
            COALESCE(p.post_day_cm, 0.0) AS post_day_cm,
            COALESCE(p.post_total_gmv, 0.0) AS post_total_gmv,
            COALESCE(p.post_total_cm, 0.0) AS post_total_cm,
            COALESCE(pre.pre_day_orders, 0) AS pre_day_orders,
            COALESCE(pre.pre_day_gmv, 0.0) AS pre_day_gmv,
            CASE
                WHEN COALESCE(p.post_night_orders, 0) > 0 THEN 'Night Active (1+ night)'
                WHEN COALESCE(p.post_day_orders, 0) > 0 THEN 'Day-Only Active'
                ELSE 'Inactive Post-Launch'
            END AS customer_type
        FROM users u
        LEFT JOIN post_stats p ON u.customer_id = p.customer_id
        LEFT JOIN pre_stats pre ON u.customer_id = pre.customer_id
    """, b_params).df()

    bonus_summary = (
        bonus_df.groupby("customer_type", as_index=False)
        .agg(
            customers=("customer_id", "count"),
            avg_pre_day_orders=("pre_day_orders", "mean"),
            avg_pre_day_gmv=("pre_day_gmv", "mean"),
            avg_post_day_orders=("post_day_orders", "mean"),
            avg_post_day_gmv=("post_day_gmv", "mean"),
            avg_post_day_cm=("post_day_cm", "mean"),
            avg_post_total_gmv=("post_total_gmv", "mean"),
            avg_post_total_cm=("post_total_cm", "mean"),
            day_repeat_rate_pct=("post_day_orders", lambda s: float((s >= 2).mean() * 100.0)),
        )
    )
    bonus_summary["order_change_vs_pre"] = (
        bonus_summary["avg_post_day_orders"] - bonus_summary["avg_pre_day_orders"]
    )

    # Difference-in-differences observational check (Night Active vs Day-Only Active)
    night_act = bonus_df[bonus_df["customer_type"] == "Night Active (1+ night)"]
    day_only = bonus_df[bonus_df["customer_type"] == "Day-Only Active"]
    if len(night_act) > 10 and len(day_only) > 10:
        t_day, p_day = stats.ttest_ind(
            night_act["post_day_orders"], day_only["post_day_orders"], equal_var=False
        )
        t_pre, p_pre = stats.ttest_ind(
            night_act["pre_day_orders"], day_only["pre_day_orders"], equal_var=False
        )
        did_est = (
            (night_act["post_day_orders"].mean() - night_act["pre_day_orders"].mean())
            - (day_only["post_day_orders"].mean() - day_only["pre_day_orders"].mean())
        )
        bonus_tests = {
            "post_day_diff": float(night_act["post_day_orders"].mean() - day_only["post_day_orders"].mean()),
            "post_day_p": float(p_day),
            "pre_day_diff": float(night_act["pre_day_orders"].mean() - day_only["pre_day_orders"].mean()),
            "pre_day_p": float(p_pre),
            "did_estimate_day_orders": float(did_est),
            "night_active_n": int(len(night_act)),
            "day_only_n": int(len(day_only)),
        }
    else:
        bonus_tests = {}

    return {
        "total_night_customers": total_night_cust,
        "repeat_night_customers": repeat_night_cust,
        "repeat_rate_pct": repeat_rate_pct,
        "freq_df": freq_df,
        "city_repeat_df": city_repeat_df,
        "cohort_retention": cohort_retention,
        "cohort_sizes": cohort_sizes,
        "top_customers_df": cust_night_df.sort_values("night_orders", ascending=False).head(50),
        "bonus_summary_df": bonus_summary,
        "bonus_tests": bonus_tests,
    }


def get_day_of_week_profile(
    conn: duckdb.DuckDBPyConnection,
    filters: Optional[FilterState] = None,
) -> pd.DataFrame:
    """Return day-of-week distribution comparing Night vs Day demand."""
    f = filters or FilterState(since_launch_only=True)
    where_sql, params = f.build_where()
    return conn.execute(f"""
        SELECT
            EXTRACT(ISODOW FROM order_date_ist)::INTEGER AS dow_num,
            day_of_week,
            period,
            COUNT(*) AS orders,
            AVG(gmv) AS aov,
            AVG(contribution_margin) AS cm_per_order
        FROM fact_orders
        {where_sql}
        GROUP BY dow_num, day_of_week, period
        ORDER BY dow_num, period
    """, params).df()
