from typing import *
import numpy as np
import math,random,hashlib
ENGINE_VERSION="reelcue-ref-1"
VERIFIED_CC0_OCTAVE_OFFSETS: Dict[str, int] = {
    "osiris_piano": 0,
    "sneakybass": 0,
    "shinyguitar": 0,
    "vcsl_harp": 0,
    "vcsl_marimba": +1,
    "vcsl_vibraphone": +1,
    "vcsl_tenor_sax": +1,
    "vsco_trumpet_stac": +1,
    "vsco_trombone_stac": +1,
    "vsco_f_horn_stac": +1,
    "vsco_flute": +1,
    "bigcat_cello": +1,
}
def shift_to_note(
    sample_audio: np.ndarray,
    src_note: str,
    dst_note: str,
    allowed_pitch_classes: Sequence[int],
    sr: int = 48000,
    library_name: Optional[str] = None,
) -> np.ndarray:
    """
    Zero-wrong-note pitch shifter:
      - Automatically accounts for verified CC0 octave naming offsets if `library_name` is given
      - Computes semitones mathematically via librosa.note_to_midi (never by hand!)
      - Asserts abs(semitones) <= 4 AND destination pitch class in allowed scale
    """
    import librosa

    oct_off = VERIFIED_CC0_OCTAVE_OFFSETS.get(library_name, 0) if library_name else 0
    src_midi = int(round(librosa.note_to_midi(src_note))) + 12 * oct_off
    dst_midi = int(round(librosa.note_to_midi(dst_note)))
    st = dst_midi - src_midi
    assert abs(st) <= 4, f"Pitch shift {st:+d} st ({src_note}[off={oct_off:+d}oct] -> {dst_note}) exceeds +-4 st cap!"
    assert (dst_midi % 12) in set(allowed_pitch_classes), (
        f"Destination note {dst_note} (pc={dst_midi%12}) violates allowed scale {allowed_pitch_classes}!"
    )
    if st == 0:
        return sample_audio.copy()
    if sample_audio.ndim == 2:
        l = librosa.effects.pitch_shift(sample_audio[:, 0].astype(np.float32), sr=sr, n_steps=st, res_type="soxr_vhq")
        r = librosa.effects.pitch_shift(sample_audio[:, 1].astype(np.float32), sr=sr, n_steps=st, res_type="soxr_vhq")
        return np.stack([l, r], axis=1).astype(np.float64)
    return librosa.effects.pitch_shift(sample_audio.astype(np.float32), sr=sr, n_steps=st, res_type="soxr_vhq").astype(np.float64)


