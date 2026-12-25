# 🦉 Zippto Night Owl — Executive Analytics Platform

End-to-end interactive analytics application for the **India AI Open Round 2** challenge. Built with **Python, Streamlit, DuckDB, Plotly, SciPy, Statsmodels, Scikit-learn, and ReportLab**.

Answers the CFO's core question: **Should Zippto continue midnight-to-4 AM grocery delivery across four cities, and does waiving the ₹25 night delivery fee create sustainable business value?**

---

## Executive Verdict

**SELECTIVE CONTINUE — END BLANKET FREE DELIVERY IMMEDIATELY.**
- **Overall night unit economics:** **−₹21.52/order** (−₹6.32L total over 8 post-launch weeks) vs **+₹97.17/order** daytime.
- **Key city nuance:** In the ₹25-fee control arm, **Bengaluru (+₹7.03/user)** and **Mumbai (+₹2.80/user)** are *already margin-positive*. Losses concentrate in **Hyderabad (−₹52.14/order)** and **Gurugram (−₹50.68/order)** due to low store-night density (~22–23 orders/store-night vs ~47 breakeven).
- **Free-delivery novelty collapse:** Pooled lift (+14.85%) hides rapid decay from **+36.57% (Week 9)** to **−0.03% (Week 16)** (OLS slope −4.26 pp/wk, *p* = 0.0022, *R²* = 0.81), costing **₹3.94L** in foregone fees and **−₹19.17 CM/assigned user**.
- **No daytime retention halo:** Night-active customers placed **3.44** day orders post-launch (pre: 3.45) vs **3.97** for day-only customers.

---

## Project Structure

```
zypto project/
├── app.py                        # Streamlit entry point (dark BI theme, filters, 10-page router)
├── config.py                     # Centralised configuration & canonical city mapping
├── requirements.txt              # Pinned Python dependencies
├── .streamlit/config.toml        # Dark navy/charcoal executive theme
├── Data _set/                    # Original untouched source dataset
├── data/zippto.duckdb            # Idempotent DuckDB warehouse (auto-created on startup)
├── sql/business_questions.sql    # All 12 executable DuckDB SQL queries (M3)
├── src/
│   ├── database.py               # Idempotent ingestion & schema builder
│   ├── cleaning.py               # M1 data-quality audit & reconciliation
│   ├── financials.py             # M2 contribution margin engine (incl. 0-order store-nights)
│   ├── business_questions.py     # M3 SQL runner & CSV exporter
│   ├── experiment.py             # M4 A/B test, SRM, user bootstrap CIs & novelty decay
│   ├── analytics.py              # Weekly trends, cohorts & Bonus A daytime behaviour
│   ├── forecast.py               # Bonus B 4-week Holt-Winters night demand forecast
│   ├── assistant.py              # Bonus C safe read-only NL-to-SQL assistant
│   ├── charts.py                 # Reusable dark-theme Plotly chart builders
│   └── reports.py                # M6 ReportLab PDF generator (CFO Memo & Full Report)
├── views/                        # 10 modular Streamlit pages
├── reports/                      # Generated CSV audits, MD reports & PDFs
└── tests/test_zippto.py          # Automated pytest reconciliation suite
```

---

## Quick Start (Local)

```bash
pip install -r requirements.txt
streamlit run app.py
```

On first launch, `app.py` automatically initialises `data/zippto.duckdb` idempotently from `Data _set/`.

To regenerate the M1/M3/M6 deliverable files directly via CLI:
```bash
python -c "from src.database import initialize_database, get_connection; from src.cleaning import generate_data_quality_audit; from src.business_questions import run_all_business_questions; from src.reports import generate_cfo_memo_pdf, generate_final_report_pdf; db=initialize_database(); c=get_connection(db, read_only=True); generate_data_quality_audit(c); run_all_business_questions(c); generate_cfo_memo_pdf(c); generate_final_report_pdf(c); c.close()"
```

Run automated tests:
```bash
pytest -v
```

### Optional LLM Key for AI Data Assistant
The AI Data Assistant works out-of-the-box with **no API key** using a deterministic verified SQL engine. To enable free-form LLM-to-SQL generation, set:
```bash
export OPENAI_API_KEY="sk-..."   # or add to Streamlit Cloud Secrets
```

---

## Deploying to Streamlit Community Cloud

1. Push this repository to a **public GitHub** repository (ensure `.env` and `secrets.toml` are excluded via `.gitignore`; `Data _set/` should only be included if permitted by challenge rules).
2. Visit [share.streamlit.io](https://share.streamlit.io) → **New app**.
3. Select the repository, branch (`main`), and main file path `app.py`.
4. (Optional) Add `OPENAI_API_KEY` under **Settings → Secrets**.
5. Click **Deploy**. DuckDB initialises automatically on first load.
