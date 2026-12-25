"""Idempotent DuckDB ingestion, schema creation, and connection helpers."""
from __future__ import annotations

import json
import logging
import zipfile
from pathlib import Path
from typing import Dict, Optional

import duckdb

from config import (
    CANONICAL_CITIES,
    CITY_ALIAS_MAP,
    DATASET_END_DATE,
    DATASET_START_DATE,
    DB_PATH,
    LAUNCH_TIMESTAMP_IST,
    NIGHT_HOUR_END_EXCLUSIVE,
    NIGHT_HOUR_START,
    RAW_DATA_DIR,
    ensure_directories,
)

logger = logging.getLogger(__name__)

RAW_REQUIRED_FILES = (
    "orders.csv",
    "customers.csv",
    "stores.csv",
    "riders.csv",
    "experiment_assignment.csv",
    "cost_rider_by_hour.csv",
    "cost_sheet.json",
)


def _locate_or_extract_dataset(raw_dir: Path = RAW_DATA_DIR) -> Path:
    """Locate raw dataset files, automatically extracting a zip archive if needed."""
    if raw_dir.exists() and all((raw_dir / f).exists() for f in RAW_REQUIRED_FILES):
        return raw_dir

    parent = raw_dir.parent
    for zip_path in parent.glob("*.zip"):
        logger.info("Extracting dataset archive %s into %s", zip_path, parent)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(parent)
        if raw_dir.exists() and all((raw_dir / f).exists() for f in RAW_REQUIRED_FILES):
            return raw_dir
        for candidate in parent.iterdir():
            if candidate.is_dir() and all((candidate / f).exists() for f in RAW_REQUIRED_FILES):
                return candidate

    raise FileNotFoundError(
        f"Zippto dataset files not found in {raw_dir}. Expected: {', '.join(RAW_REQUIRED_FILES)}"
    )


