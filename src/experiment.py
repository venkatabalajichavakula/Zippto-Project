"""M4: Rigorous free-delivery A/B experiment analysis (user-level randomisation)."""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import duckdb
import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.proportion import proportion_confint, proportions_ztest
import statsmodels.api as sm


def _build_user_table(
    conn: duckdb.DuckDBPyConnection,
    cities: Optional[Tuple[str, ...]] = None,
) -> pd.DataFrame:
    """Build complete assigned-user table (including zero-order users) for pre and post windows."""
    city_clause = ""
    params: List[object] = []
    if cities:
        placeholders = ", ".join(["?"] * len(cities))
        city_clause = f"WHERE c.city IN ({placeholders})"
        params.extend(cities)

    query = f"""
        WITH users AS (
            SELECT
                e.customer_id,
                e.experiment_group,
                e.assigned_at,
                c.city,
                c.signup_date,
                DATE_DIFF('day', c.signup_date, DATE '2026-09-28') AS tenure_days_at_launch
            FROM dim_experiment_assignment e
            JOIN dim_customers c ON e.customer_id = c.customer_id
            {city_clause}
        ),
        pre_agg AS (
            SELECT
                customer_id,
                COUNT(*) AS pre_orders,
                SUM(gmv) AS pre_gmv,
                SUM(discount) AS pre_discount,
                AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) AS pre_on_time_rate
            FROM fact_orders
            WHERE is_since_launch = FALSE
            GROUP BY customer_id
        ),
        post_night_agg AS (
            SELECT
                customer_id,
                COUNT(*) AS post_night_orders,
                SUM(gmv) AS post_night_gmv,
                SUM(refund_amount) AS post_night_refunds,
                SUM(discount) AS post_night_discount,
                SUM(delivery_fee) AS post_night_delivery_fee,
                SUM(net_revenue) AS post_night_net_revenue,
                SUM(rider_cost) AS post_night_rider_cost,
                SUM(packaging_cost) AS post_night_packaging_cost,
                SUM(night_store_cost_alloc) AS post_night_store_cost,
                SUM(contribution_margin) AS post_night_cm,
                SUM(net_revenue - rider_cost - packaging_cost) AS post_night_var_cm
            FROM fact_orders
            WHERE is_since_launch = TRUE AND is_night = TRUE
            GROUP BY customer_id
        ),
        post_day_agg AS (
            SELECT
                customer_id,
                COUNT(*) AS post_day_orders,
                SUM(gmv) AS post_day_gmv,
                SUM(contribution_margin) AS post_day_cm
            FROM fact_orders
            WHERE is_since_launch = TRUE AND is_night = FALSE
            GROUP BY customer_id
        )
        SELECT
            u.*,
            COALESCE(pre.pre_orders, 0) AS pre_orders,
            COALESCE(pre.pre_gmv, 0.0) AS pre_gmv,
            COALESCE(pre.pre_discount, 0.0) AS pre_discount,
            COALESCE(pn.post_night_orders, 0) AS post_night_orders,
            CASE WHEN COALESCE(pn.post_night_orders, 0) > 0 THEN 1 ELSE 0 END AS converted_night,
            COALESCE(pn.post_night_gmv, 0.0) AS post_night_gmv,
            COALESCE(pn.post_night_refunds, 0.0) AS post_night_refunds,
            COALESCE(pn.post_night_discount, 0.0) AS post_night_discount,
            COALESCE(pn.post_night_delivery_fee, 0.0) AS post_night_delivery_fee,
            COALESCE(pn.post_night_net_revenue, 0.0) AS post_night_net_revenue,
            COALESCE(pn.post_night_rider_cost, 0.0) AS post_night_rider_cost,
            COALESCE(pn.post_night_packaging_cost, 0.0) AS post_night_packaging_cost,
            COALESCE(pn.post_night_store_cost, 0.0) AS post_night_store_cost,
            COALESCE(pn.post_night_cm, 0.0) AS post_night_cm,
            COALESCE(pn.post_night_var_cm, 0.0) AS post_night_var_cm,
            COALESCE(pd.post_day_orders, 0) AS post_day_orders,
            COALESCE(pd.post_day_gmv, 0.0) AS post_day_gmv,
            COALESCE(pd.post_day_cm, 0.0) AS post_day_cm,
            COALESCE(pn.post_night_orders, 0) + COALESCE(pd.post_day_orders, 0) AS post_total_orders,
            COALESCE(pn.post_night_gmv, 0.0) + COALESCE(pd.post_day_gmv, 0.0) AS post_total_gmv,
            COALESCE(pn.post_night_cm, 0.0) + COALESCE(pd.post_day_cm, 0.0) AS post_total_cm
        FROM users u
        LEFT JOIN pre_agg pre ON u.customer_id = pre.customer_id
        LEFT JOIN post_night_agg pn ON u.customer_id = pn.customer_id
        LEFT JOIN post_day_agg pd ON u.customer_id = pd.customer_id
    """
    return conn.execute(query, params).df()


