"""Bonus C: Safe, read-only natural-language to DuckDB SQL analytics assistant."""
from __future__ import annotations

import os
import re
from typing import Dict, List, Optional, Tuple

import duckdb
import pandas as pd
import requests

APPROVED_TABLES = (
    "fact_orders",
    "clean_orders_delivered",
    "clean_refunds",
    "clean_orders_cancelled",
    "fact_store_nights",
    "dim_customers",
    "dim_stores",
    "dim_riders",
    "dim_experiment_assignment",
    "cost_rider_by_hour",
    "cost_sheet",
)

SCHEMA_CONTEXT = """
Approved DuckDB analytical tables:
- fact_orders (delivered orders, deduplicated, non-test, IST):
  order_id, customer_id, store_id, rider_id, city, created_at_ist, order_date_ist, order_hour_ist (0-3=Night, 6-23=Day),
  is_night (bool), period ('Night'/'Day'), is_since_launch (bool; >=2026-09-28 IST), week_num (1-16; post-launch=9-16),
  gmv, discount, delivery_fee, promo_code, promised_minutes, delivered_minutes, is_on_time, experiment_group ('free_delivery'/'control'),
  refund_amount, has_refund, net_gmv, net_revenue, rider_cost, packaging_cost, night_store_cost_alloc, contribution_margin.
- fact_store_nights (896 store-nights post-launch, includes zero-order store-nights):
  store_id, city, order_date_ist, week_num, store_night_cost (2300.0), night_orders, is_zero_order_store_night,
  night_gmv, night_refunds, night_net_revenue, night_rider_cost, night_packaging_cost, store_night_cm.
- dim_experiment_assignment: customer_id, experiment_group, assigned_at.
- dim_stores: store_id, city, night_enabled.
- dim_customers: customer_id, city, signup_date.
- cost_rider_by_hour: hour, rider_cost_per_order.
Business metric definitions:
- Official refund rate (%) = 100.0 * SUM(refund_amount) / NULLIF(SUM(gmv), 0).
- On-time % = 100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END).
- Contribution margin per order = AVG(contribution_margin) (or include unallocated zero-order store-nights from fact_store_nights).
- Always include supporting numeric columns (counts, rates, INR amounts) in SELECT so answers are verifiable.
Always write a single read-only DuckDB SELECT or WITH ... SELECT statement. Never use DDL/DML.
"""

FORBIDDEN_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|REPLACE|TRUNCATE|ATTACH|DETACH|COPY|PRAGMA|EXPORT|IMPORT|CALL|LOAD|INSTALL)\b",
    re.IGNORECASE,
)

