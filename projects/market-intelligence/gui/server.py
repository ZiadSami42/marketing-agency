#!/usr/bin/env python3
"""Zero-Dependency Local HTTP + REST API Server for the Agency Intelligence Profile Explorer (v2.0)."""

from __future__ import annotations

import argparse
import json
import mimetypes
import re
import sqlite3
import subprocess
import sys
import traceback
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT_DIR.parents[1]
GUI_DIR = Path(__file__).resolve().parent
DB_PATH = ROOT_DIR / "data" / "curated" / "agency_intel.db"
RAW_DIR = ROOT_DIR / "data" / "raw"
CHECKLIST_PATH = REPO_ROOT / "arsenal" / "phase_02_diagnosis" / "ideal_brand_checklist.json"

LEAD_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,64}$")

mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("application/json", ".json")
mimetypes.add_type("font/woff2", ".woff2")

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.db.init_db import init_db


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _load_checklist() -> dict[str, Any]:
    if CHECKLIST_PATH.exists():
        return json.loads(CHECKLIST_PATH.read_text(encoding="utf-8"))
    return {"pillars": []}


def _api_summary() -> dict[str, Any]:
    with _get_conn() as c:
        total_leads = c.execute("SELECT COUNT(*) FROM leads;").fetchone()[0]
        diagnosed = c.execute("SELECT COUNT(DISTINCT lead_id) FROM deep_diagnosis_reports;").fetchone()[0]
        shortlisted = c.execute(
            "SELECT COUNT(*) FROM v_triage_shortlist WHERE selected_for_deep_collection = 1;"
        ).fetchone()[0]
        local_visuals = c.execute(
            "SELECT COUNT(*) FROM media_assets WHERE local_path NOT LIKE 'remote:%';"
        ).fetchone()[0]
        snapshots = c.execute("SELECT COUNT(*) FROM snapshots;").fetchone()[0]
        avg_readiness = c.execute(
            "SELECT ROUND(AVG(ideal_readiness_score), 1) FROM v_diagnosed_profiles;"
        ).fetchone()[0]
        verticals = [
            dict(r)
            for r in c.execute(
                "SELECT vertical, COUNT(*) AS cnt FROM leads GROUP BY vertical ORDER BY cnt DESC;"
            ).fetchall()
        ]
    return {
        "total_leads": total_leads,
        "diagnosed_profiles": diagnosed,
        "shortlisted_top": shortlisted,
        "local_visuals": local_visuals,
        "total_snapshots": snapshots,
        "avg_ideal_readiness": avg_readiness,
        "verticals": verticals,
    }


