from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import importlib.util
import json
import os
import re
import shutil
import sys
import time
import unicodedata
from pathlib import Path

from core import Blocked, Candidate, DIMENSIONS, PROFILES, Runtime, digest, dump, https, interval, number, plan_load, read
from media import acquire, audio_model, cut, file_hash, make_frames, probe, windows, write_subtitles
from providers import KEYS, PROVIDERS, commons, commons_file_titles, nasa_resources
from reports import write_reports


def from_dict(row):
    fields = {field.name for field in dataclasses.fields(Candidate)}
    return Candidate(**{k: v for k, v in row.items() if k in fields})


def terms(text):
    words = re.findall(r"[\w]+", unicodedata.normalize("NFKC", text).casefold())
    return {w for w in words if len(w) > 2}


def lexical(row, seg):
    title = terms(row.title)
    best = 0.0
    for q in seg["queries"]:
        tokens = terms(q)
        if tokens:
            score = (2 * len(tokens & title) + len(tokens & terms(row.description[:1200]))) / (3 * len(tokens))
            best = max(best, score)
    return best


def external_candidates(seg, plan_path):
    for row in seg.get("discoveries", []):
        if not https(row.get("url")) or not row.get("title"):
            raise ValueError("Discovery requires observed HTTPS source and title")
        start, end = number(row.get("start")), number(row.get("end"))
        if start is not None and start < 0:
            raise ValueError("Negative discovery timestamp")
        yield Candidate("web", row["url"], row["title"], row["url"], row.get("kind", "reference"),
                        row.get("description", ""), row.get("date", ""), row.get("creator", ""),
                        rights="restricted", rights_note=row.get("restriction") or "No authorized download path from this discovery.",
                        snippet=row.get("snippet", ""), start_hint=start, end_hint=end if interval(start, end) else None,
                        evidence_url=row.get("evidence_url", "") if https(row.get("evidence_url")) else row["url"])
    for row in seg.get("local_sources", []):
        media = Path(row["file"])
        if not media.is_absolute():
            media = (plan_path.parent / media).resolve()
        if not row.get("permission", "").strip():
            raise ValueError("Local footage requires user-supplied ownership or permission evidence")
        start, end = number(row.get("start")), number(row.get("end"))
        yield Candidate("local", str(media), row.get("title") or media.name,
                        row.get("url", "") if https(row.get("url")) else "", row.get("kind", "local"),
                        creator=row.get("creator", ""), date=row.get("date", ""), media_url=str(media),
                        rights="user_permission", rights_note=row["permission"], start_hint=start,
                        end_hint=end if interval(start, end) else None, credit=row.get("credit", ""))


def search(seg, rt, profile, names, plan_path, offset=0):
    rounds, limit, _, _ = PROFILES[profile]
    selected = [(p, PROVIDERS[p][0]) for p in names if seg["kind"] in PROVIDERS[p][1]]
    results = list(external_candidates(seg, plan_path))
    status = {}
    if offset == 0 and "nasa" in names:
        try:
            results.extend(nasa_resources(rt, seg))
        except Blocked as exc:
            rt.event(event="publisher_source_blocked", provider="nasa", segment=seg["id"], reason=str(exc))
    if offset == 0 and "commons" in names:
        for title in commons_file_titles(seg):
            try:
                for hit in commons(rt, title, 1, seg):
                    hit.route = "source_file"
                    results.append(hit)
            except Blocked as exc:
                rt.event(event="source_file_blocked", provider="commons", segment=seg["id"], reason=str(exc))
    queries = list(dict.fromkeys(q.strip() for q in seg["queries"]))[offset:offset + rounds]
    for name, _ in selected:
        if name in KEYS and not os.getenv(KEYS[name]):
            status[name] = {"state": "BLOCKED", "reasons": [KEYS[name] + " missing"], "returned": 0}
    for qidx, query in enumerate(queries, offset):
        def call(name, adapter):
            phase_started = time.monotonic()
            try:
                hits = list(adapter(rt, query, limit, seg))
                for c in hits:
                    c.route = f"query:{qidx + 1}"
                    c.sources.append({"provider": name, "query": query})
                state, reason = "OK", ""
            except Blocked as exc:
                hits, state, reason = [], "BLOCKED", str(exc)
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                hits, state, reason = [], "ERROR", "upstream schema: " + type(exc).__name__
            rt.event(event="search", provider=name, segment=seg["id"], query_index=qidx + 1, state=state,
                     reason=reason, returned=len(hits), elapsed_seconds=round(time.monotonic() - phase_started, 3))
            return name, hits, state, reason
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(call, p, func) for p, func in selected if p not in KEYS or os.getenv(KEYS[p])]
            for future in futures:
                name, hits, state, reason = future.result()
                results.extend(hits)
                s = status.setdefault(name, {"state": state, "reasons": [], "returned": 0})
                if state == "OK":
                    s["state"] = state
                if reason and reason not in s["reasons"]:
                    s["reasons"].append(reason)
                s["returned"] += len(hits)
    unique = {}
    for c in results:
        key = c.dedup if c.source_url else ("local:" + c.external_id, c.start_hint)
        prev = unique.get(key)
        if prev is None:
            unique[key] = c
        elif c.rights in {"licensed", "public_domain", "user_permission"} and prev.rights not in {"licensed", "public_domain", "user_permission"}:
            c.sources.extend(prev.sources)
            unique[key] = c
        else:
            prev.sources.extend(c.sources)
    return sorted(unique.values(), key=lambda c: (
        c.provider in {"local", "nasa_resource"}, c.rights in {"licensed", "public_domain"}, bool(c.snippet), lexical(c, seg)
    ), reverse=True), status


