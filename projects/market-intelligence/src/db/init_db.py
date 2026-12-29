#!/usr/bin/env python3
"""Idempotent initializer, forward-only migration runner (v001 -> v002), and health check."""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
DB_PATH = ROOT_DIR / "data" / "curated" / "agency_intel.db"

V002_TABLES_SQL = """
-- Platform-level Algorithmic KPIs (FB / IG / TikTok / YouTube)
CREATE TABLE IF NOT EXISTS platform_metrics_history (
    platform_metric_id               INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id                          TEXT NOT NULL REFERENCES leads(lead_id) ON DELETE CASCADE,
    snapshot_id                      TEXT NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    platform                         TEXT NOT NULL CHECK (platform IN ('facebook', 'instagram', 'tiktok', 'youtube')),
    followers_count                  INTEGER,
    days_since_last_post             INTEGER,
    posts_last_30d                   INTEGER,
    reels_last_30d                   INTEGER,
    avg_views_last_30d               REAL,
    views_to_followers_ratio         REAL,
    engagement_rate_30d              REAL,
    reel_vs_static_reach_multiplier  REAL,
    avg_video_duration_sec           REAL,
    confidence_flag                  TEXT NOT NULL DEFAULT 'unverified' CHECK (confidence_flag IN ('verified', 'proxy', 'unverified')),
    recorded_at                      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_plat_metrics_lead_plat ON platform_metrics_history (lead_id, platform, recorded_at DESC);

-- Mathematical Stage-A Triage Runs (Reproducible Candidate Selection)
CREATE TABLE IF NOT EXISTS candidate_triage_scores (
    triage_run_id                TEXT NOT NULL,
    lead_id                      TEXT NOT NULL REFERENCES leads(lead_id) ON DELETE CASCADE,
    algorithm_version            TEXT NOT NULL DEFAULT 'v1.0.0',
    expected_value               REAL NOT NULL,
    info_value_bonus             REAL NOT NULL,
    triage_score                 REAL NOT NULL,
    vertical_rank                INTEGER NOT NULL,
    selected_for_deep_collection INTEGER NOT NULL DEFAULT 0 CHECK (selected_for_deep_collection IN (0, 1)),
    feature_breakdown_json       TEXT NOT NULL CHECK (json_valid(feature_breakdown_json)),
    computed_at                  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (triage_run_id, lead_id)
);
CREATE INDEX IF NOT EXISTS idx_triage_run_score ON candidate_triage_scores (triage_run_id, triage_score DESC);

CREATE VIEW IF NOT EXISTS v_triage_shortlist AS
WITH latest_run AS (
    SELECT triage_run_id FROM candidate_triage_scores ORDER BY computed_at DESC LIMIT 1
)
SELECT
    cts.triage_run_id,
    cts.lead_id,
    l.business_name,
    l.vertical,
    l.city_area,
    l.website_url,
    l.facebook_url,
    l.instagram_url,
    l.tiktok_url,
    cts.triage_score,
    cts.expected_value,
    cts.info_value_bonus,
    cts.vertical_rank,
    cts.selected_for_deep_collection
FROM candidate_triage_scores cts
JOIN latest_run lr ON cts.triage_run_id = lr.triage_run_id
JOIN leads l ON cts.lead_id = l.lead_id
ORDER BY cts.selected_for_deep_collection DESC, cts.triage_score DESC;
"""

V002_ALTER_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "lead_metrics_history": [
        ("ad_video_share_pct", "REAL"),
        ("google_ads_active_count", "INTEGER"),
        ("service_price_min_egp", "REAL"),
        ("service_price_max_egp", "REAL"),
        ("review_velocity_30d", "REAL"),
        ("pixel_types_json", "TEXT"),
        ("website_response_ms", "INTEGER"),
        ("has_mobile_viewport", "INTEGER"),
        ("platform_presence_score", "INTEGER"),
        ("reach_gap_vs_top_competitor_pct", "REAL"),
    ],
    "media_assets": [
        ("video_pacing_cuts_per_min", "REAL"),
        ("audio_lufs", "REAL"),
        ("hook_3sec_score", "INTEGER"),
        ("audio_quality_score", "INTEGER"),
        ("has_synced_arabic_captions", "INTEGER"),
        ("views_count", "INTEGER"),
        ("likes_count", "INTEGER"),
        ("comments_count", "INTEGER"),
        ("published_at", "TEXT"),
    ],
}


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table});").fetchall()}
    return column in cols


