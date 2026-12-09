# Third-Party Notices & Attributions

This plugin bundles upstream skills, scripts, and integration adapters from the following projects. All upstream copyright notices and license terms remain intact.

## 1. Hypit (`skills/hypit/`)
- **Upstream project:** `@hypit/hypit` (`https://github.com/hypit-ai/hypit`, `https://hypit.ai`)
- **Copyright:** © 2026 Hypit.AI
- **License:** Hypit Open Source License (Modified Apache License 2.0) — full license text included in [`LICENSES/LICENSE-HYPIT.txt`](LICENSES/LICENSE-HYPIT.txt).
- **Local customizations:** Extended with full-stack 48 kHz audio integration (`references/production/reelcue-scoring.md`), updated audio/B-roll cross-references (`sound-mix.md`, `audio-clips.md`, `production/index.md`, `b-roll.md`, `playbooks/index.md`), and the 16:9 deep-dive explainer playbook (`references/playbooks/formats/tech-business-explainer.md`).

## 2. ReelCue (`skills/reelcue/`)
- **Upstream project:** ReelCue (`https://github.com/bmz404/ReelCue`)
- **Copyright:** © 2026 ReelCue contributors
- **License:** MIT License — full license text included in [`skills/reelcue/LICENSE`](skills/reelcue/LICENSE).
- **Local customizations:** Added unified 48 kHz bridge CLI (`scripts/hypit_bridge.py`), Hypit handoff guide (`references/hypit-handoff.md`), native multimodal audio review policy, and `forbidden_windows` AI-shot audio guardrails.

## 3. Sound-Skills (`skills/sfx-sources/`, `skills/procedural-audio/`, `skills/audio-mixing/`)
- **Upstream origin:** Community audio agent skills (`sfx-sources`, `procedural-audio`, `audio-mixing`) for searching public SFX catalogs, offline Python/VST3 procedural audio synthesis (`audio_kit.py` / `audio_backend.py`), and restrained FFmpeg vocal cleanup + two-pass LUFS mastering.
- **Usage notes:** All searched audio clips and external assets downloaded at runtime retain their respective platform/creator licenses (e.g., Pixabay Content License, Freesound CC0/CC-BY, Mixkit License, Kenney CC0). Optional Surge XT, sfizz, VSCO 2 CE, and VCSL sample libraries are documented in `skills/procedural-audio/references/setup.md` and remain subject to their upstream licenses.

## 4. Video Material Finder (`skills/video-material-finder/`)
- **Purpose:** Cross-provider retrieval, visual frame verification, license checking, and local clip export for real-world B-roll, interviews, and archival footage.
- **Usage notes:** Exported video clips, transcripts, and thumbnails remain subject to the original source provider's license (Wikimedia Commons, Internet Archive, NASA, Pexels, Pixabay, etc.).

## 5. Runtime Dependencies (Installed Externally)
- `@hypit/hypit` (npm CLI, Hypit Modified Apache 2.0)
- `FFmpeg` / `ffprobe` (LGPL/GPL depending on system build)
- Python packages declared in `skills/reelcue/requirements.txt`, `skills/procedural-audio/requirements.txt`, and `skills/video-material-finder/requirements.txt` (`numpy`, `soundfile`, `scipy`, `librosa`, `requests`, etc.) under their respective open-source licenses.
