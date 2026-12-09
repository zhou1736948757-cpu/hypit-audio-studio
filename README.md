# Hypit Audio Studio (`hypit-audio-studio`)

一套面向 **Antigravity**（同时兼容 Claude Code / Codex）的组合插件：在完整保留 **Hypit** 导演与工程能力的基础上，融合 **48 kHz 全栈音频流水线（ReelCue + Sound-Skills）** 与 **真实实拍素材检索（Video Material Finder）**，覆盖从分镜脚本、模块化 MG、16:9 深度解说排版，到人声清理、拟音检索/合成、原声级配乐及广播级响度母带交付的全流程。

An Antigravity plugin bundling **Hypit** video direction & authoring with a unified **48 kHz audio stack (`ReelCue` + `sfx-sources` + `procedural-audio` + `audio-mixing`)** and **`video-material-finder`** for verified real-world B-roll and archival footage sourcing.

---

## 包含的 6 个技能 / Bundled Skills

| Skill | Role / 核心定位 | Location |
|---|---|---|
| `hypit` | 视频导演、SVML/SVS/SVRun 工程编写与 16:9 深度解说剧本体系（含 `tech-business-explainer.md`） | `skills/hypit/` |
| `reelcue` | 参考曲风分析、SampleRadar/Freesound 配乐编排、人声闪避与 `-14 LUFS` 交付；内置统一音频桥接器 `scripts/hypit_bridge.py` | `skills/reelcue/` |
| `sfx-sources` | Pixabay / Freesound / Mixkit / Kenney 真实短音效检索与授权筛选（`scripts/sfx.py`） | `skills/sfx-sources/` |
| `procedural-audio` | 纯 Python 离线程序化合成（`noise_sweep`、`sub_drop`、`reverse` 与 K 加权逐拍校验；可选 Surge XT / sfizz） | `skills/procedural-audio/` |
| `audio-mixing` | 克制型人声清理（80 Hz 高通 + 2:1 压缩）与 FFmpeg 两遍线性 `loudnorm` 母带规范（`-16 LUFS`） | `skills/audio-mixing/` |
| `video-material-finder` | 跨平台实拍 B-roll / 人物原声 / 档案片段检索、采样帧核验、授权校验与剪辑导出（`scripts/finder.py`） | `skills/video-material-finder/` |

---

## 三条核心音频管线 / 3 Unified Audio Pipelines

核心入口脚本 [`skills/reelcue/scripts/hypit_bridge.py`](skills/reelcue/scripts/hypit_bridge.py) 通过相对路径自动发现同级的 `sfx-sources` 与 `procedural-audio`：

1. **Path A｜完整原创配乐 + 拟音 + 闪避混音（`-14 LUFS`）**：
   `hypit_bridge.py prepare` → `sfx.py` / `sfx-search` / `probe-sfx` → `render-fx` → `cue.py` 编曲 → `cue.py finish`（适合 MG 解说片、宣传片、双挡位 16:9 深度商业/科技拆解）。
2. **Path B｜轻量化口播 / MG 拟音与人声母带（`-16 LUFS`）**：
   `hypit_bridge.py render-fx` → `hypit_bridge.py mix-ffmpeg --clean-voice --lufs -16 --tp -1.0`（适合不需重新编曲、仅需人声清理 + 节奏音效 + 可选 BGM 闪避的口播）。
3. **Path C｜Hypit Studio 可编辑工程往返（SVML Round-Trip）**：
   `hypit_bridge.py export-ducked` 将已完成闪避的 `music_ducked.wav` / `fx.wav` 及 SVML 片段导回 Hypit Studio。

### 原生多模态听审与 AI 镜头保护 / Guardrails
- **原生耳朵听审优先**：在支持音频/视频原生读取的 Agent（如 Antigravity / Gemini）中，直接打开试听候选音效、人声前后对比与成片 `full.mp4`，将脚本指标（`probe-sfx`、chroma 匹配、LUFS/dBTP）作为数学护栏而非替代耳朵。
- **AI 原生视频窗口禁贴片护栏**：对于 Seedance / MiniMax H3 / Gemini Omni / Veo 等本身包含原生环境音的 AI 视频镜头，严禁后期叠加拟音/配乐；调用 `render-fx` 时将对应时间段填入 `forbidden_windows`，脚本会在代码层拒绝重叠。

---

## 环境依赖 / Prerequisites

插件包仅包含 Skill 指令与轻量 Python 编排脚本，以下运行时按需在本机准备：

- **Hypit CLI**（需要渲染 Hypit 工程时）：`npm install -g @hypit/hypit`（Node >= 22.15）
- **Python 3.10+** 与 **FFmpeg / ffprobe**（加入系统 `PATH`）
- **Python 依赖**（按需安装）：
  ```bash
  pip install -r skills/reelcue/requirements.txt
  pip install -r skills/procedural-audio/requirements.txt
  pip install -r skills/video-material-finder/requirements.txt
  ```
- **可选 API 环境变量**：`video-material-finder` 公开渠道（Wikimedia / Internet Archive / NASA）免密即可用，如需 Pexels / Pixabay / Filmot / Find-Scene 等可参考 [`skills/video-material-finder/.env.example`](skills/video-material-finder/.env.example) 在进程环境变量中配置，**切勿提交真实 `.env` 文件**。

---

## 安装方式 / Installation

### Antigravity（推荐）
将本仓库克隆（或复制）到全局插件目录：

**Windows (PowerShell):**
```powershell
git clone https://github.com/zhou1736948757-cpu/hypit-audio-studio.git "$env:USERPROFILE\.gemini\config\plugins\hypit-audio-studio"
```

**macOS / Linux:**
```bash
git clone https://github.com/zhou1736948757-cpu/hypit-audio-studio.git ~/.gemini/config/plugins/hypit-audio-studio
```

> 若之前独立安装过上述同名散装 Skill，建议移除重复目录以免冲突；若与 Claude Code / Codex 共用，可将 `~/.claude/skills/<skill>` 指向本插件的 `skills/<skill>`。

---

## 开源协议与致谢 / License & Attributions

本仓库包含多方开源成果，各组件分别遵循其原始许可条款（详见 [`LICENSE`](LICENSE) 与 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)）：

- `skills/hypit/`：遵循 **Hypit Open Source License（Modified Apache License 2.0）**（见 [`LICENSES/LICENSE-HYPIT.txt`](LICENSES/LICENSE-HYPIT.txt)，© 2026 Hypit.AI，**允许开源修改与非营利分享，禁止未授权的商业转售或多租户 SaaS 托管，并须保留 Hypit 版权与标识**）。
- `skills/reelcue/`：遵循 **MIT License**（见 [`skills/reelcue/LICENSE`](skills/reelcue/LICENSE)）。
- 仓库插件包装、整合文档与 `hypit_bridge.py`：遵循 **MIT License**。
