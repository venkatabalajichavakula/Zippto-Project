"""Zippto Night Owl — Enterprise Streamlit Analytics Application."""
from __future__ import annotations

import logging
from pathlib import Path

import duckdb
import streamlit as st

from config import CANONICAL_CITIES, DB_PATH, HOUR_BANDS, THEME
from src.database import initialize_database
from src.financials import FilterState
from views import (
    ai_assistant,
    business_questions,
    cfo_insights,
    city_intelligence,
    customer_behaviour,
    data_quality,
    executive_overview,
    experiment_lab,
    night_vs_day,
    unit_economics,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

st.set_page_config(
    page_title="Zippto Night Owl | Executive Analytics",
    page_icon="🦉",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Enterprise dark executive CSS styling
st.markdown(
    f"""
    <style>
        .stApp {{
            background-color: {THEME['bg_primary']};
            color: {THEME['text_primary']};
        }}
        section[data-testid="stSidebar"] {{
            background-color: #0E172A;
            border-right: 1px solid {THEME['border']};
        }}
        .stTabs [data-baseweb="tab-list"] {{
            gap: 8px;
        }}
        .stTabs [data-baseweb="tab"] {{
            background-color: {THEME['bg_secondary']};
            border: 1px solid {THEME['border']};
            border-radius: 8px 8px 0 0;
            padding: 8px 16px;
            color: {THEME['text_secondary']};
        }}
        .stTabs [aria-selected="true"] {{
            background-color: {THEME['bg_card']};
            color: {THEME['emerald']};
            border-bottom: 2px solid {THEME['emerald']};
        }}
        div[data-testid="stDataFrame"] {{
            border: 1px solid {THEME['border']};
            border-radius: 8px;
        }}
        .block-container {{
            padding-top: 1.4rem;
            padding-bottom: 2.5rem;
        }}
        div[data-testid="stDownloadButton"] button {{
            background-color: {THEME['bg_card']};
            border: 1px solid {THEME['border']};
            color: {THEME['text_primary']};
            border-radius: 8px;
        }}
        div[data-testid="stDownloadButton"] button:hover {{
            border-color: {THEME['emerald']};
            color: {THEME['emerald']};
        }}
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource(show_spinner="Initialising Zippto Night Owl DuckDB analytical warehouse...")
def get_ready_db_path() -> str:
    """Idempotently initialise DuckDB once per Streamlit server lifecycle."""
    path: Path = initialize_database(DB_PATH, force_rebuild=False)
    return str(path)


NAV_PAGES = [
    "Executive Overview",
    "Night vs Day Analytics",
    "Unit Economics",
    "City Intelligence",
    "Customer Behaviour",
    "Experiment Lab",
    "Data Quality",
    "Business Questions",
    "CFO Insights",
    "AI Data Assistant",
]

NAV_ICONS = {
    "Executive Overview": "📊",
    "Night vs Day Analytics": "🌙",
    "Unit Economics": "💰",
    "City Intelligence": "🏙️",
    "Customer Behaviour": "👥",
    "Experiment Lab": "🧪",
    "Data Quality": "🛡️",
    "Business Questions": "SQL",
    "CFO Insights": "📑",
    "AI Data Assistant": "🤖",
}


def build_sidebar_filters() -> tuple[str, FilterState]:
    """Render sidebar brand header, navigation, and global interactive filters."""
    with st.sidebar:
        st.markdown(
            f"""
            <div style="padding:4px 0 12px 0;border-bottom:1px solid {THEME['border']};margin-bottom:12px;">
                <div style="font-size:1.35rem;font-weight:800;color:{THEME['text_primary']};letter-spacing:-0.02em;">
                    🦉 ZIPPTO <span style="color:{THEME['emerald']};">NIGHT OWL</span>
                </div>
                <div style="font-size:0.74rem;color:{THEME['text_secondary']};margin-top:2px;">
                    Executive BI · India AI Open Round 2
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        page = st.radio(
            "Navigation",
            NAV_PAGES,
            format_func=lambda p: f"{'📋' if NAV_ICONS[p]=='SQL' else NAV_ICONS[p]}  {p}",
            label_visibility="collapsed",
        )

        st.markdown("---")
        st.markdown(
            f"<div style='font-size:0.75rem;text-transform:uppercase;letter-spacing:0.06em;"
            f"color:{THEME['text_secondary']};font-weight:700;margin-bottom:8px;'>Global Filters</div>",
            unsafe_allow_html=True,
        )

        scope_label = st.selectbox(
            "Analysis Window",
            ["Since Launch (Wks 9–16)", "All 16 Weeks (Wks 1–16)"],
            index=0,
        )
        since_launch_only = scope_label.startswith("Since Launch")

        selected_cities = st.multiselect(
            "City",
            options=list(CANONICAL_CITIES),
            default=[],
            placeholder="All 4 cities",
        )

        min_wk = 9 if since_launch_only else 1
        wk_range = st.slider("Week Range", min_value=min_wk, max_value=16, value=(min_wk, 16))
        weeks = tuple(range(wk_range[0], wk_range[1] + 1))

        selected_bands = st.multiselect(
            "Hour Band (IST)",
            options=list(HOUR_BANDS.keys()),
            default=[],
            placeholder="All operating hours",
        )
        hours: list[int] = []
        for b in selected_bands:
            start_h, end_h = HOUR_BANDS[b]
            hours.extend(range(start_h, end_h + 1))

        selected_periods = st.multiselect(
            "Night / Day",
            options=["Night", "Day"],
            default=[],
            placeholder="Both Night & Day",
        )

        selected_groups = st.multiselect(
            "Experiment Group",
            options=["free_delivery", "control"],
            default=[],
            placeholder="Both groups",
        )

        st.markdown("---")
        st.caption(
            "Timezone: **Asia/Kolkata (IST)**  \n"
            "Night: **00:00–03:59 IST**  \n"
            "Launch: **28 Sep 2026**  \n"
            "Engine: **DuckDB (Read-Only)**"
        )

    filters = FilterState(
        cities=tuple(selected_cities),
        weeks=weeks,
        hours=tuple(sorted(set(hours))),
        periods=tuple(selected_periods),
        experiment_groups=tuple(selected_groups),
        since_launch_only=since_launch_only,
    )
    return page, filters


def main() -> None:
    db_path = get_ready_db_path()
    page, filters = build_sidebar_filters()

    with duckdb.connect(db_path, read_only=True) as conn:
        if page == "Executive Overview":
            executive_overview.render(conn, filters)
        elif page == "Night vs Day Analytics":
            night_vs_day.render(conn, filters)
        elif page == "Unit Economics":
            unit_economics.render(conn, filters)
        elif page == "City Intelligence":
            city_intelligence.render(conn, filters)
        elif page == "Customer Behaviour":
            customer_behaviour.render(conn, filters)
        elif page == "Experiment Lab":
            experiment_lab.render(conn, filters, db_path)
        elif page == "Data Quality":
            data_quality.render(conn)
        elif page == "Business Questions":
            business_questions.render(conn)
        elif page == "CFO Insights":
            cfo_insights.render(conn, filters, db_path)
        elif page == "AI Data Assistant":
            ai_assistant.render(conn)


if __name__ == "__main__":
    main()
