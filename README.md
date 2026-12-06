# 中文语音工坊 · Doc2Audio

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.11x-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![edge-tts](https://img.shields.io/badge/TTS-edge--tts-2563EB)](https://github.com/rany2/edge-tts)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](#许可证)
[![Tests](https://img.shields.io/badge/tests-158%20passed-brightgreen)](tests/)

**把中文 Word 文档、纯文本文件，或直接粘贴的文本，转换成连贯自然、不断断续续、可按结构自动停顿的中文 MP3 音频。**

零构建、零外部 ffmpeg 依赖、本地一键启动的文档转语音工作台。

- **后端**：FastAPI + edge-tts + python-docx + pydub + imageio-ffmpeg
- **前端**：HTML + CSS + 原生 JavaScript，无需 Node.js / npm 构建
- **开箱即用**：`imageio-ffmpeg` 自带 ffmpeg 二进制，不需要手动装 ffmpeg 或配置系统 PATH
- **纯本地运行**：文档与音频都在本机处理，只有语音合成调用微软在线语音服务

| 你在意的事 | 本项目怎么做 |
| :--- | :--- |
| 听感一顿一顿、忽快忽慢 | 自然段内**整段合成**，绝不按逗号切；超长段只在 `。！？` 安全切分 |
| 拼接处「啪」的爆音 | 每块先裁首尾冗余静音，再加 12ms 淡入淡出 |
| 标题、段落、列表停顿一样长 | 按语义角色分别插入，三档预设 + 可折叠精细调节 |
| 想在稿子里精确控节奏 | 支持 `[停顿 2秒]`、`[pause]`、`[break 1.5s]`、`<break time="1s"/>` 等标签 |
| 不想配环境 | `pip install -r requirements.txt` 之后 `python app.py` 即可 |

---

## 目录

- [快速开始](#一快速开始)
- [核心能力](#二核心能力)
- [目录结构](#三目录结构)
- [API 契约](#四api-契约)
- [测试](#五测试)
- [设计取舍](#六设计取舍)
- [已知约束](#七已知约束)
- [许可证](#许可证)

---

## 一、快速开始

### 环境要求

- Python 3.10 及以上（开发与验证环境为 3.13.9）
- 可访问微软在线语音服务的网络
- 无需安装 ffmpeg、无需 Node.js

### 安装与启动

```bash
git clone git@github.com:ruY9527/doc2audio-zh-studio.git
cd doc2audio-zh-studio

python -m pip install -r requirements.txt
python app.py
```

浏览器会自动打开 `http://127.0.0.1:8000`（若 8000 被占用会自动顺延到 8001、8002…）。

已经拿到源码目录的话，跳过 `git clone`，直接 `cd doc2audio-zh-studio` 即可。

启动参数：

| 参数 | 说明 |
| :--- | :--- |
| `--host 127.0.0.1` | 监听地址，默认仅本机可访问 |
| `--port 8000` | 监听端口，被占用时自动 +1 顺延（最多试 20 个） |
| `--no-browser` | 不自动打开浏览器 |
| `--reload` | 开发模式，代码改动后自动重载 |

---

## 二、核心能力

### 1. 防断断续续（本项目最关键的设计）

大多数文档转语音工具会把文本按逗号、顿号切碎，逐段合成再硬拼接，听感上就是「一顿一顿、忽快忽慢」。这里的做法是：

- **自然段内整段合成**：只要单个自然段 ≤ 600 字且没有手动停顿标记，就**整段**送进语音引擎，让神经语音模型自己处理句内语调与连读。绝不按逗号切。
- **超长段只在安全位置切**：超过 600 字时，只在最接近 500~600 字边界的**中文句末标点（。！？）**处切开；找不到句末标点才退到分号/冒号，最后才硬切。切点绝不落在逗号上。
- **块间只留 120ms 过渡**：超长段切开后，块与块之间只插入极短过渡静音，保持一口气读完的听感。
- **拼接消除爆音**：每段音频先裁掉首尾冗余静音（保留约 40ms 自然余韵），再施加 12ms 淡入淡出，然后才拼接。

### 2. 智能停顿 + 手动停顿

- **自动识别**：标题、自然段、列表项分别按不同毫秒数插入停顿。标题判定同时看 Word 的 Heading 样式与文本特征（长度 ≤ 35 字、无句末标点且命中常见中文标题格式）。
- **三档预设**：紧凑（0.7 / 0.35 / 0.25s）、标准（1.0 / 0.5 / 0.35s）、舒缓（1.4 / 0.8 / 0.5s）。
- **精细调节**：标题 0.2~3.0s、段落 0.1~2.0s、列表 0.1~1.5s 可单独拖动。
- **手动标记**：在任意位置写停顿标签，范围自动夹取 100~10000ms。手动停顿会**替换**同一边界上的自动停顿，不叠加。
- **标签语法（大小写不敏感）**：

  | 写法 | 含义 | 默认时长 |
  | :--- | :--- | ---: |
  | `[停顿 2秒]`、`[停顿1.5秒]`、`【停顿：2s】`、`（停顿 0.5 秒）` | 中文带时长 | 按数值 |
  | `[pause]`、`[停顿]` | 标准手动停顿 | 800 ms |
  | `[break]`、`[silence]`、`<break/>` | 换气/分节停顿 | 1000 ms |
  | `[short pause]`、`[short_pause]`、`[短停顿]` | 短停顿 | 400 ms |
  | `[long pause]`、`[long_pause]`、`[长停顿]` | 长停顿 | 1500 ms |
  | `[pause 1.5s]`、`[pause: 2]`、`[pause=500ms]`、`[pause 500]`、`[break time="1.2s"]`、`<break time="800ms"/>`、`<pause time="2s"/>` | 带时长参数 | 按数值 |

  - 单位规则：`ms`/`毫秒` 直接取值；`s`/`sec(s)`/`second(s)`/`秒`/`秒钟` 乘 1000；省略单位时 `≤ 20` 按秒、`> 20` 按毫秒。
  - 防误伤：只有括号内**完全由**停顿关键词与可选时长构成才算标签，`（暂停营业）`、`[参考附件]`、`[第一章]` 这类正文原样保留。
  - 规范化：点「✨ 智能清洗」「标出自动停顿」会把异构标签统一成 `[停顿 X秒]`，所见即所得；不点清洗直接合成也同样生效，标签绝不会被朗读出来。
  - 连续标签（如 `[pause][break]`）会合并成一段静音，中间不产生空语音块。

### 3. 输入方式

| 类型 | 说明 |
| :--- | :--- |
| `.docx` | python-docx 解析，保留标题/列表样式，表格按行用中文标点串成自然句 |
| `.doc` | Windows 优先用本机 Word（pywin32）静默转换；否则找 LibreOffice；两者都没有会返回中文提示，让你另存为 `.docx` |
| `.txt` / `.md` | UTF-8 / GB18030 自动探测；Markdown 的 `#` 标题、`- ` 列表会被识别 |
| 直接输入 | 完全不传文件也可以，直接在文本框写或粘贴 |

单文件上限 20MB。

### 4. 播音员

4 位女声 + 4 位男声，每位都有独立试听（试听不改变当前选中状态），首次生成后缓存在本地，第二次秒开。

| 性别 | 中文名 | Voice ID | 风格 |
| :--- | :--- | :--- | :--- |
| 女声 | 晓晓 ★ | `zh-CN-XiaoxiaoNeural` | 温暖标准女播音，长文档/有声书 |
| 女声 | 晓伊 | `zh-CN-XiaoyiNeural` | 清亮干练，汇报/新闻 |
| 女声 | 晓北 | `zh-CN-XiaobeiNeural` | 轻快爽利，故事/生活短文 |
| 女声 | 晓妮 | `zh-CN-XiaoniNeural` | 沉静持重，叙事/人文题材 |
| 男声 | 云健 ★ | `zh-CN-YunjianNeural` | 浑厚沉稳，正式报告/纪录片 |
| 男声 | 云希 | `zh-CN-YunxiNeural` | 阳光自然，科普/故事 |
| 男声 | 云扬 | `zh-CN-YunyangNeural` | 标准新闻男播音 |
| 男声 | 云夏 | `zh-CN-YunxiaNeural` | 清朗少年男声，读物/科普 |

> **关于播音员替换**：设计文档原定的晓涵（`zh-CN-XiaohanNeural`）、晓秋（`zh-CN-XiaoqiuNeural`）、云泽（`zh-CN-YunzeNeural`）三位已被微软语音服务下线，直接调用会收到 `close code 1007`。项目里换成了当前服务端真实在线的晓北、晓妮、云夏，同时在 `backend/config.py` 的 `RETIRED_VOICE_IDS` 保留了原 ID → 新 ID 的映射；若服务端日后重新上线，把槽位换回原 ID 即可，其余逻辑不用动。

### 5. 合成与交付

- 受控并发（默认 4 路）+ 每段最多 3 次指数退避重试
- 实时进度（排队 → 清洗 → 合成第 N/M 段 → 拼接 → 完成），可随时取消
- 内嵌播放器支持 1x / 1.25x / 1.5x 与进度拖动（后端实现了 HTTP Range 206）
- 一键下载 MP3，文件名自动过滤非法字符
- 历史记录抽屉：试听 / 下载 / 载入原文继续编辑 / 删除（删记录同时删音频释放空间），刷新页面保留，默认最多 30 条

---

## 三、目录结构

```text
doc2audio-zh-studio/
├── plan/                          # 详细设计与开发方案
├── backend/
│   ├── __init__.py
│   ├── config.py                  # 播音员、默认停顿、路径与常量
│   ├── doc_parser.py              # .docx / .doc / .txt / .md 解析
│   ├── text_processor.py          # 清洗、语义切分、自动/手动停顿编排
│   ├── tts_engine.py              # edge-tts 并发合成、重试、试听缓存
│   ├── audio_merger.py            # 静音、修剪、淡入淡出、MP3 导出
│   ├── task_manager.py            # 任务状态、进度、取消、历史记录
│   └── main.py                    # FastAPI 应用与全部路由
├── frontend/
│   ├── index.html
│   ├── styles.css
│   └── app.js
├── data/                          # 运行时自动创建
│   ├── previews/                  # 试听缓存
│   ├── outputs/                   # 成品 MP3
│   ├── tmp/                       # 任务临时分段音频
│   └── history.json               # 历史记录
├── tests/
│   ├── test_text_processor.py     # 清洗 / 切分 / 停顿编排 / 统计
│   └── test_pipeline.py           # ffmpeg 绑定 / 拼接 / docx / 真实合成
├── scripts/
│   └── smoke_http.py              # 对运行中的服务跑一遍全接口冒烟
├── requirements.txt
├── app.py                         # 一键启动入口
└── README.md
```

---

## 四、API 契约

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/` | 工作台页面 |
| `GET` | `/api/health` | 服务状态、ffmpeg 路径与来源、文档解析能力 |
| `GET` | `/api/voices` | 8 位播音员元数据 |
| `GET` | `/api/voices/{voice_id}/preview` | 试听 MP3（带本地缓存） |
| `POST` | `/api/parse-file` | 上传 `.doc/.docx/.txt/.md`，返回清洗后文本与结构信息 |
| `POST` | `/api/clean-text` | 文本智能清洗，返回清洗后文本与变更统计 |
| `POST` | `/api/mark-pauses` | 返回显式标注 `[停顿 X秒]` 的文本，便于预览微调 |
| `POST` | `/api/stats` | 文本统计（字数、段数、手动停顿数、预估时长） |
| `POST` | `/api/synthesize` | 提交合成任务，返回 `task_id` |
| `GET` | `/api/tasks/{task_id}` | 查询进度、阶段、错误、结果 |
| `POST` | `/api/tasks/{task_id}/cancel` | 取消任务 |
| `GET` | `/api/audio/{filename}` | 在线播放（支持 `Range` → 206）或 `?download=1` 下载 |
| `GET` | `/api/history` | 历史记录列表 |
| `GET` | `/api/history/{record_id}` | 单条历史详情（含原文） |
| `DELETE` | `/api/history/{record_id}` | 删除记录及对应 MP3 |

任务状态取值：`queued` / `preparing` / `synthesizing` / `merging` / `done` / `failed` / `cancelled`。

---

## 五、测试

```bash
# 单元 + 集成（真实合成用例在无网络时自动跳过，不会报红）
python -m pytest tests -q

# 对已启动的服务跑全接口冒烟
python app.py --no-browser &
python scripts/smoke_http.py
```

`tests/test_text_processor.py` 覆盖文本清洗、标题/列表识别、手动停顿 token、超长段安全切分、停顿编排与统计，并覆盖全部停顿标签语法：无参标签（`[pause]`/`[break]`/`[short pause]`/`[long pause]`/`[silence]`）、带参多格式（`[pause 1.5s]`/`[pause: 2]`/`[pause=500ms]`/`[break time="1.2s"]`/`<break time="800ms"/>`/`[停顿 500毫秒]`）、防误伤（`（暂停营业）`/`[参考附件]`/`[第一章]`/`（休息片刻）`）、清洗规范化、连续标签合并与上限。
`tests/test_pipeline.py` 覆盖 ffmpeg 绑定、静音修剪、淡入淡出、拼接顺序、`.docx` 解析、`.doc` 后端探测、文件名净化、真实 edge-tts 合成，以及含 `[停顿 2秒]`、`[pause]`+`[break]`、`<break time="1s"/>` 的端到端 MP3 渲染（可解码、时长含停顿、标签不残留）。

---

## 六、设计取舍

做这个项目时踩到并解决掉的问题，记录在这里，省得后来者重走一遍。

**1. 为什么不用 `AudioSegment.from_file` 读 MP3**

`imageio-ffmpeg` 只打包了 `ffmpeg`，没有 `ffprobe`。pydub 的 `from_file` 在探测格式时会去调 `ffprobe`，于是抛 `FileNotFoundError: [WinError 2] 系统找不到指定的文件`。解决办法是在 `backend/audio_merger.py` 里自建 `_decode_pcm()`：直接跑 ffmpeg 子进程输出 `s16le` 裸 PCM，再用 `AudioSegment(data=..., sample_width=2, frame_rate=24000, channels=1)` 构造对象，彻底绕开探测环节。

**2. 为什么必须装 `audioop-lts`**

Python 3.13 移除了标准库 `audioop`，pydub 一导入就会 `ModuleNotFoundError: No module named 'audioop'`。`audioop-lts` 是社区维护的向后移植包，已在 `requirements.txt` 里声明。

**3. 静音修剪的参数名陷阱**

pydub 的 `detect_leading_silence()` 只接受 `chunk_size`。早期代码误传 `chunk_step`，直接 `TypeError`。

**4. 数字列表 vs 多级标题的判定顺序**

`2.3.1 实现细节` 既符合「列表」也符合「多级标题」。最终把列表正则写成 `^\s*\d{1,2}\s*[.、)）]\s*(?![\d.．])\S+`，用负向断言排除后面紧跟数字的情况，先判列表还是先判标题才对得上人的直觉。

**5. 清洗时的换行合并不能太激进**

中文文档里软换行很常见，但 `A\nB` 若直接合并成 `A B` 会破坏本来就该独立成行的短标题。现在的规则是：仅当上一行非空、上一行不以句末标点结尾、且本行与上一行都不匹配严格结构模式（标题/列表编号）时才合并。

**6. 手动停顿应替换而非叠加自动停顿**

用户在标题行末尾写 `[停顿 2秒]`，意思是「这里停 2 秒」，不是「标题停顿 1 秒 + 手动 2 秒 = 3 秒」。实现上手动停顿入队前会先弹掉同一位置上的自动停顿；连续多个标签（`[pause][break]`）则合并成一段静音并受 10000ms 上限保护。

**7. 停顿标签的正则必须防误伤**

括号型停顿标签和普通正文括号长得一样。现在的正则要求括号内部**完全由**停顿关键词与可选时长参数构成，`（暂停营业）`、`[参考附件]`、`[第一章]`、`（休息片刻）` 都会被原样保留、正常朗读。

**8. 三位原定播音员已被服务端下线**

设计文档原定的晓涵、晓秋、云泽实调统一返回 `close code 1007`。项目换成了当前真实在线的晓北、晓妮、云夏，并在 `backend/config.py` 的 `RETIRED_VOICE_IDS` 里保留原 ID → 新 ID 映射，服务端若恢复只需改回槽位。

---

## 七、已知约束

- **需要联网**：edge-tts 调用微软在线语音服务，断网时合成会失败并给出中文提示。
- **`.doc` 依赖外部转换器**：本机没装 Word / LibreOffice 时无法解析旧版二进制格式，会提示另存为 `.docx`（Windows 上装了 Word 会优先用 pywin32 静默转换）。
- **试听与合成共用同一套播音员**：服务端下线的音色无论如何都发不出声，所以项目只列当前真实可用的 8 位。
- **历史记录不跨机器同步**：全部存在本地 `data/history.json`，删掉 `data/` 即清空。
- **单文件上限 20MB**：超过会返回中文提示。
- **不提供账号体系**：默认只监听 `127.0.0.1`，设计定位是本机单人使用的工作台。

---

## 许可证

MIT。可自由用于个人与商业项目，转载或二次开发请保留版权声明。

