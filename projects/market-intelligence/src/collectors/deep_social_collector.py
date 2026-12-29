#!/usr/bin/env python3
"""Stage-B Social Posts, Instagram, TikTok & Video Probing Deep Collector for Top-40 Candidates.

Collects real algorithmic KPIs (followers, days_since_last_post, posts_last_30d, reels_last_30d,
avg_views_last_30d, views_to_followers_ratio, engagement_rate_30d, reel_vs_static_reach_multiplier)
into `platform_metrics_history` + downloads visual assets + probes video clips with static-ffmpeg.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.analyzers.kpi_calculator import (
    calc_engagement_rate_30d,
    calc_peer_reach_gap,
    calc_reel_vs_static_multiplier,
    calc_views_to_followers,
    robust_mean,
)
from src.collectors.apify_collector import _get_apify_token
from src.collectors.deep_visual_collector import (
    RAW_DIR,
    _download_binary,
    _snap_id,
    batch_collect_apify_fb_pages,
    batch_collect_apify_meta_ads,
    probe_video_metrics,
)
from src.db.repository import IntelRepository

APIFY_BASE = "https://api.apify.com/v2"


def _run_any_actor(actor_id: str, actor_input: dict[str, Any], timeout_sec: int = 210) -> list[dict[str, Any]]:
    token = _get_apify_token()
    url = f"{APIFY_BASE}/acts/{actor_id}/run-sync-get-dataset-items?token={urllib.parse.quote(token)}&timeout={timeout_sec}"
    req = urllib.request.Request(
        url,
        data=json.dumps(actor_input).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "AgencyIntelBot/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec + 20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _parse_iso_dt(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        ts = float(raw)
        if ts > 1e12:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    if isinstance(raw, str):
        s = raw.strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(s)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def batch_collect_fb_posts(leads: list[dict[str, Any]], repo: IntelRepository, results_per_page: int = 10) -> dict[str, Any]:
    """Pull last N Facebook posts/reels per page and compute algorithmic KPIs."""
    url_to_lead: dict[str, str] = {}
    start_urls: list[dict[str, str]] = []
    for ld in leads:
        fb = (ld.get("facebook_url") or "").strip()
        if fb and "facebook.com" in fb.lower() and "/share/" not in fb.lower() and "/posts/" not in fb.lower():
            norm = fb.split("?")[0].rstrip("/")
            if norm.lower() not in url_to_lead:
                url_to_lead[norm.lower()] = ld["lead_id"]
                start_urls.append({"url": norm})

    if not start_urls:
        return {"submitted": 0, "matched_leads": 0}

    print(f"[APIFY-FB-POSTS] Pulling up to {results_per_page} recent posts/reels for {len(start_urls)} FB pages...")
    items = _run_any_actor(
        "apify~facebook-posts-scraper",
        {"startUrls": start_urls, "resultsLimit": len(start_urls) * results_per_page},
        timeout_sec=240,
    )

    grouped: dict[str, list[dict[str, Any]]] = {lid: [] for lid in url_to_lead.values()}
    for post in items:
        p_url = (post.get("facebookUrl") or post.get("pageUrl") or "").split("?")[0].rstrip("/").lower()
        lid = url_to_lead.get(p_url)
        if not lid:
            slug = p_url.split("/")[-1] if p_url else ""
            for k, v in url_to_lead.items():
                if slug and slug in k:
                    lid = v
                    break
        if lid:
            grouped[lid].append(post)

    now = datetime.now(timezone.utc)
    cutoff_30d = now - timedelta(days=30)
    matched = 0

    for lid, posts in grouped.items():
        if not posts:
            continue
        matched += 1
        snap = _snap_id("FBPOST", lid)
        repo.record_snapshot(snap, lid, "tier2_ad_library", "apify_fb_posts", {"count": len(posts), "items": posts[:15]}, http_status=200)

        fol_row = repo.conn.execute(
            "SELECT MAX(followers_count) FROM platform_metrics_history WHERE lead_id = ? AND platform = 'facebook';",
            (lid,),
        ).fetchone()
        followers = fol_row[0] if fol_row else None

        dts: list[datetime] = []
        posts_30d = 0
        reels_30d = 0
        views_30d: list[float] = []
        eng_dicts: list[dict[str, float | None]] = []
        reel_engs: list[float] = []
        static_engs: list[float] = []

        for p in posts:
            dt = _parse_iso_dt(p.get("time") or p.get("timestamp"))
            if dt:
                dts.append(dt)
            is_video = bool(p.get("isVideo") or "video" in str(p.get("url") or "").lower() or "reel" in str(p.get("url") or "").lower() or p.get("viewsCount"))
            likes = float(p.get("likes") or p.get("topReactionsCount") or 0)
            comments = float(p.get("comments") or 0)
            shares = float(p.get("shares") or 0)
            views = p.get("viewsCount") or p.get("videoViewCount")
            weighted_e = likes + 2.0 * comments + 3.0 * shares

            if is_video:
                reel_engs.append(weighted_e)
            else:
                static_engs.append(weighted_e)

            if not dt or dt >= cutoff_30d:
                posts_30d += 1
                if is_video:
                    reels_30d += 1
                if views is not None:
                    views_30d.append(float(views))
                eng_dicts.append({"likes": likes, "comments": comments, "shares": shares})

        days_since = max(0, (now - max(dts)).days) if dts else None
        avg_views = robust_mean(views_30d)
        vfr, _, _ = calc_views_to_followers(avg_views, followers, "facebook")
        er, _ = calc_engagement_rate_30d(eng_dicts, avg_views, followers, prefer_views=False)
        reel_mult, _ = calc_reel_vs_static_multiplier(reel_engs, static_engs)

        repo.conn.execute(
            """INSERT INTO platform_metrics_history (
                lead_id, snapshot_id, platform, followers_count, days_since_last_post,
                posts_last_30d, reels_last_30d, avg_views_last_30d, views_to_followers_ratio,
                engagement_rate_30d, reel_vs_static_reach_multiplier, confidence_flag
            ) VALUES (?, ?, 'facebook', ?, ?, ?, ?, ?, ?, ?, ?, 'verified');""",
            (lid, snap, followers, days_since, posts_30d, reels_30d, avg_views, vfr, er, reel_mult),
        )
    repo.conn.commit()
    return {"submitted": len(start_urls), "total_posts": len(items), "matched_leads": matched}


def batch_collect_instagram(leads: list[dict[str, Any]], repo: IntelRepository) -> dict[str, Any]:
    """Pull Instagram profiles + latest posts/reels via Apify and compute algorithmic KPIs."""
    handle_to_lead: dict[str, str] = {}
    usernames: list[str] = []
    for ld in leads:
        ig = (ld.get("instagram_url") or "").strip()
        if not ig or "instagram.com/" not in ig.lower():
            continue
        m = re.search(r"instagram\.com/([A-Za-z0-9._]+)", ig)
        if not m:
            continue
        handle = m.group(1).lower()
        if handle in ("p", "reel", "reels", "explore", "stories", "tv"):
            continue
        if handle not in handle_to_lead:
            handle_to_lead[handle] = ld["lead_id"]
            usernames.append(handle)

    if not usernames:
        return {"submitted": 0, "matched_leads": 0}

    print(f"[APIFY-IG] Pulling {len(usernames)} Instagram profiles + recent posts/reels...")
    items = _run_any_actor("apify~instagram-profile-scraper", {"usernames": usernames}, timeout_sec=210)
    now = datetime.now(timezone.utc)
    cutoff_30d = now - timedelta(days=30)
    matched = 0

    for prof in items:
        u = str(prof.get("username") or "").lower()
        lid = handle_to_lead.get(u)
        if not lid:
            continue
        matched += 1
        snap = _snap_id("IG", lid)
        repo.record_snapshot(snap, lid, "tier2_ad_library", "apify_instagram_profile", prof, http_status=200)

        followers = prof.get("followersCount")
        latest = prof.get("latestPosts") or []
        dts: list[datetime] = []
        posts_30d = reels_30d = 0
        views_30d: list[float] = []
        durs: list[float] = []
        eng_dicts: list[dict[str, float | None]] = []
        reel_engs: list[float] = []
        static_engs: list[float] = []

        for idx, p in enumerate(latest, start=1):
            dt = _parse_iso_dt(p.get("timestamp"))
            if dt:
                dts.append(dt)
            is_vid = p.get("type") == "Video" or bool(p.get("videoUrl") or p.get("videoViewCount") or p.get("videoPlayCount"))
            likes = float(p.get("likesCount") or 0)
            comments = float(p.get("commentsCount") or 0)
            views = p.get("videoPlayCount") or p.get("videoViewCount")
            dur = p.get("videoDuration")
            if dur:
                durs.append(float(dur))
            we = likes + 2.0 * comments
            (reel_engs if is_vid else static_engs).append(we)

            if not dt or dt >= cutoff_30d:
                posts_30d += 1
                if is_vid:
                    reels_30d += 1
                if views is not None:
                    views_30d.append(float(views))
                eng_dicts.append({"likes": likes, "comments": comments, "shares": 0.0})

            if idx <= 2 and p.get("displayUrl"):
                dest = RAW_DIR / lid / "visuals" / f"ig_post_{idx}.jpg"
                ok = _download_binary(p["displayUrl"], dest)
                repo.conn.execute(
                    """INSERT OR REPLACE INTO media_assets (
                        asset_id, lead_id, snapshot_id, asset_type, source_url, local_path,
                        duration_sec, views_count, likes_count, comments_count, published_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);""",
                    (
                        f"ASSET-IG-{lid}-{idx}", lid, snap, "reel_video" if is_vid else "grid_screenshot",
                        p.get("url") or p["displayUrl"], str(dest.relative_to(ROOT_DIR)) if ok else f"remote:{p['displayUrl']}",
                        dur, int(views) if views is not None else None, int(likes), int(comments), p.get("timestamp"),
                    ),
                )

        days_since = max(0, (now - max(dts)).days) if dts else None
        avg_views = robust_mean(views_30d)
        avg_dur = robust_mean(durs)
        vfr, _, _ = calc_views_to_followers(avg_views, followers, "instagram")
        er, _ = calc_engagement_rate_30d(eng_dicts, avg_views, followers, prefer_views=True)
        reel_mult, _ = calc_reel_vs_static_multiplier(reel_engs, static_engs)

        repo.conn.execute(
            """INSERT INTO platform_metrics_history (
                lead_id, snapshot_id, platform, followers_count, days_since_last_post,
                posts_last_30d, reels_last_30d, avg_views_last_30d, views_to_followers_ratio,
                engagement_rate_30d, reel_vs_static_reach_multiplier, avg_video_duration_sec, confidence_flag
            ) VALUES (?, ?, 'instagram', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'verified');""",
            (lid, snap, followers, days_since, posts_30d, reels_30d, avg_views, vfr, er, reel_mult, avg_dur),
        )
    repo.conn.commit()
    return {"submitted": len(usernames), "matched_leads": matched}


def batch_collect_tiktok(leads: list[dict[str, Any]], repo: IntelRepository, videos_per_profile: int = 6) -> dict[str, Any]:
    """Pull TikTok profiles & recent reels via Apify and compute algorithmic KPIs."""
    handle_to_lead: dict[str, str] = {}
    profiles: list[str] = []
    for ld in leads:
        tt = (ld.get("tiktok_url") or "").strip()
        if not tt or "tiktok.com/" not in tt.lower():
            continue
        m = re.search(r"tiktok\.com/@([A-Za-z0-9._]+)", tt)
        if not m:
            continue
        handle = m.group(1).lower()
        if handle not in handle_to_lead:
            handle_to_lead[handle] = ld["lead_id"]
            profiles.append(handle)

    if not profiles:
        return {"submitted": 0, "matched_leads": 0}

    print(f"[APIFY-TT] Pulling {videos_per_profile} recent videos each for {len(profiles)} TikTok profiles...")
    items = _run_any_actor(
        "clockworks~tiktok-profile-scraper",
        {"profiles": profiles, "resultsPerPage": videos_per_profile},
        timeout_sec=210,
    )
    grouped: dict[str, list[dict[str, Any]]] = {lid: [] for lid in handle_to_lead.values()}
    for vid in items:
        author = str((vid.get("authorMeta") or {}).get("name") or "").lower()
        lid = handle_to_lead.get(author)
        if lid:
            grouped[lid].append(vid)

    now = datetime.now(timezone.utc)
    cutoff_30d = now - timedelta(days=30)
    matched = 0

    for lid, vids in grouped.items():
        if not vids:
            continue
        matched += 1
        snap = _snap_id("TT", lid)
        repo.record_snapshot(snap, lid, "tier2_ad_library", "apify_tiktok_batch", {"count": len(vids), "items": vids[:10]}, http_status=200)
        followers = (vids[0].get("authorMeta") or {}).get("fans")
        dts: list[datetime] = []
        reels_30d = 0
        views_30d: list[float] = []
        durs: list[float] = []
        eng_dicts: list[dict[str, float | None]] = []

        for idx, v in enumerate(vids, start=1):
            dt = _parse_iso_dt(v.get("createTimeISO") or v.get("createTime"))
            if dt:
                dts.append(dt)
            views = v.get("playCount")
            likes = float(v.get("diggCount") or 0)
            comments = float(v.get("commentCount") or 0)
            shares = float(v.get("shareCount") or 0)
            dur = (v.get("videoMeta") or {}).get("duration")
            if dur:
                durs.append(float(dur))
            if not dt or dt >= cutoff_30d:
                reels_30d += 1
                if views is not None:
                    views_30d.append(float(views))
                eng_dicts.append({"likes": likes, "comments": comments, "shares": shares})

            v_url = v.get("webVideoUrl")
            if idx <= 3 and v_url:
                repo.conn.execute(
                    """INSERT OR REPLACE INTO media_assets (
                        asset_id, lead_id, snapshot_id, asset_type, source_url, local_path,
                        duration_sec, views_count, likes_count, comments_count, published_at, metadata_json
                    ) VALUES (?, ?, ?, 'reel_video', ?, ?, ?, ?, ?, ?, ?, ?);""",
                    (
                        f"ASSET-TT-{lid}-{idx}", lid, snap, v_url, f"remote:{v_url}",
                        dur, int(views) if views is not None else None, int(likes), int(comments),
                        v.get("createTimeISO"), json.dumps({"text": str(v.get("text") or "")[:200]}, ensure_ascii=False),
                    ),
                )

        days_since = max(0, (now - max(dts)).days) if dts else None
        avg_views = robust_mean(views_30d)
        avg_dur = robust_mean(durs)
        vfr, _, _ = calc_views_to_followers(avg_views, followers, "tiktok")
        er, _ = calc_engagement_rate_30d(eng_dicts, avg_views, followers, prefer_views=True)

        repo.conn.execute(
            """INSERT INTO platform_metrics_history (
                lead_id, snapshot_id, platform, followers_count, days_since_last_post,
                posts_last_30d, reels_last_30d, avg_views_last_30d, views_to_followers_ratio,
                engagement_rate_30d, avg_video_duration_sec, confidence_flag
            ) VALUES (?, ?, 'tiktok', ?, ?, ?, ?, ?, ?, ?, ?, 'verified');""",
            (lid, snap, followers, days_since, reels_30d, reels_30d, avg_views, vfr, er, avg_dur),
        )
    repo.conn.commit()
    return {"submitted": len(profiles), "total_videos": len(items), "matched_leads": matched}


def compute_peer_competitor_gaps(repo: IntelRepository) -> int:
    """Compute platform_presence_score and reach_gap_vs_top_competitor_pct across Banha verticals."""
    rows = repo.conn.execute(
        """
        SELECT l.lead_id, l.vertical, l.facebook_url, l.instagram_url, l.tiktok_url, l.youtube_url, l.google_maps_url,
               MAX(pm.avg_views_last_30d) AS max_views_30d
        FROM leads l
        LEFT JOIN platform_metrics_history pm ON l.lead_id = pm.lead_id
        WHERE l.lead_id IN (SELECT lead_id FROM candidate_triage_scores WHERE selected_for_deep_collection = 1)
        GROUP BY l.lead_id;
        """
    ).fetchall()

    by_v: dict[str, list[float]] = {}
    for r in rows:
        if r["max_views_30d"] is not None:
            by_v.setdefault(r["vertical"], []).append(float(r["max_views_30d"]))

    updated = 0
    for r in rows:
        presence = sum(bool(r[k]) for k in ("facebook_url", "instagram_url", "tiktok_url", "youtube_url", "google_maps_url"))
        peers = by_v.get(r["vertical"], [])
        gap_pct, _, _, _ = calc_peer_reach_gap(r["max_views_30d"], peers)
        snap = _snap_id("KPI", r["lead_id"])
        repo.record_snapshot(snap, r["lead_id"], "tier2_ad_library", "kpi_calculator_peer_gap", {"presence": presence, "reach_gap_pct": gap_pct}, http_status=200)
        repo.conn.execute(
            """INSERT INTO lead_metrics_history (
                lead_id, snapshot_id, platform_presence_score, reach_gap_vs_top_competitor_pct, confidence_flag
            ) VALUES (?, ?, ?, ?, 'verified');""",
            (r["lead_id"], snap, presence, gap_pct),
        )
        updated += 1
    repo.conn.commit()
    return updated


def sample_probe_tiktok_videos(repo: IntelRepository, max_downloads: int = 5) -> int:
    """Download up to N remote TikTok/YouTube videos via yt-dlp and probe exact FFmpeg pacing/aspect metrics."""
    rows = repo.conn.execute(
        """SELECT asset_id, lead_id, source_url FROM media_assets
           WHERE asset_type = 'reel_video' AND local_path LIKE 'remote:%' AND video_pacing_cuts_per_min IS NULL
           LIMIT ?;""",
        (max_downloads,),
    ).fetchall()
    probed = 0
    ytdlp_bin = str(ROOT_DIR.parents[1] / ".venv" / "bin" / "yt-dlp")
    for r in rows:
        lid = r["lead_id"]
        dest = RAW_DIR / lid / "visuals" / f"{r['asset_id']}.mp4"
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(
                [ytdlp_bin, "-q", "--no-warnings", "-f", "mp4/best[height<=720]", "-o", str(dest), r["source_url"]],
                timeout=45, check=True,
            )
            if dest.exists() and dest.stat().st_size > 5000:
                metrics = probe_video_metrics(dest)
                if "error" not in metrics:
                    repo.conn.execute(
                        """UPDATE media_assets
                           SET local_path = ?, duration_sec = COALESCE(duration_sec, ?),
                               aspect_ratio = ?, video_pacing_cuts_per_min = ?
                           WHERE asset_id = ?;""",
                        (str(dest.relative_to(ROOT_DIR)), metrics["duration_sec"], metrics["aspect_ratio"], metrics["video_pacing_cuts_per_min"], r["asset_id"]),
                    )
                    repo.conn.commit()
                    probed += 1
                    print(f"  [FFPROBE] {r['asset_id']} -> dur={metrics['duration_sec']}s aspect={metrics['aspect_ratio']} cuts/min={metrics['video_pacing_cuts_per_min']}")
        except Exception as e:
            print(f"  [FFPROBE] {r['asset_id']} skipped ({str(e)[:80]})")
    return probed


def main() -> None:
    ap = argparse.ArgumentParser(description="Full Top-40 Deep Social, Visual & Algorithmic KPI Collector")
    ap.add_argument("--remaining-fb-pages", action="store_true")
    ap.add_argument("--fb-posts-top", type=int, default=15)
    ap.add_argument("--instagram", action="store_true")
    ap.add_argument("--tiktok", action="store_true")
    ap.add_argument("--probe-videos", type=int, default=5)
    args = ap.parse_args()

    with IntelRepository() as repo:
        shortlist = [
            dict(r)
            for r in repo.conn.execute(
                "SELECT * FROM v_triage_shortlist WHERE selected_for_deep_collection = 1;"
            ).fetchall()
        ]

        if args.remaining_fb_pages:
            done_ids = {r[0] for r in repo.conn.execute("SELECT DISTINCT lead_id FROM snapshots WHERE source_name = 'apify_fb_page';").fetchall()}
            rem = [ld for ld in shortlist if ld["lead_id"] not in done_ids]
            print(f"[STEP] Remaining FB Pages & Meta Ads for {len(rem)} leads...")
            if rem:
                try:
                    print("[DONE] Remaining FB Pages:", batch_collect_apify_fb_pages(rem, repo))
                except Exception as e:
                    print(f"[BLOCKED/WARN] Remaining FB Pages: {e}")
                try:
                    print("[DONE] Remaining Meta Ads:", batch_collect_apify_meta_ads(rem, repo, max_ads_per_page=6))
                except Exception as e:
                    print(f"[BLOCKED/WARN] Remaining Meta Ads: {e}")

        if args.fb_posts_top > 0:
            try:
                print("[DONE] FB Posts/Reels:", batch_collect_fb_posts(shortlist[: args.fb_posts_top], repo, results_per_page=10))
            except Exception as e:
                print(f"[BLOCKED/WARN] FB Posts/Reels: {e}")

        if args.instagram:
            try:
                print("[DONE] Instagram Profiles:", batch_collect_instagram(shortlist, repo))
            except Exception as e:
                print(f"[BLOCKED/WARN] Instagram: {e}")

        if args.tiktok:
            try:
                print("[DONE] TikTok Profiles:", batch_collect_tiktok(shortlist, repo, videos_per_profile=6))
            except Exception as e:
                print(f"[BLOCKED/WARN] TikTok: {e}")

        if args.probe_videos > 0:
            n_probed = sample_probe_tiktok_videos(repo, max_downloads=args.probe_videos)
            print(f"[DONE] Local FFmpeg Video Probing: {n_probed} videos analyzed.")

        n_kpi = compute_peer_competitor_gaps(repo)
        print(f"[DONE] Peer Competitor Gaps & Presence computed for {n_kpi} shortlisted leads.")


if __name__ == "__main__":
    main()
