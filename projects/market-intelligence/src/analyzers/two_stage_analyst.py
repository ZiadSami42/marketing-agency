#!/usr/bin/env python3
"""Phase 2: Two-AI Forensic Visual/Data Auditor + Chief Marketing Director Pipeline.

Agent #1 (Forensic Visual & Data Auditor):
  Evaluates all 26 atomic checks in arsenal/phase_02_diagnosis/ideal_brand_checklist.json
  strictly from real SQLite KPIs, trimmed raw JSON snapshots, and up to 3 local visual
  images (<3MB). Python deterministically calculates ideal_readiness_score (0..100).

Agent #2 (Chief Marketing Director & Persuasion Strategist):
  Consumes Agent #1's forensic JSON + buying-power KPIs + real Agency capabilities to
  produce a tailored Egyptian Arabic Marketing & Persuasion Plan + 25s Spec-Demo Script.

Persists results idempotently into `deep_diagnosis_reports` (v003) and synchronizes
`audits` / `audit_gaps` / `leads.status` seamlessly.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.analyzers.model_client import ModelResponse, ModelRouterClient
from src.db.init_db import DB_PATH, init_db
from src.db.repository import IntelRepository, utc_now_iso

CHECKLIST_PATH = ROOT_DIR.parents[1] / "arsenal" / "phase_02_diagnosis" / "ideal_brand_checklist.json"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_IMAGE_BYTES = 3_000_000
MIN_IMAGE_BYTES = 500
MAX_ATTACHED_IMAGES = 3

VALID_STATUSES = {"PASS", "GAP_CRITICAL", "GAP_MODERATE", "UNKNOWN_NEEDS_CAPTURE"}
STATUS_SCORES = {
    "PASS": 1.0,
    "GAP_MODERATE": 0.45,
    "GAP_CRITICAL": 0.0,
}
VALID_PACKAGE_TIERS = {"PILOT_ENTRY", "GROWTH_RETAINER", "FULL_TRANSFORMATION"}

# Mapping from 26 ideal_brand_checklist codes to v001 gap_catalog codes
CHECK_TO_GAP_CATALOG: dict[str, str] = {
    "VIS_01_COVER_BANNER": "WEAK_COVER_BANNER",
    "VIS_02_LOGO_PROFILE": "NO_BRAND_CONSISTENCY",
    "VIS_03_GRID_CONSISTENCY": "NO_BRAND_CONSISTENCY",
    "VIS_04_TEXT_HYGIENE": "TEXT_CLUTTER",
    "VID_01_REELS_PRESENCE": "NO_VIDEO_CONTENT",
    "VID_02_3SEC_HOOK": "WEAK_3SEC_HOOK",
    "VID_03_AUDIO_MASTERING": "BAD_AUDIO_ECHO_NOISE",
    "VID_04_ARABIC_CAPTIONS": "MISSING_ARABIC_CAPTIONS",
    "VID_05_OFFER_MOTION": "SLOW_BORING_PACING",
    "TRS_02_OFFER_CLARITY": "NO_CLEAR_OFFER_CARD",
    "FNL_05_CLEAR_CTA": "NO_BRAND_OUTRO",
}

AGENCY_CAPABILITIES_BRIEF = """
قدرات وإمكانات الوكالة الفعلية (التزم بها فقط ولا تعد بما لا نملكه):
1. مصمم جرافيك (Graphic Designer):
   - أساس نظري قوي وخبرة عملية في الهوية البصرية، البانرات، قوالب الـ Grid، بطاقات الأسعار والـ Social Proof.
   - الأدوات: Affinity MCP + Canva Pro + Brand Kit System.
2. مصمم فيديو مبتدئ مدعوم بأتمتة قوية (Junior Video Designer + Video Automation Studio):
   - ينتج ريلز وإعلانات فيديو 9:16 (1080x1920) بسرعة وجودة عالية عبر:
     * Video Automation Studio (`run_pipeline.py`): Remotion 1080x1920 + تعليق صوتي مصري (Egyptian TTS) + هندسة صوت 4 مسارات (EBU R128) + ترجمة عربية متزامنة مع الكلمة (Word-Synced Captions) + تصدير Premiere XML.
     * Cavalry MCP لقوالب الموشن جرافيك وبطاقات العروض والخطافات الافتتاحية (3-sec Hooks).
3. مهندس أنظمة أتمتة بالذكاء الاصطناعي (AI Automation Engineer):
   - تركيب وضبط Meta Pixel + Events + GA4 + GTM.
   - بناء أو إصلاح صفحات هبوط (Landing Pages) سريعة ومتوافقة مع الموبايل للحجز المباشر عبر واتساب/فورم.
   - أتمتة توزيع المحتوى عبر FB + IG + TikTok + Shorts وإعداد ردود سريعة منظمة لتحويل التعليقات لواتساب.