def _bootstrap_diff_ci(
    treat_vals: np.ndarray,
    ctrl_vals: np.ndarray,
    n_boot: int = 2000,
    seed: int = 42,
) -> Tuple[float, float, float]:
    """Return (observed_diff, ci_low, ci_high) via percentile bootstrap of means."""
    rng = np.random.default_rng(seed)
    n_t, n_c = len(treat_vals), len(ctrl_vals)
    obs = float(treat_vals.mean() - ctrl_vals.mean())
    diffs = np.empty(n_boot, dtype=np.float64)
    for i in range(n_boot):
        bt = treat_vals[rng.integers(0, n_t, size=n_t)].mean()
        bc = ctrl_vals[rng.integers(0, n_c, size=n_c)].mean()
        diffs[i] = bt - bc
    low, high = np.percentile(diffs, [2.5, 97.5])
    return obs, float(low), float(high)


def _bootstrap_ratio_diff_ci(
    num_t: np.ndarray,
    den_t: np.ndarray,
    num_c: np.ndarray,
    den_c: np.ndarray,
    n_boot: int = 2000,
    seed: int = 42,
) -> Tuple[float, float, float]:
    """Cluster-robust user-level bootstrap CI for ratio metrics (AOV, CM per order).

    Resamples *assigned users* rather than individual orders to preserve within-user correlation.
    """
    rng = np.random.default_rng(seed)
    n_t, n_c = len(num_t), len(num_c)
    obs = float(num_t.sum() / den_t.sum() - num_c.sum() / den_c.sum())
    diffs = np.empty(n_boot, dtype=np.float64)
    for i in range(n_boot):
        idx_t = rng.integers(0, n_t, size=n_t)
        idx_c = rng.integers(0, n_c, size=n_c)
        rt = num_t[idx_t].sum() / max(den_t[idx_t].sum(), 1e-9)
        rc = num_c[idx_c].sum() / max(den_c[idx_c].sum(), 1e-9)
        diffs[i] = rt - rc
    low, high = np.percentile(diffs, [2.5, 97.5])
    return obs, float(low), float(high)


def _cohens_d(a: np.ndarray, b: np.ndarray) -> float:
    na, nb = len(a), len(b)
    pooled_var = ((na - 1) * a.var(ddof=1) + (nb - 1) * b.var(ddof=1)) / (na + nb - 2)
    return float((a.mean() - b.mean()) / np.sqrt(max(pooled_var, 1e-12)))


def check_randomisation_balance(users_df: pd.DataFrame) -> Dict[str, object]:
    """Run SRM chi-square test, city balance, and pre-experiment covariate checks."""
    t_df = users_df[users_df["experiment_group"] == "free_delivery"]
    c_df = users_df[users_df["experiment_group"] == "control"]
    n_t, n_c = len(t_df), len(c_df)
    n_total = n_t + n_c

    # Sample Ratio Mismatch (SRM) test against 50/50 split
    srm_stat, srm_p = stats.chisquare([n_t, n_c], f_exp=[n_total / 2, n_total / 2])

    # City distribution chi-square
    city_ct = pd.crosstab(users_df["city"], users_df["experiment_group"])
    city_chi2, city_p, _, _ = stats.chi2_contingency(city_ct)

    # Pre-treatment continuous covariates
    covs = []
    for col, label in [
        ("pre_orders", "Pre-experiment orders / user (wks 1–8)"),
        ("pre_gmv", "Pre-experiment GMV / user (₹, wks 1–8)"),
        ("pre_discount", "Pre-experiment discount / user (₹, wks 1–8)"),
        ("tenure_days_at_launch", "Account tenure at launch (days)"),
    ]:
        ta = t_df[col].to_numpy(dtype=float)
        ca = c_df[col].to_numpy(dtype=float)
        t_stat, p_val = stats.ttest_ind(ta, ca, equal_var=False)
        smd = _cohens_d(ta, ca)
        covs.append(
            {
                "covariate": label,
                "free_delivery_mean": float(ta.mean()),
                "control_mean": float(ca.mean()),
                "diff": float(ta.mean() - ca.mean()),
                "smd": smd,
                "p_value": float(p_val),
                "balanced": "PASS" if (p_val >= 0.05 and abs(smd) < 0.05) else "CHECK",
            }
        )

    city_balance_df = city_ct.reset_index()
    city_balance_df["free_delivery_pct"] = 100.0 * city_balance_df["free_delivery"] / n_t
    city_balance_df["control_pct"] = 100.0 * city_balance_df["control"] / n_c

    return {
        "n_free_delivery": n_t,
        "n_control": n_c,
        "srm_chi2": float(srm_stat),
        "srm_p_value": float(srm_p),
        "srm_pass": bool(srm_p >= 0.01),
        "city_chi2": float(city_chi2),
        "city_p_value": float(city_p),
        "city_balance_df": city_balance_df,
        "covariates_df": pd.DataFrame(covs),
    }


