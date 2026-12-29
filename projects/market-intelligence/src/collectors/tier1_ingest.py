#!/usr/bin/env python3
"""Tier 1 & Tier 2 Lead Ingestion CLI (CSV + Search-Grounded Discovery + Website Inspection)."""

from __future__ import annotations

import argparse
import csv
import json
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.collectors.website_inspector import inspect_website
from src.db.repository import IntelRepository

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# Banha, Qalyubia bounding box (south, west, north, east)
BANHA_BBOX = "30.4300,31.1500,30.4950,31.2250"

OSM_VERTICAL_FILTERS: dict[str, str] = {
    "dental_aesthetics": '["amenity"~"dentist|clinic"]',
    "medical_clinic": '["amenity"~"clinic|hospital|doctors"]',
    "real_estate": '["office"="estate_agent"]',
    "education_academy": '["amenity"~"college|school|language_school|training"]',
    "restaurant_cafe": '["amenity"~"restaurant|cafe"]',
}

VERTICAL_PREFIX = {
    "medical_clinic": "MED",
    "dental_aesthetics": "DEN",
    "real_estate": "EST",
    "education_academy": "EDU",
    "retail_showroom": "RET",
    "restaurant_cafe": "FNB",
    "b2b_industrial": "B2B",
    "other": "OTH",
}


def _to_int(val: Any) -> int | None:
    if val is None or str(val).strip() == "":
        return None
    try:
        return int(float(str(val).strip()))
    except ValueError:
        return None


def _to_float(val: Any) -> float | None:
    if val is None or str(val).strip() == "":
        return None
    try:
        return float(str(val).strip())
    except ValueError:
        return None


def _to_bool_int(val: Any) -> int | None:
    if val is None or str(val).strip() == "":
        return None
    s = str(val).strip().lower()
    if s in ("1", "true", "yes", "نعم"):
        return 1
    if s in ("0", "false", "no", "لا"):
        return 0
    return None


def _make_snapshot_id(prefix: str) -> str:
    return f"SNAP-{prefix}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"


def _make_lead_id(repo: IntelRepository, vertical: str, city_code: str = "BNH") -> str:
    v_code = VERTICAL_PREFIX.get(vertical, "OTH")
    row = repo.conn.execute(
        "SELECT COUNT(*) FROM leads WHERE lead_id LIKE ?;",
        (f"{city_code}-{v_code}-%",),
    ).fetchone()
    seq = (row[0] if row else 0) + 1
    return f"{city_code}-{v_code}-{seq:03d}"


def ingest_csv(
    csv_path: Path,
    repo: IntelRepository,
    do_inspect_websites: bool = False,
) -> int:
    """Ingest leads from a CSV into agency_intel.db + raw WORM snapshots."""
    count = 0
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = (row.get("business_name") or "").strip()
            if not name or name.startswith("مثال"):
                continue

            vertical = (row.get("vertical") or "other").strip() or "other"
            lead_id = (row.get("lead_id") or "").strip() or _make_lead_id(repo, vertical)
            social_url = (row.get("social_url") or "").strip() or None
            fb_url = (row.get("facebook_url") or "").strip() or (
                social_url if social_url and "facebook.com" in social_url.lower() else None
            )
            ig_url = (row.get("instagram_url") or "").strip() or (
                social_url if social_url and "instagram.com" in social_url.lower() else None
            )
            website_url = (row.get("website_url") or "").strip() or None

            repo.upsert_lead({
                "lead_id": lead_id,
                "business_name": name,
                "vertical": vertical,
                "city": (row.get("city") or "بنها").strip() or "بنها",
                "city_area": (row.get("city_area") or "").strip() or None,
                "google_maps_url": (row.get("google_maps_url") or "").strip() or None,
                "website_url": website_url,
                "facebook_url": fb_url,
                "instagram_url": ig_url,
                "phone": (row.get("phone") or "").strip() or None,
                "status": (row.get("status") or "discovered").strip() or "discovered",
            })

            snap_id = _make_snapshot_id("CSV")
            repo.record_snapshot(
                snapshot_id=snap_id,
                lead_id=lead_id,
                tier="tier1_auto",
                source_name="csv_import",
                raw_payload=row,
            )

            has_pixel = _to_bool_int(row.get("has_pixel"))
            if do_inspect_websites and website_url:
                web_data = inspect_website(website_url)
                web_snap = _make_snapshot_id("WEB")
                repo.record_snapshot(
                    snapshot_id=web_snap,
                    lead_id=lead_id,
                    tier="tier1_auto",
                    source_name="website_fetch",
                    raw_payload=web_data,
                    http_status=web_data.get("http_status"),
                    degradation_note=web_data.get("degradation_note"),
                )
                if web_data.get("http_status") == 200:
                    has_pixel = 1 if web_data.get("has_tracking_pixel") else 0
                    socials = web_data.get("social_links") or {}
                    repo.upsert_lead({
                        "lead_id": lead_id,
                        "business_name": name,
                        "vertical": vertical,
                        "facebook_url": socials.get("facebook"),
                        "instagram_url": socials.get("instagram"),
                        "tiktok_url": socials.get("tiktok"),
                        "youtube_url": socials.get("youtube"),
                        "phone": (web_data.get("phones_found") or [None])[0],
                    })

            repo.record_metrics(
                lead_id=lead_id,
                snapshot_id=snap_id,
                metrics={
                    "google_rating": _to_float(row.get("google_rating")),
                    "google_review_count": _to_int(row.get("google_review_count")),
                    "active_ads_count": _to_int(row.get("active_ads_count")),
                    "longest_active_ad_days": _to_int(row.get("longest_ad_days")),
                    "has_tracking_pixel": has_pixel,
                    "confidence_flag": "verified" if row.get("google_maps_url") else "proxy",
                },
            )
            count += 1
    return count


