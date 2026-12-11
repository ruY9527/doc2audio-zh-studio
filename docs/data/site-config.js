/* ==========================================================================
 * 站点全局配置 —— 改这一个文件即可绑定仓库 / 下载链接 / 导航 / 文案
 * --------------------------------------------------------------------------
 * 说明：本文件是纯 JS（挂到 window.SITE_CONFIG），不是 JSON。
 *       好处是本地直接双击 docs/index.html（file:// 协议）也不会触发 CORS。
 *       文本里可用 {repo} 与 {version} 占位符，app.js 会自动替换。
 * ========================================================================== */
window.SITE_CONFIG = {
  /* ---------------- 品牌 ---------------- */
  brand: {
    name: "中文语音工坊",
    nameEn: "Doc2Audio ZH Studio",
    slogan: "把中文文档，变成一气呵成的播音级音频",
    shortDesc:
      "专为中文打造的开源文档转语音工作台，Windows / macOS / Linux 双击即用，也支持 Docker 一条命令全组共用。",
    license: "MIT",
    licenseUrl: "https://opensource.org/licenses/MIT"
  },

  /* ---------------- 仓库与链接 ----------------
   * 换仓库只改 githubRepo 一处，全站 GitHub / Issues / Releases / 下载链接自动跟着变。
   */
  githubRepo: "ruY9527/doc2audio-zh-studio",
  repoBranch: "main",

  /* ---------------- 导航 ---------------- */
  nav: [
    { id: "features", label: "核心特性" },
    { id: "voices", label: "播音试听" },
    { id: "versions", label: "更新日志" },
    { id: "versions", label: "路线图", hash: "#roadmap", tab: "roadmap" },
    { id: "download", label: "下载" },
    { id: "faq", label: "常见问题" }
  ],

  /* ---------------- 首屏 ---------------- */
  hero: {
    /* {version} 自动取 releases.js 第一条版本号 */
    announcement:
      "v{version} 全平台发布 · Windows / macOS / Linux 桌面版，外加 Docker 团队部署",
    titleLead: "把中文文档，变成",
    titleAccent: "一气呵成的播音级音频",
    subtitle:
      "专为中文打造的开源文档转语音工作台。支持 .doc / .docx / .pptx / .pdf 与直接输入，彻底告别断断续续；内置 8 位男女神经播音员、智能与手动精准停顿、多角色混读与同步字幕导出。Windows / macOS / Linux 双击即用，也可以用 Docker 让全组共用一台机器，无需独立显卡。",
    trust: ["三端桌面版", "Docker 一键部署", "无需显卡 / 零硬件门槛", "开源免费"]
  },

  /* ---------------- 下载 ---------------- */
  downloads: {
    /* GitHub Release 附件命名规则见 .github/workflows/release.yml */
    /* 卡片展示顺序（首屏主按钮会按访客系统自动挑一个，点「其他系统」可切） */
    order: ["portable", "installer", "macos", "linux", "docker", "source"],

    /* 系统切换器：id 与下面的卡片 key 对应，os 用于自动识别 */
    platforms: [
      { id: "windows", os: "windows", label: "Windows", emoji: "🪟", primary: "portable" },
      { id: "macos", os: "macos", label: "macOS", emoji: "🍎", primary: "macos" },
      { id: "linux", os: "linux", label: "Linux", emoji: "🐧", primary: "linux" },
      { id: "docker", os: "server", label: "Docker / 内网", emoji: "🐳", primary: "docker" },
      { id: "source", os: "any", label: "源码", emoji: "🧑‍💻", primary: "source" }
    ],

    portable: {
      key: "portable",
      platform: "windows",
      label: "Windows 绿色便携版",
      badge: "推荐",
      desc:
        "解压即用，双击文件夹里的「中文语音工坊.exe」秒开。适合 Win10 / Win11 64 位，不写注册表。",
      meta: ["Win10 / Win11 64 位", "ZIP 压缩包", "免安装"],
      cta: "下载绿色便携版",
      urlTemplate:
        "https://github.com/{repo}/releases/download/v{version}/Doc2AudioStudio_v{version}_Win64_Portable.zip"
    },
    installer: {
      key: "installer",
      platform: "windows",
      label: "Windows 标准安装包",
      badge: "",
      desc:
        "带安装向导，自动创建桌面快捷方式与开始菜单项，支持从「应用和功能」正常卸载。",
      meta: ["Win10 / Win11 64 位", "EXE 安装向导", "可正常卸载"],
      cta: "下载安装包",
      urlTemplate:
        "https://github.com/{repo}/releases/download/v{version}/Doc2AudioStudio_v{version}_Setup.exe"
    },
    macos: {
      key: "macos",
      platform: "macos",
      label: "macOS 磁盘映像",
      badge: "Apple Silicon",
      desc:
        "打开 .dmg 把「中文语音工坊」拖进 Applications 即可。原生 WKWebView 窗口，支持 Cmd+C/V/Q 等系统快捷键。",
      meta: ["macOS 11+", "Apple Silicon (arm64)", ".dmg 拖拽安装"],
      cta: "下载 macOS 版",
      urlTemplate:
        "https://github.com/{repo}/releases/download/v{version}/Doc2AudioStudio_v{version}_macOS_arm64.dmg"
    },
    linux: {
      key: "linux",
      platform: "linux",
      label: "Linux 桌面版",
      badge: "",
      desc:
        "解压后直接运行 Doc2AudioStudio/中文语音工坊。缺少 WebKitGTK 时会自动改用系统默认浏览器，不影响使用。",
      meta: ["x86_64", "tar.gz 解压即用", "GTK / 浏览器双模式"],
      cta: "下载 Linux 版",
      urlTemplate:
        "https://github.com/{repo}/releases/download/v{version}/Doc2AudioStudio_v{version}_Linux_x86_64.tar.gz"
    },
    docker: {
      key: "docker",
      platform: "server",
      label: "Docker / 局域网共享",
      badge: "团队推荐",
      desc:
        "一条命令起服务，全组用浏览器访问同一个工作台。数据挂在宿主机 ./data，可选内网访问口令。",
      meta: ["python:3.12-slim", "挂载 ./data", "可选访问口令"],
      cta: "查看部署命令",
      command:
        "git clone https://github.com/{repo}.git && cd doc2audio-zh-studio && docker compose up -d --build"
    },
    source: {
      key: "source",
      platform: "any",
      label: "开发者源码运行",
      badge: "",
      desc:
        "克隆仓库后装上依赖即可跑起网页面板，前端零构建、无需 Node.js。已在 Python 3.10 ~ 3.13 验证。",
      meta: ["Python 3.10+", "零构建", "MIT 协议"],
      cta: "打开仓库",
      command:
        "git clone https://github.com/{repo}.git && cd doc2audio-zh-studio && pip install -r requirements.txt && python app.py"
    },
    /* 兜底：版本附件暂时缺失时统一指向 Releases 列表 */
    fallbackUrl: "https://github.com/{repo}/releases",
    allReleasesUrl: "https://github.com/{repo}/releases",
    requirements: "无需 Python 环境 · 无需手动装 ffmpeg · 桌面版与容器版都自带运行环境"
  },

  /* ---------------- 三步上手 ---------------- */
  steps: [
    {
      no: "01",
      title: "下载打开",
      desc: "Windows 解压双击 exe，macOS 拖进 Applications，Linux 解压即跑；也可以直接用 Docker 起一个共享服务。"
    },
    {
      no: "02",
      title: "拖入文档或输入文字",
      desc: "支持 Word / PPT / PDF / TXT / Markdown，也可以直接把文字粘进输入框。"
    },
    {
      no: "03",
      title: "选音色一键导出",
      desc: "选播音员、调节停顿，点一下导出 MP3，需要字幕就顺手勾上 SRT / LRC / VTT。"
    }
  ],

  /* ---------------- 痛点对比 ---------------- */
  comparison: {
    before: {
      title: "传统通用 TTS 工具",
      subtitle: "拿英文的规则处理中文",
      items: [
        "按英文标点与空格碎切中文，音频断断续续、语调断层",
        "不认识 [pause] / [break]，直接把英文标签读出来",
        "英文代号音色难选，部署还要显卡与繁琐 Python 环境",
        "仅支持单篇纯文本，不支持 PPT 备注、多角色与字幕"
      ]
    },
    after: {
      title: "中文语音工坊",
      subtitle: "从中文的呼吸节奏出发重新设计",
      items: [
        "≤600 字自然段整段连贯合成 + 12ms 微淡入淡出无缝拼接",
        "全面解析 [停顿] / [pause] / [break] / <break/> 多格式标记，绝不误读",
        "8 位中文男女播音员直观试听 + 三端桌面版与 Docker 一键共享",
        "原生支持多角色混读、SRT/LRC/VTT 精准字幕、PPT/PDF 与批量分章"
      ]
    }
  },

  /* ---------------- 六大核心特性（Bento Grid） ---------------- */
  features: [
    {
      id: "engine",
      size: "wide",
      icon: "pulse",
      title: "防断续引擎 + 智能 / 手动停顿",
      desc:
        "自然段整段送进合成器，绝不按逗号切开；标题、段落、列表按语义自动插入不同长度的停顿，也可以在稿子里写死。",
      pills: ["[停顿 1.5秒]", "[pause]", "[break=1s]", "<break time=\"800ms\"/>"],
      stat: [
        { k: "标题", v: "1.0s" },
        { k: "段落", v: "0.5s" },
        { k: "列表", v: "0.35s" }
      ]
    },
    {
      id: "multi-role",
      size: "wide",
      icon: "users",
      title: "多角色混读与局部语气控制",
      desc:
        "同一条音频里换人说话，切换处自动留 300ms 柔和间隙；某句话想说得慢一点、重一点，用标签就地控制，不污染正文。",
      pills: ["[声音:晓晓]", "[声音:云健]", "[语气:沉稳]", "[强调]…[/强调]"]
    },
    {
      id: "subtitle",
      size: "normal",
      icon: "caption",
      title: "毫秒级同步字幕导出",
      desc:
        "一条命令同时产出 .srt / .lrc / .vtt，时间轴与 MP3 逐句对齐，可直接拖进剪映、Premiere 或大屏播放器。",
      pills: [".srt", ".lrc", ".vtt"]
    },
    {
      id: "formats",
      size: "normal",
      icon: "file",
      title: "全格式文档直导",
      desc:
        "Word / PPT / PDF / TXT / Markdown 通吃。PPT 智能优先读演讲者备注并插入翻页停顿，PDF 自动去页眉页脚、合并硬换行。",
      pills: [".doc", ".docx", ".pptx", ".pdf", ".md"]
    },
    {
      id: "batch",
      size: "normal",
      icon: "layers",
      title: "批量队列 & 按章节拆分",
      desc:
        "最多 30 个文件排进同一队列，统一配置后一起转换；长文档按一级标题自动拆成多个 MP3 并打包成 zip。",
      pills: ["批量队列", "按 H1 拆分", "一键 .zip"]
    },
    {
      id: "desktop",
      size: "normal",
      icon: "window",
      title: "全平台桌面与团队共享",
      desc:
        "Windows（WebView2）/ macOS（WKWebView）/ Linux（GTK）同一套代码，pywebview 外壳无黑框、单实例防多开、自带 ffmpeg；也可以用 Docker 一条命令让全组共用。",
      pills: ["Windows", "macOS", "Linux", "Docker"]
    }
  ],

  /* ---------------- FAQ ---------------- */
  faq: [
    {
      q: "软件完全免费吗？需要独立显卡或配置 API Key 吗？",
      a:
        "完全免费且开源（MIT 协议），没有会员、没有次数限制。语音合成走微软 Edge 的在线神经语音服务，不需要显卡，也不需要你申请任何 API Key——装好就能用。所有文档解析、切分、拼接、字幕计算都在你自己的电脑上完成。"
    },
    {
      q: "支持哪些系统？macOS 和 Linux 也能用吗？",
      a:
        "能。官方构建覆盖 Windows 10 / 11 64 位（绿色便携版与安装包）、macOS 11+（Apple Silicon 的 .dmg）、Linux x86_64（.tar.gz，装了 appimagetool 时另出 AppImage）。三端共用同一套后端与前端，Windows 走 WebView2、macOS 走 WKWebView、Linux 走 WebKitGTK / Qt，缺少图形依赖时自动改用系统浏览器。不想每人装一遍，就用 Docker 起一个服务全组共用，附可选内网访问口令。"
    },
    {
      q: "支持旧版 .doc、.pptx 和 .pdf 吗？",
      a:
        "支持。.docx 用 python-docx 解析；旧版 .doc 在 Windows 上走 Word、macOS 上直接用系统自带 textutil 零依赖转换、Linux 上走 LibreOffice（Docker 镜像需自行安装）；.pptx 有三种提取模式（智能优先读演讲者备注 / 只读备注 / 幻灯片与备注都读），并可在每页之间插入设定长度的停顿；.pdf 会自动识别重复出现的页眉页脚并剔除，同时把硬换行合并成自然段。"
    },
    {
      q: "为什么这个工具生成的中文不会像其他开源项目那样断断续续？",
      a:
        "多数工具的断句逻辑是为英文设计的：遇到逗号、句号甚至空格就切一刀，中文朗读的语调因此被反复打断。这里改成「自然段整段合成」——600 字以内的段落一次性送进合成器，只在 。！？ 这类真正安全的边界切分超长段；每块音频先裁掉首尾多余静音，再加 12ms 微淡入淡出后无缝拼接，所以听感是连贯的一口气。"
    },
    {
      q: "如何插入停顿、切换男女声或重点强调某句话？",
      a:
        "直接在稿子里写方括号标签即可，标签不会出现在音频里。下方语法速查表列出了最常用的几种写法，全部支持中文标签与英文别名混用。",
      syntax: true
    },
    {
      q: "后续新版本如何获取与反馈需求？",
      a:
        "GitHub Releases 会随每次打标签自动构建并发布绿色版与安装包，官网的下载按钮永远指向最新版本；更新日志与路线图都在本页「版本迭代」区块实时展示。想要新功能或遇到问题，去仓库的 Issues 提一条即可，路线图里的「规划与开发中」就是从这些反馈里长出来的。"
    }
  ],

  /* ---------------- 语法速查 ---------------- */
  syntax: [
    { tag: "[停顿 1.5秒]", desc: "精确停顿，可用秒 / 毫秒 / [pause] / [break=1s]" },
    { tag: "[声音:云健]", desc: "切换播音员，也支持 [女声] / [男声] / [默认声音]" },
    { tag: "[语气:沉稳]", desc: "整段语气预设：沉稳 / 热情 / 温柔 / 播报" },
    { tag: "[语速 0.85x]", desc: "局部变速，0.6x ~ 1.6x" },
    { tag: "[强调]…[/强调]", desc: "局部重读，音量与音高小幅提升" },
    { tag: "[轻声]…[/轻声]", desc: "局部放轻，适合旁白与注释" }
  ],

  /* ---------------- 页脚 ---------------- */
  footer: {
    blurb:
      "中文语音工坊 · Doc2Audio ZH Studio，一个只做中文听感的文档转语音工作台。开源、免费、本地优先。",
    columns: [
      {
        title: "产品",
        links: [
          { label: "核心特性", href: "#features" },
          { label: "播音试听", href: "#voices" },
          { label: "下载中心", href: "#download" },
          { label: "常见问题", href: "#faq" }
        ]
      },
      {
        title: "版本",
        links: [
          { label: "更新日志", href: "#versions" },
          { label: "路线图", href: "#roadmap" },
          { label: "全部 Releases", href: "https://github.com/{repo}/releases" }
        ]
      },
      {
        title: "社区",
        links: [
          { label: "GitHub 仓库", href: "https://github.com/{repo}" },
          { label: "Issues 反馈", href: "https://github.com/{repo}/issues" },
          { label: "README 文档", href: "https://github.com/{repo}#readme" }
        ]
      }
    ]
  }
};
