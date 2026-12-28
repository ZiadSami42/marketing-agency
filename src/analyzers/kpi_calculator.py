"""Stage-B Algorithmic Performance & Opportunity KPI Calculator (stdlib math/statistics only)."""

from __future__ import annotations

import math
import statistics
from datetime import datetime
from typing import Dict, Optional, Sequence, Tuple

PLATFORM_VFR_THRESHOLDS: Dict[str, Tuple[float, float, float]] = {
    "facebook": (0.03, 0.08, 0.20),
    "instagram": (0.05, 0.15, 0.40),
    "tiktok": (0.15, 0.40, 1.00),
    "youtube": (0.08, 0.25, 0.60),
}
TICKET_TIER_MAP = {"low": 0.25, "medium": 0.55, "high": 0.85, "premium": 1.00}
MGMT_MODE_MAP = {"self_managed": 1.00, "weak_agency": 0.85, "in_house_junior": 0.65, "strong_agency": 0.15}
PEER_RANK_MAP = {"behind": 1.00, "average": 0.45, "leader": 0.10}
CONF_FLAG_MULT = {"verified": 1.00, "proxy": 0.80, "unverified": 0.50}


def clip(val: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, val))


def robust_mean(values: Sequence[float]) -> Optional[float]:
    clean = sorted(float(v) for v in values if v is not None and v >= 0)
    n = len(clean)
    if n == 0:
        return None
    if n <= 2:
        return sum(clean) / n
    if n <= 4:
        return float(statistics.median(clean))
    trim = max(1, int(0.10 * n))
    core = clean[trim : n - trim]
    return sum(core) / len(core) if core else float(statistics.median(clean))


def percentile_linear(values: Sequence[float], p: float) -> Optional[float]:
    xs = sorted(values)
    if not xs:
        return None
    if len(xs) == 1:
        return xs[0]
    idx = (p / 100.0) * (len(xs) - 1)
    lo, hi = int(math.floor(idx)), int(math.ceil(idx))
    return xs[lo] + (idx - lo) * (xs[hi] - xs[lo])


def calc_views_to_followers(
    avg_views_30d: Optional[float],
    followers: Optional[int],
    platform: str,
) -> Tuple[Optional[float], Optional[str], Optional[float]]:
    if avg_views_30d is None or followers is None or followers <= 0:
        return (None, None, None)
    vfr = min(5.0, max(0.0, avg_views_30d) / max(float(followers), 100.0))
    dead_t, weak_t, healthy_t = PLATFORM_VFR_THRESHOLDS.get(platform.lower(), (0.05, 0.15, 0.40))
    label = "dead" if vfr < dead_t else ("weak" if vfr < weak_t else ("healthy" if vfr < healthy_t else "strong"))
    pain = clip((math.log(healthy_t) - math.log(max(vfr, dead_t))) / (math.log(healthy_t) - math.log(dead_t)))
    return (round(vfr, 4), label, round(pain, 4))


def calc_engagement_rate_30d(
    posts: Sequence[Dict[str, Optional[float]]],
    avg_views_30d: Optional[float],
    followers: Optional[int],
    prefer_views: bool = True,
) -> Tuple[Optional[float], Optional[str]]:
    weighted = []
    for p in posts:
        if p.get("likes") is None and p.get("comments") is None and p.get("shares") is None:
            continue
        e = (
            (p.get("likes") or 0.0)
            + 2.0 * (p.get("comments") or 0.0)
            + 3.0 * (p.get("shares") or 0.0)
            + 2.5 * (p.get("saves") or 0.0)
        )
        weighted.append(e)
    avg_e = robust_mean(weighted)
    if avg_e is None:
        return (None, None)
    if prefer_views and avg_views_30d is not None and avg_views_30d >= 100.0:
        return (round(min(0.50, avg_e / avg_views_30d), 5), "views")
    if followers is not None and followers >= 100:
        return (round(min(0.50, avg_e / float(followers)), 5), "followers")
    if not prefer_views and avg_views_30d is not None and avg_views_30d >= 100.0:
        return (round(min(0.50, avg_e / avg_views_30d), 5), "views")
    return (None, None)


