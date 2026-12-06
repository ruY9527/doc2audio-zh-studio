# 停顿标记扩展优化设计方案：全面支持 `[pause]` / `[break]` 等多格式停顿标签

- **文档日期**：2026-12-06
- **所属项目**：`doc2audio-zh-studio`
- **优化目标**：解决当前仅识别中文带时长标记 `[停顿 X秒]`、导致文本中常见的 `[pause]`、`[break]`、`[pause 1.5s]`、`<break time="1s"/>` 等停顿标签被直接当作英文单词朗读出来的问题，实现**多格式停顿标签统一解析、绝不误读、前后端统计一致、支持清洗标准化**。

---

## 一、 问题现状分析

经检查当前代码实现：
1. **后端 `backend/text_processor.py`**：
   - `MANUAL_PAUSE_RE` 当前为：
     ```python
     r"[\[［【（(]\s*停顿\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(?:秒钟|秒|s|S)?\s*[\]］】）)]"
     ```
   - 局限性：
     - 仅匹配中文关键词 `停顿`，且**强制要求**带有数字时长；
     - 不支持 `[pause]`、`[break]`、`[停顿]` 等无参写法；
     - 不支持 `[pause 1s]`、`[pause: 1.5s]`、`[pause=500ms]`、`[break 2s]`、`[short pause]`、`[long pause]` 等常见脚本/AI 播音稿写法；
     - 不支持 SSML 常见标签 `<break time="1s"/>`、`<break time="500ms"/>`、`<break/>`。
   - 后果：所有上述标记均无法命中 `MANUAL_PAUSE_RE`，被当作普通正文送入 `edge-tts`，导致播音员把“pause”“break”直接念出来，严重破坏听感。
2. **前端 `frontend/app.js`**：
   - `PAUSE_TOKEN_RE` 当前为 `/\[停顿\s*(\d+(?:\.\d+)?)\s*(?:秒钟|秒|s|S)?\]/g`，同样只识别 `[停顿 X秒]`，导致实时字数统计把 `[pause]`、`[break]` 计入有效字数，且未计入“手动停顿数”与“预计时长”。

---

## 二、 优化后的停顿标签语法规范

系统应**大小写不敏感**，兼容中英文方括号 `[]`、`［］`、`【】`、圆括号 `()`、`（）`（仅限明确停顿语法，防误伤正文）以及 SSML 尖括号 `<.../>`，完整支持以下 4 大类停顿标签：

### 2.1 无时长参数标签（使用语义默认时长）
| 标签示例（不区分大小写） | 含义 | 默认静音时长 |
| :--- | :--- | :---: |
| `[pause]` / `【pause】` / `[停顿]` / `【停顿】` | 标准手动停顿 | `800 ms`（`0.8秒`） |
| `[break]` / `【break】` / `<break/>` / `<break />` | 换气/分节停顿 | `1000 ms`（`1.0秒`） |
| `[short pause]` / `[short_pause]` / `[短停顿]` | 短停顿 | `400 ms`（`0.4秒`） |
| `[long pause]` / `[long_pause]` / `[长停顿]` | 长停顿 | `1500 ms`（`1.5秒`） |
| `[silence]` | 静音停顿 | `1000 ms`（`1.0秒`） |

> **说明**：默认时长建议统一集中在 `backend/config.py` 中定义为常量（如 `DEFAULT_TAG_PAUSE_MS`），便于后续微调或扩展配置。

### 2.2 带时长参数标签（支持秒与毫秒）
支持分隔符：空格、`:`、`：`、`=`，以及 `time="..."` / `time='...'` 属性形式：
- **英文标签**：
  - `[pause 1s]`、`[pause 1.5]`、`[pause: 2s]`、`[pause=0.5s]`、`[pause 500ms]`、`[pause:500ms]`
  - `[break 1s]`、`[break 2]`、`[break: 1.5s]`、`[break=800ms]`、`[break time="1.5s"]`
  - `[silence 1s]`、`[silence 500ms]`