def stage_segment(out, rt, seg, candidates, args, profile, previously=None):
    _, _, window_max, _ = PROFILES[profile]
    stage = dict(previously or {})
    count = 0
    for c in candidates:
        if c.id in stage or c.rights not in {"licensed", "public_domain", "user_permission"}:
            continue
        if count >= args.inspect or time.monotonic() >= rt.deadline:
            break
        count += 1
        record = {"items": []}
        stage[c.id] = record
        try:
            source, sha = acquire(rt, c)
            info = probe(source)
            if info["height"] < seg.get("min_height", 0):
                raise Blocked("minimum source height not met")
            record.update({"source": str(source), "sha256": sha, "info": info})
            for i, w in enumerate(windows(c, info, seg.get("seconds", 5), window_max)):
                if time.monotonic() >= rt.deadline:
                    break
                item = {"index": i, "window": w}
                folder = out / "review" / seg["id"] / c.id / str(i)
                item["frames"] = make_frames(source, sha, info, w, rt.cache, folder)
                if args.asr_model and info["audio"] and (seg["kind"] in {"quote", "speaker"} or seg.get("quote")):
                    try:
                        item["audio"] = audio_model(rt, source, sha, w, args.asr_model, seg.get("language"))
                    except (ImportError, RuntimeError, ValueError, OSError, Blocked) as exc:
                        item["audio_error"] = type(exc).__name__
                record["items"].append(item)
            rt.event(event="stage", segment=seg["id"], candidate=c.id, provider=c.provider, windows=len(record["items"]))
        except (Blocked, OSError) as exc:
            record["reason"] = str(exc) if isinstance(exc, Blocked) else type(exc).__name__
            rt.event(event="stage_blocked", segment=seg["id"], candidate=c.id, provider=c.provider, reason=record["reason"])
    return stage


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return "".join(ch for ch in text if ch.isalnum())


def reviewed(seg, row, item, decision):
    if not isinstance(decision, dict):
        return None
    hard = decision.get("hard", [])
    if hard != ["pass"] * len(seg.get("hard", [])):
        return None
    if not decision.get("method") or not decision.get("reason"):
        return None
    if decision.get("visual_reviewed") is not True:
        return None
    if seg["kind"] in {"visual", "emotion", "stock"} and not decision.get("description"):
        return None
    if seg["kind"] == "emotion" and not decision.get("mood_evidence"):
        return None
    if seg["kind"] in {"speaker", "event", "quote"}:
        proof = decision.get("source_evidence")
        if not isinstance(proof, str) or not proof.strip() or decision.get("source_verified") is not True:
            return None
    if seg["kind"] in {"speaker", "quote"} or seg.get("quote"):
        if decision.get("speech_verified") is not True or not decision.get("spoken_text"):
            return None
        if seg.get("quote") and normalize(seg["quote"]) not in normalize(decision["spoken_text"]):
            return None
    weights = dict(DIMENSIONS[seg["kind"]])
    if seg.get("quote"):
        weights.setdefault("speech", 4)
    scores = decision.get("scores", {})
    essential = {"visual", "semantic"}
    if seg["kind"] in {"quote", "speaker"}:
        essential = {"semantic", "speech", "source"}
    elif seg["kind"] == "event":
        essential.add("source")
    elif seg["kind"] == "emotion":
        essential.add("mood")
    valid = {k: number(v) for k, v in scores.items() if k in weights and number(v) is not None and 0 <= v <= 100}
    if seg.get("quote"):
        essential.add("speech")
    if not essential.issubset(valid) or min(valid[k] for k in essential) < 60:
        return None
    score = sum(weights[k] * v for k, v in valid.items()) / sum(weights[k] for k in valid)
    if score < 65:
        return None
    w = decision.get("window", item["window"])
    if not isinstance(w, (list, tuple)) or len(w) != 2 or not interval(*w):
        return None
    if w[0] < item["window"][0] - 0.001 or w[1] > item["window"][1] + 0.001:
        return None
    spoken = decision.get("spoken_window")
    if spoken is not None and (not isinstance(spoken, list) or len(spoken) != 2 or
                               not interval(*spoken) or spoken[0] < w[0] or spoken[1] > w[1]):
        return None
    if seg.get("strict_seconds") and abs((w[1] - w[0]) - seg["seconds"]) > 0.25:
        return None
    return score, w, valid


