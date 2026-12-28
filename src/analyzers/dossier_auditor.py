#!/usr/bin/env python3
"""Phase 3: Multimodal Dossier Auditor — converts raw multi-source snapshots into scored DB audits."""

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

from src.analyzers.model_client import ModelRouterClient
from src.db.repository import IntelRepository

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", text)
    if fence:
        text = fence.group(1)
    else:
        obj = re.search(r"\{[\s\S]*\}", text)
        if obj:
            text = obj.group(0)
    return json.loads(text)


def _gather_lead_context(lead_id: str, repo: IntelRepository) -> tuple[dict[str, Any], list[Path], str | None]:
    lead = repo.conn.execute("SELECT * FROM leads WHERE lead_id = ?;", (lead_id,)).fetchone()
    if not lead:
        raise KeyError(f"Lead not found: {lead_id}")

    metrics = repo.conn.execute(
        "SELECT * FROM lead_metrics_history WHERE lead_id = ? ORDER BY recorded_at DESC LIMIT 5;",
        (lead_id,),
    ).fetchall()

    snapshots = repo.conn.execute(
        "SELECT * FROM snapshots WHERE lead_id = ? ORDER BY collected_at DESC LIMIT 10;",
        (lead_id,),
    ).fetchall()

    raw_summaries: dict[str, Any] = {}
    latest_snap_id: str | None = snapshots[0]["snapshot_id"] if snapshots else None
    for s in snapshots:
        src = s["source_name"]
        if src in raw_summaries:
            continue
        raw_path = s["raw_path"]
        if raw_path:
            full_path = ROOT_DIR / raw_path
            if full_path.exists():
                try:
                    payload = json.loads(full_path.read_text(encoding="utf-8"))
                    # Trim large arrays so prompt stays lean and fast
                    if src == "apify_meta_ads" and isinstance(payload, dict):
                        items = payload.get("items") or []
                        payload = {
                            "count": payload.get("count", len(items)),
                            "sample_ads": [
                                {
                                    "startDate": a.get("startDate") or a.get("startDateFormatted"),
                                    "isActive": a.get("isActive"),
                                    "pageName": a.get("pageName"),
                                    "body": str((a.get("snapshot") or {}).get("body", {}).get("text") or a.get("body") or "")[:300],
                                    "displayFormat": (a.get("snapshot") or {}).get("display_format"),
                                }
                                for a in items[:5]
                            ],
                        }
                    elif src == "serper_footprint_enrich" and isinstance(payload, dict):
                        payload = {
                            "found": payload.get("found"),
                            "organic_titles": [
                                {"title": o.get("title"), "link": o.get("link"), "snippet": o.get("snippet")}
                                for o in (payload.get("organic") or [])[:6]
                            ],
                        }
                    elif src == "website_fetch" and isinstance(payload, dict):
                        payload = {k: v for k, v in payload.items() if k != "text_preview"} | {
                            "text_preview": str(payload.get("text_preview") or "")[:1000]
                        }
                    raw_summaries[src] = payload
                except Exception:
                    raw_summaries[src] = {"error": "unreadable_snapshot"}

    # Check for optional Tier 3 local HITL capture images
    hitl_dir = ROOT_DIR / "data" / "raw" / lead_id / "hitl_capture"
    media_files: list[Path] = []
    if hitl_dir.exists():
        for p in sorted(hitl_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                media_files.append(p)

    context = {
        "lead": dict(lead),
        "metrics_history": [dict(m) for m in metrics],
        "collected_sources": raw_summaries,
        "has_tier3_visual_captures": len(media_files) > 0,
    }
    return context, media_files, latest_snap_id


def audit_lead(lead_id: str, repo: IntelRepository, client: ModelRouterClient) -> dict[str, Any]:
    context, media_files, latest_snap_id = _gather_lead_context(lead_id, repo)
    known_gaps = [r[0] for r in repo.conn.execute("SELECT gap_code FROM gap_catalog;").fetchall()]

    system_prompt = (
        "أنت Strategic Gap-Hunter ومدقق فجوات بصرية وتسويقية لوكالة تسويق بالذكاء الاصطناعي في مصر.\n"
        "قواعد صارمة:\n"
        "1. اعتمد فقط على البيانات الفعلية المرفقة. أي معلومة غير موجودة اجعلها null مع confidence_flag='unverified'. لا تخمّن.\n"
        "2. أرجع كائن JSON صالحاً فقط بدون أي نص خارجي.\n"
        "3. التزم بمعادلة التقييم من 0 إلى 10 لكل من gap_score وbudget_score وcloseability_score.\n"
        "4. priority_tier يكون A_IMMEDIATE_DEMO فقط إذا كان budget_score >= 7 و gap_score >= 7، وإلا B_NURTURE_WATCH (لو budget >= 6 و gap >= 4) وإلا C_SKIP_LOW_FIT."
    )

    user_prompt = (
        f"قم بتحليل بيانات العميل التالي وإصدار دوسيه تشخيصي كامل:\n"
        f"{json.dumps(context, ensure_ascii=False, indent=2)}\n\n"
        f"أكواد الفجوات القياسية المسموح باستخدامها في detected_gaps فقط هي:\n{json.dumps(known_gaps)}\n\n"
        "أرجع JSON بالهيكل التالي بالضبط:\n"
        "{\n"
        '  "data_gaps_missing": ["قائمة بأهم المعطيات الناقصة التي تحتاج Tier 3 HITL Capture إن وجدت"],\n'
        '  "detected_gaps": [{"gap_code": "CODE_FROM_LIST", "severity": 1-5, "evidence": "دليل فعلي من البيانات"}],\n'
        '  "buying_power_assessment": {"summary_ar": "...", "confidence_flag": "verified|proxy|unverified"},\n'
        '  "digital_footprint_summary": {"present_on": ["..."], "missing_from": ["..."]},\n'
        '  "opportunity_radar": {\n'
        '    "gap_score": 0.0,\n'
        '    "budget_score": 0.0,\n'
        '    "closeability_score": 0.0,\n'
        '    "priority_tier": "A_IMMEDIATE_DEMO|B_NURTURE_WATCH|C_SKIP_LOW_FIT",\n'
        '    "recommended_arsenal_track": "VIDEO_PIPELINE_ONLY|PIPELINE_PLUS_CAVALRY_MOTION|AFFINITY_VISUAL_REBRAND|FULL_HYBRID_PACKAGE|NOT_A_FIT",\n'
        '    "killer_gap_summary": "جملة واحدة حادة ومحددة مبنية على الحقائق المتاحة",\n'
        '    "spec_demo_concept": "فكرة فيديو تجريبي 25 ثانية بالعامية المصرية يسد الفجوة فوراً"\n'
        "  }\n"
        "}"
    )

    route = "visual_banner_and_grid_audit" if media_files else "deep_strategy_and_outreach"
    resp = client.call_route(
        route_name=route,
        prompt=user_prompt,
        system_prompt=system_prompt,
        media_files=media_files or None,
        expect_json=True,
        temperature=0.2,
    )

    try:
        dossier = _extract_json_object(resp.text)
    except Exception as e:
        q_path = repo.quarantine_payload(lead_id, f"json_parse_error: {e}", {"raw_text": resp.text, "model": resp.model})
        raise RuntimeError(f"Malformed JSON from {resp.model}; quarantined at {q_path}") from e

    gap_pairs: list[tuple[str, int]] = []
    for g in dossier.get("detected_gaps") or []:
        if isinstance(g, dict) and g.get("gap_code"):
            gap_pairs.append((str(g["gap_code"]), int(g.get("severity") or 3)))

    audit_id = f"AUD-{lead_id}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    repo.save_audit(
        audit_id=audit_id,
        lead_id=lead_id,
        model_used=f"{resp.provider}/{resp.model}",
        dossier=dossier,
        snapshot_id=latest_snap_id,
        gap_codes=gap_pairs,
    )
    return {
        "audit_id": audit_id,
        "lead_id": lead_id,
        "model": f"{resp.provider}/{resp.model}",
        "radar": dossier["opportunity_radar"],
        "gaps_count": len(gap_pairs),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Multimodal Dossier Auditor (Phase 3)")
    ap.add_argument("--lead-id", type=str, help="Audit a specific lead_id")
    ap.add_argument("--batch-discovered", type=int, default=0, help="Audit N discovered leads")
    ap.add_argument("--vertical", type=str, help="Optional vertical filter for --batch-discovered")
    ap.add_argument("--leaderboard", action="store_true", help="Print v_hot_opportunities and v_top_recurring_gaps")
    args = ap.parse_args()

    client = ModelRouterClient(timeout_sec=35)
    with IntelRepository() as repo:
        if args.lead_id:
            res = audit_lead(args.lead_id, repo, client)
            print(json.dumps(res, ensure_ascii=False, indent=2))
        if args.batch_discovered > 0:
            sql = "SELECT lead_id FROM leads WHERE status = 'discovered'"
            params: list[Any] = []
            if args.vertical:
                sql += " AND vertical = ?"
                params.append(args.vertical)
            sql += " LIMIT ?;"
            params.append(args.batch_discovered)
            for row in repo.conn.execute(sql, params).fetchall():
                res = audit_lead(row["lead_id"], repo, client)
                r = res["radar"]
                print(
                    f"[AUDITED] {res['lead_id']} | {r['priority_tier']} | "
                    f"B={r['budget_score']} G={r['gap_score']} C={r['closeability_score']} | "
                    f"model={res['model']} | gap={r['killer_gap_summary'][:70]}"
                )
        if args.leaderboard or (not args.lead_id and args.batch_discovered == 0):
            print("\n=== v_hot_opportunities ===")
            for h in repo.get_hot_opportunities(15):
                print(
                    f"  {h['lead_id']} | {h['business_name']} | {h['priority_tier']} | "
                    f"Composite={h['composite_score']} (B={h['budget_score']} G={h['gap_score']} C={h['closeability_score']}) | "
                    f"{h['recommended_arsenal_track']}"
                )
            print("\n=== v_top_recurring_gaps ===")
            for g in repo.get_top_recurring_gaps(10):
                print(f"  [{g['vertical']}] {g['gap_code']} ({g['occurrences']}x, sev={g['avg_severity']}) -> {g['arsenal_solution_tool']}")


if __name__ == "__main__":
    main()
