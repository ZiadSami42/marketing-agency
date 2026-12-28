"""Repository layer for the Agency Intelligence SQLite Warehouse."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.db.init_db import DB_PATH, ROOT_DIR, init_db

RAW_DIR = ROOT_DIR / "data" / "raw"
QUARANTINE_DIR = ROOT_DIR / "data" / "quarantine"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_arabic_name(name: str) -> str:
    """Normalize Arabic/Latin business names for reliable deduplication."""
    text = name.strip().lower()
    text = re.sub(r"[إأآا]", "ا", text)
    text = re.sub(r"ى", "ي", text)
    text = re.sub(r"ة", "ه", text)
    text = re.sub(r"[\u064B-\u065F\u0670]", "", text)  # strip diacritics
    text = re.sub(r"\s+", " ", text)
    return text


class IntelRepository:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self.conn = init_db(db_path)
        self.conn.row_factory = sqlite3.Row

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "IntelRepository":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def upsert_lead(self, lead: dict[str, Any]) -> str:
        """Insert or update a canonical lead idempotently."""
        lead_id = lead["lead_id"]
        norm = normalize_arabic_name(lead["business_name"])
        now = utc_now_iso()
        self.conn.execute(
            """
            INSERT INTO leads (
                lead_id, business_name, normalized_name, vertical, country, city, city_area,
                google_place_id, google_maps_url, website_url, facebook_url, instagram_url,
                tiktok_url, youtube_url, phone, branches_count, page_created_year,
                page_name_changes_count, has_whatsapp_catalog, status, created_at, updated_at
            ) VALUES (
                :lead_id, :business_name, :normalized_name, :vertical, :country, :city, :city_area,
                :google_place_id, :google_maps_url, :website_url, :facebook_url, :instagram_url,
                :tiktok_url, :youtube_url, :phone, :branches_count, :page_created_year,
                :page_name_changes_count, :has_whatsapp_catalog, :status, :now, :now
            )
            ON CONFLICT(lead_id) DO UPDATE SET
                business_name = excluded.business_name,
                normalized_name = excluded.normalized_name,
                vertical = excluded.vertical,
                city_area = COALESCE(excluded.city_area, leads.city_area),
                google_place_id = COALESCE(excluded.google_place_id, leads.google_place_id),
                google_maps_url = COALESCE(excluded.google_maps_url, leads.google_maps_url),
                website_url = COALESCE(excluded.website_url, leads.website_url),
                facebook_url = COALESCE(excluded.facebook_url, leads.facebook_url),
                instagram_url = COALESCE(excluded.instagram_url, leads.instagram_url),
                tiktok_url = COALESCE(excluded.tiktok_url, leads.tiktok_url),
                youtube_url = COALESCE(excluded.youtube_url, leads.youtube_url),
                phone = COALESCE(excluded.phone, leads.phone),
                branches_count = COALESCE(excluded.branches_count, leads.branches_count),
                page_created_year = COALESCE(excluded.page_created_year, leads.page_created_year),
                page_name_changes_count = COALESCE(excluded.page_name_changes_count, leads.page_name_changes_count),
                has_whatsapp_catalog = COALESCE(excluded.has_whatsapp_catalog, leads.has_whatsapp_catalog),
                status = COALESCE(excluded.status, leads.status),
                updated_at = excluded.updated_at
            """,
            {
                "lead_id": lead_id,
                "business_name": lead["business_name"],
                "normalized_name": norm,
                "vertical": lead.get("vertical", "other"),
                "country": lead.get("country", "EG"),
                "city": lead.get("city", "بنها"),
                "city_area": lead.get("city_area"),
                "google_place_id": lead.get("google_place_id"),
                "google_maps_url": lead.get("google_maps_url"),
                "website_url": lead.get("website_url"),
                "facebook_url": lead.get("facebook_url"),
                "instagram_url": lead.get("instagram_url"),
                "tiktok_url": lead.get("tiktok_url"),
                "youtube_url": lead.get("youtube_url"),
                "phone": lead.get("phone"),
                "branches_count": lead.get("branches_count"),
                "page_created_year": lead.get("page_created_year"),
                "page_name_changes_count": lead.get("page_name_changes_count"),
                "has_whatsapp_catalog": lead.get("has_whatsapp_catalog"),
                "status": lead.get("status", "discovered"),
                "now": now,
            },
        )
        self.conn.commit()
        return lead_id

    def record_snapshot(
        self,
        snapshot_id: str,
        lead_id: str,
        tier: str,
        source_name: str,
        raw_payload: Any = None,
        http_status: int | None = None,
        parser_version: str = "v1.0.0",
        degradation_note: str | None = None,
    ) -> str:
        """Persist an immutable raw snapshot (WORM) and register it in SQLite."""
        raw_rel_path: str | None = None
        if raw_payload is not None:
            snap_dir = RAW_DIR / lead_id / snapshot_id
            snap_dir.mkdir(parents=True, exist_ok=True)
            out_file = snap_dir / f"{source_name}.json"
            out_file.write_text(
                json.dumps(raw_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            raw_rel_path = str(out_file.relative_to(ROOT_DIR))

        self.conn.execute(
            """
            INSERT OR IGNORE INTO snapshots (
                snapshot_id, lead_id, tier, source_name, http_status,
                parser_version, raw_path, degradation_note, collected_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot_id,
                lead_id,
                tier,
                source_name,
                http_status,
                parser_version,
                raw_rel_path,
                degradation_note,
                utc_now_iso(),
            ),
        )
        self.conn.commit()
        return snapshot_id

    def record_metrics(self, lead_id: str, snapshot_id: str, metrics: dict[str, Any]) -> None:
        self.conn.execute(
            """
            INSERT INTO lead_metrics_history (
                lead_id, snapshot_id, google_rating, google_review_count,
                active_ads_count, longest_active_ad_days, has_tracking_pixel,
                active_hiring_signals, estimated_ticket_tier, suspected_management_mode,
                unanswered_price_comments_count, confidence_flag, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lead_id,
                snapshot_id,
                metrics.get("google_rating"),
                metrics.get("google_review_count"),
                metrics.get("active_ads_count"),
                metrics.get("longest_active_ad_days"),
                metrics.get("has_tracking_pixel"),
                metrics.get("active_hiring_signals"),
                metrics.get("estimated_ticket_tier"),
                metrics.get("suspected_management_mode"),
                metrics.get("unanswered_price_comments_count"),
                metrics.get("confidence_flag", "unverified"),
                utc_now_iso(),
            ),
        )
        self.conn.commit()

    def quarantine_payload(self, lead_id: str, reason: str, payload: Any) -> Path:
        QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = QUARANTINE_DIR / f"{lead_id}_{ts}.json"
        out.write_text(
            json.dumps({"lead_id": lead_id, "reason": reason, "payload": payload}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return out

    def save_audit(
        self,
        audit_id: str,
        lead_id: str,
        model_used: str,
        dossier: dict[str, Any],
        snapshot_id: str | None = None,
        gap_codes: list[tuple[str, int]] | None = None,
        prompt_version: str = "v1.0.0",
    ) -> str:
        """Save a validated audit and link detected gap_codes into audit_gaps."""
        radar = dossier.get("opportunity_radar")
        required = ("gap_score", "budget_score", "closeability_score", "priority_tier", "recommended_arsenal_track", "killer_gap_summary", "spec_demo_concept")
        if not isinstance(radar, dict) or any(k not in radar for k in required):
            q_path = self.quarantine_payload(lead_id, "missing_opportunity_radar_fields", dossier)
            raise ValueError(f"Audit payload quarantined at {q_path}")

        self.conn.execute(
            """
            INSERT OR REPLACE INTO audits (
                audit_id, lead_id, snapshot_id, model_used, prompt_version,
                gap_score, budget_score, closeability_score, priority_tier,
                recommended_arsenal_track, killer_gap_summary, spec_demo_concept,
                dossier_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                audit_id,
                lead_id,
                snapshot_id,
                model_used,
                prompt_version,
                float(radar["gap_score"]),
                float(radar["budget_score"]),
                float(radar["closeability_score"]),
                radar["priority_tier"],
                radar["recommended_arsenal_track"],
                radar["killer_gap_summary"],
                radar["spec_demo_concept"],
                json.dumps(dossier, ensure_ascii=False),
                utc_now_iso(),
            ),
        )
        if gap_codes:
            known = {r[0] for r in self.conn.execute("SELECT gap_code FROM gap_catalog;").fetchall()}
            for code, severity in gap_codes:
                if code in known:
                    self.conn.execute(
                        "INSERT OR REPLACE INTO audit_gaps (audit_id, gap_code, severity) VALUES (?, ?, ?);",
                        (audit_id, code, int(severity)),
                    )
        self.conn.execute("UPDATE leads SET status = 'audited', updated_at = ? WHERE lead_id = ?;", (utc_now_iso(), lead_id))
        self.conn.commit()
        return audit_id

    def get_hot_opportunities(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM v_hot_opportunities LIMIT ?;", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def get_top_recurring_gaps(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM v_top_recurring_gaps LIMIT ?;", (limit,)).fetchall()
        return [dict(r) for r in rows]
