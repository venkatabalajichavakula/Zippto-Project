"""Page 8: All 12 Official Business Questions (M3)."""
from __future__ import annotations

import duckdb
import streamlit as st

from src.business_questions import run_all_business_questions
from views.ui import render_page_header


def render(conn: duckdb.DuckDBPyConnection) -> None:
    render_page_header(
        "The 12 Business Questions",
        "Every official India AI Open Round 2 question answered dynamically via executable DuckDB SQL from sql/business_questions.sql.",
        badge="M3 · EXECUTABLE SQL ANSWERS",
    )

    summary_df, detail_dfs = run_all_business_questions(conn, export_csv=False)

    st.subheader("Executive Answer Summary Table")
    st.dataframe(
        summary_df[["question_id", "question", "answer", "interpretation"]],
        use_container_width=True,
        hide_index=True,
    )

    st.download_button(
        "⬇ Download Answer Table (CSV)",
        summary_df.to_csv(index=False).encode("utf-8"),
        file_name="answer_table.csv",
        mime="text/csv",
    )

    st.markdown("---")
    st.subheader("Expandable SQL Queries, Denominators & Live Results")

    for _, row in summary_df.iterrows():
        qid = row["question_id"]
        with st.expander(f"**{qid}.** {row['question']}  →  **{row['answer']}**", expanded=(qid in {"Q6", "Q7", "Q12"})):
            st.markdown(f"**Answer:** {row['answer']}")
            st.markdown(f"**Population & Denominator:** {row['population_and_denominator']}")
            st.markdown(f"**Interpretation:** {row['interpretation']}")
            st.markdown("**Executable DuckDB SQL (`sql/business_questions.sql`):**")
            st.code(row["sql_query"], language="sql")
            st.markdown("**Live Query Output:**")
            st.dataframe(detail_dfs[qid], use_container_width=True, hide_index=True)
