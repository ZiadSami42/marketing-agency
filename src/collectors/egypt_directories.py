#!/usr/bin/env python3
"""Egyptian Vertical Directories Collector (Vezeeta, Aqarmap, YellowPages, Wuzzuf) via Serper."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.collectors.serper_collector import SERPER_SEARCH_URL, _serper_post
from src.collectors.tier1_ingest import _make_lead_id
from src.core.env_loader import get_key_pool
from src.db.repository import IntelRepository

PRICE_EGP_RE = re.compile(r"(\d{2,4})\s*(?:جنيه|ج\.م|EGP)", re.I)

DIRECTORY_PRESETS: dict[str, dict[str, str]] = {
    "vezeeta_banha": {
        "query": 'site:vezeeta.com "بنها" (اسنان OR جلدية OR تجميل OR عيون)',
        "vertical": "medical_clinic",
        "source_name": "serper_vezeeta_eg",
    },
    "aqarmap_banha": {
        "query": 'site:aqarmap.com.eg "بنها" (شركة OR عقارات OR كمبوند OR تشطيب)',
        "vertical": "real_estate",
        "source_name": "serper_aqarmap_eg",
    },
    "wuzzuf_qalyubia": {
        "query": '(site:wuzzuf.net OR site:forasna.com) ("بنها" OR "القليوبية") (تسويق OR مبيعات OR مصمم OR موديريتور)',
        "vertical": "other",
        "source_name": "serper_wuzzuf_hiring",
    },
    "yellowpages_banha": {
        "query": 'site:yellowpages.com.eg "بنها" (مركز OR شركة OR عيادة OR اكاديمية)',
        "vertical": "other",
        "source_name": "serper_yellowpages_eg",
    },
}


def collect_directory_preset(preset_key: str, repo: IntelRepository, limit: int = 10) -> list[dict[str, Any]]:
    keys = get_key_pool(["SERPER_API_KEY"])
    if not keys:
        raise RuntimeError("SERPER_API_KEY missing from .env")

    cfg = DIRECTORY_PRESETS[preset_key]
    data = _serper_post(
        SERPER_SEARCH_URL,
        {"q": cfg["query"], "gl": "eg", "hl": "ar", "num": min(limit, 20)},
        keys[0],
    )
    organic = data.get("organic") or []
    results: list[dict[str, Any]] = []

    for idx, item in enumerate(organic[:limit], start=1):
        title = (item.get("title") or "").strip()
        link = (item.get("link") or "").strip()
        snippet = (item.get("snippet") or "").strip()
        if not title or not link:
            continue

        # Extract consultation fee / EGP price signal from snippet if present
        prices = [int(m) for m in PRICE_EGP_RE.findall(f"{title} {snippet}")]
        est_ticket: str | None = None
        if prices:
            max_p = max(prices)
            est_ticket = "high" if max_p >= 350 else ("medium" if max_p >= 150 else "low")

        place_key = f"dir_url:{link[:180]}"
        existing = repo.conn.execute(
            "SELECT lead_id FROM leads WHERE google_place_id = ?;", (place_key,)
        ).fetchone()
        lead_id = existing["lead_id"] if existing else _make_lead_id(repo, cfg["vertical"])

        clean_name = title.split(" - ")[0].split(" | ")[0].strip()[:120]
        repo.upsert_lead({
            "lead_id": lead_id,
            "business_name": clean_name,
            "vertical": cfg["vertical"],
            "city": "بنها",
            "google_place_id": place_key,
            "website_url": link if "yellowpages" not in link else None,
            "status": "discovered",
        })

        snap_id = f"SNAP-DIR{idx}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
        repo.record_snapshot(
            snapshot_id=snap_id,
            lead_id=lead_id,
            tier="tier1_auto",
            source_name=cfg["source_name"],
            raw_payload={"preset": preset_key, "item": item, "prices_egp": prices},
            http_status=200,
        )
        repo.record_metrics(
            lead_id=lead_id,
            snapshot_id=snap_id,
            metrics={
                "active_hiring_signals": 1 if preset_key == "wuzzuf_qalyubia" else None,
                "estimated_ticket_tier": est_ticket,
                "confidence_flag": "verified" if prices else "proxy",
            },
        )
        results.append({"lead_id": lead_id, "name": clean_name, "prices_egp": prices, "link": link})
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description="Egyptian Vertical Directories Collector")
    ap.add_argument("--preset", choices=list(DIRECTORY_PRESETS.keys()) + ["all"], default="all")
    ap.add_argument("--limit", type=int, default=8)
    args = ap.parse_args()

    presets = list(DIRECTORY_PRESETS.keys()) if args.preset == "all" else [args.preset]
    with IntelRepository() as repo:
        for p in presets:
            rows = collect_directory_preset(p, repo, limit=args.limit)
            print(f"[DIR] {p}: ingested {len(rows)} listings (with_price={sum(1 for r in rows if r['prices_egp'])})")


if __name__ == "__main__":
    main()
