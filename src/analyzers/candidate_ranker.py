#!/usr/bin/env python3
"""Stage-A Mathematical Candidate Selection & Vertical-Stratified Top-K Triage Engine.

Implements Empirical Bayes rating shrinkage, concave log1p review saturation,
gated Value-of-Information (VoI) missing-data handling, and 3-pass vertical-stratified
water-filling into SQLite (`candidate_triage_scores`).
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.db.repository import IntelRepository

ALGO_VERSION = "v1.0.0-eb-voi-stratified"

VERTICAL_PRIOR: Dict[str, float] = {
    "dental_aesthetics": 1.00,
    "real_estate": 1.00,
    "medical_clinic": 0.90,
    "b2b_industrial": 0.85,
    "education_academy": 0.80,
    "retail_showroom": 0.70,
    "restaurant_cafe": 0.55,
    "other": 0.45,
}
REVIEWS_SAT: Dict[str, float] = {
    "restaurant_cafe": 800.0,
    "dental_aesthetics": 250.0,
    "medical_clinic": 250.0,
    "retail_showroom": 250.0,
    "education_academy": 180.0,
    "real_estate": 100.0,
    "b2b_industrial": 100.0,
    "other": 100.0,
}
PRICE_BANDS_EGP: Dict[str, Tuple[float, float]] = {
    "dental_aesthetics": (250.0, 5_000.0),
    "medical_clinic": (200.0, 1_500.0),
    "real_estate": (500_000.0, 8_000_000.0),
    "education_academy": (800.0, 15_000.0),
    "restaurant_cafe": (120.0, 650.0),
    "retail_showroom": (1_000.0, 40_000.0),
    "b2b_industrial": (5_000.0, 250_000.0),
    "other": (300.0, 5_000.0),
}
VERTICAL_QUOTAS: Dict[str, Tuple[float, float]] = {
    "dental_aesthetics": (0.125, 0.250),
    "medical_clinic": (0.125, 0.250),
    "real_estate": (0.100, 0.225),
    "education_academy": (0.075, 0.175),
    "retail_showroom": (0.075, 0.175),
    "b2b_industrial": (0.050, 0.150),
    "restaurant_cafe": (0.050, 0.125),
    "other": (0.000, 0.075),
}
T1_WEIGHTS = {"vertical": 0.20, "maps": 0.25, "digital": 0.15, "scale": 0.10, "price": 0.10, "ads": 0.20}
T1_SIGMA = {"vertical": 0.00, "maps": 0.18, "digital": 0.00, "scale": 0.15, "price": 0.22, "ads": 0.30}

GOV_EXCLUDE_KEYWORDS = (
    "مستشفى بنها للصحة النفسية",
    "مستشفي جامعة بنها",
    "مستشفى الحميات",
    "مستشفى بنها التعليمي",
    "مستشفى بنها العام",
    "جامعة بنها",
    "كلية ",
)


def clip(val: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, val))


def log_sat(val: float, anchor: float) -> float:
    return clip(math.log1p(max(0.0, val)) / math.log1p(max(1.0, anchor)))


@dataclass
class Tier1Lead:
    lead_id: str
    business_name: str
    vertical: str
    status: str = "discovered"
    google_rating: Optional[float] = None
    google_review_count: Optional[int] = None
    website_url: Optional[str] = None
    has_tracking_pixel: Optional[int] = None
    facebook_url: Optional[str] = None
    instagram_url: Optional[str] = None
    tiktok_url: Optional[str] = None
    youtube_url: Optional[str] = None
    branches_count: Optional[int] = None
    active_hiring_signals: Optional[int] = None
    service_price_min_egp: Optional[float] = None
    service_price_max_egp: Optional[float] = None
    active_ads_count: Optional[int] = None
    longest_active_ad_days: Optional[int] = None
    followers_count: Optional[int] = None


@dataclass
class TriageResult:
    lead_id: str
    business_name: str
    vertical: str
    triage_score: float
    expected_value: float
    info_value_bonus: float
    completeness_t1: float
    eb_rating: float
    eligible: bool
    feature_breakdown: Dict[str, Any]
    exclusion_reason: Optional[str] = None


def fit_vertical_eb_priors(leads: Sequence[Tier1Lead]) -> Dict[str, Tuple[float, float]]:
    by_v: Dict[str, List[Tuple[float, int]]] = defaultdict(list)
    for ld in leads:
        if ld.google_rating is not None and ld.google_review_count is not None and ld.google_review_count > 0:
            by_v[ld.vertical].append((ld.google_rating, ld.google_review_count))
    priors: Dict[str, Tuple[float, float]] = {}
    for v, pairs in by_v.items():
        if len(pairs) >= 10:
            tot_n = sum(n for _, n in pairs)
            raw_mu = sum(r * n for r, n in pairs) / tot_n
            mu_v = 0.80 * raw_mu + 0.20 * 4.20
            m_v = clip(float(statistics.median([n for _, n in pairs])), 15.0, 40.0)
            priors[v] = (mu_v, m_v)
    return priors


def score_tier1_lead(
    ld: Tier1Lead,
    eb_priors: Dict[str, Tuple[float, float]],
    beta: float = 1.25,
    gamma: float = 1.5,
) -> TriageResult:
    v = ld.vertical if ld.vertical in VERTICAL_PRIOR else "other"
    mu_v, m_v = eb_priors.get(v, (4.20, 25.0))

    if ld.status in ("skipped", "pilot_closed"):
        return TriageResult(ld.lead_id, ld.business_name, v, 0.0, 0.0, 0.0, 0.0, mu_v, False, {}, f"status={ld.status}")
    if any(k in ld.business_name for k in GOV_EXCLUDE_KEYWORDS):
        return TriageResult(ld.lead_id, ld.business_name, v, 0.0, 0.0, 0.0, 0.0, mu_v, False, {}, "public_gov_entity")
    if ld.google_rating is not None and (ld.google_review_count or 0) >= 20 and ld.google_rating < 3.0:
        return TriageResult(ld.lead_id, ld.business_name, v, 0.0, 0.0, 0.0, 0.0, ld.google_rating, False, {}, "chronic_low_rating")

    s_vert = VERTICAL_PRIOR[v]
    obs: Dict[str, float] = {"vertical": s_vert}

    eb_r = mu_v
    if ld.google_review_count is not None:
        n = max(0, ld.google_review_count)
        if ld.google_rating is not None and n > 0:
            eb_r = (n * ld.google_rating + m_v * mu_v) / (n + m_v)
        q_vol = log_sat(n, REVIEWS_SAT[v])
        q_rat = clip((eb_r - 3.0) / 2.0)
        s_maps = 0.65 * q_vol + 0.35 * q_rat * math.sqrt(q_vol)
        if ld.followers_count is not None and ld.followers_count > 0:
            q_fol = log_sat(ld.followers_count, 50_000.0)
            s_maps = max(s_maps, 0.70 * s_maps + 0.30 * q_fol)
        obs["maps"] = clip(s_maps)

    c_soc = sum(bool(u) for u in (ld.facebook_url, ld.instagram_url, ld.tiktok_url, ld.youtube_url))
    has_web = bool(ld.website_url)
    base_dig = 0.15 if (c_soc == 0 and not has_web) else (0.45 if c_soc == 0 else (0.85 if c_soc <= 2 else 0.65))
    pix_sigma = 0.0
    if has_web:
        if ld.has_tracking_pixel == 0:
            base_dig += 0.15
        elif ld.has_tracking_pixel == 1:
            base_dig += 0.10
        else:
            base_dig += 0.05
            pix_sigma = 0.05
    obs["digital"] = clip(base_dig)

    scale_parts: List[Tuple[float, float]] = []
    if ld.branches_count is not None:
        scale_parts.append((0.55, log_sat(max(0, ld.branches_count - 1), 4.0)))
    if ld.active_hiring_signals is not None:
        scale_parts.append((0.45, 1.0 if ld.active_hiring_signals == 1 else 0.20))
    if scale_parts:
        obs["scale"] = sum(w * x for w, x in scale_parts) / sum(w for w, _ in scale_parts)

    prices = [p for p in (ld.service_price_min_egp, ld.service_price_max_egp) if p is not None and p > 0]
    if prices:
        p_mid = sum(prices) / len(prices)
        p_lo, p_hi = PRICE_BANDS_EGP[v]
        obs["price"] = clip((math.log1p(p_mid) - math.log1p(p_lo)) / (math.log1p(p_hi) - math.log1p(p_lo)))

    if ld.active_ads_count is not None:
        if ld.active_ads_count <= 0:
            obs["ads"] = 0.0
        else:
            s_cnt = log_sat(ld.active_ads_count, 15.0)
            if ld.longest_active_ad_days is not None:
                s_dur = log_sat(ld.longest_active_ad_days, 45.0)
                obs["ads"] = 0.55 * s_cnt + 0.45 * s_dur
            else:
                obs["ads"] = s_cnt

    priors_missing = {"maps": 0.35, "scale": 0.25, "price": 0.50 * s_vert, "ads": 0.45 * s_vert}
    exp_val = 0.0
    obs_w_sum = 0.0
    obs_wx_sum = 0.0
    var_sum = (T1_WEIGHTS["digital"] * pix_sigma) ** 2

    for feat, w in T1_WEIGHTS.items():
        if feat in obs:
            exp_val += w * obs[feat]
            obs_w_sum += w
            obs_wx_sum += w * obs[feat]
        else:
            exp_val += w * priors_missing[feat]
            var_sum += (w * T1_SIGMA[feat]) ** 2

    obs_strength = obs_wx_sum / max(obs_w_sum, 1e-9)
    sigma = math.sqrt(var_sum)
    voi = beta * (obs_strength ** gamma) * sigma
    triage = round(100.0 * clip(exp_val + voi), 2)

    return TriageResult(
        lead_id=ld.lead_id,
        business_name=ld.business_name,
        vertical=v,
        triage_score=triage,
        expected_value=round(exp_val, 4),
        info_value_bonus=round(voi, 4),
        completeness_t1=round(obs_w_sum, 3),
        eb_rating=round(eb_r, 3),
        eligible=True,
        feature_breakdown={"observed": {k: round(val, 4) for k, val in obs.items()}, "eb_rating": round(eb_r, 3), "sigma": round(sigma, 4)},
    )


def load_tier1_leads(repo: IntelRepository) -> List[Tier1Lead]:
    rows = repo.conn.execute(
        """
        SELECT
            l.lead_id, l.business_name, l.vertical, l.status,
            l.website_url, l.facebook_url, l.instagram_url, l.tiktok_url, l.youtube_url,
            l.branches_count,
            MAX(m.google_rating) AS google_rating,
            MAX(m.google_review_count) AS google_review_count,
            MAX(m.has_tracking_pixel) AS has_tracking_pixel,
            MAX(m.active_hiring_signals) AS active_hiring_signals,
            MIN(m.service_price_min_egp) AS service_price_min_egp,
            MAX(m.service_price_max_egp) AS service_price_max_egp,
            MAX(m.active_ads_count) AS active_ads_count,
            MAX(m.longest_active_ad_days) AS longest_active_ad_days,
            (SELECT MAX(pm.followers_count) FROM platform_metrics_history pm WHERE pm.lead_id = l.lead_id) AS followers_count
        FROM leads l
        LEFT JOIN lead_metrics_history m ON l.lead_id = m.lead_id
        GROUP BY l.lead_id;
        """
    ).fetchall()
    return [
        Tier1Lead(
            lead_id=r["lead_id"],
            business_name=r["business_name"],
            vertical=r["vertical"],
            status=r["status"],
            google_rating=r["google_rating"],
            google_review_count=r["google_review_count"],
            website_url=r["website_url"],
            has_tracking_pixel=r["has_tracking_pixel"],
            facebook_url=r["facebook_url"],
            instagram_url=r["instagram_url"],
            tiktok_url=r["tiktok_url"],
            youtube_url=r["youtube_url"],
            branches_count=r["branches_count"],
            active_hiring_signals=r["active_hiring_signals"],
            service_price_min_egp=r["service_price_min_egp"],
            service_price_max_egp=r["service_price_max_egp"],
            active_ads_count=r["active_ads_count"],
            longest_active_ad_days=r["longest_active_ad_days"],
            followers_count=r["followers_count"],
        )
        for r in rows
    ]


def run_triage_and_save(repo: IntelRepository, k: int = 40, min_score_floor: float = 45.0) -> Tuple[str, List[TriageResult]]:
    leads = load_tier1_leads(repo)
    eb_priors = fit_vertical_eb_priors(leads)
    lead_reviews = {ld.lead_id: (ld.google_review_count or 0) for ld in leads}
    all_scored = [score_tier1_lead(ld, eb_priors) for ld in leads]
    qualified = [r for r in all_scored if r.eligible and r.triage_score >= min_score_floor]

    sort_key = lambda r: (r.triage_score, r.expected_value, lead_reviews[r.lead_id])
    by_v: Dict[str, List[TriageResult]] = defaultdict(list)
    for r in all_scored:
        by_v[r.vertical].append(r)
    v_ranks: Dict[str, int] = {}
    for v, items in by_v.items():
        items.sort(key=sort_key, reverse=True)
        for idx, it in enumerate(items, start=1):
            v_ranks[it.lead_id] = idx

    q_by_v: Dict[str, List[TriageResult]] = defaultdict(list)
    for r in qualified:
        q_by_v[r.vertical].append(r)
    for v in q_by_v:
        q_by_v[v].sort(key=sort_key, reverse=True)

    selected: List[TriageResult] = []
    selected_ids: set[str] = set()
    counts: Dict[str, int] = defaultdict(int)
    min_caps = {v: int(math.floor(lo * k)) for v, (lo, _) in VERTICAL_QUOTAS.items()}
    max_caps = {v: int(math.ceil(hi * k)) for v, (_, hi) in VERTICAL_QUOTAS.items()}

    for v, items in q_by_v.items():
        for r in items[: min_caps.get(v, 0)]:
            if len(selected) < k:
                selected.append(r)
                selected_ids.add(r.lead_id)
                counts[v] += 1

    remaining = sorted([r for r in qualified if r.lead_id not in selected_ids], key=sort_key, reverse=True)
    for r in remaining:
        if len(selected) >= k:
            break
        if counts[r.vertical] < max_caps.get(r.vertical, max(1, int(0.10 * k))):
            selected.append(r)
            selected_ids.add(r.lead_id)
            counts[r.vertical] += 1

    if len(selected) < k:
        for r in remaining:
            if len(selected) >= k:
                break
            if r.lead_id not in selected_ids:
                selected.append(r)
                selected_ids.add(r.lead_id)
                counts[r.vertical] += 1

    selected.sort(key=sort_key, reverse=True)
    run_id = f"TRIAGE-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    for r in all_scored:
        if not r.eligible:
            continue
        repo.conn.execute(
            """
            INSERT OR REPLACE INTO candidate_triage_scores (
                triage_run_id, lead_id, algorithm_version, expected_value,
                info_value_bonus, triage_score, vertical_rank,
                selected_for_deep_collection, feature_breakdown_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                run_id,
                r.lead_id,
                ALGO_VERSION,
                r.expected_value,
                r.info_value_bonus,
                r.triage_score,
                v_ranks[r.lead_id],
                1 if r.lead_id in selected_ids else 0,
                json.dumps(r.feature_breakdown, ensure_ascii=False),
            ),
        )
    repo.conn.commit()
    return run_id, selected


def main() -> None:
    ap = argparse.ArgumentParser(description="Stage-A Mathematical Candidate Triage & Stratified Top-K")
    ap.add_argument("--top-k", type=int, default=40, help="Target cohort size for deep collection")
    ap.add_argument("--floor", type=float, default=45.0, help="Minimum TriageScore floor (0-100)")
    args = ap.parse_args()

    with IntelRepository() as repo:
        run_id, selected = run_triage_and_save(repo, k=args.top_k, min_score_floor=args.floor)
        dist: Dict[str, int] = defaultdict(int)
        for s in selected:
            dist[s.vertical] += 1
        print(f"=== Triage Run {run_id} | Selected {len(selected)} / Target {args.top_k} ===")
        print("Vertical distribution:", dict(sorted(dist.items(), key=lambda x: -x[1])))
        for idx, s in enumerate(selected, start=1):
            print(
                f"  {idx:02d}. {s.lead_id} | {s.vertical:17s} | Score={s.triage_score:5.2f} "
                f"(EV={s.expected_value:.3f} VoI=+{s.info_value_bonus:.3f} EB={s.eb_rating:.2f}★) | {s.business_name[:55]}"
            )


if __name__ == "__main__":
    main()