def _api_leads(params: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    params = params or {}
    scope = (params.get("scope") or ["all"])[0]
    vertical = (params.get("vertical") or ["all"])[0]
    q = (params.get("q") or [""])[0].strip().lower()

    with _get_conn() as c:
        rows = c.execute(
            """
            WITH latest_triage AS (
                SELECT cts.* FROM candidate_triage_scores cts
                WHERE cts.triage_run_id = (SELECT triage_run_id FROM candidate_triage_scores ORDER BY computed_at DESC LIMIT 1)
            ),
            latest_diag AS (
                SELECT d.*, ROW_NUMBER() OVER (PARTITION BY d.lead_id ORDER BY d.created_at DESC) AS rn
                FROM deep_diagnosis_reports d
            )
            SELECT
                l.lead_id, l.business_name, l.vertical, l.city_area, l.phone,
                l.website_url, l.facebook_url, l.instagram_url, l.tiktok_url, l.youtube_url,
                l.status,
                MAX(m.google_rating) AS google_rating,
                MAX(m.google_review_count) AS google_review_count,
                MAX(m.active_ads_count) AS active_ads_count,
                MAX(m.longest_active_ad_days) AS longest_active_ad_days,
                MAX(m.has_tracking_pixel) AS has_tracking_pixel,
                (SELECT MAX(pm.followers_count) FROM platform_metrics_history pm WHERE pm.lead_id = l.lead_id) AS max_followers,
                (SELECT COUNT(*) FROM media_assets ma WHERE ma.lead_id = l.lead_id AND ma.local_path NOT LIKE 'remote:%') AS local_visuals,
                lt.triage_score,
                lt.selected_for_deep_collection,
                ld.report_id,
                ld.ideal_readiness_score,
                ld.critical_gaps_count,
                ld.moderate_gaps_count,
                ld.passed_checks_count,
                ld.unknown_checks_count,
                ld.recommended_package_tier,
                ld.monthly_deliverables_summary,
                ld.persuasion_promise_ar
            FROM leads l
            LEFT JOIN lead_metrics_history m ON l.lead_id = m.lead_id
            LEFT JOIN latest_triage lt ON l.lead_id = lt.lead_id
            LEFT JOIN latest_diag ld ON l.lead_id = ld.lead_id AND ld.rn = 1
            GROUP BY l.lead_id
            ORDER BY
                CASE WHEN ld.report_id IS NOT NULL THEN 0 ELSE 1 END,
                COALESCE(ld.critical_gaps_count, -1) DESC,
                COALESCE(lt.triage_score, 0) DESC,
                COALESCE(MAX(m.google_review_count), 0) DESC;
            """
        ).fetchall()

    items: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        if scope == "diagnosed" and not d["report_id"]:
            continue
        if scope == "top40" and d["selected_for_deep_collection"] != 1:
            continue
        if vertical != "all" and d["vertical"] != vertical:
            continue
        if q and q not in (d["business_name"] or "").lower() and q not in (d["lead_id"] or "").lower() and q not in (d["city_area"] or "").lower():
            continue
        items.append(d)
    return items


def _api_lead_detail(lead_id: str) -> dict[str, Any] | None:
    with _get_conn() as c:
        lead = c.execute("SELECT * FROM leads WHERE lead_id = ?;", (lead_id,)).fetchone()
        if not lead:
            return None

        metrics = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM lead_metrics_history WHERE lead_id = ? ORDER BY recorded_at DESC;",
                (lead_id,),
            ).fetchall()
        ]
        platforms = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM platform_metrics_history WHERE lead_id = ? ORDER BY platform, recorded_at DESC;",
                (lead_id,),
            ).fetchall()
        ]
        plat_map: dict[str, dict[str, Any]] = {}
        for pm in platforms:
            p = pm["platform"]
            if p not in plat_map:
                plat_map[p] = pm
            else:
                for k, v in pm.items():
                    if plat_map[p].get(k) is None and v is not None:
                        plat_map[p][k] = v

        assets = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM media_assets WHERE lead_id = ? ORDER BY collected_at DESC;",
                (lead_id,),
            ).fetchall()
        ]
        for a in assets:
            lp = a.get("local_path") or ""
            if lp and not lp.startswith("remote:"):
                rel = lp.replace("data/raw/", "", 1) if lp.startswith("data/raw/") else lp
                a["media_url"] = f"/media/{urllib.parse.quote(rel)}"
                a["static_media_url"] = f"./media/{urllib.parse.quote(rel)}"
            else:
                a["media_url"] = None
                a["static_media_url"] = None

        diag_row = c.execute(
            "SELECT * FROM deep_diagnosis_reports WHERE lead_id = ? ORDER BY created_at DESC LIMIT 1;",
            (lead_id,),
        ).fetchone()
        diagnosis = None
        if diag_row:
            diagnosis = dict(diag_row)
            diagnosis["forensic"] = json.loads(diagnosis.pop("forensic_json"))
            diagnosis["director_plan"] = json.loads(diagnosis.pop("director_plan_json"))

        triage_row = c.execute(
            "SELECT * FROM candidate_triage_scores WHERE lead_id = ? ORDER BY computed_at DESC LIMIT 1;",
            (lead_id,),
        ).fetchone()

    merged_metrics: dict[str, Any] = {}
    for m in metrics:
        for k, v in m.items():
            if merged_metrics.get(k) is None and v is not None:
                merged_metrics[k] = v

    return {
        "lead": dict(lead),
        "metrics": merged_metrics,
        "platforms": list(plat_map.values()),
        "media_assets": assets,
        "triage": dict(triage_row) if triage_row else None,
        "diagnosis": diagnosis,
    }


