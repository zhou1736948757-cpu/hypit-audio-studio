"""
ReelCue Built-In 6-Stage Studio Mixing & Mastering Console (`studio_mixer.py`)
Pure-local, zero-server deterministic mastering & QC module.
Features:
  - Active-RMS (70th percentile) gain staging + Peak-staging for sparse accent stems
  - Complementary biquad / Butterworth EQ & <140 Hz mono anchoring
  - Stereo-linked soft-knee SSL-style bus glue compressor
  - 4x-oversampled soft tanh tape warmth & 4x-oversampled true-peak ceiling limiter
  - EBU R128 LUFS / True Peak / LRA / Stereo Width / Mono-Fold / 6-Band Spectrum QC
  - Lightweight audio feature fingerprint extraction (transposition-invariant chroma + MFCC + onset stats)
"""
import hashlib
import json
import math
import re
import subprocess
from typing import Dict, Optional, Tuple

import numpy as np
from scipy import signal

SR = 48000  # Default studio video mastering sample rate (pass `sr=` to override)


def butter_filt(x: np.ndarray, cutoff: float, btype: str, order: int = 2, sr: int = SR) -> np.ndarray:
    nyq = 0.5 * sr
    c = min(max(cutoff, 5.0), nyq * 0.96)
    sos = signal.butter(order, c, btype=btype, fs=sr, output="sos")
    return signal.sosfilt(sos, x, axis=0)


def biquad_eq(x: np.ndarray, ftype: str, freq: float, gain_db: float, Q: float = 1.0, sr: int = SR) -> np.ndarray:
    A = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * min(freq, 0.46 * sr) / sr
    cosw, sinw = math.cos(w0), math.sin(w0)
    alpha = sinw / (2.0 * Q)
    if ftype == "peak":
        b = [1 + alpha * A, -2 * cosw, 1 - alpha * A]
        a = [1 + alpha / A, -2 * cosw, 1 - alpha / A]
    elif ftype == "highshelf":
        sq = 2 * math.sqrt(A) * alpha
        b = [A * ((A + 1) + (A - 1) * cosw + sq), -2 * A * ((A - 1) + (A + 1) * cosw), A * ((A + 1) + (A - 1) * cosw - sq)]
        a = [(A + 1) - (A - 1) * cosw + sq, 2 * ((A - 1) - (A + 1) * cosw), (A + 1) - (A - 1) * cosw - sq]
    elif ftype == "lowshelf":
        sq = 2 * math.sqrt(A) * alpha
        b = [A * ((A + 1) - (A - 1) * cosw + sq), 2 * A * ((A - 1) - (A + 1) * cosw), A * ((A + 1) - (A - 1) * cosw - sq)]
        a = [(A + 1) + (A - 1) * cosw + sq, -2 * ((A - 1) + (A + 1) * cosw), (A + 1) + (A - 1) * cosw - sq]
    else:
        raise ValueError(f"Unsupported biquad type: {ftype}")
    b_arr = np.array(b, dtype=np.float64) / a[0]
    a_arr = np.array(a, dtype=np.float64) / a[0]
    return signal.lfilter(b_arr, a_arr, x, axis=0)


