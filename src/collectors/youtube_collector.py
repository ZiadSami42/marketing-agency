#!/usr/bin/env python3
"""YouTube Data API v3 Collector (Official 10,000 units/day free quota)."""

from __future__ import annotations

import argparse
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

from src.core.env_loader import get_key_pool
from src.db.repository import IntelRepository

YT_BASE = "https://www.googleapis.com/youtube/v3"


def _yt_get(endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
    keys = get_key_pool(["YOUTUBE_API_KEY"])
    if not keys:
        raise RuntimeError("YOUTUBE_API_KEY missing from .env")
    params = {**params, "key": keys[0]}
    url = f"{YT_BASE}/{endpoint}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "AgencyIntelBot/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def search_youtube_banha(query: str, max_results: int = 5) -> list[dict[str, Any]]:
    data = _yt_get(
        "search",
        {
            "part": "snippet",
            "q": query,
            "type": "video",
            "regionCode": "EG",
            "relevanceLanguage": "ar",
            "maxResults": max_results,
        },
    )
    results = []
    for item in data.get("items", []):
        sn = item.get("snippet") or {}
        vid_id = (item.get("id") or {}).get("videoId")
        thumbs = sn.get("thumbnails") or {}
        thumb_url = (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url")
        results.append({
            "video_id": vid_id,
            "video_url": f"https://www.youtube.com/watch?v={vid_id}" if vid_id else None,
            "title": sn.get("title"),
            "channel_id": sn.get("channelId"),
            "channel_title": sn.get("channelTitle"),
            "published_at": sn.get("publishedAt"),
            "thumbnail_url": thumb_url,
        })
    return results


def attach_youtube_audit(lead_id: str, query: str, repo: IntelRepository, max_results: int = 5) -> list[dict[str, Any]]:
    videos = search_youtube_banha(query, max_results=max_results)
    snap_id = f"SNAP-YT-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    repo.record_snapshot(
        snapshot_id=snap_id,
        lead_id=lead_id,
        tier="tier1_auto",
        source_name="youtube_data_api_v3",
        raw_payload={"query": query, "videos": videos},
        http_status=200,
    )
    return videos


def main() -> None:
    ap = argparse.ArgumentParser(description="YouTube Data API v3 Collector")
    ap.add_argument("--query", type=str, required=True, help="Search query (e.g. 'عيادة أسنان بنها')")
    ap.add_argument("--lead-id", type=str, help="Optional lead_id to attach snapshot to")
    ap.add_argument("--limit", type=int, default=5)
    args = ap.parse_args()

    if args.lead_id:
        with IntelRepository() as repo:
            vids = attach_youtube_audit(args.lead_id, args.query, repo, args.limit)
    else:
        vids = search_youtube_banha(args.query, args.limit)
    print(json.dumps(vids, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