def _api_market_gaps() -> dict[str, Any]:
    checklist = _load_checklist()
    check_meta: dict[str, dict[str, Any]] = {}
    for pil in checklist.get("pillars", []):
        for ch in pil.get("checks", []):
            check_meta[ch["code"]] = {**ch, "pillar_id": pil["pillar_id"], "pillar_title_ar": pil["title_ar"]}

    counts: dict[str, dict[str, int]] = {
        code: {"GAP_CRITICAL": 0, "GAP_MODERATE": 0, "PASS": 0, "UNKNOWN_NEEDS_CAPTURE": 0}
        for code in check_meta
    }
    pkg_dist: dict[str, int] = {}

    with _get_conn() as c:
        rows = c.execute(
            """
            WITH latest_diag AS (
                SELECT d.*, ROW_NUMBER() OVER (PARTITION BY d.lead_id ORDER BY d.created_at DESC) AS rn
                FROM deep_diagnosis_reports d
            )
            SELECT recommended_package_tier, forensic_json FROM latest_diag WHERE rn = 1;
            """
        ).fetchall()

    for r in rows:
        pkg = r["recommended_package_tier"]
        pkg_dist[pkg] = pkg_dist.get(pkg, 0) + 1
        forensic = json.loads(r["forensic_json"])
        for item in (forensic.get("checks") or forensic.get("checklist_results") or []):
            code = item.get("code")
            st = item.get("status")
            if code in counts and st in counts[code]:
                counts[code][st] += 1

    ranking = []
    for code, st_map in counts.items():
        meta = check_meta[code]
        total_gaps = st_map["GAP_CRITICAL"] + st_map["GAP_MODERATE"]
        ranking.append({
            "code": code,
            "pillar_id": meta["pillar_id"],
            "pillar_title_ar": meta["pillar_title_ar"],
            "title_ar": meta["title_ar"],
            "agency_deliverable": meta["agency_deliverable"],
            "owner_role": meta["owner_role"],
            "critical": st_map["GAP_CRITICAL"],
            "moderate": st_map["GAP_MODERATE"],
            "passed": st_map["PASS"],
            "unknown": st_map["UNKNOWN_NEEDS_CAPTURE"],
            "total_gaps": total_gaps,
        })
    ranking.sort(key=lambda x: (x["critical"], x["total_gaps"]), reverse=True)
    return {
        "diagnosed_total": len(rows),
        "package_distribution": pkg_dist,
        "gap_ranking": ranking,
    }


class DashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, obj: Any, status: int = 200, head_only: bool = False) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if not head_only:
            self.wfile.write(raw)

    def _send_file(self, path: Path, cache_control: str = "no-cache", use_etag: bool = False, head_only: bool = False) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        st = path.stat()
        etag = f'W/"{st.st_mtime_ns:x}-{st.st_size:x}"'
        if use_etag and self.headers.get("If-None-Match") == etag:
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", cache_control)
            self.end_headers()
            return

        mime, _ = mimetypes.guess_type(str(path))
        mime = mime or "application/octet-stream"
        if mime.startswith("text/") or mime in ("application/javascript", "application/json"):
            mime = f"{mime}; charset=utf-8"

        data = b"" if head_only else path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(st.st_size))
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        if use_etag:
            self.send_header("ETag", etag)
        self.end_headers()
        if not head_only:
            self.wfile.write(data)

    def _handle_read(self, head_only: bool = False) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        params = urllib.parse.parse_qs(parsed.query)

        try:
            if path in ("/", "/index.html"):
                self._send_file(GUI_DIR / "index.html", cache_control="no-cache", head_only=head_only)
            elif path == "/api/health":
                self._send_json({"ok": True, "mode": "local", "db_exists": DB_PATH.exists(), "version": "2.0"}, head_only=head_only)
            elif path == "/api/summary":
                self._send_json(_api_summary(), head_only=head_only)
            elif path == "/api/checklist":
                self._send_json(_load_checklist(), head_only=head_only)
            elif path == "/api/leads":
                self._send_json(_api_leads(params), head_only=head_only)
            elif path == "/api/market-gaps":
                self._send_json(_api_market_gaps(), head_only=head_only)
            elif path.startswith("/api/lead/"):
                lead_id = urllib.parse.unquote(path.removeprefix("/api/lead/")).strip("/")
                if not LEAD_ID_RE.fullmatch(lead_id):
                    self._send_json({"ok": False, "error": "invalid_lead_id"}, status=400, head_only=head_only)
                    return
                detail = _api_lead_detail(lead_id)
                if detail is None:
                    self._send_json({"ok": False, "error": "lead_not_found"}, status=404, head_only=head_only)
                else:
                    self._send_json(detail, head_only=head_only)
            elif path.startswith("/media/"):
                rel = urllib.parse.unquote(path.removeprefix("/media/"))
                candidate = (RAW_DIR / rel).resolve()
                if not candidate.is_relative_to(RAW_DIR.resolve()):
                    self.send_error(HTTPStatus.FORBIDDEN)
                    return
                self._send_file(candidate, cache_control="public, max-age=86400", use_etag=True, head_only=head_only)
            elif path.startswith("/api/"):
                self._send_json({"ok": False, "error": "not_found"}, status=404, head_only=head_only)
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            if path.startswith("/api/"):
                self._send_json({"ok": False, "error": str(exc)}, status=500, head_only=head_only)
            else:
                self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_GET(self) -> None:
        self._handle_read(head_only=False)

    def do_HEAD(self) -> None:
        self._handle_read(head_only=True)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path.startswith("/api/diagnose/"):
                lead_id = urllib.parse.unquote(path.removeprefix("/api/diagnose/")).strip("/")
                if not LEAD_ID_RE.fullmatch(lead_id):
                    self._send_json({"ok": False, "error": "invalid_lead_id"}, status=400)
                    return
                script = ROOT_DIR / "src" / "analyzers" / "two_stage_analyst.py"
                if not script.exists():
                    self._send_json({"ok": False, "error": "two_stage_analyst.py not found"}, status=503)
                    return
                proc = subprocess.run(
                    [sys.executable, str(script), "--lead-id", lead_id, "--force"],
                    cwd=str(ROOT_DIR),
                    capture_output=True,
                    text=True,
                    timeout=140,
                )
                if proc.returncode != 0:
                    self._send_json({"ok": False, "error": (proc.stderr or proc.stdout)[-400:]}, status=500)
                else:
                    self._send_json({"ok": True, "lead_id": lead_id, "detail": _api_lead_detail(lead_id)})
            elif path.startswith("/api/"):
                self._send_json({"ok": False, "error": "not_found"}, status=404)
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            self._send_json({"ok": False, "error": str(exc)}, status=500)


def main() -> None:
    ap = argparse.ArgumentParser(description="Agency Intelligence Profile Explorer Server")
    ap.add_argument("positional_port", nargs="?", type=int, help="Optional positional port (backward compatible)")
    ap.add_argument("--host", default="127.0.0.1", help="Bind host (use 0.0.0.0 for LAN testing)")
    ap.add_argument("--port", type=int, default=8787, help="Bind port (default 8787)")
    args = ap.parse_args()
    port = args.positional_port or args.port

    init_db(DB_PATH).close()
    summary = _api_summary()
    server = ReusableThreadingHTTPServer((args.host, port), DashboardHandler)
    print(
        f"[READY] Agency Intelligence Profile Explorer v2.0 -> http://{args.host}:{port}\n"
        f"        Mode: Local Live AI | Leads: {summary['total_leads']} | Diagnosed: {summary['diagnosed_profiles']} | Visuals: {summary['local_visuals']}\n"
        f"        Press Ctrl+C to stop."
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down dashboard server.")
        server.server_close()


if __name__ == "__main__":
    main()
