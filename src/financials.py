"""M2: Financial analytics and auditable contribution margin engine."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import duckdb
import pandas as pd


@dataclass(frozen=True)
class FilterState:
    """Global interactive filter state passed from Streamlit sidebar to DuckDB queries."""

    cities: Tuple[str, ...] = ()
    weeks: Tuple[int, ...] = ()
    hours: Tuple[int, ...] = ()
    periods: Tuple[str, ...] = ()  # ('Night', 'Day')
    experiment_groups: Tuple[str, ...] = ()  # ('free_delivery', 'control')
    since_launch_only: bool = True

    def build_where(self, table_alias: str = "") -> Tuple[str, List[object]]:
        """Return parameterised SQL WHERE clause and parameter list for fact_orders."""
        p = f"{table_alias}." if table_alias else ""
        clauses: List[str] = []
        params: List[object] = []

        if self.since_launch_only:
            clauses.append(f"{p}is_since_launch = TRUE")
        if self.cities:
            placeholders = ", ".join(["?"] * len(self.cities))
            clauses.append(f"{p}city IN ({placeholders})")
            params.extend(self.cities)
        if self.weeks:
            placeholders = ", ".join(["?"] * len(self.weeks))
            clauses.append(f"{p}week_num IN ({placeholders})")
            params.extend([int(w) for w in self.weeks])
        if self.hours:
            placeholders = ", ".join(["?"] * len(self.hours))
            clauses.append(f"{p}order_hour_ist IN ({placeholders})")
            params.extend([int(h) for h in self.hours])
        if self.periods:
            placeholders = ", ".join(["?"] * len(self.periods))
            clauses.append(f"{p}period IN ({placeholders})")
            params.extend(self.periods)
        if self.experiment_groups:
            placeholders = ", ".join(["?"] * len(self.experiment_groups))
            clauses.append(f"{p}experiment_group IN ({placeholders})")
            params.extend(self.experiment_groups)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where_sql, params

    def build_store_night_where(self) -> Tuple[str, List[object]]:
        """Return WHERE clause for fact_store_nights (respects city & week filters)."""
        clauses: List[str] = []
        params: List[object] = []
        if self.cities:
            placeholders = ", ".join(["?"] * len(self.cities))
            clauses.append(f"city IN ({placeholders})")
            params.extend(self.cities)
        if self.weeks:
            placeholders = ", ".join(["?"] * len(self.weeks))
            clauses.append(f"week_num IN ({placeholders})")
            params.extend([int(w) for w in self.weeks])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return where_sql, params

    def includes_full_store_night_fixed_cost(self) -> bool:
        """True when all night hours and experiment groups are included (full fixed cost applies)."""
        full_night_period = (not self.periods) or ("Night" in self.periods)
        full_night_hours = (not self.hours) or all(h in self.hours for h in (0, 1, 2, 3))
        full_exp = (not self.experiment_groups) or len(self.experiment_groups) == 2
        return full_night_period and full_night_hours and full_exp and self.since_launch_only


def get_financial_summary(
    conn: duckdb.DuckDBPyConnection,
    filters: Optional[FilterState] = None,
    group_by: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """Compute auditable unit economics summary.

    Strictly follows cost_sheet.json:
      Net revenue = 22% * (GMV - discount) + delivery_fee
      Contribution margin = Net revenue - rider_cost - packaging_cost - night_store_cost
    Also includes refund-adjusted sensitivity columns so the CFO sees both definitions.
    Always accounts for zero-order store-nights from fact_store_nights when calculating
    full-night store-level or city-level totals.
    """
    f = filters or FilterState(since_launch_only=True)
    where_sql, params = f.build_where()

    if group_by:
        select_grp = ", ".join(group_by) + ","
        group_clause = "GROUP BY " + ", ".join(group_by)
        order_clause = "ORDER BY " + ", ".join(group_by)
    else:
        select_grp = ""
        group_clause = ""
        order_clause = ""

    query = f"""
        SELECT
            {select_grp}
            COUNT(*) AS orders,
            SUM(gmv) AS gmv,
            SUM(refund_amount) AS refunds,
            SUM(net_gmv) AS net_gmv,
            SUM(discount) AS discounts,
            SUM(delivery_fee) AS delivery_fees,
            SUM(gross_margin_on_goods * (gmv - discount)) AS goods_margin,
            SUM(net_revenue) AS net_revenue,
            SUM(rider_cost) AS rider_cost,
            SUM(packaging_cost) AS packaging_cost,
            SUM(night_store_cost_alloc) AS night_store_cost,
            SUM(contribution_margin) AS contribution_margin,
            SUM(contribution_margin_post_refund_adj) AS cm_post_refund_margin_adj,
            SUM(contribution_margin_full_refund_deducted) AS cm_full_refund_deducted,
            AVG(gmv) AS aov,
            AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) * 100.0 AS on_time_pct,
            (SUM(refund_amount) / NULLIF(SUM(gmv), 0)) * 100.0 AS refund_rate_pct,
            AVG(delivered_minutes) AS avg_delivered_minutes,
            AVG(contribution_margin) AS cm_per_order,
            AVG(contribution_margin_post_refund_adj) AS cm_per_order_refund_adj,
            AVG(contribution_margin_full_refund_deducted) AS cm_per_order_full_refund
        FROM fact_orders
        {where_sql}
        {group_clause}
        {order_clause}
    """
    df = conn.execute(query, params).df()

    # Add unallocated zero-order store-night fixed cost whenever full night slice is queried
    # (in the supplied dataset all 896 store-nights have >=10 orders, so unallocated = 0,
    #  but this guarantees correctness on ANY dataset with empty store-nights).
    if f.includes_full_store_night_fixed_cost() and not df.empty:
        sn_where, sn_params = f.build_store_night_where()
        if not group_by:
            zero_cost = conn.execute(
                f"SELECT COALESCE(SUM(store_night_cost), 0.0) FROM fact_store_nights "
                f"{sn_where + ' AND ' if sn_where else 'WHERE '}is_zero_order_store_night = TRUE",
                sn_params,
            ).fetchone()[0]
            if zero_cost > 0:
                df["night_store_cost"] = df["night_store_cost"] + zero_cost
                df["contribution_margin"] = df["contribution_margin"] - zero_cost
                df["cm_post_refund_margin_adj"] = df["cm_post_refund_margin_adj"] - zero_cost
                df["cm_full_refund_deducted"] = df["cm_full_refund_deducted"] - zero_cost
                df["cm_per_order"] = df["contribution_margin"] / df["orders"]
                df["cm_per_order_refund_adj"] = df["cm_post_refund_margin_adj"] / df["orders"]
                df["cm_per_order_full_refund"] = df["cm_full_refund_deducted"] / df["orders"]
        elif list(group_by) == ["city"]:
            zero_df = conn.execute(
                f"SELECT city, COALESCE(SUM(store_night_cost), 0.0) AS zero_cost "
                f"FROM fact_store_nights "
                f"{sn_where + ' AND ' if sn_where else 'WHERE '}is_zero_order_store_night = TRUE "
                f"GROUP BY city",
                sn_params,
            ).df()
            if not zero_df.empty:
                df = df.merge(zero_df, on="city", how="left")
                df["zero_cost"] = df["zero_cost"].fillna(0.0)
                df["night_store_cost"] += df["zero_cost"]
                df["contribution_margin"] -= df["zero_cost"]
                df["cm_post_refund_margin_adj"] -= df["zero_cost"]
                df["cm_full_refund_deducted"] -= df["zero_cost"]
                df["cm_per_order"] = df["contribution_margin"] / df["orders"]
                df["cm_per_order_refund_adj"] = df["cm_post_refund_margin_adj"] / df["orders"]
                df["cm_per_order_full_refund"] = df["cm_full_refund_deducted"] / df["orders"]
                df = df.drop(columns=["zero_cost"])
        elif list(group_by) == ["period"]:
            zero_cost = conn.execute(
                f"SELECT COALESCE(SUM(store_night_cost), 0.0) FROM fact_store_nights "
                f"{sn_where + ' AND ' if sn_where else 'WHERE '}is_zero_order_store_night = TRUE",
                sn_params,
            ).fetchone()[0]
            if zero_cost > 0:
                mask = df["period"] == "Night"
                df.loc[mask, "night_store_cost"] += zero_cost
                df.loc[mask, "contribution_margin"] -= zero_cost
                df.loc[mask, "cm_post_refund_margin_adj"] -= zero_cost
                df.loc[mask, "cm_full_refund_deducted"] -= zero_cost
                df.loc[mask, "cm_per_order"] = df.loc[mask, "contribution_margin"] / df.loc[mask, "orders"]
                df.loc[mask, "cm_per_order_refund_adj"] = df.loc[mask, "cm_post_refund_margin_adj"] / df.loc[mask, "orders"]
                df.loc[mask, "cm_per_order_full_refund"] = df.loc[mask, "cm_full_refund_deducted"] / df.loc[mask, "orders"]

    return df


def get_waterfall_components(
    conn: duckdb.DuckDBPyConnection,
    filters: Optional[FilterState] = None,
    include_refund_margin_adj: bool = False,
) -> pd.DataFrame:
    """Return step-by-step waterfall components from GMV to Contribution Margin."""
    df = get_financial_summary(conn, filters=filters)
    if df.empty or int(df["orders"].iloc[0]) == 0:
        return pd.DataFrame(columns=["step", "amount", "measure"])

    r = df.iloc[0]
    gmv = float(r["gmv"])
    discounts = float(r["discounts"])
    refunds = float(r["refunds"])
    cogs_share = float((gmv - discounts) * 0.78)
    delivery_fees = float(r["delivery_fees"])
    rider_cost = float(r["rider_cost"])
    packaging_cost = float(r["packaging_cost"])
    store_cost = float(r["night_store_cost"])

    if include_refund_margin_adj:
        # Show Net Revenue post-refund-margin transparently
        refund_margin_hit = float(r["net_revenue"] - (r["cm_post_refund_margin_adj"] + rider_cost + packaging_cost + store_cost))
        net_rev = float(r["net_revenue"]) - refund_margin_hit
        cm = float(r["cm_post_refund_margin_adj"])
        rows = [
            ("Gross GMV", gmv, "absolute"),
            ("Less: Discounts", -discounts, "relative"),
            ("Less: COGS (78%)", -cogs_share, "relative"),
            ("Less: Refund Margin Impact", -refund_margin_hit, "relative"),
            ("Plus: Delivery Fees", delivery_fees, "relative"),
            ("Net Revenue (Adj.)", net_rev, "total"),
            ("Less: Rider Cost", -rider_cost, "relative"),
            ("Less: Packaging Cost", -packaging_cost, "relative"),
            ("Less: Night Store Cost", -store_cost, "relative"),
            ("Contribution Margin", cm, "total"),
        ]
    else:
        net_rev = float(r["net_revenue"])
        cm = float(r["contribution_margin"])
        rows = [
            ("Gross GMV", gmv, "absolute"),
            ("Less: Discounts", -discounts, "relative"),
            ("Less: COGS (78%)", -cogs_share, "relative"),
            ("Plus: Delivery Fees", delivery_fees, "relative"),
            ("Net Revenue (Official)", net_rev, "total"),
            ("Less: Rider Cost", -rider_cost, "relative"),
            ("Less: Packaging Cost", -packaging_cost, "relative"),
            ("Less: Night Store Cost", -store_cost, "relative"),
            ("Contribution Margin", cm, "total"),
        ]
    return pd.DataFrame(rows, columns=["step", "amount", "measure"])


def get_store_night_summary(
    conn: duckdb.DuckDBPyConnection,
    filters: Optional[FilterState] = None,
) -> pd.DataFrame:
    """Return store-level night profitability across all night-enabled stores (incl. 0-order nights)."""
    f = filters or FilterState(since_launch_only=True)
    sn_where, sn_params = f.build_store_night_where()
    return conn.execute(f"""
        SELECT
            store_id,
            city,
            COUNT(*) AS total_store_nights,
            SUM(CASE WHEN is_zero_order_store_night THEN 1 ELSE 0 END) AS zero_order_store_nights,
            SUM(night_orders) AS night_orders,
            AVG(night_orders) AS avg_orders_per_night,
            SUM(night_gmv) AS gmv,
            SUM(night_refunds) AS refunds,
            SUM(night_net_revenue) AS net_revenue,
            SUM(night_rider_cost) AS rider_cost,
            SUM(night_packaging_cost) AS packaging_cost,
            SUM(store_night_cost) AS store_night_cost,
            SUM(store_night_cm) AS contribution_margin,
            SUM(store_night_cm) / NULLIF(SUM(night_orders), 0) AS cm_per_order,
            SUM(store_night_cost) / NULLIF(SUM(night_orders), 0) AS store_cost_per_order,
            -- Breakeven orders/night at current unit economics before fixed store cost
            AVG(store_night_cost) / NULLIF(
                (SUM(night_net_revenue) - SUM(night_rider_cost) - SUM(night_packaging_cost))
                / NULLIF(SUM(night_orders), 0),
                0
            ) AS breakeven_orders_per_night
        FROM fact_store_nights
        {sn_where}
        GROUP BY store_id, city
        ORDER BY contribution_margin ASC
    """, sn_params).df()


def get_store_night_daily(
    conn: duckdb.DuckDBPyConnection,
    filters: Optional[FilterState] = None,
) -> pd.DataFrame:
    """Return daily store-night ledger including any zero-order store-nights."""
    f = filters or FilterState(since_launch_only=True)
    sn_where, sn_params = f.build_store_night_where()
    return conn.execute(f"""
        SELECT *
        FROM fact_store_nights
        {sn_where}
        ORDER BY order_date_ist, store_id
    """, sn_params).df()


def get_hourly_economics(
    conn: duckdb.DuckDBPyConnection,
    filters: Optional[FilterState] = None,
) -> pd.DataFrame:
    """Return hour-by-hour operational and contribution margin metrics."""
    f = filters or FilterState(since_launch_only=True)
    where_sql, params = f.build_where()
    return conn.execute(f"""
        SELECT
            order_hour_ist AS hour,
            period,
            COUNT(*) AS orders,
            SUM(gmv) AS gmv,
            SUM(refund_amount) AS refunds,
            AVG(gmv) AS aov,
            AVG(discount) AS avg_discount,
            AVG(delivery_fee) AS avg_delivery_fee,
            AVG(net_revenue) AS avg_net_revenue,
            AVG(rider_cost) AS avg_rider_cost,
            AVG(packaging_cost) AS avg_packaging_cost,
            AVG(night_store_cost_alloc) AS avg_store_cost,
            AVG(contribution_margin) AS cm_per_order,
            SUM(contribution_margin) AS total_cm,
            AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END) * 100.0 AS on_time_pct,
            (SUM(refund_amount) / NULLIF(SUM(gmv), 0)) * 100.0 AS refund_rate_pct,
            AVG(delivered_minutes) AS avg_delivered_minutes
        FROM fact_orders
        {where_sql}
        GROUP BY order_hour_ist, period
        ORDER BY order_hour_ist
    """, params).df()
