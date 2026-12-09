# 工作流和数据契约

## 规划

以下 JSON 可直接保存后传入 `--plan`。中文输入由 Agent 转为检索计划。直接调用 Python CLI 时输入是结构化 JSON。

```json
{
  "mode": "D",
  "profile": "balanced",
  "segments": [{
    "id": "segment_001",
    "kind": "emotion",
    "brief": "人群中一人停下，画面表达疏离",
    "script": "每个人都在线，孤独却没有减少。",
    "queries": ["person standing still in moving crowd", "isolated commuter crowd motion blur", "人潮中独自伫立"],
    "hard": ["一个静止主体与正在移动的人群同框"],
    "preferences": ["冷色调", "画面容许配上口播"],
    "seconds": 5,
    "strict_seconds": true,
    "min_height": 720,
    "buffer_seconds": 0.5
  }]
}
```

`kind` 为 speaker、quote、visual、emotion、event、stock。可以用 `quote` 指定精确台词，用 `language` 指定素材原语，用 `reference_image` 指向本地图片。跨类型约束写入 `hard`。作品、事件、真人正面出现、无水印、确切原声都需要证据。画面偏好与授权分别评价。脚本中无需画面的句子保留在用户文案里。

发现原始文件页后，在片段的 `commons_files` 放入对应 Commons HTTPS 文件页。它会重新核对项目级授权。第三方线索用 `discoveries` 数组，每项含已访问的 `url`、`title` 及可选 `kind,date,creator,description,snippet,start,end,evidence_url,restriction`。只填有证据的文本和时间。对影视/公开人物，优先找发行/首发、官方活动或全集，字幕索引仅供定位。合法访问可以说明官方播放、发行版本或权利人授权路径。

NASA 官方可下载档案放在 `nasa_resources`。每项含 NASA Science 资源页或 Goddard 档案页 `url`，核对该视频素材由 NASA 发布并署名后填 `credit_confirmed:"NASA"`。可选 `media_url` 必须是该页面实际发布的 NASA 域名 MP4。可保存 `date,description,start,end`。NASA 搜索 API 里的标题与机构字段仅作线索。

如用户直接提供有权使用的本地媒体，`local_sources` 每项含 `file`、用户给出的 `permission`、可选 `start,end,kind,title,url,creator,date,credit`。素材与选定时间应对应同一版本。时间全部用来源视频相对起点的秒数，区分字幕时间、原始节目计时钟和时间线导出入点。

## 检索与复核

普通来源适配器返回包含来源、检索查询、授权、合法获取路径和字幕线索的候选。搜索标题和描述用于低成本初排。结果中 `RESTRICTED` 表示授权或合法下载路径不足，`UNVERIFIED` 表示有候选而缺内容核验。合法源按字节 SHA-256 去重，重编码及二次剪辑仍要用原来源和画面相似性判断。

`stage` 输出 `review_index.json`。由当前具备视觉能力的 Agent 使用图像读取工具打开本地帧文件，结合参考图和各帧时间进行核验。其中有源视频位置、时间范围、样本帧路径、音频探测结果和配置后生成的 ASR。按实际需要检查更多时间点；候选过长或动作跨窗时，可在找到实际区间后更新本地素材时间，并用新输出目录重取样。连续画面要求不能仅靠一帧；需要时用 FFmpeg 以 2–4 fps 检查并用来源帧/更密取样定位。每个样本只有在相应区间获得的证据才可用于打分。人物原声核对原始采访、上下文和音轨/同步字幕。ASR 默认只作定位，语音转写不能用于确认讲话者。碰到缺关键证据的高价值线索，保留其候选状态。

Agent 可写入补充复核文件后调用 `publish --reviews`。键为 `segment_id/candidate_id/window_index`。例：

```json
{
  "segment_001/<candidate-id>/0": {
    "method": "codex:sampled-frames",
    "visual_reviewed": true,
    "hard": ["pass"],
    "description": "三个时间点上同一名男子保持原位，背景行人位置变化。",
    "mood_evidence": "主体与通行人流形成反差，呈现疏离的叙事氛围。",
    "reason": "人物位置稳定、留有旁白空间。",
    "scores": {"semantic": 91, "visual": 90, "mood": 82, "editing": 80}
  }
}
```

可选 `window` 为样本区间内更精确的起止秒数。speaker、quote、event 用 `source_verified:true` 和 `source_evidence` 记录独立来源证据。speaker、quote 或带精确台词的任务用 `speech_verified:true`、`spoken_text`、`role`、`context` 记录实际措辞、人物或角色、上下文。确认音轨中的说话起止后可写 `spoken_window`，位于所选 `window` 内，用于导出已核验台词字幕。无法得分的维度省略，必要维度缺失会留在候选线索中。预算外的 Agent 搜索与模型耗时/费用由宿主计量，Python 仅核算自身调用。

## 复用与扩展

在 `scripts/providers.py` 注册新适配器、检索类别和权限类型。适配器通过 `Runtime.json` 做请求、缓存、日志和预算计数。候选构造只填来源确实返回的字段。直链须经对应域名、归属和项目授权检查。缓存目录 `http`、`objects`、`frames` 和 `asr` 允许复用，原始媒体和索引都可能含项目内容，按用户素材管理。

同一输出目录由一个进程操作。不同项目使用不同 `--out`。复核发布要用与取样一致的需求及原缓存文件。修改必要条件、参考图片或目标时长后，重新取样并审查。预算按单次运行、按 Provider 设置，合计上限为各 `max_usd` 之和，单次价格和实际账单需以服务端为准。
