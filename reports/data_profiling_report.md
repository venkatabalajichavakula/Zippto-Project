# Zippto Night Owl — Initial Data Profiling Report

**Source Directory:** `Data _set/` (preserved untouched, read-only)  
**Profiled Tables:** 6 tabular files + 1 JSON cost sheet

## 1. Schema & Row Counts

| File | Rows | Columns | Primary Key | Notes |
|---|---:|---:|---|---|
| `orders.csv` | 340,249 | 15 | `order_id` (after dedup) | 16 weeks (2026-08-03 to 2026-11-22 IST); contains duplicates, UTC timestamps, refunds (`-R`), cancelled, test orders |
| `customers.csv` | 42,000 | 3 | `customer_id` | 4 cities: Bengaluru (14,374), Mumbai (12,641), Gurugram (7,527), Hyderabad (7,458) |
| `stores.csv` | 28 | 3 | `store_id` | 7 stores/city × 4 cities; 4 `night_enabled=True` per city (16 total) |
| `riders.csv` | 240 | 2 | `rider_id` | 60 riders/city |
| `experiment_assignment.csv` | 42,000 | 3 | `customer_id` | 1:1 with `customers.csv`; `free_delivery` (21,098) vs `control` (20,902); all `assigned_at = 2026-09-28` |
| `cost_rider_by_hour.csv` | 24 | 2 | `hour` | ₹58 (00–03), ₹42 (04–05, 22–23), ₹34 (06–21) |
| `cost_sheet.json` | 1 | 4 | — | 22% goods margin, ₹7 packaging/order, ₹2,300/night-enabled store/night |

## 2. Planted Data-Quality Findings

1. **Duplicate `order_id` rows (3,702 total removed):**
   - Only 1,133 are exact full-row duplicates; **2,569** are cross-format duplicates of the exact same `order_id` differing only in `city` spelling and/or `source_system`/`created_at` formatting (`app` IST vs `legacy_pos` UTC).
   - After standardising city names and converting UTC → IST, every duplicate pair matches 100% on every business attribute.
   - Breakdown: 3,477 DELIVERED, 123 REFUNDED, 102 CANCELLED (17 overlap with `is_test=True`).
2. **Mixed UTC & IST timestamps (102,224 raw rows):**
   - Exact 1:1 correspondence: all `legacy_pos` rows end in `Z` (ISO-8601 UTC); all `app` rows are naive IST strings.
   - Naive parsing of the remaining deduplicated `legacy_pos` delivered rows flips **15,484** orders between night and day (and flips orders across the launch cutoff `2026-09-28 00:00 IST`). *(Note: pre-dedup cross-system `legacy_pos` rows included an additional 245 duplicate pairs resolved in favor of the `app` IST copy.)*
3. **Inconsistent city spellings (13 raw variants):**
   - `Bengaluru`, `bengaluru `, `Bangalore`, `BLR`
   - `Mumbai`, `mumbai`, `Bombay`
   - `Gurugram`, `gurugram`, `Gurgaon`
   - `Hyderabad`, `hyderabad `, `Hyd`
4. **Refunds as negative rows (10,128 raw → 10,005 unique):**
   - `order_id` carries `-R` suffix, `status='REFUNDED'`, `gmv < 0`, `discount = 0`, `delivery_fee = 0`.
   - 100% link cleanly to a `DELIVERED` base order via `REGEXP_REPLACE(order_id, '-R$', '')`.
   - **Critical discovery:** every refund timestamp is **exactly +6.0 hours** after the base order's IST timestamp. Therefore 4,303 refunds land in the opposite night/day window if filtered on the refund's own timestamp! Refunds must be joined to base orders.
5. **Test orders (917 raw → 900 unique):**
   - `is_test = True`, `order_id` starts with `T`, `customer_id = 'C_TEST_QA'`, `gmv = 1.0`. Accounts for 100% of orphan `customer_id` foreign keys and 100% of `discount > gmv` anomalies among non-refunded rows.
6. **Cancelled orders (8,793 raw → 8,661 unique non-test):**
   - Valid non-delivered statuses with `delivered_minutes IS NULL`; isolated cleanly in `clean_orders_cancelled`.

## 3. Documented Ambiguities & Official Conventions

- **Official Net Revenue formula (`cost_sheet.json`):** `0.22 * (GMV - discount) + delivery_fee`. Refunds are reported separately (Q9 & net GMV in Q2), and our Unit Economics module also displays a sensitivity toggle showing contribution margin *after* deducting refunded goods margin (`22% × refund`) and *after* deducting full refund GMV (`100% × refund`) for full CFO transparency.
- **Operating hours:** No delivered orders exist between `04:00` and `05:59 IST`. Raw timestamps in hours 4–5 are refund rows triggered 6 hours after 22:00–23:59 orders.
- **Store-night allocation:** Fixed ₹2,300/store-night applies to all 16 night-enabled stores × 56 post-launch dates (896 store-nights = ₹20,60,800). In this dataset all 896 store-nights have ≥10 orders (min=10, median=31, max=66), but our `fact_store_nights` table always generates the complete Cartesian spine so zero-order store-nights are never dropped.
- **Experiment compliance:** 100% clean assignment — all 15,754 `free_delivery` night orders paid ₹0 delivery fee, all 13,589 `control` night orders paid ₹25 delivery fee, and all 144,383 post-launch day orders paid ₹15 delivery fee.
