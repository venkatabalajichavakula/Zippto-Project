"""Page 10: AI Data Assistant — Bonus C (Safe Read-Only NL-to-SQL)."""
from __future__ import annotations

import os

import duckdb
import streamlit as st

from src.assistant import ask_data, get_active_llm_provider
from views.ui import render_callout, render_page_header

EXAMPLE_QUESTIONS = [
    "Which city loses the most money at night?",
    "What is the contribution margin at 2 AM?",
    "Are night customers more valuable?",
    "Did free delivery improve order frequency?",
    "Which week had the highest night order volume?",
    "Which stores lose the most money per order?",
    "What is the refund rate by promo code?",
]


def render(conn: duckdb.DuckDBPyConnection) -> None:
    render_page_header(
        "AI Data Assistant (Ask the Data)",
        "Natural-language analytics backed by validated, read-only DuckDB SQL — every number verified directly against the database.",
        badge="BONUS C · SAFE NL-TO-SQL",
    )

    provider = get_active_llm_provider()
    if provider == "gemini":
        mode_label = "LLM API Enabled (Google Gemini)"
        tone = "positive"
    elif provider == "openai":
        mode_label = "LLM API Enabled (OpenAI)"
        tone = "positive"
    else:
        mode_label = "Deterministic Verified SQL Engine (Zero API Key Needed)"
        tone = "info"
    render_callout(
        f"Engine Mode: {mode_label}",
        "All queries are strictly validated as single read-only <code>SELECT</code> / <code>WITH</code> statements against approved analytical tables. "
        "Write/DDL operations are blocked automatically. Answers cite live DuckDB outputs only — zero fabricated numbers.",
        tone=tone,
    )

    st.markdown("**Quick-ask sample questions:**")
    cols = st.columns(3)
    selected_prompt = None
    for idx, q in enumerate(EXAMPLE_QUESTIONS):
        with cols[idx % 3]:
            if st.button(q, key=f"aq_{idx}", use_container_width=True):
                selected_prompt = q

    user_q = st.text_input(
        "Ask a question about Zippto Night Owl data:",
        value=selected_prompt or "",
        placeholder="e.g., Which city loses the most money at night?",
    )

    run_clicked = st.button("Ask DuckDB", type="primary")
    query_text = selected_prompt if selected_prompt else (user_q.strip() if run_clicked else "")

    if query_text:
        with st.spinner("Translating question, validating SQL, and querying DuckDB..."):
            res = ask_data(conn, query_text)
        st.session_state["last_ai_q"] = query_text
        st.session_state["last_ai_res"] = res

    if "last_ai_res" in st.session_state:
        res = st.session_state["last_ai_res"]
        st.markdown(f"#### Question: *{st.session_state['last_ai_q']}*")
        st.caption(f"Mode: `{res['mode']}`")
        if res["ok"]:
            st.success(res["summary"])
            st.markdown("**Validated Read-Only SQL:**")
            st.code(res["sql"], language="sql")
            st.markdown("**Verified Query Result:**")
            st.dataframe(res["df"], use_container_width=True, hide_index=True)
            st.download_button(
                "⬇ Download Query Result (CSV)",
                res["df"].to_csv(index=False).encode("utf-8"),
                file_name="zippto_assistant_result.csv",
                mime="text/csv",
            )
        else:
            st.error(f"Query blocked or failed: {res['error']}")
            if res["sql"]:
                st.code(res["sql"], language="sql")
