# Hypit & Sound-Skills Integration + Native Multimodal Listening

ReelCue operates as the **original scoring & mastering engine** inside a unified local audio stack
with **Hypit** and **Sound-Skills** (`sfx-sources`, `procedural-audio`, `audio-mixing`), linked by
`scripts/hypit_bridge.py`.

## 1. Native multimodal listening overrides "blind scoring"

ReelCue's upstream rules defensively assume a text-only assistant that cannot hear audio. When
running inside an audio/video-capable multimodal agent (such as Gemini / Antigravity where
`read_file` reads `.wav`, `.mp3`, and `.mp4` directly):

- **Actually listen** to the reference audio, fetched SampleRadar / Freesound / `sfx-sources`
  candidates, synthesized `procedural-audio` risers/hits, cleaned vocals, 15–20 s sketches,
  `music.wav`, `fx.wav`, and final `full.mp4` via `read_file`.
- **Use your own ears to judge artistic texture**: timbre authenticity, groove swing, harmonic
  warmth, whether SFX match visual material/weight, whether dialogue breaths and consonants remain
  clean, and whether transitions feel natural.
- **Use scripts as mathematical assistants**: `cue.py`, `video_analyzer.py`, `arrange.py`,
  `studio_mixer.py`, `hypit_bridge.py probe-sfx`, and `audio_kit.py check` supply exact timing,
  peak offsets, pitch/chroma clash guards, and LUFS/True Peak compliance.
- **Texture wins over raw metrics** (while keeping loudness/peak ceilings clean). State clearly
  which files you auditioned directly and still invite final user sign-off.

## 2. Unified role split across the local audio stack

- **`reelcue`**: Reference-matched original instrumental music (`score.py` -> `stems/music.wav`),
  SampleRadar 287-pack HTTP-Range 24-bit stems, Freesound CC0, `-14 LUFS` ducked finishing.
- **`sfx-sources`** (`../sfx-sources/scripts/sfx.py` relative to `reelcue`): Ranked search/download across
  Pixabay, Freesound (with downloads/ratings/uploader mic notes), Mixkit, and Kenney UI packs.
- **`procedural-audio`** (`../procedural-audio/scripts/audio_kit.py` relative to `reelcue`): Pure-Python
  `noise_sweep` (risers/whooshes), `sub_drop`, reversed swells, K-weighted per-beat analysis
  (plus optional Surge XT / sfizz VST3).
- **`audio-mixing`**: Restrained FFmpeg vocal cleanup (HPF/EQ/2:1 comp) and two-pass linear
  `loudnorm` (`-16 LUFS` talking-head path).

## 3. Hypit handoff commands (`scripts/hypit_bridge.py`)

```powershell
$PLUGIN_ROOT = "$HOME/.gemini/config/plugins/hypit-audio-studio"  # adjust if installed elsewhere
$R = "$PLUGIN_ROOT/skills/reelcue/scripts"

# 1. Ingest Hypit video + clean voice + transcript (optional --clean-voice runs audio-mixing HPF+comp)
python "$R\hypit_bridge.py" prepare --video <final.mp4> --voice <voice.wav> --transcript <transcript.json> --clean-voice --out <workdir>

# 2. Measure peak attack offset & tail length of any downloaded SFX clip
python "$R\hypit_bridge.py" probe-sfx <sfx_clip.wav>

# 3. Render stems/fx.wav combining sfx-sources clips + procedural-audio synths (with AI-shot forbidden_windows guard)
python "$R\hypit_bridge.py" render-fx --cues <fx_cues.json> --out <workdir>\stems\fx.wav

# 4a. Full music score finish (-14 LUFS ducked):
python "$R\cue.py" finish <target.mp4> <workdir>\stems <workdir>\preview1

# 4b. Lightweight talking-head / SFX-only finish (-16 LUFS two-pass loudnorm, no full music score):
python "$R\hypit_bridge.py" mix-ffmpeg --video <final.mp4> --fx <workdir>\stems\fx.wav --clean-voice --out <workdir>\audio_final

# 5. Optional Studio round-trip back into Hypit SVML:
python "$R\hypit_bridge.py" export-ducked --stems <workdir>\stems --out <hypit_project>\assets --prefix score_v1
```

## 4. Native AI video guardrail

- Score/SFX only Hypit pure MG, HTML animation, screen demos, live-action talking-head, and silent
  B-roll segments.
- Never post-add SFX or overwrite native audio on AI video model shots (Seedance, MiniMax H3,
  Gemini Omni, Veo). Always list AI-shot spans in `forbidden_windows` when running `render-fx`.

## 5. Proven 16:9 tech/business explainer audio gears (4-video empirical presets)

When scoring a 4–9 min horizontal analytical explainer ("胡泊式" / tech-business deep-dive):

- **Gear A (Hot-topic / business / earnings, 4–7 min, 2.5–3.6 s/cut):** Structure the score into
  **3–4 distinct musical acts** (tense pulse/staccato cold open -> minimal space-leaving bed for
  mechanism explanation -> rhythmic Lo-fi / electronic groove to carry dense charts -> warm steady
  close). Pair with mechanical counters, metallic flips, paper swipes, and restrained `sub_drop`
  hits on headline numbers. Master via `cue.py finish` (`-14.3 LUFS / ≤ -1.35 dBTP`).
- **Gear B (Long-form science / cognitive essay, 7–10 min, 5–6 s/cut):** Keep a **steady, warm
  electric-piano / minimal pulse** across the piece (adjusting layer density gently per section
  instead of abrupt mood shifts so 8–10 min viewers never fatigue). Pair with ultra-light paper
  slides, sticky-note pops, and soft chat/UI ticks; leave deliberate half-beat silence on skit
  punchlines. Master via `cue.py finish` or `mix-ffmpeg` (`-16.0 LUFS / ≤ -1.0 dBTP`).
- **Avoid reference-video loudness pitfalls:** Real creator uploads commonly clip `+0.9` to
  `+2.1 dBTP` on impact+voice overlaps and drift 5–8 dB across episodes. Always enforce true-peak
  limiting `≤ -1.0 dBTP` and audition directly via `read_file`.
