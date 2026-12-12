# 中文语音工坊 · Doc2Audio

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![CI](https://github.com/ruY9527/doc2audio-zh-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/ruY9527/doc2audio-zh-studio/actions/workflows/ci.yml)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.11x-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![edge-tts](https://img.shields.io/badge/TTS-edge--tts-2563EB)](https://github.com/rany2/edge-tts)
[![Version](https://img.shields.io/badge/version-2.3.0-2563EB)](https://github.com/ruY9527/doc2audio-zh-studio/releases)
[![Platform](https://img.shields.io/badge/Windows%20%7C%20macOS%20%7C%20Linux%20%7C%20Docker-桌面版%20%2F%20容器-0078D4?logo=linux&logoColor=white)](#二桌面版windows--macos--linux)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](#许可证)
[![Tests](https://img.shields.io/badge/tests-370%20passed-brightgreen)](tests/)

**把中文 Word / PPT / PDF 文档、纯文本文件，或直接粘贴的文本，转换成连贯自然、不断断续续、可按结构自动停顿的中文 MP3 音频，并同步产出精准字幕。**

零构建、零外部 ffmpeg 依赖、本地一键启动的文档转语音工作台。既可以 `python app.py` 跑网页版，也能一键打包成**双击即用的桌面应用**（Windows WebView2 / macOS WKWebView / Linux GTK，无黑框、无控制台窗口），或者用 **Docker 一条命令**让全组共用一台。

- **后端**：FastAPI + edge-tts + python-docx + python-pptx + pypdf + pydub + imageio-ffmpeg
- **前端**：HTML + CSS + 原生 JavaScript，无需 Node.js / npm 构建
- **桌面壳**：pywebview（系统 WebView2）+ PyInstaller `--onedir --windowed`
- **开箱即用**：`imageio-ffmpeg` 自带 ffmpeg 二进制，不需要手动装 ffmpeg 或配置系统 PATH
- **纯本地运行**：文档与音频都在本机处理，只有语音合成调用微软在线语音服务

| 你在意的事 | 本项目怎么做 |
| :--- | :--- |
| 听感一顿一顿、忽快忽慢 | 自然段内**整段合成**，绝不按逗号切；超长段只在 `。！？` 安全切分 |
| 拼接处「啪」的爆音 | 每块先裁首尾冗余静音，再加 12ms 淡入淡出 |
| 标题、段落、列表停顿一样长 | 按语义角色分别插入，三档预设 + 可折叠精细调节 |
| 想在稿子里精确控节奏 | 支持 `[停顿 2秒]`、`[pause]`、`[break 1.5s]`、`<break time="1s"/>` 等标签 |
| 多角色对话要换声音 | `[声音:云健]` / `[女声]` / `[默认声音]`，切换处自动补 300ms 柔和换人间隙 |
| 某一段想说得慢一点、重一点 | `[语速 0.85x]` / `[语气:沉稳]` / `[强调]…[/强调]`，不污染正文 |
| 要字幕做视频配音 | 一条命令同步产出 `.srt` / `.lrc` / `.vtt`，时间轴与 MP3 毫秒级对齐 |
| PPT、PDF 也想直接念 | `.pptx` 三种提取模式（智能优先备注）+ `.pdf` 页眉页脚剔除与断行合并 |
| 十几份文档要一起转 | 批量队列最多 30 个文件，单文件失败不中断整批，完成后自动打包 `.zip` |
| 不想配环境 | `pip install -r requirements.txt` 之后 `python app.py` 即可 |
| 想让同事双击就能用 | `python scripts/build_desktop.py` 一步产出 `中文语音工坊.exe` 与绿色便携版 ZIP |

---

## 目录

- [快速开始](#一快速开始)
- [桌面版（Windows / macOS / Linux）](#二桌面版windows--macos--linux)
  - [1. 直接下载安装](#1-直接下载安装推荐给普通用户)
  - [2. 本地构建产物](#2-本地构建产物)
  - [3. 自己构建](#3-自己构建)
  - [4. 桌面版专属能力](#4-桌面版专属能力)
  - [5. 数据与日志位置](#5-数据与日志位置)
  - [6. 无黑框是怎么做到的](#6-无黑框是怎么做到的)
- [Docker / 局域网团队部署](#二五docker--局域网团队部署)
  - [1. 一键启动](#1-一键启动)
  - [2. 可选访问口令](#2-可选访问口令)
  - [3. 数据与升级](#3-数据与升级)
- [核心能力](#三核心能力)
  - [1. 防断断续续](#1-防断断续续本项目最关键的设计)
  - [2. 智能停顿 + 手动停顿](#2-智能停顿--手动停顿)
  - [3. V2 指令标签总览](#3-v2-指令标签总览多角色--局部语速语气)
  - [4. 同步精准字幕](#4-同步精准字幕srt--lrc--vtt)
  - [5. PPT / PDF 导入](#5-ppt--pdf-导入)
  - [6. 分章拆分 + 批量队列](#6-分章拆分--批量队列)
  - [7. 输入方式](#7-输入方式)
  - [8. 播音员](#8-播音员)
  - [9. 合成与交付](#9-合成与交付)
- [目录结构](#四目录结构)
- [API 契约](#五api-契约)
- [测试](#六测试)
- [设计取舍](#七设计取舍)
- [已知约束](#八已知约束)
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

想直接要桌面应用（双击即用、不带黑框、不装 Python）→ 看下一节 [Windows 桌面版](#二windows-桌面版)。

启动参数：

| 参数 | 说明 |
| :--- | :--- |
| `--host 127.0.0.1` | 监听地址，默认仅本机可访问 |
| `--port 8000` | 监听端口，被占用时自动 +1 顺延（最多试 20 个） |
| `--no-browser` | 不自动打开浏览器 |
| `--reload` | 开发模式，代码改动后自动重载 |

---

## 二、桌面版（Windows / macOS / Linux）

网页版和桌面版共用同一套后端与前端，区别只在于「谁来开窗口」：桌面版用 pywebview 起原生窗口（Windows 走 WebView2、macOS 走 WKWebView、Linux 走 WebKitGTK / Qt），网页版交给浏览器。三端代码零分叉，平台差异全部收敛在 `backend/config.py` 与 `desktop_app.py` 的适配层里。

### 1. 直接下载安装（推荐给普通用户）

打开 [Releases](https://github.com/ruY9527/doc2audio-zh-studio/releases) 页面，下载最新版本的附件：

| 文件 | 适合谁 | 说明 |
| :--- | :--- | :--- |
| `Doc2AudioStudio_v2.3.0_Setup.exe` | Windows 大多数人 | 安装向导，自动创建桌面与开始菜单快捷方式，可在「应用和功能」里正常卸载 |
| `Doc2AudioStudio_v2.3.0_Win64_Portable.zip` | Windows 想免安装 / 放 U 盘 | 解压后双击文件夹内的 `中文语音工坊.exe`，整个文件夹可整体拷走 |
| `Doc2AudioStudio_v2.3.0_macOS_arm64.dmg` | Mac（Apple Silicon） | 打开后把「中文语音工坊」拖进 Applications；首次打开若被拦下，到「系统设置 → 隐私与安全性」点「仍要打开」 |
| `Doc2AudioStudio_v2.3.0_Linux_x86_64.tar.gz` | Linux 桌面 | 解压后运行 `Doc2AudioStudio/中文语音工坊`；缺少 WebKitGTK 时自动改用系统浏览器 |
| `SHA256SUMS.txt` | 想校验完整性 | `sha256sum -c SHA256SUMS.txt` |

> Release 附件名是 ASCII。GitHub 会把附件名里的中文整段丢掉（`中文语音工坊_v2.3.0_Setup.exe` 会变成 `_v2.3.0_Setup.exe`），所以发布前统一改名。本地 `dist/` 里仍是中文名，下载后也可以随意改名，程序不依赖文件名。

首次运行 Windows 可能弹「Windows 已保护你的电脑」，点 **更多信息 → 仍要运行**（未做商业代码签名）。

### 2. 本地构建产物

自己跑过构建脚本后，产物同样可以直接用：

| 形态 | 路径 | 用法 |
| :--- | :--- | :--- |
| 目录版 | `dist/Doc2AudioStudio/` | 双击里面的 `中文语音工坊.exe`。整个文件夹可以整体拷走 |
| 绿色便携版 | `dist/中文语音工坊_v2.3.0_Win64绿色便携版.zip` | 解压到任意目录，双击 `中文语音工坊.exe` |
| 安装包 | `dist/中文语音工坊_v2.3.0_Setup.exe` | 需本机装有 Inno Setup 6 才能编出来；安装后出现在开始菜单 |
| macOS 应用包 | `dist/中文语音工坊.app` | 在 macOS 上构建产出，可直接双击或拖进 Applications |
| macOS 磁盘映像 | `dist/Doc2AudioStudio_v2.3.0_macOS_arm64.dmg` | 需 macOS 的 `hdiutil`，内含 Applications 拖拽替身 |
| Linux 目录版 | `dist/Doc2AudioStudio/中文语音工坊` | 需 `chmod +x`（构建脚本已赋 755） |
| Linux 压缩包 | `dist/Doc2AudioStudio_v2.3.0_Linux_x86_64.tar.gz` | 解压即用；装了 `appimagetool` 时还会多一个 `.AppImage` |

> 桌面版不需要安装 Python、不需要装 ffmpeg。ffmpeg 已被打进 `_internal/bin/ffmpeg`（Windows 为 `ffmpeg.exe`）。

### 3. 自己构建

```bash
python -m pip install -r requirements-desktop.txt
python scripts/build_desktop.py
```

脚本会**自动识别当前系统**（Windows / Darwin / Linux），选用对应的 spec 与打包方式：

```
# Windows
dist/Doc2AudioStudio/中文语音工坊.exe            # 主程序
dist/Doc2AudioStudio/_internal/                 # 运行时（frontend / assets / bin / certifi …）
dist/中文语音工坊_v2.3.0_Win64绿色便携版.zip     # 约 142 MB

# macOS
dist/中文语音工坊.app                            # 图标取自 assets/app.icns
dist/Doc2AudioStudio_v2.3.0_macOS_arm64.dmg

# Linux
dist/Doc2AudioStudio/中文语音工坊
dist/Doc2AudioStudio_v2.3.0_Linux_x86_64.tar.gz
```

常用参数：

| 参数 | 说明 |
| :--- | :--- |
| `--clean` | 构建前清掉 `build/work`（换了依赖或改了 spec 时用） |
| `--skip-zip` | 只出目录，不打平台分发包（本地调试最快） |
| `--pack-only` | 不重新编译，只对现有 `dist` 重打 ZIP / DMG / tar.gz |
| `--no-installer` | Windows 下不尝试编译 Inno Setup 安装包 |

构建脚本会自己完成：生成图标（`app.ico` / `app.png` / `app.icns`）→ 检查依赖 → 准备内置 `ffmpeg`（非 Windows 自动 `chmod 755`）→ PyInstaller → 校验产物结构 → 按平台封装（ZIP+Setup / DMG / tar.gz+AppImage）。

产物验证（会真的启动程序并等 `/api/health`，仅 Windows 有该脚本）：

```bash
python scripts/verify_build.py
```

源码态直接跑桌面壳（不打包，改代码即时生效）：

```bash
python desktop_app.py
```

### 4. 桌面版专属能力

| 能力 | 说明 |
| :--- | :--- |
| 原生窗口 | 1360×880 独立窗口，带应用图标，无地址栏；macOS 走 WKWebView（`cocoa`），Linux 走 GTK/Qt |
| 启动过渡页 | 浅色卡片 + 旋转动画 +「正在初始化语音引擎，请稍候」，health 就绪后平滑切主界面 |
| WebView 缺失降级 | Windows 缺 WebView2、Linux 缺 WebKitGTK/Qt 时自动改用默认浏览器打开，不报错退出 |
| 原生「另存为」 | 桌面壳内点下载弹系统保存框（pywebview 原生对话框，回退 Tk），可以选任意目录 |
| 📂 输出目录 | 顶栏按钮：Windows `explorer`、macOS `open`、Linux `xdg-open`；Docker 部署下自动隐藏 |
| 📂 定位 | 成品区、分章列表、批量队列、历史记录每条都有：`explorer /select,`、Finder `open -R`、Linux `nautilus --select` / `dbus-send`，失败退到父目录 |
| ℹ 关于 | 显示版本、运行平台、运行模式（桌面 / 源码 / Docker）、数据路径、ffmpeg 来源、`.doc` 支持情况 |
| 版本徽标 | 顶栏标题旁显示 `v2.2 桌面版`（网页模式显示 `v2.2`） |
| 单实例 | Windows 命名互斥锁 `Local\Doc2AudioZHStudio_SingleInstance_Mutex`；macOS / Linux 对 `data/.desktop.lock` 加 `fcntl.flock` 排他锁，锁文件记录 PID 与端口，再次启动直接把浏览器指向运行中的实例 |
| 端口自适应 | 从 18000 起探测 100 个端口，全占则交给系统分配，不跟 `python app.py` 抢 8000 |
| 优雅退出 | 关窗时取消进行中的任务 → 停 Uvicorn → 清理 `data/tmp` → 释放锁（Windows 关句柄 / POSIX 解锁并删锁文件） |

### 5. 数据与日志位置

| 场景 | 数据目录 |
| :--- | :--- |
| Windows 绿色便携版 | `exe 同级 /data`（整个文件夹可拷到 U 盘） |
| Windows 安装版（目录只读，如 Program Files） | `%LOCALAPPDATA%\Doc2AudioStudio\data` |
| macOS 桌面版 | `~/Library/Application Support/Doc2AudioStudio/data`（`.app` 内部只读，绝不写进去） |
| Linux 桌面版 / AppImage | `$XDG_DATA_HOME/doc2audio-zh-studio`，默认 `~/.local/share/doc2audio-zh-studio` |
| Docker 容器 | `/app/data`（由 compose 挂到宿主 `./data`） |
| 自定义 | 启动前设 `DOC2AUDIO_DATA_DIR` 环境变量（优先级最高） |
| 源码态 | 项目根 `/data` |

目录内容：

```
data/
├── outputs/    生成的 MP3
├── subtitles/  SRT / LRC / VTT
├── archives/   分章与批量任务的 ZIP
├── previews/   播音员试听缓存
├── logs/       app.log（RotatingFileHandler，2MB × 3）
├── tmp/        合成临时文件，退出时清理
└── history.json
```

### 6. 无黑框是怎么做到的

三个容易漏的点，都在代码里处理了：

1. **`sys.stdout` / `sys.stderr` 为 `None`** —— `--windowed` 打包后它们真的是 `None`，而 uvicorn 的 formatter 会调 `stream.isatty()`，直接崩。桌面入口先把它们替换成写日志的代理对象（`isatty()` 返回 `False`，`fileno()` 抛 `OSError`），再 import 后端。
2. **`subprocess` 默认会闪黑窗** —— Windows 下所有外部进程调用都带 `creationflags=subprocess.CREATE_NO_WINDOW`，统一走 `audio_merger.no_window_kwargs()` / `run_hidden()`。
3. **pydub 的 `export()` 内部自己起子进程** —— 无法传标志，导出 MP3 时会闪一下黑窗。所以 `export_mp3()` 改成自己把 PCM 通过管道喂给 ffmpeg（`-f s16le … pipe:0`），失败才回退 `audio.export()`（宁可闪一下也不丢功能）。

---

## 二·五、Docker / 局域网团队部署

适合「不想每人装一遍，让全组用同一个语音工坊」的场景。镜像基于 `python:3.12-slim`，自带系统 `ffmpeg`，只有语音合成需要外网。

### 1. 一键启动

```bash
git clone https://github.com/ruY9527/doc2audio-zh-studio.git
cd doc2audio-zh-studio
docker compose up -d --build
```

- 自己访问：<http://127.0.0.1:8000>
- 同事访问：`http://<你的内网 IP>:8000`（`ipconfig` / `ifconfig` 查一下）
- 换端口：`DOC2AUDIO_PORT=8080 docker compose up -d`

不用 compose 也可以：

```bash
docker build -t doc2audio-zh-studio:2.3.0 .
docker run -d --name doc2audio -p 8000:8000 \
  -v "$PWD/data:/app/data" \
  -e DOC2AUDIO_ACCESS_TOKEN=你的口令 \
  doc2audio-zh-studio:2.3.0
```

容器内固定 `DOC2AUDIO_DOCKER=1`、`DOC2AUDIO_HOST=0.0.0.0`、`DOC2AUDIO_DATA_DIR=/app/data`，并带有 `HEALTHCHECK`（探测 `/api/health`）。前端会据此自动隐藏「📂 输出目录」与「📂 定位」按钮 —— 这些按钮在服务器上点了也没用，直接隐藏比点了报错更省心。

### 2. 可选访问口令

默认免密，适合可信内网。想加一道门：

```bash
DOC2AUDIO_ACCESS_TOKEN=your-secret docker compose up -d
# 或在 .env 里写 DOC2AUDIO_ACCESS_TOKEN=your-secret
```

设置后浏览器首次访问会看到口令页，输对一次写入 Cookie（7 天）；也可用请求头 `X-Access-Token` 或 `?token=` 直接进入。`/api/health` 始终免密，方便容器探活与监控。

### 3. 数据与升级

- 所有用户数据都落在宿主 `./data`：音频、字幕、ZIP、读音词典、BGM 曲库、场景预设、历史记录。容器重建不丢。
- 升级：`git pull && docker compose up -d --build`
- 旧版 `.doc` 需要 LibreOffice。基础镜像没装（会让镜像大 400MB+），确需时在 Dockerfile 里追加 `apt-get install -y libreoffice-writer`，或干脆让同事先另存为 `.docx`。

---

## 三、核心能力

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

### 3. V2 指令标签总览（多角色 + 局部语速/语气）

所有指令标签都由同一个词法扫描器处理：**绝不进入正文、绝不朗读、不计字数、不破坏自然段连贯性**。切换点之前累积的文本会先作为一个 speech 块冲刷出去，所以同一角色、同一语速语气的连续正文仍然满足「≤600 字整段合成」。

**角色切换（持续生效，直到下一个同类标签或恢复默认）**

| 写法 | 效果 |
| :--- | :--- |
| `[声音:晓晓]` `[声音：云健]` `[音色:晓伊]` `[角色:云希]` `[播音员:云扬]` | 切换到指定播音员（支持中文名 / 别名 / 完整 Edge Voice ID） |
| `[voice:zh-CN-YunjianNeural]` `[voice:晓晓]` | 英文写法等价 |
| `[女声]` `[female]` | 切到默认女声（晓晓） |
| `[男声]` `[male]` | 切到默认男声（云健） |
| `[默认声音]` `[恢复声音]` `[声音:默认]` `[voice:default]` | 回到右侧面板选中的音色 |
| 行首 `晓晓：` `云健：` `女：` `男：` | 需勾选「识别对话前缀」；开启后只朗读冒号后的台词 |

角色切换处若中间没有显式停顿，自动补 **300ms** 柔和换人间隙（`VOICE_SWITCH_GAP_MS`），并叠加 12ms 淡入淡出，听感自然不突兀。

**局部语速 / 音量 / 音高 / 语气（持续生效）**

| 类别 | 写法 | 范围 |
| :--- | :--- | :--- |
| 语速 | `[语速 0.85x]` `[语速:1.2]` `[rate 0.9x]` `[慢速]` `[快速]` `[中速]` `[很慢]` `[很快]` `[恢复语速]` | 0.6 ~ 1.6（`120%` 会折算成 1.2） |
| 音量 | `[音量 +15%]` `[音量 -10%]` `[volume +20%]` `[轻声]` `[大声]` `[响亮]` `[恢复音量]` | -50% ~ +50% |
| 音高 | `[音高 +3Hz]` `[pitch -2Hz]` `[恢复音高]` | -15Hz ~ +15Hz |
| 语气 | `[语气:热情]` `[语气：沉稳]` `[语气:温柔]` `[播报]` `[恢复语气]` | 见下表 |
| 一键重置 | `[恢复默认]` `[reset]` `[重置全部]` | 音色 + 语速 + 音量 + 音高 + 语气全部回默认 |

**语气预设映射**（原生参数，不使用不稳定的 `<mstts:express-as>`）

| 语气 | 语速 | 音量 | 音高 |
| :--- | ---: | ---: | ---: |
| 热情 / 欢快 | ×1.06 | +10% | +3Hz |
| 沉稳 / 严肃 | ×0.92 | +5% | -3Hz |
| 温柔 / 舒缓 | ×0.90 | -5% | +1Hz |
| 播报 / 新闻 | ×1.03 | +8% | +0Hz |
| 默认 / 标准 | ×1.00 | 0 | 0 |

**包裹型（只作用于中间那段文字）**

| 写法 | 效果 |
| :--- | :--- |
| `[强调]这段要重读[/强调]` | ×0.92、+12%、+2Hz，结束后恢复 |
| `[轻声]这句小声说[/轻声]` | ×0.94、-15%，结束后恢复 |

括号兼容 `[ ]`、`［ ］`、`【 】`；**刻意不支持圆括号**，因为中文正文里「（强调）」「（轻声）」常是普通注释，强行解析会误伤。

### 4. 同步精准字幕（`.srt` / `.lrc` / `.vtt`）

- **采集**：流式合成时同步收集 edge-tts 的 `WordBoundary` / `SentenceBoundary` 事件，记录 `offset` 与 `duration`（100ns → ms）。若服务端没返回边界事件，自动降级为「按标点切句 + 按字符比例分配时间」。
- **时间轴对齐**：拼接阶段维护全局游标 `cursor_ms`，每块先裁首尾静音再累加，块内事件减去被裁掉的头部时长后整体偏移到游标位置——所以字幕与最终 MP3 **毫秒级严丝合缝**（实测末条结束时间与 MP3 总时长完全相等）。
- **智能断行**：单条 16~22 个中文字（硬上限 26），优先在 `，。！？；：、` 与词边界断开，不拆完整词，剔除尾部孤立标点，相邻两条绝不重叠。
- **三种格式**：`00:00:01,200 --> 00:00:04,850`（SRT）、`[00:01.20]文本`（LRC）、`WEBVTT` + `00:00:01.200 --> 00:00:04.850`（VTT）。
- **前端**：右侧「同步生成字幕」默认开启；播放器旁「⬇ 下载字幕」带三格式下拉；播放时按时间轴高亮当前字幕行。删除历史记录会同步清理字幕文件。

### 5. PPT / PDF 导入

**`.pptx` 三种提取模式**（上传后自动出现模式选择器）

| 模式 | 行为 |
| :--- | :--- |
| `smart`（默认） | 该页有非空备注 → 读备注；没有备注 → 读标题 + 正文 |
| `notes_only` | 只读备注，适合「演讲稿写在备注里」的场景 |
| `slides_and_notes` | 正文 + 备注都读，适合自学复习 |

- 每页标题按 heading 处理（停顿更长），页内正文按自然段处理
- 每页结束自动插入翻页停顿，默认 `[停顿 1.5秒]`，可通过 `slide_pause_ms` 调 0~5000ms
- 自动跳过纯页码文本框（`1`、`- 3 -`、`第 2 页`）与空占位符

**`.pdf` 正文提取**

- ≥3 页时统计每页**首行与末行**，同一 ≤40 字短行在超过 50% 页面重复 → 判为页眉页脚并剔除
- 独立页码行（`- 3 -`、`第 2 页`、`3 / 10`）单独过滤
- PDF 的硬换行接入 `clean_text()` 的段内合并，不会把一句话拆成好几段
- 有效字符几乎为 0 时返回 HTTP 400：「未在 PDF 中提取到可复制文字，该文件可能是纯图片扫描版 PDF。请先用 OCR 工具识别成文字，或改用 .docx / .txt 上传。」

### 6. 分章拆分 + 批量队列

**分章拆分**（右侧复选框，默认关闭）

- 按 Heading 1 或 `第X章/篇/部`、`一、` 形式的一级标题划分章节
- 首个一级标题之前的内容自动归为 `00_前言`
- 输出 `01_第一章_项目背景.mp3` / `02_第二章_…….mp3` + 同名 `.srt/.lrc/.vtt`，并打包 `{原文件名}_分章音频.zip`
- 不足 2 个一级标题时自动回退单文件并给出温和提示
- 前端切换为分章列表视图，每章独立试听/下载，顶部「📦 一键打包下载全部 (.zip)」

**批量队列**（顶部「批量转换」Tab）

- 多文件拖拽（单批上限 30 个），表格实时显示文件名、格式徽标、解析字数、状态、操作
- 右侧复用播音员、语速、停顿节奏、字幕开关作为统一模板
- 后端 2 路并发（避免微软限流）执行：解析 → 清洗 → 合成 → 字幕
- **单文件失败不中断整批**，失败行可单独重试
- 全部结束后自动打包 `批量音频_MMDD_HHMM.zip`，也支持中途取消

### 7. 输入方式

| 类型 | 说明 |
| :--- | :--- |
| `.docx` | python-docx 解析，保留标题/列表样式，表格按行用中文标点串成自然句 |
| `.doc` | Windows 优先用本机 Word（pywin32）静默转换；否则找 LibreOffice；两者都没有会返回中文提示，让你另存为 `.docx` |
| `.pptx` | python-pptx 解析，三种提取模式 + 自动翻页停顿 |
| `.pdf` | pypdf 提取正文，页眉页脚剔除 + 硬换行合并 + 扫描件友好提示 |
| `.txt` / `.md` | UTF-8 / GB18030 自动探测；Markdown 的 `#` 标题、`- ` 列表会被识别 |
| 直接输入 | 完全不传文件也可以，直接在文本框写或粘贴 |

单文件上限 20MB。

### 8. 播音员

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

### 9. 合成与交付

- 受控并发（默认 4 路）+ 每段最多 3 次指数退避重试
- 每段按自己的 `voice_id` / `rate` / `volume` / `pitch` 独立合成，多角色混读天然支持
- 实时进度（排队 → 清洗 → 合成第 N/M 段 → 拼接 → 字幕 → 完成），可随时取消
- 内嵌播放器支持 1x / 1.25x / 1.5x 与进度拖动（后端实现了 HTTP Range 206）
- 一键下载 MP3，文件名自动过滤非法字符
- 历史记录抽屉：试听 / 下载 / 字幕三格式 / ZIP / 载入原文继续编辑 / 删除（删记录同时删音频与字幕），刷新页面保留，默认最多 30 条

---

## 四、目录结构

```text
doc2audio-zh-studio/
├── .github/workflows/
│   ├── ci.yml                     # GitHub Actions：语法检查 / 四版本矩阵测试 / Windows / 联网冒烟
│   └── release.yml                # 打 v* 标签自动构建并发布安装包与绿色便携版
├── plan/                          # 详细设计与开发方案（V1 + V2 + 桌面版）
├── assets/                        # 应用图标（app.ico 多尺寸 / app.png 预览），同时接管 /favicon.ico
├── bin/                           # 内置 ffmpeg.exe（构建时自动从 imageio-ffmpeg 复制，不入库）
├── build/
│   ├── doc2audio.spec             # PyInstaller 配置（onedir + windowed）
│   └── installer.iss              # Inno Setup 简体中文安装包脚本
├── backend/
│   ├── __init__.py
│   ├── config.py                  # 播音员、停顿、语速/音量/音高/语气预设、路径分层与常量
│   ├── doc_parser.py              # .docx / .doc / .pptx / .pdf / .txt / .md 解析
│   ├── text_processor.py          # 清洗、指令标签解析、语义切分、停顿编排、分章
│   ├── tts_engine.py              # edge-tts 并发合成、重试、边界事件采集、试听缓存
│   ├── audio_merger.py            # 静音、修剪、淡入淡出、全局时间轴、无黑框 MP3 导出
│   ├── subtitle_generator.py      # 字幕断行、时间分配、.srt/.lrc/.vtt 输出
│   ├── task_manager.py            # 任务状态、进度、取消、分章、批量队列、历史记录
│   └── main.py                    # FastAPI 应用、全部路由、桌面专属接口
├── frontend/
│   ├── index.html
│   ├── styles.css
│   └── app.js
├── data/                          # 运行时自动创建
│   ├── previews/                  # 试听缓存
│   ├── outputs/                   # 成品 MP3
│   ├── subtitles/                 # 字幕 .srt / .lrc / .vtt
│   ├── archives/                  # 分章与批量 .zip
│   ├── logs/                      # 桌面版运行日志
│   ├── tmp/                       # 任务临时分段音频
│   └── history.json               # 历史记录
├── tests/
│   ├── test_text_processor.py     # 清洗 / 切分 / 停顿编排 / 统计
│   ├── test_pipeline.py           # ffmpeg 绑定 / 拼接 / docx / 真实合成
│   ├── test_v2_features.py        # 指令标签 / 分章 / 字幕 / PPT / PDF / 批量
│   └── test_desktop_packaging.py  # 路径分层 / 无黑框标志 / 桌面 API / 单实例 / 打包配置
├── scripts/
│   ├── ci_check.py                # 不联网、不落盘的环境与接线自检（CI 首步）
│   ├── smoke_http.py              # 对运行中的服务跑一遍全接口冒烟（含 V2 能力）
│   ├── generate_icon.py           # 用 Pillow 画多尺寸图标
│   ├── build_desktop.py           # 一键打包桌面版（图标 → PyInstaller → ZIP → Setup）
│   └── verify_build.py            # 验证打包产物结构，并真的启动 exe 做健康检查
├── desktop_app.py                 # 桌面版入口：单实例 + 端口探测 + pywebview + 优雅退出
├── requirements.txt               # 运行依赖
├── requirements-dev.txt           # 开发与 CI 额外依赖（pymupdf）
├── requirements-desktop.txt       # 桌面版与打包额外依赖（pywebview / pyinstaller / pillow / certifi）
├── pytest.ini
├── app.py                         # 网页版一键启动入口
└── README.md
```

---

## 五、API 契约

### V1 基础接口

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/` | 工作台页面 |
| `GET` | `/api/health` | 服务状态、ffmpeg 路径与来源、文档解析能力、V2 特性开关 |
| `GET` | `/api/voices` | 8 位播音员元数据 |
| `GET` | `/api/voices/{voice_id}/preview` | 试听 MP3（带本地缓存） |
| `POST` | `/api/parse-file` | 上传文档，返回清洗后文本与结构信息 |
| `POST` | `/api/clean-text` | 文本智能清洗，返回清洗后文本与变更统计 |
| `POST` | `/api/mark-pauses` | 返回显式标注 `[停顿 X秒]` 的文本，便于预览微调 |
| `POST` | `/api/stats` | 文本统计（字数、段数、手动停顿数、涉及角色数、章节数、预估时长） |
| `POST` | `/api/synthesize` | 提交合成任务，返回 `task_id` |
| `GET` | `/api/tasks/{task_id}` | 查询进度、阶段、错误、结果（含 `subtitles` / `chapters` / `zip_url`） |
| `POST` | `/api/tasks/{task_id}/cancel` | 取消任务 |
| `GET` | `/api/audio/{filename}` | 在线播放（支持 `Range` → 206）或 `?download=1` 下载 |
| `GET` | `/api/history` | 历史记录列表 |
| `GET` | `/api/history/{record_id}` | 单条历史详情（含原文） |
| `DELETE` | `/api/history/{record_id}` | 删除记录及对应 MP3 / 字幕 / ZIP |

### V2 新增接口

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/subtitles/{filename}` | 下载或预览 `.srt` / `.lrc` / `.vtt`（UTF-8 + 正确 Content-Type） |
| `GET` | `/api/archives/{filename}` | 下载分章或批量 `.zip` |
| `POST` | `/api/batch/upload` | 批量上传多文档，返回每文件 `item_id`、文本摘要、字数、状态 |
| `POST` | `/api/batch/start` | 启动批量队列（共用参数），返回 `batch_id` |
| `GET` | `/api/batch/{batch_id}` | 总进度、每文件子状态、单文件下载链接、整批 `zip_url` |
| `POST` | `/api/batch/{batch_id}/cancel` | 取消未完成批量任务 |
| `POST` | `/api/batch/{batch_id}/retry/{item_id}` | 重试单个失败文件 |

### 扩展参数

`POST /api/parse-file`（multipart）

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `file` | file | `.docx / .doc / .pptx / .pdf / .txt / .md` |
| `pptx_mode` | str | `smart`（默认）/ `notes_only` / `slides_and_notes` |
| `slide_pause_ms` | int | 翻页停顿，0~5000，默认 1500 |

`POST /api/synthesize`（JSON，新增字段全部有默认值，旧调用零改动）

| 字段 | 类型 | 默认 | 说明 |
| :--- | :--- | :--- | :--- |
| `text` / `voice_id` / `rate` / `auto_pause` / `pause_preset` / `pause_profile` / `filename` | — | — | V1 原有字段 |
| `generate_subtitles` | bool | `true` | 是否同步生成字幕三格式 |
| `split_by_chapter` | bool | `false` | 是否按一级标题拆分多文件并打包 ZIP |
| `parse_dialogue_prefix` | bool | `false` | 是否识别行首 `晓晓：` / `女：` 角色前缀 |

任务状态取值：`queued` / `preparing` / `synthesizing` / `merging` / `subtitling` / `done` / `failed` / `cancelled`。

---

## 六、测试

```bash
# 单元 + 集成（真实合成用例在无网络时自动跳过，不会报红）
python -m pytest tests -q          # 305 passed

# 强制跳过 / 强制运行真实合成用例（CI 与离线环境用）
DOC2AUDIO_LIVE=0 python -m pytest tests -q    # 298 passed, 7 skipped
DOC2AUDIO_LIVE=1 python -m pytest tests -q    # 305 passed

# 不联网、不落盘的环境自检（依赖 / ffmpeg / 配置 / 算法 / 接口 / 前端）
python scripts/ci_check.py         # 11 项全 PASS

# 对已启动的服务跑全接口冒烟（V1 + V2 全部能力）
python app.py --no-browser
python scripts/smoke_http.py       # 44 项全 PASS

# 打包产物验证（结构 + 真的启动 exe 等 /api/health）
python scripts/verify_build.py     # 20 项全 PASS
```

覆盖范围：

- `tests/test_text_processor.py` — 清洗、标题/列表识别、停顿标签 33 种写法、超长段切分、停顿编排、统计
- `tests/test_pipeline.py` — ffmpeg 绑定、`_decode_pcm`、首尾修剪、淡入淡出、拼接顺序、真实 MP3 合成、`[pause]`/`[break]` 端到端
- `tests/test_v2_features.py` — 角色标签 8 种别名 + 性别快捷 + 恢复默认 + 换人间隙、语速/音量/音高/语气 + 包裹 + 一键重置、对话前缀、六字段 Segment、分章切分、字幕断行与三格式、动态生成 `.pptx` 三模式解析、动态生成 `.pdf` 页眉剔除、批量队列
- `tests/test_desktop_packaging.py` — 资源/数据目录分层、`DOC2AUDIO_DATA_DIR` 覆盖、`_dir_writable`、`CREATE_NO_WINDOW` 标志透传（含 `doc_parser` 调 LibreOffice）、`bundled` 优先于 `imageio-ffmpeg`、无黑框 MP3 导出、三个桌面 API、路径穿越拦截、单实例互斥、端口探测、spec/iss/图标/前端钩子
- `scripts/ci_check.py` — 不装服务也能跑的 11 项自检：模块导入、`audioop`、内绑 ffmpeg 可执行、播音员配置、配置常量、多角色/语气解析、防断续底线、字幕三格式、文档后缀、HTTP 接口、前端资源体积

`tests/test_text_processor.py` 覆盖文本清洗、标题/列表识别、手动停顿 token、超长段安全切分、停顿编排与统计，并覆盖全部停顿标签语法：无参标签（`[pause]`/`[break]`/`[short pause]`/`[long pause]`/`[silence]`）、带参多格式（`[pause 1.5s]`/`[pause: 2]`/`[pause=500ms]`/`[break time="1.2s"]`/`<break time="800ms"/>`/`[停顿 500毫秒]`）、防误伤（`（暂停营业）`/`[参考附件]`/`[第一章]`/`（休息片刻）`）、清洗规范化、连续标签合并与上限。
`tests/test_pipeline.py` 覆盖 ffmpeg 绑定、静音修剪、淡入淡出、拼接顺序、`.docx` 解析、`.doc` 后端探测、文件名净化、真实 edge-tts 合成，以及含 `[停顿 2秒]`、`[pause]`+`[break]`、`<break time="1s"/>` 的端到端 MP3 渲染（可解码、时长含停顿、标签不残留）。

### 持续集成

`.github/workflows/ci.yml` 在每次推送与 PR 时跑四组任务：

| 任务 | 触发 | 内容 |
| :--- | :--- | :--- |
| `lint` | push / PR / 手动 | `compileall` 全量语法检查、`node --check` 前端 JS、前端资源完整性、仓库卫生（禁提交运行时产物、必须有 `.gitkeep`） |
| `test` | push / PR / 手动 | Python 3.10 / 3.11 / 3.12 / 3.13 四版本矩阵，Ubuntu，离线模式（`DOC2AUDIO_LIVE=0`）：`ci_check.py` + 全量 pytest |
| `test-windows` | push / PR / 手动 | Windows + Python 3.13，验证内绑 ffmpeg 的进程调用、路径与中文编码 |
| `smoke-live` | 仅手动 `workflow_dispatch` | 起真实服务 + 真调微软语音服务，跑 44 项 HTTP 冒烟与真实合成用例（`continue-on-error`，不阻塞主分支） |

本地等价复现：

```bash
python -m compileall -q backend app.py scripts tests
node --check frontend/app.js
DOC2AUDIO_LIVE=0 python scripts/ci_check.py
DOC2AUDIO_LIVE=0 python -m pytest tests -q
```

开发与 CI 需要的额外依赖单独放在 `requirements-dev.txt`（`pymupdf` 只用于测试里动态构造 PDF 样例，运行时 PDF 提取走 `pypdf`）：

```bash
python -m pip install -r requirements-dev.txt
```

### 自动发布

`.github/workflows/release.yml` 负责三端构建与发布，全程由 GitHub 自己的 `GITHUB_TOKEN` 完成，本地不需要任何 API 凭证：

```bash
git tag -a v2.3.0 -m "中文语音工坊 · Doc2Audio v2.3.0"
git push origin v2.3.0
```

推送 `v*` 形式的标签后，三端并行跑，最后统一发布：

| Job | Runner | 产物 |
| :--- | :--- | :--- |
| `build-windows` | `windows-latest` | `Doc2AudioStudio_v{ver}_Win64_Portable.zip` + `Doc2AudioStudio_v{ver}_Setup.exe` |
| `build-macos` | `macos-latest`（Apple Silicon） | `Doc2AudioStudio_v{ver}_macOS_arm64.dmg` |
| `build-linux` | `ubuntu-latest` | `Doc2AudioStudio_v{ver}_Linux_x86_64.tar.gz`（装了 `appimagetool` 时另出 `.AppImage`） |
| `publish-release` | `ubuntu-latest` | 汇总三端附件 + `SHA256SUMS.txt` 一次性发布 |

每个构建 job 都先跑 `scripts/ci_check.py` 与全量 `pytest`（`DOC2AUDIO_LIVE=0`，真实合成用例自动跳过），再执行 `python scripts/build_desktop.py`；脚本按 runner 的操作系统自动选 spec 与封装方式，因此同一份 workflow 不需要平台分支。所有测试与构建调用的 ffmpeg 都来自 `audio_merger.ensure_ffmpeg()`，脚本里没有任何硬编码的本地路径。

`publish-release` 会先 `gh release delete <tag> --yes --cleanup-tag=false` 清掉同名旧 Release（否则 `softprops/action-gh-release` 会复用并保留旧附件），再上传 ASCII 命名的新附件与校验文件。三端的 Actions Artifact 也会保留 30 天。

也可以在 Actions 页面手动触发，填入一个已存在的标签名。


---

## 七、设计取舍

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

**9. 指令标签为什么不用圆括号**

`[声音:云健]` 这类标签必须能和正文区分开。圆括号在中文正文里承载了大量普通注释（「（强调）」「（轻声）」「（暂停营业）」），一旦纳入标签语法就会大面积误伤。所以指令标签只认 `[ ]`、`［ ］`、`【 】` 三种方括号，圆括号永远当正文。停顿标签因为语义更明确（必须完全由停顿关键词构成），额外兼容了圆括号。

**10. 为什么放弃 `<mstts:express-as>` 情绪标签**

微软的情绪风格标签在不同音色上支持度不一致，常常静默失效或直接报错，用户完全无法预期。改成「原生参数精准控制 + 语义化语气预设映射」：`[语气:沉稳]` 实际被翻译成 `rate ×0.92 / volume +5% / pitch -3Hz` 三个确定参数，跨音色行为一致，也方便测试断言。

**11. 切换音色为什么必须先冲刷文本**

如果 `[声音:云健]` 出现在一段话中间，直接把整段用新音色合成会导致前半句也用新音色。词法扫描器遇到切换标签时，先把已累积的文本作为一个 speech 块冲刷出去（携带旧上下文），再更新上下文继续累积——这样既保证角色正确，又保证同上下文连续文本仍然可以 ≤600 字整段合成。

**12. 字幕时间轴必须与裁剪后的音频对齐**

字幕时间来自 edge-tts 的原始边界事件，但音频拼接前会裁掉每块首尾的冗余静音。如果直接用原始 offset，字幕会整体提前。做法是 `trim_segment()` 返回被裁掉的头部毫秒数，字幕事件统一 `offset - head_cut` 后再加上全局游标 `cursor_ms`；游标只在真正写入音频后才推进，所以每一块的字幕都落在它在成品 MP3 里的真实位置。

**13. PDF 页眉页脚只扫首行与末行**

初版把每页前两行都当候选，结果 3 页 PDF 里「每页第二个正文行」被误判成重复页眉剔掉了。改成只看 `{lines[0], lines[-1]}` 后准确率明显提升：页眉页脚天然只出现在这两处，正文行不会因为格式整齐而被误杀。

**14. `SynthesisResult` 为什么要伪装成 `Path`**

V2 需要从合成结果里带出边界事件，所以 `synthesize_to_file()` 的返回值从 `Path` 变成了 `SynthesisResult`。这会让 V1 里所有 `dest.exists()`、`dest.stat().st_size`、直接传给 `build_track()` 的代码全部崩掉。解决办法是给 `SynthesisResult` 实现 `__fspath__ / __str__ / exists() / stat() / name / stem / suffix`，鸭子类型层面完全等价于 `Path`，V1 的 158 个测试一行不改继续通过。

**15. 用 `asyncio.wait_for` 而不是 `asyncio.timeout`**

`asyncio.timeout` 是 Python 3.11 才有的上下文管理器。项目要支持到 3.10，`check_service()` 里的服务探测于是包了一层 `_probe_audio()` 协程，再用 `asyncio.wait_for(_probe_audio(), timeout=...)` 施加超时——语义一致，3.10 也能跑。这条约束由 CI 的四版本矩阵守着。

**16. `audioop-lts` 为什么要带环境标记**

`audioop-lts` 全部版本都是 `requires_python >=3.13`，只发 cp313/cp314 轮子。直接无条件写进 `requirements.txt`，Python 3.10/3.11/3.12 上会 `pip install` 直接失败——因为那三个版本的标准库自带 `audioop`，根本不需要这个包。所以写成 `audioop-lts>=0.2.1; python_version >= "3.13"`，让 pip 自己按版本挑。

**17. 离线 CI 靠 `DOC2AUDIO_LIVE` 秒级判定**

真实合成用例原本靠一次 10 秒超时的网络探测决定是否跳过，在无网 CI 上会白白等满 10 秒（× 四个 Python 版本）。现在 `_has_network()` 先读 `DOC2AUDIO_LIVE`：`0`/`off`/`false` 直接跳过、`1`/`on`/`true` 直接运行，只有变量为空时才真的去探测。CI 的 `test` 与 `test-windows` 任务固定传 `0`，手动触发的 `smoke-live` 任务传 `1`，本地不设变量时行为与以前完全一致。

**18. 资源目录与数据目录必须分开**

`--onedir` 打包后，程序文件落在 `_internal/`（`sys._MEIPASS`），而用户数据要写在可写位置。如果把两者混在一起，装到 `Program Files` 时会因为目录只读而整片崩掉。所以 `config.py` 拆成 `RESOURCE_DIR`（只读资源：frontend / assets / bin / certifi）与 `DATA_DIR`（可写数据），后者按 `DOC2AUDIO_DATA_DIR` → exe 同级可写 → `%LOCALAPPDATA%` 的顺序逐级回退，并把选中的模式记成 `portable` / `installed` / `dev` 显示在「关于」里。

**19. 为什么必须自己导出 MP3，而不是调 `audio.export()`**

pydub 的 `export()` 内部会 `subprocess.Popen` 起 ffmpeg，无法传 `creationflags`，于是窗口化程序里每导出一次就闪一个黑框。改成 `export_mp3()` 自己把裸 PCM 从 stdin 喂给 ffmpeg（`-f s16le -ar 24000 -ac 1 -i pipe:0 -codec:a libmp3lame`），整条链路零窗口弹出。保留 `audio.export()` 作为失败兜底——宁可闪一下黑框也不能丢功能。

**20. `ensure_ffmpeg()` 的 `global` 漏写会静默失效**

`ensure_ffmpeg()` 里给 `_FFMPEG_SOURCE` 赋值却没写进 `global` 声明，于是它变成了局部变量，`ffmpeg_source()` 永远返回初始值 `"imageio-ffmpeg"`。功能不受影响（`AudioSegment.converter` 确实指向内置 ffmpeg），但 `/api/health` 与「关于」会显示错误的来源。这个 bug 是被 `test_bundled_ffmpeg_preferred` 抓出来的——**凡是模块级可变量在函数内赋值，测试必须断言它的对外可见结果，而不只是断言返回值**。

**21. `.gitignore` 的负向规则无法穿透被排除的父目录**

一开始写的是 `build/`，结果 `!build/doc2audio.spec` 完全不生效：git 的规则是「父目录被排除后，子路径的否定规则一律忽略」。改成 `build/*`（排除内容但保留目录本身可遍历）后，`!build/doc2audio.spec` 与 `!build/installer.iss` 才真正放行。同理 `bin/*` + `!bin/.gitkeep` 只让占位文件入库，100MB 的 `ffmpeg.exe` 留在本地由构建脚本自动复制。

**22. Release 附件名必须是 ASCII**

第一次发布 Release 时，`中文语音工坊_v2.0.0_Setup.exe` 在页面上变成了 `_v2.0.0_Setup.exe`、`中文语音工坊_v2.0.0_Win64绿色便携版.zip` 变成了 `_v2.0.0_Win64.zip`——GitHub 会把附件名的非 ASCII 段整段丢弃，只留下 `_` 与后面的 ASCII 部分，而且**不会报错**。所以 workflow 在发布前先用 pwsh `Move-Item` 重命名成 `Doc2AudioStudio_v2.0.0_Setup.exe` / `Doc2AudioStudio_v2.0.0_Win64_Portable.zip`，本地 `dist/` 仍保留中文名。另一个细节：同名 Release 已存在时 `softprops/action-gh-release` 会复用并保留旧附件，因此发布前先 `gh release delete <tag> --yes --cleanup-tag=false` 清一遍，避免新旧附件混杂。

**23. 跨平台断言不能用「看起来像绝对路径」的字符串**

`Path("C:/Windows/win.ini")` 在 Linux 上不是绝对路径，`.resolve()` 会拼到当前工作目录（也就是仓库内部），于是「外部路径应被拒」的断言恰好反了。这个坑只在 GitHub 的 Ubuntu runner 上暴露，本地 Windows 全绿。凡是判断「某路径在允许目录之外」的测试，一律用 `tmp_path` 造真实路径，不要硬编码系统路径。

---

## 八、已知约束

- **需要联网**：edge-tts 调用微软在线语音服务，断网时合成会失败并给出中文提示。
- **`.doc` 依赖外部转换器**：本机没装 Word / LibreOffice 时无法解析旧版二进制格式，会提示另存为 `.docx`（Windows 上装了 Word 会优先用 pywin32 静默转换）。
- **扫描版 PDF 无法提取**：`.pdf` 走的是 pypdf 文本层，纯图片扫描件会返回 400 并提示先做 OCR。
- **试听与合成共用同一套播音员**：服务端下线的音色无论如何都发不出声，所以项目只列当前真实可用的 8 位。
- **字幕时间戳精度受服务端影响**：边界事件正常时约 ±50ms；服务端不返回边界事件时降级为按字符比例分配，长句会有轻微漂移。
- **批量队列是内存态**：进程重启后未完成的批次与暂存上传文件会丢失，需要重新上传。
- **历史记录不跨机器同步**：全部存在本地 `data/history.json`，删掉 `data/` 即清空。
- **单文件上限 20MB、单批最多 30 个文件**：超过会返回中文提示。
- **不提供账号体系**：默认只监听 `127.0.0.1`，设计定位是本机单人使用的工作台。
- **`.doc` 解析在 CI 上测的是「探测形状」而非「真转换」**：GitHub Actions 的 runner 没装 Word / LibreOffice，`detect_doc_backend()` 会如实报告 `available: false`；真转换只在装了转换器的机器上验证。
- **联网冒烟不阻塞主分支**：微软语音服务会限流与抖动，`smoke-live` 任务因此只在手动触发时运行且带 `continue-on-error`，红不红看日志判断。
- **桌面版只出 Windows 产物**：`desktop_app.py` 在 macOS / Linux 上能跑（pywebview 走 GTK/Qt），但 `build_desktop.py` 的 spec 与 `installer.iss` 只针对 Windows。
- **桌面版未做代码签名**：首次运行会有 SmartScreen 提示，点「更多信息 → 仍要运行」即可。
- **安装包需要 Inno Setup**：机器上没有 `ISCC.exe` 时构建脚本会跳过 `Setup.exe`，绿色便携版不受影响。
- **原生产物体积约 398MB**：主要是内置 ffmpeg（100MB）与 PyInstaller 收集的运行时；便携版 ZIP 压缩后约 142MB。

---

## 许可证

MIT。可自由用于个人与商业项目，转载或二次开发请保留版权声明。

