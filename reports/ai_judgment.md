# M7 — AI Judgment, Verification Log & Observed Mistake

## 1. Where AI Assisted Development
AI assisted with:
- Structuring the modular Python architecture (`config.py`, `src/`, `views/`, `tests/`).
- Drafting DuckDB SQL transformations for UTC → IST conversion, duplicate detection, and the Cartesian `fact_store_nights` fixed-cost spine.
- Writing Plotly dark-theme chart builders, ReportLab PDF layout code, Streamlit page layouts, and pytest unit test scaffolding.
- Designing the statistical analysis suite (`statsmodels` OLS novelty trend, `proportions_ztest`, user-cluster bootstrap CIs, Holt-Winters forecasting).

## 2. How AI-Generated SQL and Python Were Checked
Every generated calculation was independently cross-checked before moving to the next phase:
1. **Raw data profiling first:** Executed standalone pandas profiling directly on `Data _set/*.csv` before writing any SQL so no column names, timezone flags, refund links, or test-order rules were guessed.
2. **Dual-engine reconciliation:** Verified key headline counts and ratios independently in both `pandas` (profiling scripts) and `DuckDB` (`sql/business_questions.sql`), confirming exact match:
   - `340,249` raw rows → `3,702` duplicate `order_id` rows removed → `102,224` UTC rows → `316,981` cleaned delivered orders → `10,005` unique linked refunds → `29,343` post-launch night orders.
3. **Output inspection after execution:** Every module was executed end-to-end against live DuckDB data and raw numeric tables were printed and sanity-checked for magnitude, signs, and denominators.
4. **Automated pytest reconciliation suite (`tests/test_zippto.py`):** Tests verify UTC conversion, city normalisation, deduplication, refund linkage, zero-order store-night fixed cost inclusion, repeat rates, and experiment SRM/lift math.

## 3. Genuine Observed AI Mistake & How It Was Caught and Fixed

### Mistake: `breakeven_orders_per_night` Off by a Factor of 56×
- **Where it occurred:** `src/financials.py` inside `get_store_night_summary()`.
- **What the AI wrote originally:**
  ```sql
  SUM(store_night_cost) / NULLIF(
      (SUM(night_net_revenue) - SUM(night_rider_cost) - SUM(night_packaging_cost))
      / NULLIF(SUM(night_orders), 0),
      0
  ) AS breakeven_orders_per_night
  ```
- **How it was caught:** When inspecting the printed live output from our end-to-end verification script (`verify_pipeline.py`), `SHYD00` reported `breakeven_orders_per_night = 2,661.05` — which is physically impossible for a single store in one 4-hour night window! Dividing `2,661.05` by `56` nights yielded `~47.5 orders/store-night`, revealing immediately that the numerator summed all 56 nights of fixed store cost (`56 × ₹2,300 = ₹128,800`) instead of a single store-night's cost (`₹2,300`).
- **Root cause fix:** Changed `SUM(store_night_cost)` to `AVG(store_night_cost)` in `src/financials.py`, yielding realistic per-night breakeven volumes of `~45–50 orders/store-night`.

### Additional Verified Bugs Caught During Deployment & Live Testing
1. **Plotly categorical `add_vline` `TypeError` (live Streamlit Cloud bug):**
   - On `All 16 Weeks (Wks 1–16)`, `fig.add_vline(x="W9", annotation_text=...)` in `src/charts.py` threw a `TypeError` on categorical string x-axes. Fixed by replacing with `add_shape(type="line", yref="paper")` + `add_annotation(yref="paper")` and adding a pytest regression test.
2. **Gemini API model deprecation & metric ambiguity:**
   - Verified directly against the live Google Gemini API that `gemini-2.5-flash` / `gemini-2.0-flash` returned HTTP 404 for new keys, switching to active `gemini-3.5-flash-lite` (HTTP 200).
   - Observed Gemini generating order-count refund rate (`has_refund / COUNT(*)`) instead of official GMV refund rate (`SUM(refund_amount) / SUM(gmv)`), and tightened `SCHEMA_CONTEXT` with explicit official metric definitions.
3. **Hardcoded summary numbers in `views/cfo_insights.py` & `src/reports.py`:**
   - Caught during final audit scan and replaced with 100% live DuckDB-computed values.
4. **Environment dependency conflict:**
   - Unpinned `reportlab 5.2.0` required `pillow>=13.0.0`, conflicting with `streamlit 1.60.0` (`pillow<13`). Fixed by pinning `reportlab<5` and `pillow<13` in `requirements.txt`.

## 4. Decisions Independently Verified Against Source Data
- **Timezone determination:** Verified empirically via hourly order distributions (and exact 1:1 match with `source_system='legacy_pos'` and trailing `'Z'`), NOT guessed blindly.
- **Refund attribution:** Discovered empirically that every refund row occurs exactly `+6.0` hours after its base order's IST timestamp (`min=6.0, mean=6.0, max=6.0`), so filtering refunds on their own timestamp misattributes `4,303` refunds across the night/day boundary. Verified 100% 1:1 linkage via `REGEXP_REPLACE(order_id, '-R$', '')`.
- **Experiment compliance:** Verified 100% clean delivery-fee treatment (`15,754/15,754` free-delivery night orders paid ₹0; `13,589/13,589` control night orders paid ₹25; `144,383/144,383` day orders paid ₹15).
- **Zero-order store-night logic:** Verified all 896 post-launch store-nights in the real dataset have `≥10` orders, AND wrote an explicit synthetic unit test inserting a zero-order store-night to prove our engine charges ₹2,300 for empty store-nights.
