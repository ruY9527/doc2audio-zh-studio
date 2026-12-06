# Doc2Audio ZH Studio Windows 桌面版打包与应用化详细设计方案

- **文档日期**：2026-12-06
- **所属项目**：`doc2audio-zh-studio`
- **交付目标**：在完全保留现有 Web 源码运行能力（`python app.py`）和 V1.0/V2.0 全部功能的前提下，迭代出**免安装、无黑框、双击即用、自带图标与原生窗口**的 Windows 桌面应用，提供：
  1. **绿色便携版**（`PyInstaller --onedir` 打包目录 + `.zip` 便携压缩包，解压双击 `中文语音工坊.exe` 秒开）；
  2. **标准 Windows 安装包脚本**（`Inno Setup` `.iss` 脚本，支持标准安装向导、桌面快捷方式与正规卸载）。
- **目标运行环境**：Windows 10 / Windows 11（64位），无需安装 Python、无需安装 ffmpeg、无需独立显卡。

---

## 一、 桌面化架构选型与设计原则

### 1.1 为什么选择 `pywebview` + `PyInstaller`（而非 Electron）
- 现有前端为纯原生 `HTML5 + CSS3 + Vanilla JS`，后端为轻量 `FastAPI`；
- **`pywebview`** 在 Windows 10/11 上直接复用系统内置的 **Microsoft Edge WebView2** 渲染引擎，打包后整包体积仅约 **60 ~ 90 MB**（含 Python 运行时与内置 `ffmpeg.exe`），启动速度快、内存占用远低于 Electron；
- **双保险降级策略**：启动时优先创建 `pywebview` 原生桌面窗口；若极少数精简版 Windows 未安装 WebView2 运行时（或初始化异常），自动无缝降级为“后台静默启动本地服务 + 打开系统默认浏览器”，并弹出清晰引导提示，确保 100% 可用。

### 1.2 桌面化后的整体运行链路
```text
用户双击「中文语音工坊.exe」
  ├─ 1. 初始化路径（只读资源目录 RESOURCE_DIR / 可写数据目录 DATA_DIR / 滚动日志）
  ├─ 2. Windows 互斥锁单实例检测（若已运行，弹窗提示或置顶已有窗口并退出新实例）
  ├─ 3. 自动探测本地空闲端口（默认从 18000 向上探测）
  ├─ 4. 后台线程启动 Uvicorn(backend.main.app)（禁用颜色输出，日志写入 data/logs/app.log）
  ├─ 5. 立即打开 pywebview 桌面窗口，先展示轻量内置「启动过渡页」（告别白屏）
  ├─ 6. 轮询 http://127.0.0.1:<port>/api/health 就绪后平滑跳转主工作台
  └─ 7. 用户关闭窗口 → 取消活跃任务 → 清理 data/tmp → 优雅关闭 Uvicorn → 释放互斥锁退出
```

---

## 二、 核心工程改造与 Windows 无黑框避坑细节

