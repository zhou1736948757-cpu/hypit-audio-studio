import datetime
import hashlib
import json
import os
import random
import re
import struct
import subprocess
import tempfile
import zlib
from collections import Counter
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np
import requests
import soundfile as sf

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
}

CATALOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sampleradar_catalog.json")

# Legacy aliases for backwards compatibility with earlier scripts
_LEGACY_ALIASES = {
    "french_house":  "https://cdn.mos.musicradar.com/audio/samples/musicradar-french-house-chillout-samples.zip",
    "jackin_house":  "https://cdn.mos.musicradar.com/audio/samples/musicradar-jacking-house-samples.zip",
    "acoustic_gtr":  "https://cdn.mos.musicradar.com/audio/samples/musicradar-acoustic-guitar-samples.zip",
}

_CATALOG_CACHE: Optional[List[Dict]] = None


def load_catalog() -> List[Dict]:
    """Load the lightweight 287-pack SampleRadar JSON catalog."""
    global _CATALOG_CACHE
    if _CATALOG_CACHE is None:
        if os.path.exists(CATALOG_PATH):
            with open(CATALOG_PATH, "r", encoding="utf-8") as f:
                _CATALOG_CACHE = json.load(f)
        else:
            _CATALOG_CACHE = []
    return _CATALOG_CACHE


def _build_pack_map() -> Dict[str, str]:
    m = dict(_LEGACY_ALIASES)
    for item in load_catalog():
        m[item["pack_id"]] = item["zip_url"]
    return m


SAMPLERADAR_PACKS: Dict[str, str] = _build_pack_map()


def _get_proxies() -> Optional[Dict[str, str]]:
    hp = os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy")
    hsp = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if hp or hsp:
        return {"http": hp or hsp, "https": hsp or hp}
    return None


def _default_cache_dir() -> str:
    d = os.path.join(tempfile.gettempdir(), "reelcue_loop_cache")
    os.makedirs(d, exist_ok=True)
    return d


class RemoteZip:
    """Zero-full-download HTTP 206 Range reader for remote studio WAV .zip packs."""

    def __init__(self, url: str):
        if not re.fullmatch(r"https://cdn\.mos\.musicradar\.com/[^?#\s]+\.zip", url, re.I):
            raise ValueError("Use a SampleRadar archive from the catalog")
        self.url = url
        self.proxies = _get_proxies()
        r = requests.head(url, headers=DEFAULT_HEADERS, proxies=self.proxies, timeout=20, allow_redirects=False)
        if r.status_code != 200:
            raise RuntimeError("Archive unavailable. Verify the original source.")
        r.raise_for_status()
        self.url = r.url
        if "Content-Length" not in r.headers:
            raise RuntimeError(f"Missing Content-Length header for {self.url}")
        self.size = int(r.headers["Content-Length"])
        self.entries: Dict[str, tuple] = {}
        self._parse_central_dir()

    def _get_range(self, start: int, end: int) -> bytes:
        end = min(end, self.size - 1)
        if not 0 <= start <= end:
            raise ValueError("Invalid range")
        r = requests.get(
            self.url,
            headers={**DEFAULT_HEADERS, "Range": f"bytes={start}-{end}"},
            proxies=self.proxies,
            timeout=30, stream=True, allow_redirects=False,
        )
        if r.status_code != 206 or not r.headers.get("Content-Range","").startswith(f"bytes {start}-{end}/"):
            r.close()
            raise RuntimeError(f"HTTP Range failed ({r.status_code}) for {self.url}")
        return r.content

    def _parse_central_dir(self):
        tail_len = min(65557, self.size)
        tail = self._get_range(self.size - tail_len, self.size - 1)
        eocd_pos = tail.rfind(b"PK\x05\x06")
        if eocd_pos == -1:
            raise RuntimeError(f"ZIP EOCD not found in {self.url}")
        _, _, _, _, total_entries, cd_size, cd_offset, _ = struct.unpack_from("<IHHHHIIH", tail, eocd_pos)
        cd = self._get_range(cd_offset, cd_offset + cd_size - 1)
        pos = 0
        for _ in range(total_entries):
            if cd[pos:pos + 4] != b"PK\x01\x02":
                break
            (
                _, _, _, comp_method, _, _, _, comp_size, uncomp_size,
                name_len, extra_len, comment_len, _, _, _, local_hdr_offset,
            ) = struct.unpack_from("<HHHHHHIIIHHHHHII", cd, pos + 4)
            name = cd[pos + 46 : pos + 46 + name_len].decode("utf-8", errors="replace")
            pos += 46 + name_len + extra_len + comment_len
            if not name.endswith("/") and "__MACOSX" not in name:
                self.entries[name] = (comp_method, comp_size, uncomp_size, local_hdr_offset)

    def list_wavs(self, keyword: str = "") -> List[str]:
        kw = keyword.lower()
        return sorted(k for k in self.entries if k.lower().endswith(".wav") and (not kw or kw in k.lower()))

    def extract_wav(self, entry_name: str, out_path: str) -> str:
        if os.path.exists(out_path) and os.path.getsize(out_path) > 1024:
            return out_path
        comp_method, comp_size, _, offset = self.entries[entry_name]
        raw = self._get_range(offset, offset + 30 + len(entry_name.encode("utf-8")) + 512 + comp_size)
        if raw[:4] != b"PK\x03\x04":
            raise RuntimeError(f"Invalid local ZIP header for {entry_name}")
        nlen, elen = struct.unpack_from("<HH", raw, 26)
        comp_data = raw[30 + nlen + elen : 30 + nlen + elen + comp_size]
        if comp_method == 0:
            data = comp_data
        elif comp_method == 8:
            data = zlib.decompress(comp_data, -15)
        else:
            raise ValueError(f"Unsupported ZIP compression method: {comp_method}")
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "wb") as f:
            f.write(data)
        return out_path


