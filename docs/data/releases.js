/* ==========================================================================
 * 版本更新日志数据 —— 按版本倒序排列，最新的在最上面
 * --------------------------------------------------------------------------
 * 发布新版本的 30 秒操作：
 *   1. 复制下方 RELEASE_TEMPLATE（在文件最底部）里的对象；
 *   2. 粘到 window.RELEASES = [ 的下一行，填好 version / date / items；
 *   3. 保存 → git commit → git push。
 * 导航栏徽章、首屏胶囊公告、下载按钮的版本号与下载地址、更新日志时间轴
 * 全部自动跟着第一条走，不需要改任何 HTML。
 *
 * 字段说明
 *   version  版本号（不带 v，展示时自动加 v）
 *   date     发布日期 YYYY-MM-DD
 *   title    这一版的一句话主题
 *   type     整版级别：major 重大发布 / feature 功能新增 / improve 优化改进 / fix 问题修复
 *   tag      可选徽章文字，例如 "Latest"
 *   summary  两句话说清这版解决了什么
 *   items[]  逐条变更，type 取值同上，用于类型筛选
 *   notes[]  可选补充说明
 * ========================================================================== */
window.RELEASES = [
  {
    version: "3.5.0",
    date: "2026-12-26",
    title: "剧本分镜工作室、ASR 录音转稿、一键流水线、连载项目空间与音频质检版",
    type: "feature",
    tag: "Latest",
    summary:
      "全面打通规模化有声内容生产五大闭环：纯文本与可视化剧本分镜双向无损编辑 + AI 广播剧导演模式、可插拔 ASR 音视频转稿重制、4 套内置一键工作流流水线与 Webhook 回调、连载项目空间与整季 RSS feed.xml 导出，以及纯 ffmpeg 广播级音频质检（LUFS / True Peak / 长静音与一键修复）。",
    items: [
      {
        type: "feature",
        text: "可视化「🎬 剧本分镜视图」与 AI 广播剧导演模式（audio_drama）：支持台词卡片双向无损同步、调序与插入音效。"
      },
      {
        type: "feature",
        text: "可插拔 ASR 录音转稿引擎（OpenAI Whisper / 硅基流动 / 本地 HTTP）：自动抽取 16kHz 音轨、清洗口癖并回流编辑区重配。"
      },
      {
        type: "feature",
        text: "一键工作流流水线（4 套开箱模板 + 自定义 CRUD + Webhook 异步回调）与连载项目空间（整季播客 RSS 2.0 feed.xml 导出）。"
      },
      {
        type: "feature",
        text: "广播级音频质检中心（Audio QC）：检测 Integrated LUFS、True Peak dBTP 与异常超长静音，支持一键修复至 -16 LUFS。"
      }
    ]
  },
  {
    version: "3.4.0",
    date: "2026-12-26",
    title: "可视化波形时间轴、播客发布套件、自动监听与双语精听版",
    type: "feature",
    tag: "",
    summary:
      "面向专业创作者与自动化团队补齐五大核心能力：Canvas 可视化波形条与单段原地热重录、MP3/M4A ID3 封面与播客单集发布包（Shownotes + RSS XML）、Headless CLI 与自动监控文件夹、方言/外语播音员与双语精听模式，以及长文大纲导航与 A/B 声音对比实验室。",
    items: [
      {
        type: "feature",
        text: "可视化波形时间轴与单段热重录：毫秒级提取音频振幅包络绘制可点击波形条，持久化分段清单支持原地改字 2 秒热替换成品与字幕。"
      },
      {
        type: "feature",
        text: "播客与有声书发布套件：支持 ID3v2/MP4 标题/主播/专辑/封面写入、自动生成 00:00 章节 Shownotes，一键打包播客单集 ZIP（含 RSS item XML）。"
      },
      {
        type: "feature",
        text: "Headless CLI（python app.py convert / inspect）与本地自动监控文件夹（Watch Folder），支持内容哈希防重与目录安全校验。"
      },
      {
        type: "feature",
        text: "新增粤语/台湾/美式&英式英语/日语播音员与双语精听跟读模式；新增可折叠长文大纲导航与 A/B 声音/母带并排对比实验室。"
      }
    ]
  },
  {
    version: "3.3.0",
    date: "2026-12-26",
    title: "有声内容创作工坊版：增量秒级重合成、读音体检、专业母带音效与声波图文视频",
    type: "feature",
    tag: "",
    summary:
      "聚焦高频创作闭环五大断点：新增段落级 SHA-256 增量缓存（改字后秒级重出成品）、生成前智能读音体检、播客级人声母带 EQ / 片头片尾 / [音效:X] 标签、全画幅声波图文视频一键导出，以及角色表全局换声与防 SSRF 网页正文直采。",
    items: [
      {
        type: "feature",
        text: "段落级内容寻址缓存（Segment Cache）与分段精修工作台：未改动段落毫秒级复用音频与字幕边界，支持 LRU 自动清理与缓存管理。"
      },
      {
        type: "feature",
        text: "智能读音体检（Pronunciation Inspector）：毫秒级扫描 150+ 多音词组、英文缩写、日期/单位符号与词典命中项，一键加入读音词典。"
      },
      {
        type: "feature",
        text: "专业后期母带链与音效系统：4 套纯 ffmpeg 人声 EQ 预设、片头/片尾自动拼接（字幕同步顺延）、[音效:叮咚] 等标签与 8 个免版权内置音效。"
      },
      {
        type: "feature",
        text: "声波图文视频导出（16:9 / 9:16 / 1:1，4 套主题 + 动态波形 + 字幕烧录）、角色表（Cast Board）全局换声与网页链接正文直采。"
      }
    ]
  },
  {
    version: "3.2.0",
    date: "2026-12-26",
    title: "人性化工作台重构版：100vh 沉浸写作、三页签吸底生成与宽屏后处理工作台",
    type: "feature",
    tag: "",
    summary:
      "全面重构工作台空间骨架与交互路径：顶栏精简、全局拖拽无感导入、划选文字悬浮气泡条、右侧三页签 + 永久吸底生成按钮、底部悬浮成品播放条、宽屏字幕/分章/PPT 讲稿工作室，以及一键护眼深色模式与全套键盘快捷键。",
    items: [
      {
        type: "feature",
        text: "100vh 桌面工作站骨架：左右独立滚动，首屏写作面积提升至 72%+；新增护眼深色模式（localStorage 记忆）与专注写作模式（Ctrl+Shift+F）。"
      },
      {
        type: "feature",
        text: "左侧沉浸式舞台：全画布拖拽蒙层无感导入、空态一键试玩示例、单行精简工具栏，以及划选文字即浮现的迷你快捷气泡条（试听/强调/连读/放慢/换角色）。"
      },
      {
        type: "feature",
        text: "右侧三页签渐进披露（声音 / 后期 / 导出）+ 永久吸底行动 Dock：配置摘要胶囊一键跳转，主生成按钮 100% 常驻首屏。"
      },
      {
        type: "feature",
        text: "底部悬浮成品播放条与宽屏工作室弹窗：字幕时间轴微调、分章管理、PPT 逐页讲稿与视频预览全面升级宽屏视野，批量队列新增状态筛选与一键重试失败。"
      }
    ]
  },
  {
    version: "3.1.0",
    date: "2026-12-26",
    title: "多引擎全链路贯通版：合成统一分发、克隆音色多角色混读与一键试听",
    type: "feature",
    tag: "",
    summary:
      "将 v3.0.0 的可插拔引擎层与声音克隆库真正贯通到每一条合成流水线：切换引擎后单篇、批量、局部试听与 PPTX 视频全部生效，克隆声音直接支持 [声音:自定义名] 多角色混读，并在引擎中心内支持一键试听与自定义 JSON 请求模板。",
    items: [
      {
        type: "feature",
        text: "tts_engine.synthesize_segments() 按激活引擎动态分发至 Edge / OpenAI 兼容 / 本地 HTTP，并发度受引擎配置约束，自动注入克隆干声参考音频。"
      },
      {
        type: "feature",
        text: "/api/voices 返回 cloned_voices 与引擎能力矩阵；resolve_voice_token() 支持按名称或 ID 解析克隆声音，直接打通多角色混读。"
      },
      {
        type: "feature",
        text: "新增 POST /api/engines/{engine_id}/preview 一键试听接口与弹窗「试听一句」按钮，后台自动清理临时文件。"
      },
      {
        type: "feature",
        text: "local_http 引擎新增 custom JSON 请求模板（支持 {text}/{voice}/{speed}/{reference_audio}/{reference_text} 占位符）。"
      },
      {
        type: "improve",
        text: "引擎切换或增删克隆音色后通过 doc2audio:engine-changed 事件自动刷新主界面音色列表与服务状态。"
      }
    ],
    notes: [
      "100% 向后兼容 V1.0 ~ V3.0。"
    ]
  },
  {
    version: "3.0.0",
    date: "2026-12-25",
    title: "架构升级重大版：可插拔多语音引擎、本地离线接入与真人声音克隆",
    type: "major",
    summary:
      "打破对单一在线 Edge TTS 的绑定，引入零重依赖的 backend/engines/ 插件层与真人参考干声克隆工作台。上层切段、停顿/连读、音字分离、字幕精校、BGM 闪避、PPTX 视频与 M4B 章节书签 100% 自动复用。",
    items: [
      {
        type: "feature",
        text: "新增可插拔 TTS 引擎层（backend/engines/）：内置 Edge 神经语音、OpenAI /v1/audio/speech 兼容引擎（Kokoro / Qwen3-TTS 等）与本地开源 HTTP 适配器（IndexTTS / CosyVoice / 自定义 JSON）。"
      },
      {
        type: "feature",
        text: "新增 engine_settings.json 原子持久化与 API Key 严格脱敏，支持 /api/engines 列表、切换、配置与连通性延迟探测。"
      },
      {
        type: "feature",
        text: "无原生时间戳的本地/兼容引擎自动按实测音频时长切句对齐，确保字幕与 PPT 讲解视频照常同步。"
      },
      {
        type: "feature",
        text: "新增真人声音克隆库（backend/voice_cloning.py）：上传 6~15 秒 .wav/.mp3/.m4a 干声自动经内置 ffmpeg 归一化为 24kHz 单声道 WAV，支持在线试听与删除。"
      },
      {
        type: "feature",
        text: "前端新增独立零构建模块 engines.js、顶栏引擎状态胶囊与「语音引擎与声音克隆中心」弹窗，桌面包保持轻盈零膨胀。"
      }
    ],
    notes: [
      "100% 向后兼容 V1.0 ~ V2.5：默认激活 Edge 神经语音，旧工作流零配置零回退。"
    ]
  },
  {
    version: "2.5.0",
    date: "2026-12-25",
    title: "工作流效率与成片质量打磨版：字幕精校 v2、快捷指令栏与 PPT 逐页讲稿编辑",
    type: "feature",
    summary:
      "聚焦从文稿编排、字幕精校到 PPT 视频成片的高频创作链路：升级字幕时间戳微调/全局偏移/批量替换/撤销重做、新增编辑器快捷标签栏与实时语法诊断、支持视频字幕样式预设与逐页讲稿直接改字，并支持历史参数一键复用。",
    items: [
      {
        type: "feature",
        text: "字幕精校工作台 v2：每行支持 -0.1s/+0.1s 微调，新增整体时间戳偏移、查找与全部替换、以及最多 30 步的撤销/重做栈。"
      },
      {
        type: "improve",
        text: "音字分离细粒度字幕对齐：开启读音词典或连读时，build_track() 按原文子句权重保留多条时间片，不再将整段塌缩成一条。"
      },
      {
        type: "feature",
        text: "编辑器快捷指令栏与实时语法诊断：选中文字一键包裹 [连读]/[强调]，自动扫描未闭合或多余标签并可点击黄标定位。"
      },
      {
        type: "feature",
        text: "PPT 讲解视频成片增强：新增经典白字黑边/商务深底条/简洁小字 3 套字幕烧录样式预设，修复短页转场 fade 重叠，并支持上传后直接修改每页讲稿再合成。"
      },
      {
        type: "feature",
        text: "历史记录支持「复用参数」按钮：一键恢复播音员、语速、自动停顿、响度均衡与导出格式，不覆盖当前正文。"
      }
    ],
    notes: [
      "零新增重型依赖，100% 向后兼容 V1.0 ~ V2.4。"
    ]
  },
  {
    version: "2.4.0",
    date: "2026-12-19",
    title: "交互精调与字幕编辑体验版：可视化标签高亮、字幕在线微调与历史搜索筛选",
    type: "feature",
    summary:
      "聚焦日常创作最高频的三个体验痛点：编辑区指令标签彩色高亮一目了然、字幕支持时间轴点击跳转与在线改字/拆分/合并并三格式同步落盘、历史记录支持关键词搜索与类型筛选。",
    items: [
      {
        type: "feature",
        text: "新增可视化指令高亮编辑器：停顿、不停顿/连读、角色、强调与语气标签自动渲染彩色徽标；保留原生输入法、选区与 Ctrl+Z 撤销，超过 5 万字自动降级纯文本，并提供「🎨 高亮」开关记住偏好。"
      },
      {
        type: "feature",
        text: "新增字幕在线微调与点击跳转试听：展开时间轴编辑器后可点击时间戳跳转播放、实时高亮并自动滚动当前行，支持改字、拆行、合并下行、删除与还原；保存后原子同步重写同 stem 的 .srt / .lrc / .vtt。"
      },
      {
        type: "feature",
        text: "新增历史记录搜索与类型筛选：支持按标题、文件名、播音员模糊搜索（200ms 防抖），按全部 / 音频 / PPT 视频 / M4B 有声书筛选，并展示导出格式与码率徽标。"
      },
      {
        type: "improve",
        text: "MP3 码率全链路同步：单篇合成、批量转换与工程文件保存统一通过 resolveMp3Bitrate() 匹配下拉框所选的 128k / 192k / 320k。"
      },
      {
        type: "fix",
        text: "清理测试文件中的未关闭文件句柄警告（ResourceWarning），并同步官网更新日志与路线图。"
      }
    ],
    notes: [
      "零新增前后端重依赖，100% 向后兼容 V1.0 ~ V2.3。"
    ]
  },
  {
    version: "2.3.0",
    date: "2026-12-16",
    title: "创作增强版：AI 口播改写、PPT 一键讲解视频、M4B 有声书与不停顿连读",
    type: "major",
    summary:
      "把「写完稿」到「出音频/视频」的链路一次打通：大模型智能改写与双人播客、PPT 逐页配音合成 1080p 讲解视频、带真实章节书签与封面的 M4B 有声书，以及全新的「不停顿 / 连读」精细节奏控制。",
    items: [
      {
        type: "feature",
        text: "新增「🔗 不停顿 / 连读」控制：支持 [不停顿]、[连读]...[/连读]、[nopause]、[停顿 0秒]，实现跨行合并、句中标点音字分离（字幕保留标点）与跨角色 8ms 紧接拼接；停顿控制组全新胶囊交互并支持 Ctrl+Z 撤销。"
      },
      {
        type: "feature",
        text: "新增「✨ AI 润色」工作台：内置 DeepSeek / 通义千问 / 硅基流动 / Kimi / 本地 Ollama 五套预设，支持书面转口播、双人播客、1/3/5 分钟精华速听与无损自动标节奏四种模式。"
      },
      {
        type: "feature",
        text: "AI 改写支持 SSE 流式打字机预览、左右 Diff 彩色标签对比、试听前 100 字与一键应用；超过 4000 字自动按自然段分块，API Key 严格脱敏且只存本机。"
      },
      {
        type: "feature",
        text: "新增 PPTX 一键讲解视频：按页提取标题、正文与演讲者备注，Windows PowerPoint/WPS、LibreOffice + PyMuPDF、内置 Pillow 卡片三层渲染兜底，并支持自定义幻灯片图片序列。"
      },
      {
        type: "improve",
        text: "视频合成逐页精准音画同步，复用 BGM 闪避与 loudnorm；BGM 前奏/尾奏自动延长首尾页并同步偏移字幕，支持 720p/1080p、硬切/柔和淡化及烧录中文字幕。"
      },
      {
        type: "feature",
        text: "新增标准 M4B 有声书导出：按一级标题写入真实章节书签（FFMETADATA1），支持自定义封面或内置封面，浏览器内试听、下载与桌面端定位全链路打通。"
      },
      {
        type: "improve",
        text: "ffmpeg 统一走内置二进制且 Windows 全程无黑框，视频与 M4B 的临时文件使用相对路径规避盘符转义；历史记录同步支持视频与有声书类型。"
      }
    ],
    notes: [
      "100% 向后兼容 V1.0 ~ V2.2：所有旧 API、单测、工程文件、Windows / macOS / Linux 桌面版与 Docker 部署零回退。",
      "AI 接口为可选能力：不配置模型时，原有文档转音频流程完全不受影响。"
    ]
  },
  {
    version: "2.2.0",
    date: "2026-12-10",
    title: "全平台与团队部署版：macOS / Linux 桌面端，Docker 一条命令全组共用",
    type: "major",
    summary:
      "把桌面端从 Windows 拓展到 macOS（.app / .dmg）与 Linux（.tar.gz / AppImage），并补上 Docker 局域网部署与三端并行自动发版，官网也会自动识别访客系统推荐下载。",
    items: [
      {
        type: "feature",
        text: "新增 macOS 桌面版：标准 .app 与 .dmg，原生 WKWebView 窗口，支持 Apple Silicon；图标单独生成 .icns。"
      },
      {
        type: "feature",
        text: "新增 Linux 桌面版：.tar.gz 解压即用，装了 appimagetool 时另出单文件 .AppImage；缺少 WebKitGTK 时自动改用系统默认浏览器。"
      },
      {
        type: "feature",
        text: "新增 Docker / Docker Compose 部署：python:3.12-slim 镜像、HEALTHCHECK、挂载 ./data 持久化，可选 DOC2AUDIO_ACCESS_TOKEN 内网口令。"
      },
      {
        type: "feature",
        text: "新增跨平台单实例保护：Windows 保持 CreateMutexW 命名互斥锁，macOS / Linux 改用 fcntl.flock 文件排他锁，锁内记录 PID 与端口，二次启动直接把浏览器指向运行中的实例。"
      },
      {
        type: "improve",
        text: "系统交互全面平台化：打开目录走 explorer / open / xdg-open；定位文件走 explorer /select、Finder open -R、nautilus --select 或 dbus-send，失败退到父目录；Docker 模式下返回友好提示并由前端隐藏按钮。"
      },
      {
        type: "improve",
        text: "用户数据目录三端分开落盘：macOS 固定 ~/Library/Application Support/Doc2AudioStudio/data，Linux 走 XDG_DATA_HOME，Windows 保持便携 / LocalAppData 自动切换，DOC2AUDIO_DATA_DIR 始终最高优先。"
      },
      {
        type: "feature",
        text: "macOS 接入系统自带 textutil，零依赖把旧版 .doc 转成 .docx；企业内网无需安装 Word 或 LibreOffice。"
      },
      {
        type: "improve",
        text: "GitHub Actions 升级为三端并行矩阵构建（Windows / macOS / Linux）+ 统一发布，附件统一 ASCII 命名并附 SHA256SUMS.txt。"
      },
      {
        type: "improve",
        text: "官网首屏主下载按钮自动识别访客系统（Windows / macOS / Linux），下载中心可按平台切换，并新增 Docker 一键命令卡片。"
      }
    ],
    notes: [
      "100% 向后兼容 V1.0 ~ V2.1：旧 API、历史记录、.d2a 工程与 Windows 绿色包均可直接升级使用。",
      "Windows 体验零回退：无黑框（CREATE_NO_WINDOW）、单实例互斥与 Inno Setup 安装包行为保持不变。"
    ]
  },
  {
    version: "2.1.0",
    date: "2026-12-08",
    title: "精调效率与广播级成品版：选中即试听，读不错、配得上、导得出",
    type: "feature",
    tag: "",
    summary:
      "在 v2.0 的多角色与精准字幕之上，补齐长稿精调的四块拼图：局部选中试听、读音词典音字分离、BGM 混音闪避与响度均衡、预设工程与多格式导出。",
    items: [
      {
        type: "feature",
        text: "新增「试听选中」：框住任意片段即可用前文真实音色与语气试听，支持 Ctrl+Shift+P 快捷键、字数提示与随时打断，且不写入历史记录。"
      },
      {
        type: "feature",
        text: "新增自定义读音词典：预置 GMP / ISO / OEM / SKU 等缩写与多音字参考词条，支持长词优先、英文词边界保护、JSON/CSV 导入导出与单条试听。"
      },
      {
        type: "improve",
        text: "实现音字分离：读音替换只作用于实际发声，编辑框与 .srt / .lrc / .vtt 字幕永远保留原文规范写法。"
      },
      {
        type: "feature",
        text: "新增 BGM 曲库与专业后期：自动循环、前奏尾奏淡入淡出、人声闪避（说话压低配乐）、-16 LUFS 响度均衡；前奏留白会同步平移字幕时间轴。"
      },
      {
        type: "feature",
        text: "新增 3 套中文场景预设与自定义预设，支持 .d2a 工程文件保存/打开/拖拽还原，以及每 3 秒自动草稿防丢失。"
      },
      {
        type: "feature",
        text: "新增 MP3 128k/192k/320k、WAV 无损与 M4A (AAC 192k) 导出，批量队列同样支持；关于弹窗新增一键检查更新。"
      },
      {
        type: "improve",
        text: "全部新增音频处理继续复用内置 ffmpeg 并统一携带 CREATE_NO_WINDOW，桌面版全程无黑框闪烁。"
      }
    ],
    notes: ["完整向后兼容 V1.0 / V2.0：旧 API、历史记录与桌面绿色包均可直接升级使用。"]
  },
  {
    version: "2.0.0",
    date: "2026-12-06",
    title: "从网页工具到桌面应用，多角色、字幕、全格式一次到位",
    type: "major",
    tag: "",
    summary:
      "这一版把「一个能用的转语音网页」补成了「一个能交付的作品」：原生 Windows 桌面版、多角色混读、同步字幕、PPT 与 PDF 直导、批量分章打包。",
    items: [
      {
        type: "feature",
        text: "新增 Windows 原生桌面版：pywebview 外壳无黑框闪烁、自带应用图标，同时提供绿色便携包与 Inno Setup 安装包。"
      },
      {
        type: "feature",
        text: "新增多角色混读：[声音:晓晓] / [声音:云健] / [女声] / [男声] 可在同一篇稿子里换人，切换处自动插入 300ms 柔和间隙。"
      },
      {
        type: "feature",
        text: "新增局部语速、音量与语气控制：[语速 0.85x]、[语气:沉稳/热情/温柔]、[强调]…[/强调]、[轻声]…[/轻声]。"
      },
      {
        type: "feature",
        text: "新增同步字幕导出：一条命令同时产出精准对齐的 .srt / .lrc / .vtt 三种格式。"
      },
      {
        type: "feature",
        text: "新增 .pptx 直导：智能优先读演讲者备注，支持「只读备注」与「幻灯片 + 备注」两种模式，并可设置翻页停顿。"
      },
      {
        type: "feature",
        text: "新增 .pdf 直导：自动识别并剔除重复页眉页脚，把硬换行合并回自然段，再交给防断续引擎。"
      },
      {
        type: "feature",
        text: "新增批量处理队列与按一级标题自动拆分：最多 30 个文件统一配置，长文档拆成多个 MP3 后一键打包 .zip。"
      },
      {
        type: "improve",
        text: "桌面端补齐原生另存为对话框、导出后「打开所在文件夹」、单实例防多开与数据目录可迁移。"
      },
      {
        type: "fix",
        text: "修复超长段落切分后偶发的尾部吞字与拼接空隙偏大的问题。"
      }
    ],
    notes: [
      "打 v* 标签后，GitHub Actions 会自动在 Windows 上构建桌面版，并把绿色包与安装包作为 Release 附件发布。"
    ]
  },
  {
    version: "1.1.0",
    date: "2026-12-06",
    title: "把各种英文停顿标记全部收编，不再被当成单词念出来",
    type: "improve",
    tag: "",
    summary:
      "来自真实稿件的反馈：很多模板里写的是 [pause] / <break time=\"1s\"/>，旧版会老老实实读成英文。这一版把所有常见写法统一规范化。",
    items: [
      {
        type: "improve",
        text: "全面支持 [pause]、[break]、[short pause]、[long pause]、[silence] 与 <break time=\"1s\"/> 等多格式停顿标记，逐个映射到毫秒级静音。"
      },
      {
        type: "improve",
        text: "智能清洗阶段自动规范化异构标记，同一篇稿子里中英文写法混用也能正确解析。"
      },
      {
        type: "improve",
        text: "规范化前后保持字符数守恒，前端字数统计、预估时长与实际音频长度完全一致。"
      },
      {
        type: "fix",
        text: "修复大小写混写（如 [PAUSE]、[Break]）时标记被当作正文朗读的问题。"
      },
      {
        type: "fix",
        text: "修复无参停顿标签在长段落中被连续触发、导致静音时长叠加过长的问题。"
      }
    ],
    notes: []
  },
  {
    version: "1.0.0",
    date: "2026-12-05",
    title: "首个正式版：先解决中文 TTS 最难的那件事——别断",
    type: "major",
    tag: "",
    summary:
      "第一条可用主线。把「中文被切碎」这个根本问题按住，再把 8 位中文神经播音员、自动停顿时长与历史记录铺好。",
    items: [
      {
        type: "feature",
        text: "新增中文 .doc / .docx / .txt / .md 导入与直接输入二合一工作台。"
      },
      {
        type: "feature",
        text: "新增自然段 ≤600 字防断续连贯合成引擎，配合 12ms 微淡入淡出实现无缝拼接。"
      },
      {
        type: "feature",
        text: "新增 4 女 + 4 男精选中文神经播音员，每位都可在界面里直接试听。"
      },
      {
        type: "feature",
        text: "新增自动 / 手动停顿：按标题、段落、列表三种语义角色分别插入，并提供紧凑 / 标准 / 舒缓三档预设。"
      },
      {
        type: "feature",
        text: "新增历史记录与 Range 流式播放，生成完可以边下边听，不必等整段加载。"
      },
      {
        type: "improve",
        text: "首尾多余静音自动裁剪，同时保留 40ms / 45ms 自然余韵，避免听感发硬。"
      }
    ],
    notes: ["设计文档中最初点名的晓涵 / 晓秋 / 云泽三位音色已被服务下线，本版改用晓北 / 晓妮 / 云夏顶替对应槽位。"]
  }
];

/* ==========================================================================
 * 新版本模板 —— 复制这一整块到 window.RELEASES 数组的最前面
 * --------------------------------------------------------------------------
  {
    version: "2.2.0",
    date: "2026-12-20",
    title: "一句话说清这一版的主题",
    type: "feature",
    tag: "Latest",
    summary: "两句话说清背景与结果。",
    items: [
      { type: "feature", text: "新增：……" },
      { type: "improve", text: "优化：……" },
      { type: "fix", text: "修复：……" }
    ],
    notes: []
  },
 * ========================================================================== */