### 2.1 只读资源目录与可写数据目录分离（`backend/config.py`）
打包为 `.exe` 后，源码目录不复存在，且当应用通过安装包安装到 `C:\Program Files\` 时程序目录是**只读**的，必须将路径抽象为两层：

1. **只读资源目录 `RESOURCE_DIR`**：
   - 若处于 PyInstaller 打包态（`getattr(sys, "frozen", False)`）：`RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))`；
   - 若处于源码运行态：`RESOURCE_DIR = Path(__file__).resolve().parent.parent`；
   - `FRONTEND_DIR = RESOURCE_DIR / "frontend"`、`ASSETS_DIR = RESOURCE_DIR / "assets"`。
2. **可写用户数据目录 `DATA_DIR`**：
   - 优先读取环境变量 `DOC2AUDIO_DATA_DIR`（方便测试或高级用户自定义）；
   - 若处于打包态：
     - 检测 `Path(sys.executable).resolve().parent` 是否可写（尝试创建/写入探测）：
       - **可写**（绿色便携版，如解压在桌面或 D 盘）：使用 `exe_dir / "data"`，实现“拷走文件夹历史记录跟着走”；
       - **不可写**（安装到 `C:\Program Files`）：自动切换到 `%LOCALAPPDATA%\Doc2AudioStudio\data`；
   - 若处于源码运行态：保持原有 `BASE_DIR / "data"` 不变。
3. **新增日志目录**：
   - `LOGS_DIR = DATA_DIR / "logs"`（使用 `RotatingFileHandler`，单文件上限 2MB，保留 3 份，避免长期使用撑爆磁盘）。
4. **运行模式标识**：
   - 新增 `IS_FROZEN = getattr(sys, "frozen", False)` 与 `APP_VERSION = "2.0.0"`，通过 `/api/health` 与 `/api/desktop/info` 透传给前端。

### 2.2 彻底消除 `--noconsole` 模式下的两大高频崩溃与黑框闪烁
1. **修复 `sys.stdout` / `sys.stderr` 为 `None` 的崩溃**：
   - PyInstaller 使用 `--windowed`（无黑框）时，Windows 下 `sys.stdout` 和 `sys.stderr` 为 `None`，`uvicorn` 默认日志格式化器调用 `stream.isatty()` 会直接抛 `AttributeError` 导致服务起不来！
   - **解决方案**：在 `desktop_app.py` 入口最顶部（import uvicorn 之前），检测若 `sys.stdout is None` 或 `sys.stderr is None`，立即重定向到安全的日志写入流（写入 `data/logs/app.log`），并在启动 Uvicorn 时显式传 `log_config=None` 或自定义纯文件/无 TTY 依赖的 logging 配置，且 `use_colors=False`。
2. **消除子进程（`ffmpeg` / `soffice`）疯狂闪黑框**：
   - 在 Windows 无黑框 GUI 进程中，任何 `subprocess.run()` / `subprocess.Popen()` 若未设置 `creationflags`，每次执行都会弹出并闪退一个黑色 cmd 窗口（音频拼接几十段就会狂闪几十次）。
   - **解决方案**：
     - 在 `backend/audio_merger.py` 的 `_decode_pcm()` 以及导出 MP3 的所有 `subprocess` 调用中，Windows 下统一传入 `creationflags=subprocess.CREATE_NO_WINDOW`；
     - 注意：`pydub.AudioSegment.export()` 内部也会调用 `subprocess.Popen(ffmpeg ...)`，为避免 pydub 导出时闪黑框，可在 `audio_merger.py` 中直接用带 `CREATE_NO_WINDOW` 的 `subprocess.run(ffmpeg ...)` 将最终 PCM 编码输出为 MP3（或封装 `export_mp3()`），从根本上彻底杜绝任何黑框闪烁！
     - 在 `backend/doc_parser.py` 调用 LibreOffice `soffice` 处同样加上 `creationflags=subprocess.CREATE_NO_WINDOW`。

### 2.3 SSL 证书与 `ffmpeg.exe` 打包自包含
1. **SSL 证书防报错**：
   - 打包后部分电脑可能找不到 CA 证书导致 `edge-tts` 连接微软 WebSocket 报 `SSLCertVerificationError`。
   - 在 `desktop_app.py` 启动时显式设置：
     ```python
     import certifi
     os.environ.setdefault("SSL_CERT_FILE", certifi.where())
     os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
     ```
   - 并在 PyInstaller `.spec` 中确保打包 `certifi` 数据文件。
2. **内置 `ffmpeg.exe` 稳定加载**：
   - `ensure_ffmpeg()` 优先检查 `RESOURCE_DIR / "bin" / "ffmpeg.exe"`（打包时由构建脚本从 `imageio_ffmpeg.get_ffmpeg_exe()` 精确拷贝进去），若不存在再回退调用 `imageio_ffmpeg.get_ffmpeg_exe()`，保证打包后 100% 命中，不依赖用户系统 PATH。

### 2.4 单实例互斥锁与动态空闲端口
- **Windows 单实例（`ctypes.windll.kernel32.CreateMutexW`）**：
  - 互斥锁名：`Global\Doc2AudioZHStudio_SingleInstance_Mutex`（或 `Local\...`）；
  - 若 `GetLastError() == 183 (ERROR_ALREADY_EXISTS)`：说明已有实例运行，尝试通过 `FindWindowW(None, "中文语音工坊 · Doc2Audio")` 唤起并置顶已有窗口（或弹窗友好提示“中文语音工坊已在运行中”），然后安全退出当前重复进程。
- **动态空闲端口**：
  - 从 `18000` 到 `18100` 探测首个可用 `127.0.0.1` 端口，若全部占用则由操作系统分配临时空闲端口（`bind(("127.0.0.1", 0))`）。
- **Uvicorn 传入 `app` 实例对象**：
  - 桌面启动时直接 `uvicorn.Config(fastapi_app, host="127.0.0.1", port=port, log_config=None)`，绝不传字符串 `"backend.main:app"`，避免 PyInstaller 冻结环境下动态 import 失败。

### 2.5 优雅关闭与防僵尸进程
- 绑定 `pywebview` 窗口的 `closing` 事件：
  1. 通知 `task_manager` 取消所有进行中的单篇与批量合成任务；
  2. 设置 `uvicorn_server.should_exit = True` 并等待后台线程最多 3 秒优雅退出；
  3. 清理 `DATA_DIR / "tmp"` 下的临时切片目录；
  4. 释放互斥锁句柄，确保任务管理器里不残留任何后台进程。

---

## 三、 桌面端专属 UI 与原生交互升级

在保持 V2.0 清爽浅色左右分栏工作台视觉风格完全一致的前提下，针对桌面端使用习惯做以下精准增强（源码网页模式下同样兼容，桌面专属按钮按运行环境自动显现或兼容降级）：

### 3.1 启动过渡闪屏（零白屏体验）
- 窗口打开瞬间先加载一段极简内联 HTML 过渡页：
  - 浅灰柔和背景（`#F5F7FA`）+ 居中白色圆角卡片；
  - 显示应用图标、「中文语音工坊 · Doc2Audio」、柔和旋转加载动画与状态文案（`正在初始化语音引擎，请稍候…`）；
  - 后台轮询 `/api/health` 返回 200 后（通常 0.4 ~ 1.0 秒），平滑跳转到主工作台页面；若超过 15 秒未就绪，显示友好错误提示与「打开日志目录」按钮。

