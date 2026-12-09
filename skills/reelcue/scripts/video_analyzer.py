"""
ReelCue Deterministic Video Physical Analyzer (`video_analyzer.py`)
Pure-local, zero-randomness objective video profiler.
Outputs a reusable `video_profile.json` capturing:
  - Video metadata (duration, fps, width, height, audio presence)
  - Raw RGB pixel-diff scan (hard cuts, motion energy curve, brightness/contrast axes)
  - 0.01 BPM comb-filter tempo candidates fitted to real visual cuts
  - Optional speech detection & word/segment mask via local `faster_whisper`
"""
import hashlib
import json
import math
import os
import subprocess
import tempfile
from typing import Dict, List, Optional, Tuple

import numpy as np

ANALYZER_VERSION = "reelcue.video_analyzer.v1"


def probe_video_meta(video_path: str) -> Dict:
    cmd = [
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", video_path,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    info = json.loads(res.stdout)
    vstream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    astream = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)

    fps_str = vstream.get("avg_frame_rate") or vstream.get("r_frame_rate") or "30/1"
    num, den = fps_str.split("/") if "/" in fps_str else (fps_str, "1")
    fps = float(num) / max(1.0, float(den))
    dur = float(info.get("format", {}).get("duration") or vstream.get("duration") or 0.0)
    return {
        "duration_s": round(dur, 3),
        "fps": round(fps, 4),
        "width": int(vstream.get("width") or 0),
        "height": int(vstream.get("height") or 0),
        "has_audio": astream is not None,
    }


def scan_rgb_motion(
    video_path: str,
    scan_w: int = 160,
    scan_h: int = 90,
    scan_fps: Optional[float] = None,
) -> Dict:
    """Fast raw-RGB frame scan via ffmpeg pipe to measure luma, contrast, motion energy, and visual events."""
    meta = probe_video_meta(video_path)
    eff_fps = float(scan_fps) if scan_fps else min(30.0, max(10.0, meta["fps"]))

    cmd = [
        "ffmpeg", "-v", "error", "-i", video_path,
        "-vf", f"fps={eff_fps:.4f},scale={scan_w}:{scan_h}",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=True)
    raw = np.frombuffer(proc.stdout, dtype=np.uint8)
    frame_bytes = scan_w * scan_h * 3
    n_frames = len(raw) // frame_bytes
    if n_frames < 2:
        return {"scan_fps": eff_fps, "n_frames": n_frames, "events": [], "luma_mean": 0.0, "motion_mean": 0.0}

    frames = raw[: n_frames * frame_bytes].reshape(n_frames, scan_h, scan_w, 3).astype(np.float32)
    # Per-frame luma and contrast
    luma_frames = 0.299 * frames[:, :, :, 0] + 0.587 * frames[:, :, :, 1] + 0.114 * frames[:, :, :, 2]
    luma_mean_seq = np.mean(luma_frames, axis=(1, 2))
    luma_std_seq = np.std(luma_frames, axis=(1, 2))
    # Per-frame mean absolute RGB difference
    diffs = np.mean(np.abs(frames[1:] - frames[:-1]), axis=(1, 2, 3))
    diffs = np.concatenate([[0.0], diffs])

    # Adaptive visual event / cut peak detection
    med = float(np.median(diffs))
    mad = float(np.median(np.abs(diffs - med))) + 1e-4
    hard_thresh = max(12.0, med + 8.0 * mad)
    soft_thresh = max(1.5, med + 3.5 * mad)

    events = []
    min_gap = max(2, int(round(0.22 * eff_fps)))
    last_idx = -min_gap
    for i in range(1, n_frames - 1):
        v = float(diffs[i])
        if v >= soft_thresh and v >= diffs[i - 1] and v >= diffs[i + 1] and (i - last_idx) >= min_gap:
            events.append({
                "t": round(i / eff_fps, 3),
                "diff": round(v, 2),
                "kind": "hard_cut" if v >= hard_thresh else "motion_event",
                "luma": round(float(luma_mean_seq[i]), 2),
            })
            last_idx = i

    # 1-second energy & brightness timeline
    dur_sec = max(1, int(math.ceil(n_frames / eff_fps)))
    sec_motion = []
    sec_luma = []
    for s in range(dur_sec):
        i0 = int(s * eff_fps)
        i1 = min(n_frames, int((s + 1) * eff_fps))
        if i1 > i0:
            sec_motion.append(round(float(np.mean(diffs[i0:i1])), 3))
            sec_luma.append(round(float(np.mean(luma_mean_seq[i0:i1])), 2))

    return {
        "scan_fps": round(eff_fps, 3),
        "n_frames": n_frames,
        "luma_mean": round(float(np.mean(luma_mean_seq)), 2),
        "luma_std_mean": round(float(np.mean(luma_std_seq)), 2),
        "motion_mean": round(float(np.mean(diffs)), 3),
        "motion_p90": round(float(np.percentile(diffs, 90)), 3),
        "hard_cut_count": sum(1 for e in events if e["kind"] == "hard_cut"),
        "events": events,
        "sec_motion": sec_motion,
        "sec_luma": sec_luma,
    }