def measure_active_rms_db(x: np.ndarray, block_s: float = 0.25, percentile: float = 70.0, sr: int = SR) -> float:
    """Measure Nth-percentile RMS of non-silent blocks so long silences don't skew loudness."""
    b_n = max(64, int(round(block_s * sr)))
    mono = x.mean(axis=1) if x.ndim == 2 else x
    rms_list = []
    step = max(1, b_n // 2)
    for i in range(0, len(mono) - b_n + 1, step):
        blk = mono[i : i + b_n]
        r = math.sqrt(float(np.mean(blk ** 2)) + 1e-16)
        if r > 1e-4:
            rms_list.append(r)
    if not rms_list:
        return -120.0
    val = float(np.percentile(rms_list, percentile))
    return 20.0 * math.log10(val + 1e-12)


def gain_stage_stem(
    x: np.ndarray,
    target_active_db: float,
    name: str = "",
    max_boost_db: float = 18.0,
    sr: int = SR,
) -> np.ndarray:
    """Calibrate continuous/active stem RMS to its target level (with safety cap against boosting silence)."""
    cur_db = measure_active_rms_db(x, sr=sr)
    if cur_db <= -100.0:
        return x.copy()
    delta = min(target_active_db - cur_db, max_boost_db)
    if name:
        print(f"    [GainStage] {name:14s}: raw={cur_db:6.1f} dB -> target={target_active_db:6.1f} dB (delta={delta:+5.1f} dB)")
    return x * (10.0 ** (delta / 20.0))


def peak_stage_stem(x: np.ndarray, target_peak_db: float = -6.5, name: str = "") -> np.ndarray:
    """Peak-stage sparse accent/foley stems (4-10 hits across a full track) so Active-RMS never over-boosts them."""
    pk = float(np.max(np.abs(x)))
    if pk < 1e-6:
        return x.copy()
    cur_db = 20.0 * math.log10(pk)
    delta = target_peak_db - cur_db
    if name:
        print(f"    [PeakStage] {name:14s}: peak={cur_db:6.1f} dBFS -> target={target_peak_db:6.1f} dBFS (delta={delta:+5.1f} dB)")
    return x * (10.0 ** (delta / 20.0))


def set_stereo_width(x: np.ndarray, width: float = 1.0, pan: float = 0.0) -> np.ndarray:
    mid = 0.5 * (x[:, 0] + x[:, 1])
    side = 0.5 * (x[:, 0] - x[:, 1]) * width
    yL = mid + side
    yR = mid - side
    if abs(pan) > 1e-4:
        angle = (pan + 1.0) * math.pi / 4.0
        gL = math.cos(angle) * math.sqrt(2.0)
        gR = math.sin(angle) * math.sqrt(2.0)
        yL = yL * gL
        yR = yR * gR
    return np.stack([yL, yR], axis=1)


def mono_below_hz(x: np.ndarray, cutoff_hz: float = 140.0, sr: int = SR) -> np.ndarray:
    mid = 0.5 * (x[:, 0] + x[:, 1])
    side = 0.5 * (x[:, 0] - x[:, 1])
    side_hp = butter_filt(side, cutoff_hz, "highpass", order=2, sr=sr)
    return np.stack([mid + side_hp, mid - side_hp], axis=1)


def bus_compress(
    x: np.ndarray,
    thresh_db: float = -18.0,
    ratio: float = 2.0,
    attack_ms: float = 25.0,
    release_ms: float = 145.0,
    knee_db: float = 4.0,
    makeup_db: float = 0.0,
    sr: int = SR,
) -> Tuple[np.ndarray, float, float]:
    """Stereo-linked soft-knee SSL-style bus glue compressor."""
    N = len(x)
    ds = 8
    det = np.sqrt(0.5 * (x[::ds, 0] ** 2 + x[::ds, 1] ** 2) + 1e-12)
    att = math.exp(-ds / (attack_ms * 0.001 * sr))
    rel = math.exp(-ds / (release_ms * 0.001 * sr))
    env_ds = np.zeros(len(det), dtype=np.float64)
    cur = 0.0
    for i, v in enumerate(det):
        c = att if v > cur else rel
        cur = c * cur + (1.0 - c) * v
        env_ds[i] = cur
    env = np.interp(np.arange(N), np.arange(len(env_ds)) * ds, env_ds)
    env_db = 20.0 * np.log10(env + 1e-9)

    half_k = knee_db * 0.5
    diff = env_db - thresh_db
    gr_db = np.zeros(N, dtype=np.float64)
    slope = 1.0 - 1.0 / ratio
    in_knee = (diff > -half_k) & (diff < half_k)
    above = diff >= half_k
    gr_db[in_knee] = -slope * ((diff[in_knee] + half_k) ** 2) / (2.0 * knee_db)
    gr_db[above] = -slope * diff[above]

    gain = 10.0 ** ((gr_db + makeup_db) / 20.0)
    y = x * gain[:, None]
    max_gr = float(np.min(gr_db))
    active_gr = gr_db[gr_db < -0.05]
    mean_gr = float(np.mean(active_gr)) if len(active_gr) else 0.0
    return y, max_gr, mean_gr


def saturate_4x(x: np.ndarray, drive: float = 1.18) -> np.ndarray:
    """4x-oversampled soft tanh tape warmth with minimal aliasing."""
    if drive <= 1.001:
        return x.copy()
    upL = signal.resample_poly(x[:, 0], 4, 1)
    upR = signal.resample_poly(x[:, 1], 4, 1)
    satL = np.tanh(upL * drive) / math.tanh(drive)
    satR = np.tanh(upR * drive) / math.tanh(drive)
    dnL = signal.resample_poly(satL, 1, 4)[: len(x)]
    dnR = signal.resample_poly(satR, 1, 4)[: len(x)]
    return np.stack([dnL, dnR], axis=1)


def soft_true_peak_limit(x: np.ndarray, ceil_db: float = -1.2, oversample: int = 4) -> np.ndarray:
    """
    Zero-ringing true-peak guard limiter:
      1. Computes stereo-linked 4x-oversampled true-peak envelope without downsampling clipped edges.
      2. Applies smooth lookahead/release gain reduction directly in native sample rate.
      3. Verifies actual 4x-oversampled true peak and applies micro safety trim if needed
         so inter-sample peaks stay strictly <= `ceil_db`.
    """
    ceil = 10.0 ** (ceil_db / 20.0)
    knee = ceil * 0.84
    out = x.astype(np.float64, copy=True)

    for _ in range(2):
        if oversample > 1:
            upL = signal.resample_poly(out[:, 0], oversample, 1)
            upR = signal.resample_poly(out[:, 1], oversample, 1)
            mag_up = np.maximum(np.abs(upL), np.abs(upR))
            # Pad to multiple of oversample and take block max -> exact native-rate true-peak envelope
            rem = len(mag_up) % oversample
            if rem:
                mag_up = np.pad(mag_up, (0, oversample - rem))
            tp_env = mag_up.reshape(-1, oversample).max(axis=1)[: len(out)]
        else:
            tp_env = np.max(np.abs(out), axis=1)

        if float(np.max(tp_env)) <= ceil:
            break

        # Short zero-phase smoothing window (~1.5ms) prevents harsh click distortion while guarding peaks
        win = max(5, int(round(0.0015 * SR)))
        if win % 2 == 0:
            win += 1
        # Dilate peaks over tiny lookahead window using maximum_filter1d equivalent via sliding max
        from scipy.ndimage import maximum_filter1d, uniform_filter1d
        env_hold = maximum_filter1d(tp_env, size=win, mode="nearest")
        env_smooth = uniform_filter1d(env_hold, size=max(3, win // 2), mode="nearest")
        env_peak = np.maximum(tp_env, env_smooth)

        over = np.maximum(0.0, env_peak - knee)
        target_mag = np.where(
            env_peak > knee,
            knee + (ceil - knee) * np.tanh(over / max(1e-9, ceil - knee)),
            env_peak,
        )
        gain = np.where(env_peak > 1e-12, target_mag / env_peak, 1.0)
        out = out * gain[:, None]

    # Final strict 4x inter-sample ceiling verification
    if oversample > 1:
        upL = signal.resample_poly(out[:, 0], oversample, 1)
        upR = signal.resample_poly(out[:, 1], oversample, 1)
        tp_max = float(max(np.max(np.abs(upL)), np.max(np.abs(upR))))
        if tp_max > ceil:
            out = out * (ceil / tp_max)
    return out


def calibrate_lufs_and_limit(
    x: np.ndarray,
    target_lufs: float = -14.3,
    ceil_db: float = -1.35,
    sr: int = SR,
    max_boost_db: float = 12.0,
) -> np.ndarray:
    """
    Two-pass exact EBU R128 loudness calibration + zero-ringing 4x true-peak limiting.
    Uses `-1.35 dBTP` WAV ceiling by default so downstream 256k AAC encoding stays <= -1.0 dBTP.
    """
    import os
    import tempfile
    import soundfile as sf

    y = soft_true_peak_limit(x, ceil_db=ceil_db, oversample=4)
    for _ in range(2):
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            twav = tmp.name
        try:
            sf.write(twav, y, sr, subtype="PCM_24")
            ln = measure_lufs_ffmpeg(twav)
        finally:
            if os.path.exists(twav):
                os.remove(twav)
        if not ln or "input_i" not in ln:
            break
        try:
            cur_lufs = float(ln["input_i"])
        except Exception:
            break
        if cur_lufs < -60.0:
            break
        err = target_lufs - cur_lufs
        if abs(err) <= 0.25:
            break
        delta = max(-18.0, min(max_boost_db, err))
        y = soft_true_peak_limit(y * (10.0 ** (delta / 20.0)), ceil_db=ceil_db, oversample=4)
    return y


def convolve_ir(buf: np.ndarray, ir: np.ndarray) -> np.ndarray:
    N = len(buf)
    wL = signal.fftconvolve(buf[:, 0], ir[:, 0], mode="full")[:N]
    wR = signal.fftconvolve(buf[:, 1], ir[:, 1], mode="full")[:N]
    return np.stack([wL, wR], axis=1)


def measure_lufs_ffmpeg(wav_path: str) -> Dict:
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats", "-i", wav_path,
        "-af", "loudnorm=I=-14:TP=-1.2:LRA=11:print_format=json",
        "-f", "null", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", check=True)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", res.stderr, re.DOTALL)
    if not m:
        raise RuntimeError("FFmpeg did not report loudness measurements")
    return json.loads(m.group(0))


def extract_audio_features(audio: np.ndarray, sr: int = SR) -> Dict:
    """
    Extract lightweight acoustic descriptors for similarity diagnostics (NOT a claim of musical sameness!).
    Includes 12-bin mean chroma, MFCC mean/std, spectral centroid/contrast, and normalized onset envelope summary.
    """
    import librosa

    mono = (0.5 * (audio[:, 0] + audio[:, 1]) if audio.ndim == 2 else audio).astype(np.float32)
    if sr != 22050:
        mono_22k = librosa.resample(mono, orig_sr=sr, target_sr=22050, res_type="soxr_vhq")
        fs = 22050
    else:
        mono_22k = mono
        fs = sr

    chroma = librosa.feature.chroma_cqt(y=mono_22k, sr=fs, hop_length=512)
    chroma_mean = np.mean(chroma, axis=1)
    chroma_norm = chroma_mean / (np.linalg.norm(chroma_mean) + 1e-9)

    mfcc = librosa.feature.mfcc(y=mono_22k, sr=fs, n_mfcc=13, hop_length=512)
    contrast = librosa.feature.spectral_contrast(y=mono_22k, sr=fs, hop_length=512)
    centroid = float(np.mean(librosa.feature.spectral_centroid(y=mono_22k, sr=fs, hop_length=512)))
    onset_env = librosa.onset.onset_strength(y=mono_22k, sr=fs, hop_length=512)
    # Downsample onset envelope to 64 fixed bins for cross-track envelope comparison
    idx = np.linspace(0, max(0, len(onset_env) - 1), 64)
    onset_64 = np.interp(idx, np.arange(len(onset_env)), onset_env) if len(onset_env) > 1 else np.zeros(64)
    onset_64 = onset_64 / (np.linalg.norm(onset_64) + 1e-9)

    return {
        "centroid_hz": round(centroid, 1),
        "chroma_12": [round(float(v), 5) for v in chroma_norm],
        "mfcc_mean_13": [round(float(v), 4) for v in np.mean(mfcc, axis=1)],
        "mfcc_std_13": [round(float(v), 4) for v in np.std(mfcc, axis=1)],
        "contrast_mean_7": [round(float(v), 4) for v in np.mean(contrast, axis=1)],
        "onset_64": [round(float(v), 5) for v in onset_64],
    }


def full_mix_qc_report(
    name: str,
    audio: np.ndarray,
    wav_path: str,
    sr: int = SR,
    run_seed: Optional[str] = None,
    plan_hash: Optional[str] = None,
    include_features: bool = False,
) -> Dict:
    """Comprehensive studio mix QC returning a structured JSON-serializable report dict."""
    import librosa

    mono = 0.5 * (audio[:, 0] + audio[:, 1])
    side = 0.5 * (audio[:, 0] - audio[:, 1])
    rms_st = math.sqrt(float(np.mean(audio ** 2)) + 1e-12)
    rms_m = math.sqrt(float(np.mean(mono ** 2)) + 1e-12)
    rms_s = math.sqrt(float(np.mean(side ** 2)) + 1e-12)
    side_ratio = rms_s / (rms_m + 1e-12)
    mono_loss_db = 20.0 * math.log10((rms_m + 1e-12) / (rms_st + 1e-12))
    lr_delta_db = 20.0 * math.log10(
        (math.sqrt(float(np.mean(audio[:, 0] ** 2)) + 1e-12))
        / (math.sqrt(float(np.mean(audio[:, 1] ** 2)) + 1e-12))
    )

    S = np.abs(librosa.stft(mono.astype(np.float32), n_fft=4096, hop_length=1024)) ** 2
    freqs = librosa.fft_frequencies(sr=sr, n_fft=4096)
    tot = float(np.sum(S)) + 1e-12
    bands = {}
    for bn, f1, f2 in [
        ("Sub", 20, 60),
        ("Bass", 60, 250),
        ("LowMid", 250, 800),
        ("Mid", 800, 2500),
        ("Pres", 2500, 6000),
        ("Air", 6000, 16000),
    ]:
        bands[bn] = round(100.0 * float(np.sum(S[(freqs >= f1) & (freqs < f2)])) / tot, 2)

    ln = measure_lufs_ffmpeg(wav_path)
    wav_sha256 = ""
    try:
        h = hashlib.sha256()
        with open(wav_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        wav_sha256 = h.hexdigest()
    except Exception:
        pass

    report = {
        "name": name,
        "sr": sr,
        "duration_s": round(len(audio) / float(sr), 3),
        "run_seed": run_seed,
        "plan_hash": plan_hash,
        "wav_sha256": wav_sha256,
        "ebu_r128": ln,
        "side_ratio": round(side_ratio, 4),
        "lr_delta_db": round(lr_delta_db, 3),
        "mono_fold_db": round(mono_loss_db, 3),
        "bands_pct": bands,
    }
    if include_features:
        report["features"] = extract_audio_features(audio, sr=sr)

    print(f"\n==================== STUDIO MIX QC: {name} ====================")
    if run_seed:
        print(f"  [PROVENANCE] seed={run_seed} | plan_hash={(plan_hash or '-')[:16]}")
    if ln:
        print(f"  [EBU R128  ] Integrated={ln.get('input_i')} LUFS | TruePeak={ln.get('input_tp')} dBTP | LRA={ln.get('input_lra')} LU")
    print(f"  [STEREO    ] SideRatio={side_ratio:.3f} | L/R Delta={lr_delta_db:+.2f} dB | MonoFold={mono_loss_db:+.2f} dB")
    print(f"  [SPECTRUM  ] Bands(%): {bands}")
    return report