def apply_v002_migration(conn: sqlite3.Connection) -> None:
    conn.executescript(V002_TABLES_SQL)
    for table, col_defs in V002_ALTER_COLUMNS.items():
        for col_name, col_type in col_defs:
            if not _column_exists(conn, table, col_name):
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type};")
    conn.execute(
        """
        INSERT OR IGNORE INTO schema_migrations (version, description)
        VALUES ('v002_analytics_and_platforms', 'Added platform_metrics_history, candidate_triage_scores, v_triage_shortlist, and expanded KPI/media columns.');
        """
    )
    conn.commit()


V003_TABLES_SQL = """
-- Phase 2 Deep Two-AI Diagnosis Reports (Agent 1 Forensic Checklist + Agent 2 Marketing Director Plan)
CREATE TABLE IF NOT EXISTS deep_diagnosis_reports (
    report_id                TEXT PRIMARY KEY,
    lead_id                  TEXT NOT NULL REFERENCES leads(lead_id) ON DELETE CASCADE,
    ideal_readiness_score    REAL NOT NULL CHECK (ideal_readiness_score BETWEEN 0 AND 100),
    critical_gaps_count      INTEGER NOT NULL DEFAULT 0,
    moderate_gaps_count      INTEGER NOT NULL DEFAULT 0,
    passed_checks_count      INTEGER NOT NULL DEFAULT 0,
    unknown_checks_count     INTEGER NOT NULL DEFAULT 0,
    visual_evidence_count    INTEGER NOT NULL DEFAULT 0,
    forensic_model           TEXT NOT NULL,
    director_model           TEXT NOT NULL,
    recommended_package_tier TEXT NOT NULL,
    monthly_deliverables_summary TEXT NOT NULL,
    persuasion_promise_ar    TEXT NOT NULL,
    forensic_json            TEXT NOT NULL CHECK (json_valid(forensic_json)),
    director_plan_json       TEXT NOT NULL CHECK (json_valid(director_plan_json)),
    created_at               TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_deep_diag_lead_time ON deep_diagnosis_reports (lead_id, created_at DESC);

CREATE VIEW IF NOT EXISTS v_diagnosed_profiles AS
WITH latest_diag AS (
    SELECT d.*, ROW_NUMBER() OVER (PARTITION BY d.lead_id ORDER BY d.created_at DESC) AS rn
    FROM deep_diagnosis_reports d
)
SELECT
    l.lead_id,
    l.business_name,
    l.vertical,
    l.city_area,
    l.phone,
    l.website_url,
    l.facebook_url,
    l.instagram_url,
    l.tiktok_url,
    l.youtube_url,
    ld.report_id,
    ld.ideal_readiness_score,
    ld.critical_gaps_count,
    ld.moderate_gaps_count,
    ld.passed_checks_count,
    ld.unknown_checks_count,
    ld.visual_evidence_count,
    ld.recommended_package_tier,
    ld.monthly_deliverables_summary,
    ld.persuasion_promise_ar,
    ld.created_at AS diagnosed_at
FROM leads l
JOIN latest_diag ld ON l.lead_id = ld.lead_id AND ld.rn = 1
ORDER BY ld.critical_gaps_count DESC, ld.ideal_readiness_score ASC;
"""


def apply_v003_migration(conn: sqlite3.Connection) -> None:
    conn.executescript(V003_TABLES_SQL)
    conn.execute(
        """
        INSERT OR IGNORE INTO schema_migrations (version, description)
        VALUES ('v003_phase2_deep_diagnosis', 'Added deep_diagnosis_reports table and v_diagnosed_profiles view for Two-AI A-to-Z forensic + marketing director plans.');
        """
    )
    conn.commit()


def init_db(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    apply_v002_migration(conn)
    apply_v003_migration(conn)
    conn.commit()
    return conn


def print_status(conn: sqlite3.Connection, db_path: Path) -> None:
    tables = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
        ).fetchall()
    ]
    views = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='view' ORDER BY name;"
        ).fetchall()
    ]
    migrations = conn.execute(
        "SELECT version, applied_at FROM schema_migrations ORDER BY version;"
    ).fetchall()
    gap_count = conn.execute("SELECT COUNT(*) FROM gap_catalog;").fetchone()[0]
    lead_count = conn.execute("SELECT COUNT(*) FROM leads;").fetchone()[0]

    print(f"Database ready: {db_path}")
    print(f"Tables ({len(tables)}): {', '.join(tables)}")
    print(f"Views  ({len(views)}): {', '.join(views)}")
    print(f"Migrations: {migrations}")
    print(f"Seeded gap_catalog entries: {gap_count} | Current leads: {lead_count}")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DB_PATH
    connection = init_db(target)
    try:
        print_status(connection, target)
    finally:
        connection.close()