ملاحظة تشغيلية: نموذجنا Human-in-the-Loop (90% أتمتة ذكية + مراجعة وضبط جمالي واستراتيجي بشري).
""".strip()


def load_checklist(path: Path = CHECKLIST_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _flatten_checklist(checklist: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for pillar in checklist["pillars"]:
        checks = pillar["checks"]
        per_check_weight = float(pillar["weight"]) / max(len(checks), 1)
        for chk in checks:
            items.append(
                {
                    "code": chk["code"],
                    "title_ar": chk["title_ar"],
                    "agency_deliverable": chk["agency_deliverable"],
                    "owner_role": chk["owner_role"],
                    "pillar_id": pillar["pillar_id"],
                    "pillar_title_ar": pillar["title_ar"],
                    "pillar_weight": float(pillar["weight"]),
                    "check_weight": per_check_weight,
                }
            )
    return items


def _strip_thinking(text: str) -> str:
    return re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = _strip_thinking(raw_text)
    candidates: list[str] = [cleaned]

    fence = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", cleaned, flags=re.IGNORECASE)
    if fence:
        candidates.insert(0, fence.group(1).strip())

    # Balanced brace extraction from first '{' to last '}'
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(cleaned[first_brace : last_brace + 1])

    last_err: Exception | None = None
    for cand in candidates:
        try:
            parsed = json.loads(cand)
            if isinstance(parsed, dict):
                return parsed
        except Exception as exc:
            last_err = exc
            # Attempt safe trailing-comma cleanup
            try:
                fixed = re.sub(r",\s*([}\]])", r"\1", cand)
                parsed = json.loads(fixed)
                if isinstance(parsed, dict):
                    return parsed
            except Exception as exc2:
                last_err = exc2
    raise ValueError(f"Could not parse JSON object from model output: {last_err}")


def _latest_raw_json(lead_id: str, filename: str) -> Any | None:
    lead_raw = ROOT_DIR / "data" / "raw" / lead_id
    if not lead_raw.exists():
        return None
    matches = sorted(lead_raw.glob(f"*/{filename}"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in matches:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
    return None


def _merge_latest_non_null(rows: list[dict[str, Any]], skip_keys: set[str]) -> dict[str, Any]:
    """Merge time-series rows (newest first) by picking the newest non-NULL value per column."""
    merged: dict[str, Any] = {}
    for row in rows:
        for k, v in row.items():
            if k in skip_keys or v is None:
                continue
            if k not in merged:
                merged[k] = v
    return merged


def _trim_fb_posts(raw_obj: Any) -> list[dict[str, Any]]:
    if not raw_obj:
        return []
    items = raw_obj.get("items") or raw_obj.get("posts") or (raw_obj if isinstance(raw_obj, list) else [])
    trimmed: list[dict[str, Any]] = []
    for p in items[:5]:
        if not isinstance(p, dict):
            continue
        text = str(p.get("text") or p.get("message") or "").strip()
        trimmed.append(
            {
                "time": p.get("time") or p.get("date"),
                "is_video": bool(p.get("isVideo") or "/reel/" in str(p.get("url") or "")),
                "text_excerpt": text[:280],
                "likes": p.get("likes") if p.get("likes") is not None else p.get("topReactionsCount"),
                "comments": p.get("comments"),
                "shares": p.get("shares"),
                "views": p.get("viewsCount") or p.get("videoPostViewCount"),
            }
        )
    return trimmed


def _trim_website_fetch(raw_obj: Any) -> dict[str, Any] | None:
    if not isinstance(raw_obj, dict):
        return None
    return {
        "requested_url": raw_obj.get("requested_url"),
        "final_url": raw_obj.get("final_url"),
        "http_status": raw_obj.get("http_status"),
        "response_time_ms": raw_obj.get("response_time_ms"),
        "is_https": raw_obj.get("is_https"),
        "has_mobile_viewport": raw_obj.get("has_mobile_viewport"),
        "title": raw_obj.get("title"),
        "meta_description": str(raw_obj.get("meta_description") or "")[:240],
        "h1_headings": (raw_obj.get("h1_headings") or [])[:3],
        "pixels_detected": raw_obj.get("pixels_detected"),
        "has_tracking_pixel": raw_obj.get("has_tracking_pixel"),
        "whatsapp_links": raw_obj.get("whatsapp_links"),
        "text_preview": str(raw_obj.get("text_preview") or "")[:600],
    }


def _trim_fb_page(raw_obj: Any) -> dict[str, Any] | None:
    if not isinstance(raw_obj, dict):
        return None
    return {
        "title": raw_obj.get("title"),
        "categories": (raw_obj.get("categories") or [])[:4],
        "info": [str(x)[:180] for x in (raw_obj.get("info") or [])[:3]],
        "address": raw_obj.get("address"),
        "phone": raw_obj.get("phone"),
        "website": raw_obj.get("website"),
        "messenger": raw_obj.get("messenger"),
        "price_range": raw_obj.get("priceRange"),
    }


def _trim_ig_profile(raw_obj: Any) -> dict[str, Any] | None:
    if not isinstance(raw_obj, dict):
        return None
    latest_posts = []
    for p in (raw_obj.get("latestPosts") or [])[:4]:
        if not isinstance(p, dict):
            continue
        latest_posts.append(
            {
                "type": p.get("type"),
                "timestamp": p.get("timestamp"),
                "caption_excerpt": str(p.get("caption") or "")[:200],
                "likes": p.get("likesCount"),
                "comments": p.get("commentsCount"),
                "video_views": p.get("videoViewCount") or p.get("videoPlayCount"),
                "video_duration": p.get("videoDuration"),
            }
        )
    return {
        "username": raw_obj.get("username"),
        "full_name": raw_obj.get("fullName"),
        "biography": str(raw_obj.get("biography") or "")[:300],
        "followers": raw_obj.get("followersCount"),
        "posts_count": raw_obj.get("postsCount"),
        "external_url": raw_obj.get("externalUrl"),
        "latest_posts_sample": latest_posts,
    }


def _trim_meta_ads(raw_obj: Any) -> dict[str, Any] | None:
    if not isinstance(raw_obj, dict):
        return None
    items = raw_obj.get("items") or []
    sample_ads = []
    for ad in items[:4]:
        if not isinstance(ad, dict):
            continue
        snap = ad.get("snapshot") or {}
        body_obj = snap.get("body") if isinstance(snap, dict) else {}
        body_txt = body_obj.get("text") if isinstance(body_obj, dict) else (ad.get("body") or "")
        sample_ads.append(
            {
                "is_active": ad.get("isActive"),
                "start_date": ad.get("startDateFormatted") or ad.get("startDate"),
                "display_format": snap.get("display_format") if isinstance(snap, dict) else None,
                "cta_text": snap.get("cta_text") if isinstance(snap, dict) else None,
                "body_excerpt": str(body_txt or "")[:220],
            }
        )
    return {
        "total_ads_count": raw_obj.get("count", len(items)),
        "video_ads_count": raw_obj.get("video_ads"),
        "sample_ads": sample_ads,
    }


def _select_visual_images(media_rows: list[dict[str, Any]]) -> tuple[list[Path], list[dict[str, Any]]]:
    """Select up to 3 diverse local image files (<3MB) in priority order."""
    candidates: list[tuple[int, Path, dict[str, Any]]] = []
    seen_paths: set[Path] = set()

    for row in media_rows:
        lp = str(row.get("local_path") or "").strip()
        if not lp or lp.startswith("remote:"):
            continue
        full = Path(lp) if lp.startswith("/") else (ROOT_DIR / lp)
        if full in seen_paths or not full.exists() or not full.is_file():
            continue
        if full.suffix.lower() not in IMAGE_EXTS:
            continue
        size = full.stat().st_size
        if size < MIN_IMAGE_BYTES or size >= MAX_IMAGE_BYTES:
            continue
        seen_paths.add(full)

        name = full.name.lower()
        atype = str(row.get("asset_type") or "")
        if "fb_cover_banner" in name or atype == "cover_banner":
            prio = 1
        elif "website_hero" in name or atype == "website_hero":
            prio = 2
        elif "meta_ad_1" in name or atype == "ad_creative":
            prio = 3
        elif "ig_post_1" in name:
            prio = 4
        elif "ig_post_2" in name:
            prio = 5
        elif "fb_profile_pic" in name:
            prio = 6
        else:
            prio = 7
        candidates.append((prio, full, row))

    candidates.sort(key=lambda x: (x[0], x[1].name))
    selected = candidates[:MAX_ATTACHED_IMAGES]
    files = [x[1] for x in selected]
    manifest = [
        {
            "image_index": idx + 1,
            "filename": x[1].name,
            "asset_type": x[2].get("asset_type"),
            "size_kb": round(x[1].stat().st_size / 1024.0, 1),
        }
        for idx, x in enumerate(selected)
    ]
    return files, manifest


def assemble_lead_bundle(conn: sqlite3.Connection, lead_id: str) -> dict[str, Any]:
    """Gather all verified DB metrics, platform stats, raw JSON excerpts, and local images."""
    lead_row = conn.execute("SELECT * FROM leads WHERE lead_id = ?;", (lead_id,)).fetchone()
    if not lead_row:
        raise KeyError(f"Lead not found in DB: {lead_id}")
    lead = dict(lead_row)

    metric_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM lead_metrics_history WHERE lead_id = ? ORDER BY recorded_at DESC;",
            (lead_id,),
        ).fetchall()
    ]
    merged_metrics = _merge_latest_non_null(
        metric_rows,
        skip_keys={"metric_id", "lead_id", "snapshot_id", "recorded_at"},
    )
    if isinstance(merged_metrics.get("pixel_types_json"), str):
        try:
            merged_metrics["pixel_types"] = json.loads(merged_metrics["pixel_types_json"])
        except Exception:
            pass

    plat_rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM platform_metrics_history WHERE lead_id = ? ORDER BY recorded_at DESC;",
            (lead_id,),
        ).fetchall()
    ]
    platforms_grouped: dict[str, list[dict[str, Any]]] = {}
    for pr in plat_rows:
        platforms_grouped.setdefault(pr["platform"], []).append(pr)
    merged_platforms = {
        plat: _merge_latest_non_null(
            rows,
            skip_keys={"platform_metric_id", "lead_id", "snapshot_id", "platform", "recorded_at"},
        )
        for plat, rows in platforms_grouped.items()
    }

    triage_row = conn.execute(
        "SELECT * FROM candidate_triage_scores WHERE lead_id = ? ORDER BY computed_at DESC LIMIT 1;",
        (lead_id,),
    ).fetchone()
    triage: dict[str, Any] | None = None
    if triage_row:
        triage = dict(triage_row)
        try:
            triage["feature_breakdown"] = json.loads(triage.pop("feature_breakdown_json", "{}"))
        except Exception:
            pass

    media_rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT asset_id, asset_type, local_path, duration_sec, aspect_ratio,
                   video_pacing_cuts_per_min, audio_lufs, hook_3sec_score,
                   audio_quality_score, has_synced_arabic_captions,
                   views_count, likes_count, comments_count, published_at
            FROM media_assets
            WHERE lead_id = ? AND local_path IS NOT NULL AND local_path NOT LIKE 'remote:%'
            ORDER BY collected_at DESC;
            """,
            (lead_id,),
        ).fetchall()
    ]
    image_files, image_manifest = _select_visual_images(media_rows)

    media_summary = [
        {
            "asset_type": m["asset_type"],
            "filename": Path(m["local_path"]).name,
            "duration_sec": m["duration_sec"],
            "aspect_ratio": m["aspect_ratio"],
            "pacing_cuts_per_min": m["video_pacing_cuts_per_min"],
            "audio_lufs": m["audio_lufs"],
            "has_synced_arabic_captions": m["has_synced_arabic_captions"],
            "views": m["views_count"],
            "likes": m["likes_count"],
            "comments": m["comments_count"],
        }
        for m in media_rows
    ]

    # Local peer benchmark in same vertical from DB
    peer_rows = conn.execute(
        """
        WITH latest_plat AS (
            SELECT pm.lead_id, pm.platform, pm.followers_count, pm.posts_last_30d, pm.reels_last_30d, pm.avg_views_last_30d,
                   ROW_NUMBER() OVER (PARTITION BY pm.lead_id, pm.platform ORDER BY pm.recorded_at DESC) rn
            FROM platform_metrics_history pm
        )
        SELECT l.lead_id, l.business_name, lp.platform, lp.followers_count, lp.posts_last_30d, lp.reels_last_30d, lp.avg_views_last_30d
        FROM leads l
        JOIN latest_plat lp ON l.lead_id = lp.lead_id AND lp.rn = 1
        WHERE l.vertical = ? AND l.lead_id != ? AND lp.followers_count IS NOT NULL
        ORDER BY lp.followers_count DESC
        LIMIT 5;
        """,
        (lead["vertical"], lead_id),
    ).fetchall()
    peer_benchmarks = [dict(r) for r in peer_rows]

    # Raw JSON extracts
    fb_posts = _trim_fb_posts(_latest_raw_json(lead_id, "apify_fb_posts.json"))
    fb_page = _trim_fb_page(_latest_raw_json(lead_id, "apify_fb_page.json"))
    ig_profile = _trim_ig_profile(_latest_raw_json(lead_id, "apify_instagram_profile.json"))
    website_meta = _trim_website_fetch(_latest_raw_json(lead_id, "website_fetch.json"))
    meta_ads = _trim_meta_ads(
        _latest_raw_json(lead_id, "apify_meta_ads_batch.json") or _latest_raw_json(lead_id, "apify_meta_ads.json")
    )
    video_probe = _latest_raw_json(lead_id, "ytdlp_ffmpeg_probe.json")

    latest_snap = conn.execute(
        "SELECT snapshot_id FROM snapshots WHERE lead_id = ? ORDER BY collected_at DESC LIMIT 1;",
        (lead_id,),
    ).fetchone()

    context_payload = {
        "lead": {
            "lead_id": lead["lead_id"],
            "business_name": lead["business_name"],
            "vertical": lead["vertical"],
            "city": lead["city"],
            "city_area": lead["city_area"],
            "phone": lead["phone"],
            "website_url": lead["website_url"],
            "facebook_url": lead["facebook_url"],
            "instagram_url": lead["instagram_url"],
            "tiktok_url": lead["tiktok_url"],
            "youtube_url": lead["youtube_url"],
            "branches_count": lead["branches_count"],
        },
        "unified_metrics": merged_metrics,
        "platform_metrics": merged_platforms,
        "triage": triage,
        "attached_visual_images": image_manifest,
        "local_media_assets_metadata": media_summary,
        "recent_facebook_posts_top5": fb_posts,
        "facebook_page_profile": fb_page,
        "instagram_profile_summary": ig_profile,
        "website_metadata": website_meta,
        "meta_ads_summary": meta_ads,
        "video_technical_probe": video_probe,
        "banha_vertical_peer_benchmarks": peer_benchmarks,
    }

    return {
        "lead_id": lead_id,
        "business_name": lead["business_name"],
        "vertical": lead["vertical"],
        "latest_snapshot_id": latest_snap["snapshot_id"] if latest_snap else None,
        "context": context_payload,
        "image_files": image_files,
        "image_manifest": image_manifest,
    }


