# Tech & Business Deep-Dive Explainer (16:9 Presenter + Modular MG)

Read this when directing a **4–9 minute horizontal (16:9) analytical tech, AI, finance or business
explainer** anchored by a calm, authoritative talking-head presenter paired with modular motion
graphics, evidence highlights, comparison cards, and chaptered background music ("胡泊式" /
deconstructive explainer style).

This playbook captures transferable directing mechanics distilled from empirical multi-video study
(hot-topic/earnings deconstructions and long-form cognitive/science explainers). Transfer the
structure, visual systems and audio pacing—never copy source-video claims, wording or personal
brands.

## Choose one of two production gears

Pick the gear from the topic's cognitive load and target runtime before designing shots or music:

| Dimension | Gear A: Hot-Topic / Business & Earnings Deconstruction | Gear B: Long-Form Science / Cognitive Deep-Dive |
|---|---|---|
| **Target duration** | `4–7 min` | `7–10 min` |
| **Hard-cut pace** | `2.5–3.6 s/cut` average during dense proof | `5.0–6.5 s/cut` average (avoid cut fatigue; rely on gentle in-scene progressive reveals) |
| **Cold open** | `8–22 s` full-MG/B-roll visual hook before presenter first appears | `3–6 s` minimal hook -> presenter enters immediately to state the counter-intuitive thesis |
| **Palette & luma** | Moody dark studio presenter (`luma ~68–79`) + dark/warm-gray parchment MG | Same dark studio presenter + **bright paper-white / light-gray minimalist diagrams** (`luma ~100+`) |
| **Music arc** | **3–4 distinct acts** (tense pulse/staccato open -> restrained minimal bed -> rhythmic Lo-fi/electronic groove for dense data -> warm calm close) | **Steady warm electric-piano / minimal pulse** throughout, varying drum/layer density subtly without jarring mood jumps |
| **SFX palette** | Mechanical number counters, crisp card flips, news-scan paper whooshes, restrained low-end sub-drops on mega-numbers | Ultra-light paper slides, sticky-note pops, soft UI/chat ticks; minimal heavy impacts |

## Narrative & rhetorical spine

1. **Counter-intuitive hook first, emotion last:** Open with a sharp contradiction or jarring data
   contrast (not sensational screaming). State what conventional headlines miss.
2. **Onion-peel or 3-question decomposition:** Organize the middle into 3–4 crisp progressive
   questions (e.g., *what actually happened -> what the raw numbers hide -> structural incentive /
   mechanism -> who wins or loses*).
3. **Earn trust with explicit boundaries:** When citing studies, forecasts or financial reports,
   devote a brief beat to stating what the evidence *does not* prove before delivering your thesis.
4. **Deliver one portable mental model:** Distill the argument into a compact takeaway (a 2-axis
   contrast, a 3-number checklist, or a 4-step operating habit).
5. **Translate to viewer personas:** Close the analytical arc by mapping concrete actions to 2–3
   specific audience roles (e.g., job seekers, practitioners/buyers, everyday users).
6. **Calm pure-presenter landing + callback + open debate question:** Hold an uninterrupted
   `15–30 s` pure-presenter shot on the core conclusion, visually echo the opening hook as a
   callback, and end with a genuinely debatable two-sided question for comments.

## 8 reusable modular visual components

Build these as clean, reusable Hypit HTML/SVG/Canvas components driven by `NarrativeAlignment`
word/Selection anchors rather than one-off keyframed animations:

1. **`SideCompare` (In-frame dual comparison cards):** Presenter stays centered; left and right
   cards pop in on paired speech anchors (e.g., *Accounting Loss vs Capex*, *Done vs Learned*,
   *Completion Ability vs Understanding*, *Raise vs Devaluation*).
2. **`DocHighlight` (Tilted shallow-DOF evidence highlight):** Scanned report, filing, paper or
   news clipping with subtle 3D camera push and timed yellow/inverted highlighter wipe over the
   exact quoted clause.
