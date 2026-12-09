"""Unified Audio Bridge for Hypit + ReelCue + Sound-Skills.

Integrates:
  - Hypit (rendered video, clean speech stems, NarrativeAlignment/Timeline cues, Studio SVML round-trip)
  - ReelCue (reference-matched original scoring, SampleRadar/Freesound CC0 fetching, dialogue ducking, -14 LUFS finish)
  - Sound-Skills:
      * sfx-sources (Pixabay / Freesound / Mixkit / Kenney SFX clips -> probe-sfx / render-fx)
      * procedural-audio (audio_kit noise_sweep / sub_drop / reverse / K-weighted checks -> render-fx)
      * audio-mixing (FFmpeg gentle vocal cleanup, multi-track amix + two-pass linear loudnorm -> clean-voice / mix-ffmpeg)

Safety guardrail:
  Enforces the native AI-video audio guardrail via `forbidden_windows` in `render-fx` so SFX cues never
  land on AI video model native-audio shots (Seedance / MiniMax H3 / Gemini Omni / Veo).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import soundfile as sf

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import arrange  # noqa: E402
import loop_fetcher  # noqa: E402
import studio_mixer as mix  # noqa: E402

SR = 48000

# Sibling Sound-Skills auto-discovery (works inside plugin skills/ or standalone skills/)
_SKILLS_PARENT = SCRIPT_DIR.parent.parent
PROCEDURAL_SCRIPTS = _SKILLS_PARENT / "procedural-audio" / "scripts"
SFX_SOURCES_SCRIPT = _SKILLS_PARENT / "sfx-sources" / "scripts" / "sfx.py"


def _load_audio_kit():
    if PROCEDURAL_SCRIPTS.exists() and str(PROCEDURAL_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(PROCEDURAL_SCRIPTS))
    import audio_kit as ak  # type: ignore
    return ak


def _run(cmd: List[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return proc.stdout


def _db_to_lin(db_val: float) -> float:
    return float(10.0 ** (db_val / 20.0))


def probe_streams(video_path: Path) -> Dict[str, Any]:
    raw = _run([
        "ffprobe", "-v", "error",
        "-show_format", "-show_streams", "-of", "json",
        str(video_path),
    ])
    info = json.loads(raw)
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    if v is None:
        raise ValueError(f"No video stream found in {video_path}")
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fps_str = v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1"
    if "/" in fps_str:
        num, den = fps_str.split("/", 1)
        fps = float(num) / max(1.0, float(den))
    else:
        fps = float(fps_str)
    dur_str = v.get("duration") or info.get("format", {}).get("duration")
    if dur_str is None:
        raise ValueError(f"Cannot determine duration for {video_path}")
    duration = float(dur_str)
    start_time = float(v.get("start_time", 0.0) or 0.0)
    return {
        "duration": duration,
        "start_time": start_time,
        "fps": round(fps, 4),
        "width": int(v.get("width") or 0),
        "height": int(v.get("height") or 0),
        "has_audio": a is not None,
        "n_samples": int(round(duration * SR)),
    }


def measure_ebur128(audio_path: Path) -> Dict[str, Any]:
    proc = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-nostats",
            "-i", str(audio_path),
            "-af", "ebur128=peak=true",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    err = proc.stderr
    def _grab(pattern: str) -> Optional[float]:
        m = re.findall(pattern, err)
        return float(m[-1]) if m else None
    return {
        "integrated_lufs": _grab(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS"),
        "lra_lu": _grab(r"LRA:\s*(-?\d+(?:\.\d+)?)\s*LU"),
        "true_peak_dbtp": _grab(r"Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS"),
    }


def ensure_zero_start_video(video_path: Path, out_dir: Path) -> Tuple[Path, Dict[str, Any], bool]:
    meta = probe_streams(video_path)
    if abs(meta["start_time"]) <= 0.001:
        return video_path.resolve(), meta, False

    norm_path = (out_dir / "target.mp4").resolve()
    subprocess.run([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(video_path),
        "-map", "0:v:0", "-map", "0:a:0?",
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        "-reset_timestamps", "1",
        str(norm_path),
    ], check=True)
    norm_meta = probe_streams(norm_path)
    if abs(norm_meta["start_time"]) > 0.001:
        subprocess.run([
            "ffmpeg", "-y", "-v", "error",
            "-i", str(video_path),
            "-map", "0:v:0", "-map", "0:a:0?",
            "-c:v", "libx264", "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "256k",
            "-movflags", "+faststart",
            str(norm_path),
        ], check=True)
        norm_meta = probe_streams(norm_path)
    return norm_path, norm_meta, True


def _build_vocal_cleanup_filter(
    highpass_hz: float = 80.0,
    de_mud_db: float = 0.0,
    de_harsh_db: float = 0.0,
    de_ess_db: float = 0.0,
    comp_ratio: float = 2.0,
    comp_threshold_db: float = -18.0,
) -> str:
    """Restrained audio-mixing vocal cleanup chain (preserves natural breaths & fundamentals)."""
    filters: List[str] = []
    if highpass_hz > 0:
        filters.append(f"highpass=f={highpass_hz:g}:p=2")
    if abs(de_mud_db) > 0.05:
        filters.append(f"equalizer=f=300:t=q:w=1.2:g={de_mud_db:g}")
    if abs(de_harsh_db) > 0.05:
        filters.append(f"equalizer=f=3200:t=q:w=1.5:g={de_harsh_db:g}")
    if abs(de_ess_db) > 0.05:
        filters.append(f"equalizer=f=6800:t=q:w=2.0:g={de_ess_db:g}")
    if comp_ratio > 1.05:
        thr_lin = _db_to_lin(comp_threshold_db)
        filters.append(
            f"acompressor=threshold={thr_lin:.6f}:ratio={comp_ratio:g}:attack=12:release=140:knee=3"
        )
    return ",".join(filters) if filters else "anull"


def load_as_stereo_48k(src_media: Path, af_chain: Optional[str] = None) -> np.ndarray:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src_media), "-vn"]
        if af_chain:
            cmd += ["-af", af_chain]
        cmd += ["-ar", str(SR), "-ac", "2", "-c:a", "pcm_f32le", str(tmp_path)]
        subprocess.run(cmd, check=True)
        audio, rate = sf.read(tmp_path, always_2d=True, dtype="float64")
        if rate != SR:
            raise RuntimeError(f"Expected {SR} Hz audio, got {rate}")
    finally:
        if tmp_path.exists():
            tmp_path.unlink()

    if audio.shape[1] == 1:
        audio = np.repeat(audio, 2, axis=1)
    elif audio.shape[1] > 2:
        audio = audio[:, :2]
    return np.nan_to_num(audio, nan=0.0, posinf=0.0, neginf=0.0)


def fit_to_exact_frames(audio: np.ndarray, n_samples: int) -> Tuple[np.ndarray, int]:
    orig_len = len(audio)
    if orig_len > n_samples:
        out = audio[:n_samples].copy()
        nf = min(len(out), int(0.004 * SR))
        if nf > 1:
            out[-nf:] *= np.linspace(1.0, 0.0, nf)[:, None]
        return out, orig_len
    if orig_len < n_samples:
        pad = np.zeros((n_samples - orig_len, 2), dtype=np.float64)
        return np.vstack([audio, pad]), orig_len
    return audio.copy(), orig_len


def extract_exact_stereo_voice(
    src_media: Path,
    dst_wav: Path,
    n_samples: int,
    clean_voice: bool = False,
    highpass_hz: float = 80.0,
    de_mud_db: float = 0.0,
    de_harsh_db: float = 0.0,
    de_ess_db: float = 0.0,
    comp_ratio: float = 2.0,
) -> Dict[str, Any]:
    af = (
        _build_vocal_cleanup_filter(
            highpass_hz=highpass_hz,
            de_mud_db=de_mud_db,
            de_harsh_db=de_harsh_db,
            de_ess_db=de_ess_db,
            comp_ratio=comp_ratio,
        )
        if clean_voice
        else None
    )
    raw_audio = load_as_stereo_48k(src_media, af_chain=af)
    audio, orig_len = fit_to_exact_frames(raw_audio, n_samples)
    sf.write(dst_wav, audio.astype(np.float32), SR, subtype="FLOAT")
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    return {
        "path": str(dst_wav.resolve()),
        "frames": int(len(audio)),
        "source_frames": int(orig_len),
        "peak_linear": round(peak, 5),
        "is_silent": peak < 1e-6,
        "vocal_cleanup_filter": af,
        "ebur128": measure_ebur128(dst_wav) if peak >= 1e-6 else None,
    }


def _extract_pair(item: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    if not isinstance(item, dict):
        return None
    for s_key, e_key, scale in [
        ("edited_start_s", "edited_end_s", 1.0),
        ("edited_start_ms", "edited_end_ms", 0.001),
        ("start_s", "end_s", 1.0),
        ("start", "end", 1.0),
        ("start_ms", "end_ms", 0.001),
        ("t0", "t1", 1.0),
    ]:
        if s_key in item and e_key in item and item[s_key] is not None and item[e_key] is not None:
            return float(item[s_key]) * scale, float(item[e_key]) * scale
    return None


def parse_speech_intervals(
    transcript_path: Path,
    duration: float,
    gap_merge: float = 0.35,
) -> List[Dict[str, float]]:
    data = json.loads(transcript_path.read_text("utf-8-sig"))
    raw_items: List[Any] = []
    if isinstance(data, list):
        raw_items = data
    elif isinstance(data, dict):
        for key in ("speech", "segments", "utterances", "tokens", "words", "cues"):
            val = data.get(key)
            if isinstance(val, list) and val:
                raw_items = val
                break

    pairs: List[Tuple[float, float]] = []
    for item in raw_items:
        if isinstance(item, dict) and item.get("kept") is False:
            continue
        pair = _extract_pair(item)
        if pair is None:
            continue
        s, e = pair
        s = max(0.0, min(duration, s))
        e = max(0.0, min(duration, e))
        if e - s > 0.01:
            pairs.append((s, e))

    if not pairs:
        return []
    pairs.sort(key=lambda x: (x[0], x[1]))
    merged: List[List[float]] = [[pairs[0][0], pairs[0][1]]]
    for s, e in pairs[1:]:
        if s - merged[-1][1] <= gap_merge:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [{"start": round(s, 3), "end": round(e, 3)} for s, e in merged if e - s > 0.01]


def cmd_prepare(args: argparse.Namespace) -> Dict[str, Any]:
    out_dir = args.out.resolve()
    stems_dir = out_dir / "stems"
    stems_dir.mkdir(parents=True, exist_ok=True)

    target_video, meta, was_normalized = ensure_zero_start_video(args.video, out_dir)
    n_samples = meta["n_samples"]
    duration = meta["duration"]

    voice_info = None
    voice_src = args.voice
    if voice_src is None and meta["has_audio"] and not args.discard_target_audio:
        voice_src = target_video

    if voice_src is not None:
        voice_info = extract_exact_stereo_voice(
            voice_src,
            stems_dir / "voice.wav",
            n_samples,
            clean_voice=args.clean_voice,
            highpass_hz=args.highpass_hz,
            de_mud_db=args.de_mud_db,
            de_harsh_db=args.de_harsh_db,
            de_ess_db=args.de_ess_db,
            comp_ratio=args.comp_ratio,
        )

    speech: List[Dict[str, float]] = []
    if args.transcript is not None:
        speech = parse_speech_intervals(args.transcript, duration, gap_merge=args.gap_merge)
        if speech and voice_info is None:
            raise ValueError(
                "Transcript contains speech intervals but no voice stem is available. "
                "Pass --voice or remove --discard-target-audio."
            )

    mix_cfg: Dict[str, Any] = {
        "speech": speech,
        "duck_db": args.duck_db,
        "lufs": args.lufs,
        "ceiling": args.ceiling,
    }
    if voice_info is None and args.discard_target_audio:
        mix_cfg["discard_target_audio"] = True

    mix_path = stems_dir / "mix.json"
    mix_path.write_text(json.dumps(mix_cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    handoff = {
        "bridge_version": "hypit-reelcue-sound-bridge.v2",
        "source_video": str(args.video.resolve()),
        "target_video": str(target_video),
        "timestamp_normalized": was_normalized,
        "video_meta": meta,
        "stems_dir": str(stems_dir),
        "mix_json": str(mix_path),
        "voice_stem": voice_info,
        "speech_segment_count": len(speech),
        "transcript_source": str(args.transcript.resolve()) if args.transcript else None,
        "events_source": str(args.events.resolve()) if args.events else None,
        "installed_siblings": {
            "sfx_sources": str(SFX_SOURCES_SCRIPT) if SFX_SOURCES_SCRIPT.exists() else None,
            "procedural_audio": str(PROCEDURAL_SCRIPTS / "audio_kit.py") if (PROCEDURAL_SCRIPTS / "audio_kit.py").exists() else None,
        },
        "audio_review_policy": (
            "Model natively listens to audio/video via read_file to judge timbre, groove, "
            "SFX texture, and vocal clarity; ReelCue and Sound-Skills scripts provide mathematical guardrails."
        ),
        "native_ai_sfx_guardrail": (
            "Do NOT post-add SFX or overwrite native audio on AI video model shots "
            "(Seedance/MiniMax H3/Gemini Omni/Veo). Pass AI shot spans as `forbidden_windows` in render-fx."
        ),
    }
    handoff_path = out_dir / "hypit_handoff.json"
    handoff_path.write_text(json.dumps(handoff, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return handoff


def cmd_clean_voice(args: argparse.Namespace) -> Dict[str, Any]:
    af = _build_vocal_cleanup_filter(
        highpass_hz=args.highpass_hz,
        de_mud_db=args.de_mud_db,
        de_harsh_db=args.de_harsh_db,
        de_ess_db=args.de_ess_db,
        comp_ratio=args.comp_ratio,
        comp_threshold_db=args.comp_threshold_db,
    )
    audio = load_as_stereo_48k(args.input, af_chain=af)
    if args.exact_frames is not None:
        audio, orig_len = fit_to_exact_frames(audio, args.exact_frames)
    else:
        orig_len = len(audio)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    subtype = "FLOAT" if args.float_wav else "PCM_24"
    sf.write(args.out, audio.astype(np.float32 if args.float_wav else np.float64), SR, subtype=subtype)
    return {
        "input": str(args.input.resolve()),
        "output": str(args.out.resolve()),
        "frames": int(len(audio)),
        "source_frames": int(orig_len),
        "duration_s": round(len(audio) / SR, 4),
        "filter_chain": af,
        "before_ebur128": measure_ebur128(args.input),
        "after_ebur128": measure_ebur128(args.out),
        "note": "Audition before/after directly via read_file to verify breath and sibilance naturalness.",
    }


def analyze_sfx_array(audio: np.ndarray) -> Dict[str, Any]:
    mono_abs = np.max(np.abs(audio), axis=1) if audio.ndim == 2 else np.abs(audio)
    n = len(mono_abs)
    dur_s = n / SR
    peak_idx = int(np.argmax(mono_abs)) if n else 0
    peak_val = float(mono_abs[peak_idx]) if n else 0.0
    peak_db = 20.0 * math.log10(peak_val + 1e-12)

    # 10ms RMS envelope for perceived attack/peak/tail
    win = max(1, int(0.010 * SR))
    n_win = max(1, n // win)
    env = np.array([
        float(np.sqrt(np.mean(mono_abs[i * win : (i + 1) * win] ** 2)))
        for i in range(n_win)
    ])
    env_max = float(np.max(env)) if len(env) else 0.0
    if env_max > 1e-9:
        env_norm = env / env_max
        onset_idx = int(np.argmax(env_norm >= 0.05))
        perceived_peak_idx = int(np.argmax(env_norm >= 0.85))
        tail_20_idx = len(env_norm) - 1 - int(np.argmax(env_norm[::-1] >= 0.10))
        tail_40_idx = len(env_norm) - 1 - int(np.argmax(env_norm[::-1] >= 0.01))
    else:
        onset_idx = perceived_peak_idx = tail_20_idx = tail_40_idx = 0

    return {
        "duration_s": round(dur_s, 4),
        "frames": int(n),
        "peak_dbfs": round(peak_db, 2),
        "sample_peak_at_s": round(peak_idx / SR, 4),
        "onset_at_s": round(onset_idx * 0.010, 3),
        "perceived_peak_at_s": round(perceived_peak_idx * 0.010, 3),
        "tail_minus20db_end_s": round((tail_20_idx + 1) * 0.010, 3),
        "tail_minus40db_end_s": round((tail_40_idx + 1) * 0.010, 3),
    }


def cmd_probe_sfx(args: argparse.Namespace) -> Dict[str, Any]:
    audio = load_as_stereo_48k(args.file)
    stats = analyze_sfx_array(audio)
    stats["file"] = str(args.file.resolve())
    stats["ebur128"] = measure_ebur128(args.file)
    stats["hint"] = (
        "Use `perceived_peak_at_s` as attack offset when aligning impact/snap hits to a visual frame; "
        "check `tail_minus20db_end_s` so long tails do not mask the next spoken phrase."
    )
    return stats


def _check_forbidden_overlap(
    cue_id: str,
    t0: float,
    t1: float,
    forbidden: List[Dict[str, float]],
) -> None:
    for fw in forbidden:
        fs, fe = float(fw["start"]), float(fw["end"])
        if t1 > fs + 1e-4 and t0 < fe - 1e-4:
            raise ValueError(
                f"GUARDRAIL VIOLATION (native AI-video audio guardrail): SFX cue '{cue_id}' "
                f"[{t0:.3f}s, {t1:.3f}s] overlaps native-AI shot forbidden window [{fs:.3f}s, {fe:.3f}s]."
            )


def _apply_pan_and_fades(
    clip: np.ndarray,
    pan: float = 0.0,
    fade_in_s: float = 0.0,
    fade_out_s: float = 0.0,
) -> np.ndarray:
    out = clip.copy()
    if abs(pan) > 1e-4:
        p = max(-1.0, min(1.0, float(pan)))
        angle = (p + 1.0) * (math.pi / 4.0)
        out[:, 0] *= math.cos(angle) * math.sqrt(2.0)
        out[:, 1] *= math.sin(angle) * math.sqrt(2.0)
    fi = min(len(out) // 2, int(round(max(0.0, fade_in_s) * SR)))
    fo = min(len(out) // 2, int(round(max(0.0, fade_out_s) * SR)))
    if fi > 1:
        out[:fi] *= np.linspace(0.0, 1.0, fi)[:, None]
    if fo > 1:
        out[-fo:] *= (np.linspace(1.0, 0.0, fo) ** 2)[:, None]
    return out


def cmd_render_fx(args: argparse.Namespace) -> Dict[str, Any]:
    spec = json.loads(args.cues.read_text("utf-8-sig"))
    if args.duration is not None:
        n_samples = int(round(args.duration * SR))
    elif "n_samples" in spec:
        n_samples = int(spec["n_samples"])
    elif "duration_s" in spec:
        n_samples = int(round(float(spec["duration_s"]) * SR))
    else:
        raise ValueError("Specify --duration or include `duration_s` / `n_samples` in cue JSON.")

    forbidden = spec.get("forbidden_windows", [])
    cues = spec.get("cues", [])
    fx_bus = np.zeros((n_samples, 2), dtype=np.float64)
    ak = None
    rendered_log: List[Dict[str, Any]] = []

    for idx, cue in enumerate(cues):
        cid = str(cue.get("id") or f"cue_{idx+1}")
        kind = str(cue.get("kind", "file")).lower()
        at_s = float(cue["at"])
        gain_db = float(cue.get("gain_db", -12.0))
        pan = float(cue.get("pan", 0.0))
        fade_in_s = float(cue.get("fade_in_s", 0.004))
        fade_out_s = float(cue.get("fade_out_s", 0.015))
        align = str(cue.get("align", "peak" if kind == "file" else "start")).lower()

        if kind == "file":
            src_path = Path(cue["path"])
            if not src_path.is_absolute():
                src_path = (args.cues.parent / src_path).resolve()
            clip = load_as_stereo_48k(src_path)
            trim_start = float(cue.get("trim_start_s", 0.0))
            max_dur = cue.get("max_dur_s")
            if trim_start > 0:
                clip = clip[int(round(trim_start * SR)):]
            if max_dur is not None:
                clip = clip[:int(round(float(max_dur) * SR))]
            if cue.get("reverse"):
                # Trim trailing/leading silence before reversing
                nz = np.nonzero(np.max(np.abs(clip), axis=1) > 1e-3)[0]
                if len(nz):
                    clip = clip[nz[0]:nz[-1] + 1][::-1].copy()
            peak_lin = float(np.max(np.abs(clip))) if len(clip) else 0.0
            if peak_lin > 1e-9 and cue.get("normalize_peak", True):
                clip = clip / peak_lin
            info = analyze_sfx_array(clip)
            offset_s = float(cue.get("peak_offset_s", info["perceived_peak_at_s"])) if align == "peak" else (
                len(clip) / SR if align == "end" else 0.0
            )
        elif kind == "noise_sweep":
            if ak is None:
                ak = _load_audio_kit()
            dur_s = float(cue.get("duration_s", 0.6))
            f0 = float(cue.get("f0", 350.0))
            f1 = float(cue.get("f1", 6500.0))
            width_oct = float(cue.get("width_oct", 1.1))
            curve = float(cue.get("curve", 2.0))
            seed = int(cue.get("seed", idx))
            clip = ak.noise_sweep(dur_s, f0=f0, f1=f1, width_oct=width_oct, curve=curve, seed=seed).T.astype(np.float64)
            offset_s = len(clip) / SR if align == "end" else (0.5 * len(clip) / SR if align == "peak" else 0.0)
        elif kind == "sub_drop":
            if ak is None:
                ak = _load_audio_kit()
            dur_s = float(cue.get("duration_s", 0.9))
            f0 = float(cue.get("f0", 73.42))
            f1 = float(cue.get("f1", 36.71))
            glide = float(cue.get("glide", 0.55))
            decay = float(cue.get("decay", 0.35))
            drive = float(cue.get("drive", 1.4))
            clip = ak.sub_drop(seconds=dur_s, f0=f0, f1=f1, glide=glide, decay=decay, drive=drive).T.astype(np.float64)
            offset_s = 0.004 if align == "peak" else (len(clip) / SR if align == "end" else 0.0)
        else:
            raise ValueError(f"Unsupported FX cue kind: {kind} (use file | noise_sweep | sub_drop)")

        clip = _apply_pan_and_fades(clip, pan=pan, fade_in_s=fade_in_s, fade_out_s=fade_out_s) * _db_to_lin(gain_db)
        start_s = at_s - offset_s
        end_s = start_s + len(clip) / SR
        _check_forbidden_overlap(cid, start_s, end_s, forbidden)

        i0 = int(round(start_s * SR))
        src_start = max(0, -i0)
        dst_start = max(0, i0)
        copy_n = min(len(clip) - src_start, n_samples - dst_start)
        if copy_n > 0:
            fx_bus[dst_start : dst_start + copy_n] += clip[src_start : src_start + copy_n]

        rendered_log.append({
            "id": cid,
            "kind": kind,
            "target_at_s": round(at_s, 4),
            "placed_start_s": round(start_s, 4),
            "placed_end_s": round(end_s, 4),
            "align": align,
            "gain_db": gain_db,
        })

    args.out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(args.out, fx_bus.astype(np.float32), SR, subtype="FLOAT")
    peak_lin = float(np.max(np.abs(fx_bus))) if len(fx_bus) else 0.0
    return {
        "output": str(args.out.resolve()),
        "frames": int(n_samples),
        "duration_s": round(n_samples / SR, 4),
        "cues_rendered": len(rendered_log),
        "forbidden_windows_checked": len(forbidden),
        "peak_dbfs": round(20.0 * math.log10(peak_lin + 1e-12), 2),
        "clipped_samples": int(np.sum(np.abs(fx_bus) >= 0.999)),
        "cues": rendered_log,
    }


def cmd_mix_ffmpeg(args: argparse.Namespace) -> Dict[str, Any]:
    """audio-mixing FFmpeg mastering path (ideal for talking-head + SFX + optional BGM at -16 LUFS)."""
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = probe_streams(args.video)
    n_samples = meta["n_samples"]

    # Prepare aligned 48 kHz float tracks
    tracks: List[Tuple[str, Path, float]] = []
    voice_path = args.voice
    if voice_path is None and meta["has_audio"]:
        tmp_v = out_dir / "_voice_src.wav"
        extract_exact_stereo_voice(
            args.video, tmp_v, n_samples, clean_voice=args.clean_voice,
            highpass_hz=args.highpass_hz, comp_ratio=args.comp_ratio,
        )
        voice_path = tmp_v
    elif voice_path is not None and args.clean_voice:
        tmp_v = out_dir / "_voice_cleaned.wav"
        extract_exact_stereo_voice(
            voice_path, tmp_v, n_samples, clean_voice=True,
            highpass_hz=args.highpass_hz, comp_ratio=args.comp_ratio,
        )
        voice_path = tmp_v

    if voice_path is not None:
        tracks.append(("voice", voice_path, _db_to_lin(args.voice_gain_db)))
    if args.fx is not None:
        tracks.append(("fx", args.fx, _db_to_lin(args.fx_gain_db)))
    if args.music is not None:
        tracks.append(("music", args.music, _db_to_lin(args.music_gain_db)))
    if not tracks:
        raise ValueError("Provide at least one audio source (--voice, --fx, --music, or video with audio).")

    # Step 1: Build explicit-gain FFmpeg filtergraph (with optional sidechain ducking on music)
    premix_wav = out_dir / "_premix_float.wav"
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for _, path, _ in tracks:
        cmd += ["-i", str(path)]

    fparts: List[str] = []
    mix_labels: List[str] = []
    idx_map = {name: i for i, (name, _, _) in enumerate(tracks)}

    has_voice = "voice" in idx_map
    has_music = "music" in idx_map

    if has_voice:
        vi = idx_map["voice"]
        vg = next(g for n, _, g in tracks if n == "voice")
        if has_music and args.duck_music:
            fparts.append(f"[{vi}:a]aformat=sample_rates={SR}:channel_layouts=stereo,volume={vg:.6f},asplit=2[v_mix][v_sc]")
            mix_labels.append("[v_mix]")
        else:
            fparts.append(f"[{vi}:a]aformat=sample_rates={SR}:channel_layouts=stereo,volume={vg:.6f}[v_mix]")
            mix_labels.append("[v_mix]")

    if "fx" in idx_map:
        fi = idx_map["fx"]
        fg = next(g for n, _, g in tracks if n == "fx")
        fparts.append(f"[{fi}:a]aformat=sample_rates={SR}:channel_layouts=stereo,volume={fg:.6f}[fx_mix]")
        mix_labels.append("[fx_mix]")

    if has_music:
        mi = idx_map["music"]
        mg = next(g for n, _, g in tracks if n == "music")
        if has_voice and args.duck_music:
            fparts.append(f"[{mi}:a]aformat=sample_rates={SR}:channel_layouts=stereo,volume={mg:.6f}[m_pre]")
            fparts.append("[m_pre][v_sc]sidechaincompress=threshold=0.03:ratio=4:attack=25:release=260:makeup=1[m_duck]")
            mix_labels.append("[m_duck]")
        else:
            fparts.append(f"[{mi}:a]aformat=sample_rates={SR}:channel_layouts=stereo,volume={mg:.6f}[m_mix]")
            mix_labels.append("[m_mix]")

    if len(mix_labels) == 1:
        fparts.append(f"{mix_labels[0]}anull[summed]")
    else:
        fparts.append(f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:normalize=0:duration=first[summed]")

    cmd += ["-filter_complex", ";".join(fparts), "-map", "[summed]", "-ar", str(SR), "-ac", "2", "-c:a", "pcm_f32le", str(premix_wav)]
    subprocess.run(cmd, check=True)

    # Step 2: Two-pass linear loudnorm (audio-mixing discipline)
    p1 = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-i", str(premix_wav),
            "-af", f"loudnorm=I={args.lufs:g}:TP={args.tp:g}:LRA={args.lra:g}:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True, text=True, check=True,
    )
    jm = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", p1.stderr, re.S)
    if not jm:
        raise RuntimeError("Failed to parse loudnorm pass-1 JSON from FFmpeg.")
    m = json.loads(jm.group(0))

    final_wav = out_dir / "full.wav"
    final_mp4 = out_dir / "full.mp4"
    ln2 = (
        f"loudnorm=I={args.lufs:g}:TP={args.tp:g}:LRA={args.lra:g}"
        f":measured_I={m['input_i']}:measured_LRA={m['input_lra']}"
        f":measured_TP={m['input_tp']}:measured_thresh={m['input_thresh']}"
        f":offset={m['target_offset']}:linear=true"
    )
    subprocess.run([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(premix_wav),
        "-af", ln2,
        "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s24le",
        str(final_wav),
    ], check=True)

    subprocess.run([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(args.video), "-i", str(final_wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "256k",
        "-movflags", "+faststart",
        str(final_mp4),
    ], check=True)

    # Clean temp intermediates
    for tmpf in (premix_wav, out_dir / "_voice_src.wav", out_dir / "_voice_cleaned.wav"):
        if tmpf.exists():
            tmpf.unlink()

    return {
        "full_wav": str(final_wav),
        "full_mp4": str(final_mp4),
        "target_spec": {"lufs": args.lufs, "tp": args.tp, "lra": args.lra},
        "loudnorm_pass1": m,
        "verified_wav_ebur128": measure_ebur128(final_wav),
        "verified_mp4_ebur128": measure_ebur128(final_mp4),
        "note": "Audition full.mp4 / full.wav directly via read_file to verify subjective quality.",
    }


def cmd_export_ducked(args: argparse.Namespace) -> Dict[str, Any]:
    stems_dir = args.stems.resolve()
    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    plan = json.loads((stems_dir / "mix.json").read_text("utf-8-sig"))
    music, sr = sf.read(stems_dir / "music.wav", always_2d=True, dtype="float64")
    if sr != SR:
        raise ValueError(f"Expected {SR} Hz music.wav, got {sr}")

    speech = plan.get("speech", [])
    duck_db = float(plan.get("duck_db", -8.5))
    ducked = arrange.duck_for_dialogue(music.copy(), speech, sr=SR, duck_db=duck_db)

    music_out = out_dir / f"{args.prefix}_music_ducked.wav"
    sf.write(music_out, np.clip(ducked, -0.98, 0.98), SR, subtype="PCM_24")

    outputs: Dict[str, Any] = {
        "music_ducked": str(music_out),
        "frames": int(len(ducked)),
        "duration_s": round(len(ducked) / SR, 4),
        "duck_db_applied": duck_db if speech else 0.0,
        "speech_intervals": len(speech),
    }

    fx_in = stems_dir / "fx.wav"
    has_fx = False
    if fx_in.exists():
        fx, fx_sr = sf.read(fx_in, always_2d=True, dtype="float64")
        if fx_sr != SR or len(fx) != len(music):
            raise ValueError("fx.wav sample rate or length does not match music.wav")
        if np.any(np.abs(fx) > 1e-6):
            has_fx = True
            fx_out = out_dir / f"{args.prefix}_fx.wav"
            bed_out = out_dir / f"{args.prefix}_bed.wav"
            sf.write(fx_out, np.clip(fx, -0.98, 0.98), SR, subtype="PCM_24")
            sf.write(bed_out, np.clip(ducked + fx, -0.98, 0.98), SR, subtype="PCM_24")
            outputs["fx"] = str(fx_out)
            outputs["score_bed"] = str(bed_out)

    rel_music = f"./assets/{music_out.name}"
    svml_lines = [
        "<!-- Paste into your Hypit Source (.svml) for Studio round-trip review -->",
        f'<asset:Audio id="reelcue-music" src="{rel_music}"/>',
        '<mediaop:Normalize id="reelcue-music-media" source={reelcue-music} clock={clock}',
        '  video="none" audio="default" span-authority="audio"/>',
    ]
    if has_fx:
        rel_fx = f"./assets/{args.prefix}_fx.wav"
        svml_lines += [
            f'<asset:Audio id="reelcue-fx" src="{rel_fx}"/>',
            '<mediaop:Normalize id="reelcue-fx-media" source={reelcue-fx} clock={clock}',
            '  video="none" audio="default" span-authority="audio"/>',
        ]
    svml_lines += [
        "<!-- Include inside <audio:Track id=\"mix\" timeline={program.timeline}> (no extra ducking needed): -->",
        '<audio:Clip id="bgm" source={reelcue-music-media.media} during={program.window} gain="1"/>',
    ]
    if has_fx:
        svml_lines.append('<audio:Clip id="sfx" source={reelcue-fx-media.media} during={program.window} gain="1"/>')

    outputs["svml_snippet"] = "\n".join(svml_lines)
    outputs["warning"] = (
        "music_ducked already has dialogue ducking applied. Keep Hypit gain='1' and avoid "
        "double ducking or double loudness limiting."
    )
    return outputs


def _search_sampleradar(query: str, limit: int) -> List[Dict[str, Any]]:
    terms = [t for t in query.lower().split() if t]
    catalog = loop_fetcher.load_catalog()
    hits = []
    for item in catalog:
        hay = " ".join([
            str(item.get("pack_id", "")),
            str(item.get("title", "")),
            str(item.get("genre", "")),
            " ".join(item.get("tags", [])) if isinstance(item.get("tags"), list) else "",
        ]).lower()
        score = sum(1 for t in terms if t in hay)
        if score > 0:
            hits.append((score, item))
    hits.sort(key=lambda x: (-x[0], x[1].get("pack_id", "")))
    return [
        {
            "pack_id": item.get("pack_id"),
            "title": item.get("title"),
            "zip_url": item.get("zip_url"),
            "matched_terms": sc,
        }
        for sc, item in hits[:limit]
    ]


def cmd_sfx_search(args: argparse.Namespace) -> Dict[str, Any]:
    out: Dict[str, Any] = {"query": args.query, "source": args.source}
    if args.source in ("both", "sampleradar"):
        out["sampleradar_packs"] = _search_sampleradar(args.query, args.limit)
    if args.source in ("both", "freesound"):
        fs = loop_fetcher.search_freesound_cc0(
            args.query,
            min_dur=args.min_dur,
            max_dur=args.max_dur,
        )
        out["freesound_cc0"] = fs[: args.limit]
    if SFX_SOURCES_SCRIPT.exists():
        out["sfx_sources_cli"] = (
            f'python "{SFX_SOURCES_SCRIPT}" pixabay|freesound|mixkit|kenney "{args.query}" --urls'
        )
    return out


def cmd_sfx_fetch(args: argparse.Namespace) -> Dict[str, Any]:
    cache_dir = str(args.out.resolve())
    os.makedirs(cache_dir, exist_ok=True)
    if args.freesound_url:
        saved = loop_fetcher.fetch_freesound_cc0_hq(args.freesound_url, cache_dir=cache_dir)
        return {"source": "freesound_cc0_hq", "path": str(Path(saved).resolve()), "note": "Lossy HQ preview; verify license page and audition via read_file."}
    if args.sampleradar_pack and args.entry:
        saved = loop_fetcher.fetch_sampleradar_wav(args.sampleradar_pack, args.entry, cache_dir=cache_dir)
        return {"source": "sampleradar_wav", "path": str(Path(saved).resolve()), "note": "24-bit WAV extracted via HTTP Range; audition via read_file."}
    if args.sampleradar_pack and args.list_entries:
        rz = loop_fetcher.get_remote_zip(args.sampleradar_pack)
        wavs = sorted(e for e in rz.entries if e.lower().endswith(".wav"))
        if args.filter:
            f = args.filter.lower()
            wavs = [w for w in wavs if f in w.lower()]
        return {"pack": args.sampleradar_pack, "total_wavs": len(wavs), "entries": wavs[: args.limit]}
    raise ValueError("Provide --freesound-url OR (--sampleradar-pack with --entry or --list-entries)")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    p = argparse.ArgumentParser(description="Unified Audio Bridge: Hypit + ReelCue + Sound-Skills")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("prepare", help="Prepare a Hypit render + voice + transcript for ReelCue scoring")
    sp.add_argument("--video", type=Path, required=True, help="Hypit rendered video (.mp4)")
    sp.add_argument("--out", type=Path, required=True, help="ReelCue scoring work directory")
    sp.add_argument("--voice", type=Path, default=None, help="Optional clean voice stem (.wav/.mp4)")
    sp.add_argument("--transcript", type=Path, default=None, help="Optional Hypit transcript.json / edit.json / speech JSON")
    sp.add_argument("--events", type=Path, default=None, help="Optional Hypit TIMELINE.md or cue JSON reference")
    sp.add_argument("--gap-merge", type=float, default=0.35, help="Merge speech gaps shorter than N seconds")
    sp.add_argument("--duck-db", type=float, default=-8.5)
    sp.add_argument("--lufs", type=float, default=-14.3)
    sp.add_argument("--ceiling", type=float, default=-1.35)
    sp.add_argument("--clean-voice", action="store_true", help="Apply gentle audio-mixing vocal cleanup (HPF + 2:1 comp)")
    sp.add_argument("--highpass-hz", type=float, default=80.0)
    sp.add_argument("--de-mud-db", type=float, default=0.0)
    sp.add_argument("--de-harsh-db", type=float, default=0.0)
    sp.add_argument("--de-ess-db", type=float, default=0.0)
    sp.add_argument("--comp-ratio", type=float, default=2.0)
    sp.add_argument("--discard-target-audio", action="store_true", help="Explicitly authorize discarding target audio (silent MG)")

    sc = sub.add_parser("clean-voice", help="Run audio-mixing FFmpeg gentle vocal cleanup and measure LUFS/TP")
    sc.add_argument("--input", type=Path, required=True)
    sc.add_argument("--out", type=Path, required=True)
    sc.add_argument("--exact-frames", type=int, default=None)
    sc.add_argument("--float-wav", action="store_true")
    sc.add_argument("--highpass-hz", type=float, default=80.0)
    sc.add_argument("--de-mud-db", type=float, default=0.0)
    sc.add_argument("--de-harsh-db", type=float, default=0.0)
    sc.add_argument("--de-ess-db", type=float, default=0.0)
    sc.add_argument("--comp-ratio", type=float, default=2.0)
    sc.add_argument("--comp-threshold-db", type=float, default=-18.0)

    spfx = sub.add_parser("probe-sfx", help="Measure duration, perceived peak offset, and tail decay of any SFX clip")
    spfx.add_argument("file", type=Path)

    srfx = sub.add_parser("render-fx", help="Render stems/fx.wav from a JSON cue sheet (sfx-sources files + procedural-audio synths)")
    srfx.add_argument("--cues", type=Path, required=True, help="Cue sheet JSON")
    srfx.add_argument("--out", type=Path, required=True, help="Output 48kHz stereo float fx.wav")
    srfx.add_argument("--duration", type=float, default=None, help="Override total duration in seconds")

    sm = sub.add_parser("mix-ffmpeg", help="audio-mixing FFmpeg multi-track mix + two-pass linear loudnorm (talking-head / light-SFX path)")
    sm.add_argument("--video", type=Path, required=True)
    sm.add_argument("--out", type=Path, required=True)
    sm.add_argument("--voice", type=Path, default=None)
    sm.add_argument("--fx", type=Path, default=None)
    sm.add_argument("--music", type=Path, default=None)
    sm.add_argument("--voice-gain-db", type=float, default=0.0)
    sm.add_argument("--fx-gain-db", type=float, default=0.0)
    sm.add_argument("--music-gain-db", type=float, default=-14.0)
    sm.add_argument("--duck-music", action="store_true", help="Apply sidechaincompress music ducking under voice")
    sm.add_argument("--clean-voice", action="store_true", help="Apply gentle vocal cleanup before summing")
    sm.add_argument("--highpass-hz", type=float, default=80.0)
    sm.add_argument("--comp-ratio", type=float, default=2.0)
    sm.add_argument("--lufs", type=float, default=-16.0)
    sm.add_argument("--tp", type=float, default=-1.0)
    sm.add_argument("--lra", type=float, default=11.0)

    se = sub.add_parser("export-ducked", help="Export ReelCue stems with ducking applied for Hypit Studio round-trip")
    se.add_argument("--stems", type=Path, required=True, help="ReelCue stems folder (music.wav, mix.json, optional fx.wav)")
    se.add_argument("--out", type=Path, required=True, help="Hypit project assets directory")
    se.add_argument("--prefix", type=str, default="reelcue")

    ss = sub.add_parser("sfx-search", help="Search SampleRadar packs and Freesound CC0 short SFX/samples")
    ss.add_argument("query", type=str)
    ss.add_argument("--source", choices=["both", "freesound", "sampleradar"], default="both")
    ss.add_argument("--min-dur", type=float, default=0.05)
    ss.add_argument("--max-dur", type=float, default=10.0)
    ss.add_argument("--limit", type=int, default=10)

    sf_cmd = sub.add_parser("sfx-fetch", help="Fetch a Freesound CC0 preview or list/extract a SampleRadar WAV")
    sf_cmd.add_argument("--out", type=Path, required=True, help="Local cache/download directory")
    sf_cmd.add_argument("--freesound-url", type=str, default=None)
    sf_cmd.add_argument("--sampleradar-pack", type=str, default=None)
    sf_cmd.add_argument("--entry", type=str, default=None)
    sf_cmd.add_argument("--list-entries", action="store_true")
    sf_cmd.add_argument("--filter", type=str, default=None)
    sf_cmd.add_argument("--limit", type=int, default=40)

    args = p.parse_args()
    dispatch = {
        "prepare": cmd_prepare,
        "clean-voice": cmd_clean_voice,
        "probe-sfx": cmd_probe_sfx,
        "render-fx": cmd_render_fx,
        "mix-ffmpeg": cmd_mix_ffmpeg,
        "export-ducked": cmd_export_ducked,
        "sfx-search": cmd_sfx_search,
        "sfx-fetch": cmd_sfx_fetch,
    }
    res = dispatch[args.cmd](args)
    print(json.dumps(res, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