def discover_via_osm_banha(
    vertical: str,
    limit: int,
    repo: IntelRepository,
    do_inspect_websites: bool = False,
) -> int:
    """Query official OpenStreetMap Overpass API for real public businesses in Banha."""
    tag_filter = OSM_VERTICAL_FILTERS.get(vertical, '["amenity"~"clinic|dentist|doctors"]')
    ql = (
        f"[out:json][timeout:25];"
        f"(node{tag_filter}({BANHA_BBOX});way{tag_filter}({BANHA_BBOX}););"
        f"out center {limit * 3};"
    )
    body = urllib.parse.urlencode({"data": ql}).encode("utf-8")
    req = urllib.request.Request(
        OVERPASS_URL,
        data=body,
        headers={"User-Agent": "AgencyIntelBot/1.0 (+https://marketing-agency.local)"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    ingested = 0
    for elem in data.get("elements", []):
        if ingested >= limit:
            break
        tags = elem.get("tags") or {}
        name = (tags.get("name:ar") or tags.get("name") or tags.get("name:en") or "").strip()
        if not name:
            continue

        osm_id = f"osm:{elem.get('type')}/{elem.get('id')}"
        existing = repo.conn.execute(
            "SELECT lead_id FROM leads WHERE google_place_id = ?;", (osm_id,)
        ).fetchone()
        lead_id = existing["lead_id"] if existing else _make_lead_id(repo, vertical)

        website_url = (tags.get("website") or tags.get("contact:website") or "").strip() or None
        fb_url = (tags.get("contact:facebook") or "").strip() or None
        ig_url = (tags.get("contact:instagram") or "").strip() or None
        phone = (tags.get("phone") or tags.get("contact:phone") or "").strip() or None
        lat = elem.get("lat") or (elem.get("center") or {}).get("lat")
        lon = elem.get("lon") or (elem.get("center") or {}).get("lon")
        maps_url = f"https://www.google.com/maps/search/?api=1&query={lat},{lon}" if lat and lon else None

        repo.upsert_lead({
            "lead_id": lead_id,
            "business_name": name,
            "vertical": vertical,
            "city": "بنها",
            "city_area": (tags.get("addr:street") or tags.get("addr:suburb") or "").strip() or None,
            "google_place_id": osm_id,
            "google_maps_url": maps_url,
            "website_url": website_url,
            "facebook_url": fb_url,
            "instagram_url": ig_url,
            "phone": phone,
            "status": "discovered",
        })
        snap_id = _make_snapshot_id(f"OSM{ingested + 1}")
        repo.record_snapshot(
            snapshot_id=snap_id,
            lead_id=lead_id,
            tier="tier1_auto",
            source_name="osm_overpass_api",
            raw_payload=elem,
            http_status=200,
        )
        has_pixel = None
        if do_inspect_websites and website_url:
            web_data = inspect_website(website_url)
            repo.record_snapshot(
                snapshot_id=_make_snapshot_id(f"WEB{ingested + 1}"),
                lead_id=lead_id,
                tier="tier1_auto",
                source_name="website_fetch",
                raw_payload=web_data,
                http_status=web_data.get("http_status"),
                degradation_note=web_data.get("degradation_note"),
            )
            if web_data.get("http_status") == 200:
                has_pixel = 1 if web_data.get("has_tracking_pixel") else 0

        repo.record_metrics(
            lead_id=lead_id,
            snapshot_id=snap_id,
            metrics={"has_tracking_pixel": has_pixel, "confidence_flag": "verified"},
        )
        ingested += 1
    return ingested


def print_summary(repo: IntelRepository) -> None:
    rows = repo.conn.execute(
        """
        SELECT vertical, status, COUNT(*) AS cnt
        FROM leads
        GROUP BY vertical, status
        ORDER BY cnt DESC;
        """
    ).fetchall()
    total = repo.conn.execute("SELECT COUNT(*) FROM leads;").fetchone()[0]
    snaps = repo.conn.execute("SELECT COUNT(*) FROM snapshots;").fetchone()[0]
    print(f"=== Agency Intel DB Summary ===\nTotal Leads: {total} | Total Snapshots: {snaps}")
    for r in rows:
        print(f"  - {r['vertical']} | {r['status']}: {r['cnt']}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Tier 1 & Tier 2 Lead Ingestion CLI")
    ap.add_argument("--csv", type=Path, help="Path to CSV file to ingest")
    ap.add_argument("--discover-osm-banha", action="store_true", help="Discover real Banha leads via OpenStreetMap Overpass API")
    ap.add_argument("--vertical", type=str, default="dental_aesthetics", help="Vertical tag for --discover-osm-banha")
    ap.add_argument("--limit", type=int, default=10, help="Max leads to ingest from OSM discovery")
    ap.add_argument("--inspect-websites", action="store_true", help="Politely fetch website_url for Pixel/Social signals")
    ap.add_argument("--summary", action="store_true", help="Print database summary")
    args = ap.parse_args()

    with IntelRepository() as repo:
        if args.csv:
            n = ingest_csv(args.csv, repo, do_inspect_websites=args.inspect_websites)
            print(f"[OK] Ingested {n} leads from {args.csv}")
        if args.discover_osm_banha:
            n = discover_via_osm_banha(args.vertical, args.limit, repo, do_inspect_websites=args.inspect_websites)
            print(f"[OK] Discovered & ingested {n} real Banha leads ({args.vertical}) via OSM Overpass API")
        if args.summary or (not args.csv and not args.discover_osm_banha):
            print_summary(repo)


if __name__ == "__main__":
    main()
