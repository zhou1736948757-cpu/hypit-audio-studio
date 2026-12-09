# Provider 调研与选择

查验日期 2026-12-06。REST 是跨平台方案，代码在 Windows 实测。macOS 本次未运行。无凭据的服务核对公开文档和请求契约，私有覆盖、吞吐和真实账单保留为未测。公开视频页面、API 导出权益、最终作品使用权三者分别核实。

## 已接入

| 服务 | 接口与覆盖 | 权限、费用与本次结论 |
|---|---|---|
| Wikimedia Commons | [MediaWiki Imageinfo](https://www.mediawiki.org/wiki/API:Imageinfo) 支持搜索文件和逐项取得授权。语言和范围取决于文件标签。 | 无 key。许可逐件读取。实测有可用条目，检索和媒体 CDN 曾返回 429，保留响应。 |
| Internet Archive | [Advanced Search](https://archive.org/advancedsearch.php) 和 [Item Metadata](https://archive.org/developers/md-read.html)。多语言馆藏、上传者、历史素材和分发文件。按条目读取权利说明，限适配已声明许可的可公开直接访问文件。 | 无 key。实测公开检索连通，结果对同名及语义查询有误检。第三方上传及节目借阅受各自权限限制。 |
| NASA | [Image and Video Library API](https://api.nasa.gov/) 与 [NASA 媒体指南](https://www.nasa.gov/nasa-brand-center/images-and-media/)。英语元数据为主，覆盖航天与科学。官方资源页的明确署名及视频下载独立核对。 | 无 key。官方公开检索与 NASA 自有档案 MP4 下载已实测。NASA 库中的第三方素材保留线索。 |
| Library of Congress | [JSON/YAML API](https://www.loc.gov/apis/json-and-yaml/)，电影、表演、活动及历史资料，按条目看 Rights & Access。 | 免费。该机器测试 HTTP 403，适配器可显式选择，默认关闭。 |
| Pexels | [视频 API 文档](https://www.pexels.com/api/documentation/) 和 [Pexels License](https://www.pexels.com/license/)。标签和描述匹配，短实拍为主。 | 免费账号 key 与额度，须遵守 API 使用条款及来源署名要求。已写适配器，认证调用 BLOCKED。 |
| Pixabay | [Video API](https://pixabay.com/api/docs/) 和 [Content License](https://pixabay.com/service/license-summary/)。多语言标签的实拍库存。 | 免费 key，文档列默认每分钟请求限制、缓存及批量下载条件。已写适配器，认证调用 BLOCKED。 |
| Filmot | [OpenAPI](https://beta.filmot.com/openapi.json)，YouTube 自动和人工字幕索引，包含时间与邻近文本。语种取决于字幕轨覆盖，人物身份需独立核实。 | 直连规范文档 HTTP 200。认证 API 需 key 和显式预算。字幕命中与视频许可独立，认证调用 BLOCKED。 |
| Find-Scene | [正式文档](https://find-scene.com/docs/) 和 [OpenAPI](https://api.find-scene.com/api/openapi.json)。未知片名先查台词对应作品，后用字幕源及版本时间定位。有视觉场景索引。字幕语言以该版本与服务支持为准。 | OpenAPI HTTP 200。认证搜索和计费调用 BLOCKED。Starter credits 和导出套餐由服务列出。影视授权需另核对，默认输出索引线索。 |

## 比较过的候选

| 项目 | 所见能力、覆盖和限制 | 选择 |
|---|---|---|
| [ClipCafe](https://clip.cafe/api-docs/) | 影视台词搜索和视频片段 REST，文档要求 PRO key，套餐有不同请求额度。英文片库为主要已知样例。[自动化条款](https://clip.cafe/termsandconditions/?lang=en) 指向正式 API。 | 备用。保留授权、准确时间和跨语言覆盖为待测。 |
| [PlayPhrase](https://www.playphrase.me/fair-use-policy.html) | 英文影视短句。公开政策明确不提供公共或私有 API，内容用途有限。 | 放弃运行时自动化。 |
| [YARN](https://getyarn.io/) | 网页端影视短句及片段，当前未找到账户可用的正式自动检索接口，页面访问亦受限。 | 不接入。自动化稳定性与商业授权未证实。 |
| [Flim](https://flim.ai/) / [ShotDeck](https://shotdeck.com/) | 框图、影调与影视参考库，站内画面搜索；Flim 有视频参考，ShotDeck 也已出现片段功能。实测公开说明，未获得可稳定调用、可验证原片授权的通用 API。 | 可为创意参考，默认流程不依赖。 |
| [Clypmint](https://clypmint.com/broll) / [客户端仓库](https://github.com/Clypmint/clypmint-broll) | REST、MCP、CLI。聚合实体、官方媒体及公版来源；客户端调用服务，视觉复核和索引在服务端。披露免费月额度与超出后的搜索计费。客户端 MIT，2026-11 最后推送。 | 暂缓。缺 key，无法复现服务端命中或授权判定；不自动执行服务返回的命令。 |
| [Topic Material Collector](https://github.com/macong0420/topic-material-collector/blob/main/topic-material-collector/scripts/collect_youtube.py) | 看过源码。yt-dlp 检索、VTT 解析、关键词/章节打分，以 YouTube 为主。MIT，2026-07 最后推送。 | 借鉴字幕和章节数据边界。沿用本机 FFmpeg，平台下载逐项核对。 |
| [30bewater 的同名 Skill](https://github.com/30bewater/video-material-finder/blob/main/scripts/search_stock_video.py) | 看过 stock 搜索源码。Commons、NASA、LoC、Pexels、Pixabay 公开源聚合，另有指定视频探测。MIT，2026-07 最后推送。 | 认可其公开 API 入口。此分支独立实现，额外覆盖候选取样、验证和本地预览。 |
| [Footage Scout](https://github.com/W-jiesen/footage-scout/blob/main/scripts/footage_scout.py) | 看过搜索/下载源码。Pexels、Pixabay、Archive、Wikimedia，FFmpeg 缩略图。MIT，2026-09 最后推送。 | 沿用成熟 API 和 FFmpeg 方案。原声和精确台词需另一路。 |
| [Find Movie Clips](https://clawhub.ai/vargai/skills/find-movie-clips) | 公开 Skill 条目提供影视找片入口，商业授权、稳定 API、完整时间定位能力未实证。 | 不作为直链导出通道。 |
| [Podscan](https://help.podscan.fm/en/article/using-timestamped-transcripts-in-podscan-ws0vdj/) / [Tapesearch](https://www.tapesearch.com/api/access) | 带时间码的播客转录，账号认证、额度/套餐。节目和语言覆盖随索引。转录可能对应音频节目。 | 可作跨媒体定位线索。缺账号配置、费用授权和实测。 |
| [Coverr](https://coverr.co/developers/) | 库存 API，视频标注、许可和站内素材。需 API 配置；[新版许可](https://coverr.co/license/) 与旧文档的使用措辞不同，需按实际获批套餐核对。 | 候补。图片或镜头分辨率不能替代授权信息。 |
| [GDELT TV Explorer](https://api.gdeltproject.org/api/v2/summary/summary?DATASET=IATV&ENDDATETIME=&STARTDATETIME=&TYPE=SUMMARY) | 基于 Internet Archive TV News Archive 字幕的电视新闻搜索，覆盖随频道/地区/时间。 | 新闻调查可用作线索。自动下载和使用权未建立。 |
| [VideoDB Skills](https://github.com/video-db/skills/tree/main/python/reference) / [TwelveLabs](https://docs.twelvelabs.io/docs/guides/search) | 看过 VideoDB SDK 搜索参考，MIT 仓库 2026-12 有推送。服务端索引用户提供的视频，支持按时间定位。TwelveLabs 支持视频集合及图文查询，[按任务计费](https://www.twelvelabs.io/pricing-calculator)。 | 不用它们代替互联网搜集；现阶段未配置账号、索引额度或素材上传授权。 |
| [CLIP](https://github.com/openai/CLIP) / [SigLIP 2](https://huggingface.co/blog/siglip2) | CLIP/多语 SigLIP 2 可做图文嵌入，支持帧级检索。动作顺序、情绪和说话身份要补证。 | 当前工作流由调用 Skill 的视觉 Agent 直接看片。 |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) / [FFmpeg](https://ffmpeg.org/) | 本机两者均可用，支持 Windows/macOS。yt-dlp 平台支持变化且需遵守平台权限，FFmpeg 用于实际解码、取样与导出。 | 复用 FFmpeg；默认用官方可许可 HTTP 文件。 |
| [Faster-Whisper](https://github.com/SYSTRAN/faster-whisper) / [WhisperX](https://github.com/m-bain/whisperX) / [PySceneDetect](https://github.com/Breakthrough/PySceneDetect) | 前者在本机已有包和模型，可本地转写及词边界。WhisperX 可按语言/模型做对齐和说话者分离，分离未提供身份；PySceneDetect 是镜头切分。 | 集成 Faster-Whisper，已有 FFmpeg 做采样。其余作为片段定位扩展。 |

核对过 Skills.sh 的 VideoDB 路由和 ClawHub 条目；GitHub 结合元数据和代码。Hugging Face 作为视觉模型能力参考。Reddit 的库存 API 实用反馈和影视引语讨论仅作为检索方向，无法复现的第三方经验未记入命中率。公开 30 项的实测结果见 [验证记录](validation.md)。
