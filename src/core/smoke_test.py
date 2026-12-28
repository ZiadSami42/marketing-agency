#!/usr/bin/env python3
"""Phase 1 Smoke Test: verifies DB repository (isolated tmp DB) + live Gemini & OpenRouter pools."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.analyzers.model_client import ModelRouterClient
from src.db.repository import IntelRepository


def test_repository() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_db = Path(tmpdir) / "test_intel.db"
        with IntelRepository(tmp_db) as repo:
            repo.upsert_lead({
                "lead_id": "TEST-BNH-001",
                "business_name": "مركز اختبار للأسنان",
                "vertical": "dental_aesthetics",
                "city_area": "بنها - الفلل",
            })
            repo.record_snapshot("SNAP-TEST-1", "TEST-BNH-001", "tier1_auto", "smoke_test")
            repo.record_metrics("TEST-BNH-001", "SNAP-TEST-1", {
                "google_rating": 4.8,
                "google_review_count": 95,
                "active_ads_count": 3,
                "longest_active_ad_days": 25,
                "confidence_flag": "verified",
            })
            repo.save_audit(
                audit_id="AUD-TEST-1",
                lead_id="TEST-BNH-001",
                model_used="smoke-test",
                snapshot_id="SNAP-TEST-1",
                dossier={
                    "opportunity_radar": {
                        "gap_score": 8.5,
                        "budget_score": 8.0,
                        "closeability_score": 8.0,
                        "priority_tier": "A_IMMEDIATE_DEMO",
                        "recommended_arsenal_track": "PIPELINE_PLUS_CAVALRY_MOTION",
                        "killer_gap_summary": "إعلان نشط بصوت به صدى وبدون Captions",
                        "spec_demo_concept": "فيديو 25 ثانية يشرح العرض بوضوح مع Captions متزامنة",
                    }
                },
                gap_codes=[("BAD_AUDIO_ECHO_NOISE", 5), ("MISSING_ARABIC_CAPTIONS", 4)],
            )
            hot = repo.get_hot_opportunities(5)
            gaps = repo.get_top_recurring_gaps(5)
            assert len(hot) == 1 and hot[0]["composite_score"] > 8.0
            assert len(gaps) == 2
            print(f"[PASS] Repository OK | hot_lead={hot[0]['lead_id']} composite={hot[0]['composite_score']} | top_gaps={len(gaps)}")


def test_live_models() -> None:
    client = ModelRouterClient(timeout_sec=20)
    print(f"[INFO] Loaded keys: gemini={len(client.gemini_keys)}, openrouter={len(client.openrouter_keys)}")

    # 1. Test Gemini 2-key pool (structured_json_parsing)
    g_resp = client.call_route(
        "structured_json_parsing",
        prompt='Return JSON: {"status":"ok","pool":"gemini"}',
        expect_json=True,
    )
    g_json = json.loads(g_resp.text)
    print(f"[PASS] Gemini Pool OK | provider={g_resp.provider} model={g_resp.model} output={g_json}")

    # 2. Test OpenRouter :free pool (fast + structured)
    o_resp = client.call_route(
        "visual_banner_and_grid_audit",
        prompt='Return ONLY valid JSON: {"status":"ok","pool":"openrouter"}',
        expect_json=True,
    )
    print(f"[PASS] OpenRouter :free Pool OK | provider={o_resp.provider} model={o_resp.model} output={o_resp.text[:140]}")


if __name__ == "__main__":
    test_repository()
    if "--offline" not in sys.argv:
        test_live_models()
