# ReelCue

[English](README.md)

给一条喜欢的参考片，再给一条自己的视频。ReelCue 指导 AI 按参考片的音乐风格重新作曲，跟随你的画面安排段落，给关键动作配音效，保留对白。没有参考片也可以直接从画面开始。

第一版只有一个入口，无需挑选风格包。默认保留视频剪辑、时长和帧率。音乐可结合真人演奏采样与本地合成，无需音乐生成服务账号。

## 安装

解压后，把整个 `reelcue` 文件夹放到项目根目录，用 AI 助手打开这个项目。已有同名目录时先备份。助手需要能读取项目文件、查看视频画面、编写并运行 Python 和调用 FFmpeg。

无论用 Antigravity、Codex、Claude Code 还是其他助手，具备上述能力就可以按下面的方式尝试。直接指定文件路径，无需注册快捷命令。各平台的自动识别和快捷命令可能不同，尚未逐一验证。

准备 Python 3.10+ 与 [FFmpeg](https://ffmpeg.org/download.html)。在已激活的 Python 虚拟环境中进入 `reelcue` 目录，执行下列命令。让助手使用同一环境。

```sh
python -m pip install -r requirements.txt
ffmpeg -version
ffprobe -version
python scripts/cue.py --help
```

变速或移调真人乐句需要 FFmpeg 带有 `rubberband` 滤镜，可用 `ffmpeg -filters` 查看。可选 [Demucs](https://github.com/facebookresearch/demucs) 分离旧音乐和人声，[faster-whisper](https://github.com/SYSTRAN/faster-whisper) 定位对白。自备干声可省去分离。可选模型需另行安装，首次使用可能下载权重。

## 第一次使用

在项目里开启新对话，复制这句话。

> 请读取项目里的 `reelcue/SKILL.md`，用 ReelCue 帮我给视频配乐。

如果助手已经加载 ReelCue，可以直接说“用 ReelCue 帮我给视频配乐”。ReelCue 会提示你发素材。附上两条视频时可以补充下面这句话。

> 第一条是音乐风格参考，第二条是我的视频。请按第一条的风格，为第二条写原创配乐，配上音效，保留对白。

没有参考片时，发自己的视频并告诉助手想要的感觉。参考链接受限时提供有权使用的本地文件。为原片重配时，请明确说“用这条片子作参考，也给它重新配乐”。

## 会得到什么

| 文件 | 内容 |
|---|---|
| `full.mp4`、`full.wav` | 完整混音，含配乐、音效和需要保留的原声 |
| `music.mp4`、`music.wav` | 纯配乐，可单听或放回剪辑软件 |
| 项目工作文件 | 编曲计划、事件时间表、作曲脚本、分轨、素材来源及检测结果 |

改稿时保留项目目录，可以直接说“只换中段主奏，保留鼓、贝斯和音效”。最终封装前后仍需检查其他段落有无变化。

## 它怎样工作

1. 分析参考音乐的律动、配器和情绪走向，分别测量目标视频的切点、动作和对白。
2. 列出值得换段或配音效的时刻。由助手写本次的编曲脚本，试听主奏或节奏组小样。
3. 核对采样的使用权、音高与和声，分轨制作，混音并合回视频。
4. 检查编码后的响度、峰值和时长，回看关键动作，整片听审。

[制作判断](references/production.md)解释选材和返工方法。[工具说明](references/tools.md)提供命令、分轨格式和本地历史记录的用法。单独运行 Python 工具不会自动写出一首曲子。

## 方法来源与致谢

下表按研发记录区分明确采用的方法、案例中引用的方法和仅存有研究资料的来源。它们无需另行安装，安装包不附带这些项目的手册。

| 来源 | 与 ReelCue 的关系 |
|---|---|
| [jtydhr88/music-composition-skills](https://github.com/jtydhr88/music-composition-skills) | 通用制作规则引用 mc-melody，指导动机、乐句、停顿与跳进。 |
| [SJY051/music-composition](https://github.com/SJY051/music-composition) | 通用规则与案例引用，涉及旋律记忆点、配器层次和商业短片配乐。 |
| [abektes/a22-soundtrack](https://github.com/abektes/a22-soundtrack) | 案例引用 cue sheet 方法，按时间列出画面事件和声音提示。 |
| [iart-ai/javascript-animation-skills](https://github.com/iart-ai/javascript-animation-skills) | 案例引用动画与声音同步的方法。 |
| [owoevan-dev/music-skill](https://github.com/owoevan-dev/music-skill) | 研究资料涉及场景配乐、音色、音源库和素材权利。 |
| [wonsukchoi/domain-experts](https://github.com/wonsukchoi/domain-experts) | 研究过 music-director-composer 的工作手册和常见问题。 |
| [bitwize-music-studio/claude-ai-music-skills](https://github.com/bitwize-music-studio/claude-ai-music-skills) | 混音、母带、响度测量和交付检查资料。 |
| [calesthio/generative-media-skills](https://github.com/calesthio/generative-media-skills) | 混音与母带评估资料。 |
| [stevederico/music-maker](https://github.com/stevederico/music-maker) | 早期路线调研，第一版未接入外部音乐生成服务。 |

后五项的具体采用程度无法逐条确认。研发还分析过 FME-24 的影视情绪与音乐特征数据，未随包分发数据集。

## 音乐、采样与音源库

本包提供素材索引和取用工具，不附带成品歌曲、录音、模型权重或宣传视频。以下列出案例使用及制作流程支持的来源。**免费、免版税和开源各有不同含义。**

| 来源 | 用途与许可注意事项 |
|---|---|
| [MusicRadar / SampleRadar](https://www.musicradar.com/news/tech/free-music-samples-royalty-free-loops-hits-and-multis-to-download-sampleradar) | 案例用了 Nu Disco 和 Funk 吉他乐句、Dusty Funk 和 Afrobeat 乐队分轨。按供应方免版税条款使用，不单独再分发原始采样。 |
| [VSCO 2 Community Edition](https://github.com/sgossner/VSCO-2-CE) | 铜管短奏等管弦乐采样。 |
| [VCSL](https://github.com/sgossner/VCSL) | 箱鼓、军鼓、鼓边等单次打击乐采样。 |
| [Osiris Piano](https://github.com/sfzinstruments/Osiris_Piano) | 钢琴采样。 |
| [SneakyBass](https://github.com/sfzinstruments/karoryfer.sneakybass)、[Bigcat Cello](https://github.com/sfzinstruments/karoryfer-bigcat.cello)、[ShinyGuitar](https://github.com/sfzinstruments/karoryfer.shinyguitar) | 贝斯、大提琴与吉他采样。 |
| [oramics/sampled](https://github.com/oramics/sampled) | 案例使用房间、板式混响的脉冲响应。不同文件条款不同，尤其要核对板式响应的署名要求。 |
| [Freesound](https://freesound.org/) | 提供 CC0 检索与预览工具，尚未确认七个案例是否用过。逐项核对作品页与作者。 |

研发记录中，VSCO、VCSL、Osiris 和三套 Karoryfer 仓库标记为 CC0。使用前仍需核对所选版本和具体文件。Incompetech 和 Looperman 仅有调研记录，未确认使用其曲目。使用现成真人乐句时，在交付记录中说明来源与改编范围，不将乐句本身宣称为新写的旋律。

## 隐私与限制

脚本在本机处理媒体。素材获取需要联网，AI 助手本身的数据处理取决于所选平台。项目档案留在本地，跨项目重复检查只记录摘要。不要把原片、采样缓存、历史记录或私人路径提交到公开仓库。

节拍和切点是候选值。素材链接可能失效，分离对白可能有残留，精确匹配检查也无法保证音乐绝不相似。助手无法听音频时必须标注待听审。正式使用前请完整听看一遍，并核对每项素材的许可。

## 许可证

ReelCue 自有代码和文档采用 [MIT License](LICENSE)。第三方项目、索引中引用的素材、录音、模型、依赖和用户视频各自适用原有条款。MIT 不授予这些资源的使用或再分发权。