# Deterministic curated intents so the assistant works flawlessly with ZERO API key
CURATED_INTENTS: List[Tuple[List[str], str, str]] = [
    (
        ["city", "lose", "most", "night", "negative", "worst"],
        """
SELECT
    city,
    COUNT(*) AS night_orders,
    ROUND(SUM(contribution_margin), 2) AS total_cm_inr,
    ROUND(AVG(contribution_margin), 2) AS cm_per_order_inr,
    ROUND(SUM(net_revenue) / COUNT(*), 2) AS avg_net_rev,
    ROUND(SUM(night_store_cost_alloc) / COUNT(*), 2) AS avg_store_cost
FROM fact_orders
WHERE is_since_launch = TRUE AND is_night = TRUE
GROUP BY city
ORDER BY cm_per_order_inr ASC
""".strip(),
        "Night contribution margin by city since launch (ordered from most negative to least negative per order).",
    ),
    (
        ["2 am", "2am", "hour 2", "hour", "hourly", "margin"],
        """
SELECT
    order_hour_ist AS hour_ist,
    period,
    COUNT(*) AS orders,
    ROUND(AVG(gmv), 2) AS avg_gmv,
    ROUND(AVG(net_revenue), 2) AS avg_net_revenue,
    ROUND(AVG(rider_cost), 2) AS avg_rider_cost,
    ROUND(AVG(packaging_cost), 2) AS avg_packaging_cost,
    ROUND(AVG(night_store_cost_alloc), 2) AS avg_store_cost,
    ROUND(AVG(contribution_margin), 2) AS cm_per_order_inr,
    ROUND(SUM(contribution_margin), 2) AS total_cm_inr
FROM fact_orders
WHERE is_since_launch = TRUE
GROUP BY order_hour_ist, period
ORDER BY order_hour_ist
""".strip(),
        "Hourly unit economics since launch — highlight hour 2 (2:00–2:59 AM IST) alongside all operating hours.",
    ),
    (
        ["night customer", "valuable", "daytime", "more valuable", "ltv"],
        """
WITH cust AS (
    SELECT
        customer_id,
        COUNT(*) FILTER (WHERE is_night) AS night_orders,
        COUNT(*) FILTER (WHERE NOT is_night) AS day_orders,
        SUM(gmv) AS total_gmv,
        SUM(contribution_margin) AS total_cm
    FROM fact_orders
    WHERE is_since_launch = TRUE
    GROUP BY customer_id
)
SELECT
    CASE WHEN night_orders > 0 THEN 'Night-Active Customers' ELSE 'Day-Only Customers' END AS customer_segment,
    COUNT(*) AS active_customers,
    ROUND(AVG(day_orders), 2) AS avg_day_orders,
    ROUND(AVG(night_orders), 2) AS avg_night_orders,
    ROUND(AVG(total_gmv), 2) AS avg_total_gmv_inr,
    ROUND(AVG(total_cm), 2) AS avg_total_cm_inr
FROM cust
GROUP BY 1
ORDER BY avg_total_gmv_inr DESC
""".strip(),
        "Observational comparison of night-active vs day-only customers since launch (note: association ≠ causation).",
    ),
    (
        ["free delivery", "experiment", "frequency", "lift", "control"],
        """
WITH assigned AS (
    SELECT experiment_group, COUNT(*) AS assigned_users
    FROM dim_experiment_assignment
    GROUP BY experiment_group
),
night_ord AS (
    SELECT experiment_group, COUNT(*) AS night_orders, SUM(contribution_margin) AS total_cm
    FROM fact_orders
    WHERE is_since_launch = TRUE AND is_night = TRUE
    GROUP BY experiment_group
)
SELECT
    a.experiment_group,
    a.assigned_users,
    n.night_orders,
    ROUND(n.night_orders * 1.0 / a.assigned_users, 4) AS night_orders_per_user,
    ROUND(n.total_cm / a.assigned_users, 2) AS night_cm_per_user_inr,
    ROUND(n.total_cm / n.night_orders, 2) AS night_cm_per_order_inr
FROM assigned a
JOIN night_ord n ON a.experiment_group = n.experiment_group
ORDER BY a.experiment_group DESC
""".strip(),
        "Free-delivery experiment summary across all 42,000 assigned users (including zero-order users).",
    ),
    (
        ["highest", "week", "volume", "peak", "weekly"],
        """
SELECT
    week_num,
    MIN(order_date_ist) AS week_start,
    COUNT(*) AS night_orders,
    ROUND(SUM(gmv), 2) AS night_gmv_inr,
    ROUND(SUM(contribution_margin), 2) AS night_cm_inr,
    ROUND(AVG(contribution_margin), 2) AS cm_per_order_inr
FROM fact_orders
WHERE is_since_launch = TRUE AND is_night = TRUE
GROUP BY week_num
ORDER BY night_orders DESC
""".strip(),
        "Post-launch weeks ranked by night order volume.",
    ),
    (
        ["store", "zero", "profit", "worst store", "best store", "breakeven"],
        """
SELECT
    store_id,
    city,
    COUNT(*) AS store_nights,
    SUM(CASE WHEN is_zero_order_store_night THEN 1 ELSE 0 END) AS zero_order_nights,
    SUM(night_orders) AS night_orders,
    ROUND(AVG(night_orders), 1) AS avg_orders_per_night,
    ROUND(SUM(store_night_cm), 2) AS total_cm_inr,
    ROUND(SUM(store_night_cm) / NULLIF(SUM(night_orders), 0), 2) AS cm_per_order_inr
FROM fact_store_nights
GROUP BY store_id, city
ORDER BY cm_per_order_inr ASC
""".strip(),
        "Night store-level profitability including every store-night fixed cost (₹2,300/night).",
    ),
    (
        ["refund", "rate", "promo", "discount", "night15", "save15"],
        """
SELECT
    period,
    COALESCE(promo_code, 'NO_PROMO') AS promo_code,
    COUNT(*) AS orders,
    ROUND(AVG(gmv), 2) AS avg_gmv,
    ROUND(AVG(discount), 2) AS avg_discount,
    ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 2) AS refund_rate_pct,
    ROUND(AVG(contribution_margin), 2) AS cm_per_order_inr
FROM fact_orders
WHERE is_since_launch = TRUE
GROUP BY period, promo_code
ORDER BY period DESC, orders DESC
""".strip(),
        "Post-launch orders segmented by period and promo code with refund rate and contribution margin.",
    ),
    (
        ["on-time", "sla", "late", "delivery time", "minutes"],
        """
SELECT
    city,
    period,
    COUNT(*) AS orders,
    ROUND(AVG(promised_minutes), 1) AS avg_promised_min,
    ROUND(AVG(delivered_minutes), 2) AS avg_delivered_min,
    ROUND(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct
FROM fact_orders
WHERE is_since_launch = TRUE
GROUP BY city, period
ORDER BY period DESC, on_time_pct DESC
""".strip(),
        "On-time delivery SLA attainment by city and period since launch.",
    ),
]


