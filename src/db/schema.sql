-- ============================================================================
-- Agency Intelligence Warehouse — Scalable SQLite Schema (v1.0.0)
-- Designed for Postgres-compatible portability, Time-Series Snapshots,
-- Multimodal Asset Indexing, Gap Arsenal Analytics, and CRM Feedback Loop.
-- ============================================================================

PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

-- 1. Forward-only Schema Migrations Tracker
CREATE TABLE IF NOT EXISTS schema_migrations (
    version      TEXT PRIMARY KEY,
    description  TEXT NOT NULL,
    applied_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- 2. Canonical Leads / Businesses Table (Deduplicated across cities & verticals)
CREATE TABLE IF NOT EXISTS leads (
    lead_id                 TEXT PRIMARY KEY,          -- e.g. BNH-MED-001
    business_name           TEXT NOT NULL,
    normalized_name         TEXT NOT NULL,             -- for fast dedup & search
    vertical                TEXT NOT NULL,             -- medical_clinic, real_estate, etc.
    country                 TEXT NOT NULL DEFAULT 'EG',
    city                    TEXT NOT NULL DEFAULT 'بنها',
    city_area               TEXT,
    google_place_id         TEXT UNIQUE,               -- natural dedup key from Maps/Places
    google_maps_url         TEXT,
    website_url             TEXT,
    facebook_url            TEXT,
    instagram_url           TEXT,
    tiktok_url              TEXT,
    youtube_url             TEXT,
    phone                   TEXT,
    branches_count          INTEGER,
    page_created_year       INTEGER,
    page_name_changes_count INTEGER,
    has_whatsapp_catalog    INTEGER CHECK (has_whatsapp_catalog IN (0, 1)),
    status                  TEXT NOT NULL DEFAULT 'discovered', -- discovered, audited, demo_ready, contacted, pilot_closed, skipped
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_leads_vertical_city ON leads (vertical, city);
CREATE INDEX IF NOT EXISTS idx_leads_status ON leads (status);
CREATE INDEX IF NOT EXISTS idx_leads_normalized_name ON leads (normalized_name);

-- 3. Immutable Collection Snapshots (Reproducibility & Drift Governance)
CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id      TEXT PRIMARY KEY,                 -- e.g. SNAP-20261228-001
    lead_id          TEXT NOT NULL REFERENCES leads(lead_id) ON DELETE CASCADE,
    tier             TEXT NOT NULL CHECK (tier IN ('tier1_auto', 'tier2_ad_library', 'tier3_hitl_capture')),
    source_name      TEXT NOT NULL,                    -- google_maps, website_fetch, meta_ad_library, hitl_fb_ig
    http_status      INTEGER,
    parser_version   TEXT NOT NULL DEFAULT 'v1.0.0',
    raw_path         TEXT,                             -- relative path under data/raw/
    degradation_note TEXT,                             -- logs 429/403/login-wall fallbacks
    collected_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_snapshots_lead_time ON snapshots (lead_id, collected_at DESC);

-- 4. Time-Series Buying Power & Growth Metrics (Never overwrite history!)
CREATE TABLE IF NOT EXISTS lead_metrics_history (
    metric_id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id                         TEXT NOT NULL REFERENCES leads(lead_id) ON DELETE CASCADE,
    snapshot_id                     TEXT NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    google_rating                   REAL,
    google_review_count             INTEGER,
    active_ads_count                INTEGER,
    longest_active_ad_days          INTEGER,
    has_tracking_pixel              INTEGER CHECK (has_tracking_pixel IN (0, 1)),
    active_hiring_signals           INTEGER CHECK (active_hiring_signals IN (0, 1)),
    estimated_ticket_tier           TEXT,
    suspected_management_mode       TEXT,
    unanswered_price_comments_count INTEGER,
    confidence_flag                 TEXT NOT NULL DEFAULT 'unverified' CHECK (confidence_flag IN ('verified', 'proxy', 'unverified')),
    recorded_at                     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_metrics_lead_time ON lead_metrics_history (lead_id, recorded_at DESC);
CREATE INDEX IF NOT EXISTS idx_metrics_ads ON lead_metrics_history (active_ads_count, longest_active_ad_days);

-- 5. Multimodal Media Assets (Banners, Grids, Ad Creatives, Reels/Videos + Transcripts)
CREATE TABLE IF NOT EXISTS media_assets (
    asset_id         TEXT PRIMARY KEY,
    lead_id          TEXT NOT NULL REFERENCES leads(lead_id) ON DELETE CASCADE,
    snapshot_id      TEXT NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    asset_type       TEXT NOT NULL CHECK (asset_type IN ('cover_banner', 'grid_screenshot', 'comments_screenshot', 'ad_creative', 'reel_video', 'website_hero')),
    source_url       TEXT,
    local_path       TEXT NOT NULL,
    duration_sec     REAL,
    aspect_ratio     TEXT,
    transcript_ar    TEXT,                             -- from gemini-transcribe-1
    metadata_json    TEXT,                             -- flexible extra attributes (JSON)
    collected_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_media_lead_type ON media_assets (lead_id, asset_type);

-- 6. Audits & 3-Axis Opportunity Radar (AI + Human-in-the-Loop)
CREATE TABLE IF NOT EXISTS audits (
    audit_id                  TEXT PRIMARY KEY,
    lead_id                   TEXT NOT NULL REFERENCES leads(lead_id) ON DELETE CASCADE,
    snapshot_id               TEXT REFERENCES snapshots(snapshot_id) ON DELETE SET NULL,
    model_used                TEXT NOT NULL,
    prompt_version            TEXT NOT NULL DEFAULT 'v1.0.0',
    human_reviewed            INTEGER NOT NULL DEFAULT 0 CHECK (human_reviewed IN (0, 1)),
    human_reviewer            TEXT,
    gap_score                 REAL NOT NULL CHECK (gap_score BETWEEN 0 AND 10),
    budget_score              REAL NOT NULL CHECK (budget_score BETWEEN 0 AND 10),
    closeability_score        REAL NOT NULL CHECK (closeability_score BETWEEN 0 AND 10),
    priority_tier             TEXT NOT NULL CHECK (priority_tier IN ('A_IMMEDIATE_DEMO', 'B_NURTURE_WATCH', 'C_SKIP_LOW_FIT')),
    recommended_arsenal_track TEXT NOT NULL,
    killer_gap_summary        TEXT NOT NULL,
    spec_demo_concept         TEXT NOT NULL,
    dossier_json              TEXT NOT NULL CHECK (json_valid(dossier_json)), -- Full schema-validated JSON payload
    created_at                TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_audits_priority ON audits (priority_tier, budget_score DESC, gap_score DESC);
CREATE INDEX IF NOT EXISTS idx_audits_lead_time ON audits (lead_id, created_at DESC);

-- 7. Arsenal Gap Catalog (Standardized Recurring Problems -> Reusable Templates/SOPs)
CREATE TABLE IF NOT EXISTS gap_catalog (
    gap_code               TEXT PRIMARY KEY,
    category               TEXT NOT NULL CHECK (category IN ('video', 'audio', 'visual', 'offer_funnel')),
    title_ar               TEXT NOT NULL,
    arsenal_solution_tool  TEXT NOT NULL,              -- Remotion, Cavalry MCP, Affinity MCP, EBU R128 Audio
    template_ref           TEXT                        -- path to reusable template in arsenal/03_templates_mcp/
);

CREATE TABLE IF NOT EXISTS audit_gaps (
    audit_id   TEXT NOT NULL REFERENCES audits(audit_id) ON DELETE CASCADE,
    gap_code   TEXT NOT NULL REFERENCES gap_catalog(gap_code) ON DELETE RESTRICT,
    severity   INTEGER NOT NULL DEFAULT 3 CHECK (severity BETWEEN 1 AND 5),
    PRIMARY KEY (audit_id, gap_code)
);

CREATE INDEX IF NOT EXISTS idx_audit_gaps_code ON audit_gaps (gap_code);

-- 8. Outreach & Conversion Feedback Loop (CRM Lite)
CREATE TABLE IF NOT EXISTS outreach_events (
    event_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id         TEXT NOT NULL REFERENCES leads(lead_id) ON DELETE CASCADE,
    audit_id        TEXT REFERENCES audits(audit_id) ON DELETE SET NULL,
    channel         TEXT NOT NULL CHECK (channel IN ('whatsapp', 'fb_dm', 'ig_dm', 'phone', 'in_person')),
    spec_demo_path  TEXT,
    hook_used       TEXT,
    outcome         TEXT NOT NULL CHECK (outcome IN ('sent', 'replied', 'meeting_booked', 'pilot_closed', 'objection', 'no_reply')),
    objection_text  TEXT,
    deal_value_egp  REAL,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_outreach_lead_outcome ON outreach_events (lead_id, outcome);

-- ============================================================================
-- Analytical Views (Instant Decision Dashboards)
-- ============================================================================

-- View 1: Latest Audit per Lead, Ranked as "Easiest High-Value Opportunity"
CREATE VIEW IF NOT EXISTS v_hot_opportunities AS
WITH latest_audits AS (
    SELECT a.*,
           ROW_NUMBER() OVER (PARTITION BY a.lead_id ORDER BY a.created_at DESC) AS rn
    FROM audits a
)
SELECT
    l.lead_id,
    l.business_name,
    l.vertical,
    l.city,
    l.city_area,
    l.status,
    la.priority_tier,
    la.budget_score,
    la.gap_score,
    la.closeability_score,
    ROUND((la.budget_score * 0.40 + la.gap_score * 0.35 + la.closeability_score * 0.25), 2) AS composite_score,
    la.recommended_arsenal_track,
    la.killer_gap_summary,
    la.human_reviewed,
    la.created_at AS audited_at
FROM leads l
JOIN latest_audits la ON l.lead_id = la.lead_id AND la.rn = 1
ORDER BY
    CASE la.priority_tier WHEN 'A_IMMEDIATE_DEMO' THEN 1 WHEN 'B_NURTURE_WATCH' THEN 2 ELSE 3 END,
    composite_score DESC;

-- View 2: Most Frequent Visual/Video Gaps by Vertical (Drives Arsenal Template Roadmap!)
CREATE VIEW IF NOT EXISTS v_top_recurring_gaps AS
SELECT
    l.vertical,
    gc.gap_code,
    gc.title_ar,
    gc.arsenal_solution_tool,
    COUNT(DISTINCT ag.audit_id) AS occurrences,
    ROUND(AVG(ag.severity), 2) AS avg_severity
FROM audit_gaps ag
JOIN audits a ON ag.audit_id = a.audit_id
JOIN leads l ON a.lead_id = l.lead_id
JOIN gap_catalog gc ON ag.gap_code = gc.gap_code
GROUP BY l.vertical, gc.gap_code
ORDER BY occurrences DESC, avg_severity DESC;

-- ============================================================================
-- Seed Standard Gap Catalog (Idempotent)
-- ============================================================================
INSERT OR IGNORE INTO gap_catalog (gap_code, category, title_ar, arsenal_solution_tool, template_ref) VALUES
('NO_VIDEO_CONTENT',        'video',        'غياب محتوى الفيديو والريلز تماماً',                 'Video Pipeline (Remotion + TTS)',          NULL),
('WEAK_3SEC_HOOK',          'video',        'ضعف خطاف أول 3 ثوانٍ وعدم إيقاف التمرير',            'Cavalry MCP + Remotion Hook Layout',       NULL),
('BAD_AUDIO_ECHO_NOISE',    'audio',        'صوت به صدى أو ضوضاء أو عدم توازن موسيقي',          '4-Stem Audio Mastering (EBU R128)',        NULL),
('MISSING_ARABIC_CAPTIONS', 'video',        'غياب النصوص/الترجمة العربية المتزامنة مع الكلمة',   'gemini-transcribe-1 + Remotion Captions',  NULL),
('BROKEN_ASPECT_RATIO',     'video',        'أبعاد فيديو غير متوافقة مع الريلز (9:16)',          'Remotion 1080x1920 + Premiere XML',        NULL),
('SLOW_BORING_PACING',      'video',        'إيقاع مونتاج بطيء وممل بلا تغييرات بصرية',         'Media Index B-Roll + Cavalry Motion',      NULL),
('NO_CLEAR_OFFER_CARD',     'offer_funnel', 'غياب بطاقة عرض أو سعر واضحة داخل الفيديو',         'Affinity MCP + Cavalry Price Card',        NULL),
('NO_BRAND_OUTRO',          'video',        'غياب خاتمة وهوية واضحة للحجز والتواصل (CTA)',      'Remotion Brand Outro + Affinity Style',    NULL),
('WEAK_COVER_BANNER',       'visual',       'بانر/غلاف صفحة ضعيف لا يشرح الخدمة في ثانية',      'Affinity MCP Banner Template',             NULL),
('TEXT_CLUTTER',            'visual',       'تزاحم نصوص مفرط وتصميمات غير مريحة للعين',         'Affinity MCP Grid System',                 NULL),
('NO_BRAND_CONSISTENCY',    'visual',       'غياب هوية بصرية موحدة (ألوان وخطوط عشوائية)',      'Affinity MCP Brand Kit + brand_profile',   NULL);

INSERT OR IGNORE INTO schema_migrations (version, description)
VALUES ('v001_initial_intel_warehouse', 'Initial 8-table relational + JSON + time-series schema with views and gap_catalog seed.');
