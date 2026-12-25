"""Automated verification & reconciliation test suite for Zippto Night Owl."""
from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import duckdb
import pytest

from config import DB_PATH
from src.analytics import get_customer_behaviour_summary
from src.assistant import validate_read_only_sql
from src.business_questions import run_all_business_questions
from src.cleaning import generate_data_quality_audit, get_utc_impact_summary
from src.database import initialize_database
from src.experiment import run_experiment_analysis
from src.financials import FilterState, get_financial_summary, get_store_night_summary


@pytest.fixture(scope="session")
def db_conn():
    initialize_database(DB_PATH, force_rebuild=False)
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    yield conn
    conn.close()


def test_duplicate_detection_and_uniqueness(db_conn):
    raw_cnt = db_conn.execute("SELECT COUNT(*) FROM raw_orders").fetchone()[0]
    removed = db_conn.execute("SELECT COUNT(*) FROM stg_orders WHERE order_id_rn > 1").fetchone()[0]
    clean_unique_diff = db_conn.execute(
        "SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM clean_transactions"
    ).fetchone()[0]
    assert raw_cnt == 340_249
    assert removed == 3_702
    assert clean_unique_diff == 0


def test_city_normalisation(db_conn):
    cities = {r[0] for r in db_conn.execute("SELECT DISTINCT city FROM clean_orders_delivered").fetchall()}
    assert cities == {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"}
    mismatches = db_conn.execute("""
        SELECT COUNT(*) FROM clean_orders_delivered o
        JOIN dim_stores s ON o.store_id = s.store_id
        WHERE o.city != s.city
    """).fetchone()[0]
    assert mismatches == 0


def test_utc_to_ist_conversion_and_midnight_boundary(db_conn):
    utc_raw = db_conn.execute("SELECT COUNT(*) FROM stg_orders WHERE is_utc_timestamp").fetchone()[0]
    assert utc_raw == 102_224
    # Verify an explicit UTC evening timestamp maps to IST night (18:30 UTC -> 00:00 IST)
    sample_diff = db_conn.execute("""
        SELECT COUNT(*)
        FROM clean_orders_delivered
        WHERE is_utc_timestamp = TRUE
          AND DATE_DIFF('minute', strptime(raw_created_at, '%Y-%m-%dT%H:%M:%SZ'), created_at_ist) != 330
    """).fetchone()[0]
    assert sample_diff == 0
    # Night window strictly 00:00-03:59 IST
    bad_night = db_conn.execute(
        "SELECT COUNT(*) FROM clean_orders_delivered WHERE is_night AND order_hour_ist NOT IN (0,1,2,3)"
    ).fetchone()[0]
    assert bad_night == 0
    utc_impact = get_utc_impact_summary(db_conn)
    assert utc_impact["flipped_night_day"] == 15_484
    assert (
        utc_impact["misclassified_as_day_if_naive"]
        + utc_impact["misclassified_as_night_if_naive"]
        == utc_impact["flipped_night_day"]
    )
    # Zero pre-launch night orders after IST conversion
    pre_night = db_conn.execute(
        "SELECT COUNT(*) FROM clean_orders_delivered WHERE is_night AND NOT is_since_launch"
    ).fetchone()[0]
    assert pre_night == 0


def test_refund_separation_and_linkage(db_conn):
    unmatched = db_conn.execute("""
        SELECT COUNT(*) FROM clean_refunds r
        LEFT JOIN clean_orders_delivered o ON r.order_id = o.order_id
        WHERE o.order_id IS NULL
    """).fetchone()[0]
    assert unmatched == 0
    neg_in_delivered = db_conn.execute("SELECT COUNT(*) FROM clean_orders_delivered WHERE gmv <= 0").fetchone()[0]
    assert neg_in_delivered == 0
    refund_sum_raw = db_conn.execute("SELECT ROUND(SUM(ABS(refund_gmv_signed)), 2) FROM clean_refunds").fetchone()[0]
    refund_sum_joined = db_conn.execute("SELECT ROUND(SUM(refund_amount), 2) FROM clean_orders_delivered").fetchone()[0]
    assert math.isclose(refund_sum_raw, refund_sum_joined, abs_tol=0.05)


def test_delivered_order_filtering_and_no_test_orders(db_conn):
    test_leaked = db_conn.execute(
        "SELECT COUNT(*) FROM clean_transactions WHERE is_test OR customer_id = 'C_TEST_QA'"
    ).fetchone()[0]
    assert test_leaked == 0
    delivered_cnt = db_conn.execute("SELECT COUNT(*) FROM clean_orders_delivered").fetchone()[0]
    assert delivered_cnt == 316_981


def test_gmv_aov_and_contribution_margin_reconciliation(db_conn):
    fin = get_financial_summary(db_conn, FilterState(since_launch_only=True), group_by=["period"])
    night = fin[fin["period"] == "Night"].iloc[0]
    day = fin[fin["period"] == "Day"].iloc[0]

    assert math.isclose(night["aov"], night["gmv"] / night["orders"], abs_tol=1e-6)
    assert math.isclose(day["aov"], day["gmv"] / day["orders"], abs_tol=1e-6)
    assert math.isclose(night["night_store_cost"], 16 * 56 * 2300.0, abs_tol=0.01)
    assert math.isclose(day["night_store_cost"], 0.0, abs_tol=0.01)

    # Independent SQL reconciliation of night CM formula
    expected_night_cm = night["net_revenue"] - night["rider_cost"] - night["packaging_cost"] - night["night_store_cost"]
    assert math.isclose(night["contribution_margin"], expected_night_cm, abs_tol=0.05)
    assert night["cm_per_order"] < 0
    assert day["cm_per_order"] > 0

    # Verify breakeven_orders_per_night bug fix (realistic ~40-55 orders/night, NOT >2000!)
    sn = get_store_night_summary(db_conn)
    assert sn["breakeven_orders_per_night"].between(35, 65).all()


def test_zero_order_store_nights_are_charged():
    """Synthetic test proving empty store-nights still incur ₹2,300 fixed store cost."""
    conn = duckdb.connect(":memory:")
    conn.execute("""
        CREATE TABLE fact_orders (
            city VARCHAR, week_num INT, order_hour_ist INT, period VARCHAR,
            experiment_group VARCHAR, is_since_launch BOOLEAN, is_night BOOLEAN,
            gmv DOUBLE, refund_amount DOUBLE, net_gmv DOUBLE, discount DOUBLE,
            delivery_fee DOUBLE, gross_margin_on_goods DOUBLE, net_revenue DOUBLE,
            rider_cost DOUBLE, packaging_cost DOUBLE, night_store_cost_alloc DOUBLE,
            contribution_margin DOUBLE, contribution_margin_post_refund_adj DOUBLE,
            contribution_margin_full_refund_deducted DOUBLE, is_on_time BOOLEAN,
            delivered_minutes DOUBLE
        );
        INSERT INTO fact_orders VALUES (
            'Hyderabad', 9, 1, 'Night', 'control', TRUE, TRUE,
            500, 0, 500, 0, 25, 0.22, 135, 58, 7, 2300, -2230, -2230, -2230, TRUE, 10
        );
        CREATE TABLE fact_store_nights (
            store_id VARCHAR, city VARCHAR, week_num INT,
            store_night_cost DOUBLE, is_zero_order_store_night BOOLEAN
        );
        INSERT INTO fact_store_nights VALUES
            ('SHYD00', 'Hyderabad', 9, 2300.0, FALSE),
            ('SHYD01', 'Hyderabad', 9, 2300.0, TRUE);
    """)
    res = get_financial_summary(conn, FilterState(since_launch_only=True))
    assert math.isclose(res["night_store_cost"].iloc[0], 4600.0, abs_tol=1e-6)
    assert math.isclose(res["contribution_margin"].iloc[0], -4530.0, abs_tol=1e-6)
    conn.close()


def test_repeat_rate_and_all_12_questions(db_conn):
    ans_df, _ = run_all_business_questions(db_conn, export_csv=False)
    assert len(ans_df) == 12
    cb = get_customer_behaviour_summary(db_conn, FilterState(since_launch_only=True))
    assert math.isclose(cb["repeat_rate_pct"], 85.72, abs_tol=0.05)


def test_experiment_metrics_and_novelty(db_conn):
    exp = run_experiment_analysis(db_conn, n_boot=300)
    assert exp["balance"]["srm_pass"] is True
    assert exp["balance"]["n_free_delivery"] == 21_098
    assert exp["balance"]["n_control"] == 20_902
    assert exp["novelty_trend"]["week9_lift_pct"] > 30
    assert exp["novelty_trend"]["week16_lift_pct"] < 5
    assert exp["novelty_trend"]["slope_pct_pts_per_week"] < 0


def test_dq_audit_all_pass(db_conn):
    dq = generate_data_quality_audit(db_conn, export_csv=False)
    assert (dq["validation_status"] == "PASS").all()


def test_assistant_sql_validator():
    ok, _ = validate_read_only_sql("SELECT COUNT(*) FROM fact_orders")
    assert ok is True
    for bad in [
        "DROP TABLE fact_orders",
        "DELETE FROM fact_orders",
        "SELECT 1; DROP TABLE fact_orders",
        "INSERT INTO fact_orders VALUES (1)",
        "PRAGMA version",
    ]:
        ok_bad, _ = validate_read_only_sql(bad)
        assert ok_bad is False


def test_weekly_trend_chart_all_16_weeks_no_typeerror(db_conn):
    """Regression test: categorical W9 launch marker must not raise TypeError in Plotly."""
    from src.analytics import get_weekly_performance
    from src.charts import make_weekly_trend_chart

    weekly_all = get_weekly_performance(db_conn, FilterState(since_launch_only=False))
    fig = make_weekly_trend_chart(weekly_all, metric="orders", title="16-Week Trend")
    assert fig is not None
    assert len(fig.layout.shapes) == 1
    assert len(fig.layout.annotations) == 1
    # Also ensure post-launch-only view omits launch marker cleanly
    weekly_post = get_weekly_performance(db_conn, FilterState(since_launch_only=True))
    fig_post = make_weekly_trend_chart(weekly_post, metric="orders", title="Post-Launch Trend")
    assert len(fig_post.layout.shapes) == 0


def test_0400_ist_boundary_and_operating_hours(db_conn):
    """Verify strict 00:00 <= Night < 04:00 IST boundary and zero delivered orders 04:00-05:59."""
    wrong_day = db_conn.execute(
        "SELECT COUNT(*) FROM clean_orders_delivered WHERE order_hour_ist IN (4, 5) AND is_night = TRUE"
    ).fetchone()[0]
    assert wrong_day == 0
    # Exactly 04:00-05:59 IST has 0 delivered orders in Zippto dataset
    dead_window = db_conn.execute(
        "SELECT COUNT(*) FROM clean_orders_delivered WHERE order_hour_ist IN (4, 5)"
    ).fetchone()[0]
    assert dead_window == 0
    # Boundary spot check: 03:xx is Night, 06:xx is Day
    h3_day = db_conn.execute(
        "SELECT COUNT(*) FROM clean_orders_delivered WHERE order_hour_ist = 3 AND period != 'Night'"
    ).fetchone()[0]
    h6_night = db_conn.execute(
        "SELECT COUNT(*) FROM clean_orders_delivered WHERE order_hour_ist = 6 AND period != 'Day'"
    ).fetchone()[0]
    assert h3_day == 0 and h6_night == 0


def test_refund_adjusted_cm_ordering_and_no_double_counting(db_conn):
    """Verify View A (official) >= View B1 (refund-margin adj) >= View B2 (full refund deduction)."""
    fin = get_financial_summary(db_conn, FilterState(since_launch_only=True), group_by=["period"])
    for _, row in fin.iterrows():
        assert row["cm_per_order"] >= row["cm_per_order_refund_adj"]
        assert row["cm_per_order_refund_adj"] >= row["cm_per_order_full_refund"]
    # Verify delivery fees strictly match experiment assignment compliance
    bad_fd_fee = db_conn.execute(
        "SELECT COUNT(*) FROM fact_orders WHERE is_since_launch AND is_night AND experiment_group = 'free_delivery' AND delivery_fee != 0"
    ).fetchone()[0]
    bad_ct_fee = db_conn.execute(
        "SELECT COUNT(*) FROM fact_orders WHERE is_since_launch AND is_night AND experiment_group = 'control' AND delivery_fee != 25"
    ).fetchone()[0]
    assert bad_fd_fee == 0 and bad_ct_fee == 0


def test_experiment_itt_denominators_and_q12_reconciliation(db_conn):
    """Verify assigned-user ITT denominators (incl. zero-order users) match Q12 exactly."""
    assigned_total = db_conn.execute("SELECT COUNT(*) FROM dim_experiment_assignment").fetchone()[0]
    assert assigned_total == 42_000
    exp = run_experiment_analysis(db_conn, n_boot=200)
    assert exp["balance"]["n_free_delivery"] + exp["balance"]["n_control"] == assigned_total
    ans_df, detail_dfs = run_all_business_questions(db_conn, export_csv=False)
    q12 = detail_dfs["Q12"]
    fd_q12 = float(q12[q12["experiment_group"] == "free_delivery"]["night_orders_per_user"].iloc[0])
    ct_q12 = float(q12[q12["experiment_group"] == "control"]["night_orders_per_user"].iloc[0])
    freq_row = exp["metrics_df"][exp["metrics_df"]["metric"] == "Night Orders / Assigned User"].iloc[0]
    assert math.isclose(fd_q12, freq_row["free_delivery"], abs_tol=1e-4)
    assert math.isclose(ct_q12, freq_row["control"], abs_tol=1e-4)


def test_assistant_deterministic_fallback_without_api_key(db_conn, monkeypatch):
    """Ensure AI Data Assistant works reliably with zero external API keys configured."""
    import src.assistant as assistant_mod

    monkeypatch.setattr(assistant_mod, "_get_secret", lambda key, default="": "")
    assert assistant_mod.get_active_llm_provider() is None
    res = assistant_mod.ask_data(db_conn, "Which city loses the most money at night?")
    assert res["ok"] is True
    assert not res["df"].empty
    assert res["df"].iloc[0]["city"] == "Hyderabad"


def test_forecast_beats_baseline_and_ci_bounds(db_conn):
    """Verify 4-week Holt-Winters forecast evaluates out-of-sample and has valid prediction intervals."""
    from src.forecast import run_night_demand_forecast

    fc = run_night_demand_forecast(db_conn)
    m = fc["metrics"]
    assert m["hw_rmse"] < m["baseline_rmse"]
    fdf = fc["forecast_df"]
    assert len(fdf) == 28
    assert (fdf["ci_low"] <= fdf["model_pred"]).all()
    assert (fdf["model_pred"] <= fdf["ci_high"]).all()