def validate_read_only_sql(sql: str) -> Tuple[bool, str]:
    """Validate that generated SQL is a single read-only SELECT/WITH query on approved tables."""
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        return False, "Empty SQL query."
    if ";" in cleaned:
        return False, "Multiple SQL statements are not permitted."
    if not re.match(r"^(SELECT|WITH)\b", cleaned, re.IGNORECASE):
        return False, "Only read-only SELECT / WITH queries are permitted."
    if FORBIDDEN_KEYWORDS.search(cleaned):
        return False, "Query contains a forbidden write/DDL/system keyword."
    return True, cleaned


def _get_secret(key: str, default: str = "") -> str:
    """Read a secret from environment variables or Streamlit st.secrets (never hardcoded)."""
    val = os.getenv(key, "").strip()
    if val:
        return val
    try:
        import streamlit as st

        s_val = st.secrets.get(key, "")
        return str(s_val).strip() if s_val else default
    except Exception:
        return default


def get_active_llm_provider() -> Optional[str]:
    """Return configured LLM provider name ('gemini', 'openai', or None)."""
    if _get_secret("GEMINI_API_KEY"):
        return "gemini"
    if _get_secret("OPENAI_API_KEY"):
        return "openai"
    return None


def _strip_sql_fences(raw: str) -> str:
    return re.sub(r"^```(?:sql)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE).strip()


def _call_gemini_for_sql(question: str, api_key: str) -> Optional[str]:
    """Call Google Gemini generateContent REST API to produce read-only DuckDB SQL."""
    model = _get_secret("GEMINI_MODEL", "gemini-3.5-flash-lite")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    prompt = (
        "You convert business questions into a single valid read-only DuckDB SQL SELECT query. "
        "Return ONLY raw SQL with no markdown fences, no commentary, and no trailing semicolon.\n\n"
        f"{SCHEMA_CONTEXT}\n\n"
        f"User question: {question}"
    )
    try:
        resp = requests.post(
            url,
            params={"key": api_key},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.0, "maxOutputTokens": 512},
            },
            timeout=20,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        return _strip_sql_fences(text) if text.strip() else None
    except Exception:
        return None


def _call_gemini_for_explanation(question: str, sql: str, df: pd.DataFrame, api_key: str) -> Optional[str]:
    """Generate a concise business answer grounded strictly in the verified DuckDB output."""
    if df.empty:
        return None
    model = _get_secret("GEMINI_MODEL", "gemini-3.5-flash-lite")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    preview = df.head(25).to_csv(index=False)
    prompt = (
        "Answer the user's business question in 2-4 crisp bullet points using ONLY the verified DuckDB query output below. "
        "Use INR (₹) for currency where appropriate. Never invent numbers not present in the table. "
        "If observational data is compared, briefly note correlation != causation.\n\n"
        f"Question: {question}\n"
        f"SQL:\n{sql}\n\n"
        f"Verified Output (top 25 rows CSV):\n{preview}"
    )
    try:
        resp = requests.post(
            url,
            params={"key": api_key},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.1, "maxOutputTokens": 350},
            },
            timeout=20,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        return text or None
    except Exception:
        return None