def output_result(out, seg, row, record, item, review, score, window, axes, args):
    path = Path(record["source"])
    result = {**row, "status": "VERIFIED", "window": window, "duration_seconds": round(window[1] - window[0], 3),
              "validation": review["method"], "visual_validation": "reviewed",
              "visual_description": review.get("description", ""), "mood_evidence": review.get("mood_evidence", ""),
              "spoken_text": review.get("spoken_text", ""), "spoken_window": review.get("spoken_window"),
              "role": review.get("role", ""),
              "context": review.get("context", ""), "source_evidence": review.get("source_evidence", ""),
              "reason": review["reason"], "score": round(score, 2), "scores": axes,
              "resolution": [record["info"]["width"], record["info"]["height"]],
              "source_sha256": record["sha256"],
              "review_frames": [{**f, "file": Path(f["file"]).relative_to(out).as_posix()} for f in item["frames"]],
              "download_status": "PREVIEW_ONLY" if args.no_export else "PENDING"}
    if args.no_export:
        return result
    tag = row["id"] + "-" + str(item["index"])
    clip = out / "clips" / seg["id"] / (tag + ".mp4")
    thumb = out / "thumbnails" / seg["id"] / (tag + ".jpg")
    proxy = out / "proxies" / seg["id"] / (tag + ".mp4") if args.proxy else None
    buffer = seg.get("buffer_seconds", 0)
    export_w = [max(0, window[0] - buffer), min(record["info"]["duration"], window[1] + buffer)]
    try:
        if file_hash(path) != record["sha256"]:
            raise Blocked("source changed since verification")
        info = cut(path, record["info"], export_w, clip, thumb, proxy)
        result.update({"clip": clip.relative_to(out).as_posix(), "thumbnail": thumb.relative_to(out).as_posix(),
                       "export_window": export_w, "export_duration_seconds": info["duration"],
                       "export_resolution": [info["width"], info["height"]], "download_status": "EXPORTED"})
        if proxy:
            result["proxy"] = proxy.relative_to(out).as_posix()
        subs = out / "subtitles" / seg["id"] / (tag + ".vtt")
        cues = item.get("audio", {}).get("cues", [])
        subtitle_method = item.get("audio", {}).get("method")
        if review.get("spoken_window") and review.get("speech_verified") is True:
            start, end = review["spoken_window"]
            cues = [{"start": start, "end": end, "text": review["spoken_text"]}]
            subtitle_method = review["method"]
        if write_subtitles(subs, cues, export_w):
            result["subtitle"] = subs.relative_to(out).as_posix()
            result["subtitle_method"] = subtitle_method
    except (Blocked, OSError) as exc:
        result.update({"download_status": "BLOCKED", "export_failure": str(exc) if isinstance(exc, Blocked) else type(exc).__name__})
    return result


def review_contract(seg):
    fields = ("id", "kind", "brief", "hard", "preferences", "quote", "language",
              "seconds", "strict_seconds", "min_height", "reference_image")
    values = {k: seg[k] for k in fields if k in seg}
    if seg.get("reference_image"):
        values["reference_sha256"] = file_hash(Path(seg["reference_image"]))
    return digest(values)


def qualified_windows(seg, current, reviews):
    for candidate in current["candidates"]:
        record = current["staged"].get(candidate["id"], {})
        for item in record.get("items", []):
            key = f"{seg['id']}/{candidate['id']}/{item['index']}"
            decision = reviews.get(key)
            verdict = reviewed(seg, candidate, item, decision)
            if verdict:
                yield verdict, candidate, record, item, decision


