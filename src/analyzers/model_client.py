"""Zero-dependency Model Router supporting Gemini 2-Key Rotation & OpenRouter :free Pool."""

from __future__ import annotations

import base64
import json
import mimetypes
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.core.env_loader import ROOT_DIR, get_key_pool

ROUTER_CONFIG_PATH = ROOT_DIR / "config" / "model_router.json"
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
OPENROUTER_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"


@dataclass
class ModelResponse:
    text: str
    provider: str
    model: str
    route: str
    raw_usage: dict[str, Any] | None = None


class ModelRouterClient:
    """Routes requests across Gemini (2-key round-robin) and OpenRouter (:free pool)."""

    def __init__(self, config_path: Path = ROUTER_CONFIG_PATH, timeout_sec: int = 60) -> None:
        self.config = json.loads(config_path.read_text(encoding="utf-8"))
        self.timeout_sec = timeout_sec
        self.gemini_keys = get_key_pool(self.config["key_pools"]["gemini"]["env_vars"])
        self.openrouter_keys = get_key_pool(self.config["key_pools"]["openrouter"]["env_vars"])
        self._gemini_idx = 0
        self._lock = threading.Lock()
        self._cooldown_until: dict[str, float] = {}

    def _next_gemini_key_order(self) -> list[str]:
        if not self.gemini_keys:
            return []
        with self._lock:
            start = self._gemini_idx % len(self.gemini_keys)
            self._gemini_idx += 1
        return self.gemini_keys[start:] + self.gemini_keys[:start]

    def _is_in_cooldown(self, key: str) -> bool:
        with self._lock:
            return time.monotonic() < self._cooldown_until.get(key, 0.0)

    def _set_cooldown(self, key: str, seconds: float = 180.0) -> None:
        with self._lock:
            self._cooldown_until[key] = time.monotonic() + seconds

    @staticmethod
    def _encode_file(path: Path) -> tuple[str, str]:
        mime, _ = mimetypes.guess_type(str(path))
        mime = mime or "application/octet-stream"
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        return mime, b64

    def _post_json(self, url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _call_gemini(
        self,
        model: str,
        prompt: str,
        system_prompt: str | None = None,
        media_files: list[Path] | None = None,
        expect_json: bool = False,
        temperature: float = 0.2,
        enable_google_search: bool = False,
    ) -> tuple[str, dict[str, Any] | None]:
        keys = self._next_gemini_key_order()
        if not keys:
            raise RuntimeError("No GEMINI_API_KEY / GEMINI_API_KEY_2 configured in .env")

        parts: list[dict[str, Any]] = []
        for fpath in media_files or []:
            mime, b64 = self._encode_file(fpath)
            parts.append({"inline_data": {"mime_type": mime, "data": b64}})
        parts.append({"text": prompt})

        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"temperature": temperature},
        }
        if system_prompt:
            payload["system_instruction"] = {"parts": [{"text": system_prompt}]}
        if expect_json and not enable_google_search:
            payload["generationConfig"]["responseMimeType"] = "application/json"
        if enable_google_search:
            payload["tools"] = [{"google_search": {}}]

        last_err: Exception | None = None
        for key in keys:
            for attempt in range(2):
                try:
                    data = self._post_json(
                        GEMINI_ENDPOINT.format(model=model, key=key),
                        payload,
                        headers={"Content-Type": "application/json"},
                    )
                    candidates = data.get("candidates") or []
                    text_parts = [
                        p.get("text", "")
                        for p in candidates[0].get("content", {}).get("parts", [])
                        if "text" in p
                    ]
                    return "".join(text_parts).strip(), data.get("usageMetadata")
                except urllib.error.HTTPError as e:
                    last_err = RuntimeError(f"Gemini HTTP {e.code} on {model}: {e.read().decode('utf-8', 'ignore')[:250]}")
                    if e.code in (429, 500, 502, 503, 504):
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    break
                except Exception as e:
                    last_err = e
                    time.sleep(1.0)
        raise last_err or RuntimeError(f"Gemini call failed for {model}")

    def _call_openrouter(
        self,
        model: str,
        prompt: str,
        system_prompt: str | None = None,
        media_files: list[Path] | None = None,
        expect_json: bool = False,
        temperature: float = 0.2,
    ) -> tuple[str, dict[str, Any] | None]:
        if not self.openrouter_keys:
            raise RuntimeError("No OPENROUTER_API_KEY configured in .env")

        messages: list[dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        if media_files:
            content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
            for fpath in media_files:
                mime, b64 = self._encode_file(fpath)
                if mime.startswith("image/"):
                    content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
                else:
                    content.append({"type": "input_audio", "input_audio": {"data": b64, "format": fpath.suffix.lstrip(".") or "mp3"}})
            messages.append({"role": "user", "content": content})
        else:
            messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if expect_json:
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Authorization": f"Bearer {self.openrouter_keys[0]}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://marketing-agency.local",
            "X-Title": "Agency Intelligence Platform",
        }

        last_err: Exception | None = None
        max_attempts = 1 if media_files else 2
        for attempt in range(max_attempts):
            try:
                data = self._post_json(OPENROUTER_ENDPOINT, payload, headers=headers)
                msg = data["choices"][0]["message"]
                text = (msg.get("content") or msg.get("reasoning") or "").strip()
                return text, data.get("usage")
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "ignore")[:250]
                last_err = RuntimeError(f"OpenRouter HTTP {e.code} on {model}: {body}")
                if e.code in (429, 503):
                    self._set_cooldown(f"openrouter/{model}", 180.0)
                    break
                if e.code in (500, 502, 504) and attempt + 1 < max_attempts:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                break
            except TimeoutError:
                self._set_cooldown(f"openrouter/{model}", 120.0)
                last_err = TimeoutError(f"OpenRouter timeout ({self.timeout_sec}s) on {model}")
                break
            except Exception as e:
                last_err = e
                break
        raise last_err or RuntimeError(f"OpenRouter call failed for {model}")

    def call_route(
        self,
        route_name: str,
        prompt: str,
        system_prompt: str | None = None,
        media_files: list[Path] | None = None,
        expect_json: bool = False,
        temperature: float = 0.2,
        enable_google_search: bool = False,
    ) -> ModelResponse:
        """Execute a named route from config/model_router.json with automatic fallback."""
        route = self.config["routes"].get(route_name)
        if not route:
            raise KeyError(f"Unknown route: {route_name}")

        candidates = [route["primary"]] + list(route.get("fallback", []))
        active_candidates = [c for c in candidates if not self._is_in_cooldown(f"{c['provider']}/{c['model']}")]
        if not active_candidates:
            active_candidates = candidates
        errors: list[str] = []
        for entry in active_candidates:
            provider = entry["provider"]
            model = entry["model"]
            try:
                if provider == "gemini":
                    text, usage = self._call_gemini(
                        model, prompt, system_prompt, media_files, expect_json, temperature, enable_google_search
                    )
                elif provider == "openrouter":
                    text, usage = self._call_openrouter(model, prompt, system_prompt, media_files, expect_json, temperature)
                else:
                    raise ValueError(f"Unsupported provider: {provider}")
                if text:
                    return ModelResponse(text=text, provider=provider, model=model, route=route_name, raw_usage=usage)
                errors.append(f"{provider}/{model}: empty response")
            except Exception as exc:
                errors.append(f"{provider}/{model}: {exc}")

        raise RuntimeError(f"All candidates failed for route '{route_name}': " + " | ".join(errors))
