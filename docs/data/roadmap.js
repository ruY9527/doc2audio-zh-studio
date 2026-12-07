/* ==========================================================================
 * 迭代路线图数据 —— 三列看板：已上线 / 规划与开发中 / 远期探索
 * --------------------------------------------------------------------------
 * 想移动某条：把整个对象从一列数组里剪到另一列即可，顺序就是展示顺序。
 * status 取值：done / doing / next（只影响卡片样式，列位置由所在数组决定）
 * ========================================================================== */
window.ROADMAP = {
  columns: [
    {
      id: "done",
      title: "已上线",
      emoji: "✅",
      hint: "已经在正式版本里跑起来了",
      status: "done",
      items: [
        { title: "防断续核心引擎", desc: "≤600 字自然段整段合成 + 12ms 微淡入淡出无缝拼接", version: "v1.0" },
        { title: "停顿标记全兼容", desc: "[pause] / [break] / [short pause] / <break time=\"1s\"/> 统一规范化", version: "v1.1" },
        { title: "多角色混读与语气标签", desc: "[声音:xxx] 换人、[语气:沉稳]、[强调] 局部重读", version: "v2.0" },
        { title: "同步字幕导出", desc: ".srt / .lrc / .vtt 三格式与 MP3 逐句对齐", version: "v2.0" },
        { title: "PPT / PDF 直导", desc: "备注优先 + 翻页停顿；PDF 去页眉页脚与断行修复", version: "v2.0" },
        { title: "批量分章打包", desc: "最多 30 个文件排队，按一级标题拆分后一键 zip", version: "v2.0" },
        { title: "Windows 桌面打包版", desc: "pywebview 无黑框、绿色便携包与 Inno Setup 安装包", version: "v2.0" }
      ]
    },
    {
      id: "doing",
      title: "规划与开发中",
      emoji: "🚧",
      hint: "下一个版本大概率会见到",
      status: "doing",
      items: [
        {
          title: "局部选中段落快捷试听",
          desc: "在编辑区框住一段就能单独合成试听，不用整篇重跑",
          progress: 65
        },
        {
          title: "自定义读音词典",
          desc: "专有名词、多音字、英文缩写的读法纠偏，可导入导出词表",
          progress: 40
        },
        {
          title: "BGM 背景音乐混音与人声闪避",
          desc: "铺一条背景音乐，说话时自动压低、停顿时回升",
          progress: 25
        },
        {
          title: "导出预设与工程文件",
          desc: "把音色、停顿、语气保存成可复用的预设与 .d2a 工程",
          progress: 15
        }
      ]
    },
    {
      id: "next",
      title: "远期探索",
      emoji: "💡",
      hint: "方向认可，但还没排期",
      status: "next",
      items: [
        {
          title: "AI 一键润色为口播稿",
          desc: "把书面语自动改写成适合朗读的短句与口语节奏，再交给合成"
        },
        {
          title: "可插拔本地离线引擎",
          desc: "接入 IndexTTS / CosyVoice / Qwen3-TTS，支持音色克隆与完全离线"
        },
        {
          title: "更多专业格式导出",
          desc: ".wav 无损、.m4b 有声书分章，以及带章节标记的成品包"
        },
        {
          title: "macOS / Linux 桌面版",
          desc: "复用同一套前端与引擎，补齐跨平台打包链路"
        }
      ]
    }
  ]
};