def publish(out, plan, state, args):
    manual = read(args.reviews) if args.reviews else {}
    groups = []
    for seg in plan["segments"]:
        sid = seg["id"]
        current = state[sid]
        if current.get("review_contract") != review_contract(seg):
            raise ValueError("Stage the current brief and hard criteria before publishing: " + sid)
        chosen = list(qualified_windows(seg, current, manual))
        leads = []
        for candidate in current["candidates"]:
            record = current["staged"].get(candidate["id"], {})
            clean = {k: v for k, v in candidate.items() if k != "media_url"}
            clean.update({"status": "RESTRICTED" if candidate["rights"] in {"restricted", "unknown"} else "UNVERIFIED",
                          "download_status": "RESTRICTED" if candidate["rights"] in {"restricted", "unknown"} else "NOT_EXPORTED",
                          "visual_validation": "sample_available" if record.get("items") else "not_completed",
                          "validation": "index_hint" if candidate.get("snippet") or candidate.get("start_hint") is not None else "metadata_only",
                          "sample_windows": [i["window"] for i in record.get("items", [])],
                          "reason": record.get("reason", "")})
            leads.append(clean)
        qualified, hashes, ids = [], set(), set()
        for verdict, candidate, record, item, decision in sorted(chosen, key=lambda found: found[0][0], reverse=True):
            origin = candidate["source_url"] or candidate["external_id"]
            if record["sha256"] in hashes or origin in ids:
                continue
            hashes.add(record["sha256"])
            ids.add(origin)
            clean = {k: v for k, v in candidate.items() if k != "media_url"}
            qualified.append(output_result(out, seg, clean, record, item, decision, *verdict, args))
            if len(qualified) >= args.keep:
                break
        qualified_ids = {q["id"] for q in qualified}
        groups.append({"segment": seg, "status": "VERIFIED" if qualified else "NO_VERIFIED_RESULT",
                       "providers": current["providers"], "qualified": qualified,
                       "leads": [lead for lead in leads if lead["id"] not in qualified_ids]})
    summary = {"qualified_count": sum(len(g["qualified"]) for g in groups),
               "clip_count": sum(bool(r.get("clip")) for g in groups for r in g["qualified"]),
               "stage_network_requests": sum(s.get("request_count", 0) for s in state.values()),
               "api_reserved_upper_bound_usd": sum(s.get("api_reserved_upper_bound_usd", 0) for s in state.values())}
    write_reports(out, plan, groups, summary)
    return {g["segment"]["id"] for g in groups if not g["qualified"]}


def has_asr_model(path):
    return path is not None and all((path / filename).is_file()
                                    for filename in ("model.bin", "config.json", "tokenizer.json"))


