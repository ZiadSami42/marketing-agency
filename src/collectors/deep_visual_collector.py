#!/usr/bin/env python3
"""Automated Deep Visual & Page Collector for Top-K Triage Candidates.

Orchestrates:
1. Serper social/directory footprint enrichment for Top-K leads missing social links.
2. Playwright Chromium automated Hero + Mobile visual screenshots for public websites.
3. Apify cost-guarded batch collection for Facebook Pages (cover banner, followers, posts),
   Meta Ad Library (active ads, video share %, longest ad days), Instagram, and TikTok.
4. Local download of discovered cover banners/images into data/raw/{lead_id}/visuals/.
5. FFprobe/FFmpeg (via static_ffmpeg) analysis for downloaded video assets.
6. Automatic Stage-B KPI calculation into `platform_metrics_history`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.analyzers.kpi_calculator import (
    calc_ad_metrics,
    calc_dormancy_curve,
    calc_views_to_followers,
)
from src.collectors.apify_collector import _compute_longest_ad_days, run_actor_sync
from src.collectors.serper_collector import enrich_lead_footprint
from src.db.repository import IntelRepository

RAW_DIR = ROOT_DIR / "data" / "raw"


def _snap_id(prefix: str, lead_id: str) -> str:
    return f"SNAP-{prefix}-{lead_id}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"


def _download_binary(url: str, dest: Path, timeout_sec: int = 20) -> bool:
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 AgencyIntelBot/1.0"})
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = resp.read(15_000_000)
        if len(data) < 500:
            return False
        dest.write_bytes(data)
        return True
    except Exception:
        return False


def capture_website_screenshots(leads: list[dict[str, Any]], repo: IntelRepository) -> dict[str, int]:
    """Use Playwright Chromium to capture desktop Hero & mobile screenshots of public business websites."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("[WARN] Playwright not available in current Python interpreter — run via .venv/bin/python")
        return {"attempted": 0, "captured": 0}

    targets = [
        ld for ld in leads
        if ld.get("website_url")
        and not any(x in ld["website_url"].lower() for x in ("facebook.com", "instagram.com", "wa.me", "vezeeta.com", "aqarmap.com"))
    ]
    captured = 0
    if not targets:
        return {"attempted": 0, "captured": 0}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        for ld in targets:
            lid = ld["lead_id"]
            url = ld["website_url"]
            vis_dir = RAW_DIR / lid / "visuals"
            vis_dir.mkdir(parents=True, exist_ok=True)
            hero_path = vis_dir / "website_hero.png"
            if hero_path.exists():
                captured += 1
                continue

            context = browser.new_context(viewport={"width": 1366, "height": 850}, locale="ar-EG")
            page = context.new_page()
            try:
                resp = page.goto(url, wait_until="domcontentloaded", timeout=18000)
                page.wait_for_timeout(1500)
                status = resp.status if resp else None
                page.screenshot(path=str(hero_path), full_page=False)
                snap = _snap_id("PWWEB", lid)
                repo.record_snapshot(
                    snap, lid, "tier2_ad_library", "playwright_website_capture",
                    {"url": url, "final_url": page.url, "status": status, "hero_file": str(hero_path.relative_to(ROOT_DIR))},
                    http_status=status,
                )
                repo.conn.execute(
                    """INSERT OR REPLACE INTO media_assets (
                        asset_id, lead_id, snapshot_id, asset_type, source_url, local_path, aspect_ratio
                    ) VALUES (?, ?, ?, 'website_hero', ?, ?, '16:10');""",
                    (f"ASSET-WEBHERO-{lid}", lid, snap, page.url, str(hero_path.relative_to(ROOT_DIR))),
                )
                repo.conn.commit()
                captured += 1
                print(f"  [PW-WEB] {lid} -> captured website_hero.png (HTTP {status})")
            except Exception as e:
                print(f"  [PW-WEB] {lid} skipped ({str(e)[:90]})")
            finally:
                context.close()
        browser.close()
    return {"attempted": len(targets), "captured": captured}


