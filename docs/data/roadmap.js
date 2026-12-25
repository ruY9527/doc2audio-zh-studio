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
        { title: "Windows 桌面打包版", desc: "pywebview 无黑框、绿色便携包与 Inno Setup 安装包", version: "v2.0" },
        { title: "局部选中段落快捷试听", desc: "框住一段即可继承前文音色与语气试听，支持 Ctrl+Shift+P", version: "v2.1" },
        { title: "自定义读音词典", desc: "英文缩写与多音字纠偏，音字分离确保字幕永远是原文", version: "v2.1" },
        { title: "BGM 混音与人声闪避", desc: "自动循环、淡入淡出、-16 LUFS 响度均衡与毫秒级字幕对齐", version: "v2.1" },
        { title: "场景预设与 .d2a 工程", desc: "3 套内置预设 + 自定义保存、工程文件与自动草稿恢复", version: "v2.1" },
        { title: "macOS / Linux 桌面版", desc: "复用同一套前端与引擎：macOS .app / .dmg（WKWebView），Linux .tar.gz / AppImage", version: "v2.2" },
        { title: "Docker / 局域网团队部署", desc: "一条 docker compose 命令起服务，./data 持久化，可选内网访问口令", version: "v2.2" },
        { title: "三端自动发布与官网智能下载", desc: "Actions 并行构建三端 Release，官网按访客系统自动推荐下载", version: "v2.2" },
        { title: "AI 一键润色为口播稿", desc: "书面转口播 / 双人播客 / 精华速听 / 无损标节奏，流式改写与彩色 Diff 对比", version: "v2.3" },
        { title: "PPT 一键讲解视频 (.mp4)", desc: "逐页配音、BGM 与烧录字幕，720p/1080p 一键出片并支持自定义幻灯片图片", version: "v2.3" },
        { title: "更多专业格式导出 (.wav/.m4b)", desc: "WAV 无损与带真实章节书签、封面流的标准 M4B 有声书", version: "v2.3" },
        { title: "可视化指令高亮编辑器", desc: "停顿、连读、角色、语气与强调标签彩色徽标显示，保留原生输入法与 Ctrl+Z", version: "v2.4" },
        { title: "字幕在线微调与点击跳转试听", desc: "点击时间戳跳到音频/视频对应位置，改字/拆分/合并后三格式同步落盘", version: "v2.4" },
        { title: "历史记录搜索与类型筛选", desc: "关键词防抖搜索、音频/视频/M4B 筛选胶囊与格式码率徽标", version: "v2.4" },
        { title: "字幕精校工作台 v2", desc: "行内 ±0.1s 微调、整体偏移、查找替换、撤销/重做与音字分离细粒度对齐", version: "v2.5" },
        { title: "快捷指令栏与语法诊断", desc: "一键插入/包裹常用标签，实时检测未闭合标签并点击定位", version: "v2.5" },
        { title: "PPT 逐页讲稿编辑与字幕样式预设", desc: "上传后直接改字免重传 PPT，3 套烧录字幕样式与短页转场钳制", version: "v2.5" }
      ]
    },
    {
      id: "doing",
      title: "规划与开发中",
      emoji: "🚧",
      hint: "下一个版本大概率会见到",
      status: "doing",
      items: []
    },
    {
      id: "next",
      title: "远期探索",
      emoji: "💡",
      hint: "方向认可，但还没排期",
      status: "next",
      items: [
        {
          title: "可插拔本地离线引擎",
          desc: "接入 IndexTTS / CosyVoice / Qwen3-TTS，支持音色克隆与完全离线"
        }
      ]
    }
  ]
};
