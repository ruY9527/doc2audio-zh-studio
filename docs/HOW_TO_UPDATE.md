# 官网维护手册 · HOW TO UPDATE

> 官网是**纯静态站点**：`docs/` 目录里全是 HTML / CSS / JS 与图片音频，没有任何构建步骤。
> 所有内容都由 `docs/data/*.js` 四个数据文件驱动——**改数据，不改代码**。

- [一、3 步上线 GitHub Pages](#一3-步上线-github-pages)
- [二、绑定你自己的仓库与下载链接](#二绑定你自己的仓库与下载链接)
- [三、30 秒发布一条新版本更新日志](#三30-秒发布一条新版本更新日志)
- [四、调整路线图](#四调整路线图)
- [五、本地预览](#五本地预览)
- [六、目录结构与文件职责](#六目录结构与文件职责)
- [七、常见问题排查](#七常见问题排查)

---

## 一、3 步上线 GitHub Pages

### 第 1 步：把 `docs/` 推到仓库

```bash
git add docs .github/workflows/pages.yml
git commit -m "feat(site): add GitHub Pages website"
git push origin main
```

### 第 2 步：在仓库设置里打开 Pages

1. 打开 `https://github.com/<你的用户名>/<仓库名>/settings/pages`
2. **Source** 选择 `Deploy from a branch`
3. **Branch** 选择 `main`，目录选择 `/docs`，点 **Save**

### 第 3 步：等 1 分钟，访问

```
https://<你的用户名>.github.io/<仓库名>/
```

例如本仓库是 `ruY9527/doc2audio-zh-studio`，地址就是
`https://ruY9527.github.io/doc2audio-zh-studio/`

> **关于根域名**：如果仓库名本身就叫 `<用户名>.github.io`，地址会变成
> `https://<用户名>.github.io/`，`docs/` 内容直接挂在根路径。
> 本站所有资源引用都是相对路径（`./styles.css`、`./assets/audio/xxx.mp3`），
> **子路径与根路径两种情况都能正常加载**，不需要任何改动。

### 可选：改用 GitHub Actions 部署

仓库里已经准备好 `.github/workflows/pages.yml`。想用它的话：

1. 在 `settings/pages` 把 **Source** 改成 `GitHub Actions`
2. 之后每次 push 到 `main` 且改动涉及 `docs/`，Actions 会自动发布

两种方式**选一种即可**，不要同时开（会互相覆盖）。

---

## 二、绑定你自己的仓库与下载链接

**只需要动一个文件：`docs/data/site-config.js`**。

### 2.1 换仓库

```js
// docs/data/site-config.js
githubRepo: "ruY9527/doc2audio-zh-studio",   // ← 改成 "<用户名>/<仓库名>"
repoBranch: "main",
```

改完这一处，下面这些地方**全部自动跟着变**，不用逐个找：

| 位置 | 取值来源 |
| --- | --- |
| 导航栏 GitHub 图标 | `https://github.com/{githubRepo}` |
| 首屏「GitHub 源码」链接 | 同上 |
| 下载按钮的三个直链 | `downloads.*.urlTemplate` 里的 `{repo}` |
| 更新日志每条的「下载此版本」 | `https://github.com/{repo}/releases/tag/v{version}` |
| 页脚社区栏（仓库 / Issues / README） | `https://github.com/{repo}/...` |

### 2.2 改下载链接

下载地址是**模板**，`{repo}` 和 `{version}` 会被自动替换（`{version}` 取
`releases.js` 第一条的版本号）：

```js
downloads: {
  portable: {
    urlTemplate:
      "https://github.com/{repo}/releases/download/v{version}/Doc2AudioStudio_v{version}_Win64_Portable.zip"
  },
  installer: {
    urlTemplate:
      "https://github.com/{repo}/releases/download/v{version}/Doc2AudioStudio_v{version}_Setup.exe"
  }
}
```

**如果附件名字跟上面不一致**（比如改过 `.github/workflows/release.yml` 里的产物命名），
把 `urlTemplate` 里的文件名部分改成实际的名字即可，占位符保留。

**如果把安装包放在别处**（对象存储 / 网盘），直接把整条 URL 写死：

```js
portable: {
  urlTemplate: "https://cdn.example.com/d2a/Doc2AudioStudio_v2.0.0_Portable.zip"
}
```

### 2.3 改文案与链接

同一个文件里还有：品牌名、首屏标题/副标题/公告、导航项、三步上手、
痛点对比、六大特性（含 `pills` 标签与 `stat` 数字）、FAQ、语法速查、页脚。

**唯一注意**：`downloads.source.command` 里如果改了仓库名，命令里的 URL 也要跟着改
（它是一整条 shell 命令，`{repo}` 占位符同样会被替换，一般不用动）。

---

## 三、30 秒发布一条新版本更新日志

打开 `docs/data/releases.js`，把新版本对象**粘到 `window.RELEASES = [` 的下一行**
（数组是倒序的，最新的必须在最上面），保存、提交、推送。完事。

```js
window.RELEASES = [
  {
    version: "2.1.0",              // 不带 v，展示时自动加
    date: "2026-12-20",            // YYYY-MM-DD
    title: "一句话说清这一版的主题",
    type: "feature",               // major / feature / improve / fix
    tag: "Latest",                 // 可选徽章；只有第一条会显示
    summary: "两句话说清背景与结果。",
    items: [
      { type: "feature", text: "新增：……" },
      { type: "improve", text: "优化：……" },
      { type: "fix",     text: "修复：……" }
    ],
    notes: []                      // 可选补充说明
  },
  /* ↓ 旧版本原样保留在下面，不要删 */
  { version: "2.0.0", ... },
];
```

### 数组第一条决定的 4 件事

改完保存后，以下位置**全部自动同步**，一处 HTML 都不用碰：

1. 导航栏版本徽章 `v2.1.0`
2. 首屏胶囊公告的开头版本号
3. 首屏主按钮与下载中心标题里的版本号
4. 下载按钮的真实下载地址（`.../v2.1.0/...`）、页脚版本胶囊

### `type` 取值对照

| type | 时间轴徽章 | 页内筛选词条 |
| --- | --- | --- |
| `major` | 🚀 重大发布 | 重要 |
| `feature` | ✨ 功能新增 | 新增 |
| `improve` | ⚡ 优化改进 | 优化 |
| `fix` | 🐛 问题修复 | 修复 |

`items[].type` 与整版 `type` 用同一套取值。用户在页面上按类型筛选时，
只会看到该类型的条目；搜索框匹配版本号、日期、标题、摘要与每条正文。

> **正文里可以写 `[标签]`**：方括号内的短文本会自动渲染成彩色药丸
> （含「声音/女声/男声」→ 紫、「强调/语气/语速/轻声」→ 琥珀，其余 → 蓝）。
> 例如 `text: "新增 [声音:晓晓] 与 [声音:云健] 混读"`。

---

## 四、调整路线图

打开 `docs/data/roadmap.js`，三列固定为 `done` / `doing` / `next`：

```js
window.ROADMAP = {
  columns: [
    {
      id: "done", status: "done",
      title: "已完成", emoji: "✅",
      hint: "已经发布，可以直接用",
      items: [
        { title: "防断续连贯合成引擎", desc: "≤600 字自然段整段合成", version: "v1.0" }
      ]
    },
    {
      id: "doing", status: "doing",
      title: "规划与开发中", emoji: "🚧",
      hint: "正在写，或者已经开始调研",
      items: [
        { title: "章节级多轨导出", desc: "一次产出多个 MP3", progress: 65 }
      ]
    },
    { id: "next", status: "next", title: "远期探索", emoji: "🔭", hint: "…", items: [ … ] }
  ]
};
```

**字段含义**

| 字段 | 说明 |
| --- | --- |
| `title` / `desc` | 卡片标题与一行说明（`desc` 可省略） |
| `version` | 已完成项右侧的版本药丸，如 `"v2.0"` |
| `progress` | 开发中项的进度数字（0–100），会渲染成进度条；不写就不显示 |
| `emoji` / `hint` | 列标题图标与副标题 |

**怎么挪动一条**：把对象从 `doing.items` 里剪出来，粘到 `done.items`，
把 `progress` 删掉、补上 `version` 即可。

---

## 五、本地预览

### 方式 A：直接双击（最快）

双击 `docs/index.html` 用浏览器打开。数据层是 `.js` 而不是 `.json`，
所有资源都是相对路径，**双击不会有任何 CORS 报错**。

### 方式 B：起一个静态服务（最接近线上）

```bash
# 项目根目录执行
python -m http.server 8080 --directory docs

# 然后浏览器打开
# http://127.0.0.1:8080/
```

也可以用 Node：

```bash
npx serve docs
```

### 上线前自检清单

- [ ] 切换深浅色主题，刷新后仍是上次选的那套（`localStorage` 键：`d2a-theme`）
- [ ] 首屏三个场景 Tab 都能点开，标签是彩色的
- [ ] 8 位播音员都能出声，播一条再点另一条会自动停掉前一条
- [ ] 试听区「全部 / 女声 / 男声」筛选正常，计数是 4 / 4
- [ ] 更新日志的时间轴条数与 `releases.js` 数组长度一致
- [ ] 更新日志按类型筛选、关键词搜索都能收窄结果
- [ ] 路线图三列内容与 `roadmap.js` 一致
- [ ] 下载按钮指向 `.../releases/download/v<最新版本>/...`
- [ ] 源码卡片的「复制」按钮点了有提示
- [ ] 手机宽度（390px）下没有横向滚动条，抽屉菜单能开能关

---

## 六、目录结构与文件职责

```
docs/
├── index.html              页面骨架（只有结构，没有文案）
├── styles.css              全部样式（含浅/深两套设计令牌）
├── app.js                  渲染引擎（读数据 → 生成 DOM）
├── HOW_TO_UPDATE.md        本文件
├── data/
│   ├── site-config.js      品牌 / 仓库 / 导航 / 首屏 / 下载 / 特性 / FAQ / 页脚
│   ├── releases.js         更新日志（倒序，第一条 = 最新版本）
│   ├── roadmap.js          路线图三列
│   └── voices.js           8 位播音员（含试听音频路径）
└── assets/
    ├── logo.png            站点图标 / 导航 logo
    └── audio/              8 个真实试听 MP3，文件名 = voice_id
        ├── zh-CN-XiaoxiaoNeural.mp3
        ├── zh-CN-XiaoyiNeural.mp3
        ├── zh-CN-XiaobeiNeural.mp3
        ├── zh-CN-XiaoniNeural.mp3
        ├── zh-CN-YunjianNeural.mp3
        ├── zh-CN-YunxiNeural.mp3
        ├── zh-CN-YunyangNeural.mp3
        └── zh-CN-YunxiaNeural.mp3
```

**数据加载顺序**（`index.html` 末尾，不能调换）：

```
data/site-config.js → data/releases.js → data/roadmap.js → data/voices.js → app.js
```

### 换试听音频

把新的 MP3 覆盖到 `docs/assets/audio/<voice_id>.mp3` 即可，文件名要与
`docs/data/voices.js` 里的 `id` 一致。想加一位播音员，就在 `voices.js`
里追加一条并把音频放进同一目录：

```js
{
  id: "zh-CN-XiaoxiaoNeural",
  name: "晓晓",
  gender: "female",          // female | male
  genderLabel: "女声",
  style: "温暖标准，适合正式播报与长文通读",
  scene: "课程 / 有声书 / 产品说明",
  recommended: true,
  badge: "女声默认",
  audio: "./assets/audio/zh-CN-XiaoxiaoNeural.mp3"
}
```

### 从项目里补生成试听音频

如果某个音色的 MP3 丢了，在项目根目录用后端接口重新生成（需要联网）：

```bash
python -c "import asyncio; from backend.tts_engine import get_preview; print(asyncio.run(get_preview('zh-CN-XiaoxiaoNeural', force=True)))"
```

命令会打印生成后的文件路径（形如 `data/previews/<voice>_<hash>.mp3`），
把它复制到 `docs/assets/audio/<voice_id>.mp3` 即可。

---

## 七、常见问题排查

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 页面空白、控制台报 `RELEASES is not defined` | `data/*.js` 没加载或顺序错了 | 检查 `index.html` 末尾 5 个 `<script>` 的顺序 |
| 版本徽章显示 `v0.0.0` | `releases.js` 数组为空或语法错误 | 用 `node --check docs/data/releases.js` 验证；保留至少一条 |
| 试听点了没声音 | 音频路径错 / 文件为空 | 确认 `docs/assets/audio/<voice_id>.mp3` 存在且非 0 字节 |
| 下载 404 | 该版本附件没上传，或文件名对不上 | 核对 `urlTemplate` 与 Release 附件的真实文件名 |
| 上线后样式全丢 | Pages 源目录选成了 `/ (root)` | 改回 `main` + `/docs` |
| 深色模式下某些字看不清 | 新增元素没走 CSS 变量 | 只用 `var(--fg)` / `var(--fg-3)` 这类令牌，不要写死颜色 |
| 手机上出现横向滚动 | 新增元素宽度超过视口 | 用 `max-width:100%` 与 `overflow-wrap:anywhere`，别写死 `px` 宽度 |

### 改代码前请记住

- **文案改数据，不要改 HTML**：`index.html` 里带 `data-cfg` 的节点会被
  `app.js` 覆写，直接改 HTML 里的文字会在渲染后被替换掉。
- **颜色只用 CSS 变量**：新增样式一律引用 `styles.css` 顶部令牌段的变量，
  这样深浅两套主题自动生效。
- **路径一律相对**：写 `./assets/...` 或 `../assets/...`，不要写 `/assets/...`
  （绝对路径在 `github.io/<repo>/` 子路径下会 404）。