def fit_comb_tempo_candidates(
    events: List[Dict],
    bpm_lo: float = 85.0,
    bpm_hi: float = 140.0,
    top_k: int = 3,
) -> List[Dict]:
    """
    0.01 BPM comb-filter tempo fit over detected hard cuts / major motion events.
    Returns top tempo candidates with mean phase error in ms.
    """
    hard = [e["t"] for e in events if e.get("kind") == "hard_cut"]
    pts = hard if len(hard) >= 4 else [e["t"] for e in events]
    if len(pts) < 3:
        return []
    ts = np.array(pts, dtype=np.float64)

    # Coarse 0.25 BPM grid
    coarse = []
    for bpm in np.arange(bpm_lo, bpm_hi + 0.01, 0.25):
        beat = 60.0 / bpm
        # Circular mean phase alignment (period = beat)
        ang = 2.0 * math.pi * (ts / beat)
        R = math.hypot(float(np.mean(np.cos(ang))), float(np.mean(np.sin(ang))))
        coarse.append((R, float(bpm)))
    coarse.sort(key=lambda x: x[0], reverse=True)

    # Refine distinct peaks to 0.01 BPM
    picked = []
    for _, b0 in coarse:
        if any(abs(b0 - p["bpm"]) < 4.0 for p in picked):
            continue
        best = None
        for bpm in np.arange(max(bpm_lo, b0 - 0.35), min(bpm_hi, b0 + 0.35) + 0.001, 0.01):
            beat = 60.0 / bpm
            ang = 2.0 * math.pi * (ts / beat)
            phi = math.atan2(float(np.mean(np.sin(ang))), float(np.mean(np.cos(ang))))
            t0 = (phi / (2.0 * math.pi)) * beat
            if t0 < 0:
                t0 += beat
            # Distance to nearest beat
            rem = np.abs(((ts - t0 + 0.5 * beat) % beat) - 0.5 * beat)
            mean_ms = float(np.mean(rem) * 1000.0)
            if best is None or mean_ms < best["mean_error_ms"]:
                best = {"bpm": round(float(bpm), 2), "t0_s": round(float(t0), 4), "mean_error_ms": round(mean_ms, 2)}
        if best:
            picked.append(best)
        if len(picked) >= top_k:
            break
    return picked