- **中文标签**：
  - `[停顿 1秒]`、`[停顿1.5秒]`、`【停顿：2s】`、`[停顿 500毫秒]`、`[停顿 500ms]`、`（停顿 0.5 秒）`
- **SSML / XML 风格标签**：
  - `<break time="1s"/>`、`<break time="1.5s" />`、`<break time="500ms"/>`、`<pause time="2s"/>`

### 2.3 单位与数值解析规则
1. **显式单位**：
   - `ms` / `毫秒`：直接取毫秒值（如 `500ms` → `500`）。
   - `s` / `sec` / `secs` / `second` / `seconds` / `秒` / `秒钟`：乘以 `1000` 转为毫秒（如 `1.5s` → `1500`）。
2. **省略单位时的智能判定**（如 `[pause 1.5]` vs `[pause 500]`）：
   - 若数值 `<= 20`：按**秒**计算（`val * 1000`）；
   - 若数值 `> 20`：按**毫秒**计算（如 `[pause 500]` → `500ms`）。
3. **安全边界裁剪**：
   - 统一限制在 `[MANUAL_PAUSE_MIN_MS, MANUAL_PAUSE_MAX_MS]`（`100 ms ~ 10000 ms`），防止 `0` 或极大异常值导致音频异常。

### 2.4 防误伤边界原则
- 绝不匹配正常中文/英文业务文本中的括号内容，例如：
  - `(暂停营业)`、`[休息时间]`、`（此处略去）`、`[第一章]`、`[参考来源]` → **必须保留为普通朗读文本**，不能误判为停顿标签。
- 仅当括号内部**完全由**上述停顿关键词及可选时长参数构成时才视为停顿标签。

---

## 三、 详细代码改造方案

### 3.1 `backend/config.py`
新增默认标签停顿时长映射常量：
```python
DEFAULT_TAG_PAUSE_MS = {
    "pause": 800,
    "break": 1000,
    "silence": 1000,
    "short": 400,
    "long": 1500,
    "zh": 800,
}
```

### 3.2 `backend/text_processor.py`
1. **重构统一正则 `MANUAL_PAUSE_RE`（`re.IGNORECASE`）**：
   - 支持上述括号型（`[...]` / `【...】` / `(...)` / `（...）`）与 SSML 尖括号型（`<break .../>` / `<pause .../>`）。
   - 使用命名捕获组（如 `(?P<modifier>short|long|短|长)?`、`(?P<tag>停顿|pause|break|silence)`、`(?P<value>\d+(?:\.\d+)?)?`、`(?P<unit>ms|毫秒|seconds?|secs?|s|秒钟|秒)?`），逻辑清晰、易于单元测试和维护。
2. **新增统一解析函数 `parse_pause_match_ms(match: re.Match) -> int`**：
   - 若捕获到 `value`：按 2.3 节规则结合 `unit` 计算毫秒并 clamp；
   - 若未捕获到 `value`：按 `modifier`（`short`/`短` → `400ms`；`long`/`长` → `1500ms`）或 `tag`（`break`/`silence` → `1000ms`；`pause`/`停顿` → `800ms`）返回对应默认毫秒数。
3. **更新所有引用 `MANUAL_PAUSE_RE` 的位置**：
   - `split_by_manual_pause(text)`：改用 `parse_pause_match_ms(match)`，不再直接 `float(match.group(1))`（修复无参标签会抛 `TypeError` 的隐患）；
   - `text_stats(text, ...)`：改为遍历 `MANUAL_PAUSE_RE.finditer(clean)` 并调用 `parse_pause_match_ms(m)` 计算手动停顿次数与总毫秒数；
   - `detect_role()`、`_ends_with_sentence()`、`_strict_structure_match()`、`mark_pauses()`：自动继承新的 `MANUAL_PAUSE_RE`，确保一行仅有 `[pause]` 或 `[break]` 时不会被误判为标题，且以 `[break]` / `[pause]` 结尾的行不会被 `mark_pauses()` 重复追加默认停顿。
