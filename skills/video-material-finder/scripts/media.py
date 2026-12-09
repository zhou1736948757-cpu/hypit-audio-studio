from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urljoin

from core import Blocked, USER_AGENT, allowed_host, digest, dump, interval, read
from providers import MEDIA_HOSTS, resolve_archive

LIMIT_BYTES = 128 * 1024 * 1024
VIDEO_EXT = {".mp4", ".webm", ".mov", ".mkv", ".ogv", ".avi", ".m4v"}


def command(args, timeout=45):
    try:
        result = subprocess.run(args, capture_output=True, timeout=timeout)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise Blocked(type(exc).__name__) from None
    if result.returncode:
        raise Blocked(Path(args[0]).name + " failed (" + str(result.returncode) + ")")
    return result.stdout


def probe(path):
    import json
    data = json.loads(command(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)], 15))
    video = next((s for s in data["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise Blocked("no video stream")
    try:
        duration = float(data["format"]["duration"])
    except (KeyError, ValueError):
        raise Blocked("video duration unavailable") from None
    if not interval(0, duration):
        raise Blocked("invalid video duration")
    return {"duration": duration, "width": video["width"], "height": video["height"],
            "video_stream": video["index"], "audio": any(s["codec_type"] == "audio" for s in data["streams"])}


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def acquire(rt, candidate):
    if candidate.rights not in {"licensed", "public_domain", "user_permission"}:
        raise Blocked(candidate.rights_note or "permission unverified")
    if candidate.provider == "local":
        path = Path(candidate.media_url)
        if not path.is_file() or path.suffix.lower() not in VIDEO_EXT:
            raise Blocked("user-provided local video missing")
        return path, file_hash(path)
    hosts = MEDIA_HOSTS.get(candidate.provider, ())
    if not hosts:
        raise Blocked("no authorized media adapter")
    # URL is retained in the external provider record only; the cache uses a hash.
    pointer = rt.cache / "media-keys" / (digest([candidate.provider, candidate.external_id, candidate.media_url]) + ".json")
    if pointer.exists():
        sha = read(pointer)["sha256"]
        cached = rt.cache / "objects" / sha
        if cached.is_file():
            rt.event(event="media_cache", provider=candidate.provider)
            return cached, sha
    url = candidate.media_url
    if not url and candidate.provider == "archive":
        url = resolve_archive(rt, candidate)
    if not allowed_host(url, hosts):
        raise Blocked("no supported direct media URL")
    if rt.offline:
        raise Blocked("offline/media cache miss")
    import requests

    objects = rt.cache / "objects"
    objects.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=objects, delete=False) as temp:
        path = Path(temp.name)
    try:
        for _ in range(4):
            rt.reserve(candidate.provider)
            with requests.get(url, stream=True, headers={"User-Agent": USER_AGENT}, allow_redirects=False,
                              timeout=(4, max(1, min(9, rt.deadline - time.monotonic())))) as response:
                rt.event(event="media_http", provider=candidate.provider, status=response.status_code)
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("Location", ""))
                    if not allowed_host(url, hosts):
                        raise Blocked("media redirect outside approved provider")
                    continue
                if response.status_code != 200:
                    raise Blocked("media HTTP " + str(response.status_code))
                length = response.headers.get("Content-Length", "")
                if length.isdigit() and int(length) > LIMIT_BYTES:
                    raise Blocked("source file exceeds 128 MiB")
                content_type = response.headers.get("Content-Type", "").split(";")[0]
                if content_type and not (content_type.startswith("video/") or content_type in
                                         {"application/octet-stream", "application/ogg", "binary/octet-stream"}):
                    raise Blocked("unexpected media content type")
                size = 0
                with path.open("wb") as f:
                    for chunk in response.iter_content(1 << 18):
                        size += len(chunk)
                        if size > LIMIT_BYTES or time.monotonic() >= rt.deadline:
                            raise Blocked("media size or deadline limit")
                        h.update(chunk)
                        f.write(chunk)
                if length.isdigit() and size != int(length):
                    raise Blocked("incomplete media body")
                probe(path)
                sha = h.hexdigest()
                target = objects / sha
                os.replace(path, target)
                dump(pointer, {"sha256": sha})
                return target, sha
        raise Blocked("too many media redirects")
    except requests.RequestException as exc:
        raise Blocked(type(exc).__name__) from None
    finally:
        path.unlink(missing_ok=True)


def windows(candidate, info, seconds, maximum):
    duration = info["duration"]
    length = min(max(seconds or 5, 1), duration)
    if interval(candidate.start_hint, candidate.end_hint) and candidate.end_hint <= duration + 0.05:
        yield round(candidate.start_hint, 3), round(min(candidate.end_hint, duration), 3)
        return
    if candidate.start_hint is not None and 0 <= candidate.start_hint < duration:
        yield round(candidate.start_hint, 3), round(min(candidate.start_hint + length, duration), 3)
        return
    count = min(maximum, max(1, int(duration / length)))
    for i in range(count):
        # Uniform coverage of long footage is coarse. Record the sampled windows, never unseen footage.
        start = min(max((i + 0.5) * duration / count - length / 2, 0), max(0, duration - length))
        yield round(start, 3), round(start + length, 3)


def atomic_ffmpeg(args, dest, timeout=45):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, suffix=dest.suffix, delete=False) as f:
        temp = Path(f.name)
    try:
        command(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args, str(temp)], timeout)
        os.replace(temp, dest)
    finally:
        temp.unlink(missing_ok=True)