def place_loop_grid(
    buf: np.ndarray,
    loop_audio: np.ndarray,
    t_start_s: float,
    t_end_s: float,
    sr: int = 48000,
    gain: float = 1.0,
    fade_ms: float = 12.0,
) -> None:
    """Tile a beat-locked stereo loop strictly onto clean musical boundaries [t_start_s, t_end_s]."""
    i0 = max(0, int(round(t_start_s * sr)))
    i1 = min(len(buf), int(round(t_end_s * sr)))
    if i1 <= i0 or len(loop_audio) == 0:
        return
    span = i1 - i0
    reps = int(math.ceil(span / len(loop_audio)))
    tiled = np.tile(loop_audio, (reps, 1))[:span].astype(np.float64) * gain
    nf = min(span // 4, int(round(fade_ms * 0.001 * sr)))
    if nf > 1:
        tiled[:nf] *= np.linspace(0.0, 1.0, nf)[:, None]
        tiled[-nf:] *= np.linspace(1.0, 0.0, nf)[:, None]
    buf[i0:i1] += tiled


def place_role_sequence(
    buf: np.ndarray,
    loop_audios: Sequence[np.ndarray],
    section_bounds_s: Sequence[Tuple[float, float]],
    sr: int = 48000,
    gain: float = 1.0,
    xfade_ms: float = 45.0,
) -> None:
    """
    NON-STACKING RULE for tonal foreground roles (`guitar / keys / lead / synth / pad / bass`):
    NEVER stack 2 independent tonal loops of the SAME role simultaneously!
    Instead, hand off sequentially across sections (Act A -> Act B -> ...) with clean crossfades.
    """
    if not loop_audios or not section_bounds_s:
        return
    for idx, (t0, t1) in enumerate(section_bounds_s):
        lp = loop_audios[idx % len(loop_audios)]
        place_loop_grid(buf, lp, t0, t1, sr=sr, gain=gain, fade_ms=xfade_ms)


def insert_hard_stop(
    buf: np.ndarray,
    t_stop_s: float,
    t_resume_s: float,
    sr: int = 48000,
    fade_ms: float = 8.0,
) -> None:
    """Cleanly mute a music bus between [t_stop_s, t_resume_s] for hero visual breaks."""
    i0 = max(0, int(round(t_stop_s * sr)))
    i1 = min(len(buf), int(round(t_resume_s * sr)))
    if i1 <= i0:
        return
    nf = min((i1 - i0) // 2, int(round(fade_ms * 0.001 * sr)))
    if nf > 1:
        buf[i0 : i0 + nf] *= np.linspace(1.0, 0.0, nf)[:, None]
        buf[i0 + nf : i1 - nf] = 0.0
        buf[i1 - nf : i1] *= np.linspace(0.0, 1.0, nf)[:, None]
    else:
        buf[i0:i1] = 0.0


def duck_for_dialogue(
    music_bus: np.ndarray,
    speech_segments: Sequence[Dict],
    sr: int = 48000,
    duck_db: float = -8.5,
    pre_s: float = 0.22,
    post_s: float = 0.28,
) -> np.ndarray:
    """Smooth broadcast dialogue ducking envelope derived from speech segment timestamps."""
    N = len(music_bus)
    env_db = np.zeros(N, dtype=np.float64)
    for seg in speech_segments:
        s0 = max(0, int(round((float(seg["start"]) - pre_s) * sr)))
        s1 = min(N, int(round((float(seg["end"]) + post_s) * sr)))
        env_db[s0:s1] = duck_db
    # Smooth envelope with 80ms moving average
    win = max(1, int(round(0.08 * sr)))
    kernel = np.ones(win, dtype=np.float64) / win
    smooth_db = np.convolve(env_db, kernel, mode="same")
    gain = 10.0 ** (smooth_db / 20.0)
    return music_bus * gain[:, None]

def derive_rng(run_seed: str, domain: str, engine_version: str = ENGINE_VERSION) -> random.Random:
    """Derive an isolated deterministic PRNG for a specific decision domain."""
    digest = hashlib.blake2b(
        f"{engine_version}|{run_seed}|{domain}".encode("utf-8"),
        digest_size=16,
    ).digest()
    return random.Random(int.from_bytes(digest, "big"))
def chroma_compatibility_score(
    audio_a: np.ndarray,
    audio_b: np.ndarray,
    sr: int,
    bpm: float,
    max_clash_ratio: float = 0.24,
) -> Dict:
    """
    Beat-by-beat CQT chroma compatibility check between two aligned stereo/mono audio buffers.
    Flags minor-second (1 st) and tritone (6 st) strong simultaneous clashes across beats.
    """
    import librosa

    n = min(len(audio_a), len(audio_b))
    a = (0.5 * (audio_a[:n, 0] + audio_a[:n, 1]) if audio_a.ndim == 2 else audio_a[:n]).astype(np.float32)
    b = (0.5 * (audio_b[:n, 0] + audio_b[:n, 1]) if audio_b.ndim == 2 else audio_b[:n]).astype(np.float32)

    if sr != 22050:
        a = librosa.resample(a, orig_sr=sr, target_sr=22050, res_type="soxr_vhq")
        b = librosa.resample(b, orig_sr=sr, target_sr=22050, res_type="soxr_vhq")
        fs = 22050
    else:
        fs = sr

    beat_n = max(512, int(round((60.0 / max(40.0, bpm)) * fs)))
    n_beats = max(1, len(a) // beat_n)

    dots = []
    clashes = []
    for k in range(n_beats):
        seg_a = a[k * beat_n : (k + 1) * beat_n]
        seg_b = b[k * beat_n : (k + 1) * beat_n]
        if float(np.sqrt(np.mean(seg_a ** 2))) < 1e-4 or float(np.sqrt(np.mean(seg_b ** 2))) < 1e-4:
            continue
        ca = np.mean(librosa.feature.chroma_cqt(y=seg_a, sr=fs, hop_length=256), axis=1)
        cb = np.mean(librosa.feature.chroma_cqt(y=seg_b, sr=fs, hop_length=256), axis=1)
        ca = ca / (np.sum(ca) + 1e-9)
        cb = cb / (np.sum(cb) + 1e-9)
        dots.append(float(np.dot(ca, cb) / (np.linalg.norm(ca) * np.linalg.norm(cb) + 1e-9)))
        # Dissonance mass: minor 2nd (+1, -1) + tritone (+6)
        clash = float(
            np.sum(ca * np.roll(cb, 1))
            + np.sum(ca * np.roll(cb, -1))
            + 0.65 * np.sum(ca * np.roll(cb, 6))
        )
        clashes.append(clash)

    mean_dot = float(np.mean(dots)) if dots else 1.0
    mean_clash = float(np.mean(clashes)) if clashes else 0.0
    worst_clash = float(np.max(clashes)) if clashes else 0.0
    compatible = (mean_clash <= max_clash_ratio) and (worst_clash <= max_clash_ratio * 1.65)
    return {
        "compatible": bool(compatible),
        "beats_checked": len(dots),
        "mean_chroma_cos": round(mean_dot, 4),
        "mean_clash_ratio": round(mean_clash, 4),
        "worst_beat_clash": round(worst_clash, 4),
    }