def batch_collect_apify_fb_pages(leads: list[dict[str, Any]], repo: IntelRepository) -> dict[str, Any]:
    """Single batched Apify run to collect Facebook Page details & cover banners for multiple leads at once."""
    url_to_lead: dict[str, str] = {}
    start_urls: list[dict[str, str]] = []
    for ld in leads:
        fb = (ld.get("facebook_url") or "").strip()
        if fb and "facebook.com" in fb.lower() and "/share/" not in fb.lower() and "/posts/" not in fb.lower():
            norm = fb.split("?")[0].rstrip("/")
            if norm not in url_to_lead:
                url_to_lead[norm.lower()] = ld["lead_id"]
                start_urls.append({"url": norm})

    if not start_urls:
        return {"submitted": 0, "matched": 0, "banners_downloaded": 0}

    print(f"[APIFY-FBP] Running single batched Facebook Pages Actor for {len(start_urls)} pages...")
    items = run_actor_sync("fb_page", {"startUrls": start_urls}, timeout_sec=180)
    matched = 0
    banners = 0

    for page in items:
        page_url = (page.get("facebookUrl") or page.get("pageUrl") or "").split("?")[0].rstrip("/").lower()
        lid = url_to_lead.get(page_url)
        if not lid:
            # Fallback match by handle/slug
            slug = page_url.split("/")[-1] if page_url else ""
            for k, v in url_to_lead.items():
                if slug and slug in k:
                    lid = v
                    break
        if not lid:
            continue

        matched += 1
        snap = _snap_id("FBP", lid)
        repo.record_snapshot(snap, lid, "tier2_ad_library", "apify_fb_page", page, http_status=200)

        followers = page.get("followers") or page.get("likes")
        if isinstance(followers, str):
            digits = re.sub(r"[^\d]", "", followers)
            followers = int(digits) if digits else None

        # Save platform metrics row for Facebook
        repo.conn.execute(
            """INSERT INTO platform_metrics_history (
                lead_id, snapshot_id, platform, followers_count, confidence_flag
            ) VALUES (?, ?, 'facebook', ?, 'verified');""",
            (lid, snap, followers),
        )

        # Extract creation year if present in page metadata
        created_raw = str(page.get("creation_date") or page.get("creationDate") or "")
        yr_m = re.search(r"(20\d{2})", created_raw)
        if yr_m:
            repo.conn.execute("UPDATE leads SET page_created_year = ? WHERE lead_id = ?;", (int(yr_m.group(1)), lid))

        # Download cover banner + profile picture locally for visual auditing
        for asset_type, key_candidates, fname in (
            ("cover_banner", ("coverPhotoUrl", "coverPhoto"), "fb_cover_banner.jpg"),
            ("grid_screenshot", ("profilePictureUrl", "profilePhoto"), "fb_profile_pic.jpg"),
        ):
            img_url = next((page.get(k) for k in key_candidates if isinstance(page.get(k), str) and page.get(k).startswith("http")), None)
            if img_url:
                dest = RAW_DIR / lid / "visuals" / fname
                ok = _download_binary(img_url, dest)
                local_rel = str(dest.relative_to(ROOT_DIR)) if ok else f"remote:{img_url}"
                if ok and asset_type == "cover_banner":
                    banners += 1
                repo.conn.execute(
                    """INSERT OR REPLACE INTO media_assets (
                        asset_id, lead_id, snapshot_id, asset_type, source_url, local_path, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?);""",
                    (
                        f"ASSET-{asset_type.upper()}-{lid}",
                        lid, snap, asset_type, img_url, local_rel,
                        json.dumps({"followers": followers, "categories": page.get("categories"), "pageName": page.get("title") or page.get("pageName")}, ensure_ascii=False),
                    ),
                )
        repo.conn.commit()
    return {"submitted": len(start_urls), "returned": len(items), "matched": matched, "banners_downloaded": banners}


