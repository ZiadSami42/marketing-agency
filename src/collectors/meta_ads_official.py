#!/usr/bin/env python3
"""Official Meta Ad Library Graph API Collector (uses META_AD_LIBRARY_TOKEN)."""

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

META_ADS_ARCHIVE_URL = "https://graph.facebook.com/v21.0/ads_archive"
FIELDS = "id,ad_creation_time,ad_delivery_start_time,page_id,page_name,ad_creative_bodies,ad_creative_link_titles,ad_snapshot_url,publisher_platforms"


def query_meta_ads_official(search_term: str, country: str = "EG", limit: int = 25) -> dict[str, Any]:
    tokens = get_key_pool(["META_AD_LIBRARY_TOKEN"])
    if not tokens:
        raise RuntimeError("META_AD_LIBRARY_TOKEN missing from .env")

    params = {
        "access_token": tokens[0],
        "ad_reached_countries": json.dumps([country]),
        "ad_active_status": "ACTIVE",
        "ad_type": "ALL",
        "search_terms": search_term,
        "fields": FIELDS,
        "limit": limit,
    }
    url = f"{META_ADS_ARCHIVE_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "AgencyIntelBot/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return {"ok": True, "http_status": resp.status, "payload": json.loads(resp.read().decode("utf-8"))}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        return {"ok": False, "http_status": e.code, "error": body[:500]}


def _longest_days(ads: list[dict[str, Any]]) -> int | None:
    now = datetime.now(timezone.utc)
    max_days: int | None = None
    for ad in ads:
        raw = ad.get("ad_delivery_start_time") or ad.get("ad_creation_time")
        if not raw:
            continue
        for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(raw[:24], fmt)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                days = max(0, (now - dt).days)
                max_days = days if max_days is None else max(max_days, days)
                break
            except ValueError:
                continue
    return max_days


def collect_meta_ads_for_lead(lead_id: str, repo: IntelRepository, limit: int = 25) -> dict[str, Any]:
    row = repo.conn.execute("SELECT lead_id, business_name FROM leads WHERE lead_id = ?;", (lead_id,)).fetchone()
    if not row:
        raise KeyError(f"Lead not found: {lead_id}")

    # Clean short search term (first 45 chars before dashes/pipes)
    term = row["business_name"].split(" - ")[0].split("|")[0].strip()[:45]
    res = query_meta_ads_official(term, limit=limit)
    snap_id = f"SNAP-MADS-{lead_id}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"

    if not res["ok"]:
        repo.record_snapshot(
            snapshot_id=snap_id,
            lead_id=lead_id,
            tier="tier2_ad_library",
            source_name="meta_ads_official_api",
            raw_payload=res,
            http_status=res["http_status"],
            degradation_note=res["error"][:250],
        )
        return {"lead_id": lead_id, "ok": False, "http_status": res["http_status"], "error": res["error"]}

    ads = res["payload"].get("data") or []
    longest = _longest_days(ads)
    repo.record_snapshot(
        snapshot_id=snap_id,
        lead_id=lead_id,
        tier="tier2_ad_library",
        source_name="meta_ads_official_api",
        raw_payload={"search_term": term, "count": len(ads), "ads": ads},
        http_status=200,
    )
    repo.record_metrics(
        lead_id=lead_id,
        snapshot_id=snap_id,
        metrics={
            "active_ads_count": len(ads),
            "longest_active_ad_days": longest,
            "confidence_flag": "verified",
        },
    )
    return {"lead_id": lead_id, "ok": True, "active_ads_count": len(ads), "longest_active_ad_days": longest}


def main() -> None:
    ap = argparse.ArgumentParser(description="Official Meta Ad Library API Collector")
    ap.add_argument("--test-query", type=str, help="Quick API token test query")
    ap.add_argument("--lead-id", type=str, help="Collect official Meta Ads for a lead_id")
    args = ap.parse_args()

    if args.test_query:
        res = query_meta_ads_official(args.test_query, limit=5)
        if res["ok"]:
            ads = res["payload"].get("data") or []
            print(f"[PASS] Meta Ad Library API OK | ads_found={len(ads)}")
            for a in ads[:3]:
                print(f"  - {a.get('page_name')} | start={a.get('ad_delivery_start_time')} | platforms={a.get('publisher_platforms')}")
        else:
            print(f"[BLOCKED] Meta Ad Library API HTTP {res['http_status']}: {res['error']}")
    if args.lead_id:
        with IntelRepository() as repo:
            print(json.dumps(collect_meta_ads_for_lead(args.lead_id, repo), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