def score_forensic_checks(
    raw_forensic: dict[str, Any],
    checklist: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Deterministically normalize all 26 checks and compute weighted readiness score (0..100)."""
    flat = _flatten_checklist(checklist)
    raw_by_code: dict[str, dict[str, Any]] = {}

    raw_checks = raw_forensic.get("checks")
    if isinstance(raw_checks, list):
        for item in raw_checks:
            if isinstance(item, dict) and item.get("code"):
                raw_by_code[str(item["code"]).strip()] = item
    elif isinstance(raw_checks, dict):
        for code, item in raw_checks.items():
            if isinstance(item, dict):
                raw_by_code[str(code).strip()] = item | {"code": code}

    normalized_checks: list[dict[str, Any]] = []
    counts = {
        "PASS": 0,
        "GAP_MODERATE": 0,
        "GAP_CRITICAL": 0,
        "UNKNOWN_NEEDS_CAPTURE": 0,
    }

    observed_weight_total = 0.0
    observed_weighted_score = 0.0
    pillar_acc: dict[str, dict[str, Any]] = {}

    for meta in flat:
        code = meta["code"]
        raw = raw_by_code.get(code) or {}
        status_raw = str(raw.get("status") or "UNKNOWN_NEEDS_CAPTURE").strip().upper()
        if status_raw not in VALID_STATUSES:
            # Handle minor synonyms gracefully
            if "PASS" in status_raw:
                status_raw = "PASS"
            elif "CRIT" in status_raw:
                status_raw = "GAP_CRITICAL"
            elif "MOD" in status_raw or "WARN" in status_raw:
                status_raw = "GAP_MODERATE"
            else:
                status_raw = "UNKNOWN_NEEDS_CAPTURE"

        evidence_ar = str(raw.get("evidence_ar") or raw.get("evidence") or "").strip()
        if not evidence_ar:
            evidence_ar = (
                "لم تتوفر بيانات كافية للتحقق — يحتاج لقطة أو فحصاً يدوياً."
                if status_raw == "UNKNOWN_NEEDS_CAPTURE"
                else "تم التقييم بناءً على بيانات السجل المرفقة."
            )

        counts[status_raw] += 1
        w = meta["check_weight"]
        p_id = meta["pillar_id"]
        if p_id not in pillar_acc:
            pillar_acc[p_id] = {
                "pillar_id": p_id,
                "title_ar": meta["pillar_title_ar"],
                "weight": meta["pillar_weight"],
                "observed_w": 0.0,
                "earned_w": 0.0,
                "passed": 0,
                "moderate": 0,
                "critical": 0,
                "unknown": 0,
            }

        if status_raw in STATUS_SCORES:
            val = STATUS_SCORES[status_raw]
            observed_weight_total += w
            observed_weighted_score += w * val
            pillar_acc[p_id]["observed_w"] += w
            pillar_acc[p_id]["earned_w"] += w * val

        if status_raw == "PASS":
            pillar_acc[p_id]["passed"] += 1
        elif status_raw == "GAP_MODERATE":
            pillar_acc[p_id]["moderate"] += 1
        elif status_raw == "GAP_CRITICAL":
            pillar_acc[p_id]["critical"] += 1
        else:
            pillar_acc[p_id]["unknown"] += 1

        normalized_checks.append(
            {
                "code": code,
                "pillar_id": p_id,
                "title_ar": meta["title_ar"],
                "status": status_raw,
                "evidence_ar": evidence_ar,
                "agency_deliverable": meta["agency_deliverable"],
                "owner_role": meta["owner_role"],
            }
        )

    observed_count = counts["PASS"] + counts["GAP_MODERATE"] + counts["GAP_CRITICAL"]
    if observed_weight_total > 0:
        raw_score = (observed_weighted_score / observed_weight_total) * 100.0
        coverage_factor = 1.0 if observed_count >= 10 else (0.85 + 0.15 * (observed_count / 10.0))
        readiness_score = round(max(0.0, min(100.0, raw_score * coverage_factor)), 2)
    else:
        readiness_score = 0.0

    pillar_breakdown = []
    for p in pillar_acc.values():
        p_score = round((p["earned_w"] / p["observed_w"]) * 100.0, 1) if p["observed_w"] > 0 else None
        pillar_breakdown.append(
            {
                "pillar_id": p["pillar_id"],
                "title_ar": p["title_ar"],
                "weight": p["weight"],
                "pillar_score": p_score,
                "passed": p["passed"],
                "moderate": p["moderate"],
                "critical": p["critical"],
                "unknown": p["unknown"],
            }
        )

    metrics = {
        "ideal_readiness_score": readiness_score,
        "critical_gaps_count": counts["GAP_CRITICAL"],
        "moderate_gaps_count": counts["GAP_MODERATE"],
        "passed_checks_count": counts["PASS"],
        "unknown_checks_count": counts["UNKNOWN_NEEDS_CAPTURE"],
        "observed_checks_count": observed_count,
        "observed_coverage_pct": round((observed_count / len(flat)) * 100.0, 1),
    }

    normalized_forensic = {
        "checklist_version": checklist.get("version", "1.0.0"),
        "visual_critique_ar": str(raw_forensic.get("visual_critique_ar") or "").strip(),
        "data_strengths_ar": raw_forensic.get("data_strengths_ar") or [],
        "scoring_summary": metrics,
        "pillar_breakdown": pillar_breakdown,
        "checks": normalized_checks,
    }
    return normalized_forensic, metrics


def run_agent1_forensic(
    bundle: dict[str, Any],
    checklist: dict[str, Any],
    client: ModelRouterClient,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """AI Agent #1: Forensic Visual & Data Auditor over all 26 checklist items."""
    flat = _flatten_checklist(checklist)
    checklist_spec = [
        {"code": c["code"], "pillar": c["pillar_id"], "title_ar": c["title_ar"]}
        for c in flat
    ]

    image_files: list[Path] = bundle["image_files"]
    has_images = len(image_files) > 0

    system_prompt = (
        "أنت AI Agent #1: مدقق جنائي بصري ورقمي (Forensic Visual & Data Auditor) لوكالة تسويق بالذكاء الاصطناعي في مصر.\n"
        "قواعد حديدية (Zero Hallucination):\n"
        "1. قيّم كل كود من الـ 26 كوداً بالضبط بأحد 4 حالات فقط: PASS | GAP_CRITICAL | GAP_MODERATE | UNKNOWN_NEEDS_CAPTURE.\n"
        "2. لا تختلق أي رقم أو تفصيلة بصرية غير موجودة. استشهد في evidence_ar بالرقم الفعلي أو بما تراه فعلياً في الصور المرفقة.\n"
        "3. إذا كانت البيانات لا تكفي للحكم على بند محدد (مثلاً جودة الصوت أو الصدى في فيديو غير مسموع، أو سرعة الرد على التعليقات بدون بيانات تعليقات)، ضع الحالة UNKNOWN_NEEDS_CAPTURE واذكر بوضوح ما المطلوب التقاطه.\n"
        "4. معايير صارمة للتقييم (لا تجامل أبداً):\n"
        "   - ALG_01_CONSISTENCY: إذا كان days_since_last_post > 14 يوماً على المنصة الرئيسية (مثل Facebook) فهذا GAP_CRITICAL (أو GAP_MODERATE إذا كانت منصة أخرى نشطة).\n"
        "   - ALG_02_REACH_HEALTH: إذا كان views_to_followers_ratio < 0.03 أو avg_views_last_30d ضعيف جداً مقارنة بالمتابعين -> GAP_CRITICAL أو GAP_MODERATE.\n"
        "   - ALG_03_ENGAGEMENT: إذا كان engagement_rate_30d < 0.001 (أقل من 0.1%) أو منشورات بـ 0-3 تفاعلات فقط -> GAP_CRITICAL أو GAP_MODERATE.\n"
        "   - FNL_01_ACTIVE_ADS: إذا كان active_ads_count == 0 -> GAP_CRITICAL.\n"
        "   - FNL_03_WEBSITE_READY: إذا لم يوجد website_url أو كان http_status != 200 -> GAP_CRITICAL.\n"
        "   - FNL_04_TRACKING_PIXEL: إذا لم يوجد Meta Pixel إطلاقاً في pixels_detected -> GAP_CRITICAL (أو GAP_MODERATE فقط إذا وجد Google Analytics بدون Meta Pixel).\n"
        "   - VIS_01..VIS_05: احكم بصرامة على ما تراه في الصور المرفقة (الوضوح، تناسق الألوان، التزاحم النصي، الاحترافية، وجود رقم التواصل/العنوان).\n"
        "5. كن صريحاً ودقيقاً في visual_critique_ar: صف ما تراه فعلياً في البانر (fb_cover_banner)، واجهة الموقع (website_hero)، ومنشور إنستجرام/الإعلان إن وُجدت.\n"
        "6. أرجع كائن JSON صالحاً فقط باللغة العربية (مع الإبقاء على الأكواد والحالات بالإنجليزية) بدون أي كلام خارج JSON."
    )

    user_prompt = (
        f"بيانات العميل الكاملة (SQLite + Snapshots + Benchmarks):\n"
        f"{json.dumps(bundle['context'], ensure_ascii=False)}\n\n"
        f"قائمة الـ 26 معياراً المطلوب تقييمها بالكامل بدون حذف أي كود:\n"
        f"{json.dumps(checklist_spec, ensure_ascii=False)}\n\n"
        "أرجع JSON بهذه البنية بالضبط:\n"
        "{\n"
        '  "visual_critique_ar": "وصف دقيق ومباشر لما رأيته في الصور المرفقة (البانر، الموقع، منشورات إنستجرام) وأبرز العيوب والمميزات البصرية، أو اذكر عدم وجود صور محلية.",\n'
        '  "data_strengths_ar": ["2 إلى 3 نقاط قوة حقيقية موثقة بالأرقام"],\n'
        '  "checks": [\n'
        '    {"code": "VIS_01_COVER_BANNER", "status": "PASS|GAP_CRITICAL|GAP_MODERATE|UNKNOWN_NEEDS_CAPTURE", "evidence_ar": "دليل رقمي أو بصري محدد وقصير"}\n'
        "  ]\n"
        "}\n"
        "تأكد أن مصفوفة checks تحتوي على جميع الـ 26 كوداً بالضبط."
    )

    primary_route = "visual_banner_and_grid_audit" if has_images else "structured_json_parsing"
    attempts = [
        (primary_route, image_files if has_images else None),
        ("structured_json_parsing", image_files if has_images else None),
    ]

    last_err: Exception | None = None
    for route_name, media in attempts:
        try:
            resp: ModelResponse = client.call_route(
                route_name=route_name,
                prompt=user_prompt,
                system_prompt=system_prompt,
                media_files=media,
                expect_json=True,
                temperature=0.15,
            )
            parsed = _extract_json_object(resp.text)
            if not isinstance(parsed.get("checks"), (list, dict)) or len(parsed.get("checks") or []) < 10:
                raise ValueError(f"Incomplete checks array returned by {resp.model}")
            normalized, score_metrics = score_forensic_checks(parsed, checklist)
            return normalized, score_metrics, f"{resp.provider}/{resp.model}"
        except Exception as exc:
            last_err = exc
            time.sleep(0.8)

    raise RuntimeError(f"Agent #1 failed for {bundle['lead_id']}: {last_err}")


def _normalize_director_plan(raw_plan: dict[str, Any], forensic_json: dict[str, Any]) -> dict[str, Any]:
    tier = str(raw_plan.get("recommended_package_tier") or "GROWTH_RETAINER").strip().upper()
    if tier not in VALID_PACKAGE_TIERS:
        if "FULL" in tier or "TRANS" in tier:
            tier = "FULL_TRANSFORMATION"
        elif "PILOT" in tier or "ENTRY" in tier:
            tier = "PILOT_ENTRY"
        else:
            tier = "GROWTH_RETAINER"

    exec_diag = str(raw_plan.get("executive_diagnosis_ar") or "").strip()
    if not exec_diag:
        exec_diag = "تم رصد فجوات بصرية وخوارزمية واضحة تؤثر على التحويل والوصول العضوي للبراند في بنها."

    promise = str(raw_plan.get("persuasion_promise_ar") or "").strip()
    if not promise:
        promise = "إعادة بناء الواجهة البصرية وإطلاق ريلز احترافية متزامنة مع مسار حجز مباشر لرفع جودة الاستفسارات خلال 30 يوماً."

    outreach = str(raw_plan.get("killer_outreach_message_ar") or "").strip()
    summary = str(raw_plan.get("monthly_deliverables_summary") or "").strip()
    if not summary:
        summary = "6 ريلز + 8 بوستات هوية موحدة + تحديث البانر ومسار الحجز"

    deliverables = raw_plan.get("deliverables_breakdown")
    if not isinstance(deliverables, list):
        deliverables = []

    pillars = raw_plan.get("content_pillars_plan")
    if not isinstance(pillars, list):
        pillars = []

    script = str(raw_plan.get("spec_demo_25s_script_ar") or "").strip()

    manual_needed = raw_plan.get("manual_capture_needed_ar")
    if not isinstance(manual_needed, list):
        manual_needed = [
            f"{c['code']}: {c['title_ar']}"
            for c in forensic_json.get("checks", [])
            if c.get("status") == "UNKNOWN_NEEDS_CAPTURE"
        ][:6]

    return {
        "executive_diagnosis_ar": exec_diag,
        "recommended_package_tier": tier,
        "persuasion_promise_ar": promise,
        "killer_outreach_message_ar": outreach,
        "monthly_deliverables_summary": summary,
        "deliverables_breakdown": deliverables,
        "content_pillars_plan": pillars,
        "spec_demo_25s_script_ar": script,
        "manual_capture_needed_ar": manual_needed,
    }


def run_agent2_director(
    bundle: dict[str, Any],
    forensic_json: dict[str, Any],
    client: ModelRouterClient,
) -> tuple[dict[str, Any], str]:
    """AI Agent #2: Chief Marketing Director & Persuasion Strategist."""
    director_input = {
        "lead": bundle["context"]["lead"],
        "unified_metrics": bundle["context"]["unified_metrics"],
        "platform_metrics": bundle["context"]["platform_metrics"],
        "triage": bundle["context"]["triage"],
        "forensic_audit": {
            "scoring_summary": forensic_json["scoring_summary"],
            "pillar_breakdown": forensic_json["pillar_breakdown"],
            "visual_critique_ar": forensic_json["visual_critique_ar"],
            "data_strengths_ar": forensic_json["data_strengths_ar"],
            "gaps_and_checks": forensic_json["checks"],
        },
    }

    system_prompt = (
        "أنت AI Agent #2: مدير التسويق التنفيذي واستراتيجي الإقناع البيعي (Chief Marketing Director & Persuasion Strategist) "
        "في وكالة تسويق مصرية تعمل بالذكاء الاصطناعي وتستهدف أنشطة مدينة بنها والقليوبية.\n"
        f"{AGENCY_CAPABILITIES_BRIEF}\n\n"
        "قواعد صارمة:\n"
        "1. ابنِ خطتك بالكامل على أرقام وفجوات تقرير Agent #1 المرفق فقط. لا تخترع أرقاماً غير موجودة.\n"
        "2. اختر الباقة بذكاء حسب حجم النشاط والقوة الشرائية وعدد الفجوات الحرجة:\n"
        "   - PILOT_ENTRY: لنشاط صغير/متوسط أو بداية سريعة لإثبات النتيجة.\n"
        "   - GROWTH_RETAINER: لنشاط قوي يحتاج محتوى وريلز وهوية مستمرة شهرياً.\n"
        "   - FULL_TRANSFORMATION: لنشاط ذي قوة شرائية عالية وفجوات حرجة واسعة (هوية + ريلز + إعلانات + Tracking/Landing).\n"
        "3. رسالة الاختراق (killer_outreach_message_ar) يجب أن تكون بالعامية المصرية الراقية المهنية، جاهزة للإرسال على واتساب، وتذكر أرقامهم/ملاحظاتهم الحقيقية فوراً بدون كلام إنشائي.\n"
        "4. سكريبت الـ 25 ثانية (spec_demo_25s_script_ar) يجب أن يكون جاهزاً للتنفيذ فوراً على Video Automation Studio (مقسّم زمنياً: 0-3s Hook، 3-15s القيمة، 15-21s الإثبات/العرض، 21-25s CTA واضح) بالعامية المصرية المناسبة للنشاط.\n"
        "5. أرجع JSON صالحاً فقط بدون أي نص خارجي."
    )

    user_prompt = (
        f"بيانات العميل + التقرير الجنائي الكامل من Agent #1:\n"
        f"{json.dumps(director_input, ensure_ascii=False)}\n\n"
        "أرجع كائن JSON بهذه المفاتيح بالضبط:\n"
        "{\n"
        '  "executive_diagnosis_ar": "2-3 جمل حادة ومباشرة تشخص الوضع التسويقي والبصري بالأرقام الفعلية",\n'
        '  "recommended_package_tier": "PILOT_ENTRY | GROWTH_RETAINER | FULL_TRANSFORMATION",\n'
        '  "persuasion_promise_ar": "وعد بيعي محدد وقابل للقياس يمكن للوكالة تحقيقه فعلياً خلال 30-60 يوماً",\n'
        '  "killer_outreach_message_ar": "رسالة واتساب/DM جاهزة للإرسال بالعامية المصرية المهنية تشير لرقم حقيقي وفجوة بصرية محددة وتعرض ديمو 25 ثانية مجاني",\n'
        '  "monthly_deliverables_summary": "سطر واحد موجز (كم وكيف)، مثال: 6 ريلز + 8 بوستات هوية + بانر جديد + تركيب Meta Pixel",\n'
        '  "deliverables_breakdown": [\n'
        "    {\n"
        '      "category": "visual | video | content | ads_funnel | tracking_automation",\n'
        '      "item_ar": "اسم المخرج بوضوح",\n'
        '      "quantity_per_month": "الكمية (مثال: 6 شهرياً أو مرة واحدة في الشهر الأول)",\n'
        '      "how_executed_ar": "كيف سينفذ خطوة بخطوة بدمج AI + Human",\n'
        '      "agency_tool": "Affinity MCP | Video Automation Studio (Remotion+TTS+EBU R128) | Cavalry MCP | Meta Pixel & Landing Page",\n'
        '      "owner_role": "Graphic Designer | Junior Video Designer + AI Pipeline | AI Automation Engineer",\n'
        '      "addresses_check_codes": ["CODE_1", "CODE_2"]\n'
        "    }\n"
        "  ],\n"
        '  "content_pillars_plan": [\n'
        '    {"pillar_name_ar": "اسم الركيزة", "share_pct": 40, "example_topics_ar": ["موضوع 1", "موضوع 2"]}\n'
        "  ],\n"
        '  "spec_demo_25s_script_ar": "سكريبت 25 ثانية كامل بالعامية المصرية مقسم بالثواني مع توجيهات بصرية وصوتية",\n'
        '  "manual_capture_needed_ar": ["أي بند لا يزال UNKNOWN_NEEDS_CAPTURE يحتاج فحصاً بشرياً سريعاً"]\n'
        "}"
    )

    attempts = ["structured_json_parsing", "deep_strategy_and_outreach"]
    last_err: Exception | None = None
    for route_name in attempts:
        try:
            resp: ModelResponse = client.call_route(
                route_name=route_name,
                prompt=user_prompt,
                system_prompt=system_prompt,
                expect_json=True,
                temperature=0.25,
            )
            parsed = _extract_json_object(resp.text)
            if not parsed.get("executive_diagnosis_ar") or not parsed.get("deliverables_breakdown"):
                raise ValueError(f"Incomplete director plan from {resp.model}")
            normalized = _normalize_director_plan(parsed, forensic_json)
            return normalized, f"{resp.provider}/{resp.model}"
        except Exception as exc:
            last_err = exc
            time.sleep(0.8)

    raise RuntimeError(f"Agent #2 failed for {bundle['lead_id']}: {last_err}")


def diagnose_bundle(
    bundle: dict[str, Any],
    checklist: dict[str, Any],
    client: ModelRouterClient,
) -> dict[str, Any]:
    """Run the full Two-AI pipeline for a pre-assembled lead bundle (thread-safe, no DB calls)."""
    t0 = time.time()

    forensic_json, score_metrics, forensic_model = run_agent1_forensic(bundle, checklist, client)
    director_plan, director_model = run_agent2_director(bundle, forensic_json, client)

    return {
        "lead_id": bundle["lead_id"],
        "business_name": bundle["business_name"],
        "vertical": bundle["vertical"],
        "latest_snapshot_id": bundle["latest_snapshot_id"],
        "visual_evidence_count": len(bundle["image_files"]),
        "forensic_model": forensic_model,
        "director_model": director_model,
        "score_metrics": score_metrics,
        "forensic_json": forensic_json,
        "director_plan": director_plan,
        "bundle_context": bundle["context"],
        "elapsed_sec": round(time.time() - t0, 2),
    }


def _derive_legacy_audit_payload(result: dict[str, Any], report_id: str) -> tuple[dict[str, Any], list[tuple[str, int]]]:
    """Synthesize synchronized `audits` + `audit_gaps` payload from the Two-AI report."""
    score = float(result["score_metrics"]["ideal_readiness_score"])
    gap_score = round(max(1.0, min(10.0, (100.0 - score) / 10.0)), 2)

    ctx = result["bundle_context"]
    triage = ctx.get("triage") or {}
    metrics = ctx.get("unified_metrics") or {}
    lead = ctx.get("lead") or {}

    base_budget = float(triage.get("expected_value") or triage.get("triage_score") or 60.0) / 10.0
    if (metrics.get("active_ads_count") or 0) > 0:
        base_budget += 1.0
    if (metrics.get("google_review_count") or 0) >= 50:
        base_budget += 0.6
    budget_score = round(max(2.0, min(10.0, base_budget)), 2)

    close_score = 5.5
    if lead.get("phone"):
        close_score += 1.5
    if lead.get("website_url") or lead.get("facebook_url"):
        close_score += 1.0
    if result["score_metrics"]["critical_gaps_count"] >= 4:
        close_score += 1.0
    closeability_score = round(max(2.0, min(10.0, close_score)), 2)

    if budget_score >= 6.5 and gap_score >= 5.0:
        priority_tier = "A_IMMEDIATE_DEMO"
    elif budget_score >= 5.0 and gap_score >= 3.0:
        priority_tier = "B_NURTURE_WATCH"
    else:
        priority_tier = "C_SKIP_LOW_FIT"

    pkg = result["director_plan"]["recommended_package_tier"]
    if pkg == "FULL_TRANSFORMATION":
        track = "FULL_HYBRID_PACKAGE"
    elif pkg == "GROWTH_RETAINER":
        track = "PIPELINE_PLUS_CAVALRY_MOTION"
    else:
        track = "AFFINITY_VISUAL_REBRAND"

    # Map critical/moderate checklist items into standardized gap_catalog codes
    gap_sev: dict[str, int] = {}
    for chk in result["forensic_json"]["checks"]:
        cat_code = CHECK_TO_GAP_CATALOG.get(chk["code"])
        if not cat_code:
            continue
        if chk["status"] == "GAP_CRITICAL":
            gap_sev[cat_code] = max(gap_sev.get(cat_code, 0), 5)
        elif chk["status"] == "GAP_MODERATE":
            gap_sev[cat_code] = max(gap_sev.get(cat_code, 0), 3)

    gap_pairs = sorted(gap_sev.items(), key=lambda x: (-x[1], x[0]))

    exec_diag = result["director_plan"]["executive_diagnosis_ar"]
    killer_summary = exec_diag[:280]
    spec_concept = result["director_plan"]["spec_demo_25s_script_ar"][:350] or result["director_plan"]["persuasion_promise_ar"]

    dossier = {
        "phase2_report_id": report_id,
        "ideal_readiness_score": score,
        "recommended_package_tier": pkg,
        "monthly_deliverables_summary": result["director_plan"]["monthly_deliverables_summary"],
        "persuasion_promise_ar": result["director_plan"]["persuasion_promise_ar"],
        "opportunity_radar": {
            "gap_score": gap_score,
            "budget_score": budget_score,
            "closeability_score": closeability_score,
            "priority_tier": priority_tier,
            "recommended_arsenal_track": track,
            "killer_gap_summary": killer_summary,
            "spec_demo_concept": spec_concept,
        },
    }
    return dossier, gap_pairs


def persist_diagnosis(repo: IntelRepository, result: dict[str, Any]) -> str:
    """Persist report into `deep_diagnosis_reports` AND sync `audits` / `audit_gaps`."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lead_id = result["lead_id"]
    report_id = f"DIAG-{lead_id}-{ts}"
    sm = result["score_metrics"]
    dp = result["director_plan"]

    repo.conn.execute(
        """
        INSERT OR REPLACE INTO deep_diagnosis_reports (
            report_id, lead_id, ideal_readiness_score,
            critical_gaps_count, moderate_gaps_count, passed_checks_count, unknown_checks_count,
            visual_evidence_count, forensic_model, director_model,
            recommended_package_tier, monthly_deliverables_summary, persuasion_promise_ar,
            forensic_json, director_plan_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            report_id,
            lead_id,
            float(sm["ideal_readiness_score"]),
            int(sm["critical_gaps_count"]),
            int(sm["moderate_gaps_count"]),
            int(sm["passed_checks_count"]),
            int(sm["unknown_checks_count"]),
            int(result["visual_evidence_count"]),
            result["forensic_model"],
            result["director_model"],
            dp["recommended_package_tier"],
            dp["monthly_deliverables_summary"],
            dp["persuasion_promise_ar"],
            json.dumps(result["forensic_json"], ensure_ascii=False),
            json.dumps(dp, ensure_ascii=False),
            utc_now_iso(),
        ),
    )
    repo.conn.commit()

    # Synchronize into audits + audit_gaps + leads.status='audited'
    dossier, gap_pairs = _derive_legacy_audit_payload(result, report_id)
    audit_id = f"AUD-P2-{lead_id}-{ts}"
    repo.save_audit(
        audit_id=audit_id,
        lead_id=lead_id,
        model_used=f"{result['forensic_model']} -> {result['director_model']}",
        dossier=dossier,
        snapshot_id=result["latest_snapshot_id"],
        gap_codes=gap_pairs,
        prompt_version="v2.0.0-two-stage",
    )
    return report_id


