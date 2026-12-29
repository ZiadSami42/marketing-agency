#!/usr/bin/env python3
"""Serper.dev Collector: Google Maps discovery in Banha + multi-platform social/directory enrichment."""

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

from src.collectors.tier1_ingest import _make_lead_id
from src.collectors.website_inspector import inspect_website
from src.core.env_loader import get_key_pool
from src.db.repository import IntelRepository

SERPER_MAPS_URL = "https://google.serper.dev/maps"
SERPER_SEARCH_URL = "https://google.serper.dev/search"


def _serper_post(url: str, payload: dict[str, Any], api_key: str, timeout_sec: int = 20) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "X-API-KEY": api_key,
            "Content-Type": "application/json",
            "User-Agent": "AgencyIntelBot/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _snap_id(prefix: str, idx: int) -> str:
    return f"SNAP-{prefix}{idx}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"


def collect_maps_banha(
    query: str,
    vertical: str,
    limit: int,
    repo: IntelRepository,
    do_inspect_websites: bool = False,
) -> list[str]:
    """Discover real private commercial leads in Banha via Serper Google Maps API."""
    keys = get_key_pool(["SERPER_API_KEY"])
    if not keys:
        raise RuntimeError("SERPER_API_KEY missing from .env")

    data = _serper_post(
        SERPER_MAPS_URL,
        {"q": query, "gl": "eg", "hl": "ar", "num": min(limit, 20)},
        keys[0],
    )
    places = data.get("places") or []
    lead_ids: list[str] = []

    for idx, p in enumerate(places[:limit], start=1):
        name = (p.get("title") or "").strip()
        if not name:
            continue

        cid = str(p.get("cid") or p.get("placeId") or "").strip()
        place_key = f"serper_cid:{cid}" if cid else None
        existing = (
            repo.conn.execute("SELECT lead_id FROM leads WHERE google_place_id = ?;", (place_key,)).fetchone()
            if place_key
            else None
        )
        lead_id = existing["lead_id"] if existing else _make_lead_id(repo, vertical)

        lat, lon = p.get("latitude"), p.get("longitude")
        maps_url = (
            f"https://www.google.com/maps/place/?q=place_id:{p['placeId']}"
            if p.get("placeId")
            else (f"https://www.google.com/maps/search/?api=1&query={lat},{lon}" if lat and lon else None)
        )
        website = (p.get("website") or "").strip() or None
        fb_url = website if website and "facebook.com" in website.lower() else None
        ig_url = website if website and "instagram.com" in website.lower() else None
        clean_website = None if (fb_url or ig_url) else website

        repo.upsert_lead({
            "lead_id": lead_id,
            "business_name": name,
            "vertical": vertical,
            "city": "بنها",
            "city_area": (p.get("address") or "").strip() or None,
            "google_place_id": place_key,
            "google_maps_url": maps_url,
            "website_url": clean_website,
            "facebook_url": fb_url,
            "instagram_url": ig_url,
            "phone": (p.get("phoneNumber") or "").strip() or None,
            "status": "discovered",
        })

        snap = _snap_id("SMAP", idx)
        repo.record_snapshot(
            snapshot_id=snap,
            lead_id=lead_id,
            tier="tier1_auto",
            source_name="serper_google_maps",
            raw_payload={"query": query, "place": p},
            http_status=200,
        )

        has_pixel = None
        if do_inspect_websites and clean_website:
            web_data = inspect_website(clean_website)
            repo.record_snapshot(
                snapshot_id=_snap_id("WEB", idx),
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
                })

        repo.record_metrics(
            lead_id=lead_id,
            snapshot_id=snap,
            metrics={
                "google_rating": p.get("rating"),
                "google_review_count": p.get("ratingCount"),
                "has_tracking_pixel": has_pixel,
                "confidence_flag": "verified",
            },
        )
        lead_ids.append(lead_id)
    return lead_ids


