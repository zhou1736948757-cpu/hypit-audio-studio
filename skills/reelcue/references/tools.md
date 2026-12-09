# Local tools

See [setup](../README.md) for dependencies. Check installed tools and model caches first. Ask before uploading media or downloading large models. Use normal Python without -O so pitch guards remain active. Replace S below with the absolute path to the installed scripts directory. Quote paths with spaces and use new working directories for each revision. Analyze long footage in sections.

## Analyze and shortlist

```sh
python S/cue.py profile reference.mp4 > reference.json
python S/video_analyzer.py target.mp4 video.json
python S/cue.py kits 114 bass guitar > shortlist.json
```

profile reads the first audio stream. Prefer an isolated music file. It reports onset autocorrelation tempo candidates and two-second RMS, spectral centroid and bass power windows. Estimate rhythm by ear if candidates are absent. Video scans default to at most 30 fps. Add --speech only with a ready and authorized speech model. Absent or failed speech detection cannot establish silence. Inspect all streams and original frame timestamps with ffprobe.

Replace tempo and roles with the arrangement requirements. kits filters by role and stretch range, then draws up to ten candidates weighted by catalog rating and proximity to native tempo. Relax role combinations or use local recordings if none qualify. Verify style, harmony and rights before final selection. Use arrange.derive_rng(seed,"selection").choices(items,weights=...) on approved options. Prioritize quality over uniformity. Pass --seed and 32 lowercase hex digits to reproduce a shortlist. Without the catalog, generate a seed using secrets.token_hex(16).

Read exact filenames from loops_by_role. Look up zip_url by pack_id in pack_meta in kit_catalog.json.gz. These packs are supplier archives. After verifying terms, call loop_fetcher.fetch_sampleradar_wav(url, entry, cache_dir=existing_project_cache). Fetch only required entries. Sources without range support are rejected. Verify Freesound results on their individual pages. Previews are lossy. Fall back to authorized local recordings or another verified source.

## Render

Write score.py in the project. Add S to sys.path. Compute N=round(duration*48000) from the first video stream duration reported by ffprobe. Allocate numpy.zeros((N,2)) for each bus. Calculate sample positions from absolute times to prevent rounding drift. Supply plan-specific variables in this example.

```python
import arrange, loop_fetcher, soundfile as sf
clip = loop_fetcher.load_loop_locked(path, tempo_ratio=bpm/native_bpm)
arrange.place_loop_grid(music, clip, start, end, gain=linear_gain)
sf.write("music.wav", music, 48000, subtype="FLOAT")
```

place_loop_grid repeats until end. Limit it to the planned phrase span. Write lead notes, chords, dynamics, entrances and effect envelopes for this edit. Add one-shots at their sample positions, allowing for decay and trimming boundaries. Write fx.wav and optional voice.wav in the same format. Include retained production sound in voice. Avoid double ducking. If no effects are warranted, explain and supply silent fx. All stems start at zero and contain exactly N stereo frames.

If timestamps or duration are unusable, normalize a working copy and verify frame count and audio offset. Map and verify additional video streams or subtitles separately.

Create mix.json beside the stems, for example `{"speech":[{"start":1.2,"end":2.5}],"duck_db":-6,"lufs":-14.3,"ceiling":-1.35}`. Use an empty speech array without dialogue. Add `"discard_target_audio":true` only for verified silence or explicit authorization to discard all old sound. The output directory must not exist.

```sh
python S/cue.py finish target.mp4 stems preview1 > qc.json
python S/cue.py profile preview1/music.mp4 > scored.json
```

finish copies the video stream, writes 48 kHz/24-bit WAV and AAC MP4, and reports encoded input_i and input_tp. Missing measurements fail review. Aim for about −14 LUFS and at most −1 dBTP by default. Lower ceiling and rerender if needed. Check short-term levels, dialogue, opening and ending for sudden drops. Verify streams, frame count and duration with ffprobe. Decode each video using `ffmpeg -v error -i full.mp4 -f null -`.

## Reproduction and duplicate checks

Keep score.py, plan.md, source locations, licenses, hashes, tempo and pitch adjustments, seed, tool and dependency versions, catalog hash and history snapshot hash. Reproduction requires the same plan and assets in addition to the seed.

In manifest.json include foreground_sha256, an array of lead source hashes that may be empty, and motifs, an array of principal motifs. Encode adjacent semitone differences, onset beats relative to the first note and durations in beats, rounded consistently to three decimals. For rhythm-only works record the main rhythmic pattern. Keep history.sqlite in a user-authorized local directory shared across projects. Otherwise use project-local history and disclose its limited coverage.

```sh
python S/ledger.py history.sqlite manifest.json
python S/ledger.py history.sqlite manifest.json --commit
```

Check first. Commit only after approval. Exit code 1 on an exact match calls for rewriting or replacing the material. Do not register a reproduction twice. The ledger stores hashes only. Compare with references and known works separately since it cannot identify variations or similarities across users.
