#!/usr/bin/env python3
"""Apify Collector: Cost-guarded API client for Meta Ad Library, Facebook, Instagram, and TikTok."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.core.env_loader import get_key_pool
from src.db.repository import IntelRepository

APIFY_BASE = "https://api.apify.com/v2"

ACTORS = {
    "meta_ads": "apify~facebook-ads-scraper",
    "fb_page": "apify~facebook-pages-scraper",
    "instagram": "apify~instagram-profile-scraper",
    "tiktok": "clockworks~tiktok-profile-scraper",
}


def _get_apify_token() -> str:
    keys = get_key_pool(["APIFY_API_KEY", "APIFY_API_TOKEN"])
    if not keys:
        raise RuntimeError("APIFY_API_KEY / APIFY_API_TOKEN missing from .env")
    return keys[0]


def check_account() -> dict[str, Any]:
    token = _get_apify_token()
    req = urllib.request.Request(
        f"{APIFY_BASE}/users/me?token={urllib.parse.quote(token)}",
        headers={"User-Agent": "AgencyIntelBot/1.0"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    user = data.get("data") or {}
    return {
        "username": user.get("username"),
        "plan": (user.get("plan") or {}).get("id"),
        "monthly_usage_usd_limit": (user.get("plan") or {}).get("maxMonthlyUsageUsd"),
    }


def run_actor_sync(actor_key: str, actor_input: dict[str, Any], timeout_sec: int = 120) -> list[dict[str, Any]]:
    token = _get_apify_token()
    actor_id = ACTORS[actor_key]
    url = f"{APIFY_BASE}/acts/{actor_id}/run-sync-get-dataset-items?token={urllib.parse.quote(token)}&timeout={timeout_sec}"
    req = urllib.request.Request(
        url,
        data=json.dumps(actor_input).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "AgencyIntelBot/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec + 15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _compute_longest_ad_days(items: list[dict[str, Any]]) -> int | None:
    now = datetime.now(timezone.utc)
    max_days: int | None = None
    for ad in items:
        start_raw = ad.get("startDate") or ad.get("startDateFormatted") or ad.get("start_date")
        if not start_raw:
            continue
        dt: datetime | None = None
        if isinstance(start_raw, (int, float)):
            dt = datetime.fromtimestamp(start_raw, tz=timezone.utc)
        elif isinstance(start_raw, str):
            for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d"):
                try:
                    dt = datetime.strptime(start_raw[:26], fmt).replace(tzinfo=timezone.utc)
                    break
                except ValueError:
                    continue
        if dt:
            days = max(0, (now - dt).days)
            max_days = days if max_days is None else max(max_days, days)
    return max_days


def collect_meta_ads_for_lead(lead_id: str, repo: IntelRepository, max_ads: int = 10) -> dict[str, Any]:
    row = repo.conn.execute("SELECT * FROM leads WHERE lead_id = ?;", (lead_id,)).fetchone()
    if not row:
        raise KeyError(f"Lead not found: {lead_id}")

    fb_url = row["facebook_url"]
    if fb_url:
        start_urls = [{"url": fb_url}]
    else:
        q = urllib.parse.quote(row["business_name"])
        start_urls = [{"url": f"https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=EG&q={q}"}]

    items = run_actor_sync("meta_ads", {"startUrls": start_urls, "resultsLimit": max_ads})
    active_count = len(items)
    longest_days = _compute_longest_ad_days(items)

    snap_id = f"SNAP-ADS-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    repo.record_snapshot(
        snapshot_id=snap_id,
        lead_id=lead_id,
        tier="tier2_ad_library",
        source_name="apify_meta_ads",
        raw_payload={"start_urls": start_urls, "count": active_count, "items": items},
        http_status=200,
    )
    repo.record_metrics(
        lead_id=lead_id,
        snapshot_id=snap_id,
        metrics={
            "active_ads_count": active_count,
            "longest_active_ad_days": longest_days,
            "confidence_flag": "verified",
        },
    )
    return {"lead_id": lead_id, "active_ads_count": active_count, "longest_active_ad_days": longest_days}


def collect_fb_page_for_lead(lead_id: str, repo: IntelRepository) -> dict[str, Any]:
    row = repo.conn.execute("SELECT * FROM leads WHERE lead_id = ?;", (lead_id,)).fetchone()
    if not row or not row["facebook_url"]:
        raise ValueError(f"Lead {lead_id} has no facebook_url")

    items = run_actor_sync("fb_page", {"startUrls": [{"url": row["facebook_url"]}]})
    page = items[0] if items else {}
    snap_id = f"SNAP-FBP-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    repo.record_snapshot(
        snapshot_id=snap_id,
        lead_id=lead_id,
        tier="tier2_ad_library",
        source_name="apify_fb_page",
        raw_payload=page,
        http_status=200,
    )
    cover = page.get("coverPhotoUrl") or page.get("coverPhoto")
    if isinstance(cover, str) and cover.startswith("http"):
        repo.conn.execute(
            """
            INSERT OR REPLACE INTO media_assets (
                asset_id, lead_id, snapshot_id, asset_type, source_url, local_path, metadata_json
            ) VALUES (?, ?, ?, 'cover_banner', ?, ?, ?);
            """,
            (
                f"ASSET-FBC-{lead_id}",
                lead_id,
                snap_id,
                cover,
                f"remote:{cover}",
                json.dumps({"likes": page.get("likes"), "followers": page.get("followers"), "categories": page.get("categories")}, ensure_ascii=False),
            ),
        )
        repo.conn.commit()
    return {"lead_id": lead_id, "likes": page.get("likes"), "followers": page.get("followers"), "has_cover": bool(cover)}


def collect_tiktok_for_lead(lead_id: str, repo: IntelRepository, max_videos: int = 5) -> dict[str, Any]:
    row = repo.conn.execute("SELECT * FROM leads WHERE lead_id = ?;", (lead_id,)).fetchone()
    if not row or not row["tiktok_url"]:
        raise ValueError(f"Lead {lead_id} has no tiktok_url")

    m = row["tiktok_url"].rstrip("/").split("/")[-1].lstrip("@")
    items = run_actor_sync("tiktok", {"profiles": [m], "resultsPerPage": max_videos})
    snap_id = f"SNAP-TT-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    repo.record_snapshot(
        snapshot_id=snap_id,
        lead_id=lead_id,
        tier="tier2_ad_library",
        source_name="apify_tiktok",
        raw_payload={"handle": m, "count": len(items), "items": items},
        http_status=200,
    )
    for idx, vid in enumerate(items[:max_videos], start=1):
        v_url = vid.get("webVideoUrl") or vid.get("videoUrl")
        if v_url:
            repo.conn.execute(
                """
                INSERT OR REPLACE INTO media_assets (
                    asset_id, lead_id, snapshot_id, asset_type, source_url, local_path, duration_sec, metadata_json
                ) VALUES (?, ?, ?, 'reel_video', ?, ?, ?, ?);
                """,
                (
                    f"ASSET-TT-{lead_id}-{idx}",
                    lead_id,
                    snap_id,
                    v_url,
                    f"remote:{v_url}",
                    (vid.get("videoMeta") or {}).get("duration"),
                    json.dumps({"playCount": vid.get("playCount"), "diggCount": vid.get("diggCount"), "text": str(vid.get("text") or "")[:200]}, ensure_ascii=False),
                ),
            )
    repo.conn.commit()
    return {"lead_id": lead_id, "handle": m, "videos_collected": len(items)}


def main() -> None:
    ap = argparse.ArgumentParser(description="Apify Multi-Platform Collector (Meta Ads / FB / IG / TikTok)")
    ap.add_argument("--check-account", action="store_true", help="Verify Apify token and plan")
    ap.add_argument("--meta-ads-lead", type=str, help="Collect active Meta Ads for a lead_id")
    ap.add_argument("--fb-page-lead", type=str, help="Collect Facebook Page profile & cover banner for a lead_id")
    ap.add_argument("--tiktok-lead", type=str, help="Collect recent TikTok reels for a lead_id")
    ap.add_argument("--max-ads", type=int, default=10, help="Cost guard cap per lead")
    args = ap.parse_args()

    if args.check_account:
        print(json.dumps(check_account(), ensure_ascii=False, indent=2))
    with IntelRepository() as repo:
        if args.meta_ads_lead:
            print(json.dumps(collect_meta_ads_for_lead(args.meta_ads_lead, repo, max_ads=args.max_ads), ensure_ascii=False, indent=2))
        if args.fb_page_lead:
            print(json.dumps(collect_fb_page_for_lead(args.fb_page_lead, repo), ensure_ascii=False, indent=2))
        if args.tiktok_lead:
            print(json.dumps(collect_tiktok_for_lead(args.tiktok_lead, repo), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