### 3.2 顶部导航栏桌面增强（`frontend/index.html`、`frontend/styles.css`、`frontend/app.js`）
- 标题旁显示轻量版本徽标（桌面版显示 `v2.0 桌面版`，网页版显示 `v2.0`）。
- 右侧按钮组（保持克制清爽，不拥挤）：
  - 服务状态指示灯（已有）
  - **「📂 输出目录」按钮**（调用 `/api/desktop/open-folder`，直接用 Windows 资源管理器打开 `data/outputs`）
  - **「历史记录 (N)」按钮**（已有）
  - **「ℹ 关于」图标按钮**（弹出轻量模态框，展示：当前版本号、运行模式（绿色便携版 / 安装版 / 开发模式）、数据存储路径、ffmpeg 状态、`.doc` 支持状态，以及一键 **「打开日志目录」** 和 **「打开数据目录」** 按钮）。

### 3.3 成品与历史记录的原生文件定位
- 在**单篇合成完成区**、**分章列表每行**、**批量队列完成行**以及**历史记录抽屉每条记录**中：
  - 除现有的「⬇ 下载 MP3 / 字幕 / ZIP」按钮外，在桌面模式（或本地运行模式）下增加一个轻量 **「📂 定位」** 图标按钮；
  - 点击调用 `/api/desktop/reveal-file`，后台通过 `explorer /select,"<绝对路径>"` 直接打开 Windows 资源管理器并高亮选中该文件，方便用户直接拖进剪映、PPT、微信或文件夹。
