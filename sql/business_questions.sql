-- Zippto Night Owl: All 12 Official Business Questions (DuckDB SQL)
-- Definitions:
--   Night = 00:00 <= order_hour_ist < 04:00 (Asia/Kolkata IST)
--   Day   = all other hours (06:00-23:59 IST; zero delivered orders 04:00-05:59)
--   Since launch = created_at_ist >= TIMESTAMP '2026-09-28 00:00:00' (weeks 9-16)
--   Cleaned delivered orders = deduplicated, non-test, status='DELIVERED', IST-normalised,
--   refunds linked 1:1 via base order_id into clean_refunds.

-- Q1: How many delivered orders are there after cleaning (all 16 weeks)?
SELECT
    COUNT(*) AS delivered_orders_all_16_weeks
FROM clean_orders_delivered;

-- Q2: What is the net GMV (GMV minus refunds) by city since launch? Rank the cities.
SELECT
    RANK() OVER (ORDER BY SUM(net_gmv) DESC) AS city_rank,
    city,
    COUNT(*) AS delivered_orders,
    ROUND(SUM(gmv), 2) AS gross_gmv_inr,
    ROUND(SUM(refund_amount), 2) AS refunded_gmv_inr,
    ROUND(SUM(net_gmv), 2) AS net_gmv_inr
FROM clean_orders_delivered
WHERE is_since_launch = TRUE
GROUP BY city
ORDER BY net_gmv_inr DESC;

-- Q3: What share of orders since launch are night orders (%)?
SELECT
    COUNT(*) FILTER (WHERE is_night) AS night_orders,
    COUNT(*) AS total_orders_since_launch,
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_night) / COUNT(*), 2) AS night_order_share_pct
FROM clean_orders_delivered
WHERE is_since_launch = TRUE;

-- Q4: What is the average order value (GMV) of night orders and of day orders since launch?
SELECT
    period,
    COUNT(*) AS orders,
    ROUND(AVG(gmv), 2) AS avg_gmv_inr,
    ROUND(MEDIAN(gmv), 2) AS median_gmv_inr
FROM clean_orders_delivered
WHERE is_since_launch = TRUE
GROUP BY period
ORDER BY period DESC;

-- Q5: What is the on-time % (delivered within promised minutes) for night and day orders since launch?
SELECT
    period,
    COUNT(*) FILTER (WHERE is_on_time) AS on_time_orders,
    COUNT(*) AS total_orders,
    ROUND(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct,
    ROUND(AVG(delivered_minutes), 2) AS avg_delivered_min,
    ROUND(AVG(promised_minutes), 2) AS avg_promised_min
FROM clean_orders_delivered
WHERE is_since_launch = TRUE
GROUP BY period
ORDER BY period DESC;

-- Q6: What is the contribution margin per order for night and for day orders since launch
-- (net revenue after discounts, minus rider cost, packaging and night store cost,
--  including store-nights with no orders)?
WITH order_totals AS (
    SELECT
        period,
        COUNT(*) AS orders,
        SUM(net_revenue) AS net_revenue,
        SUM(rider_cost) AS rider_cost,
        SUM(packaging_cost) AS packaging_cost
    FROM clean_orders_delivered
    WHERE is_since_launch = TRUE
    GROUP BY period
),
night_fixed AS (
    SELECT
        SUM(store_night_cost) AS total_night_store_cost,
        COUNT(*) AS total_store_nights,
        COUNT(*) FILTER (WHERE is_zero_order_store_night) AS zero_order_store_nights
    FROM fact_store_nights
)
SELECT
    o.period,
    o.orders,
    ROUND(o.net_revenue, 2) AS net_revenue_inr,
    ROUND(o.rider_cost, 2) AS rider_cost_inr,
    ROUND(o.packaging_cost, 2) AS packaging_cost_inr,
    ROUND(CASE WHEN o.period = 'Night' THEN nf.total_night_store_cost ELSE 0.0 END, 2) AS night_store_cost_inr,
    ROUND(
        o.net_revenue - o.rider_cost - o.packaging_cost
        - CASE WHEN o.period = 'Night' THEN nf.total_night_store_cost ELSE 0.0 END,
        2
    ) AS contribution_margin_inr,
    ROUND(
        (
            o.net_revenue - o.rider_cost - o.packaging_cost
            - CASE WHEN o.period = 'Night' THEN nf.total_night_store_cost ELSE 0.0 END
        ) / o.orders,
        2
    ) AS cm_per_order_inr,
    nf.total_store_nights,
    nf.zero_order_store_nights
FROM order_totals o
CROSS JOIN night_fixed nf
ORDER BY o.period DESC;

-- Q7: Which city has the most negative contribution margin per night order?
WITH city_orders AS (
    SELECT
        city,
        COUNT(*) AS night_orders,
        SUM(net_revenue) AS net_revenue,
        SUM(rider_cost) AS rider_cost,
        SUM(packaging_cost) AS packaging_cost
    FROM clean_orders_delivered
    WHERE is_since_launch = TRUE
      AND is_night = TRUE
    GROUP BY city
),
city_fixed AS (
    SELECT
        city,
        SUM(store_night_cost) AS night_store_cost,
        COUNT(*) AS store_nights
    FROM fact_store_nights
    GROUP BY city
)
SELECT
    co.city,
    co.night_orders,
    cf.store_nights,
    ROUND(co.net_revenue - co.rider_cost - co.packaging_cost - cf.night_store_cost, 2) AS total_cm_inr,
    ROUND((co.net_revenue - co.rider_cost - co.packaging_cost - cf.night_store_cost) / co.night_orders, 2) AS cm_per_night_order_inr
FROM city_orders co
JOIN city_fixed cf ON co.city = cf.city
ORDER BY cm_per_night_order_inr ASC;

-- Q8: What is the night repeat rate: of customers with at least one night order since launch,
-- what % placed 2 or more?
WITH cust_night AS (
    SELECT
        customer_id,
        COUNT(*) AS night_orders
    FROM clean_orders_delivered
    WHERE is_since_launch = TRUE
      AND is_night = TRUE
    GROUP BY customer_id
)
SELECT
    COUNT(*) FILTER (WHERE night_orders >= 2) AS repeat_night_customers,
    COUNT(*) AS total_night_customers,
    ROUND(100.0 * COUNT(*) FILTER (WHERE night_orders >= 2) / COUNT(*), 2) AS night_repeat_rate_pct
FROM cust_night;

-- Q9: What is the refund rate (refunded GMV as % of GMV) for night and for day orders since launch?
SELECT
    period,
    COUNT(*) FILTER (WHERE has_refund) AS refunded_orders,
    COUNT(*) AS total_orders,
    ROUND(SUM(refund_amount), 2) AS refunded_gmv_inr,
    ROUND(SUM(gmv), 2) AS gross_gmv_inr,
    ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 2) AS refund_rate_pct
