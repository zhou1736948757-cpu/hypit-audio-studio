from __future__ import annotations

import dataclasses
import hashlib
import html
import json
import math
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit


USER_AGENT = "VideoMaterialFinder/1.0 (local Codex skill; media research)"
PROFILES = {"economy": (1, 6, 2, 18), "balanced": (2, 8, 4, 48), "quality": (3, 10, 6, 90)}
KINDS = {"speaker", "quote", "visual", "emotion", "event", "stock"}
DIMENSIONS = {
    "speaker": {"semantic": 2, "speech": 4, "source": 4},
    "quote": {"semantic": 2, "speech": 5, "source": 3},
    "visual": {"semantic": 2, "visual": 5, "quality": 1, "editing": 2},
    "emotion": {"semantic": 2, "visual": 3, "mood": 4, "editing": 1},
    "event": {"semantic": 3, "visual": 2, "source": 4, "quality": 1},
    "stock": {"semantic": 2, "visual": 5, "quality": 1, "editing": 2},
}


class Blocked(Exception):
    pass


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    os.replace(f.name, path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def https(value):
    try:
        parts = urlsplit(value or "")
        return parts.scheme == "https" and bool(parts.hostname) and not parts.username and not parts.password
    except ValueError:
        return False


def allowed_host(url, hosts):
    return https(url) and any(urlsplit(url).hostname == h or urlsplit(url).hostname.endswith("." + h) for h in hosts)


def simple_text(value):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(value or ""))).split())


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def interval(start, end):
    a, b = number(start), number(end)
    return a is not None and b is not None and 0 <= a < b


def plan_load(path):
    plan = read(path)
    if not isinstance(plan, dict) or plan.get("mode", "A") not in {"A", "B", "C", "D"}:
        raise ValueError("Expected plan object with mode A/B/C/D")
    if plan.get("profile", "balanced") not in PROFILES:
        raise ValueError("Unknown profile")
    ids = set()
    segments = plan.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("Plan needs at least one segment")
    for seg in segments:
        sid = seg["id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", sid) or sid in ids:
            raise ValueError("Segment IDs must be unique and path-safe")
        ids.add(sid)
        if seg["kind"] not in KINDS or not seg["brief"].strip():
            raise ValueError("Invalid kind or empty brief")
        if not isinstance(seg["queries"], list) or not all(isinstance(q, str) and q.strip() for q in seg["queries"]):
            raise ValueError("queries must be a list of nonempty strings")
        for key in ("hard", "preferences"):
            if not isinstance(seg.get(key, []), list) or not all(isinstance(x, str) and x.strip() for x in seg.get(key, [])):
                raise ValueError("hard and preferences must be lists of nonempty strings")
        for key in ("seconds", "min_height", "buffer_seconds"):
            if key in seg and (number(seg[key]) is None or not 0 <= seg[key] <= 86400):
                raise ValueError("Invalid numeric segment setting: " + key)
        if seg.get("strict_seconds") and not seg.get("seconds"):
            raise ValueError("strict_seconds requires a positive seconds value")
        if seg.get("reference_image"):
            ref = Path(seg["reference_image"])
            ref = (path.parent / ref).resolve() if not ref.is_absolute() else ref
            if not ref.is_file():
                raise ValueError("Reference image missing")
            seg["reference_image"] = str(ref)
    return plan