- **桌面端「另存为」友好下载（`pywebview` JS Bridge）**：
  - 在 `desktop_app.py` 注册 `js_api` 对象暴露 `save_file_dialog(default_name, source_rel_path)` 给前端；
  - 在 `pywebview` 桌面窗口中点击「下载 MP3 / 字幕 / ZIP」时，优先弹出 Windows 原生「另存为」文件对话框，将文件复制到用户选择的目标位置并弹 Toast 提示“已保存到 xxx”；在普通浏览器模式下则继续走原有的 `<a download>` 下载流程。

### 3.4 自定义应用图标（`assets/app.ico`）
- 编写一个小型脚本（如 `scripts/generate_icon.py`），使用 `Pillow` 绘制一张现代简约的靛蓝色圆角方形图标（结合文档页与声波元素），自动导出多分辨率 `assets/app.ico`（含 `16x16`、`32x32`、`48x48`、`64x64`、`128x128`、`256x256`）与 `assets/app.png`，同时供任务栏、桌面快捷方式、安装包向导和网页 `favicon.ico` 使用。

---

## 四、 后端新增桌面辅助 API 契约（`backend/main.py`）

为保证安全，所有本地目录打开/文件定位接口**严格校验目标路径必须位于 `config.DATA_DIR` 内部**（`Path.resolve().is_relative_to(DATA_DIR.resolve())`），拒绝任何路径穿越请求：

| 方法 | 路径 | 功能说明 |
| :--- | :--- | :--- |
| `GET` | `/api/desktop/info` | 返回应用版本、是否打包态（`frozen`）、是否桌面壳运行、数据目录路径、输出目录路径、日志目录路径、运行模式（`portable` / `installed` / `dev`） |
| `POST` | `/api/desktop/open-folder` | 请求体 `{"target": "outputs" \| "data" \| "logs"}`，在 Windows 资源管理器中打开对应目录 |
| `POST` | `/api/desktop/reveal-file` | 请求体 `{"category": "audio" \| "subtitle" \| "archive", "filename": "..."}`，校验文件存在且无路径穿越后，调用 `explorer /select,<path>` 高亮定位文件 |

---

## 五、 新增文件与打包构建体系设计

### 5.1 新增文件规划
```text
doc2audio-zh-studio/
├── desktop_app.py                 # Windows 桌面端主入口（单实例、日志重定向、Uvicorn 线程、pywebview 窗口、降级兜底）
├── assets/
│   ├── app.ico                    # 多尺寸 Windows 应用图标
│   └── app.png                    # 启动页 / 关于页展示图标
├── build/
│   ├── doc2audio.spec             # PyInstaller --onedir --windowed 打包配置
│   └── installer.iss              # Inno Setup 标准 Windows 安装包脚本（中文界面、桌面快捷方式、卸载）
├── scripts/
│   ├── generate_icon.py           # 生成 assets/app.ico 与 app.png
│   └── build_desktop.py           # 一键构建脚本：生成图标 → PyInstaller 打包 → 产物自检 → 输出绿色便携 ZIP → （可选）调用 ISCC 编译安装包
└── tests/
    └── test_desktop_packaging.py  # 路径解析、安全路径校验、桌面 API、无黑框 subprocess 标志等测试
```

### 5.2 PyInstaller 打包规格（`build/doc2audio.spec`）
- **模式**：`--onedir` + `--windowed`（`console=False`），主程序名：`中文语音工坊.exe`（或英文目录名 `Doc2AudioStudio/` 下主程序 `中文语音工坊.exe`，避免路径编码风险）。
- **显式打包数据（`datas`）**：
  - `frontend/` → `frontend/`
  - `assets/` → `assets/`
  - `imageio_ffmpeg.get_ffmpeg_exe()` → `bin/ffmpeg.exe`
  - `certifi.where()` → `certifi/cacert.pem`
- **关键隐式导入（`hiddenimports`）**：
  - `uvicorn.logging`、`uvicorn.loops.auto`、`uvicorn.protocols.http.auto`、`uvicorn.protocols.websockets.auto`、`uvicorn.lifespan.on`
  - `edge_tts`、`aiohttp`、`pydub`、`docx`、`pptx`、`pypdf`、`webview`、`clr`（若 pywebview 在 Windows 用 pythonnet/edgechromium）
