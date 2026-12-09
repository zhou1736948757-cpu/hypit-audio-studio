# 现场验收与限制

2026-12-06，Windows / Python 3.10。所在机器有 FFmpeg、ffprobe、Faster-Whisper 与本地 base 模型。没有配置库存 API、影视索引、YouTube 字幕索引的凭据或付费额度。API 支出为 0。

## 真实搜索基准

[30 项用例](../benchmarks/cases.tsv) 分六类。重复两轮，每轮用独立缓存，balanced 模式给每项至多两条搜索表达，由公开接口实际返回。详细结果为 `J:/CodexData/outputs/video-material-finder/benchmark-final/summary.json`，同目录 `pass-1` 和 `pass-2` 保留候选、请求结果和耗时。

| Provider | 路由次数 | 至少一条查询成功 | 返回至少一个候选 | 平均搜索秒数 |
|---|---:|---:|---:|---:|
| Wikimedia Commons | 60 | 51 | 20 | 3.489 |
| Internet Archive | 60 | 59 | 45 | 5.209 |
| NASA 检索 API | 40 | 39 | 4 | 3.328 |

60 次任务中 46 次有返回线索，平均每项 11.066 秒。两轮非空 Top 5 的平均候选 ID 交并比为 0.856。这些指标反映候选量、接口和稳定性。严格相关性 Top 3/Top 5、台词准确率、时间轴平均误差、情绪质量、素材可获取率、全量端到端完成率需要逐案核验，基准脚本将其记为 UNTESTED。

抽查表明公开档案擅长已知事件。首轮 V01 的首项命中 Apollo 15 对应 Commons 文件，E01/E02 的 Top 3 含档案中直接对应的发射条目。S05 也出现与目标无关的演讲。Q01/Q03/Q04/Q05 的 Top 3 没有对应原电影原句的证据，Q02 无候选。M01 无候选，M05 的 Top 3 没有观察到所需动作的证据。相关来源和措辞判定保留独立于 Metadata 命中。电影的金标准为 AFI 作品/人物目录，不能代替版本相对时间。 [AFI 电影引语目录](https://www.afi.com/afis-100-years-100-movie-quotes/)

Pexels 和 Pixabay 各 22 次路由 BLOCKED。Filmot 和 Find-Scene 各 30 次路由 BLOCKED。请求在发起前因缺失凭据拦截。LoC 单独探测 HTTP 403，未加入默认基准。Commons CDN 曾 429 或超时，独立验证的 NASA 请求也遇到超时。没有把这些请求或标题相似度当作内容核验通过。

## 实物验收

- NASA Goddard 发布的 Apollo 15 铁锤与羽毛原档案，直接下载返回 HTTP 200。Codex 核对原始项目页、时序样本与 5 fps 窗口。导出来源 `00:01:00.000–00:01:05.000`，FFprobe 给出 5.005005 秒、768×576、H.264 和 AAC。原片中有宇航员的伸手、松手动作；画质不足以独立量测两件物体的落地时差。导出含缩略图和代理文件。 [NASA 原档案](https://nssdc.gsfc.nasa.gov/planetary/lunar/apollo_15_feather_drop.html)
- 原声模式用同一 NASA 源片，任务原始转录将短句归给 David Scott。本地 Faster-Whisper 对原片给出约 61.14–62.30 秒的词级时间。输出 5 秒音视频和相对剪辑起点的 VTT。首次 VAD 忽略窄带录音，禁用 VAD 的有界回退得到目标语句。 [NASA 任务转录](https://www.nasa.gov/wp-content/uploads/2026/01/as15-pao.pdf?emrc=c96fbc#page=857)
- 独立复测找到对应 Commons 项，网络访问原媒体遇限，复用本次真实下载的 NASA 源片后在隔离输出目录成功裁剪。更改必要条件后，原复核记录被拒绝。独立复测输出位于 `J:/CodexData/outputs/video-material-finder/independent-validation/cached`。
- Mode C 用两段中文口播计划联合导出上述画面与原声。FFprobe 验证两个成品各约五秒且都有图像和音轨，并校验 HTML 引用的片段、缩略图和 VTT 真实存在。项目在 `J:/CodexData/outputs/video-material-finder/batch-demo`。
- 七项单元测试和 Skill 结构校验通过。单元测试覆盖付费预算拦截、原片权限检查、OGV 文件类型、时间范围、台词防误匹配和字幕相对时间。

## 当前覆盖

中英文自然语言、查询扩写和联网补搜由执行 Skill 的 Agent 处理。Python 单独运行接受结构化计划。宿主视觉 Agent 直接根据采样帧审查，证据不足时保留线索状态。基于稀疏帧的局部搜索会错过长视频的瞬时动作；短视频已实测，长视频场景边界和带水印版本未达成全面验证。视觉参考、情绪、影视库和订阅渠道的跨样本实测仍有缺口。两段口播的批处理已实测。长稿、多素材来源和连续画面条件的批量质量尚待验证。
