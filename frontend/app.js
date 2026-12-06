/* ============================================================
   中文语音工坊 · Doc2Audio — 交互逻辑
   ============================================================ */
(function () {
  'use strict';

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  /* 停顿标签：与后端 MANUAL_PAUSE_RE 完全一致的语法与默认时长
     - 括号型：[停顿 1秒] / 【停顿：2s】 / （停顿 0.5 秒） / [pause] / [break 2s]
               / [pause=500ms] / [short pause] / [long pause] / [silence] / [短停顿]
     - SSML 型：<break/> / <break time="1s"/> / <pause time="2s"/>
     防误伤：括号内必须完全由停顿关键词 + 可选时长构成。 */
  const PAUSE_UNIT = '毫秒|ms|秒钟|seconds|second|secs|sec|s|秒';
  const PAUSE_TOKEN_RE = new RegExp(
    '[' + '\\[［【（(' + ']\\s*' +
      '(?:(short|long|短|长)[_\\-\\s]*)?' +
      '(停顿|pause|break|silence)\\s*' +
      '(?:(?:time\\s*[=:]\\s*)?(?:[:：=]\\s*)?["\']?(\\d+(?:\\.\\d+)?)\\s*(' + PAUSE_UNIT + ')?["\']?)?' +
      '\\s*[\\]］】）)]' +
    '|<\\s*(break|pause)\\b([^<>]*?)\\s*/?\\s*>',
    'gi'
  );
  const SSML_TIME_RE = new RegExp('time\\s*[=:]\\s*["\']?\\s*(\\d+(?:\\.\\d+)?)\\s*(' + PAUSE_UNIT + ')?', 'i');
  const DEFAULT_TAG_PAUSE_MS = { pause: 800, break: 1000, silence: 1000, short: 400, long: 1500, zh: 800 };
  const MANUAL_PAUSE_MIN_MS = 100;
  const MANUAL_PAUSE_MAX_MS = 10000;

  function parsePauseTokenMs(token) {
    const re = new RegExp(PAUSE_TOKEN_RE.source, 'i');
    const m = re.exec(token);
    if (!m) return 0;
    let value = m[3];
    let unit = m[4] || '';
    let tag = m[2] ? m[2].toLowerCase() : '';
    const modifier = (m[1] || '').toLowerCase();

    if (m[5]) {
      tag = m[5].toLowerCase();
      const hit = SSML_TIME_RE.exec(m[6] || '');
      if (hit) { value = hit[1]; unit = hit[2] || ''; }
    }

    let ms;
    if (value !== undefined && value !== null && value !== '') {
      const num = parseFloat(value);
      const low = unit.toLowerCase();
      if (low === 'ms' || low === '毫秒') ms = num;
      else if (low) ms = num * 1000;
      else ms = num <= 20 ? num * 1000 : num;
    } else if (modifier === 'short' || modifier === '短') {
      ms = DEFAULT_TAG_PAUSE_MS.short;
    } else if (modifier === 'long' || modifier === '长') {
      ms = DEFAULT_TAG_PAUSE_MS.long;
    } else if (tag === 'break' || tag === 'silence') {
      ms = DEFAULT_TAG_PAUSE_MS[tag];
    } else if (tag === '停顿') {
      ms = DEFAULT_TAG_PAUSE_MS.zh;
    } else {
      ms = DEFAULT_TAG_PAUSE_MS.pause;
    }
    return Math.max(MANUAL_PAUSE_MIN_MS, Math.min(MANUAL_PAUSE_MAX_MS, Math.round(ms)));
  }

  function findPauseTokens(text) {
    const out = [];
    const re = new RegExp(PAUSE_TOKEN_RE.source, 'gi');
    let m;
    while ((m = re.exec(text)) !== null) {
      out.push({ token: m[0], ms: parsePauseTokenMs(m[0]) });
    }
    return out;
  }

  const PRESET_PAUSE = {
    compact: { heading: 0.7, paragraph: 0.35, list: 0.25 },
    standard: { heading: 1.0, paragraph: 0.5, list: 0.35 },
    relaxed: { heading: 1.4, paragraph: 0.8, list: 0.5 },
  };

  const state = {
    voices: [],
    gender: 'female',
    selectedVoice: 'zh-CN-XiaoxiaoNeural',
    preset: 'standard',
    rate: 1.0,
    busy: false,
    taskId: null,
    pollTimer: null,
    currentAudio: null,
    currentFilename: '',
    history: [],
    previewAudio: null,
    previewVoiceId: null,
    lastFileBase: '',
    finePause: { heading: 1.0, paragraph: 0.5, list: 0.35 },
    fineDirty: false,
  };

  /* ---------------- 通用 ---------------- */
  let toastTimer = null;
  function toast(msg, isError) {
    const el = $('#toast');
    el.textContent = msg;
    el.classList.toggle('error', !!isError);
    el.classList.remove('hidden');
    requestAnimationFrame(() => el.classList.add('show'));
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.classList.remove('show');
      setTimeout(() => el.classList.add('hidden'), 220);
    }, isError ? 3600 : 2400);
  }

  /** 统计栏专用的时长文案（外层已经有「预计」二字）。 */
  function fmtDurationPlain(totalSeconds) {
    const s = Math.max(0, Math.round(totalSeconds));
    const m = Math.floor(s / 60);
    const sec = s % 60;
    if (m >= 60) {
      const h = Math.floor(m / 60);
      return `${h} 小时 ${m % 60} 分 ${sec} 秒`;
    }
    if (m > 0) return `${m} 分 ${sec} 秒`;
    return `${sec} 秒`;
  }

  function fmtClock(seconds) {
    if (!isFinite(seconds) || seconds < 0) seconds = 0;
    const s = Math.floor(seconds % 60);
    const m = Math.floor((seconds / 60) % 60);
    const h = Math.floor(seconds / 3600);
    if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    return `${m}:${String(s).padStart(2, '0')}`;
  }

  async function api(path, options = {}) {
    const res = await fetch(path, options);
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (e) { data = { detail: text }; }
    if (!res.ok) {
      const detail = (data && (data.detail || data.message)) || `请求失败（${res.status}）`;
      throw new Error(detail);
    }
    return data;
  }

  /* ---------------- 健康检查 ---------------- */
  async function checkHealth() {
    const dot = $('#statusDot');
    const label = $('#statusText');
    try {
      const data = await api('/api/health');
      const ok = data && data.ffmpeg && data.ffmpeg.ok;
      dot.className = 'dot ' + (ok ? 'ok' : 'bad');
      label.textContent = ok ? '语音服务就绪' : 'ffmpeg 不可用';
      if (!data?.doc_parser?.doc) {
        $('#importHint').textContent =
          '不传文件也可以：直接输入或粘贴中文内容。当前系统无 Word/LibreOffice，旧版 .doc 需先另存为 .docx。';
      }
    } catch (err) {
      dot.className = 'dot bad';
      label.textContent = '服务异常';
    }
  }

  /* ---------------- 播音员 ---------------- */
  async function loadVoices() {
    try {
      const data = await api('/api/voices');
      state.voices = data.voices || [];
      const female = state.voices.find((v) => v.gender === 'female' && v.recommended) || state.voices[0];
      if (female) state.selectedVoice = female.id;
      renderVoices();
    } catch (err) {
      toast('播音员列表加载失败：' + err.message, true);
    }
  }

  function renderVoices() {
    const grid = $('#voiceGrid');
    const list = state.voices.filter((v) => v.gender === state.gender);
    grid.innerHTML = '';
    list.forEach((voice) => {
      const card = document.createElement('div');
      card.className = 'voice-card-item' + (voice.id === state.selectedVoice ? ' selected' : '');
      card.dataset.voiceId = voice.id;
      card.innerHTML = `
        <span class="check-mark">✓</span>
        <div class="voice-top">
          <span class="voice-name">${voice.name}</span>
          ${voice.badge ? `<span class="badge">${voice.badge}</span>` : ''}
        </div>
        <div class="voice-style">${voice.style}</div>
        <div class="voice-actions">
          <button class="play-btn" type="button" data-preview="${voice.id}">▶ 试听</button>
        </div>`;
      card.addEventListener('click', (ev) => {
        if (ev.target.closest('.play-btn')) return;
        selectVoice(voice.id);
      });
      const playBtn = card.querySelector('.play-btn');
      playBtn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        togglePreview(voice.id, playBtn);
      });
      grid.appendChild(card);
    });
  }

  function selectVoice(voiceId) {
    state.selectedVoice = voiceId;
    $$('.voice-card-item').forEach((el) => {
      el.classList.toggle('selected', el.dataset.voiceId === voiceId);
    });
  }

  function stopPreview() {
    if (state.previewAudio) {
      try { state.previewAudio.pause(); } catch (e) { /* ignore */ }
      state.previewAudio = null;
    }
    if (state.previewVoiceId) {
      const btn = $(`.play-btn[data-preview="${state.previewVoiceId}"]`);
      if (btn) {
        btn.classList.remove('playing');
        btn.textContent = '▶ 试听';
      }
      state.previewVoiceId = null;
    }
  }

  function togglePreview(voiceId, btn) {
    if (state.previewVoiceId === voiceId) {
      stopPreview();
      return;
    }
    stopPreview();
    const audio = new Audio(`/api/voices/${encodeURIComponent(voiceId)}/preview`);
    audio.preload = 'auto';
    state.previewAudio = audio;
    state.previewVoiceId = voiceId;
    btn.classList.add('playing');
    btn.textContent = '■ 停止';
    audio.play().catch(() => {
      toast('试听失败，请检查网络或稍后重试', true);
      stopPreview();
    });
    audio.addEventListener('ended', stopPreview);
    audio.addEventListener('error', () => {
      toast('试听音频加载失败', true);
      stopPreview();
    });
  }

  /* ---------------- Tab ---------------- */
  $$('.tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      $$('.tab').forEach((t) => t.classList.remove('active'));
      tab.classList.add('active');
      state.gender = tab.dataset.gender;
      renderVoices();
    });
  });

  /* ---------------- 语速 ---------------- */
  const rateSlider = $('#rateSlider');
  rateSlider.addEventListener('input', () => {
    state.rate = parseFloat(rateSlider.value);
    $('#rateValue').textContent = state.rate.toFixed(2) + 'x';
    updateStats();
  });

  /* ---------------- 停顿预设 ---------------- */
  const presetGroup = $('#presetGroup');
  presetGroup.addEventListener('click', (ev) => {
    const btn = ev.target.closest('button[data-preset]');
    if (!btn) return;
    state.preset = btn.dataset.preset;
    state.fineDirty = false;
    $$('button', presetGroup).forEach((b) => b.classList.toggle('active', b === btn));
    applyPresetToFine(state.preset);
    updatePresetHint();
    updateStats();
  });

  function applyPresetToFine(preset) {
    const p = PRESET_PAUSE[preset] || PRESET_PAUSE.standard;
    state.finePause = { ...p };
    $('#headingPause').value = p.heading;
    $('#paraPause').value = p.paragraph;
    $('#listPause').value = p.list;
    updateFineLabels();
  }

  function updateFineLabels() {
    $('#headingPauseVal').textContent = Number($('#headingPause').value).toFixed(1) + 's';
    $('#paraPauseVal').textContent = Number($('#paraPause').value).toFixed(2).replace(/0$/, '') + 's';
    $('#listPauseVal').textContent = Number($('#listPause').value).toFixed(2).replace(/0$/, '') + 's';
  }

  function updatePresetHint() {
    const p = state.fineDirty ? state.finePause : (PRESET_PAUSE[state.preset] || PRESET_PAUSE.standard);
    const fmt = (v) => (Number.isInteger(v) ? v.toFixed(1) : String(v));
    $('#presetHint').textContent =
      `标题 ${fmt(p.heading)}s / 段落 ${fmt(p.paragraph)}s / 列表 ${fmt(p.list)}s`;
  }

  [['#headingPause', 'heading'], ['#paraPause', 'paragraph'], ['#listPause', 'list']].forEach(([sel, key]) => {
    $(sel).addEventListener('input', () => {
      state.finePause[key] = parseFloat($(sel).value);
      state.fineDirty = true;
      updateFineLabels();
      updatePresetHint();
      updateStats();
    });
  });

  /* ---------------- 精细折叠 ---------------- */
  const fineToggle = $('#fineToggle');
  fineToggle.addEventListener('click', () => {
    const open = fineToggle.getAttribute('aria-expanded') === 'true';
    fineToggle.setAttribute('aria-expanded', String(!open));
    $('#fineBody').classList.toggle('hidden', open);
  });

  /* ---------------- 导入折叠 ---------------- */
  $('#toggleImport').addEventListener('click', (ev) => {
    const body = $('#importBody');
    const hidden = body.classList.toggle('hidden');
    ev.target.textContent = hidden ? '展开' : '收起';
  });

  /* ---------------- 文件上传 ---------------- */
  const dropzone = $('#dropzone');
  const fileInput = $('#fileInput');

  dropzone.addEventListener('click', () => fileInput.click());
  dropzone.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' || ev.key === ' ') {
      ev.preventDefault();
      fileInput.click();
    }
  });
  ['dragenter', 'dragover'].forEach((evName) => {
    dropzone.addEventListener(evName, (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      dropzone.classList.add('dragover');
    });
  });
  ['dragleave', 'drop'].forEach((evName) => {
    dropzone.addEventListener(evName, (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      dropzone.classList.remove('dragover');
    });
  });
  dropzone.addEventListener('drop', (ev) => {
    const files = ev.dataTransfer && ev.dataTransfer.files;
    if (files && files.length) uploadFile(files[0]);
  });
  fileInput.addEventListener('change', () => {
    if (fileInput.files && fileInput.files.length) {
      uploadFile(fileInput.files[0]);
      fileInput.value = '';
    }
  });

  async function uploadFile(file) {
    const allowed = ['.doc', '.docx', '.txt', '.md', '.markdown'];
    const lower = file.name.toLowerCase();
    if (!allowed.some((ext) => lower.endsWith(ext))) {
      toast('仅支持 .docx / .doc / .txt / .md 文件', true);
      return;
    }
    if (file.size > 20 * 1024 * 1024) {
      toast('文件超过 20MB 限制', true);
      return;
    }

    const form = new FormData();
    form.append('file', file);

    dropzone.classList.add('hidden');
    $('#fileChip').classList.remove('hidden');
    $('#fileName').textContent = '已导入：' + file.name;
    $('#fileMeta').textContent = '解析中…';

    try {
      const data = await api('/api/parse-file', { method: 'POST', body: form });
      const text = data.text || '';
      $('#textArea').value = text;
      state.lastFileBase = (data.suggested_name || '').replace(/\.mp3$/i, '');
      if (state.lastFileBase) $('#filenameInput').value = state.lastFileBase;
      $('#fileMeta').textContent = `${data.char_count || 0} 字 · ${data.structure?.heading_count || 0} 标题 · ${data.structure?.paragraph_count || 0} 段`;
      $('#importHint').textContent = '已解析完成，可继续编辑正文或在任意位置插入停顿标记。';
      updateStats();
      toast('文档解析完成');
    } catch (err) {
      toast(err.message || '文件解析失败', true);
      $('#fileChip').classList.add('hidden');
      dropzone.classList.remove('hidden');
    }
  }

  $('#replaceFile').addEventListener('click', () => fileInput.click());
  $('#clearFile').addEventListener('click', () => {
    $('#fileChip').classList.add('hidden');
    dropzone.classList.remove('hidden');
    $('#importHint').textContent = '不传文件也可以：直接在下方输入或粘贴中文内容。';
  });

  /* ---------------- 编辑区工具 ---------------- */
  const textArea = $('#textArea');

  function countManualPauses(text) {
    return findPauseTokens(text).length;
  }

  function stripPauseTokens(text) {
    return text.replace(PAUSE_TOKEN_RE, '');
  }

  const HEADING_RE = [
    /^第[一二三四五六七八九十百千0-9]+[章节篇部讲节]/,
    /^[一二三四五六七八九十]+[、.]/,
    /^（[一二三四五六七八九十]+）/,
    /^\d+(\.\d+){0,3}\s+\S+/,
  ];
  const LIST_RE = [
    /^\s*\d{1,2}\s*[.、)）]\s*(?![\d.．])\S+/,
    /^\s*[•●▪\-—*]\s*\S+/,
    /^\s*（\d+）\s*\S+/,
  ];

  function classifyLines(lines) {
    let headingCount = 0;
    let listCount = 0;
    lines.forEach((line) => {
      const body = line.trim();
      if (!body) return;
      if (LIST_RE.some((re) => re.test(body))) {
        listCount += 1;
        return;
      }
      const compact = body.replace(/\s/g, '').length;
      const hasEnd = /[。！？!?]$/.test(body);
      if (compact <= 35 && !hasEnd && HEADING_RE.some((re) => re.test(body))) {
        headingCount += 1;
      }
    });
    return { headingCount, listCount };
  }

  function computeLocalStats() {
    const raw = textArea.value || '';
    const cleaned = stripPauseTokens(raw);
    const chars = cleaned.replace(/\s/g, '').length;
    const lines = cleaned.split(/\n+/).filter((l) => l.trim());
    const paragraphs = lines.length;
    const manualPauses = countManualPauses(raw);
    const { headingCount, listCount } = classifyLines(lines);

    const p = state.fineDirty ? state.finePause : (PRESET_PAUSE[state.preset] || PRESET_PAUSE.standard);
    let autoMs = 0;
    if ($('#autoPauseToggle').checked && paragraphs > 0) {
      const bodyParagraphs = Math.max(0, paragraphs - headingCount - listCount);
      autoMs += headingCount * p.heading * 1000;
      autoMs += listCount * p.list * 1000;
      autoMs += bodyParagraphs * p.paragraph * 1000;
    }
    const manualMs = findPauseTokens(raw).reduce((sum, item) => sum + item.ms, 0);

    const speechSeconds = chars / 4.6 / state.rate;
    const totalSeconds = speechSeconds + (autoMs + manualMs) / 1000;
    return { chars, paragraphs, manualPauses, totalSeconds, headingCount, listCount };
  }

  let statsTimer = null;
  function updateStats() {
    clearTimeout(statsTimer);
    statsTimer = setTimeout(() => {
      const s = computeLocalStats();
      $('#statChars').textContent = s.chars;
      $('#statParas').textContent = s.paragraphs;
      $('#statPauses').textContent = s.manualPauses;
      $('#statDuration').textContent = s.chars > 0 ? fmtDurationPlain(s.totalSeconds) : '0 秒';
      const structEl = $('#statStructure');
      structEl.textContent = s.chars > 0
        ? `标题 ${s.headingCount} · 列表 ${s.listCount}`
        : '—';
    }, 120);
  }

  textArea.addEventListener('input', updateStats);
  $('#autoPauseToggle').addEventListener('change', updateStats);

  textArea.addEventListener('scroll', () => {
    // 保持自定义停顿浮层贴合（当前为静态区域，无需处理）
  });

  /* ---------------- 智能清洗 ---------------- */
  $('#cleanBtn').addEventListener('click', async () => {
    const raw = textArea.value || '';
    if (!raw.trim()) {
      toast('文本为空，无需清洗', true);
      return;
    }
    try {
      const data = await api('/api/clean-text', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: raw }),
      });
      textArea.value = data.text || '';
      updateStats();
      const before = data.before || {};
      const after = data.after || {};
      const delta = (before.lines || 0) - (after.lines || 0);
      showInlineToast(
        `清洗完成：${before.chars || 0} 字 → ${after.chars || 0} 字，` +
        `行数 ${before.lines || 0} → ${after.lines || 0}` +
        (delta > 0 ? `（合并了 ${delta} 行异常换行）` : '')
      );
    } catch (err) {
      toast('清洗失败：' + err.message, true);
    }
  });

  function showInlineToast(msg) {
    const el = $('#inlineToast');
    el.textContent = msg;
    el.classList.remove('hidden');
    clearTimeout(showInlineToast._t);
    showInlineToast._t = setTimeout(() => el.classList.add('hidden'), 5200);
  }

  /* ---------------- 标出自动停顿 ---------------- */
  $('#markBtn').addEventListener('click', async () => {
    const text = textArea.value || '';
    if (!text.trim()) {
      toast('请先输入或导入文本', true);
      return;
    }
    try {
      const data = await api('/api/mark-pauses', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          text,
          auto_pause: true,
          preset: state.preset,
          pause_profile: state.fineDirty ? state.finePause : null,
        }),
      });
      textArea.value = data.text || '';
      updateStats();
      showInlineToast(`已标出 ${data.pause_count || 0} 处停顿，可手动微调数值后重新生成。`);
    } catch (err) {
      toast('标注失败：' + err.message, true);
    }
  });

  /* ---------------- 插入停顿 ---------------- */
  function insertAtCursor(snippet) {
    const start = textArea.selectionStart || 0;
    const end = textArea.selectionEnd || 0;
    const value = textArea.value || '';

    // 若光标前已经有空白，避免重复空格
    let prefix = '';
    if (start > 0 && !/\s/.test(value[start - 1]) && value[start - 1] !== '\n') {
      prefix = ' ';
    }
    const insert = prefix + snippet + ' ';
    textArea.value = value.slice(0, start) + insert + value.slice(end);
    const pos = start + insert.length;
    textArea.focus();
    textArea.setSelectionRange(pos, pos);
    updateStats();
  }

  function pauseLabel(sec) {
    const value = Number(sec);
    const text = Number.isInteger(value) ? String(value) : String(value).replace(/0+$/, '').replace(/\.$/, '');
    return `[停顿 ${text}秒]`;
  }

  $$('[data-pause]').forEach((btn) => {
    btn.addEventListener('click', () => {
      insertAtCursor(pauseLabel(btn.dataset.pause));
    });
  });

  const customPauseBox = $('#customPauseBox');
  $('#customPauseBtn').addEventListener('click', () => {
    customPauseBox.classList.toggle('hidden');
    if (!customPauseBox.classList.contains('hidden')) {
      $('#customPauseInput').focus();
      $('#customPauseInput').select();
    }
  });
  $('#customPauseCancel').addEventListener('click', () => customPauseBox.classList.add('hidden'));
  $('#customPauseConfirm').addEventListener('click', applyCustomPause);
  $('#customPauseInput').addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') { ev.preventDefault(); applyCustomPause(); }
    if (ev.key === 'Escape') customPauseBox.classList.add('hidden');
  });

  function applyCustomPause() {
    let value = parseFloat($('#customPauseInput').value);
    if (!isFinite(value)) value = 1.5;
    value = Math.min(5, Math.max(0.2, value));
    $('#customPauseInput').value = value;
    insertAtCursor(pauseLabel(value));
    customPauseBox.classList.add('hidden');
  }

  /* ---------------- 清空文本 ---------------- */
  $('#clearTextBtn').addEventListener('click', () => {
    const hasText = (textArea.value || '').trim().length > 0;
    if (hasText && !confirm('确定清空当前全部文本？此操作不可撤销。')) return;
    textArea.value = '';
    $('#filenameInput').value = '';
    state.lastFileBase = '';
    updateStats();
    toast('已清空');
  });

  /* ---------------- 生成 ---------------- */
  const generateBtn = $('#generateBtn');
  const cancelBtn = $('#cancelBtn');

  generateBtn.addEventListener('click', startGenerate);
  cancelBtn.addEventListener('click', cancelGenerate);

  function setBusy(busy) {
    state.busy = busy;
    generateBtn.disabled = busy;
    generateBtn.textContent = busy ? '正在生成…' : '开始生成 MP3 音频';
    if (!busy) {
      generateBtn.innerHTML =
        '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M12 3v12m0 0-4-4m4 4 4-4"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/></svg> 开始生成 MP3 音频';
    }
    cancelBtn.classList.toggle('hidden', !busy);
    $('#progressArea').classList.toggle('hidden', !busy);
  }

  async function startGenerate() {
    if (state.busy) return;
    const text = textArea.value || '';
    if (!text.trim()) {
      toast('请先输入或导入文本内容', true);
      textArea.focus();
      return;
    }

    const payload = {
      text,
      voice_id: state.selectedVoice,
      rate: state.rate,
      auto_pause: $('#autoPauseToggle').checked,
      preset: state.preset,
      pause_profile: state.fineDirty ? state.finePause : null,
      filename: ($('#filenameInput').value || '').trim(),
      source_name: state.lastFileBase,
    };

    setBusy(true);
    setProgress(0, '正在提交任务…');
    stopPlayer();
    $('#playerArea').classList.add('hidden');

    try {
      const data = await api('/api/synthesize', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      state.taskId = data.task_id;
      pollTask(data.task_id);
    } catch (err) {
      setBusy(false);
      toast(err.message || '提交任务失败', true);
    }
  }

  function setProgress(pct, stageLabel) {
    $('#progressBar').style.width = Math.max(0, Math.min(100, pct)) + '%';
    $('#progressPercent').textContent = Math.round(pct) + '%';
    if (stageLabel) $('#progressStage').textContent = stageLabel;
  }

  function pollTask(taskId) {
    clearTimeout(state.pollTimer);
    const tick = async () => {
      if (!state.taskId) return;
      try {
        const data = await api(`/api/tasks/${encodeURIComponent(taskId)}`);
        const stageLabel = data.stage_label || '';
        const message = data.message || '';
        const label = data.status === 'synthesizing' && data.total_segments
          ? `正在合成第 ${data.done_segments || 0}/${data.total_segments} 段`
          : (message || stageLabel);
        setProgress(data.progress || 0, label);

        if (data.status === 'done' && data.result) {
          setBusy(false);
          state.taskId = null;
          onComplete(data.result);
          loadHistory();
          return;
        }
        if (data.status === 'failed') {
          setBusy(false);
          state.taskId = null;
          setProgress(0, '生成失败');
          toast(data.error || '生成失败，请重试', true);
          return;
        }
        if (data.status === 'cancelled') {
          setBusy(false);
          state.taskId = null;
          setProgress(0, '已取消');
          toast('已取消生成');
          return;
        }
        state.pollTimer = setTimeout(tick, 700);
      } catch (err) {
        setBusy(false);
        state.taskId = null;
        toast('进度查询失败：' + err.message, true);
      }
    };
    tick();
  }

  async function cancelGenerate() {
    if (!state.taskId) return;
    const taskId = state.taskId;
    try {
      await api(`/api/tasks/${encodeURIComponent(taskId)}/cancel`, { method: 'POST' });
      setProgress(0, '正在取消…');
    } catch (err) {
      toast('取消失败：' + err.message, true);
    }
  }

  function onComplete(result) {
    state.currentAudio = result.audio_url || `/api/audio/${result.audio_filename}`;
    state.currentFilename = result.filename || result.audio_filename || 'audio.mp3';

    const player = $('#player');
    player.src = result.audio_url + '?t=' + Date.now();
    player.playbackRate = 1;
    $('#playerArea').classList.remove('hidden');

    const downloadBtn = $('#downloadBtn');
    downloadBtn.href = `/api/audio/${encodeURIComponent(result.audio_filename)}?download=1`;
    downloadBtn.setAttribute('download', state.currentFilename);

    $('#playerMeta').textContent =
      `${result.filename} · ${result.voice_name}（${result.gender_label}）· ` +
      `${result.char_count} 字 · 时长 ${result.duration_label}`;

    player.load();
    setProgress(100, '完成');
    toast('生成完成，可直接播放或下载');
  }

  function stopPlayer() {
    const player = $('#player');
    try { player.pause(); } catch (e) { /* ignore */ }
  }

  /* ---------------- 播放倍速 ---------------- */
  $('#playRateTabs').addEventListener('click', (ev) => {
    const btn = ev.target.closest('button[data-rate]');
    if (!btn) return;
    $$('#playRateTabs button').forEach((b) => b.classList.toggle('active', b === btn));
    const player = $('#player');
    player.playbackRate = parseFloat(btn.dataset.rate);
  });

  /* ---------------- 历史记录 ---------------- */
  async function loadHistory() {
    try {
      const data = await api('/api/history');
      state.history = data.records || [];
      $('#historyCount').textContent = state.history.length;
      renderHistory();
    } catch (err) {
      // 静默失败，不打断主流程
    }
  }

  function renderHistory() {
    const list = $('#historyList');
    if (!state.history.length) {
      list.innerHTML = '<div class="empty-state">还没有生成记录。<br>完成一次合成后，历史会显示在这里。</div>';
      return;
    }
    list.innerHTML = '';
    state.history.forEach((rec) => {
      const item = document.createElement('div');
      item.className = 'history-item';
      const genderClass = rec.gender_label === '男声' ? 'male' : '';
      item.innerHTML = `
        <div class="history-top">
          <div>
            <div class="history-title">${escapeHtml(rec.title || rec.filename)}</div>
            <p class="history-sub">
              <span class="gender-tag ${genderClass}">${escapeHtml(rec.voice_name || '')} · ${escapeHtml(rec.gender_label || '')}</span>
              &nbsp;${rec.char_count || 0} 字 · ${rec.duration_label || ''}<br>
              ${escapeHtml(rec.created_at_label || '')} · ${escapeHtml(rec.filename || '')}
            </p>
          </div>
        </div>
        <div class="history-actions">
          <button class="btn btn-chip" data-action="play" type="button">试听</button>
          <a class="btn btn-chip" href="/api/audio/${encodeURIComponent(rec.audio_filename)}?download=1" download>下载</a>
          <button class="btn btn-chip" data-action="load" type="button">载入原文</button>
          <button class="btn btn-chip danger-text" data-action="delete" type="button">删除</button>
        </div>`;
      item.querySelector('[data-action="play"]').addEventListener('click', () => {
        playHistory(rec);
      });
      item.querySelector('[data-action="load"]').addEventListener('click', () => loadHistoryText(rec));
      item.querySelector('[data-action="delete"]').addEventListener('click', () => deleteHistory(rec));
      list.appendChild(item);
    });
  }

  function playHistory(rec) {
    const player = $('#player');
    $('#playerArea').classList.remove('hidden');
    $('#playerMeta').textContent =
      `${rec.filename} · ${rec.voice_name}（${rec.gender_label}）· ${rec.char_count} 字 · 时长 ${rec.duration_label}`;
    player.src = `/api/audio/${encodeURIComponent(rec.audio_filename)}?t=${Date.now()}`;
    player.load();
    player.play().catch(() => toast('播放失败，请重试', true));
    $('#downloadBtn').href = `/api/audio/${encodeURIComponent(rec.audio_filename)}?download=1`;
    $('#downloadBtn').setAttribute('download', rec.filename);
    closeDrawer();
  }

  async function loadHistoryText(rec) {
    try {
      const detail = await api(`/api/history/${encodeURIComponent(rec.id)}`);
      textArea.value = detail.text || '';
      $('#filenameInput').value = (detail.title || '').replace(/\.mp3$/i, '');
      if (detail.voice_id) {
        selectVoice(detail.voice_id);
        const voice = state.voices.find((v) => v.id === detail.voice_id);
        if (voice && voice.gender !== state.gender) {
          state.gender = voice.gender;
          $$('.tab').forEach((t) => t.classList.toggle('active', t.dataset.gender === voice.gender));
          renderVoices();
        }
      }
      updateStats();
      closeDrawer();
      textArea.focus();
      toast('已载入原文，可继续编辑或重新生成');
    } catch (err) {
      toast('载入失败：' + err.message, true);
    }
  }

  async function deleteHistory(rec) {
    if (!confirm(`确定删除「${rec.title || rec.filename}」？对应 MP3 文件也会一并删除。`)) return;
    try {
      await api(`/api/history/${encodeURIComponent(rec.id)}`, { method: 'DELETE' });
      await loadHistory();
      toast('已删除');
    } catch (err) {
      toast('删除失败：' + err.message, true);
    }
  }

  function escapeHtml(str) {
    return String(str || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  /* ---------------- 抽屉 ---------------- */
  function openDrawer() {
    $('#historyDrawer').classList.add('open');
    $('#historyDrawer').setAttribute('aria-hidden', 'false');
    $('#drawerMask').classList.remove('hidden');
    loadHistory();
  }
  function closeDrawer() {
    $('#historyDrawer').classList.remove('open');
    $('#historyDrawer').setAttribute('aria-hidden', 'true');
    $('#drawerMask').classList.add('hidden');
  }

  $('#historyBtn').addEventListener('click', openDrawer);
  $('#closeDrawer').addEventListener('click', closeDrawer);
  $('#drawerMask').addEventListener('click', closeDrawer);
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') {
      closeDrawer();
      customPauseBox.classList.add('hidden');
    }
  });

  /* ---------------- 初始化 ---------------- */
  function init() {
    applyPresetToFine('standard');
    updatePresetHint();
    checkHealth();
    loadVoices();
    loadHistory();
    updateStats();
  }

  init();
})();