_RZ_CACHE: Dict[str, "RemoteZip"] = {}


def get_remote_zip(pack_key_or_url: str) -> RemoteZip:
    """Get a cached RemoteZip handle by pack_id or direct ZIP URL."""
    url = SAMPLERADAR_PACKS.get(pack_key_or_url, pack_key_or_url)
    rz = _RZ_CACHE.get(url)
    if rz is None:
        rz = RemoteZip(url)
        _RZ_CACHE[url] = rz
    return rz


def fetch_sampleradar_wav(pack_key_or_url: str, entry_name: str, cache_dir: Optional[str] = None) -> str:
    """Surgically download 1 studio 24-bit WAV loop from a SampleRadar pack (cached)."""
    url = SAMPLERADAR_PACKS.get(pack_key_or_url, pack_key_or_url)
    cdir = cache_dir or _default_cache_dir()
    h = hashlib.md5(f"{url}::{entry_name}".encode("utf-8")).hexdigest()[:12]
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.basename(entry_name))
    out_path = os.path.join(cdir, f"sr_{h}_{safe}")
    if os.path.exists(out_path) and os.path.getsize(out_path) > 1024:
        return out_path
    rz = get_remote_zip(url)
    return rz.extract_wav(entry_name, out_path)


def fetch_freesound_cc0_hq(preview_hq_url: str, cache_dir: Optional[str] = None) -> str:
    """Cache a preview. Caller must verify the individual sound license."""
    if not re.fullmatch(r"https://cdn\.freesound\.org/previews/\d+/\d+_\d+-hq\.(mp3|ogg)", preview_hq_url):
        raise ValueError("Expected an official Freesound preview URL")
    cdir = cache_dir or _default_cache_dir()
    h = hashlib.md5(preview_hq_url.encode("utf-8")).hexdigest()[:12]
    ext = os.path.splitext(preview_hq_url)[1] or ".mp3"
    out_path = os.path.join(cdir, f"fs_cc0_{h}{ext}")
    if os.path.exists(out_path) and os.path.getsize(out_path) > 1024:
        return out_path
    r = requests.get(preview_hq_url, headers=DEFAULT_HEADERS, proxies=_get_proxies(), timeout=25, allow_redirects=False)
    if r.status_code != 200:
        raise RuntimeError("Preview unavailable")
    r.raise_for_status()
    with open(out_path, "wb") as f:
        f.write(r.content)
    return out_path