3. **`ChatScene` (Minimalist chat-thread skit):** Compress dry corporate history or workplace
   interviews into 3–5 punchy chat bubbles with avatar icons and a timed beat of silence on the
   punchline (reuses the same message-arrival pattern as `<chat:Scene>`).
4. **`ChapterDeck` (Persistent spatial navigation anchor):** 2–3 glowing pedestal cards or metallic
   flip-tiles introduced in the opening and revisited between acts so 6+ minute pieces never feel
   lost.
5. **`DataCanvas` (Paper-textured charts & icon matrices):** Parallax bar charts, ring-to-mechanism
   sliding diagrams, dark tables with row-by-row highlighter bands, and crisp unit-icon matrices
   (e.g., 50-person experiment control vs treatment grids).
6. **`AudienceSplit` (Numbered full-bleed persona dividers):** Subtle B-roll background with bold
   oversized index + role title (`1 Job Seekers`, `2 Practitioners`, `3 Observers`) to reset
   attention before actionable takeaways.
7. **`RadialHub` (Central badge with orbiting/fading nodes):** One center circle connected by arcs
   or orbits to 3–4 concepts—ideal for showing tradeoffs, skill atrophy (orbiting nodes blurring
   out), or 4-step workflows.
8. **`CallbackOverlay` (Closing visual echo):** Reuse 1–3 visual thumbnails or the opening B-roll
   as floating summary cards beside a golden bullet list to close the loop visually.

## Breathing rule: alternate MG density with pure A-roll

Never carpet-bomb every sentence with motion graphics. Alternate rapid `2.5–3.5 s` visual proof
passages with deliberate `15–26 s` uninterrupted presenter shots whenever delivering the thesis
pivot or closing verdict. When sourcing real-world B-roll, archival news clips, or interview
soundbites (e.g., keynote footage, city/workplace atmosphere, historical clips), invoke the local
`video-material-finder` skill (`skills/video-material-finder/SKILL.md` in this plugin) to locate,
frame-verify, and export licensed local MP4 clips ready for `<asset:Video>`.

## Paired audio, music & mastering recipe (ReelCue + Sound-Skills)

Follow [Full-stack audio](../../production/reelcue-scoring.md) and the native AI-video audio guardrail
(never post-add SFX onto AI-generated video shots; pass their spans in `forbidden_windows`):

1. **Vocal preparation (`audio-mixing`):** Run `hypit_bridge.py prepare --clean-voice` (80 Hz
   high-pass + gentle 2:1 compression) to achieve a clean, intimate broadcast vocal with steady
   loudness range (`LRA ~2.5–3.5 LU`) while preserving natural breaths and consonants.
2. **Chaptered instrumental score (`reelcue`):** Score per act matching Gear A (3–4 acts) or Gear B
   (steady warm minimal bed). Feed Hypit's exact `transcript.json` speech intervals into `mix.json`
   so music ducks cleanly under speech without Demucs artifacts.
3. **Functional, restrained SFX (`sfx-sources` + `procedural-audio`):** Use only event-driven
   functional sounds (counters, paper swipes, light UI/chat ticks, `noise_sweep` camera whooshes,
   `sub_drop` on major numbers) placed via `hypit_bridge.py render-fx` with `align="peak"` and
   `probe-sfx` tail checks so tails never mask the next spoken phrase. Always pass any native-audio
   AI video shot ranges in `forbidden_windows`.
4. **Loudness & true-peak discipline (avoiding reference-video pitfalls):** Real-world creator
   uploads frequently drift 5–8 dB across episodes and clip up to `+2.1 dBTP` on impact + voice
   overlaps. Enforce consistent mastering at **`-14.3 LUFS / ≤ -1.35 dBTP`** (`cue.py finish` for
   Gear A) or **`-16.0 LUFS / ≤ -1.0 dBTP`** (`mix-ffmpeg` for Gear B / light-BGM runs).
5. **Direct multimodal auditioning:** When running in an audio-capable agent, open and listen to
   candidate SFX, score sketches, and final `full.mp4` via `read_file` to verify timbre warmth,
   speech clarity, and non-fatiguing transitions alongside quantitative meters.