- **体积瘦身（`excludes`）**：排除 `pytest`、`tkinter`（若未使用）、`matplotlib`、`numpy` 等无关测试/科学计算库，保持绿色包清爽精干。

### 5.3 一键构建脚本（`scripts/build_desktop.py`）
执行 `python scripts/build_desktop.py` 自动完成全流程：
1. 若 `assets/app.ico` 不存在，自动调用 `scripts/generate_icon.py` 生成；
2. 检查 `pyinstaller`、`pywebview`、`certifi`、`imageio-ffmpeg` 等打包依赖是否齐备；
3. 清理旧的 `build/work` 与 `dist/Doc2AudioStudio`；
4. 调用 PyInstaller 执行 `build/doc2audio.spec`；
5. 自动验证产物关键文件存在（`中文语音工坊.exe`、`_internal/frontend/index.html`、`_internal/bin/ffmpeg.exe`）；
6. 自动将 `dist/Doc2AudioStudio` 打包为绿色便携版：`dist/中文语音工坊_v2.0_Win64绿色便携版.zip`（附带一份简洁的 `使用说明.txt`）；
7. 检测系统是否安装了 Inno Setup（`ISCC.exe`）：若已安装则自动执行 `ISCC build/installer.iss` 生成 `dist/中文语音工坊_v2.0_Setup.exe`；若未安装则打印清晰提示告知用户如何一键编译 `.iss` 脚本。

### 5.4 Inno Setup 安装包脚本（`build/installer.iss`）
- 支持简体中文安装界面；
- 默认安装路径：`{autopf}\Doc2AudioStudio`（支持无管理员权限时自动安装到当前用户目录 `PrivilegesRequiredOverridesAllowed=dialog`）；
- 自动创建桌面快捷方式（可选勾选）与开始菜单快捷方式；
- 安装完成后支持直接勾选“立即运行 中文语音工坊”；
- 卸载时保留或询问是否删除用户生成的音频数据目录，防止误删用户成果。

---

## 六、 验收标准（开发与打包完成后必须逐项验证）

1. **源码态桌面运行验收**：
   - 运行 `python desktop_app.py`，能正常打开无地址栏的原生桌面窗口、先展示启动页再平滑进入工作台；
   - 顶部显示版本号、「📂 输出目录」与「ℹ 关于」按钮，点击「输出目录」与「定位文件」能正常拉起资源管理器；
   - 关闭窗口后进程完全退出，无残留 Python/Uvicorn 进程。
2. **无黑框与核心功能验收**：
   - 使用打包出的 `dist/Doc2AudioStudio/中文语音工坊.exe`（**脱离源码目录**或重命名临时环境验证），双击启动无任何黑色控制台窗口弹出；
   - 合成一段包含多角色 + `[停顿 1秒]` + 字幕的中文文本，整个过程中**无 ffmpeg 黑框闪烁**，MP3 与 SRT 正常生成、可在线播放、点击「下载」可弹出原生另存为框并成功保存、点击「📂 定位」可准确在资源管理器选中文件。
3. **单实例与端口冲突验收**：
   - 已经打开一个实例时再次双击 `.exe`，不会启动第二个冲突服务；
   - 即使本机 8000 端口已被占用，桌面版依然自动选择空闲端口正常启动。
4. **交付产物验收**：
   - `dist/Doc2AudioStudio/中文语音工坊.exe` 可直接运行；
   - `dist/中文语音工坊_v2.0_Win64绿色便携版.zip` 生成完整且解压后可独立运行；
   - `build/installer.iss` 语法完整规范（若环境有 Inno Setup 则同步产出 `Setup.exe`）。
5. **回归验收**：
   - 全部 `pytest` 单元测试（含新增 `tests/test_desktop_packaging.py`）100% 通过；
   - 原有 `python app.py` 网页启动模式保持完全正常可用。
