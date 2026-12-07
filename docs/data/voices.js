/* ==========================================================================
 * 8 位中文男女播音员数据（与 backend/config.py 的 VOICES 保持一致）
 * --------------------------------------------------------------------------
 * id      微软神经语音 ID，同时也是试听音频文件名：
 *         ./assets/audio/<id>.mp3 —— 真实 MP3，直接可播。
 * gender  female / male，用于「全部 / 女声 / 男声」筛选。
 * ========================================================================== */
window.VOICES = [
  {
    id: "zh-CN-XiaoxiaoNeural",
    name: "晓晓",
    gender: "female",
    genderLabel: "女声",
    style: "温暖标准女播音，连贯耐听",
    scene: "长文档 · 有声书 · 专栏",
    recommended: true,
    badge: "女声默认",
    audio: "./assets/audio/zh-CN-XiaoxiaoNeural.mp3"
  },
  {
    id: "zh-CN-XiaoyiNeural",
    name: "晓伊",
    gender: "female",
    genderLabel: "女声",
    style: "清亮干练，吐字利落",
    scene: "汇报 · 新闻 · 说明文档",
    recommended: false,
    badge: "",
    audio: "./assets/audio/zh-CN-XiaoyiNeural.mp3"
  },
  {
    id: "zh-CN-XiaobeiNeural",
    name: "晓北",
    gender: "female",
    genderLabel: "女声",
    style: "轻快爽利，带东北官话韵味",
    scene: "故事 · 生活类短文",
    recommended: false,
    badge: "",
    audio: "./assets/audio/zh-CN-XiaobeiNeural.mp3"
  },
  {
    id: "zh-CN-XiaoniNeural",
    name: "晓妮",
    gender: "female",
    genderLabel: "女声",
    style: "沉静持重，带中原官话韵味",
    scene: "叙事 · 人文题材",
    recommended: false,
    badge: "",
    audio: "./assets/audio/zh-CN-XiaoniNeural.mp3"
  },
  {
    id: "zh-CN-YunjianNeural",
    name: "云健",
    gender: "male",
    genderLabel: "男声",
    style: "浑厚沉稳，播音腔浓",
    scene: "正式报告 · 纪录片",
    recommended: true,
    badge: "男声推荐",
    audio: "./assets/audio/zh-CN-YunjianNeural.mp3"
  },
  {
    id: "zh-CN-YunxiNeural",
    name: "云希",
    gender: "male",
    genderLabel: "男声",
    style: "阳光自然，语感生动",
    scene: "科普 · 故事 · 轻松文章",
    recommended: false,
    badge: "",
    audio: "./assets/audio/zh-CN-YunxiNeural.mp3"
  },
  {
    id: "zh-CN-YunyangNeural",
    name: "云扬",
    gender: "male",
    genderLabel: "男声",
    style: "标准新闻男播音，清晰有力",
    scene: "新闻稿 · 专业演讲",
    recommended: false,
    badge: "",
    audio: "./assets/audio/zh-CN-YunyangNeural.mp3"
  },
  {
    id: "zh-CN-YunxiaNeural",
    name: "云夏",
    gender: "male",
    genderLabel: "男声",
    style: "清朗少年男声，轻盈灵动",
    scene: "读物 · 科普 · 轻松叙事",
    recommended: false,
    badge: "",
    audio: "./assets/audio/zh-CN-YunxiaNeural.mp3"
  }
];