def batch_collect_apify_meta_ads(leads: list[dict[str, Any]], repo: IntelRepository, max_ads_per_page: int = 8) -> dict[str, Any]:
    """Batched Apify Meta Ad Library run for leads with clean Facebook page URLs."""
    url_to_lead: dict[str, str] = {}
    start_urls: list[dict[str, str]] = []
    for ld in leads:
        fb = (ld.get("facebook_url") or "").strip()
        if fb and "facebook.com" in fb.lower() and "/share/" not in fb.lower() and "/posts/" not in fb.lower():
            norm = fb.split("?")[0].rstrip("/")
            if norm not in url_to_lead:
                url_to_lead[norm.lower()] = ld["lead_id"]
                start_urls.append({"url": norm})

    if not start_urls:
        return {"submitted": 0, "leads_with_ads": 0}

    print(f"[APIFY-ADS] Running batched Meta Ad Library Actor for {len(start_urls)} pages (cap={max_ads_per_page}/page)...")
    items = run_actor_sync(
        "meta_ads",
        {"startUrls": start_urls, "resultsLimit": len(start_urls) * max_ads_per_page},
        timeout_sec=180,
    )

    grouped: dict[str, list[dict[str, Any]]] = {lid: [] for lid in url_to_lead.values()}
    for ad in items:
        src_url = (ad.get("url") or ad.get("inputUrl") or (ad.get("snapshot") or {}).get("page_profile_uri") or "").split("?")[0].rstrip("/").lower()
        lid = url_to_lead.get(src_url)
        if not lid:
            slug = src_url.split("/")[-1] if src_url else ""
            for k, v in url_to_lead.items():
                if slug and slug in k:
                    lid = v
                    break
        if lid:
            grouped[lid].append(ad)

    leads_with_ads = 0
    for lid, raw_ads in grouped.items():
        # Filter out Apify's 0-ad summary stub objects (only real ads carry adArchiveID/adArchiveId)
        ads = [a for a in raw_ads if a.get("adArchiveID") or a.get("adArchiveId")]
        active_count = len(ads)
        if active_count > 0:
            leads_with_ads += 1
        video_ads = sum(
            1 for a in ads
            if "VIDEO" in str((a.get("snapshot") or {}).get("display_format") or "").upper()
            or bool((a.get("snapshot") or {}).get("videos"))
        )
        longest_days = _compute_longest_ad_days(ads)
        vid_pct, _ = calc_ad_metrics(active_count, video_ads, longest_days, None)

        snap = _snap_id("MADS", lid)
        repo.record_snapshot(snap, lid, "tier2_ad_library", "apify_meta_ads_batch", {"count": active_count, "video_ads": video_ads, "items": ads[:10]}, http_status=200)
        repo.conn.execute(
            """INSERT INTO lead_metrics_history (
                lead_id, snapshot_id, active_ads_count, longest_active_ad_days,
                ad_video_share_pct, confidence_flag
            ) VALUES (?, ?, ?, ?, ?, 'verified');""",
            (lid, snap, active_count, longest_days, vid_pct),
        )
        # Download first ad creative preview image if available
        for idx, a in enumerate(ads[:2], start=1):
            snap_obj = a.get("snapshot") or {}
            imgs = snap_obj.get("images") or []
            img_url = None
            if imgs and isinstance(imgs[0], dict):
                img_url = imgs[0].get("resized_image_url") or imgs[0].get("original_image_url")
            if img_url:
                dest = RAW_DIR / lid / "visuals" / f"meta_ad_{idx}.jpg"
                ok = _download_binary(img_url, dest)
                repo.conn.execute(
                    """INSERT OR REPLACE INTO media_assets (
                        asset_id, lead_id, snapshot_id, asset_type, source_url, local_path, metadata_json
                    ) VALUES (?, ?, ?, 'ad_creative', ?, ?, ?);""",
                    (f"ASSET-AD-{lid}-{idx}", lid, snap, img_url, str(dest.relative_to(ROOT_DIR)) if ok else f"remote:{img_url}", json.dumps({"display_format": snap_obj.get("display_format")}, ensure_ascii=False)),
                )
    repo.conn.commit()
    return {"submitted": len(start_urls), "total_ads_returned": len(items), "leads_with_ads": leads_with_ads}