def calc_reel_vs_static_multiplier(
    reel_engagements: Sequence[float],
    static_engagements: Sequence[float],
    smoothing: float = 5.0,
) -> Tuple[Optional[float], str]:
    n_r, n_s = len(reel_engagements), len(static_engagements)
    if n_r == 0 and n_s >= 3:
        return (None, "no_reels_found")
    if n_r < 2 or n_s < 2:
        return (None, "insufficient_sample")
    m_r, m_s = robust_mean(reel_engagements), robust_mean(static_engagements)
    if m_r is None or m_s is None:
        return (None, "insufficient_sample")
    return (round(clip((m_r + smoothing) / (m_s + smoothing), 0.1, 25.0), 2), "ok")


def calc_dormancy_curve(days_since_last_post: Optional[float]) -> Tuple[Optional[float], Optional[float], Optional[str]]:
    if days_since_last_post is None:
        return (None, None, None)
    d = max(0.0, float(days_since_last_post))
    fresh = 1.0 if d <= 3.0 else math.exp(-(math.log(2.0) / 14.0) * (d - 3.0))
    pen = 1.0 - fresh
    status = "active" if d <= 7 else ("cooling" if d <= 14 else ("dormant_warning" if d <= 30 else ("dormant" if d <= 60 else "abandoned")))
    return (round(fresh, 4), round(pen, 4), status)


def calc_ad_metrics(
    active_ads_count: Optional[int],
    active_video_ads_count: Optional[int],
    longest_active_ad_days: Optional[int],
    google_ads_active_count: Optional[int],
) -> Tuple[Optional[float], Optional[float]]:
    vid_pct = None
    if active_ads_count is not None and active_ads_count > 0 and active_video_ads_count is not None:
        vid_pct = round(clip(100.0 * active_video_ads_count / active_ads_count, 0.0, 100.0), 1)

    if active_ads_count is None and longest_active_ad_days is None and google_ads_active_count is None:
        return (vid_pct, None)

    u_meta = clip(math.log1p(max(0, active_ads_count)) / math.log1p(20.0)) if active_ads_count is not None else None
    if active_ads_count == 0:
        u_dur = 0.0
    elif longest_active_ad_days is not None:
        u_dur = clip(math.log1p(max(0, longest_active_ad_days)) / math.log1p(60.0))
    else:
        u_dur = None
    u_gads = clip(math.log1p(max(0, google_ads_active_count)) / math.log1p(10.0)) if google_ads_active_count is not None else None

    if u_meta is not None and u_dur is not None and u_gads is not None:
        proxy = 10.0 * (0.40 * u_meta + 0.35 * u_dur + 0.25 * u_gads)
    elif u_meta is not None and u_dur is not None:
        proxy = 8.5 * (0.53 * u_meta + 0.47 * u_dur)
    elif u_meta is not None and u_gads is not None:
        proxy = 9.0 * (0.60 * u_meta + 0.40 * u_gads)
    elif u_meta is not None:
        proxy = 7.0 * u_meta
    elif u_gads is not None:
        proxy = 6.0 * u_gads
    else:
        proxy = 6.0 * (u_dur or 0.0)
    return (vid_pct, round(clip(proxy, 0.0, 10.0), 2))


def calc_review_velocity_30d(snapshots: Sequence[Tuple[datetime, int]]) -> Optional[float]:
    valid = sorted([(dt, n) for dt, n in snapshots if n is not None], key=lambda x: x[0])
    if len(valid) < 2:
        return None
    t_now, n_now = valid[-1]
    candidates = []
    for t_prev, n_prev in valid[:-1]:
        dt_days = (t_now - t_prev).total_seconds() / 86400.0
        if 7.0 <= dt_days <= 90.0:
            candidates.append((abs(dt_days - 30.0), dt_days, n_prev))
    if not candidates:
        return None
    _, dt_days, n_prev = min(candidates, key=lambda x: x[0])
    return round(max(0.0, ((n_now - n_prev) / dt_days) * 30.0), 2)