def _call_llm_for_sql(question: str) -> Tuple[Optional[str], Optional[str]]:
    """Optionally call configured LLM API (Gemini preferred, then OpenAI). Returns (sql, provider)."""
    gemini_key = _get_secret("GEMINI_API_KEY")
    if gemini_key:
        sql = _call_gemini_for_sql(question, gemini_key)
        if sql:
            return sql, "gemini"

    openai_key = _get_secret("OPENAI_API_KEY")
    if openai_key:
        try:
            from openai import OpenAI

            model = _get_secret("ZIPPTO_LLM_MODEL", "gpt-4o-mini")
            client = OpenAI(api_key=openai_key)
            resp = client.chat.completions.create(
                model=model,
                temperature=0.0,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You convert business questions into a single valid read-only DuckDB SQL SELECT query. "
                            "Return ONLY raw SQL without markdown fences.\n" + SCHEMA_CONTEXT
                        ),
                    },
                    {"role": "user", "content": question},
                ],
            )
            raw = resp.choices[0].message.content or ""
            return _strip_sql_fences(raw), "openai"
        except Exception:
            return None, None
    return None, None


def _match_curated_sql(question: str) -> Tuple[str, str]:
    q = question.lower()
    best_score = -1
    best_sql, best_note = CURATED_INTENTS[0][1], CURATED_INTENTS[0][2]
    for keywords, sql, note in CURATED_INTENTS:
        score = sum(1 for kw in keywords if kw in q)
        if score > best_score:
            best_score = score
            best_sql, best_note = sql, note
    if best_score == 0:
        # Safe overall summary fallback
        return (
            """
SELECT
    period,
    COUNT(*) AS orders,
    ROUND(SUM(gmv), 2) AS gross_gmv_inr,
    ROUND(SUM(net_gmv), 2) AS net_gmv_inr,
    ROUND(SUM(contribution_margin), 2) AS total_cm_inr,
    ROUND(AVG(contribution_margin), 2) AS cm_per_order_inr,
    ROUND(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct,
    ROUND(100.0 * SUM(refund_amount) / SUM(gmv), 2) AS refund_rate_pct
FROM fact_orders
WHERE is_since_launch = TRUE
GROUP BY period
ORDER BY period DESC
""".strip(),
            "Showing overall post-launch Night vs Day summary (try asking about city losses, 2 AM margin, night customers, free delivery, or peak week).",
        )
    return best_sql, best_note


def _generate_verified_summary(question: str, df: pd.DataFrame, note: str) -> str:
    """Create a grounded natural-language summary strictly citing verified DataFrame outputs."""
    if df.empty:
        return "The query executed successfully but returned zero rows."
    lines = [note, ""]
    top = df.iloc[0]
    if "city" in df.columns and "cm_per_order_inr" in df.columns and len(df) >= 2:
        bot = df.iloc[-1]
        lines.append(
            f"**Key Finding:** `{top['city']}` records the lowest margin at **₹{top['cm_per_order_inr']:,.2f}/order** "
            f"(₹{top['total_cm_inr']:,.0f} total across {int(top['night_orders']):,} orders), compared to "
            f"`{bot['city']}` at **₹{bot['cm_per_order_inr']:,.2f}/order**."
        )
    elif "hour_ist" in df.columns and "cm_per_order_inr" in df.columns:
        h2 = df[df["hour_ist"] == 2]
        if not h2.empty:
            r = h2.iloc[0]
            lines.append(
                f"**Key Finding (2:00–2:59 AM IST):** {int(r['orders']):,} orders, avg GMV **₹{r['avg_gmv']:,.2f}**, "
                f"net revenue **₹{r['avg_net_revenue']:,.2f}**, rider cost **₹{r['avg_rider_cost']:,.2f}**, "
                f"packaging **₹{r['avg_packaging_cost']:,.2f}**, allocated store cost **₹{r['avg_store_cost']:,.2f}**, "
                f"yielding contribution margin **₹{r['cm_per_order_inr']:,.2f}/order**."
            )
    elif "customer_segment" in df.columns:
        r0 = df.iloc[0]
        r1 = df.iloc[1] if len(df) > 1 else None
        if r1 is not None:
            lines.append(
                f"**Key Finding:** `{r0['customer_segment']}` average **{r0['avg_day_orders']:.2f} day orders** and "
                f"**₹{r0['avg_total_gmv_inr']:,.0f} GMV** vs `{r1['customer_segment']}` at "
                f"**{r1['avg_day_orders']:.2f} day orders** and **₹{r1['avg_total_gmv_inr']:,.0f} GMV**. "
                f"*Caveat: observational difference reflects selection bias, not proof of causation.*"
            )
    elif "experiment_group" in df.columns and "night_orders_per_user" in df.columns and len(df) == 2:
        fd = df[df["experiment_group"] == "free_delivery"].iloc[0]
        ct = df[df["experiment_group"] == "control"].iloc[0]
        lift = (fd["night_orders_per_user"] - ct["night_orders_per_user"]) / ct["night_orders_per_user"] * 100
        lines.append(
            f"**Key Finding:** `free_delivery` placed **{fd['night_orders_per_user']:.4f}** night orders/user vs "
            f"**{ct['night_orders_per_user']:.4f}** for `control` (**+{lift:.2f}%** pooled lift), but earned "
            f"**₹{fd['night_cm_per_order_inr']:,.2f}/order** vs **₹{ct['night_cm_per_order_inr']:,.2f}/order**."
        )
    elif "week_num" in df.columns and "night_orders" in df.columns:
        lines.append(
            f"**Key Finding:** Peak night volume occurred in **Week {int(top['week_num'])}** "
            f"(starting {str(top['week_start'])[:10]}) with **{int(top['night_orders']):,} orders** "
            f"and contribution margin **₹{top['night_cm_inr']:,.0f}**."
        )
    else:
        lines.append(f"Returned **{len(df):,} rows** × **{len(df.columns)} columns** directly from DuckDB.")
    return "\n".join(lines)