def select_richest_leads(
    conn: sqlite3.Connection,
    limit: int,
    force: bool = False,
) -> list[str]:
    """Select Top N shortlisted leads ordered by local visual images + platform metrics + triage score."""
    skip_clause = "" if force else "AND l.lead_id NOT IN (SELECT DISTINCT lead_id FROM deep_diagnosis_reports)"
    sql = f"""
    WITH local_vis AS (
        SELECT lead_id,
               COUNT(DISTINCT local_path) AS local_visual_count
        FROM media_assets
        WHERE local_path IS NOT NULL
          AND local_path NOT LIKE 'remote:%'
          AND (
              lower(local_path) LIKE '%.jpg' OR lower(local_path) LIKE '%.jpeg'
              OR lower(local_path) LIKE '%.png' OR lower(local_path) LIKE '%.webp'
          )
        GROUP BY lead_id
    ),
    plat_cnt AS (
        SELECT lead_id, COUNT(DISTINCT platform) AS plat_count
        FROM platform_metrics_history
        GROUP BY lead_id
    ),
    latest_triage AS (
        SELECT lead_id, triage_score, selected_for_deep_collection,
               ROW_NUMBER() OVER (PARTITION BY lead_id ORDER BY computed_at DESC) rn
        FROM candidate_triage_scores
    )
    SELECT l.lead_id
    FROM leads l
    LEFT JOIN local_vis lv ON l.lead_id = lv.lead_id
    LEFT JOIN plat_cnt pc ON l.lead_id = pc.lead_id
    LEFT JOIN latest_triage lt ON l.lead_id = lt.lead_id AND lt.rn = 1
    WHERE 1=1
      {skip_clause}
    ORDER BY
        COALESCE(lt.selected_for_deep_collection, 0) DESC,
        COALESCE(lv.local_visual_count, 0) DESC,
        COALESCE(pc.plat_count, 0) DESC,
        COALESCE(lt.triage_score, 0) DESC
    LIMIT ?;
    """
    return [row[0] for row in conn.execute(sql, (limit,)).fetchall()]


