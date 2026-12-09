# Video Material Finder

Skill 已可通过 `$video-material-finder` 调用。给出中文或英文描述、观点、原话、参考图、口播稿或者分镜表即可。示例：“用 $video-material-finder 为这段中文口播找实拍 B-roll。允许 CC BY，希望每个必要镜头四到六秒。”

## 首次使用和缺失依赖

视觉核验由调用 Skill 的 Agent 直接读取候选帧和参考图。首次运行及遇到缺失项时，Agent 会检查依赖，提示本任务实际需要的配置，并继续执行仍可用的步骤。

| 检查项 | 缺失时的配置办法 |
|---|---|
| Python 3.10+ | 安装 Python 3.10 或以上，确保 `python` 可在当前终端执行 |
| requests | 在 Skill 目录执行 `python -m pip install -r requirements.txt` |
| FFmpeg、ffprobe | 安装 FFmpeg 并将两项命令加入 PATH。配置前可查询来源和文本线索 |
| 可选语音转写 | 需要从音轨转写且当前缺少原版字幕或文字稿时，安装 `faster-whisper`，通过 `VMF_ASR_MODEL_DIR` 或 `--asr-model` 指向本地 CTranslate2 模型。已缓存的 Whisper base 模型会自动识别 |
| 可选来源凭据与预算 | 仅提示本任务需要且实际缺失的 Provider 凭据。公开来源可直接使用，付费 Provider 根据已配置预算调用 |

## 本机运行

```powershell
python -B scripts/finder.py doctor
python -B scripts/finder.py stage --plan plan.json --out output/project
python -B scripts/finder.py publish --plan plan.json --out output/project --reviews reviews.json
python -B scripts/finder.py run --plan plan.json --out output/project --reviews reviews.json
python -B benchmarks/run.py --out output/benchmark --repeat 2 --profile balanced
```

`stage` 和 `publish` 由 Skill 调用，使用自然语言时无需手写计划和评分文件。按 [工作流](references/workflow.md) 构造 CLI 输入。`run` 集成检索和取样，接受 Agent 提供的复核文件后导出，同时会在合格结果缺失时尝试后续查询。独立 CLI 也能生成待复核的采样帧和索引。若第二轮由 Codex 编排，可用 `stage --query-offset 2` 继续 balanced 的后续查询。查看公开索引可用 `--inspect 0`。默认 4 个候选、支持 1–5 个；`--proxy` 同时导出轻量 MP4。

`economy` / `balanced` / `quality` 分别为每轮 1 / 2 / 3 种查询、每段 2 / 4 / 6 个采样窗，默认调用预算 18 / 48 / 90。长稿可按批次、提高 `--calls-limit` 或调 `--seconds-limit`。耗时上限用于检索和分析调度，已启动的解码与导出有单独超时。下载单文件限 128 MiB，保存的原片缓存在用户缓存路径，可用 `--cache` 指定项目盘。导出 H.264/AAC 剪辑片段，保留源音轨的内容；字幕有来源时才输出。本地 HTML 直接播放视频，浏览器若限制本地 VTT 可从输出目录通过本地静态服务器打开预览。

## API 和授权

缺失可选 API 凭据时自动使用可用来源并在报告中标记受阻。凭据用进程环境变量，参见 [.env.example](.env.example)；该文件用于查看变量名。Find-Scene 和 Filmot 需要显式指定 `--budget`。预算 JSON 示例 `{"filmot":{"max_usd":1.0,"max_calls":8,"usd_per_call_ceiling":0.125}}` 仅说明结构，实际单价与账户额度由配置者核对。只对来源明确许可、支持自动获取且通过复核的素材导出。影视、新闻和人物原声常有使用限制；预览会保留可访问的源链接及条件。

查看 [Provider 调研](references/providers.md)、[现场验收与限制](references/validation.md) 和 [Benchmark 标注集](benchmarks/cases.tsv)。