FROM clean_orders_delivered
WHERE is_since_launch = TRUE
GROUP BY period
ORDER BY period DESC;

-- Q10: How many duplicate order rows did you remove?
SELECT
    COUNT(*) AS duplicate_order_rows_removed,
    COUNT(*) FILTER (WHERE status = 'DELIVERED') AS dup_delivered,
    COUNT(*) FILTER (WHERE status = 'REFUNDED') AS dup_refunded,
    COUNT(*) FILTER (WHERE status = 'CANCELLED') AS dup_cancelled,
    COUNT(*) FILTER (WHERE is_test) AS dup_test_overlap
FROM stg_orders
WHERE order_id_rn > 1;

-- Q11: How many raw rows have timestamps stamped in UTC?
SELECT
    COUNT(*) AS raw_rows_stamped_utc,
    COUNT(*) FILTER (WHERE source_system = 'legacy_pos') AS legacy_pos_utc_rows,
    (SELECT COUNT(*) FROM raw_orders) AS total_raw_rows,
    ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM raw_orders), 2) AS utc_share_pct
FROM stg_orders
WHERE is_utc_timestamp = TRUE;

-- Q12: Experiment: how many night orders per assigned user did the free-delivery group
-- and the control group place since launch, and what is the % lift?
WITH assigned AS (
    SELECT
        experiment_group,
        COUNT(*) AS assigned_users
    FROM dim_experiment_assignment
    GROUP BY experiment_group
),
night_orders AS (
    SELECT
        experiment_group,
        COUNT(*) AS night_order_count
    FROM clean_orders_delivered
    WHERE is_since_launch = TRUE
      AND is_night = TRUE
    GROUP BY experiment_group
),
rates AS (
    SELECT
        a.experiment_group,
        a.assigned_users,
        COALESCE(n.night_order_count, 0) AS night_order_count,
        CAST(COALESCE(n.night_order_count, 0) AS DOUBLE) / a.assigned_users AS night_orders_per_user
    FROM assigned a
    LEFT JOIN night_orders n ON a.experiment_group = n.experiment_group
)
SELECT
    experiment_group,
    assigned_users,
    night_order_count,
    ROUND(night_orders_per_user, 4) AS night_orders_per_user,
    ROUND(
        100.0 * (
            (SELECT night_orders_per_user FROM rates WHERE experiment_group = 'free_delivery')
            - (SELECT night_orders_per_user FROM rates WHERE experiment_group = 'control')
        ) / (SELECT night_orders_per_user FROM rates WHERE experiment_group = 'control'),
        2
    ) AS lift_pct_free_vs_control
FROM rates
ORDER BY experiment_group DESC;