4. **新增标准化辅助函数 `normalize_pause_tokens(text: str) -> str`**：
   - 将文本中识别到的所有异构停顿标签（如 `[pause]`、`[break 1.5s]`、`<break time="500ms"/>`）统一转换为直观可读的 `[停顿 X秒]`（调用现有 `format_pause_token(ms)`）。
   - 在 `clean_text(raw, ..., normalize_pauses: bool = True)` 中默认调用该标准化函数：
     - 用户点击「✨ 智能清洗」后，文本中的 `[pause]`、`[break]` 会直观变成 `[停顿 0.8秒]`、`[停顿 1秒]`，所见即所得，方便用户继续微调；
     - **即使不点清洗直接点「生成 MP3」**，`build_segments()` 也能直接解析 `[pause]`、`[break]` 并转为静音，**绝不会把英文标签读出来**。
5. **连续标签去重/合并确认**：
   - 若用户写出 `[pause][break]` 或 `[break] [pause 1s]`，`split_by_manual_pause` 产生连续两个静音块，由 `merge_segments_for_synthesis()` 合并为总静音并限制单次最大静音上限（可选防过长），确保中间不产生空 `speech` 块。

### 3.3 `frontend/app.js` 与 `frontend/index.html`
1. **同步更新前端正则与解析函数**：
   - 在 `frontend/app.js` 中升级 `PAUSE_TOKEN_RE` 并新增 `parsePauseTokenMs(match)`，与后端保持完全一致的语法和默认时长规则；
   - 确保输入 `[pause]`、`[break]`、`[pause 1.5s]`、`<break time="500ms"/>` 时：
     - 底部统计栏**不将标签计入有效字数**；
     - **手动停顿数**实时准确递增；
     - **预计音频时长**实时计入这些停顿的秒数。
2. **微调界面提示文案**：
   - 在文本框 placeholder 或工具栏提示中补充说明：`支持 [停顿 1秒]、[pause]、[break]、[pause 1.5s] 等停顿标记，不会当作文字朗读`。

---

## 四、 测试与验收标准

在 `tests/test_text_processor.py` 与 `tests/test_pipeline.py` 中补充以下测试用例并全部通过：

1. **无参标签解析测试**：
   - `"欢迎各位莅临。[pause]下面开始介绍。[break]感谢大家。"`
   - 断言：生成的 `speech` 文本块中完全不包含 `pause` 或 `break`；中间插入了对应的 `800ms` 和 `1000ms` 手动静音块。
2. **带参多格式标签解析测试**：
   - 覆盖 `[pause 1.5s]`、`[pause: 2]`、`[pause=500ms]`、`[break 1s]`、`[break time="1.2s"]`、`<break time="800ms"/>`、`<break/>`、`[short pause]`、`[long pause]`、`[停顿]`、`【停顿：0.5秒】`、`[PAUSE]`。
   - 断言：每一种均能正确解析出预期毫秒数，且无标签残留于 `speech` 块。
3. **防误伤测试**：
   - `"通知：（暂停营业一天），请[参考附件]或（休息片刻）后再试。"`
   - 断言：不触发任何手动停顿，全文完整保留在 `speech` 块中。
4. **智能清洗标准化测试**：
   - `clean_text("第一段。[pause]\n第二段。[break 2s]")` 能将 `[pause]` / `[break 2s]` 规范化为 `[停顿 0.8秒]` / `[停顿 2秒]`，且不破坏正常段落合并逻辑。
5. **统计接口与端到端合成测试**：
   - `text_stats()` 对包含 `[pause]` 和 `[break]` 的文本统计有效字数不含标签、手动停顿数准确；
   - 端到端通过 `/api/synthesize` 生成包含 `[pause]` 与 `[break]` 的中文 MP3，确认合成成功、输出 MP3 有效且时长合理。
6. **回归验证**：
   - 原有全部单元测试与 `scripts/smoke_http.py` 全部通过，重启服务后前端页面可正常输入含 `[pause]`/`[break]` 的文本并生成流畅 MP3。
