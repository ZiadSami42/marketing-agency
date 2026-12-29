#!/usr/bin/env python3
"""Tier 1 Fetch Worker: polite website inspection for marketing & tracking signals."""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from html.parser import HTMLParser
from typing import Any

USER_AGENT = "AgencyIntelBot/1.0 (+https://marketing-agency.local; polite-audit)"

PIXEL_PATTERNS: dict[str, re.Pattern[str]] = {
    "meta_pixel": re.compile(r"(fbq\s*\(|connect\.facebook\.net/[a-zA-Z_]+/fbevents\.js)", re.I),
    "google_analytics": re.compile(r"(googletagmanager\.com/gtag/js|gtag\s*\(\s*['\"]config['\"])", re.I),
    "google_tag_manager": re.compile(r"googletagmanager\.com/gtm\.js", re.I),
    "tiktok_pixel": re.compile(r"analytics\.tiktok\.com/i18n/pixel", re.I),
    "snap_pixel": re.compile(r"sc-static\.net/scevent", re.I),
}

EG_PHONE_RE = re.compile(r"(?:\+?20[\s-]?)?01[0125]\d[\s-]?\d{3}[\s-]?\d{4}")


class _MarketingHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_title = False
        self.in_h1 = False
        self.skip_depth = 0
        self.title_parts: list[str] = []
        self.h1_list: list[str] = []
        self._cur_h1: list[str] = []
        self.meta_description: str | None = None
        self.og_image: str | None = None
        self.has_mobile_viewport = False
        self.links: list[str] = []
        self.text_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t in ("script", "style", "noscript", "svg"):
            self.skip_depth += 1
            return
        if t == "title":
            self.in_title = True
        elif t == "h1":
            self.in_h1 = True
            self._cur_h1 = []
        elif t == "meta":
            name = attr_map.get("name", "").lower()
            prop = attr_map.get("property", "").lower()
            content = attr_map.get("content", "").strip()
            if name == "description" and content and not self.meta_description:
                self.meta_description = content
            elif prop == "og:image" and content and not self.og_image:
                self.og_image = content
            elif name == "viewport" and "width=device-width" in content.lower():
                self.has_mobile_viewport = True
        elif t == "a":
            href = attr_map.get("href", "").strip()
            if href:
                self.links.append(href)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg"):
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if t == "title":
            self.in_title = False
        elif t == "h1" and self.in_h1:
            self.in_h1 = False
            h1_text = " ".join("".join(self._cur_h1).split())
            if h1_text:
                self.h1_list.append(h1_text)

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        if self.in_title:
            self.title_parts.append(data)
        if self.in_h1:
            self._cur_h1.append(data)
        cleaned = " ".join(data.split())
        if cleaned:
            self.text_chunks.append(cleaned)


def _robots_allows(url: str, timeout_sec: int = 8) -> bool:
    parsed = urllib.parse.urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    rp = urllib.robotparser.RobotFileParser()
    try:
        req = urllib.request.Request(robots_url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            lines = resp.read().decode("utf-8", errors="ignore").splitlines()
        rp.parse(lines)
        return rp.can_fetch(USER_AGENT, url)
    except Exception:
        return True  # No robots.txt or unreachable -> allow polite single GET


def _extract_social_links(links: list[str], base_url: str) -> dict[str, str | None]:
    socials: dict[str, str | None] = {
        "facebook": None,
        "instagram": None,
        "tiktok": None,
        "youtube": None,
        "whatsapp": None,
    }
    for href in links:
        full = urllib.parse.urljoin(base_url, href)
        low = full.lower()
        if "facebook.com/" in low and "sharer" not in low and not socials["facebook"]:
            socials["facebook"] = full
        elif "instagram.com/" in low and not socials["instagram"]:
            socials["instagram"] = full
        elif "tiktok.com/" in low and not socials["tiktok"]:
            socials["tiktok"] = full
        elif ("youtube.com/" in low or "youtu.be/" in low) and not socials["youtube"]:
            socials["youtube"] = full
        elif ("wa.me/" in low or "api.whatsapp.com/" in low) and not socials["whatsapp"]:
            socials["whatsapp"] = full
    return socials


def inspect_website(url: str, timeout_sec: int = 15) -> dict[str, Any]:
    """Politely fetch a business website and extract marketing/tracking/social signals."""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url.strip()

    result: dict[str, Any] = {
        "requested_url": url,
        "final_url": None,
        "http_status": None,
        "response_time_ms": None,
        "is_https": url.startswith("https://"),
        "robots_allowed": True,
        "has_mobile_viewport": None,
        "title": None,
        "meta_description": None,
        "h1_headings": [],
        "og_image": None,
        "pixels_detected": [],
        "has_tracking_pixel": False,
        "social_links": {},
        "phones_found": [],
        "text_preview": "",
        "degradation_note": None,
    }

    if not _robots_allows(url):
        result["robots_allowed"] = False
        result["degradation_note"] = "Disallowed by robots.txt — skipped per polite crawling policy."
        return result

    t0 = time.monotonic()
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ar,en;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw_bytes = resp.read(1_500_000)  # Cap at 1.5MB
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            html = raw_bytes.decode("utf-8", errors="ignore")
            final_url = resp.geturl()
            result["http_status"] = resp.status
            result["final_url"] = final_url
            result["is_https"] = final_url.startswith("https://")
            result["response_time_ms"] = elapsed_ms
    except urllib.error.HTTPError as e:
        result["http_status"] = e.code
        result["response_time_ms"] = int((time.monotonic() - t0) * 1000)
        result["degradation_note"] = f"HTTP {e.code} received — no bypass attempted."
        return result
    except Exception as e:
        result["response_time_ms"] = int((time.monotonic() - t0) * 1000)
        result["degradation_note"] = f"Fetch error: {e}"
        return result

    parser = _MarketingHTMLParser()
    parser.feed(html)

    pixels = [name for name, pat in PIXEL_PATTERNS.items() if pat.search(html)]
    phones = sorted(set(EG_PHONE_RE.findall(html)))[:5]

    result["has_mobile_viewport"] = parser.has_mobile_viewport
    result["title"] = " ".join("".join(parser.title_parts).split()) or None
    result["meta_description"] = parser.meta_description
    result["h1_headings"] = parser.h1_list[:3]
    result["og_image"] = urllib.parse.urljoin(result["final_url"], parser.og_image) if parser.og_image else None
    result["pixels_detected"] = pixels
    result["has_tracking_pixel"] = len(pixels) > 0
    result["social_links"] = _extract_social_links(parser.links, result["final_url"])
    result["phones_found"] = phones
    result["text_preview"] = " ".join(parser.text_chunks)[:2500]
    return result


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 src/collectors/website_inspector.py <url>")
        sys.exit(1)
    print(json.dumps(inspect_website(sys.argv[1]), ensure_ascii=False, indent=2))
