"""Centralised configuration for Zippto Night Owl Analytics."""
from __future__ import annotations

from pathlib import Path
from typing import Dict

# Project paths
PROJECT_ROOT: Path = Path(__file__).resolve().parent
RAW_DATA_DIR: Path = PROJECT_ROOT / "Data _set"
DB_DIR: Path = PROJECT_ROOT / "data"
DB_PATH: Path = DB_DIR / "zippto.duckdb"
SQL_DIR: Path = PROJECT_ROOT / "sql"
REPORTS_DIR: Path = PROJECT_ROOT / "reports"
BUSINESS_SQL_PATH: Path = SQL_DIR / "business_questions.sql"
ANSWER_TABLE_PATH: Path = REPORTS_DIR / "answer_table.csv"
DQ_AUDIT_PATH: Path = REPORTS_DIR / "data_quality_audit.csv"
CFO_MEMO_PATH: Path = REPORTS_DIR / "cfo_memo.pdf"
FINAL_REPORT_PATH: Path = REPORTS_DIR / "final_analysis_report.pdf"
PROFILING_REPORT_PATH: Path = REPORTS_DIR / "data_profiling_report.md"

# Official challenge definitions (from Data _set/questions.md)
DATASET_START_DATE: str = "2026-08-03"
LAUNCH_TIMESTAMP_IST: str = "2026-09-28 00:00:00"
DATASET_END_DATE: str = "2026-11-22"
NIGHT_HOUR_START: int = 0
NIGHT_HOUR_END_EXCLUSIVE: int = 4  # 00:00 <= hour < 04:00 IST
TIMEZONE_IST: str = "Asia/Kolkata"

# Canonical city names and alias normalisation map (lowercased, stripped keys)
CANONICAL_CITIES = ("Bengaluru", "Mumbai", "Gurugram", "Hyderabad")
CITY_ALIAS_MAP: Dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "mum": "Mumbai",
    "gurugram": "Gurugram",
    "gurgaon": "Gurugram",
    "ggn": "Gurugram",
    "hyderabad": "Hyderabad",
    "hyd": "Hyderabad",
}

# Enterprise dark executive theme palette
THEME = {
    "bg_primary": "#0A1120",
    "bg_secondary": "#111B2E",
    "bg_card": "#152238",
    "border": "#243554",
    "text_primary": "#F8FAFC",
    "text_secondary": "#94A3B8",
    "emerald": "#10B981",
    "red": "#EF4444",
    "amber": "#F59E0B",
    "blue": "#3B82F6",
    "cyan": "#06B6D4",
    "violet": "#8B5CF6",
}

# Hour bands for interactive filtering
HOUR_BANDS = {
    "Night (00:00–03:59)": (0, 3),
    "Early Morning (06:00–08:59)": (6, 8),
    "Morning (09:00–11:59)": (9, 11),
    "Afternoon (12:00–16:59)": (12, 16),
    "Evening Peak (17:00–21:59)": (17, 21),
    "Late Evening (22:00–23:59)": (22, 23),
}


def ensure_directories() -> None:
    """Create required runtime output directories if missing."""
    for path in (DB_DIR, SQL_DIR, REPORTS_DIR):
        path.mkdir(parents=True, exist_ok=True)