def resolve_asr_model(explicit):
    if explicit is not None:
        return explicit if has_asr_model(explicit) else None
    hub = Path(os.getenv("HF_HUB_CACHE") or Path(os.getenv("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub")
    snapshots = hub / "models--Systran--faster-whisper-base" / "snapshots"
    return next((p for p in sorted(snapshots.glob("*")) if has_asr_model(p)), None)


def doctor(args):
    required = {
        "python_3_10_or_newer": sys.version_info >= (3, 10),
        "requests": importlib.util.find_spec("requests") is not None,
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "ffprobe": bool(shutil.which("ffprobe")),
    }
    asr_package = importlib.util.find_spec("faster_whisper") is not None
    local_model = resolve_asr_model(args.asr_model)
    budgets = read(args.budget) if args.budget else {}
    return {
        "python": sys.version.split()[0],
        "required": required,
        "missing_required": [name for name, available in required.items() if not available],
        "visual_review": "host_agent",
        "optional_asr": {
            "faster_whisper": asr_package,
            "local_model": local_model is not None,
            "model_configured": args.asr_model is not None,
        },
        "providers": {
            name: {
                "types": sorted(types), "access": access,
                "missing": ([KEYS[name]] if name in KEYS and not os.getenv(KEYS[name]) else [])
                + (["provider_budget"] if access == "budget" and not budgets.get(name) else []),
            }
            for name, (_, types, access) in PROVIDERS.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Search verified sources, stage media evidence and export approved edits.")
    parser.add_argument("command", choices=("doctor", "run", "stage", "publish"))
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache" / "video-material-finder")
    parser.add_argument("--providers", default="commons,archive,nasa,pexels,pixabay,filmot,find_scene")
    parser.add_argument("--budget", type=Path)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--asr-model", type=Path, default=os.getenv("VMF_ASR_MODEL_DIR"))
    parser.add_argument("--inspect", type=int, default=4)
    parser.add_argument("--seconds-limit", type=int, default=100)
    parser.add_argument("--calls-limit", type=int)
    parser.add_argument("--keep", type=int, choices=range(1, 6), default=4)
    parser.add_argument("--query-offset", type=int, default=0)
    parser.add_argument("--proxy", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--no-export", action="store_true")
    args = parser.parse_args()
    if args.command == "doctor":
        print(json.dumps(doctor(args), indent=2))
        return
    if not args.plan or not args.out or args.inspect < 0 or args.seconds_limit <= 0 or args.query_offset < 0:
        parser.error("Valid --plan and --out required, and check numeric limits")
    plan = plan_load(args.plan)
    profile = plan.setdefault("profile", "balanced")
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    state_path = args.out / "review_index.json"
    if args.command == "publish":
        publish(args.out, plan, read(state_path), args)
        print(args.out / "manifest.json")
        return
    if not args.offline and importlib.util.find_spec("requests") is None:
        parser.error("Online search requires requests. Install with python -m pip install -r requirements.txt.")
    needs_asr = any(s["kind"] in {"speaker", "quote"} or s.get("quote") for s in plan["segments"])
    args.asr_model = resolve_asr_model(args.asr_model) if needs_asr else None
    if args.inspect and (not shutil.which("ffmpeg") or not shutil.which("ffprobe")):
        parser.error("FFmpeg and ffprobe are required to stage actual video. Use --inspect 0 for metadata only.")
    names = list(dict.fromkeys(p.strip() for p in args.providers.split(",") if p.strip()))
    if any(n not in PROVIDERS for n in names):
        parser.error("Unknown provider")
    branches, _, _, default_calls = PROFILES[profile]
    budgets = read(args.budget) if args.budget else {}
    if args.budget and args.query_offset:
        parser.error("Use one budgeted run per project; continuation can use free providers")
    state = read(state_path) if args.query_offset and state_path.exists() else {}
    rt = Runtime(args.cache.resolve(), args.out / "search_log.jsonl", args.calls_limit or default_calls,
                 args.seconds_limit, budgets, args.offline)
    for offset in ([args.query_offset, args.query_offset + branches] if args.command == "run" else [args.query_offset]):
        for seg in plan["segments"]:
            sid = seg["id"]
            if offset > args.query_offset and (sid not in pending or len(seg["queries"]) <= offset):
                continue
            old = state.get(sid, {})
            contract = review_contract(seg)
            if old and old.get("review_contract") != contract:
                raise ValueError("Criteria changed. Run stage with no query offset: " + sid)
            before = rt.calls
            paid_before = sum(pair[1] for pair in rt.paid.values())
            candidates, statuses = search(seg, rt, profile, names, args.plan, offset)
            previous = [from_dict(c) for c in old.get("candidates", [])]
            merged = {c.id: c for c in previous}
            merged.update({c.id: c for c in candidates})
            ranked = candidates + [c for c in previous if c.id not in {n.id for n in candidates}]
            staged = stage_segment(args.out, rt, seg, ranked, args, profile, old.get("staged"))
            saved_statuses = old.get("providers", {})
            for name, status in statuses.items():
                prior = saved_statuses.get(name)
                if prior:
                    status["returned"] += prior["returned"]
                    status["reasons"] = list(dict.fromkeys(prior["reasons"] + status["reasons"]))
                    if prior["state"] == "OK":
                        status["state"] = "OK"
                saved_statuses[name] = status
            state[sid] = {"candidates": [c.as_dict() for c in merged.values()], "staged": staged, "providers": saved_statuses,
                          "review_contract": contract,
                          "request_count": old.get("request_count", 0) + rt.calls - before,
                          "api_reserved_upper_bound_usd": old.get("api_reserved_upper_bound_usd", 0) +
                          sum(pair[1] for pair in rt.paid.values()) - paid_before}
            dump(state_path, state)
        manual = read(args.reviews) if args.reviews else {}
        pending = {seg["id"] for seg in plan["segments"]
                   if next(qualified_windows(seg, state[seg["id"]], manual), None) is None}
        if not pending:
            break
    publish(args.out, plan, state, args)
    print(args.out / "manifest.json")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError) as exc:
        print(f"Invalid input or local I/O: {exc}", file=sys.stderr)
        sys.exit(2)