def print_diagnosed_leaderboard(conn: sqlite3.Connection, limit: int = 30) -> None:
    rows = conn.execute("SELECT * FROM v_diagnosed_profiles LIMIT ?;", (limit,)).fetchall()
    print(f"\n=== v_diagnosed_profiles ({len(rows)} profiles) ===")
    for r in rows:
        print(
            f"  {r['lead_id']} | {r['business_name'][:32]:32s} | {r['vertical']:17s} | "
            f"Score={r['ideal_readiness_score']:5.1f} | "
            f"Crit={r['critical_gaps_count']:2d} Mod={r['moderate_gaps_count']:2d} "
            f"Pass={r['passed_checks_count']:2d} Unk={r['unknown_checks_count']:2d} | "
            f"Vis={r['visual_evidence_count']} | {r['recommended_package_tier']}"
        )


def main() -> None:
    ap = argparse.ArgumentParser(description="Phase 2: Two-AI Forensic + Chief Marketing Director Pipeline")
    ap.add_argument("--lead-id", type=str, help="Diagnose a single specific lead_id")
    ap.add_argument("--batch-richest", type=int, default=0, help="Diagnose Top N richest shortlisted leads")
    ap.add_argument("--batch-top", type=int, default=0, help="Alias for --batch-richest N")
    ap.add_argument("--workers", type=int, default=2, help="Concurrent workers for AI calls (default: 2)")
    ap.add_argument("--timeout", type=int, default=45, help="Per-API call timeout seconds (default: 45)")
    ap.add_argument("--force", action="store_true", help="Re-diagnose leads even if already in deep_diagnosis_reports")
    ap.add_argument("--leaderboard", action="store_true", help="Display v_diagnosed_profiles summary")
    args = ap.parse_args()

    batch_n = args.batch_richest or args.batch_top
    checklist = load_checklist()

    with IntelRepository(DB_PATH) as repo:
        target_ids: list[str] = []
        if args.lead_id:
            if not args.force:
                exists = repo.conn.execute(
                    "SELECT report_id FROM deep_diagnosis_reports WHERE lead_id = ? LIMIT 1;",
                    (args.lead_id,),
                ).fetchone()
                if exists:
                    print(f"[SKIP] {args.lead_id} already diagnosed ({exists['report_id']}). Use --force to re-run.")
                else:
                    target_ids.append(args.lead_id)
            else:
                target_ids.append(args.lead_id)
        elif batch_n > 0:
            target_ids = select_richest_leads(repo.conn, limit=batch_n, force=args.force)

        if target_ids:
            print(f"[PLAN] Preparing {len(target_ids)} lead bundles (workers={args.workers}, timeout={args.timeout}s)...")
            bundles = [assemble_lead_bundle(repo.conn, lid) for lid in target_ids]
            for b in bundles:
                print(
                    f"  - {b['lead_id']} ({b['business_name'][:35]}) | "
                    f"attached_imgs={len(b['image_files'])} {[m['filename'] for m in b['image_manifest']]}"
                )

            shared_client = ModelRouterClient(timeout_sec=args.timeout)
            successes: list[dict[str, Any]] = []
            failures: list[dict[str, str]] = []

            if args.workers <= 1 or len(bundles) == 1:
                for bundle in bundles:
                    try:
                        res = diagnose_bundle(bundle, checklist, shared_client)
                        report_id = persist_diagnosis(repo, res)
                        sm = res["score_metrics"]
                        print(
                            f"[OK] {res['lead_id']} ({report_id}) | Score={sm['ideal_readiness_score']:.1f} | "
                            f"C={sm['critical_gaps_count']} M={sm['moderate_gaps_count']} P={sm['passed_checks_count']} U={sm['unknown_checks_count']} | "
                            f"Pkg={res['director_plan']['recommended_package_tier']} | "
                            f"A1={res['forensic_model']} | A2={res['director_model']} | {res['elapsed_sec']}s",
                            flush=True,
                        )
                        successes.append(res)
                    except Exception as exc:
                        print(f"[ERR] {bundle['lead_id']}: {exc}", flush=True)
                        failures.append({"lead_id": bundle["lead_id"], "error": str(exc)})
            else:
                with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
                    future_map = {
                        pool.submit(diagnose_bundle, bundle, checklist, shared_client): bundle
                        for bundle in bundles
                    }
                    for fut in concurrent.futures.as_completed(future_map):
                        bundle = future_map[fut]
                        try:
                            res = fut.result()
                            report_id = persist_diagnosis(repo, res)
                            sm = res["score_metrics"]
                            print(
                                f"[OK] {res['lead_id']} ({report_id}) | Score={sm['ideal_readiness_score']:.1f} | "
                                f"C={sm['critical_gaps_count']} M={sm['moderate_gaps_count']} P={sm['passed_checks_count']} U={sm['unknown_checks_count']} | "
                                f"Pkg={res['director_plan']['recommended_package_tier']} | "
                                f"A1={res['forensic_model']} | A2={res['director_model']} | {res['elapsed_sec']}s",
                                flush=True,
                            )
                            successes.append(res)
                        except Exception as exc:
                            print(f"[ERR] {bundle['lead_id']}: {exc}", flush=True)
                            failures.append({"lead_id": bundle["lead_id"], "error": str(exc)})

            print(
                f"\n[SUMMARY] Completed: {len(successes)}/{len(bundles)} | Failures: {len(failures)}",
                flush=True,
            )
            if failures:
                print("[FAILURES]", json.dumps(failures, ensure_ascii=False, indent=2))

        if args.leaderboard or not target_ids:
            print_diagnosed_leaderboard(repo.conn, limit=30)


if __name__ == "__main__":
    main()