def enrich_lead_footprint(lead_id: str, repo: IntelRepository) -> dict[str, Any]:
    """Find Facebook, Instagram, TikTok, YouTube, Vezeeta, Aqarmap, Wuzzuf links for a lead via 1 Serper query."""
    keys = get_key_pool(["SERPER_API_KEY"])
    if not keys:
        raise RuntimeError("SERPER_API_KEY missing from .env")

    row = repo.conn.execute("SELECT * FROM leads WHERE lead_id = ?;", (lead_id,)).fetchone()
    if not row:
        raise KeyError(f"Lead not found: {lead_id}")

    query = f'"{row["business_name"]}" بنها (facebook OR instagram OR tiktok OR youtube OR vezeeta OR aqarmap OR wuzzuf OR yellowpages)'
    data = _serper_post(SERPER_SEARCH_URL, {"q": query, "gl": "eg", "hl": "ar", "num": 10}, keys[0])
    organic = data.get("organic") or []

    found: dict[str, Any] = {
        "facebook": row["facebook_url"],
        "instagram": row["instagram_url"],
        "tiktok": row["tiktok_url"],
        "youtube": row["youtube_url"],
        "directories": [],
        "hiring_signals": False,
    }

    for item in organic:
        link = (item.get("link") or "").strip()
        low = link.lower()
        if "facebook.com/" in low and not found["facebook"]:
            found["facebook"] = link
        elif "instagram.com/" in low and not found["instagram"]:
            found["instagram"] = link
        elif "tiktok.com/" in low and not found["tiktok"]:
            found["tiktok"] = link
        elif ("youtube.com/" in low or "youtu.be/" in low) and not found["youtube"]:
            found["youtube"] = link
        elif any(d in low for d in ("vezeeta.com", "clinido.com", "aqarmap.com", "propertyfinder", "elmenus.com", "yellowpages.com.eg", "dubizzle.com.eg")):
            found["directories"].append({"title": item.get("title"), "link": link, "snippet": item.get("snippet")})
        elif any(j in low for j in ("wuzzuf.net", "forasna.com", "linkedin.com/jobs")):
            found["hiring_signals"] = True

    repo.upsert_lead({
        "lead_id": lead_id,
        "business_name": row["business_name"],
        "vertical": row["vertical"],
        "facebook_url": found["facebook"],
        "instagram_url": found["instagram"],
        "tiktok_url": found["tiktok"],
        "youtube_url": found["youtube"],
    })
    snap = _snap_id("SENR", 1)
    repo.record_snapshot(
        snapshot_id=snap,
        lead_id=lead_id,
        tier="tier1_auto",
        source_name="serper_footprint_enrich",
        raw_payload={"query": query, "found": found, "organic_count": len(organic), "organic": organic},
        http_status=200,
    )
    if found["hiring_signals"]:
        repo.record_metrics(lead_id, snap, {"active_hiring_signals": 1, "confidence_flag": "proxy"})
    return found


def main() -> None:
    ap = argparse.ArgumentParser(description="Serper.dev Banha Maps Discovery & Social/Directory Enrichment")
    ap.add_argument("--maps-query", type=str, help="Google Maps search query (e.g. 'عيادات أسنان بنها')")
    ap.add_argument("--vertical", type=str, default="dental_aesthetics")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--inspect-websites", action="store_true")
    ap.add_argument("--enrich-lead", type=str, help="Run multi-platform footprint enrichment for a specific lead_id")
    ap.add_argument("--enrich-discovered", type=int, default=0, help="Enrich N leads missing social links")
    args = ap.parse_args()

    with IntelRepository() as repo:
        if args.maps_query:
            ids = collect_maps_banha(args.maps_query, args.vertical, args.limit, repo, args.inspect_websites)
            print(f"[OK] Collected {len(ids)} real Banha leads via Serper Maps: {ids}")
        if args.enrich_lead:
            res = enrich_lead_footprint(args.enrich_lead, repo)
            print(json.dumps(res, ensure_ascii=False, indent=2))
        if args.enrich_discovered > 0:
            rows = repo.conn.execute(
                "SELECT lead_id FROM leads WHERE facebook_url IS NULL AND status = 'discovered' LIMIT ?;",
                (args.enrich_discovered,),
            ).fetchall()
            for r in rows:
                res = enrich_lead_footprint(r["lead_id"], repo)
                print(f"[ENRICH] {r['lead_id']} -> fb={bool(res['facebook'])} ig={bool(res['instagram'])} tt={bool(res['tiktok'])} dirs={len(res['directories'])}")


if __name__ == "__main__":
    main()
