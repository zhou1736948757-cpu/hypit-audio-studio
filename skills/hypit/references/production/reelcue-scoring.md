# Full-stack audio: ReelCue + Sound-Skills (`sfx-sources`, `procedural-audio`, `audio-mixing`)

Read this when a Hypit production needs audio beyond raw recorded speech and Hypit's linear
`<audio:Clip>` gain/fades or vocal-only `<noiz:Music/>` (`@hypit/noiz-audio` requires lyrics and
has no instrumental-only mode).

All four audio skills (`reelcue`, `sfx-sources`, `procedural-audio`, `audio-mixing`) are bundled under
`skills/` in this plugin, coordinated by one shared 48 kHz stereo float bridge CLI:
`skills/reelcue/scripts/hypit_bridge.py` (which auto-discovers sibling `sfx-sources` and `procedural-audio` directories).

## Unified audio architecture (which tool owns what)

| Need | Primary skill | Role & local entry point |
|---|---|---|
| **Reference-matched original instrumental music & full-piece scoring** | `reelcue` | Reference profiling, 287 SampleRadar packs (HTTP Range 24-bit WAV), 3,301 kits, `rubberband` beat lock, `chroma_compatibility_score`, custom `score.py`, `-14 LUFS` ducked finish (`skills/reelcue/scripts/cue.py`) |
| **Real-world foley, paper/impact, and UI short SFX** | `sfx-sources` (+ `reelcue`) | Ranked search & parallel download across **Pixabay → Freesound → Mixkit → Kenney** (`skills/sfx-sources/scripts/sfx.py`), complemented by ReelCue's SampleRadar FX packs & Freesound CC0 (`hypit_bridge.py sfx-search` / `sfx-fetch`) |
| **Exact beat-locked risers, whooshes, sub-drops & reversed swells** | `procedural-audio` | Pure-Python `noise_sweep`, `sub_drop`, `reverse`, `kweighted_db` & spectrogram checks ready out of the box (optional Surge XT / sfizz VST3; `skills/procedural-audio/scripts/audio_kit.py`), callable directly from `hypit_bridge.py render-fx` |
| **Vocal cleanup (HPF/EQ/2:1 comp) & light talking-head FFmpeg mastering (`-16 LUFS`)** | `audio-mixing` | Restrained FFmpeg vocal cleanup (`hypit_bridge.py clean-voice` / `prepare --clean-voice`), explicit-gain `amix`, optional `sidechaincompress`, and two-pass linear `loudnorm` (`hypit_bridge.py mix-ffmpeg`) |

## Direct multimodal listening + mathematical guardrails (applies to ALL 4 skills)

This environment's multimodal model can **listen to audio and watch video natively** (via
`read_file` on `.wav`, `.mp3`, and `.mp4` files). Do **not** treat upstream "blind LLM" disclaimers
as applying when native audio reading is available:

- **Judge texture and musicality directly with your ears:** Open and actually listen to reference
  tracks, downloaded `sfx-sources` / SampleRadar / Freesound SFX candidates, synthesized
  `procedural-audio` risers/hits, cleaned voice before/after EQ, 15–20 s score sketches, and
  rendered finals (`full.mp4`, `full.wav`, `music.wav`). Evaluate timbre authenticity, groove,
  SFX material/weight fit, breath/sibilance preservation, and emotional arc directly.
- **Use scripts as mathematical guardrails, not substitutes for ears:**
  - `cue.py profile` / `video_analyzer.py`: objective BPM, cut timestamps, energy curves
  - `hypit_bridge.py probe-sfx`: exact `perceived_peak_at_s` (for frame-accurate attack offset) and
    `tail_minus20db_end_s` (so long tails do not mask the next spoken phrase)
  - `librosa.yin` + `arrange.shift_to_note` + `arrange.chroma_compatibility_score`: tuning & harmony guards
  - `audio_kit.py check` / `ebur128=peak=true` / `studio_mixer.py`: loudness, K-weighted per-beat energy, True Peak ceiling
- **Texture wins over raw metrics:** If an auditioned clip or take clearly sounds better in context
  than one with slightly closer spectral statistics or higher download counts, keep the better-sounding
  option while respecting loudness/peak guardrails.
- **Evidence honesty:** Only report listening observations for files you actually opened and heard.
  Invite final user listening sign-off before publishing.

## Scope guardrail (native-audio AI video shots)

Follow the native AI-video audio guardrail without exception:

- **Allowed:** Hypit pure code-rendered MG, HTML/Canvas animations, screen demos, live-action
  talking-head edits, and silent B-roll inserts (such as `gbro-collage-broll`).