def calc_peer_reach_gap(
    lead_reach: Optional[float],
    peer_reaches: Sequence[float],
) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[str]]:
    peers = [float(x) for x in peer_reaches if x is not None and x >= 0]
    if lead_reach is None or len(peers) < 3:
        return (None, None, None, None)
    bench = percentile_linear(peers, 90.0) if len(peers) >= 8 else max(peers)
    if bench is None or bench <= 0:
        return (None, None, None, None)
    gap_pct = round(100.0 * clip(1.0 - lead_reach / bench), 1)
    mult = round(clip(bench / max(lead_reach, 10.0), 1.0, 50.0), 2)

    ys = [math.log1p(x) for x in peers]
    med = statistics.median(ys)
    mad = statistics.median([abs(y - med) for y in ys])
    scale = (1.4826 * mad) if mad > 0 else (statistics.stdev(ys) if len(ys) > 1 else 0.0)
    z = (math.log1p(max(0.0, lead_reach)) - med) / (scale + 0.25)
    rank = "behind" if z <= -0.5 else ("leader" if z >= 0.75 else "average")
    return (gap_pct, mult, round(z, 3), rank)


def noisy_or(weighted_signals: Sequence[Tuple[float, Optional[float]]]) -> Optional[float]:
    obs = [(w, x) for w, x in weighted_signals if x is not None]
    if not obs:
        return None
    prod = 1.0
    for w, x in obs:
        prod *= 1.0 - clip(w * clip(x))
    return clip(1.0 - prod)


def score_axis(components: Sequence[Tuple[float, Optional[float], float]]) -> Tuple[float, float]:
    total_w = sum(w for w, _, _ in components)
    score, obs_w = 0.0, 0.0
    for w, val, prior in components:
        if val is not None:
            score += w * clip(val)
            obs_w += w
        else:
            score += w * clip(prior)
    return (round(clip(score, 0.0, 10.0), 2), round(obs_w / max(total_w, 1e-9), 4))


def compute_opportunity_scores(
    *,
    budget_components: Sequence[Tuple[float, Optional[float], float]],
    gap_components: Sequence[Tuple[float, Optional[float], float]],
    close_components: Sequence[Tuple[float, Optional[float], float]],
    confidence_flag: str = "proxy",
    abandoned_business_guard: bool = False,
) -> Dict[str, object]:
    b_score, c_b = score_axis(budget_components)
    g_score, c_g = score_axis(gap_components)
    cl_score, c_cl = score_axis(close_components)
    if abandoned_business_guard:
        cl_score = round(cl_score * 0.65, 2)

    composite = round(0.40 * b_score + 0.35 * g_score + 0.25 * cl_score, 2)
    raw_conf = 0.40 * c_b + 0.35 * c_g + 0.25 * c_cl
    conf = round(raw_conf * CONF_FLAG_MULT.get(confidence_flag, 0.50), 3)
    risk_adj = round(composite * (0.75 + 0.25 * conf), 2)

    if b_score >= 7.0 and g_score >= 7.0 and conf >= 0.55:
        tier = "A_IMMEDIATE_DEMO"
    elif (b_score >= 6.0 and 4.0 <= g_score < 7.0) or (b_score >= 7.0 and g_score >= 7.0 and conf < 0.55):
        tier = "B_NURTURE_WATCH"
    else:
        tier = "C_SKIP_LOW_FIT"

    return {
        "budget_score": b_score,
        "gap_score": g_score,
        "closeability_score": cl_score,
        "composite_score": composite,
        "data_completeness_confidence": conf,
        "risk_adjusted_priority": risk_adj,
        "priority_tier": tier,
    }