@dataclasses.dataclass
class Candidate:
    provider: str
    external_id: str
    title: str
    source_url: str
    kind: str
    description: str = ""
    date: str = ""
    creator: str = ""
    media_url: str = ""
    license_url: str = ""
    license_label: str = ""
    rights: str = "unknown"
    rights_note: str = ""
    snippet: str = ""
    start_hint: float | None = None
    end_hint: float | None = None
    duration: float | None = None
    credit: str = ""
    evidence_url: str = ""
    route: str = ""
    sources: list = dataclasses.field(default_factory=list)

    @property
    def id(self):
        # Provider identifiers remain stable across query variants and rankings.
        return digest([self.provider, self.external_id, self.start_hint])[:16]

    @property
    def dedup(self):
        u = urlsplit(self.source_url)
        canonical = self.external_id.split(":")[0] if self.provider == "filmot" else u.netloc + u.path
        if u.hostname in {"www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be"}:
            from urllib.parse import parse_qs
            video = parse_qs(u.query).get("v", [u.path.rsplit("/", 1)[-1]])[0]
            canonical = "youtube:" + video
        return canonical.rstrip("/"), round(self.start_hint, 1) if self.start_hint is not None else None

    def as_dict(self):
        return {"id": self.id, **dataclasses.asdict(self)}


class Runtime:
    def __init__(self, cache, log, calls, seconds, budgets=None, offline=False):
        self.cache = cache
        self.log = log
        self.max_calls = calls
        self.deadline = time.monotonic() + seconds
        self.budgets = budgets or {}
        for entry in self.budgets.values():
            if (number(entry["max_usd"]) is None or number(entry["usd_per_call_ceiling"]) is None
                    or entry["max_usd"] <= 0 or entry["usd_per_call_ceiling"] <= 0
                    or not isinstance(entry["max_calls"], int) or entry["max_calls"] <= 0):
                raise ValueError("Budget needs positive max_usd, usd_per_call_ceiling and integer max_calls")
        self.offline = offline
        self.calls = 0
        self.paid = {}
        self.lock = threading.Lock()

    def event(self, **fields):
        with self.lock:
            self.log.parent.mkdir(parents=True, exist_ok=True)
            with self.log.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **fields}, ensure_ascii=False) + "\n")

    def reserve(self, provider, paid=False):
        with self.lock:
            if self.offline or self.calls >= self.max_calls or time.monotonic() >= self.deadline:
                raise Blocked("offline/call limit/deadline")
            if paid:
                budget = self.budgets.get(provider)
                if not budget:
                    raise Blocked("explicit provider budget missing")
                calls, usd = self.paid.get(provider, (0, 0))
                cost = budget["usd_per_call_ceiling"]
                if calls >= budget["max_calls"] or usd + cost > budget["max_usd"] + 1e-10:
                    raise Blocked("provider budget exhausted")
                self.paid[provider] = calls + 1, usd + cost
            self.calls += 1

    def json(self, provider, url, *, params=None, data=None, headers=None, paid=False, ttl=86400, text=False):
        headers = headers or {}
        key = digest([provider, url, params, data, headers, text])
        path = self.cache / "http" / (key + ".json")
        if path.exists() and time.time() - path.stat().st_mtime < ttl:
            self.event(provider=provider, event="http_cache")
            return read(path)
        if paid and provider not in self.budgets:
            raise Blocked("explicit provider budget missing")
        if self.offline:
            raise Blocked("offline/cache miss")
        import requests

        for attempt in range(1 if paid or data is not None else 2):
            self.reserve(provider, paid)
            started = time.monotonic()
            try:
                response = requests.request(
                    "POST" if data is not None else "GET", url, params=params, json=data,
                    headers={"User-Agent": USER_AGENT, **headers}, allow_redirects=False,
                    timeout=(4, max(1, min(9, self.deadline - started))),
                )
                status = response.status_code
                self.event(provider=provider, event="http", status=status, elapsed_seconds=round(time.monotonic() - started, 3))
                if status in (401, 402, 403, 429):
                    raise Blocked("HTTP " + str(status))
                if status >= 500 and attempt == 0 and not paid and data is None:
                    continue
                if status != 200:
                    raise Blocked("HTTP " + str(status))
                result = response.text if text else response.json()
                dump(path, result)
                return result
            except requests.RequestException as exc:
                self.event(provider=provider, event="transport", error=type(exc).__name__)
                if paid or data is not None or attempt:
                    raise Blocked(type(exc).__name__) from None
            except ValueError:
                raise Blocked("invalid JSON response") from None
        raise Blocked("upstream unavailable")