- **Strictly prohibited:** Never post-add Foley/SFX or overwrite native model audio on AI video
  model shots (Seedance, MiniMax H3, Gemini Omni, Veo, etc.). When rendering `stems/fx.wav` via
  `hypit_bridge.py render-fx`, pass any AI-shot time ranges in `"forbidden_windows": [{"start": ..., "end": ...}]`
  so overlap is blocked programmatically.

## Choosing the right Hypit audio pipeline

```powershell
$PLUGIN_ROOT = "$HOME/.gemini/config/plugins/hypit-audio-studio"  # adjust if cloned elsewhere
$R = "$PLUGIN_ROOT/skills/reelcue/scripts"
$SFX = "$PLUGIN_ROOT/skills/sfx-sources/scripts/sfx.py"
```

### Path A: Full original score + SFX + mastering (`Hypit -> audio-mixing -> sfx-sources/procedural-audio -> ReelCue`)
Best for MG explainers, promo films, and music-driven talking-head pieces:

1. **Prepare Hypit render + exact speech intervals (with optional gentle vocal cleanup):**
   ```powershell
   python "$R\hypit_bridge.py" prepare `
     --video .\output\final.mp4 `
     --voice .\assets\voice_clean.wav `
     --transcript .\transcript.json `
     --clean-voice `
     --out .\scoring_run1
   ```
   *(For silent pure-MG with no speech, pass `--discard-target-audio` and omit `--voice` / `--clean-voice`.)*
2. **Gather & audition SFX (real clips + procedural hits):**
   ```powershell
   # Real-world / UI SFX via sfx-sources (Pixabay -> Freesound -> Mixkit -> Kenney)
   python "$SFX" pixabay "paper rip short" --urls
   python "$SFX" freesound "subtle whoosh" --license cc0 --urls
   python "$SFX" kenney interface-sounds
   python "$SFX" get .\scoring_run1\sfx_cache fs:<id> px:<id>

   # Or SampleRadar 24-bit WAV / Freesound CC0 via ReelCue bridge
   python "$R\hypit_bridge.py" sfx-search "impact riser" --source both --min-dur 0.05

   # Inspect exact peak offset & tail decay, then audition directly with read_file
   python "$R\hypit_bridge.py" probe-sfx .\scoring_run1\sfx_cache\clip.wav
   ```
3. **Render frame-accurate `stems/fx.wav` combining external clips + `procedural-audio` synths:**
   Write `fx_cues.json` (`duration_s`, optional `forbidden_windows`, and `cues` mixing `"kind": "file"` with `"align": "peak"`, `"kind": "noise_sweep"`, and `"kind": "sub_drop"`), then run:
   ```powershell
   python "$R\hypit_bridge.py" render-fx --cues .\scoring_run1\fx_cues.json --out .\scoring_run1\stems\fx.wav
   ```
4. **Compose `stems/music.wav` via ReelCue** (`cue.py profile`, `video_analyzer.py`, `cue.py kits`, custom `score.py`), audition directly via `read_file`, and master via:
   ```powershell
   python "$R\cue.py" finish .\output\final.mp4 .\scoring_run1\stems .\scoring_run1\preview1
   ```

### Path B: Lightweight talking-head / MG SFX + vocal polish without full music scoring (`Hypit -> sfx-sources/procedural-audio -> audio-mixing`)
Best for normal talking-head videos needing crisp vocal EQ/compression + restrained subtitle/transition SFX (and optional existing BGM) at `-16 LUFS`:

```powershell
# Render stems/fx.wav from fx_cues.json (sfx-sources clips + procedural-audio sweeps/drops)
python "$R\hypit_bridge.py" render-fx --cues .\fx_cues.json --out .\fx.wav --duration 60.0

# Clean voice + sum explicit gains + two-pass linear loudnorm (-16 LUFS, <= -1 dBTP)
python "$R\hypit_bridge.py" mix-ffmpeg `
  --video .\output\final.mp4 `
  --fx .\fx.wav `
  --clean-voice `
  --lufs -16 --tp -1.0 `
  --out .\audio_final
```
*(Add `--music .\bgm.wav --music-gain-db -14 --duck-music` if also mixing an existing BGM track.)*

### Path C: Stem round-trip back into Hypit Studio (`Hypit -> ReelCue -> Hypit SVML`)
When continuing visual/caption iteration inside **Hypit Studio** with the ducked score underneath:

```powershell
python "$R\hypit_bridge.py" export-ducked `
  --stems .\scoring_run1\stems `
  --out .\productions\target\assets `
  --prefix score_v1
```
Import the printed `<asset:Audio>` / `<mediaop:Normalize>` / `<audio:Track>` snippet with `gain="1"` and avoid double ducking or double loudness limiting.