def probe_video_metrics(video_path: Path) -> dict[str, Any]:
    """Run static-ffmpeg ffprobe + scene-change detection on a local video file."""
    try:
        import static_ffmpeg
        ffmpeg_bin, ffprobe_bin = static_ffmpeg.run.get_or_fetch_platform_executables_else_raise()
    except Exception as e:
        return {"error": f"ffmpeg_unavailable: {e}"}

    out = subprocess.check_output(
        [ffprobe_bin, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video_path)],
        text=True,
        timeout=25,
    )
    info = json.loads(out)
    dur = float((info.get("format") or {}).get("duration") or 0.0)
    v_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    w, h = int(v_stream.get("width") or 0), int(v_stream.get("height") or 0)
    aspect = f"{w}x{h}" if w and h else None
    is_vertical = (h > w) if (w and h) else None

    # Scene-change cut counting
    cuts_per_min = None
    if dur > 2.0:
        proc = subprocess.run(
            [ffmpeg_bin, "-i", str(video_path), "-vf", "select='gt(scene,0.35)',showinfo", "-f", "null", "-"],
            capture_output=True, text=True, timeout=45,
        )
        cuts = len(re.findall(r"pts_time:", proc.stderr))
        cuts_per_min = round((cuts / dur) * 60.0, 1)

    return {"duration_sec": round(dur, 2), "aspect_ratio": aspect, "is_vertical_9_16": is_vertical, "video_pacing_cuts_per_min": cuts_per_min}


def main() -> None:
    ap = argparse.ArgumentParser(description="Automated Deep Visual & Page Collector for Top-K Candidates")
    ap.add_argument("--top-n", type=int, default=40, help="Number of shortlisted leads to enrich via Serper & Playwright")
    ap.add_argument("--apify-top-n", type=int, default=15, help="Number of top shortlisted leads to send to batched Apify FB/Ads")
    ap.add_argument("--skip-serper", action="store_true")
    ap.add_argument("--skip-playwright", action="store_true")
    ap.add_argument("--skip-apify", action="store_true")
    args = ap.parse_args()

    with IntelRepository() as repo:
        shortlist = [
            dict(r)
            for r in repo.conn.execute(
                "SELECT * FROM v_triage_shortlist WHERE selected_for_deep_collection = 1 LIMIT ?;",
                (args.top_n,),
            ).fetchall()
        ]
        print(f"=== Deep Visual Collector | Shortlist loaded: {len(shortlist)} leads ===")

        if not args.skip_serper:
            enriched = 0
            for ld in shortlist:
                already = repo.conn.execute(
                    "SELECT 1 FROM snapshots WHERE lead_id = ? AND source_name = 'serper_footprint_enrich' LIMIT 1;",
                    (ld["lead_id"],),
                ).fetchone()
                if already:
                    continue
                res = enrich_lead_footprint(ld["lead_id"], repo)
                enriched += 1
                print(
                    f"  [SERPER] {ld['lead_id']} -> fb={bool(res['facebook'])} ig={bool(res['instagram'])} "
                    f"tt={bool(res['tiktok'])} yt={bool(res['youtube'])} dirs={len(res['directories'])}"
                )
            print(f"[DONE] Serper footprint enriched {enriched} new shortlisted leads.")

        # Reload refreshed URLs from DB
        shortlist = [
            dict(r)
            for r in repo.conn.execute(
                "SELECT * FROM v_triage_shortlist WHERE selected_for_deep_collection = 1 LIMIT ?;",
                (args.top_n,),
            ).fetchall()
        ]

        if not args.skip_playwright:
            pw_stats = capture_website_screenshots(shortlist, repo)
            print(f"[DONE] Playwright website captures: {pw_stats}")

        if not args.skip_apify:
            apify_slice = shortlist[: args.apify_top_n]
            try:
                fb_stats = batch_collect_apify_fb_pages(apify_slice, repo)
                print(f"[DONE] Apify FB Pages & Banners: {fb_stats}")
            except Exception as e:
                print(f"[BLOCKED/WARN] Apify FB Pages: {e}")
            try:
                ads_stats = batch_collect_apify_meta_ads(apify_slice, repo, max_ads_per_page=8)
                print(f"[DONE] Apify Meta Ads Batch: {ads_stats}")
            except Exception as e:
                print(f"[BLOCKED/WARN] Apify Meta Ads: {e}")


if __name__ == "__main__":
    main()