def search_freesound_cc0(query: str, min_dur: float = 2.0, max_dur: float = 20.0) -> List[Dict[str, str]]:
    """Search Freesound strictly restricted to CC0 Public Domain sounds."""
    r = requests.get(
        "https://freesound.org/search/",
        params={"q": query, "f": f'license:"Creative Commons 0" duration:[{min_dur} TO {max_dur}]'},
        headers=DEFAULT_HEADERS,
        proxies=_get_proxies(),
        timeout=20,
    )
    r.raise_for_status()
    mp3s = list(dict.fromkeys(re.findall(r"https://cdn\.freesound\.org/previews/\d+/(\d+)_(\d+)-lq\.mp3", r.text)))
    names = dict(re.findall(r'href="/people/[^/]+/sounds/(\d+)/"[^>]*>([^<]{2,90})<', r.text))
    results = []
    for sid, uid in mp3s:
        prefix = sid[:-3] if len(sid) > 3 else "0"
        results.append({
            "id": sid,
            "name": names.get(sid, f"sound_{sid}").strip(),
            "hq_mp3": f"https://cdn.freesound.org/previews/{prefix}/{sid}_{uid}-hq.mp3",
            "page": f"https://freesound.org/s/{sid}/",
        })
    return results


def load_loop_locked(
    audio_path: str,
    target_sr: int = 48000,
    tempo_ratio: float = 1.0,
    pitch_semitones: float = 0.0,
    exact_dur_s: Optional[float] = None,
) -> np.ndarray:
    """
    Load any real human loop (WAV/MP3/OGG) and time-stretch / pitch-shift cleanly
    using studio-grade ffmpeg `librubberband` (formant=preserved, pitchq=quality).
    Returns stereo float64 array at `target_sr`.
    """
    assert abs(pitch_semitones) <= 3.05, f"Loop pitch shift {pitch_semitones:+.2f} st exceeds +-3 st studio limit!"
    assert 0.80 <= tempo_ratio <= 1.25, f"Loop tempo ratio {tempo_ratio:.3f} exceeds safe 0.80-1.25x range!"

    use_rb = (abs(tempo_ratio - 1.0) > 1e-4) or (abs(pitch_semitones) > 1e-4)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_wav = tmp.name
    try:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", audio_path]
        if use_rb:
            pitch_scale = 2.0 ** (pitch_semitones / 12.0)
            cmd += [
                "-af",
                f"rubberband=tempo={tempo_ratio:.6f}:pitch={pitch_scale:.6f}:formant=preserved:pitchq=quality:transients=crisp",
            ]
        cmd += ["-ar", str(target_sr), "-ac", "2", "-c:a", "pcm_s24le", tmp_wav]
        subprocess.run(cmd, check=True)
        audio, sr = sf.read(tmp_wav, dtype="float64")
    finally:
        if os.path.exists(tmp_wav):
            os.remove(tmp_wav)

    if audio.ndim == 1:
        audio = np.stack([audio, audio], axis=1)
    if exact_dur_s is not None:
        target_n = int(round(exact_dur_s * target_sr))
        if len(audio) > target_n:
            audio = audio[:target_n]
            # Tiny 4ms de-click fade at tail
            nf = min(len(audio), int(0.004 * target_sr))
            audio[-nf:] *= np.linspace(1.0, 0.0, nf)[:, None]
        elif len(audio) < target_n:
            pad = np.zeros((target_n - len(audio), 2), dtype=np.float64)
            audio = np.vstack([audio, pad])
    return audio

