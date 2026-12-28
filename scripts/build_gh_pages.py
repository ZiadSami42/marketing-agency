#!/usr/bin/env python3
"""Static Site Exporter for GitHub Pages (builds self-contained gh_pages_dist/ with JSON + visuals)."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from gui.server import (
    GUI_DIR,
    RAW_DIR,
    _api_lead_detail,
    _api_leads,
    _api_market_gaps,
    _api_summary,
    _load_checklist,
)

DIST_DIR = ROOT_DIR / "gh_pages_dist"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def build_static_site(out_dir: Path = DIST_DIR) -> dict[str, int]:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "data" / "leads").mkdir(parents=True, exist_ok=True)
    (out_dir / "media").mkdir(parents=True, exist_ok=True)

    # 1. Copy index.html + .nojekyll
    shutil.copy2(GUI_DIR / "index.html", out_dir / "index.html")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    # 2. Export core static JSON feeds
    summary = _api_summary()
    checklist = _load_checklist()
    leads = _api_leads({"scope": ["all"]})
    market_gaps = _api_market_gaps()

    (out_dir / "data" / "summary.json").write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    (out_dir / "data" / "checklist.json").write_text(json.dumps(checklist, ensure_ascii=False), encoding="utf-8")
    (out_dir / "data" / "leads.json").write_text(json.dumps(leads, ensure_ascii=False), encoding="utf-8")
    (out_dir / "data" / "market_gaps.json").write_text(json.dumps(market_gaps, ensure_ascii=False), encoding="utf-8")

    # 3. Export per-lead JSON + copy local visual images (skip large mp4 videos to keep Pages fast)
    copied_images = 0
    for item in leads:
        lid = item["lead_id"]
        detail = _api_lead_detail(lid)
        if not detail:
            continue
        for asset in detail.get("media_assets") or []:
            lp = asset.get("local_path") or ""
            if not lp or lp.startswith("remote:"):
                continue
            src = (ROOT_DIR / lp).resolve()
            if src.exists() and src.is_file() and src.suffix.lower() in IMAGE_EXTS and src.is_relative_to(RAW_DIR.resolve()):
                rel = src.relative_to(RAW_DIR.resolve())
                dest = out_dir / "media" / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest)
                copied_images += 1
        (out_dir / "data" / "leads" / f"{lid}.json").write_text(
            json.dumps(detail, ensure_ascii=False), encoding="utf-8"
        )

    return {"leads_exported": len(leads), "images_copied": copied_images, "diagnosed": summary["diagnosed_profiles"]}


if __name__ == "__main__":
    stats = build_static_site()
    print(f"[OK] Built static GitHub Pages bundle at {DIST_DIR}: {stats}")