def run_experiment_analysis(
    conn: duckdb.DuckDBPyConnection,
    cities: Optional[Tuple[str, ...]] = None,
    n_boot: int = 2000,
) -> Dict[str, object]:
    """Run complete M4 experiment suite: balance, primary/secondary metrics, CIs, novelty, segments."""
    users_df = _build_user_table(conn, cities=cities)
    balance = check_randomisation_balance(users_df)

    t_df = users_df[users_df["experiment_group"] == "free_delivery"]
    c_df = users_df[users_df["experiment_group"] == "control"]
    n_t, n_c = len(t_df), len(c_df)

    results: List[Dict[str, object]] = []

    # 1. Night conversion rate (two-proportion z-test)
    conv_t = int(t_df["converted_night"].sum())
    conv_c = int(c_df["converted_night"].sum())
    p_t, p_c = conv_t / n_t, conv_c / n_c
    z_stat, z_p = proportions_ztest([conv_t, conv_c], [n_t, n_c])
    se_diff = np.sqrt(p_t * (1 - p_t) / n_t + p_c * (1 - p_c) / n_c)
    diff_conv = p_t - p_c
    results.append(
        {
            "metric": "Night Conversion Rate (%)",
            "unit": "All assigned users",
            "free_delivery": p_t * 100.0,
            "control": p_c * 100.0,
            "abs_diff": diff_conv * 100.0,
            "rel_lift_pct": (diff_conv / p_c) * 100.0 if p_c else np.nan,
            "ci_low": (diff_conv - 1.96 * se_diff) * 100.0,
            "ci_high": (diff_conv + 1.96 * se_diff) * 100.0,
            "test": "Two-proportion z-test",
            "p_value": float(z_p),
            "effect_size": float(2 * (np.arcsin(np.sqrt(p_t)) - np.arcsin(np.sqrt(p_c)))),  # Cohen's h
            "significant_5pct": bool(z_p < 0.05),
        }
    )

    # 2. User-level frequency & margin metrics (Welch t-test + user bootstrap CI)
    user_metrics = [
        ("post_night_orders", "Night Orders / Assigned User", "All assigned users"),
        ("post_day_orders", "Day Orders / Assigned User", "All assigned users"),
        ("post_total_orders", "Total Orders / Assigned User", "All assigned users"),
        ("post_night_gmv", "Night GMV / Assigned User (₹)", "All assigned users"),
        ("post_night_var_cm", "Night Var. CM / Assigned User (₹)*", "All assigned users"),
        ("post_night_cm", "Night Total CM / Assigned User (₹)", "All assigned users"),
        ("post_total_cm", "Total CM (Night+Day) / User (₹)", "All assigned users"),
    ]
    for col, label, unit in user_metrics:
        ta = t_df[col].to_numpy(dtype=float)
        ca = c_df[col].to_numpy(dtype=float)
        t_stat, p_val = stats.ttest_ind(ta, ca, equal_var=False)
        diff, ci_l, ci_h = _bootstrap_diff_ci(ta, ca, n_boot=n_boot, seed=42)
        rel = (diff / ca.mean()) * 100.0 if abs(ca.mean()) > 1e-9 else np.nan
        results.append(
            {
                "metric": label,
                "unit": unit,
                "free_delivery": float(ta.mean()),
                "control": float(ca.mean()),
                "abs_diff": diff,
                "rel_lift_pct": rel,
                "ci_low": ci_l,
                "ci_high": ci_h,
                "test": "Welch t-test + user bootstrap CI",
                "p_value": float(p_val),
                "effect_size": _cohens_d(ta, ca),
                "significant_5pct": bool(p_val < 0.05),
            }
        )

    # 3. Ratio metrics with cluster-robust USER-level bootstrap CIs (avoid treating orders as i.i.d.!)
    for num_col, den_col, label in [
        ("post_night_gmv", "post_night_orders", "Night AOV (₹ / order)"),
        ("post_night_var_cm", "post_night_orders", "Night Var. CM / Order (₹)*"),
        ("post_night_cm", "post_night_orders", "Night Total CM / Order (₹)"),
    ]:
        nt = t_df[num_col].to_numpy(dtype=float)
        dt = t_df[den_col].to_numpy(dtype=float)
        nc = c_df[num_col].to_numpy(dtype=float)
        dc = c_df[den_col].to_numpy(dtype=float)
        r_t = float(nt.sum() / dt.sum())
        r_c = float(nc.sum() / dc.sum())
        diff, ci_l, ci_h = _bootstrap_ratio_diff_ci(nt, dt, nc, dc, n_boot=n_boot, seed=42)
        # Approximate two-sided p-value from bootstrap SE
        se_boot = (ci_h - ci_l) / (2 * 1.96)
        p_approx = float(2 * (1 - stats.norm.cdf(abs(diff / max(se_boot, 1e-9)))))
        results.append(
            {
                "metric": label,
                "unit": "Cluster-bootstrapped by user",
                "free_delivery": r_t,
                "control": r_c,
                "abs_diff": diff,
                "rel_lift_pct": (diff / abs(r_c)) * 100.0 if abs(r_c) > 1e-9 else np.nan,
                "ci_low": ci_l,
                "ci_high": ci_h,
                "test": "User-cluster bootstrap (2,000 reps)",
                "p_value": p_approx,
                "effect_size": np.nan,
                "significant_5pct": bool(ci_l > 0 or ci_h < 0),
            }
        )

    metrics_df = pd.DataFrame(results)

    # 4. Weekly novelty effect tracking (weeks 9 to 16)
    city_clause = ""
    w_params: List[object] = []
    if cities:
        placeholders = ", ".join(["?"] * len(cities))
        city_clause = f"AND city IN ({placeholders})"
        w_params.extend(cities)

    weekly_raw = conn.execute(f"""
        SELECT
            week_num,
            experiment_group,
            COUNT(*) AS night_orders,
            COUNT(DISTINCT customer_id) AS active_night_users,
            SUM(gmv) AS night_gmv,
            SUM(delivery_fee) AS delivery_fees,
            SUM(net_revenue - rider_cost - packaging_cost) AS var_cm,
            SUM(contribution_margin) AS total_cm
        FROM fact_orders
        WHERE is_since_launch = TRUE
          AND is_night = TRUE
          {city_clause}
        GROUP BY week_num, experiment_group
        ORDER BY week_num, experiment_group
    """, w_params).df()

    piv = weekly_raw.pivot(index="week_num", columns="experiment_group", values="night_orders").fillna(0)
    piv_u = weekly_raw.pivot(index="week_num", columns="experiment_group", values="active_night_users").fillna(0)
    piv_cm = weekly_raw.pivot(index="week_num", columns="experiment_group", values="total_cm").fillna(0)

    weekly_rows = []
    for wk in sorted(piv.index):
        ord_t = float(piv.loc[wk, "free_delivery"])
        ord_c = float(piv.loc[wk, "control"])
        rate_t = ord_t / n_t
        rate_c = ord_c / n_c
        lift_pct = ((rate_t - rate_c) / rate_c) * 100.0 if rate_c > 0 else np.nan
        # Approximate Poisson ratio SE for weekly lift CI
        se_log = np.sqrt(1.0 / max(ord_t, 1.0) + 1.0 / max(ord_c, 1.0))
        ratio = rate_t / max(rate_c, 1e-9)
        ci_l = (ratio * np.exp(-1.96 * se_log) - 1.0) * 100.0
        ci_h = (ratio * np.exp(1.96 * se_log) - 1.0) * 100.0
        weekly_rows.append(
            {
                "week_num": int(wk),
                "week_label": f"W{int(wk)} (Launch+{int(wk)-8})",
                "free_delivery_orders": int(ord_t),
                "control_orders": int(ord_c),
                "free_delivery_rate": rate_t,
                "control_rate": rate_c,
                "lift_pct": lift_pct,
                "lift_ci_low": ci_l,
                "lift_ci_high": ci_h,
                "free_delivery_cm": float(piv_cm.loc[wk, "free_delivery"]),
                "control_cm": float(piv_cm.loc[wk, "control"]),
                "free_delivery_active_users": int(piv_u.loc[wk, "free_delivery"]),
                "control_active_users": int(piv_u.loc[wk, "control"]),
            }
        )
    weekly_df = pd.DataFrame(weekly_rows)

    # Fit OLS trend line on weekly lift % to formally test novelty decay
    X = sm.add_constant(weekly_df["week_num"].to_numpy(dtype=float))
    y = weekly_df["lift_pct"].to_numpy(dtype=float)
    ols = sm.OLS(y, X).fit()
    novelty_trend = {
        "slope_pct_pts_per_week": float(ols.params[1]),
        "slope_p_value": float(ols.pvalues[1]),
        "r_squared": float(ols.rsquared),
        "week9_lift_pct": float(weekly_df.iloc[0]["lift_pct"]),
        "week16_lift_pct": float(weekly_df.iloc[-1]["lift_pct"]),
    }

    # 5. Heterogeneous treatment effects by city & pre-experiment frequency segment
    city_rows = []
    for city, grp_df in users_df.groupby("city"):
        ct = grp_df[grp_df["experiment_group"] == "free_delivery"]
        cc = grp_df[grp_df["experiment_group"] == "control"]
        rt = ct["post_night_orders"].mean()
        rc = cc["post_night_orders"].mean()
        _, pval = stats.ttest_ind(ct["post_night_orders"], cc["post_night_orders"], equal_var=False)
        city_rows.append(
            {
                "city": city,
                "n_free": len(ct),
                "n_control": len(cc),
                "free_orders_per_user": float(rt),
                "control_orders_per_user": float(rc),
                "lift_pct": float((rt - rc) / rc * 100.0) if rc > 0 else np.nan,
                "free_cm_per_user": float(ct["post_night_cm"].mean()),
                "control_cm_per_user": float(cc["post_night_cm"].mean()),
                "cm_diff_per_user": float(ct["post_night_cm"].mean() - cc["post_night_cm"].mean()),
                "p_value": float(pval),
            }
        )
    city_effects_df = pd.DataFrame(city_rows).sort_values("cm_diff_per_user", ascending=False)

    # Pre-experiment order frequency segment
    users_seg = users_df.copy()
    users_seg["pre_segment"] = pd.cut(
        users_seg["pre_orders"],
        bins=[-1, 0, 2, 5, 1000],
        labels=["Dormant (0 pre)", "Light (1–2 pre)", "Medium (3–5 pre)", "Heavy (6+ pre)"],
    )
    seg_rows = []
    for seg, grp_df in users_seg.groupby("pre_segment", observed=True):
        st = grp_df[grp_df["experiment_group"] == "free_delivery"]
        sc = grp_df[grp_df["experiment_group"] == "control"]
        if len(st) == 0 or len(sc) == 0:
            continue
        rt = st["post_night_orders"].mean()
        rc = sc["post_night_orders"].mean()
        _, pval = stats.ttest_ind(st["post_night_orders"], sc["post_night_orders"], equal_var=False)
        seg_rows.append(
            {
                "segment": str(seg),
                "n_users": len(grp_df),
                "free_orders_per_user": float(rt),
                "control_orders_per_user": float(rc),
                "lift_pct": float((rt - rc) / rc * 100.0) if rc > 0 else np.nan,
                "free_cm_per_user": float(st["post_night_cm"].mean()),
                "control_cm_per_user": float(sc["post_night_cm"].mean()),
                "cm_diff_per_user": float(st["post_night_cm"].mean() - sc["post_night_cm"].mean()),
                "p_value": float(pval),
            }
        )
    segment_effects_df = pd.DataFrame(seg_rows)

    # Incremental fee subsidy cost calculation (foregone ₹25/order on free_delivery night orders)
    fd_night_orders = int(t_df["post_night_orders"].sum())
    ct_night_orders = int(c_df["post_night_orders"].sum())
    fee_foregone_inr = fd_night_orders * 25.0
    total_cm_free = float(t_df["post_night_cm"].sum())
    total_cm_ctrl = float(c_df["post_night_cm"].sum())
    cm_diff_total = total_cm_free - total_cm_ctrl

    return {
        "balance": balance,
        "metrics_df": metrics_df,
        "weekly_df": weekly_df,
        "novelty_trend": novelty_trend,
        "city_effects_df": city_effects_df,
        "segment_effects_df": segment_effects_df,
        "summary_financials": {
            "fd_night_orders": fd_night_orders,
            "ct_night_orders": ct_night_orders,
            "fee_foregone_inr": fee_foregone_inr,
            "total_cm_free": total_cm_free,
            "total_cm_ctrl": total_cm_ctrl,
            "cm_diff_total": cm_diff_total,
            "cm_diff_per_user": float(total_cm_free / n_t - total_cm_ctrl / n_c),
        },
        "users_sample": users_df.head(500),
    }
