# 关于 中文语音工坊 · Doc2Audio

> 把中文 Word / PPT / PDF 文档、纯文本，或直接粘贴的一段话，转换成**一气呵成、不像机器拼接**的中文 MP3，并同步产出毫秒级对齐的字幕。

| | |
| :--- | :--- |
| 项目名 | 中文语音工坊 · Doc2Audio（英文名 Doc2Audio ZH Studio） |
| 当前版本 | `v2.0.0`（2026-12-06） |
| 仓库 | [github.com/ruY9527/doc2audio-zh-studio](https://github.com/ruY9527/doc2audio-zh-studio) |
| 官网 | [ruY9527.github.io/doc2audio-zh-studio](https://ruY9527.github.io/doc2audio-zh-studio/) |
| 许可 | MIT（Copyright © 2026 ruY9527） |
| 形态 | 本地网页工作台 + Windows 桌面应用（绿色便携版 / 安装包） |
| 平台 | Windows 10 / 11 64 位（源码可在 macOS、Linux 上运行） |
| 依赖 | Python 3.10+、可访问微软在线语音服务的网络；无需 ffmpeg、无需 Node.js、无需独立显卡 |

---

## 一、这是一个什么东西

它解决一件很具体的事：**手里有一篇中文稿子，想把它变成能直接发出去的音频**。

打开就能用的形态有两种，共用同一套后端与前端，区别只在「谁开窗口」：

- **网页版**——`python app.py`，浏览器自动打开 `127.0.0.1:8000`；
- **桌面版**——双击 `中文语音工坊.exe`，pywebview 起一个原生窗口装 WebView2，没有黑框、没有控制台、不需要装 Python。

丢进去的东西可以是 `.doc` / `.docx` / `.pptx` / `.pdf` / `.txt` / `.md`，也可以什么都不传、直接在文本框里打字或粘贴。出来的东西是 MP3，外加可选的 `.srt` / `.lrc` / `.vtt` 字幕，需要的话还能按章节拆成多个文件、或者一次处理一整批文档并打包成 ZIP。

它是一个**单人本机工作台**，不是 SaaS：文档解析、音频拼接、字幕生成全部在本机完成，只有「把文字交给神经语音模型发声」这一步走微软在线语音服务。默认只监听 `127.0.0.1`，没有账号体系，不收集任何数据。

---

## 二、为什么要自己做

现成的中文 TTS 方案不少，但把它们用在「一篇几千字的中文稿子」上，几乎都会撞到同三堵墙。

**第一堵墙：一顿一顿。** 多数文档转语音工具为了控制单次请求长度，会把文本按逗号、顿号切碎，逐段合成再硬拼起来。神经语音模型在句内本来会自己安排语调起伏与连读，一旦被切成「短语 + 短语 + 短语」，每一段的音高起点都被重置，听感就是忽快忽慢、句句换气。切得越细，断层越明显。

**第二堵墙：拼接处的爆音。** 每段音频的头尾都带着长度不一的静音，直接首尾相接会在接缝处听到「啪」的一声；即使没有爆音，静音叠加也会让节奏变得松散。

**第三堵墙：控制不了节奏。** 标题、正文、列表用同一种停顿，听起来像念清单；想在某个地方多停一秒、想让某一段说得慢一点、想让两个人对话，要么没有语法可用，要么写出来的标记会被当成正文朗读出来。

这个项目的设计基本就是围绕这三堵墙展开的。

---

## 三、它具体怎么解决

### 1. 防断续：能不切就不切，要切只切在句末

- **自然段内整段合成**：单个自然段 ≤ 600 字且不含手动停顿标记时，整段一次性送进语音引擎，让模型自己处理句内语调与连读。**绝不按逗号切**。
- **超长段只在安全位置切开**：超过 600 字时，只在最接近 500～600 字边界的**中文句末标点（。！？）**处下刀；找不到句末标点才退到分号、冒号，最后才硬切。切点不会落在逗号上。
- **块间只留 120ms 过渡**：切开之后块与块之间只插极短静音，保持一口气读完的听感。
- **拼接消除爆音**：每段先裁掉首尾冗余静音（保留约 40ms 自然余韵），再施加 12ms 淡入淡出，然后才拼接。裁掉的头部时长会被记录下来，交给字幕时间轴对齐用。

### 2. 停顿：语义停顿 + 手写标签，手写覆盖自动

- **自动停顿**按语义角色分三档：标题、自然段、列表项各自一套毫秒数，判定标题时同时看 Word 的 Heading 样式与文本特征（长度、有无句末标点、是否命中常见中文标题格式）。
- **三档预设**：紧凑 `0.7 / 0.35 / 0.25s`、标准 `1.0 / 0.5 / 0.35s`、舒缓 `1.4 / 0.8 / 0.5s`，还能把标题、段落、列表分别拖到精确值。
- **手写标签**支持 `[停顿 2秒]`、`[pause]`、`[break 1.5s]`、`<break time="1s"/>`、`[short pause]`、`[long pause]` 等二十余种写法（大小写不敏感、单位自动换算、范围夹取 100～10000ms）。手写停顿**替换**同一边界的自动停顿，不叠加；连续标签合并成一段静音。
- **防误伤**：只有括号内完全由停顿关键词与可选时长构成才算标签。`（暂停营业）`、`[参考附件]`、`[第一章]`、`（休息片刻）` 一律原样保留、正常朗读。

### 3. 多角色与局部语气：指令标签走独立词法层

所有指令标签由同一个词法扫描器处理，**不进入正文、不被朗读、不计字数**，也不破坏自然段连贯性：遇到 `[声音:云健]` 这类切换标签时，先把此前累积的文本作为一个语音块冲刷出去（携带旧的音色与语速上下文），再更新上下文继续累积——所以同一角色、同一语速的连续正文依然满足「≤600 字整段合成」。角色切换处若没有显式停顿，自动补 300ms 柔和换人间隙。

覆盖四类控制：角色（`[声音:晓晓]` / `[女声]` / `[默认声音]`，也认行首的 `晓晓：` 对话前缀）、语速 `0.6～1.6×`、音量 `±50%`、音高 `±15Hz`，以及语义化语气预设（热情 / 沉稳 / 温柔 / 播报）。包裹型 `[强调]…[/强调]`、`[轻声]…[/轻声]` 只作用于中间那段文字。

**语气不用微软的情绪标签**。`<mstts:express-as>` 在不同音色上支持度不一致，常常静默失效或直接报错，用户完全无法预期。这里改成把语气翻译成确定的三元组参数，例如 `[语气:沉稳]` 即 `rate ×0.92 / volume +5% / pitch -3Hz`，跨音色行为一致，也方便测试断言。

**指令标签只认方括号**（`[ ]`、`［ ］`、`【 】`）。圆括号在中文正文里承载了大量普通注释，纳入语法会大面积误伤，所以永远当正文。停顿标签因为语义更严格（必须完全由停顿关键词构成），才额外兼容圆括号。

### 4. 字幕：跟着裁剪后的音频走，而不是跟着原始时间走

流式合成时同步采集语音服务的 `WordBoundary` / `SentenceBoundary` 事件（`offset` 与 `duration`，100ns → ms），拼接阶段维护一个全局游标 `cursor_ms`：每块先裁首尾静音再累加，块内事件减去被裁掉的头部时长后整体偏移到游标位置。游标只在真正写入音频之后才推进，所以每条字幕都落在它在成品 MP3 里的真实位置。实测末条结束时间与 MP3 总时长完全相等。服务端不返回边界事件时，降级为「按标点切句 + 按字符比例分配时间」。

断行规则：单条 16～22 个中文字（硬上限 26），优先在 `，。！？；：、` 与词边界断开，不拆完整词，剔除尾部孤立标点，相邻两条绝不重叠。

---

## 四、能力全景

**输入**

| 格式 | 处理方式 |
| :--- | :--- |
| `.docx` | python-docx 解析，保留标题与列表样式，表格按行用中文标点串成自然句 |
| `.doc` | Windows 优先用本机 Word 静默转换，否则找 LibreOffice；都没有则提示另存为 `.docx` |
| `.pptx` | 三种提取模式：`smart`（有备注读备注，无备注读标题 + 正文）/ `notes_only` / `slides_and_notes`；每页标题按 heading 处理，页尾自动插翻页停顿（0～5000ms 可调），自动跳过纯页码文本框 |
| `.pdf` | pypdf 提取正文；≥3 页时统计每页首行与末行，同一短行在超过 50% 页面重复即判为页眉页脚剔除；硬换行合并回自然段；纯图片扫描件返回中文提示建议先 OCR |
| `.txt` / `.md` | UTF-8 / GB18030 自动探测；Markdown 的 `#` 标题与 `- ` 列表会被识别 |
| 直接输入 | 不传文件也能用 |

单文件上限 20MB。

**播音员**（4 女 + 4 男，均为当前服务端真实在线，逐位可试听、可缓存）

| 性别 | 中文名 | Voice ID | 风格 |
| :--- | :--- | :--- | :--- |
| 女声 | 晓晓 ★ | `zh-CN-XiaoxiaoNeural` | 温暖标准女播音，长文档 / 有声书 |
| 女声 | 晓伊 | `zh-CN-XiaoyiNeural` | 清亮干练，汇报 / 新闻 |
| 女声 | 晓北 | `zh-CN-XiaobeiNeural` | 轻快爽利，故事 / 生活短文 |
| 女声 | 晓妮 | `zh-CN-XiaoniNeural` | 沉静持重，叙事 / 人文题材 |
| 男声 | 云健 ★ | `zh-CN-YunjianNeural` | 浑厚沉稳，正式报告 / 纪录片 |
| 男声 | 云希 | `zh-CN-YunxiNeural` | 阳光自然，科普 / 故事 |
| 男声 | 云扬 | `zh-CN-YunyangNeural` | 标准新闻男播音 |
| 男声 | 云夏 | `zh-CN-YunxiaNeural` | 清朗少年男声，读物 / 科普 |

**输出**

- MP3（内嵌播放器支持 1× / 1.25× / 1.5× 与拖动，后端实现 HTTP Range 206）
- 字幕 `.srt` / `.lrc` / `.vtt`，默认开启，播放时按时间轴高亮当前行
- 分章：按 Heading 1 或 `第X章 / 篇 / 部`、`一、` 形式的一级标题拆分，`00_前言` 收纳首个一级标题之前的内容，输出 `01_…mp3` 等一组文件并打包 ZIP；不足 2 个一级标题时回退单文件
- 批量：单批最多 30 个文件，2 路并发（避免限流），单文件失败不中断整批、可单独重试，全部结束后自动打包 `批量音频_MMDD_HHMM.zip`
- 历史记录抽屉：试听 / 下载 / 字幕三格式 / ZIP / 载入原文继续编辑 / 删除（删记录同步删文件），默认保留 30 条

**合成与稳定性**：受控并发（默认 4 路）、每段最多 3 次指数退避重试、实时进度（排队 → 清洗 → 合成第 N/M 段 → 拼接 → 字幕 → 完成）、随时可取消。每一段按自己的音色 / 语速 / 音量 / 音高独立合成，多角色混读因此是天然支持的，而不是事后拼接。

---

## 五、技术架构

| 层 | 选型 | 说明 |
| :--- | :--- | :--- |
| 后端 | FastAPI + edge-tts | 28 个 HTTP 路由；全部能力都有对应的 API，前端只是调用方 |
| 文档解析 | python-docx / python-pptx / pypdf（+ pywin32 或 LibreOffice 处理 `.doc`） | 每个格式一个入口，统一输出「带语义角色的段落序列」 |
| 文本处理 | 自研 `text_processor` | 清洗、指令标签词法扫描、语义切分、停顿编排、分章 |
| 音频 | pydub + imageio-ffmpeg（自带 ffmpeg 二进制） | 静音修剪、淡入淡出、全局时间轴、MP3 导出 |
| 前端 | 原生 HTML / CSS / JavaScript | 零构建、零 npm，`frontend/` 三个文件即全部 |
| 桌面壳 | pywebview（系统 WebView2）+ PyInstaller `--onedir --windowed` | 单实例互斥、端口探测、优雅退出 |
| 打包 | PyInstaller + Inno Setup 6 | 一键脚本产出 exe、绿色便携版 ZIP 与安装包 |

**目录分层**（节选）

```text
doc2audio-zh-studio/
├── backend/          # config / doc_parser / text_processor / tts_engine
│                     # audio_merger / subtitle_generator / task_manager / main
├── frontend/         # index.html / styles.css / app.js
├── desktop_app.py    # 桌面版入口：单实例 + 端口探测 + pywebview
├── app.py            # 网页版入口
├── build/            # doc2audio.spec / installer.iss
├── scripts/          # ci_check / smoke_http / build_desktop / verify_build / generate_icon
├── tests/            # 单元 + 集成 + 桌面打包
├── docs/             # GitHub Pages 官网（数据驱动，改 JS 即可发版）
└── plan/             # V1、V2、桌面版、官网四份设计与实施方案
```

**资源目录与数据目录分开**：`--onedir` 打包后程序文件落在 `_internal/`（只读），用户数据必须写到可写位置。`config.py` 因此拆成 `RESOURCE_DIR`（frontend / assets / bin / certifi）与 `DATA_DIR`（outputs / subtitles / archives / logs / tmp / history.json），后者按 `DOC2AUDIO_DATA_DIR` → exe 同级可写 → `%LOCALAPPDATA%` 的顺序逐级回退，并把选中的模式记成 `portable` / `installed` / `dev` 显示在「关于」里。

**没有黑框是怎么做到的**：pydub 的 `export()` 内部起 ffmpeg 子进程时无法传 `creationflags`，窗口化程序里每导出一次就闪一个黑框。这里改成自己把裸 PCM 从 stdin 喂给 ffmpeg（`-f s16le -ar 24000 -ac 1 -i pipe:0 -codec:a libmp3lame`），整条链路零窗口弹出；`audio.export()` 仅作为失败兜底保留。

---

## 六、工程与质量

这个项目的质量证据是可复现的数字，不是自我评价：

| 检查 | 结果 | 怎么跑 |
| :--- | :--- | :--- |
| 单元 + 集成测试 | 305 passed | `python -m pytest tests -q` |
| 环境与接线自检（不联网、不落盘） | 11 项全 PASS | `python scripts/ci_check.py` |
| 全接口冒烟（V1 + V2） | 44 项全 PASS | `python app.py --no-browser` 后 `python scripts/smoke_http.py` |
| 打包产物验证（结构 + 真启 exe 等 `/api/health`） | 20 项全 PASS | `python scripts/verify_build.py` |

**CI 四组任务**（`.github/workflows/ci.yml`）：`lint` 做 `compileall` 全量语法检查、`node --check` 前端 JS、前端资源完整性与仓库卫生检查；`test` 在 Python 3.10 / 3.11 / 3.12 / 3.13 四版本矩阵上离线跑全量测试；`test-windows` 在 Windows + Python 3.13 上验证内绑 ffmpeg 的进程调用、路径与中文编码；`smoke-live` 仅在手动触发时起步真实服务、真调微软语音服务（带 `continue-on-error`，不阻塞主分支）。

**发布**（`.github/workflows/release.yml`）：推 `v*` 标签后自动在 `windows-latest` 上装依赖、跑自检与测试、装 Inno Setup、编出 exe / 便携版 ZIP / 安装包、验证产物、把附件改成 ASCII 名（GitHub 会静默丢弃附件名里的中文段）、清理同名旧 Release 后发布，全过程只用 `GITHUB_TOKEN`，本地不需要任何 API 凭证。

**官网**（`docs/`）：纯 HTML / CSS / 原生 JS，零构建、全相对路径，可在 `https://<user>.github.io/<repo>/` 子路径下正常工作。版本号、更新日志、路线图、下载链接全部抽到 `docs/data/*.js`，发新版只改一个数据文件；站点还内嵌了 8 位播音员的真实试听 MP3。`docs/` 与站点内容的详细规格见 `plan/2026-12-07_github-pages-official-website-design.md`。

---

## 七、三种开始方式

**普通用户（Windows）**

打开 [Releases](https://github.com/ruY9527/doc2audio-zh-studio/releases)，选一个附件：

| 文件 | 适合谁 |
| :--- | :--- |
| `Doc2AudioStudio_v2.0.0_Setup.exe` | 大多数人：安装向导，建桌面与开始菜单快捷方式，可在「应用和功能」里正常卸载 |
| `Doc2AudioStudio_v2.0.0_Win64_Portable.zip` | 免安装 / 放 U 盘：解压后双击 `中文语音工坊.exe`，整个文件夹可整体拷走 |

首次运行 Windows 可能弹「Windows 已保护你的电脑」（未做商业代码签名），点**更多信息 → 仍要运行**。

**源码运行**

```bash
git clone git@github.com:ruY9527/doc2audio-zh-studio.git
cd doc2audio-zh-studio
python -m pip install -r requirements.txt
python app.py
```

浏览器自动打开 `http://127.0.0.1:8000`；端口被占用会自动顺延。启动参数：`--host` / `--port` / `--no-browser` / `--reload`。

**自己打包桌面版**

```bash
python -m pip install -r requirements-desktop.txt
python scripts/build_desktop.py
```

产物在 `dist/`：`Doc2AudioStudio/中文语音工坊.exe`（约 28MB）、`_internal/` 运行时、绿色便携版 ZIP（约 142MB）、以及检测到 `ISCC.exe` 时编出的 `Setup.exe`。常用参数 `--clean` / `--skip-zip` / `--pack-only` / `--no-installer`。

---

## 八、版本与路线

- **v1.0.0**（2026-12-05）首个正式版：`.doc` / `.docx` / `.txt` / `.md` 与直接输入二合一工作台；自然段 ≤600 字防断续引擎 + 12ms 微淡入淡出拼接；4 女 + 4 男播音员、自动与手动停顿、历史记录与流式播放。
- **v1.1.0**（2026-12-06）停顿标签体系补全：`[pause]` / `[break]` / `[short pause]` / `[long pause]` / `<break time="…"/>` 等异构写法统一解析与规范化，前后端字数与时长统计对齐。
- **v2.0.0**（2026-12-06）从「能用的网页」到「能交付的作品」：Windows 原生桌面版；多角色混读与局部语速 / 音量 / 音高 / 语气；`.srt` / `.lrc` / `.vtt` 同步字幕；`.pptx`（含备注与翻页停顿）与 `.pdf`（页眉页脚剔除、断行修复）直导；批量队列与按一级标题拆分打包。
- **v2.1 / v2.2（规划中）**：局部选中段落快捷试听；自定义读音词典（专有名词、多音字、英文缩写纠偏）；BGM 混音与人声闪避。
- **远期探索**：把书面文档润色成口播稿；可插拔本地离线引擎（IndexTTS / CosyVoice / Qwen3-TTS 声音克隆）；更多交付格式（`.wav` / `.m4b`）。

完整变更与路线看板在官网的「更新日志 / 路线图」区块，数据源是 `docs/data/releases.js` 与 `docs/data/roadmap.js`。

---

## 九、已知约束

写在这里，是为了让人在动手之前就知道边界，而不是跑完才发现。

- **需要联网**：语音合成走微软在线服务，断网会失败并给出中文提示。
- **`.doc` 依赖外部转换器**：本机没有 Word 或 LibreOffice 时无法解析旧版二进制格式，会提示另存为 `.docx`。
- **扫描版 PDF 无法提取**：走的是 pypdf 文本层，纯图片扫描件会返回 400 并提示先 OCR。
- **字幕精度受服务端影响**：边界事件正常时约 ±50ms；服务端不返回边界事件时按字符比例分配，长句会有轻微漂移。
- **批量队列是内存态**：进程重启后未完成的批次与暂存上传会丢失。
- **历史记录不跨机器同步**：存在本地 `data/history.json`，删掉 `data/` 即清空。
- **上限**：单文件 20MB、单批 30 个文件。
- **没有账号体系**：默认只监听 `127.0.0.1`，定位是本机单人使用的工作台。
- **桌面产物只覆盖 Windows**：`desktop_app.py` 在 macOS / Linux 上可运行（pywebview 走 GTK / Qt），但打包 spec 与安装脚本只针对 Windows。
- **未做代码签名**：首次运行会有 SmartScreen 提示。
- **体积**：原生产物约 398MB，主要是内置 ffmpeg 与 PyInstaller 收集的运行时；便携版压缩后约 142MB。

---

## 十、许可与致谢

MIT 许可，可自由用于个人与商业项目；转载或二次开发请保留版权声明（Copyright © 2026 ruY9527）。

它站在这些开源工作的肩膀上：微软 Edge 在线语音服务提供神经语音合成；`edge-tts` 让这件事能在 Python 里完成；FastAPI、pydub、python-docx、python-pptx、pypdf、imageio-ffmpeg、pywebview、PyInstaller 分别承担了接口、音频、文档解析、窗口与打包；Inno Setup 负责安装包。

问题与需求走 [Issues](https://github.com/ruY9527/doc2audio-zh-studio/issues)。

---

## 附：可复用的短文案

**GitHub 仓库 About（已上线，129 字符）**

> 把中文 Word / PPT / PDF 与纯文本变成一气呵成的播音级 MP3：整段连贯合成不碎切，按语义自动停顿，支持 [声音:云健] 多角色混读与毫秒级对齐的 SRT / LRC / VTT 字幕。Windows 免安装双击即用，无需显卡。MIT 开源。

**Website 字段**

`https://ruy9527.github.io/doc2audio-zh-studio/`

**Topics（已在仓库生效，14 个）**

`text-to-speech` `tts` `chinese` `edge-tts` `fastapi` `document-to-audio` `docx` `pptx` `pdf` `subtitles` `srt` `pywebview` `windows-desktop` `python`

**官网 About 区块（两段式，可直接嵌入）**

> 中文语音工坊是一个专为中文打造的本地文档转语音工作台。它把 Word、PPT、PDF 与纯文本变成连贯的 MP3：自然段内整段送进神经语音模型，只在中文句末标点处安全切分，块间留 120ms 过渡、接缝处做 12ms 淡入淡出，所以听感是一口气读完，而不是短语拼起来。
>
> 内置 8 位当前在线的男女播音员，支持 `[停顿 2秒]`、`[声音:云健]`、`[语气:沉稳]` 这类可读可留的手写标记，一条命令同步输出毫秒级对齐的 `.srt` / `.lrc` / `.vtt`。Windows 双击即用的绿色版不装 Python、不配 ffmpeg、不需要独立显卡；源码 `python app.py` 即起，MIT 许可。