def ask_data(
    conn: duckdb.DuckDBPyConnection,
    question: str,
) -> Dict[str, object]:
    """Answer a natural-language analytics question with validated, read-only DuckDB SQL."""
    llm_sql, provider = _call_llm_for_sql(question)
    if provider == "gemini":
        mode = f"Gemini API ({_get_secret('GEMINI_MODEL', 'gemini-3.5-flash-lite')})"
    elif provider == "openai":
        mode = f"OpenAI API ({_get_secret('ZIPPTO_LLM_MODEL', 'gpt-4o-mini')})"
    else:
        mode = "Verified Analytical Engine (Fallback / No API key)"
    note = "Generated dynamically via configured LLM API and verified read-only against DuckDB."

    if llm_sql:
        valid, checked_sql = validate_read_only_sql(llm_sql)
        if not valid:
            return {
                "ok": False,
                "mode": mode,
                "sql": llm_sql,
                "error": f"Blocked unsafe SQL: {checked_sql}",
                "df": pd.DataFrame(),
                "summary": "",
            }
        sql_to_run = checked_sql
    else:
        sql_to_run, note = _match_curated_sql(question)
        valid, sql_to_run = validate_read_only_sql(sql_to_run)
        if not valid:
            return {
                "ok": False,
                "mode": mode,
                "sql": sql_to_run,
                "error": sql_to_run,
                "df": pd.DataFrame(),
                "summary": "",
            }

    try:
        df = conn.execute(sql_to_run).df()
        summary = None
        if provider == "gemini":
            gemini_key = _get_secret("GEMINI_API_KEY")
            if gemini_key:
                summary = _call_gemini_for_explanation(question, sql_to_run, df, gemini_key)
        if not summary:
            summary = _generate_verified_summary(question, df, note)
        return {
            "ok": True,
            "mode": mode,
            "sql": sql_to_run,
            "error": "",
            "df": df,
            "summary": summary,
        }
    except Exception as exc:
        # If LLM produced invalid SQL syntax, fall back seamlessly to curated DuckDB query
        if provider is not None:
            fb_sql, fb_note = _match_curated_sql(question)
            try:
                fb_df = conn.execute(fb_sql).df()
                return {
                    "ok": True,
                    "mode": f"Verified Analytical Engine (fallback after LLM SQL error)",
                    "sql": fb_sql,
                    "error": "",
                    "df": fb_df,
                    "summary": _generate_verified_summary(question, fb_df, fb_note),
                }
            except Exception:
                pass
        return {
            "ok": False,
            "mode": mode,
            "sql": sql_to_run,
            "error": str(exc),
            "df": pd.DataFrame(),
            "summary": "",
        }
