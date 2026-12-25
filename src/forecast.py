"""Bonus B: Four-week night demand forecast with baseline, statistical model, evaluation & CIs."""
from __future__ import annotations

from typing import Dict, Optional, Tuple

import duckdb
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, root_mean_squared_error
from statsmodels.tsa.holtwinters import ExponentialSmoothing


def run_night_demand_forecast(
    conn: duckdb.DuckDBPyConnection,
    cities: Optional[Tuple[str, ...]] = None,
    horizon_days: int = 28,
    test_days: int = 14,
) -> Dict[str, object]:
    """Forecast next 4 weeks (28 days) of daily night orders.

    Compares:
      1. Baseline: 7-day seasonal naive (same weekday last week).
      2. Model: Additive Holt-Winters Exponential Smoothing (weekly seasonality, period=7),
         with residual-based 95% prediction intervals.
    Evaluated strictly out-of-sample on the final `test_days` (default 14 days).
    """
    city_clause = ""
    params = []
    if cities:
        placeholders = ", ".join(["?"] * len(cities))
        city_clause = f"AND city IN ({placeholders})"
        params.extend(cities)

    daily = conn.execute(f"""
        SELECT
            order_date_ist AS ds,
            COUNT(*) AS night_orders,
            SUM(gmv) AS night_gmv,
            SUM(contribution_margin) AS night_cm
        FROM fact_orders
        WHERE is_since_launch = TRUE
          AND is_night = TRUE
          {city_clause}
        GROUP BY order_date_ist
        ORDER BY order_date_ist
    """, params).df()

    daily["ds"] = pd.to_datetime(daily["ds"])
    # Reindex to continuous daily calendar (filling any zero days with 0)
    full_idx = pd.date_range(daily["ds"].min(), daily["ds"].max(), freq="D")
    ts_df = daily.set_index("ds").reindex(full_idx, fill_value=0.0).rename_axis("ds").reset_index()

    y = ts_df["night_orders"].to_numpy(dtype=float)
    n = len(y)
    split = n - test_days

    train_y = y[:split]
    test_y = y[split:]
    train_dates = ts_df["ds"].iloc[:split]
    test_dates = ts_df["ds"].iloc[split:]

    # 1. Baseline: Seasonal Naive (value from 7 days prior, recursive for horizon > 7)
    naive_test_pred = np.array([train_y[-7 + (i % 7)] for i in range(test_days)], dtype=float)
    naive_mae = float(mean_absolute_error(test_y, naive_test_pred))
    naive_rmse = float(root_mean_squared_error(test_y, naive_test_pred))

    # 2. Holt-Winters Exponential Smoothing (trend='add', damped=True, seasonal='add', period=7)
    hw_eval_model = ExponentialSmoothing(
        train_y,
        trend="add",
        damped_trend=True,
        seasonal="add",
        seasonal_periods=7,
        initialization_method="estimated",
    ).fit(optimized=True)
    hw_test_pred = np.maximum(hw_eval_model.forecast(test_days), 0.0)
    hw_mae = float(mean_absolute_error(test_y, hw_test_pred))
    hw_rmse = float(root_mean_squared_error(test_y, hw_test_pred))

    # 3. Refit on full 56 days for 28-day forward forecast
    hw_full = ExponentialSmoothing(
        y,
        trend="add",
        damped_trend=True,
        seasonal="add",
        seasonal_periods=7,
        initialization_method="estimated",
    ).fit(optimized=True)
    fwd_pred = np.maximum(hw_full.forecast(horizon_days), 0.0)
    naive_fwd = np.array([y[-7 + (i % 7)] for i in range(horizon_days)], dtype=float)

    # Prediction interval from out-of-sample + in-sample residual std scaling gently with sqrt(h)
    resid_std = float(np.std(hw_full.resid, ddof=1))
    steps = np.arange(1, horizon_days + 1, dtype=float)
    # Mild uncertainty growth over forecast horizon
    band = 1.96 * resid_std * np.sqrt(1.0 + 0.04 * (steps - 1))

    future_dates = pd.date_range(ts_df["ds"].max() + pd.Timedelta(days=1), periods=horizon_days, freq="D")

    eval_df = pd.DataFrame(
        {
            "ds": test_dates.values,
            "actual": test_y,
            "baseline_pred": naive_test_pred,
            "model_pred": hw_test_pred,
        }
    )

    forecast_df = pd.DataFrame(
        {
            "ds": future_dates,
            "baseline_pred": naive_fwd,
            "model_pred": fwd_pred,
            "ci_low": np.maximum(fwd_pred - band, 0.0),
            "ci_high": fwd_pred + band,
        }
    )

    # Hourly share distribution to disaggregate daily forecast into hourly night slots
    hourly_share = conn.execute(f"""
        SELECT
            order_hour_ist AS hour,
            COUNT(*) * 1.0 / SUM(COUNT(*)) OVER () AS share
        FROM fact_orders
        WHERE is_since_launch = TRUE
          AND is_night = TRUE
          {city_clause}
        GROUP BY order_hour_ist
        ORDER BY order_hour_ist
    """, params).df()
    total_4w = float(fwd_pred.sum())
    hourly_forecast_df = hourly_share.copy()
    hourly_forecast_df["forecast_4w_orders"] = hourly_forecast_df["share"] * total_4w
    hourly_forecast_df["avg_nightly_orders"] = hourly_forecast_df["forecast_4w_orders"] / horizon_days

    best_model = "Holt-Winters (Damped + Weekly Seasonal)" if hw_rmse <= naive_rmse else "Seasonal Naive (7-day)"

    return {
        "history_df": ts_df,
        "eval_df": eval_df,
        "forecast_df": forecast_df,
        "hourly_forecast_df": hourly_forecast_df,
        "metrics": {
            "baseline_mae": naive_mae,
            "baseline_rmse": naive_rmse,
            "hw_mae": hw_mae,
            "hw_rmse": hw_rmse,
            "best_model": best_model,
            "train_days": int(split),
            "test_days": int(test_days),
            "forecast_4w_total": total_4w,
            "avg_daily_forecast": float(fwd_pred.mean()),
            "ci_4w_low": float(forecast_df["ci_low"].sum()),
            "ci_4w_high": float(forecast_df["ci_high"].sum()),
        },
    }