def detect_speech_segments(video_path: str, model_size: str = "tiny") -> Dict:
    """Optional local faster-whisper speech presence & timestamp mask."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        wav_path = tmp.name
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", video_path, "-vn", "-ac", "1", "-ar", "16000", wav_path],
            check=True,
        )
        from faster_whisper import WhisperModel

        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        segs_iter, info = model.transcribe(wav_path, vad_filter=True, word_timestamps=False)
        segs = []
        speech_s = 0.0
        for s in segs_iter:
            txt = (s.text or "").strip()
            if txt:
                dur = max(0.0, float(s.end) - float(s.start))
                speech_s += dur
                segs.append({"start": round(float(s.start), 3), "end": round(float(s.end), 3), "text": txt})
        return {
            "has_speech": speech_s >= 1.2,
            "speech_duration_s": round(speech_s, 3),
            "language": getattr(info, "language", ""),
            "segments": segs,
        }
    except Exception as e:
        return {"has_speech": False, "speech_duration_s": 0.0, "segments": [], "error": str(e)}
    finally:
        if os.path.exists(wav_path):
            os.remove(wav_path)


def analyze_video(
    video_path: str,
    check_speech: bool = False,
    out_json: Optional[str] = None,
) -> Dict:
    """Run complete deterministic physical analysis on a video and optionally write `video_profile.json`."""
    meta = probe_video_meta(video_path)
    motion = scan_rgb_motion(video_path)
    tempo_cands = fit_comb_tempo_candidates(motion.get("events", []))
    speech = detect_speech_segments(video_path) if (check_speech and meta.get("has_audio")) else {
        "has_speech": False, "speech_duration_s": 0.0, "segments": [],
    }

    dur = max(1.0, meta["duration_s"])
    cut_rate = motion.get("hard_cut_count", 0) / dur
    # Derive objective 3-axis visual physics summary
    if cut_rate >= 0.45 or motion.get("motion_p90", 0.0) >= 18.0:
        motion_axis = "kinetic_fast_cut"
    elif motion.get("motion_mean", 0.0) >= 2.5 or motion.get("hard_cut_count", 0) >= 4:
        motion_axis = "structured_moderate"
    else:
        motion_axis = "fluid_minimal_glide"

    luma = motion.get("luma_mean", 128.0)
    if luma < 45.0:
        color_axis = "dark_obsidian"
    elif luma > 185.0:
        color_axis = "bright_gallery"
    else:
        color_axis = "balanced_natural"

    vocal_axis = "dialogue_driven" if speech.get("has_speech") else "music_and_foley_driven"

    # File fingerprint (first 2MB + size) for reproducibility lock
    h = hashlib.sha256()
    st = os.stat(video_path)
    h.update(str(st.st_size).encode("utf-8"))
    with open(video_path, "rb") as f:
        h.update(f.read(2 * 1024 * 1024))

    profile = {
        "analyzer_version": ANALYZER_VERSION,
        "video_basename": os.path.basename(video_path),
        "video_fingerprint": h.hexdigest()[:16],
        "meta": meta,
        "visual_axes": {
            "motion": motion_axis,
            "vocal": vocal_axis,
            "color": color_axis,
        },
        "motion": motion,
        "tempo_candidates": tempo_cands,
        "speech": speech,
    }
    if out_json:
        os.makedirs(os.path.dirname(os.path.abspath(out_json)), exist_ok=True)
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(profile, f, ensure_ascii=False, indent=2)
    return profile


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("Usage: py video_analyzer.py <video.mp4> [out_profile.json] [--speech]")
        sys.exit(0)
    vp = sys.argv[1]
    outp = sys.argv[2] if len(sys.argv) >= 3 and not sys.argv[2].startswith("--") else None
    chk = "--speech" in sys.argv
    prof = analyze_video(vp, check_speech=chk, out_json=outp)
    print(json.dumps({
        "video": prof["video_basename"],
        "meta": prof["meta"],
        "axes": prof["visual_axes"],
        "hard_cuts": prof["motion"]["hard_cut_count"],
        "tempo_candidates": prof["tempo_candidates"],
        "has_speech": prof["speech"]["has_speech"],
    }, ensure_ascii=False, indent=2))