def get_connection(db_path: Path = DB_PATH, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """Open a DuckDB connection, ensuring the parent directory exists."""
    ensure_directories()
    conn = duckdb.connect(str(db_path), read_only=read_only)
    return conn


def _build_city_case_sql(column_expr: str) -> str:
    """Build deterministic SQL CASE expression for city normalisation."""
    clauses = "\n            ".join(
        f"WHEN '{alias}' THEN '{canonical}'"
        for alias, canonical in CITY_ALIAS_MAP.items()
    )
    return (
        f"CASE LOWER(TRIM({column_expr}))\n"
        f"            {clauses}\n"
        f"            ELSE TRIM({column_expr})\n"
        f"        END"
    )


def _read_cost_sheet(raw_dir: Path) -> Dict[str, object]:
    with open(raw_dir / "cost_sheet.json", "r", encoding="utf-8") as fh:
        return json.load(fh)


def _sql_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace("'", "''")


def build_raw_and_clean_schema(conn: duckdb.DuckDBPyConnection, raw_dir: Path) -> None:
    """Load raw CSV/JSON sources and build all cleaned analytical tables idempotently."""
    cost_sheet = _read_cost_sheet(raw_dir)
    gm_rate = float(cost_sheet["gross_margin_on_goods"])
    pkg_cost = float(cost_sheet["packaging_cost_per_order"])
    store_night_cost = float(cost_sheet["night_store_cost_per_store_per_night_inr"])
    cost_notes = str(cost_sheet.get("notes", "")).replace("'", "''")

    # 1. Load RAW tables verbatim (preserving all source strings & timestamps for auditing)
    conn.execute(f"""
        CREATE OR REPLACE TABLE raw_orders AS
        SELECT *
        FROM read_csv(
            '{_sql_path(raw_dir / "orders.csv")}',
            header=true,
            columns={{
                'order_id': 'VARCHAR',
                'customer_id': 'VARCHAR',
                'store_id': 'VARCHAR',
                'rider_id': 'VARCHAR',
                'city': 'VARCHAR',
                'created_at': 'VARCHAR',
                'source_system': 'VARCHAR',
                'status': 'VARCHAR',
                'gmv': 'DOUBLE',
                'discount': 'DOUBLE',
                'delivery_fee': 'DOUBLE',
                'promo_code': 'VARCHAR',
                'promised_minutes': 'INTEGER',
                'delivered_minutes': 'DOUBLE',
                'is_test': 'BOOLEAN'
            }}
        );
    """)

    conn.execute(f"""
        CREATE OR REPLACE TABLE dim_customers AS
        SELECT
            customer_id,
            city,
            CAST(signup_date AS DATE) AS signup_date
        FROM read_csv_auto('{_sql_path(raw_dir / "customers.csv")}');
    """)

    conn.execute(f"""
        CREATE OR REPLACE TABLE dim_stores AS
        SELECT
            store_id,
            city,
            CAST(night_enabled AS BOOLEAN) AS night_enabled
        FROM read_csv_auto('{_sql_path(raw_dir / "stores.csv")}');
    """)

    conn.execute(f"""
        CREATE OR REPLACE TABLE dim_riders AS
        SELECT
            rider_id,
            city
        FROM read_csv_auto('{_sql_path(raw_dir / "riders.csv")}');
    """)

    conn.execute(f"""
        CREATE OR REPLACE TABLE dim_experiment_assignment AS
        SELECT
            customer_id,
            experiment_group,
            CAST(assigned_at AS DATE) AS assigned_at
        FROM read_csv_auto('{_sql_path(raw_dir / "experiment_assignment.csv")}');
    """)

    conn.execute(f"""
        CREATE OR REPLACE TABLE cost_rider_by_hour AS
        SELECT
            CAST(hour AS INTEGER) AS hour,
            CAST(rider_cost_per_order AS DOUBLE) AS rider_cost_per_order
        FROM read_csv_auto('{_sql_path(raw_dir / "cost_rider_by_hour.csv")}');
    """)

    conn.execute(f"""
        CREATE OR REPLACE TABLE cost_sheet AS
        SELECT
            {gm_rate}::DOUBLE AS gross_margin_on_goods,
            {pkg_cost}::DOUBLE AS packaging_cost_per_order,
            {store_night_cost}::DOUBLE AS night_store_cost_per_store_per_night_inr,
            '{cost_notes}' AS notes;
    """)

    city_case_sql = _build_city_case_sql("city")
    canonical_tuple = ", ".join(f"'{c}'" for c in CANONICAL_CITIES)

    # 2. Staged normalised table (keeps row_num, flags UTC, converts to IST, preserves raw fields)
    # Note: UTC rows are strictly detected by trailing 'Z' (verified 1:1 with source_system='legacy_pos').
    # DuckDB handles fixed IST offset (+05:30; India observes no DST).
    conn.execute(f"""
        CREATE OR REPLACE TABLE stg_orders AS
        WITH base AS (
            SELECT
                ROW_NUMBER() OVER () AS raw_row_id,
                order_id,
                customer_id,
                store_id,
                rider_id,
                city AS raw_city,
                {city_case_sql} AS city,
                created_at AS raw_created_at,
                source_system,
                CASE
                    WHEN RIGHT(TRIM(created_at), 1) = 'Z' THEN TRUE
                    ELSE FALSE
                END AS is_utc_timestamp,
                CASE
                    WHEN RIGHT(TRIM(created_at), 1) = 'Z' THEN
                        CAST(
                            strptime(created_at, '%Y-%m-%dT%H:%M:%SZ') + INTERVAL '5 hours 30 minutes'
                            AS TIMESTAMP
                        )
                    ELSE
                        TRY_CAST(created_at AS TIMESTAMP)
                END AS created_at_ist,
                UPPER(TRIM(status)) AS status,
                gmv,
                COALESCE(discount, 0.0) AS discount,
                COALESCE(delivery_fee, 0.0) AS delivery_fee,
                NULLIF(TRIM(COALESCE(promo_code, '')), '') AS promo_code,
                promised_minutes,
                delivered_minutes,
                COALESCE(is_test, FALSE) AS is_test,
                CASE
                    WHEN UPPER(TRIM(status)) = 'REFUNDED' AND RIGHT(order_id, 2) = '-R' THEN TRUE
                    ELSE FALSE
                END AS is_refund_row,
                REGEXP_REPLACE(order_id, '-R$', '') AS base_order_id
            FROM raw_orders
        )
        SELECT
            *,
            CAST(created_at_ist AS DATE) AS order_date_ist,
            EXTRACT(HOUR FROM created_at_ist)::INTEGER AS order_hour_ist,
            CASE
                WHEN EXTRACT(HOUR FROM created_at_ist) >= {NIGHT_HOUR_START}
                 AND EXTRACT(HOUR FROM created_at_ist) < {NIGHT_HOUR_END_EXCLUSIVE}
                THEN TRUE
                ELSE FALSE
            END AS is_night,
            CASE
                WHEN EXTRACT(HOUR FROM created_at_ist) >= {NIGHT_HOUR_START}
                 AND EXTRACT(HOUR FROM created_at_ist) < {NIGHT_HOUR_END_EXCLUSIVE}
                THEN 'Night'
                ELSE 'Day'
            END AS period,
            CASE
                WHEN created_at_ist >= TIMESTAMP '{LAUNCH_TIMESTAMP_IST}' THEN TRUE
                ELSE FALSE
            END AS is_since_launch,
            (FLOOR(DATE_DIFF('day', DATE '{DATASET_START_DATE}', CAST(created_at_ist AS DATE)) / 7) + 1)::INTEGER AS week_num,
            CASE WHEN raw_city != city THEN TRUE ELSE FALSE END AS city_was_normalised,
            CASE WHEN city NOT IN ({canonical_tuple}) THEN TRUE ELSE FALSE END AS has_unknown_city,
            ROW_NUMBER() OVER (
                PARTITION BY order_id
                ORDER BY
                    CASE WHEN is_utc_timestamp THEN 1 ELSE 0 END ASC,
                    CASE WHEN raw_city = city THEN 0 ELSE 1 END ASC,
                    raw_row_id ASC
            ) AS order_id_rn
        FROM base;
    """)

    # 3. Deduplicated, non-test transaction table (preserves DELIVERED, CANCELLED, and REFUNDED separately)
    conn.execute("""
        CREATE OR REPLACE TABLE clean_transactions AS
        SELECT *
        FROM stg_orders
        WHERE order_id_rn = 1
          AND NOT is_test;
    """)

    # 4. Separate cleaned refunds table (unique refund rows, negative GMV preserved as refund_amount_abs)
    conn.execute("""
        CREATE OR REPLACE TABLE clean_refunds AS
        SELECT
            order_id AS refund_id,
            base_order_id AS order_id,
            customer_id,
            store_id,
            rider_id,
            city,
            raw_created_at AS refund_raw_created_at,
            created_at_ist AS refund_created_at_ist,
            is_utc_timestamp AS refund_is_utc,
            gmv AS refund_gmv_signed,
            ABS(gmv) AS refund_amount,
            source_system AS refund_source_system
        FROM clean_transactions
        WHERE is_refund_row;
    """)

    # 5. Cleaned delivered orders enriched with dimensions, refunds, and order-level variable costs
    # Refunds are linked by base order_id (1:1 verified) so refund amounts belong to the original
    # order's night/day period, hour, city, and launch window (refund timestamps occur exactly +6h later).
    conn.execute("""
        CREATE OR REPLACE TABLE clean_orders_delivered AS
        SELECT
            o.order_id,
            o.customer_id,
            o.store_id,
            o.rider_id,
            o.city,
            o.raw_city,
            o.raw_created_at,
            o.created_at_ist,
            o.source_system,
            o.is_utc_timestamp,
            o.order_date_ist,
            o.order_hour_ist,
            o.is_night,
            o.period,
            o.is_since_launch,
            o.week_num,
            DATE_TRUNC('week', o.order_date_ist)::DATE AS week_start_date,
            DAYNAME(o.order_date_ist) AS day_of_week,
            o.gmv,
            o.discount,
            o.delivery_fee,
            o.promo_code,
            o.promised_minutes,
            o.delivered_minutes,
            CASE WHEN o.delivered_minutes <= o.promised_minutes THEN TRUE ELSE FALSE END AS is_on_time,
            s.night_enabled AS store_night_enabled,
            c.signup_date AS customer_signup_date,
            e.experiment_group,
            e.assigned_at AS experiment_assigned_at,
            COALESCE(r.refund_amount, 0.0) AS refund_amount,
            CASE WHEN r.refund_id IS NOT NULL THEN TRUE ELSE FALSE END AS has_refund,
            r.refund_id,
            r.refund_created_at_ist,
            (o.gmv - COALESCE(r.refund_amount, 0.0)) AS net_gmv,
            cs.gross_margin_on_goods,
            -- Official cost_sheet.json Net Revenue: 22% * (GMV - discount) + delivery_fee
            (cs.gross_margin_on_goods * (o.gmv - o.discount) + o.delivery_fee) AS net_revenue,
            -- Alternative sensitivity: Net Revenue after subtracting refunded goods margin (22% of net GMV - discount)
            (cs.gross_margin_on_goods * GREATEST(o.gmv - COALESCE(r.refund_amount, 0.0) - o.discount, 0.0) + o.delivery_fee) AS net_revenue_post_refund_margin,
            rc.rider_cost_per_order AS rider_cost,
            cs.packaging_cost_per_order AS packaging_cost
        FROM clean_transactions o
        LEFT JOIN (
            SELECT
                order_id,
                SUM(refund_amount) AS refund_amount,
                MIN(refund_id) AS refund_id,
                MIN(refund_created_at_ist) AS refund_created_at_ist
            FROM clean_refunds
            GROUP BY order_id
        ) r ON o.order_id = r.order_id
        LEFT JOIN dim_stores s ON o.store_id = s.store_id
        LEFT JOIN dim_customers c ON o.customer_id = c.customer_id
        LEFT JOIN dim_experiment_assignment e ON o.customer_id = e.customer_id
        LEFT JOIN cost_rider_by_hour rc ON o.order_hour_ist = rc.hour
        CROSS JOIN cost_sheet cs
        WHERE o.status = 'DELIVERED'
          AND NOT o.is_refund_row
          AND o.gmv > 0
          AND o.delivered_minutes IS NOT NULL
          AND o.delivered_minutes > 0;
    """)

    # 6. Cleaned cancelled orders (kept separate for operational transparency)
    conn.execute("""
        CREATE OR REPLACE TABLE clean_orders_cancelled AS
        SELECT
            order_id,
            customer_id,
            store_id,
            rider_id,
            city,
            created_at_ist,
            order_date_ist,
            order_hour_ist,
            is_night,
            period,
            is_since_launch,
            week_num,
            gmv,
            discount,
            delivery_fee,
            promo_code,
            promised_minutes
        FROM clean_transactions
        WHERE status = 'CANCELLED';
    """)

    # 7. Complete store-night calendar spine (EVERY night-enabled store x EVERY calendar date since launch)
    # Guarantees zero-order store-nights are ALWAYS included and charged ₹2,300/night!
    conn.execute(f"""
        CREATE OR REPLACE TABLE fact_store_nights AS
        WITH night_dates AS (
            SELECT CAST(d AS DATE) AS order_date_ist
            FROM generate_series(
                DATE '{LAUNCH_TIMESTAMP_IST[:10]}',
                DATE '{DATASET_END_DATE}',
                INTERVAL '1 day'
            ) AS t(d)
        ),
        spine AS (
            SELECT
                s.store_id,
                s.city,
                d.order_date_ist,
                (FLOOR(DATE_DIFF('day', DATE '{DATASET_START_DATE}', d.order_date_ist) / 7) + 1)::INTEGER AS week_num,
                cs.night_store_cost_per_store_per_night_inr AS store_night_cost
            FROM dim_stores s
            CROSS JOIN night_dates d
            CROSS JOIN cost_sheet cs
            WHERE s.night_enabled = TRUE
        ),
        agg AS (
            SELECT
                store_id,
                order_date_ist,
                COUNT(*) AS night_orders,
                SUM(gmv) AS night_gmv,
                SUM(refund_amount) AS night_refunds,
                SUM(net_gmv) AS night_net_gmv,
                SUM(net_revenue) AS night_net_revenue,
                SUM(rider_cost) AS night_rider_cost,
                SUM(packaging_cost) AS night_packaging_cost
            FROM clean_orders_delivered
            WHERE is_since_launch AND is_night
            GROUP BY store_id, order_date_ist
        )
        SELECT
            sp.store_id,
            sp.city,
            sp.order_date_ist,
            sp.week_num,
            sp.store_night_cost,
            COALESCE(a.night_orders, 0)::INTEGER AS night_orders,
            CASE WHEN COALESCE(a.night_orders, 0) = 0 THEN TRUE ELSE FALSE END AS is_zero_order_store_night,
            COALESCE(a.night_gmv, 0.0) AS night_gmv,
            COALESCE(a.night_refunds, 0.0) AS night_refunds,
            COALESCE(a.night_net_gmv, 0.0) AS night_net_gmv,
            COALESCE(a.night_net_revenue, 0.0) AS night_net_revenue,
            COALESCE(a.night_rider_cost, 0.0) AS night_rider_cost,
            COALESCE(a.night_packaging_cost, 0.0) AS night_packaging_cost,
            CASE
                WHEN COALESCE(a.night_orders, 0) > 0 THEN sp.store_night_cost / a.night_orders
                ELSE NULL
            END AS allocated_cost_per_order,
            (
                COALESCE(a.night_net_revenue, 0.0)
                - COALESCE(a.night_rider_cost, 0.0)
                - COALESCE(a.night_packaging_cost, 0.0)
                - sp.store_night_cost
            ) AS store_night_cm
        FROM spine sp
        LEFT JOIN agg a
            ON sp.store_id = a.store_id
           AND sp.order_date_ist = a.order_date_ist;
    """)

    # 8. Order-level fact table with allocated night store cost and contribution margin
    # Note: Day orders carry 0 night store cost. Night orders share their store-night's fixed cost
    # equally across that store-night's delivered orders.
    # For totals/averages involving zero-order store-nights, always add unallocated zero-order
    # store-night fixed costs from fact_store_nights (see src/financials.py).
    conn.execute("""
        CREATE OR REPLACE TABLE fact_orders AS
        SELECT
            o.*,
            CASE
                WHEN o.is_since_launch AND o.is_night THEN COALESCE(sn.allocated_cost_per_order, 0.0)
                ELSE 0.0
            END AS night_store_cost_alloc,
            (
                o.net_revenue
                - o.rider_cost
                - o.packaging_cost
                - CASE
                    WHEN o.is_since_launch AND o.is_night THEN COALESCE(sn.allocated_cost_per_order, 0.0)
                    ELSE 0.0
                  END
            ) AS contribution_margin,
            (
                o.net_revenue_post_refund_margin
                - o.rider_cost
                - o.packaging_cost
                - CASE
                    WHEN o.is_since_launch AND o.is_night THEN COALESCE(sn.allocated_cost_per_order, 0.0)
                    ELSE 0.0
                  END
            ) AS contribution_margin_post_refund_adj,
            (
                o.net_revenue
                - o.refund_amount
                - o.rider_cost
                - o.packaging_cost
                - CASE
                    WHEN o.is_since_launch AND o.is_night THEN COALESCE(sn.allocated_cost_per_order, 0.0)
                    ELSE 0.0
                  END
            ) AS contribution_margin_full_refund_deducted
        FROM clean_orders_delivered o
        LEFT JOIN fact_store_nights sn
            ON o.store_id = sn.store_id
           AND o.order_date_ist = sn.order_date_ist;
    """)


def initialize_database(
    db_path: Path = DB_PATH,
    raw_dir: Path = RAW_DATA_DIR,
    force_rebuild: bool = False,
) -> Path:
    """Initialise DuckDB database idempotently.

    Skips rebuilding if the database already contains all expected tables and
    `force_rebuild` is False.
    """
    ensure_directories()
    expected_tables = {
        "raw_orders",
        "dim_customers",
        "dim_stores",
        "dim_riders",
        "dim_experiment_assignment",
        "cost_rider_by_hour",
        "cost_sheet",
        "stg_orders",
        "clean_transactions",
        "clean_refunds",
        "clean_orders_delivered",
        "clean_orders_cancelled",
        "fact_store_nights",
        "fact_orders",
    }

    if db_path.exists() and not force_rebuild:
        try:
            with get_connection(db_path, read_only=True) as conn:
                existing = {
                    row[0]
                    for row in conn.execute("SHOW TABLES").fetchall()
                }
                if expected_tables.issubset(existing):
                    cnt = conn.execute("SELECT COUNT(*) FROM fact_orders").fetchone()[0]
                    if cnt > 0:
                        logger.info("DuckDB already initialised with %s delivered orders.", cnt)
                        return db_path
        except Exception as exc:
            logger.warning("Existing DB check failed (%s); rebuilding.", exc)

    located_dir = _locate_or_extract_dataset(raw_dir)
    logger.info("Building DuckDB database at %s from %s", db_path, located_dir)
    with get_connection(db_path, read_only=False) as conn:
        build_raw_and_clean_schema(conn, located_dir)
        raw_cnt = conn.execute("SELECT COUNT(*) FROM raw_orders").fetchone()[0]
        clean_cnt = conn.execute("SELECT COUNT(*) FROM fact_orders").fetchone()[0]
        logger.info("DuckDB ready: %s raw rows -> %s cleaned delivered orders.", raw_cnt, clean_cnt)
    return db_path
