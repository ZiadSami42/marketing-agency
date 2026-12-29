#!/usr/bin/env python3
"""Official Google Places API (New) Collector — pulls reviews text, photos metadata, hours, and pricing."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.core.env_loader import get_key_pool
from src.db.repository import IntelRepository

PLACES_SEARCH_TEXT_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = ",".join([
    "places.id",
    "places.displayName",
    "places.formattedAddress",
    "places.rating",
    "places.userRatingCount",
    "places.priceLevel",
    "places.websiteUri",
    "places.internationalPhoneNumber",
    "places.googleMapsUri",
    "places.reviews",
    "places.photos",
])


def search_place_new(text_query: str, max_results: int = 3) -> dict[str, Any]:
    keys = get_key_pool(["GOOGLE_PLACES_API_KEY", "GOOGLE_MAPS_DEMO_KEY"])
    if not keys:
        raise RuntimeError("GOOGLE_PLACES_API_KEY / GOOGLE_MAPS_DEMO_KEY missing from .env")

    payload = {
        "textQuery": text_query,
        "languageCode": "ar",
        "regionCode": "EG",
        "pageSize": max_results,
    }
    req = urllib.request.Request(
        PLACES_SEARCH_TEXT_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": keys[0],
            "X-Goog-FieldMask": FIELD_MASK,
            "User-Agent": "AgencyIntelBot/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return {"ok": True, "http_status": resp.status, "payload": json.loads(resp.read().decode("utf-8"))}
    except urllib.error.HTTPError as e:
        return {"ok": False, "http_status": e.code, "error": e.read().decode("utf-8", errors="ignore")[:500]}


def enrich_lead_with_places(lead_id: str, repo: IntelRepository) -> dict[str, Any]:
    row = repo.conn.execute("SELECT * FROM leads WHERE lead_id = ?;", (lead_id,)).fetchone()
    if not row:
        raise KeyError(f"Lead not found: {lead_id}")

    query = f"{row['business_name']} بنها القليوبية"
    res = search_place_new(query, max_results=1)
    snap_id = f"SNAP-GPL-{lead_id}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"

    if not res["ok"]:
        repo.record_snapshot(
            snapshot_id=snap_id,
            lead_id=lead_id,
            tier="tier1_auto",
            source_name="google_places_api_new",
            raw_payload=res,
            http_status=res["http_status"],
            degradation_note=res["error"][:250],
        )
        return {"lead_id": lead_id, "ok": False, "http_status": res["http_status"], "error": res["error"]}

    places = res["payload"].get("places") or []
    if not places:
        return {"lead_id": lead_id, "ok": True, "matched": False}

    p = places[0]
    reviews = p.get("reviews") or []
    photos = p.get("photos") or []

    repo.record_snapshot(
        snapshot_id=snap_id,
        lead_id=lead_id,
        tier="tier1_auto",
        source_name="google_places_api_new",
        raw_payload=p,
        http_status=200,
    )
    repo.record_metrics(
        lead_id=lead_id,
        snapshot_id=snap_id,
        metrics={
            "google_rating": p.get("rating"),
            "google_review_count": p.get("userRatingCount"),
            "confidence_flag": "verified",
        },
    )
    for idx, ph in enumerate(photos[:3], start=1):
        ph_name = ph.get("name")
        if ph_name:
            repo.conn.execute(
                """
                INSERT OR REPLACE INTO media_assets (
                    asset_id, lead_id, snapshot_id, asset_type, source_url, local_path, metadata_json
                ) VALUES (?, ?, ?, 'website_hero', ?, ?, ?);
                """,
                (
                    f"ASSET-GPL-{lead_id}-{idx}",
                    lead_id,
                    snap_id,
                    f"https://places.googleapis.com/v1/{ph_name}/media?maxWidthPx=1200",
                    f"remote:{ph_name}",
                    json.dumps({"widthPx": ph.get("widthPx"), "heightPx": ph.get("heightPx")}, ensure_ascii=False),
                ),
            )
    repo.conn.commit()
    return {
        "lead_id": lead_id,
        "ok": True,
        "matched": True,
        "rating": p.get("rating"),
        "reviews_count": p.get("userRatingCount"),
        "reviews_text_pulled": len(reviews),
        "photos_pulled": len(photos),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Official Google Places API (New) Collector")
    ap.add_argument("--test-query", type=str, help="Test Google Places API key")
    ap.add_argument("--lead-id", type=str, help="Enrich a specific lead_id with reviews & photos")
    args = ap.parse_args()

    if args.test_query:
        res = search_place_new(args.test_query, max_results=2)
        if res["ok"]:
            places = res["payload"].get("places") or []
            print(f"[PASS] Google Places API OK | places={len(places)}")
            for p in places:
                print(
                    f"  - {(p.get('displayName') or {}).get('text')} | "
                    f"rating={p.get('rating')} ({p.get('userRatingCount')}) | "
                    f"reviews={len(p.get('reviews') or [])} | photos={len(p.get('photos') or [])}"
                )
        else:
            print(f"[BLOCKED] Google Places API HTTP {res['http_status']}: {res['error']}")
    if args.lead_id:
        with IntelRepository() as repo:
            print(json.dumps(enrich_lead_with_places(args.lead_id, repo), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