def make_frames(path, sha, info, w, cache, output):
    result = []
    for index, ratio in enumerate((0.12, 0.5, 0.88)):
        ts = round(w[0] + (w[1] - w[0]) * ratio, 3)
        name = digest([sha, info["video_stream"], ts]) + ".jpg"
        cached = cache / "frames" / name
        if not cached.is_file():
            atomic_ffmpeg(["-ss", str(ts), "-i", str(path), "-map", "0:" + str(info["video_stream"]),
                           "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "3"], cached, 25)
        if not cached.stat().st_size:
            raise Blocked("empty frame at source timestamp")
        dest = output / (str(index + 1) + ".jpg")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cached, dest)
        result.append({"time": ts, "file": str(dest)})
    return result


def timecode(seconds, separator="."):
    total = round(seconds * 1000)
    h, rem = divmod(total, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02}:{m:02}:{s:02}{separator}{ms:03}"


def audio_model(rt, path, sha, w, model_path, language=None):
    from faster_whisper import WhisperModel

    key = digest([2, sha, w, str(model_path), language])
    cache = rt.cache / "asr" / (key + ".json")
    if cache.exists():
        return read(cache)
    if not hasattr(rt, "asr_model"):
        rt.asr_model = WhisperModel(str(model_path), device="cpu", compute_type="int8", local_files_only=True)
    with tempfile.TemporaryDirectory() as temp:
        wav = Path(temp) / "audio.wav"
        atomic_ffmpeg(["-ss", str(w[0]), "-i", str(path), "-t", str(w[1] - w[0]),
                       "-vn", "-ar", "16000", "-ac", "1"], wav)
        segments, settings = rt.asr_model.transcribe(str(wav), word_timestamps=True, language=language, vad_filter=True)
        segments = list(segments)
        if not segments:
            # The VAD can miss narrowband archival voice and radio transmissions.
            segments, settings = rt.asr_model.transcribe(
                str(wav), word_timestamps=True, language=language, vad_filter=False,
                condition_on_previous_text=False, no_speech_threshold=0.8)
            segments = list(segments)
        cues = [{"start": round(s.start + w[0], 3), "end": round(s.end + w[0], 3), "text": s.text.strip(),
                 "words": [{"start": round(x.start + w[0], 3), "end": round(x.end + w[0], 3), "text": x.word}
                           for x in s.words or []]} for s in segments]
    value = {"method": "faster-whisper ASR, speaker not verified",
             "language": settings.language, "cues": cues}
    dump(cache, value)
    return value


def cut(source, info, w, clip, thumb, proxy=None):
    atomic_ffmpeg(["-ss", str(w[0]), "-i", str(source), "-t", str(w[1] - w[0]),
                   "-map", "0:" + str(info["video_stream"]), "-map", "0:a:0?",
                   "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                   "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"], clip, 90)
    output = probe(clip)
    atomic_ffmpeg(["-ss", str(output["duration"] / 2), "-i", str(clip), "-frames:v", "1",
                   "-vf", "scale=640:-2", "-q:v", "3"], thumb)
    if proxy:
        atomic_ffmpeg(["-i", str(clip), "-vf", "scale='min(960,iw)':-2", "-c:v", "libx264",
                       "-preset", "fast", "-crf", "26", "-c:a", "aac", "-movflags", "+faststart"], proxy)
    return output


def write_subtitles(path, cues, window):
    lines = ["WEBVTT", ""]
    for cue in cues:
        start, end = max(cue["start"], window[0]), min(cue["end"], window[1])
        if end <= start:
            continue
        text = cue["text"]
        if cue.get("words") and (start > cue["start"] or end < cue["end"]):
            words = [w for w in cue["words"] if start <= (w["start"] + w["end"]) / 2 <= end]
            if not words:
                continue
            text = "".join(w["text"] for w in words).strip()
            start, end = max(start, words[0]["start"]), min(end, words[-1]["end"])
            if end <= start:
                continue
        lines.extend([timecode(start - window[0]) + " --> " + timecode(end - window[0]),
                      text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", " "), ""])
    if len(lines) <= 2:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return True

